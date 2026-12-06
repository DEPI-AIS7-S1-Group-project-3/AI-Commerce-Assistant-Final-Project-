"""Compare the ways of finding a policy section on a fixed set of questions.

    uv run python -m scripts.retrieval_eval           # summary
    uv run python -m scripts.retrieval_eval --misses  # also every question that missed
    uv run python -m scripts.retrieval_eval --rerank --delay 4   # also semantic/hybrid + LLM rerank

Needs a seeded database, Qdrant and GEMINI_API_KEY. It brings the index up to date first.
``--rerank`` also needs an LLM key (one call per question and method, 76 in all): it adds
``semantic+rerank`` and ``hybrid+rerank``, where the LLM reorders the 8 best passages
(services/rerank.py). A search where the model failed keeps its first order, and the count of
searches that were really reranked is printed, so a partly failed run cannot pass as a full one.

Methods: ``current`` is the Support Agent's keyword search; ``keyword``, ``semantic`` and
``hybrid`` run on the vector index. hit@1 and hit@3: a right section is first, or in the first
three. MRR: the average of 1/position of the first right section (0 when not in the first 5).

The set is small, covers the marketplace policies only and was written by one person who knew
the policy texts. Use it to compare methods, not as a measure of quality with real customers.
"""

import argparse
import json
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from sqlalchemy.orm import Session

from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.llm import get_llm_client
from ai_commerce_marketplace.llm.errors import LLMError, RateLimitError
from ai_commerce_marketplace.rag.embeddings import Embedder
from ai_commerce_marketplace.services import indexing, retrieval
from ai_commerce_marketplace.services.policy_search import search_policies
from ai_commerce_marketplace.services.rerank import LLMReranker, Passage, Reranker

QUESTIONS_FILE = (
    Path(__file__).resolve().parents[1]
    / "src/ai_commerce_marketplace/rag/eval/retrieval_questions.json"
)
DEPTH = 5
RATE_LIMIT_WAIT_S = 30.0


@dataclass(frozen=True)
class Answer:
    sections: tuple[str, ...]  # "slug:number", best first
    top_similarity: float | None = None
    reranked: bool = False  # the LLM really reordered this result


@dataclass(frozen=True)
class Scores:
    hit1: float
    hit3: float
    mrr: float
    empty_when_unanswerable: int


def rank_of(sections: Sequence[str], expected: Sequence[str]) -> int | None:
    """Position (from 1) of the first right section."""
    return next((n for n, s in enumerate(sections, start=1) if s in expected), None)


def score(questions: Sequence[dict], answers: Sequence[Answer]) -> Scores:
    ranks = [
        rank_of(a.sections[:DEPTH], q["expected"])
        for q, a in zip(questions, answers, strict=True)
        if q["expected"]
    ]
    empty = sum(
        not a.sections for q, a in zip(questions, answers, strict=True) if not q["expected"]
    )
    total = len(ranks) or 1
    return Scores(
        hit1=sum(r == 1 for r in ranks) / total,
        hit3=sum(r is not None and r <= 3 for r in ranks) / total,
        mrr=sum(1 / r for r in ranks if r) / total,
        empty_when_unanswerable=empty,
    )


def threshold_advice(questions: Sequence[dict], answers: Sequence[Answer]) -> str:
    """Whether one similarity limit separates answerable questions from the others."""
    good, bad = [], []
    for q, a in zip(questions, answers, strict=True):
        if a.top_similarity is None:
            continue
        if not q["expected"]:
            bad.append(a.top_similarity)
        elif rank_of(a.sections[:1], q["expected"]):
            good.append(a.top_similarity)
    if not good or not bad:
        return "Not enough data to suggest RAG_MIN_SIMILARITY."
    lines = [
        f"Top similarity, answered correctly: min={min(good):.3f} "
        f"median={statistics.median(good):.3f}",
        f"Top similarity, no answer exists:   max={max(bad):.3f} "
        f"median={statistics.median(bad):.3f}",
    ]
    if min(good) > max(bad):
        lines.append(f"They separate: RAG_MIN_SIMILARITY={(min(good) + max(bad)) / 2:.2f}")
    else:
        lines.append("They overlap: no single RAG_MIN_SIMILARITY separates them on this set.")
    return "\n".join(lines)


class CachedQuestions:
    """Embeds each question once, and waits out a per-minute rate limit."""

    def __init__(self, embedder: Embedder, sleep: Callable[[float], None] = time.sleep):
        self._embedder = embedder
        self._sleep = sleep
        self._cache: dict[str, list[float]] = {}

    def __getattr__(self, name: str):
        return getattr(self._embedder, name)

    def embed_query(self, question: str) -> list[float]:
        if question not in self._cache:
            for _ in range(3):
                try:
                    self._cache[question] = self._embedder.embed_query(question)
                    break
                except RateLimitError:
                    print(f"rate limit: waiting {RATE_LIMIT_WAIT_S:.0f}s", file=sys.stderr)
                    self._sleep(RATE_LIMIT_WAIT_S)
            else:
                self._cache[question] = self._embedder.embed_query(question)
        return self._cache[question]


def current_search(session: Session, question: str) -> Answer:
    hits = search_policies(session, question, DEPTH)
    return Answer(tuple(f"{h.doc.slug}:{h.doc.no}" for h in hits))


class Paced:
    """A reranker that waits between calls, for a free-tier quota."""

    def __init__(self, inner: Reranker, delay: float, sleep: Callable[[float], None] = time.sleep):
        self.inner, self.delay, self._sleep = inner, delay, sleep

    def order(self, question: str, passages: Sequence[Passage]) -> list[int] | None:
        if self.delay:
            self._sleep(self.delay)
        return self.inner.order(question, passages)


def index_search(
    session: Session,
    question: str,
    mode: retrieval.SearchMode,
    reranker: Reranker | None = None,
) -> Answer:
    result = retrieval.search(session, question, limit=DEPTH, mode=mode, reranker=reranker)
    if result.degraded:
        # Scores of a fallback under this method's name would be false.
        raise RuntimeError(f"{mode} search was degraded ({result.mode}); see the log above")
    similarities = [h.similarity for h in result.hits if h.similarity is not None]
    return Answer(
        tuple(f"{h.source}:{h.section_no}" for h in result.hits),
        max(similarities, default=None),
        result.reranked,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--misses", action="store_true", help="list the questions that missed")
    parser.add_argument("--rerank", action="store_true", help="also run the LLM reranker")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between rerank calls")
    args = parser.parse_args()
    questions = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))

    indexer = indexing.get_indexer()
    if indexer is None:
        print("Indexing is off: set QDRANT_URL and GEMINI_API_KEY in .env", file=sys.stderr)
        return 1
    indexer.embedder = CachedQuestions(indexer.embedder)

    results: dict[str, list[Answer]] = {}
    llm_reranker: LLMReranker | None = None
    try:
        with SessionLocal() as session:
            indexer.sync(session)
            results["current"] = [current_search(session, q["question"]) for q in questions]
            for mode in retrieval.SearchMode:
                results[mode.value] = [
                    index_search(session, q["question"], mode) for q in questions
                ]
            if args.rerank:
                llm_reranker = LLMReranker(get_llm_client())
                reranker = Paced(llm_reranker, args.delay)
                for mode in (retrieval.SearchMode.SEMANTIC, retrieval.SearchMode.HYBRID):
                    results[f"{mode.value}+rerank"] = [
                        index_search(session, q["question"], mode, reranker) for q in questions
                    ]
    except (LLMError, ResponseHandlingException, UnexpectedResponse, RuntimeError) as e:
        print(f"Evaluation stopped: {e}", file=sys.stderr)
        return 1

    answerable = sum(bool(q["expected"]) for q in questions)
    unanswerable = len(questions) - answerable
    print(f"{answerable} answerable questions, {unanswerable} with no answer in the policies")
    print(f"{'method':<16} {'hit@1':>6} {'hit@3':>6} {'MRR':>6}  empty when no answer")
    for name, answers in results.items():
        s = score(questions, answers)
        note = ""
        if name.endswith("+rerank"):
            done = sum(a.reranked for a in answers)
            note = f"  reranked {done}/{len(answers)}"
        print(
            f"{name:<16} {s.hit1:>6.0%} {s.hit3:>6.0%} {s.mrr:>6.2f}  "
            f"{s.empty_when_unanswerable}/{unanswerable}{note}"
        )
    if llm_reranker is not None:
        outcomes = ", ".join(f"{k} {v}" for k, v in sorted(llm_reranker.outcomes.items()))
        print(
            f"rerank answers: {outcomes or 'none'}  (ok = used; anything else = first order kept)"
        )
        if llm_reranker.sample:
            print(f"  an unusable answer looked like: {llm_reranker.sample!r}")
    print()
    print(threshold_advice(questions, results["semantic"]))

    if args.misses:
        for name, answers in results.items():
            print(f"\n--- {name}: right section not first")
            for q, a in zip(questions, answers, strict=True):
                if q["expected"] and rank_of(a.sections[:1], q["expected"]) is None:
                    got = ", ".join(a.sections[:3]) or "nothing"
                    print(f"q{q['id']} {q['question']}\n    want {q['expected']}  got {got}")
    return 0


if __name__ == "__main__":
    # Windows consoles default to a code page that cannot print Arabic.
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
