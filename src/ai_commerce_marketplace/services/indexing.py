"""Keep the vector index equal to what PostgreSQL holds.

Two sources are indexed: the current marketplace policies (the ``policies`` table, no upload
needed) and the chunks of the documents sellers uploaded. Every point stores a hash of the
exact text that was embedded, so a run only embeds what is new or changed. That makes the full
sync cheap to repeat, and it is how a failed upload-time indexing is repaired.
"""

import hashlib
import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.database.models import KnowledgeChunk, KnowledgeDocument, Seller
from ai_commerce_marketplace.database.models.policy import Policy
from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.rag.embeddings import Embedder, GeminiEmbedder, Passage
from ai_commerce_marketplace.rag.lexical import SparseTerms, passage_terms
from ai_commerce_marketplace.rag.metadata import chunk_payload, detect_language
from ai_commerce_marketplace.rag.vector_store import (
    HASH_KEY,
    SCOPE_PLATFORM,
    SCOPE_STORE,
    Point,
    VectorStore,
    collection_name,
    document_filter,
    point_id,
)
from ai_commerce_marketplace.services.policies import split_sections
from ai_commerce_marketplace.services.policy_search import index_terms

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Entry:
    """One passage as it should be in the index."""

    id: str
    passage: Passage
    payload: dict[str, Any]


@dataclass(frozen=True)
class SyncReport:
    embedded: int = 0  # new or changed text
    updated: int = 0  # same text, new metadata
    unchanged: int = 0
    deleted: int = 0  # no longer in the database


def platform_entries(session: Session) -> list[Entry]:
    """One entry per numbered section of every current marketplace policy."""
    policies = session.scalars(
        select(Policy).where(Policy.is_current.is_(True)).order_by(Policy.slug)
    )
    entries = []
    for policy in policies:
        for section in split_sections(policy.body_md):
            title = f"{policy.title_ar} > {section.no}. {section.title}"
            content = section.body or section.title
            entries.append(
                Entry(
                    # No version in the key: a new version replaces the old text in place.
                    id=point_id(f"policy/{policy.slug}/{section.no}"),
                    passage=Passage(content, title),
                    payload={
                        "scope": SCOPE_PLATFORM,
                        "source": policy.slug,
                        "version": policy.version,
                        "policy_type": policy.category,
                        "language": detect_language(f"{title}\n{content}"),
                        "section_title": title,
                        "section_no": section.no,
                        "policy_title": policy.title_ar,
                        "heading": section.title,
                        "content": content,
                    },
                )
            )
    return entries


def keyword_vector(passage: Passage) -> SparseTerms:
    return passage_terms(index_terms(passage.text), index_terms(passage.title or ""))


def store_entries(
    session: Session,
    document_id: int | None = None,
    *,
    chunk_ids: Collection[int] | None = None,
    store_ids: Collection[int] | None = None,
) -> list[Entry]:
    """One entry per chunk of the sellers' documents, optionally narrowed down."""
    query = (
        select(KnowledgeChunk, KnowledgeDocument, Seller.store_name)
        .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .join(Seller, KnowledgeDocument.store_id == Seller.id)
        .order_by(KnowledgeChunk.id)
    )
    if document_id is not None:
        query = query.where(KnowledgeDocument.id == document_id)
    if chunk_ids is not None:
        query = query.where(KnowledgeChunk.id.in_(chunk_ids))
    if store_ids is not None:
        query = query.where(KnowledgeDocument.store_id.in_(store_ids))
    return [
        Entry(
            id=point_id(f"chunk/{chunk.id}"),
            passage=Passage(chunk.content, chunk.section_title or document.filename),
            payload={
                "scope": SCOPE_STORE,
                **chunk_payload(document, chunk, store_name),
                "content": chunk.content,
            },
        )
        for chunk, document, store_name in session.execute(query)
    ]


class Indexer:
    def __init__(self, embedder: Embedder, store: VectorStore):
        self.embedder = embedder
        self.store = store

    def _hash(self, entry: Entry) -> str:
        """Changes when either vector would: the embedded text or the keyword terms."""
        keywords = keyword_vector(entry.passage)
        text = f"{self.embedder.format_passage(entry.passage)}\n{keywords}"
        return hashlib.sha256(text.encode()).hexdigest()

    def _write(self, entries: Sequence[Entry], existing: dict[str, dict[str, Any]]) -> SyncReport:
        changed: list[tuple[Entry, dict[str, Any]]] = []
        updated = unchanged = 0
        for entry in entries:
            payload = {**entry.payload, HASH_KEY: self._hash(entry)}
            old = existing.get(entry.id)
            if old is None or old.get(HASH_KEY) != payload[HASH_KEY]:
                changed.append((entry, payload))
            elif old != payload:
                self.store.set_payload(entry.id, payload)
                updated += 1
            else:
                unchanged += 1
        # Saved batch by batch: if the daily quota runs out, the next run continues from here.
        size = self.embedder.batch_size
        for start in range(0, len(changed), size):
            batch = changed[start : start + size]
            vectors = self.embedder.embed_passages([entry.passage for entry, _ in batch])
            self.store.upsert(
                Point(entry.id, vector, keyword_vector(entry.passage), payload)
                for (entry, payload), vector in zip(batch, vectors, strict=True)
            )
        return SyncReport(embedded=len(changed), updated=updated, unchanged=unchanged)

    def sync(self, session: Session) -> SyncReport:
        """Make the whole index match the database."""
        self.store.ensure_collection()
        # The index is read first: a document uploaded while this runs is then at worst
        # missing from this run, never deleted by it.
        existing = self.store.payloads()
        entries = platform_entries(session) + store_entries(session)
        stale = sorted(existing.keys() - {entry.id for entry in entries})
        # First, so text that left the database goes even if embedding then fails.
        self.store.delete(stale)
        report = self._write(entries, existing)
        return SyncReport(report.embedded, report.updated, report.unchanged, len(stale))

    def index_document(self, session: Session, document_id: int) -> SyncReport:
        """Index one document. A document that no longer exists is removed from the index."""
        entries = store_entries(session, document_id)
        if not entries:
            self.store.delete_document(document_id)
            return SyncReport()
        self.store.ensure_collection()
        existing = self.store.payloads(document_filter(document_id))
        report = self._write(entries, existing)
        # Embedding takes a while: the seller may have deleted the document meanwhile.
        still_there = select(KnowledgeDocument.id).where(KnowledgeDocument.id == document_id)
        if session.scalar(still_there) is None:
            self.store.delete_document(document_id)
        return report


def indexing_enabled() -> bool:
    return bool(settings.qdrant_url and settings.gemini_api_key)


@lru_cache(maxsize=1)
def _configured_indexer() -> Indexer:
    embedder = GeminiEmbedder(
        api_key=settings.gemini_api_key or "",
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
        timeout=settings.llm_timeout_s,
    )
    client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key)
    name = collection_name(settings.qdrant_collection, embedder.model, embedder.dimensions)
    return Indexer(embedder, VectorStore(client, name, embedder.dimensions))


def get_indexer() -> Indexer | None:
    """The configured indexer, or None when Qdrant or the key is not set."""
    return _configured_indexer() if indexing_enabled() else None


def index_document_job(document_id: int) -> None:
    """Run after an upload. It never fails the request: the sync script repairs a miss."""
    try:
        if indexer := get_indexer():
            with SessionLocal() as session:
                indexer.index_document(session, document_id)
    except Exception:
        logger.exception("Could not index document %s", document_id)


def remove_document_job(document_id: int) -> None:
    """Run after a delete. It never fails the request: the sync script repairs a miss."""
    try:
        if indexer := get_indexer():
            indexer.store.delete_document(document_id)
    except Exception:
        logger.exception("Could not remove document %s from the index", document_id)
