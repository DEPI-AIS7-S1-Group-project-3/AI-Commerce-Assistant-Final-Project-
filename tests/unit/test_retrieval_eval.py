"""The scoring of the retrieval evaluation, and the question set itself."""

import json

import pytest
from scripts.retrieval_eval import (
    QUESTIONS_FILE,
    Answer,
    CachedQuestions,
    Paced,
    score,
    threshold_advice,
)

from ai_commerce_marketplace.llm.errors import RateLimitError
from ai_commerce_marketplace.services.policies import split_sections

QUESTIONS = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))
ROOT = QUESTIONS_FILE.parents[4]


def test_every_expected_section_exists():
    policies = json.loads((ROOT / "data/raw/policies.json").read_text(encoding="utf-8"))
    sections = {f"{p['slug']}:{s.no}" for p in policies for s in split_sections(p["body_md"])}
    for q in QUESTIONS:
        assert set(q["expected"]) <= sections, q
    assert len({q["id"] for q in QUESTIONS}) == len(QUESTIONS)
    assert len({q["question"] for q in QUESTIONS}) == len(QUESTIONS)


def test_scores():
    questions = [
        {"expected": ["a:1"]},
        {"expected": ["b:2"]},
        {"expected": ["c:3"]},
        {"expected": []},
    ]
    answers = [Answer(("a:1",)), Answer(("x:1", "b:2")), Answer(()), Answer(())]
    result = score(questions, answers)
    assert result.hit1 == pytest.approx(1 / 3)
    assert result.hit3 == pytest.approx(2 / 3)
    assert result.mrr == pytest.approx(0.5)
    assert result.empty_when_unanswerable == 1


@pytest.mark.parametrize(
    ("unanswerable", "expected"), [(0.4, "RAG_MIN_SIMILARITY=0.60"), (0.9, "They overlap")]
)
def test_threshold_advice(unanswerable, expected):
    questions = [{"expected": ["a:1"]}, {"expected": []}]
    answers = [Answer(("a:1",), 0.8), Answer(("a:1",), unanswerable)]
    assert expected in threshold_advice(questions, answers)


def test_a_question_is_embedded_once_and_rate_limits_are_waited_out():
    calls, waits = [], []

    class Embedder:
        model = "m"

        def embed_query(self, question):
            calls.append(question)
            if len(calls) == 1:
                raise RateLimitError("slow down")
            return [1.0]

    cached = CachedQuestions(Embedder(), sleep=waits.append)
    assert cached.embed_query("q") == cached.embed_query("q") == [1.0]
    assert (len(calls), len(waits), cached.model) == (2, 1, "m")


def test_the_rerank_calls_are_paced_and_passed_through():
    waits = []

    class Inner:
        def order(self, question, passages):
            return [1, 0]

    paced = Paced(Inner(), 4.0, sleep=waits.append)
    assert paced.order("q", [("a", "x"), ("b", "y")]) == [1, 0]
    assert paced.order("q", [("a", "x"), ("b", "y")]) == [1, 0]
    assert waits == [4.0, 4.0]
    assert Paced(Inner(), 0, sleep=waits.append).order("q", []) == [1, 0]
    assert waits == [4.0, 4.0]  # no delay: no wait


def test_an_answer_says_whether_it_was_really_reranked():
    assert Answer(("a:1",)).reranked is False
    assert Answer(("a:1",), reranked=True).reranked is True
