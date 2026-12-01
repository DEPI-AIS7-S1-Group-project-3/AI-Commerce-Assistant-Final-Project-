"""The Qdrant collection that holds each passage as a meaning vector and a keyword vector.

PostgreSQL stays the source of truth: everything here can be rebuilt from it. Each point has a
``scope``: ``platform`` for the marketplace policies, ``store`` for a seller's document, which
also carries the ``store_id`` that every search must filter on.
"""

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import UnexpectedResponse

from ai_commerce_marketplace.rag.lexical import SparseTerms

SCOPE_PLATFORM = "platform"
SCOPE_STORE = "store"
HASH_KEY = "embedding_hash"
DENSE = "dense"
KEYWORDS = "keywords"
SCHEMA_VERSION = "v2"  # part of the name: a new layout starts a new collection
_PAGE = 256

_INDEXED_FIELDS = {
    "scope": models.PayloadSchemaType.KEYWORD,
    "store_id": models.PayloadSchemaType.INTEGER,
    "document_id": models.PayloadSchemaType.INTEGER,
    "policy_type": models.PayloadSchemaType.KEYWORD,
}


def point_id(key: str) -> str:
    """The same passage always gets the same id, so indexing twice never duplicates it."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"ai-commerce/{key}"))


def collection_name(prefix: str, model: str, dimensions: int) -> str:
    name = f"{prefix}_{model}_{dimensions}_{SCHEMA_VERSION}"
    return re.sub(r"[^A-Za-z0-9_-]+", "-", name)


@dataclass(frozen=True)
class Point:
    id: str
    vector: Sequence[float]
    keywords: SparseTerms
    payload: Mapping[str, Any]


@dataclass(frozen=True)
class Match:
    id: str
    score: float
    payload: Mapping[str, Any]


def _sparse(terms: SparseTerms) -> models.SparseVector:
    return models.SparseVector(indices=list(terms.indices), values=list(terms.values))


def _match(key: str, value: str | int) -> models.FieldCondition:
    return models.FieldCondition(key=key, match=models.MatchValue(value=value))


def document_filter(document_id: int) -> models.Filter:
    return models.Filter(must=[_match("scope", SCOPE_STORE), _match("document_id", document_id)])


def visible_to(store_ids: Sequence[int] = ()) -> models.Filter:
    """The marketplace policies, plus the documents of these stores and of no other store."""
    allowed: list[models.Condition] = [models.Filter(must=[_match("scope", SCOPE_PLATFORM)])]
    if store_ids:
        allowed.append(documents_of(store_ids))
    return models.Filter(should=allowed)


def documents_of(store_ids: Sequence[int]) -> models.Filter:
    """Only the documents of these stores. Never call it with no stores."""
    own = models.FieldCondition(key="store_id", match=models.MatchAny(any=list(store_ids)))
    return models.Filter(must=[_match("scope", SCOPE_STORE), own])


class VectorStore:
    def __init__(self, client: QdrantClient, collection: str, dimensions: int):
        self.client = client
        self.collection = collection
        self.dimensions = dimensions

    def ensure_collection(self) -> None:
        """Create the collection and its filter indexes if they are not there yet."""
        if self.client.collection_exists(self.collection):
            return
        try:
            self.client.create_collection(
                self.collection,
                vectors_config={
                    DENSE: models.VectorParams(
                        size=self.dimensions, distance=models.Distance.COSINE
                    )
                },
                sparse_vectors_config={
                    KEYWORDS: models.SparseVectorParams(modifier=models.Modifier.IDF)
                },
            )
        except (UnexpectedResponse, ValueError):
            # Two uploads at the same moment: the other one created it.
            if not self.client.collection_exists(self.collection):
                raise
        for field, schema in _INDEXED_FIELDS.items():
            self.client.create_payload_index(self.collection, field, field_schema=schema)

    def upsert(self, points: Iterable[Point]) -> None:
        batch = [
            models.PointStruct(
                id=p.id,
                vector={DENSE: list(p.vector), KEYWORDS: _sparse(p.keywords)},
                payload=dict(p.payload),
            )
            for p in points
        ]
        if batch:
            self.client.upsert(self.collection, points=batch, wait=True)

    def search_meaning(
        self, vector: Sequence[float], flt: models.Filter, limit: int
    ) -> list[Match]:
        return self._search(list(vector), DENSE, flt, limit)

    def search_keywords(self, terms: SparseTerms, flt: models.Filter, limit: int) -> list[Match]:
        if not terms.indices:
            return []
        return self._search(_sparse(terms), KEYWORDS, flt, limit)

    def _search(
        self,
        query: list[float] | models.SparseVector,
        using: str,
        flt: models.Filter,
        limit: int,
    ) -> list[Match]:
        found = self.client.query_points(
            self.collection,
            query=query,
            using=using,
            query_filter=flt,
            limit=limit,
            with_payload=True,
        )
        return [Match(str(p.id), p.score, dict(p.payload or {})) for p in found.points]

    def set_payload(self, id_: str, payload: Mapping[str, Any]) -> None:
        """Replace a point's metadata and keep its vector."""
        self.client.overwrite_payload(self.collection, payload=dict(payload), points=[id_])

    def payloads(self, flt: models.Filter | None = None) -> dict[str, dict[str, Any]]:
        """Every matching point id with its metadata."""
        found: dict[str, dict[str, Any]] = {}
        offset = None
        while True:
            records, offset = self.client.scroll(
                self.collection,
                scroll_filter=flt,
                limit=_PAGE,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            found.update({str(r.id): dict(r.payload or {}) for r in records})
            if offset is None:
                return found

    def delete(self, ids: Sequence[str]) -> None:
        if ids:
            self.client.delete(
                self.collection, points_selector=models.PointIdsList(points=list(ids)), wait=True
            )

    def delete_document(self, document_id: int) -> None:
        if self.client.collection_exists(self.collection):
            self.client.delete(
                self.collection,
                points_selector=models.FilterSelector(filter=document_filter(document_id)),
                wait=True,
            )

    def count(self, flt: models.Filter | None = None) -> int:
        return self.client.count(self.collection, count_filter=flt, exact=True).count
