"""The Qdrant collection that holds one vector per passage.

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

SCOPE_PLATFORM = "platform"
SCOPE_STORE = "store"
HASH_KEY = "embedding_hash"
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
    return re.sub(r"[^A-Za-z0-9_-]+", "-", f"{prefix}_{model}_{dimensions}")


@dataclass(frozen=True)
class Point:
    id: str
    vector: Sequence[float]
    payload: Mapping[str, Any]


def _match(key: str, value: str | int) -> models.FieldCondition:
    return models.FieldCondition(key=key, match=models.MatchValue(value=value))


def document_filter(document_id: int) -> models.Filter:
    return models.Filter(must=[_match("scope", SCOPE_STORE), _match("document_id", document_id)])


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
                vectors_config=models.VectorParams(
                    size=self.dimensions, distance=models.Distance.COSINE
                ),
            )
        except (UnexpectedResponse, ValueError):
            # Two uploads at the same moment: the other one created it.
            if not self.client.collection_exists(self.collection):
                raise
        for field, schema in _INDEXED_FIELDS.items():
            self.client.create_payload_index(self.collection, field, field_schema=schema)

    def upsert(self, points: Iterable[Point]) -> None:
        batch = [
            models.PointStruct(id=p.id, vector=list(p.vector), payload=dict(p.payload))
            for p in points
        ]
        if batch:
            self.client.upsert(self.collection, points=batch, wait=True)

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
