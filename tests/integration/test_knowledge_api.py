"""Uploading store documents through the API, and keeping stores apart."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from ai_commerce_marketplace.api.main import create_app
from ai_commerce_marketplace.core.config import Settings, settings
from ai_commerce_marketplace.core.security import create_access_token
from ai_commerce_marketplace.database.models import KnowledgeChunk, KnowledgeDocument, User
from ai_commerce_marketplace.database.session import get_session
from ai_commerce_marketplace.rag.metadata import chunk_payload
from tests import factories as f
from tests.rag_files import make_docx, make_pdf

URL = "/seller/documents"
TEXT = "# سياسة الإرجاع\n\n## 1. المدة\nترجع المنتج خلال 14 يوم.".encode()


@pytest.fixture
def client(session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def auth(user):
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


def new_store(session):
    seller = f.make_seller(session)
    return seller, auth(session.get(User, seller.user_id))


@pytest.fixture
def store(session):
    return new_store(session)


@pytest.fixture
def other_store(session):
    return new_store(session)


def upload(client, headers, name="returns.txt", data=TEXT, **form):
    return client.post(URL, headers=headers, files={"file": (name, data)}, data=form)


def test_upload_returns_chunks_with_metadata(client, store):
    seller, headers = store
    response = upload(client, headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["store_id"] == seller.id
    assert body["store_name"] == seller.store_name
    assert (body["filename"], body["file_type"], body["chunk_count"]) == ("returns.txt", "txt", 1)
    chunk = body["chunks"][0]
    assert chunk["content"] == "ترجع المنتج خلال 14 يوم."
    assert chunk["section_title"] == "سياسة الإرجاع > 1. المدة"
    assert (chunk["section_no"], chunk["policy_type"], chunk["language"]) == (1, "returns", "ar")


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("a.docx", make_docx([("Heading 1", "Warranty"), ("Normal", "One year.")])),
        ("a.pdf", make_pdf([[(16, "Warranty"), (11, "One year.")]])),
    ],
)
def test_upload_docx_and_pdf(client, store, name, data):
    body = upload(client, store[1], name, data).json()
    assert body["chunks"][0]["content"] == "One year."
    assert body["chunks"][0]["policy_type"] == "warranty"
    assert body["page_count"] == (1 if name.endswith("pdf") else None)


def test_chosen_policy_type_is_saved(client, store):
    body = upload(client, store[1], policy_type="payment").json()
    assert body["policy_type"] == "payment"
    assert {c["policy_type"] for c in body["chunks"]} == {"payment"}


def test_unknown_policy_type_is_rejected(client, store):
    assert upload(client, store[1], policy_type="nope").status_code == 422


def test_payload_carries_the_store_and_the_source(client, session, store):
    seller, headers = store
    upload(client, headers)
    doc = session.scalars(select(KnowledgeDocument)).one()
    payload = chunk_payload(doc, doc.chunks[0], seller.store_name)
    assert payload["store_id"] == seller.id
    assert payload["store_name"] == seller.store_name
    assert payload["source"] == "returns.txt"
    assert payload["policy_type"] == "returns"
    assert payload["chunk_id"] == doc.chunks[0].id


def test_same_file_twice_is_a_conflict_but_another_store_may_have_it(client, store, other_store):
    first = upload(client, store[1]).json()
    again = upload(client, store[1], name="renamed.txt")
    assert again.status_code == 409
    assert again.json()["code"] == "duplicate_document"
    assert again.json()["details"] == {"document_id": first["id"]}
    assert upload(client, other_store[1]).status_code == 201


def test_a_store_never_sees_or_deletes_another_stores_document(client, session, store, other_store):
    doc_id = upload(client, store[1]).json()["id"]
    theirs = other_store[1]
    assert client.get(URL, headers=theirs).json() == []
    for call in (client.get, client.delete):
        response = call(f"{URL}/{doc_id}", headers=theirs)
        assert (response.status_code, response.json()["code"]) == (404, "document_not_found")
    assert session.get(KnowledgeDocument, doc_id) is not None


def test_store_cannot_be_chosen_by_the_caller(client, store, other_store):
    body = upload(client, store[1], store_id=str(other_store[0].id)).json()
    assert body["store_id"] == store[0].id


def test_list_get_delete(client, session, store):
    headers = store[1]
    first = upload(client, headers).json()
    second = upload(client, headers, "b.txt", b"Free shipping.").json()
    listed = client.get(URL, headers=headers).json()
    assert [d["id"] for d in listed] == [second["id"], first["id"]]
    assert "chunks" not in listed[0]
    assert client.get(f"{URL}/{first['id']}", headers=headers).json() == first
    assert client.delete(f"{URL}/{first['id']}", headers=headers).status_code == 204
    assert client.get(f"{URL}/{first['id']}", headers=headers).status_code == 404
    left = session.scalar(
        select(func.count())
        .select_from(KnowledgeChunk)
        .where(KnowledgeChunk.document_id == first["id"])
    )
    assert left == 0
    assert upload(client, headers).status_code == 201  # can be uploaded again


def test_only_sellers(client, session):
    assert client.get(URL).status_code == 401
    assert upload(client, {}).status_code == 401
    customer = auth(f.make_user(session))
    assert upload(client, customer).status_code == 403
    assert client.get(URL, headers=customer).status_code == 403


@pytest.mark.parametrize(
    ("name", "data", "status", "code"),
    [
        ("a.png", b"\x89PNG", 415, "unsupported_file_type"),
        ("a.txt", b"", 422, "empty_document"),
        ("a.pdf", b"%PDF-1.4 junk", 422, None),
    ],
)
def test_bad_files(client, session, store, name, data, status, code):
    response = upload(client, store[1], name, data)
    assert response.status_code == status, response.text
    if code:
        assert response.json()["code"] == code
    assert session.scalar(select(func.count()).select_from(KnowledgeDocument)) == 0


def test_size_limit(client, store, monkeypatch):
    monkeypatch.setattr(settings, "rag_max_file_mb", 1)
    response = upload(client, store[1], data=b"a " * (512 * 1024 + 1))
    assert (response.status_code, response.json()["code"]) == (413, "file_too_large")


def test_document_limit(client, store, monkeypatch):
    monkeypatch.setattr(settings, "rag_max_documents_per_store", 1)
    upload(client, store[1])
    response = upload(client, store[1], "b.txt", b"other")
    assert (response.status_code, response.json()["code"]) == (409, "document_limit")


def test_path_in_filename_is_dropped(client, store):
    body = upload(client, store[1], name="..\\..\\etc/pass\twd.txt").json()
    assert "/" not in body["filename"] and "\\" not in body["filename"]
    assert body["filename"].endswith(".txt")


def test_missing_file(client, store):
    assert client.post(URL, headers=store[1]).status_code == 422


def test_overlap_setting_is_validated():
    with pytest.raises(ValueError):
        Settings(database_url="x", rag_chunk_size=200, rag_chunk_overlap=100)
