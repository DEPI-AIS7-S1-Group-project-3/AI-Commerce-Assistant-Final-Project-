"""RAGAS baseline for the Support Agent's answers about the marketplace policies.

    uv run --with ragas==0.4.4 --with openai python -m scripts.ragas_eval
    uv run --with ragas==0.4.4 --with openai python -m scripts.ragas_eval --limit 5 --show

For each answerable question of the retrieval set the real Support Agent answers. The passages
its policy tools returned are the retrieved contexts. RAGAS then scores four things, with an
OpenAI model as the judge (``OPENAI_API_KEY``):

* faithfulness: every claim in the reply is supported by the contexts;
* answer relevancy: the reply answers the question;
* context precision: the useful passages are ranked above the useless ones;
* context recall: the contexts hold what the reference says.

The reference is the text of the policy section the question is labelled with
(``rag/eval/retrieval_questions.json``), not an answer written by hand. The six questions the
policies do not answer are left out: ``retrieval_eval`` and ``support_eval`` already check that
the system admits it does not know.

RAGAS is not a project dependency (it pulls in about 600 MB), so ``uv run --with`` installs it
for this one run. The judge is itself a model: a score is a signal to read the reply behind it
(``--show``), not a measurement to quote to two decimals. Needs a seeded database and a model
key for the agent. With ``QDRANT_URL`` and ``GEMINI_API_KEY`` set the agent searches the vector
index; without them it falls back to keywords, and the script says so.
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ai_commerce_marketplace.agents import runner
from ai_commerce_marketplace.agents.catalog import AGENTS
from ai_commerce_marketplace.agents.router import guards
from ai_commerce_marketplace.agents.support.tools import REGISTRY, ToolContext
from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.llm import LLMClient, LLMError, get_llm_client
from ai_commerce_marketplace.services import indexing, policies

QUESTIONS_FILE = (
    Path(__file__).resolve().parents[1]
    / "src/ai_commerce_marketplace/rag/eval/retrieval_questions.json"
)
METRICS = ("faithfulness", "answer_relevancy", "context_precision", "context_recall")
DEFAULT_JUDGE = "gpt-6.1-terra"  # a judge should not be the cheapest model; override with --judge
DEFAULT_EMBEDDINGS = "text-embedding-3-small"  # only answer relevancy uses it
CONCURRENCY = 4  # judge calls in flight at once


@dataclass
class Row:
    id: int
    question: str
    reply: str = ""
    contexts: list[str] = field(default_factory=list)
    reference: str = ""
    scores: dict[str, float | None] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def contexts_from(tool_results: Sequence[tuple[Any, Mapping[str, Any]]]) -> list[str]:
    """The policy and seller-document passages the agent's tools returned, without repeats."""
    seen: dict[str, None] = {}
    for _, result in tool_results:
        for key in ("sections", "store_documents"):
            for item in result.get(key) or []:
                text = str(item.get("text") or "").strip()
                # The agent sees the citation and section title with the text; so must the judge.
                head = " · ".join(
                    str(item.get(k)) for k in ("citation", "section_title") if item.get(k)
                )
                if text and head:
                    text = f"{head}\n{text}"
                if text:
                    seen.setdefault(text, None)
    return list(seen)


def reference_for(expected: Sequence[str], section_text: Callable[[str, int], str]) -> str:
    """The text of the labelled sections, e.g. ``["shipping:3"]``, joined into one reference."""
    parts = []
    for label in expected:
        slug, _, number = label.partition(":")
        text = section_text(slug, int(number))
        if text:
            parts.append(text.strip())
    return "\n\n".join(parts)


def section_lookup(session: Session) -> Callable[[str, int], str]:
    cache: dict[str, dict[int, str]] = {}

    def lookup(slug: str, number: int) -> str:
        if slug not in cache:
            policy = policies.get_policy(session, slug)
            cache[slug] = {s.no: f"{s.title}\n{s.body}" for s in policy.sections}
        return cache[slug].get(number, "")

    return lookup


def tools_used(tool_results: Sequence[tuple[Any, Mapping[str, Any]]]) -> list[str]:
    """Names of the tools the agent called, in order."""
    return [str(getattr(call, "name", call)) for call, _ in tool_results]


def answer(llm: LLMClient, session: Session, question: str) -> tuple[str, list[str], list[str]]:
    """What a visitor would be told, the passages it was built from and the tools called."""
    now = datetime.now(UTC)
    ctx = ToolContext(session=session, customer_id=None, now=now)
    result = runner.run_agent(llm, AGENTS["support"], ctx, question, today=now.date())
    reply, _ = guards.check_reply(
        result.reply,
        list(result.tool_results),
        question,
        set(REGISTRY),
        action_done=False,
        check_citations=True,
    )
    return reply, contexts_from(result.tool_results), tools_used(result.tool_results)


def collect(
    llm: LLMClient,
    session: Session,
    questions: Sequence[Mapping[str, Any]],
    *,
    delay: float = 0.0,
) -> list[Row]:
    lookup = section_lookup(session)
    rows: list[Row] = []
    for number, q in enumerate(questions):
        row = Row(q["id"], q["question"], reference=reference_for(q["expected"], lookup))
        if number and delay:
            time.sleep(delay)
        tools: list[str] = []
        try:
            row.reply, row.contexts, tools = answer(llm, session, row.question)
        except LLMError as e:
            row.errors.append(f"agent: {e.code}: {str(e)[:100]}")
        if not row.errors and not row.contexts:
            # Say what the agent did instead, so the reason is in the output and not a guess.
            called = ", ".join(tools) or "no tool"
            reply = row.reply[:160]
            row.errors.append(
                f"agent: no policy passage was retrieved (called: {called}; reply: {reply!r})"
            )
        rows.append(row)
    return rows


def mean(values: Sequence[float | None]) -> float | None:
    real = [v for v in values if v is not None]
    return statistics.fmean(real) if real else None


def summarize(rows: Sequence[Row]) -> dict[str, dict[str, float | int | None]]:
    """Per metric: mean, lowest score, and how many questions got a score."""
    out: dict[str, dict[str, float | int | None]] = {}
    for metric in METRICS:
        values = [r.scores.get(metric) for r in rows]
        real = [v for v in values if v is not None]
        out[metric] = {
            "mean": mean(values),
            "min": min(real) if real else None,
            "scored": len(real),
        }
    return out


def table(rows: Sequence[Row]) -> str:
    def cell(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.2f}"

    lines = [f"{'metric':<20} {'mean':>6} {'min':>6} {'scored':>7}"]
    for metric, s in summarize(rows).items():
        lines.append(
            f"{metric:<20} {cell(s['mean']):>6} {cell(s['min']):>6} {s['scored']:>4}/{len(rows)}"
        )
    return "\n".join(lines)


def weakest(rows: Sequence[Row], count: int = 5) -> list[Row]:
    """The questions with the lowest average score, to read first."""
    scored = [(mean(list(r.scores.values())), r) for r in rows if r.scores]
    scored = [(m, r) for m, r in scored if m is not None]
    return [r for _, r in sorted(scored, key=lambda pair: pair[0])[:count]]


async def score(rows: list[Row], judge: str, embedding_model: str, api_key: str) -> None:
    """Fill ``row.scores`` with RAGAS. A metric that fails for one question leaves ``None``."""
    from openai import AsyncOpenAI
    from ragas.embeddings.base import embedding_factory
    from ragas.llms.base import llm_factory
    from ragas.metrics.collections import (
        AnswerRelevancy,
        ContextPrecision,
        ContextRecall,
        Faithfulness,
    )

    client = AsyncOpenAI(api_key=api_key)
    # Reasoning models spend max_tokens on hidden thinking; RAGAS's default of 1024 cuts the
    # structured answer short.
    llm = llm_factory(judge, client=client, max_tokens=4096)
    embeddings = embedding_factory("openai", model=embedding_model, client=client)
    faithfulness = Faithfulness(llm=llm)
    relevancy = AnswerRelevancy(llm=llm, embeddings=embeddings)
    precision = ContextPrecision(llm=llm)
    recall = ContextRecall(llm=llm)
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(row: Row, name: str, call: Any) -> None:
        async with gate:
            try:
                row.scores[name] = float((await call).value)
            except Exception as e:  # a judge failure must not stop the other questions
                row.scores[name] = None
                row.errors.append(f"{name}: {type(e).__name__}: {str(e)[:100]}")

    jobs = []
    for row in rows:
        if row.errors and not row.contexts:
            continue  # nothing was answered, so there is nothing to score
        jobs += [
            one(row, "faithfulness", faithfulness.ascore(row.question, row.reply, row.contexts)),
            one(row, "answer_relevancy", relevancy.ascore(row.question, row.reply)),
            one(
                row,
                "context_precision",
                precision.ascore(row.question, row.reference, row.contexts),
            ),
            one(row, "context_recall", recall.ascore(row.question, row.contexts, row.reference)),
        ]
    await asyncio.gather(*jobs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--judge", default=DEFAULT_JUDGE, help="OpenAI model that judges")
    parser.add_argument("--embeddings", default=DEFAULT_EMBEDDINGS, help="OpenAI embedding model")
    parser.add_argument("--limit", type=int, help="only the first N questions")
    parser.add_argument("--ids", type=int, nargs="+", help="only these questions")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between agent runs")
    parser.add_argument("--show", action="store_true", help="print the weakest replies")
    parser.add_argument("--out", type=Path, help="write every row to this JSON file")
    args = parser.parse_args()

    if not settings.openai_api_key:
        print("Set OPENAI_API_KEY in .env: the judge is an OpenAI model", file=sys.stderr)
        return 1
    try:
        import ragas  # noqa: F401
    except ImportError:
        print(
            "RAGAS is not installed. Run:\n"
            "  uv run --with ragas==0.4.4 --with openai python -m scripts.ragas_eval",
            file=sys.stderr,
        )
        return 1

    questions = [q for q in json.loads(QUESTIONS_FILE.read_text(encoding="utf-8")) if q["expected"]]
    if args.ids:
        questions = [q for q in questions if q["id"] in args.ids]
    if args.limit:
        questions = questions[: args.limit]

    if indexing.get_indexer() is None:
        print("Vector index is off: the agent searches the policies by keywords.\n")
    with SessionLocal() as session:
        rows = collect(get_llm_client(), session, questions, delay=args.delay)

    answered = [r for r in rows if r.contexts and not r.errors]
    print(f"{len(answered)} of {len(rows)} questions were answered with retrieved passages")
    asyncio.run(score(rows, args.judge, args.embeddings, settings.openai_api_key))

    print(f"\njudge={args.judge}\n{table(rows)}")
    if args.show:
        for row in weakest(rows):
            print(f"\nq{row.id} {row.question}\n  scores: {row.scores}\n  reply: {row.reply}")
    problems = [(r.id, e) for r in rows for e in r.errors]
    for number, text in problems:
        print(f"  q{number}: {text}")
    if args.out:
        args.out.write_text(
            json.dumps([r.__dict__ for r in rows], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return 0 if answered else 1


if __name__ == "__main__":
    # Windows consoles default to a code page that cannot print Arabic.
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
