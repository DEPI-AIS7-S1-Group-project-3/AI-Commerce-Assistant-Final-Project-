"""Indexing the database into Qdrant.

Runs on Qdrant's in-memory mode, so no server is needed. Set ``TEST_QDRANT_URL`` to run the
same tests against a real server; each test uses its own collection and removes it.
The embedder is a fake: these tests are about what gets indexed, not about search quality.
"""

import hashlib
import os
import uuid
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from ai_commerce_marketplace.api.main import create_app
from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.core.security import create_access_token
from ai_commerce_marketplace.database.models import User
from ai_commerce_marketplace.database.models.policy import Policy
from ai_commerce_marketplace.database.session import get_session
from ai_commerce_marketplace.llm.errors import RateLimitError
from ai_commerce_marketplace.rag.vector_store import (
    HASH_KEY,
    VectorStore,
    collection_name,
    document_filter,
)
from ai_commerce_marketplace.services import indexing
from ai_commerce_marketplace.services import knowledge as knowledge_svc
from tests import factories as f

DIM = 8
BODY = "## 1. المدة\nترجع المنتج خلال 14 يوم.\n\n## 2. الشروط\nالمنتج بحالته الأصلية."


class FakeEmbedder:
    model = "fake"
    dimensions = DIM

    def __init__(self, batch_size=100):
        self.batch_size = batch_size
        self.embedded: list[str] = []
        self.fail_after: int | None = None

    def format_passage(self, passage):
        return f"{passage.title} | {passage.text}"

    def _vector(self, text):
        return [b + 1.0 for b in hashlib.sha256(text.encode()).digest()[:DIM]]

    def embed_passages(self, passages):
        if self.fail_after is not None and len(self.embedded) >= self.fail_after:
            raise RateLimitError("quota")
        texts = [self.format_passage(p) for p in passages]
        self.embedded.extend(texts)
        return [self._vector(t) for t in texts]

    def embed_query(self, question):
        return self._vector(question)


@pytest.fixture
def indexer():
    url = os.environ.get("TEST_QDRANT_URL")
    client = QdrantClient(url=url) if url else QdrantClient(":memory:")
    name = f"test_{uuid.uuid4().hex}"
    yield indexing.Indexer(FakeEmbedder(), VectorStore(client, name, DIM))
    if client.collection_exists(name):
        client.delete_collection(name)
    client.close()


def add_policy(session, slug="returns", body=BODY, version="1.0"):
    policy = Policy(
        slug=slug, category="returns", title_ar="سياسة الإرجاع", body_md=body, version=version
    )
    session.add(policy)
    session.flush()
    return policy


def add_document(session, seller, text="# Warranty\nOne year on laptops.", name="w.txt"):
    return knowledge_svc.ingest_document(session, seller.id, name, text.encode())


def payloads(indexer):
    return list(indexer.store.payloads().values())


def test_platform_policies_are_indexed_without_any_upload(session, indexer):
    add_policy(session)
    report = indexer.sync(session)
    assert (report.embedded, report.deleted) == (2, 0)
    first = min(payloads(indexer), key=lambda p: p["section_no"])
    assert first.pop(HASH_KEY)
    assert first == {
        "scope": "platform",
        "source": "returns",
        "version": "1.0",
        "policy_type": "returns",
        "language": "ar",
        "section_title": "سياسة الإرجاع > 1. المدة",
        "section_no": 1,
        "policy_title": "سياسة الإرجاع",
        "heading": "المدة",
        "content": "ترجع المنتج خلال 14 يوم.",
    }
    assert "store_id" not in first


def test_document_chunks_carry_their_store(session, indexer):
    seller = f.make_seller(session)
    document = add_document(session, seller)
    indexer.sync(session)
    (payload,) = payloads(indexer)
    assert payload["scope"] == "store"
    assert (payload["store_id"], payload["store_name"]) == (seller.id, seller.store_name)
    assert payload["document_id"] == document.id
    assert payload["chunk_id"] == document.chunks[0].id
    assert payload["content"] == "One year on laptops."


def test_a_second_run_embeds_nothing(session, indexer):
    add_policy(session)
    add_document(session, f.make_seller(session))
    indexer.sync(session)
    calls = len(indexer.embedder.embedded)
    report = indexer.sync(session)
    assert (report.embedded, report.updated, report.unchanged, report.deleted) == (0, 0, 3, 0)
    assert len(indexer.embedder.embedded) == calls
    assert indexer.store.count() == 3


def test_a_new_policy_version_replaces_the_old_text(session, indexer):
    old = add_policy(session)
    indexer.sync(session)
    old.is_current = False
    session.flush()
    # Section 1 changes, section 2 is gone.
    add_policy(session, body="## 1. المدة\nترجع المنتج خلال 30 يوم.", version="2.0")
    report = indexer.sync(session)
    assert (report.embedded, report.deleted) == (1, 1)
    (payload,) = payloads(indexer)
    assert (payload["version"], payload["content"]) == ("2.0", "ترجع المنتج خلال 30 يوم.")


def test_new_metadata_does_not_embed_again(session, indexer):
    seller = f.make_seller(session)
    add_document(session, seller)
    indexer.sync(session)
    seller.store_name = "Renamed store"
    session.flush()
    report = indexer.sync(session)
    assert (report.embedded, report.updated) == (0, 1)
    assert payloads(indexer)[0]["store_name"] == "Renamed store"


def test_deleted_documents_leave_the_index(session, indexer):
    seller = f.make_seller(session)
    document = add_document(session, seller)
    indexer.sync(session)
    knowledge_svc.delete_document(session, seller.id, document.id)
    assert indexer.sync(session).deleted == 1
    assert indexer.store.count() == 0


def test_indexing_one_document_leaves_the_others_alone(session, indexer):
    first, second = f.make_seller(session), f.make_seller(session)
    a = add_document(session, first)
    b = add_document(session, second)
    indexer.index_document(session, a.id)
    indexer.index_document(session, b.id)
    assert indexer.store.count(document_filter(a.id)) == 1
    knowledge_svc.delete_document(session, first.id, a.id)
    indexer.index_document(session, a.id)  # gone from the database, so gone from the index
    assert [p["store_id"] for p in payloads(indexer)] == [second.id]


def test_the_same_file_in_two_stores_stays_two_points(session, indexer):
    stores = [f.make_seller(session), f.make_seller(session)]
    for seller in stores:
        add_document(session, seller)
    indexer.sync(session)
    assert sorted(p["store_id"] for p in payloads(indexer)) == sorted(s.id for s in stores)


def test_deleted_while_being_embedded_is_not_left_behind(session, indexer):
    seller = f.make_seller(session)
    document = add_document(session, seller)
    embed = indexer.embedder.embed_passages

    def delete_meanwhile(passages):
        knowledge_svc.delete_document(session, seller.id, document.id)
        return embed(passages)

    indexer.embedder.embed_passages = delete_meanwhile
    indexer.index_document(session, document.id)
    assert indexer.store.count() == 0


def test_a_run_stopped_by_the_quota_continues_later(session, indexer):
    add_policy(session)
    add_document(session, f.make_seller(session))
    indexer.embedder.batch_size = 1
    indexer.embedder.fail_after = 2
    with pytest.raises(RateLimitError):
        indexer.sync(session)
    assert indexer.store.count() == 2
    indexer.embedder.fail_after = None
    report = indexer.sync(session)
    assert (report.embedded, report.unchanged) == (1, 2)


def test_removed_text_leaves_even_when_embedding_fails(session, indexer):
    seller = f.make_seller(session)
    document = add_document(session, seller)
    indexer.sync(session)
    knowledge_svc.delete_document(session, seller.id, document.id)
    add_policy(session)
    indexer.embedder.fail_after = 0
    with pytest.raises(RateLimitError):
        indexer.sync(session)
    assert indexer.store.count() == 0


def test_results_larger_than_one_page_are_all_read(session, indexer):
    body = "\n\n".join(f"## {n}. بند\nنص البند رقم {n}." for n in range(1, 301))
    add_policy(session, body=body)
    indexer.sync(session)
    assert len(indexer.store.payloads()) == 300
    assert indexer.sync(session).unchanged == 300


def test_collection_name_changes_with_the_model_and_size():
    assert collection_name("knowledge", "gemini-embedding-2", 768) == (
        "knowledge_gemini-embedding-2_768_v2"
    )
    assert collection_name("k", "org/model:v1", 8) == "k_org-model-v1_8_v2"


# --- through the API -----------------------------------------------------------------------


@pytest.fixture
def api(session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    seller = f.make_seller(session)
    user = session.get(User, seller.user_id)
    token = create_access_token(user.id, user.role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def use(monkeypatch, session, indexer):
    monkeypatch.setattr(indexing, "get_indexer", lambda: indexer)
    monkeypatch.setattr(indexing, "SessionLocal", lambda: nullcontext(session))
    # Running the migrations in-process (conftest) turns existing loggers off.
    monkeypatch.setattr(indexing.logger, "disabled", False)


def upload(api):
    return api.post("/seller/documents", files={"file": ("w.txt", b"One year on laptops.")})


def test_upload_indexes_and_delete_removes(session, indexer, api, monkeypatch):
    use(monkeypatch, session, indexer)
    response = upload(api)
    assert response.status_code == 201, response.text
    assert indexer.store.count() == 1
    assert api.delete(f"/seller/documents/{response.json()['id']}").status_code == 204
    assert indexer.store.count() == 0


def test_upload_succeeds_when_indexing_fails(session, indexer, api, monkeypatch, caplog):
    use(monkeypatch, session, indexer)
    indexer.embedder.fail_after = 0
    response = upload(api)
    assert response.status_code == 201
    assert "Could not index document" in caplog.text
    assert api.get(f"/seller/documents/{response.json()['id']}").status_code == 200


def test_delete_succeeds_when_the_index_is_down(session, indexer, api, monkeypatch, caplog):
    use(monkeypatch, session, indexer)
    document_id = upload(api).json()["id"]

    def down(_):
        raise ConnectionError("qdrant is down")

    monkeypatch.setattr(indexer.store, "delete_document", down)
    assert api.delete(f"/seller/documents/{document_id}").status_code == 204
    assert "Could not remove document" in caplog.text


@pytest.mark.parametrize(("url", "key"), [("", "k"), (None, "k"), ("http://q:6333", None)])
def test_indexing_is_off_until_fully_configured(monkeypatch, url, key):
    monkeypatch.setattr(settings, "qdrant_url", url)
    monkeypatch.setattr(settings, "gemini_api_key", key)
    assert indexing.get_indexer() is None


def test_upload_works_with_indexing_off(session, api, monkeypatch):
    monkeypatch.setattr(settings, "qdrant_url", None)
    assert upload(api).status_code == 201
