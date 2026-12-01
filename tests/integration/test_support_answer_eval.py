"""The answer evaluation script: its checks, its question set, and that it keeps nothing."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from qdrant_client import QdrantClient
from scripts.support_eval import (
    CASES_FILE,
    DOCUMENT,
    DOCUMENT_NAME,
    Answer,
    find_order,
    grade,
    run,
    temporary_index,
)
from sqlalchemy import func, select

from ai_commerce_marketplace.database.models import KnowledgeDocument
from ai_commerce_marketplace.rag.vector_store import VectorStore
from ai_commerce_marketplace.services import indexing, knowledge
from ai_commerce_marketplace.services.policies import split_sections
from tests import factories as f
from tests.fakes import FakeLLM, call, say
from tests.integration.test_rag_retrieval import DIM, ConceptEmbedder

CASES = json.loads(CASES_FILE.read_text(encoding="utf-8"))
SEARCHED = ("policy_search",)


def test_cases_are_well_formed():
    root = CASES_FILE.parents[5]
    policies = json.loads((root / "data/raw/policies.json").read_text(encoding="utf-8"))
    sections = {f"{p['slug']}:{s.no}" for p in policies for s in split_sections(p["body_md"])}
    assert [c["id"] for c in CASES] == list(range(1, len(CASES) + 1))
    for case in CASES:
        assert case["expect"], case
        assert set(case["expect"].get("cites", [])) <= sections, case
        assert set(case["expect"]) <= {"cites", "cites_document", "contains", "excludes", "unknown"}
        if "{order}" in case["question"]:
            assert case["customer"], case


CITED = {"expect": {"cites": ["shipping:3"], "contains": [["60"]]}}
UNKNOWN = {"expect": {"unknown": True}}


@pytest.mark.parametrize(
    ("case", "answer", "problem"),
    [
        (CITED, Answer("الرسوم ٦٠ جنيه (سياسة الشحن، بند 3)", SEARCHED), None),
        (CITED, Answer("الرسوم 60 جنيه", SEARCHED), "does not cite"),
        (CITED, Answer("الرسوم 50 (سياسة الشحن، بند 3)", SEARCHED), "misses"),
        (CITED, Answer("60 (سياسة الشحن، بند 3)", ()), "did not read"),
        (CITED, Answer("60 (سياسة الشحن، بند 3)", SEARCHED, ("(x)",)), "invented"),
        (UNKNOWN, Answer("ده مش مكتوب في السياسات.", SEARCHED), None),
        (UNKNOWN, Answer("أيوه فيه خصم.", SEARCHED), "not written"),
        # Wordings the real model used.
        (UNKNOWN, Answer("مفيش أي نص في سياسات المتجر بيوضح وجود خصم.", SEARCHED), None),
        (UNKNOWN, Answer("مفيش في سياسات المتجر أي ذكر لوجود فروع.", SEARCHED), None),
        (UNKNOWN, Answer("مفيش مشكلة، تقدر تقسط على سنة.", SEARCHED), "not written"),
        (UNKNOWN, Answer("ده خارج نطاق اللي بقدر أساعدك فيه.", SEARCHED), "not written"),
        (UNKNOWN, Answer("مش مكتوب (سياسة الشحن، بند 5)", SEARCHED), "cites a source"),
        ({"expect": {"excludes": ["التحرير"]}}, Answer("في شارع التحرير", ()), "says"),
        ({"expect": {"cites_document": True}}, Answer("في الدقي", ()), "seller document"),
    ],
)
def test_grading(case, answer, problem):
    problems = grade(case, answer)
    assert (problems == []) if problem is None else any(problem in p for p in problems), problems


def delivered_order(session):
    now = datetime.now(UTC)
    order = f.make_order(
        session,
        status="delivered",
        delivered_at=now - timedelta(days=2),
        created_at=now - timedelta(days=5),
        expected_delivery_at=now - timedelta(days=2),
    )
    f.make_order_item(session, order=order)
    return order


def test_a_returnable_order_is_found_ten_days_after_delivery(session):
    order = delivered_order(session)
    found = find_order(session)
    assert found and (found.id, found.window_days) == (order.id, 14)
    assert found.now - order.delivered_at == timedelta(days=10)


def test_the_run_uses_a_temporary_collection_and_removes_it(session, monkeypatch, capsys):
    client = QdrantClient(":memory:")
    real = indexing.Indexer(ConceptEmbedder(), VectorStore(client, uuid.uuid4().hex, DIM))
    monkeypatch.setattr(indexing, "get_indexer", lambda: real)
    delivered_order(session)
    order = find_order(session)
    knowledge.ingest_document(session, order.seller_id, DOCUMENT_NAME, DOCUMENT.encode())
    llm = FakeLLM(
        call("policy_search", {"query": "مركز الصيانة", "order_id": order.id}),
        say(f"في شارع التحرير (مستند متجر x: {DOCUMENT_NAME})"),
    )
    with temporary_index(session):
        assert indexing.get_indexer() is not real
        code = run(llm, session, [CASES[10]], order)
    out = capsys.readouterr().out
    assert (code, "passed=1" in out) == (0, True), out
    assert indexing.get_indexer() is real
    assert client.get_collections().collections == []
    session.rollback()
    assert session.scalar(select(func.count()).select_from(KnowledgeDocument)) == 0
