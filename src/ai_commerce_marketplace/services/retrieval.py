"""Find the passages that answer a question: by meaning, by keywords, or both.

Meaning is the default: on the evaluation set it ranked well above the merged result, which
the weaker keyword side pulled down (docs/rag-retrieval.md).

The index only says *which* passages match. Their text and metadata are read from PostgreSQL,
so a passage that was deleted or edited since indexing is never quoted from the index.

``store_ids`` are the stores the question is about; it must come from the server (the order or
product being discussed), never from the customer's text. Without it only marketplace policies
are searched.

Search degrades instead of failing: if the question cannot be embedded, keywords are used; if
the index cannot be reached or is off, the Support Agent's keyword search over the marketplace
policies answers (store documents are then not searched).
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from qdrant_client import models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from sqlalchemy.orm import Session

from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.llm.errors import LLMError
from ai_commerce_marketplace.rag.lexical import query_terms
from ai_commerce_marketplace.rag.vector_store import (
    SCOPE_STORE,
    Match,
    documents_of,
    visible_to,
)
from ai_commerce_marketplace.services import indexing
from ai_commerce_marketplace.services.policy_search import index_terms, search_policies
from ai_commerce_marketplace.services.rerank import Reranker

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 500
MAX_RESULTS = 10
CANDIDATES = 20  # taken from each side before they are merged
RRF_K = 60  # reciprocal rank fusion: how fast the value of a lower position fades


class SearchMode(StrEnum):
    SEMANTIC = "semantic"
    KEYWORD = "keyword"
    HYBRID = "hybrid"


FALLBACK = "policy_keywords"  # the old keyword search, used when the index is unavailable
# ValueError is what the in-memory Qdrant raises for a missing collection.
_INDEX_ERRORS = (ResponseHandlingException, UnexpectedResponse, ValueError)


@dataclass(frozen=True)
class Hit:
    """One passage with everything needed to cite it."""

    scope: str  # "platform" or "store"
    source: str  # policy slug, or the file name of a store document
    section_title: str | None
    section_no: int | None
    content: str
    policy_type: str
    score: float  # only for ordering within one result
    similarity: float | None = None  # closeness in meaning, when the meaning search found it
    version: str | None = None
    store_id: int | None = None
    store_name: str | None = None
    document_id: int | None = None
    chunk_id: int | None = None
    page_start: int | None = None
    page_end: int | None = None
    policy_title: str | None = None  # marketplace policies only
    heading: str | None = None  # marketplace policies only: the section's own title


@dataclass(frozen=True)
class SearchResult:
    hits: tuple[Hit, ...]
    mode: str  # what actually ran
    degraded: bool = False  # something was unavailable, so less than requested ran
    reranked: bool = False  # the LLM reordered the candidates (services/rerank.py)


def fuse(rankings: Sequence[Sequence[str]]) -> dict[str, float]:
    """Reciprocal rank fusion: positions are merged, so unlike scores need no common scale."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1 / (RRF_K + position)
    return scores


def _current(
    session: Session, matches: Sequence[Match], store_ids: Sequence[int]
) -> dict[str, dict[str, Any]]:
    """The database's metadata for the matched passages that still exist and may be seen."""
    chunk_ids = [m.payload["chunk_id"] for m in matches if m.payload.get("scope") == SCOPE_STORE]
    entries = indexing.platform_entries(session)
    if chunk_ids and store_ids:
        entries += indexing.store_entries(session, chunk_ids=chunk_ids, store_ids=store_ids)
    return {entry.id: entry.payload for entry in entries}


def _hit(payload: dict[str, Any], score: float, similarity: float | None) -> Hit:
    return Hit(
        scope=payload["scope"],
        source=payload["source"],
        section_title=payload.get("section_title"),
        section_no=payload.get("section_no"),
        content=payload["content"],
        policy_type=payload["policy_type"],
        score=round(score, 6),
        similarity=None if similarity is None else round(similarity, 4),
        version=payload.get("version"),
        store_id=payload.get("store_id"),
        store_name=payload.get("store_name"),
        document_id=payload.get("document_id"),
        chunk_id=payload.get("chunk_id"),
        page_start=payload.get("page_start"),
        page_end=payload.get("page_end"),
        policy_title=payload.get("policy_title"),
        heading=payload.get("heading"),
    )


def _fallback(session: Session, question: str, limit: int) -> SearchResult:
    hits = tuple(
        Hit(
            scope="platform",
            source=h.doc.slug,
            section_title=f"{h.doc.policy_title} > {h.doc.no}. {h.doc.title}",
            section_no=h.doc.no,
            content=h.doc.body,
            policy_type=h.doc.slug,  # the platform pages are named after their category
            score=h.score,
            version=h.doc.version,
            policy_title=h.doc.policy_title,
            heading=h.doc.title,
        )
        for h in search_policies(session, question, limit)
    )
    return SearchResult(hits, FALLBACK, degraded=True)


def _embed(indexer: indexing.Indexer, question: str) -> list[float] | None:
    try:
        return indexer.embedder.embed_query(question)
    except LLMError as e:
        logger.warning("Could not embed the question (%s): searching by keywords", e.code)
        return None


def _rank(
    session: Session,
    indexer: indexing.Indexer,
    question: str,
    vector: list[float] | None,
    mode: SearchMode,
    flt: models.Filter,
    store_ids: Sequence[int],
    limit: int,
) -> list[Hit]:
    """The best passages inside one filter."""
    meaning: list[Match] = []
    words: list[Match] = []
    if vector is not None:
        meaning = [
            m
            for m in indexer.store.search_meaning(vector, flt, CANDIDATES)
            if m.score >= settings.rag_min_similarity
        ]
    if mode is not SearchMode.SEMANTIC:
        terms = query_terms(index_terms(question, question=True))
        words = indexer.store.search_keywords(terms, flt, CANDIDATES)

    current = _current(session, [*meaning, *words], store_ids)
    # Gone from the database: dropped before ranking, so it does not take a position.
    meaning = [m for m in meaning if m.id in current]
    words = [m for m in words if m.id in current]
    if mode is SearchMode.HYBRID:
        scores = fuse([[m.id for m in meaning], [m.id for m in words]])
    else:
        scores = {m.id: m.score for m in (meaning if mode is SearchMode.SEMANTIC else words)}
    similarity = {m.id: m.score for m in meaning}
    best = sorted(scores, key=lambda key: (-scores[key], key))[:limit]
    return [_hit(current[key], scores[key], similarity.get(key)) for key in best]


def _reranked(
    reranker: Reranker | None, question: str, hits: list[Hit], limit: int
) -> tuple[list[Hit], bool]:
    """The first ``limit`` of the hits after the reranker's order; unchanged if it has none."""
    if reranker is None or len(hits) < 2:
        return hits[:limit], False
    order = reranker.order(question, [(h.section_title or h.source, h.content) for h in hits])
    if order is None or sorted(order) != list(range(len(hits))):
        return hits[:limit], False
    return [hits[i] for i in order][:limit], True


def search(
    session: Session,
    question: str,
    *,
    store_ids: Sequence[int] = (),
    limit: int = 5,
    mode: SearchMode = SearchMode.SEMANTIC,
    per_scope: bool = False,
    reranker: Reranker | None = None,
) -> SearchResult:
    """The best passages for a question, best first.

    With ``per_scope`` the marketplace policies and the store documents are ranked separately
    and each gets up to ``limit`` results, policies first. A long store document then cannot
    push the platform rule out of the results.

    With a ``reranker`` the search takes more candidates than ``limit``, the reranker puts them
    in its order, and the first ``limit`` are returned. It can only reorder what the search
    found.
    """
    question = question.strip()[:MAX_QUESTION_CHARS]
    limit = max(1, min(limit, MAX_RESULTS))
    if not question:
        return SearchResult((), mode)
    indexer = indexing.get_indexer()
    if indexer is None:
        return _fallback(session, question, limit)

    vector = None if mode is SearchMode.KEYWORD else _embed(indexer, question)
    degraded = mode is not SearchMode.KEYWORD and vector is None
    used = SearchMode.KEYWORD if degraded else mode
    if per_scope and store_ids:
        filters = [visible_to(), documents_of(store_ids)]
    else:
        filters = [visible_to(store_ids)]
    pool = max(limit, settings.rag_rerank_candidates) if reranker else limit
    hits: list[Hit] = []
    reranked = False
    try:
        for flt in filters:
            ranked = _rank(session, indexer, question, vector, used, flt, store_ids, pool)
            chosen, did = _reranked(reranker, question, ranked, limit)
            hits += chosen
            reranked = reranked or did
    except _INDEX_ERRORS:
        logger.exception("The vector index is unavailable: using the policy keyword search")
        return _fallback(session, question, limit)
    return SearchResult(tuple(hits), used, degraded, reranked)
