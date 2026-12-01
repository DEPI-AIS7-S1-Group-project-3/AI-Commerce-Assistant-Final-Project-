"""The Support Agent reading the vector index: sources, seller documents and who may see them."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from qdrant_client import QdrantClient

from ai_commerce_marketplace.agents.support.tools import STORE_NOTE, ToolContext, call_tool
from ai_commerce_marketplace.rag.vector_store import VectorStore
from ai_commerce_marketplace.services import indexing
from ai_commerce_marketplace.services import knowledge as knowledge_svc
from tests import factories as f
from tests.integration.test_rag_retrieval import DIM, ConceptEmbedder

NOW = datetime.now(UTC)
GUIDE = """# دليل المتجر
## 1. الضمان
مركز ضمان المتجر في الدقي.
## 2. الإرجاع
الإرجاع ترجع خلال 7 أيام فقط.
"""


@pytest.fixture
def indexer(monkeypatch):
    client = QdrantClient(":memory:")
    built = indexing.Indexer(ConceptEmbedder(), VectorStore(client, uuid.uuid4().hex, DIM))
    monkeypatch.setattr(indexing, "get_indexer", lambda: built)
    yield built
    client.close()


def delivered(session, customer, seller):
    order = f.make_order(
        session,
        customer_id=customer.id,
        seller_id=seller.id,
        status="delivered",
        delivered_at=NOW - timedelta(days=10),
        created_at=NOW - timedelta(days=13),
        expected_delivery_at=NOW - timedelta(days=10),
    )
    f.make_order_item(session, order=order)
    return order


@pytest.fixture
def world(session, indexer):
    f.make_policy(
        session,
        title_ar="سياسة الإرجاع",
        body_md="## 1. مهلة الإرجاع\nترجع المنتج خلال 14 يوم.",
    )
    customer = f.make_user(session)
    mine, other = f.make_seller(session), f.make_seller(session)
    knowledge_svc.ingest_document(session, mine.id, "mine.txt", GUIDE.encode())
    knowledge_svc.ingest_document(
        session, other.id, "other.txt", "# ضمان\nضمان المتجر التاني في المعادي.".encode()
    )
    indexer.sync(session)
    return customer, mine, other, delivered(session, customer, mine)


def ask(session, user=None, query="ضمان", **args):
    ctx = ToolContext(session=session, customer_id=user.id if user else None)
    return call_tool(ctx, "policy_search", {"query": query, **args})


def test_without_an_order_only_marketplace_policies_are_read(session, world):
    customer = world[0]
    for user in (None, customer):
        result = ask(session, user)
        assert result["ok"] and "store_documents" not in result and "order" not in result
        assert [s["citation"] for s in result["sections"]] == ["(سياسة الإرجاع، بند 1)"]


def test_an_order_adds_its_sellers_documents_only(session, world):
    customer, mine, _, order = world
    result = ask(session, customer, "ضمان", order_id=order.id, limit=5)
    assert result["store_documents_searched"] is True
    assert {d["file"] for d in result["store_documents"]} == {"mine.txt"}
    first = result["store_documents"][0]
    assert first["store_name"] == mine.store_name
    assert first["citation"] == f"(مستند متجر {mine.store_name}: mine.txt)"
    assert result["note"] == STORE_NOTE


def test_a_store_document_cannot_push_the_platform_rule_out(session, world):
    customer, _, _, order = world
    result = ask(session, customer, "الإرجاع ترجع", order_id=order.id, limit=1)
    assert [s["section_no"] for s in result["sections"]] == [1]
    assert len(result["store_documents"]) == 1


def test_the_orders_return_window_comes_from_the_rules(session, world):
    customer, _, _, order = world
    result = ask(session, customer, "الإرجاع", order_id=order.id)
    assert result["order"]["return_window_days"] == 14  # the document says 7
    assert result["order"]["return_window_source"] == "platform"


def test_another_customers_order_gives_nothing(session, world):
    order = world[3]
    stranger = f.make_user(session)
    result = ask(session, stranger, order_id=order.id)
    assert (result["ok"], result["error"]) == (False, "order_not_found")
    assert "store_documents" not in result


def test_a_visitor_cannot_name_an_order(session, world):
    assert ask(session, order_id=world[3].id)["error"] == "login_required"


@pytest.mark.parametrize("name", ["store_id", "store_ids", "seller_id"])
def test_the_model_cannot_name_a_store(session, world, name):
    result = ask(session, world[0], **{name: world[2].id})
    assert result["error"] == "forbidden_argument"


def test_when_the_index_is_off_it_says_documents_were_not_read(session, world, monkeypatch):
    customer, _, _, order = world
    monkeypatch.setattr(indexing, "get_indexer", lambda: None)
    result = ask(session, customer, "مهلة الإرجاع", order_id=order.id)
    assert result["store_documents_searched"] is False
    assert result["store_documents"] == [] and "note" not in result
    assert result["sections"][0]["citation"] == "(سياسة الإرجاع، بند 1)"
    assert result["sections"][0]["section_title"] == "مهلة الإرجاع"


def test_the_indexed_and_the_fallback_results_have_the_same_shape(session, world, monkeypatch):
    indexed = ask(session, query="مهلة الإرجاع")["sections"][0]
    monkeypatch.setattr(indexing, "get_indexer", lambda: None)
    fallback = ask(session, query="مهلة الإرجاع")["sections"][0]
    assert {k: v for k, v in indexed.items() if k != "score"} == {
        k: v for k, v in fallback.items() if k != "score"
    }
