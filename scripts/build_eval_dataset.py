"""Build one evaluation dataset from the per-agent case files.

Each agent keeps its own cases next to its code, and its own script or test runs them. This
collects every case into ``evals/dataset.json``: one list, one shape, with the original fields
kept under ``data``. Reports read that file; the runners still read their own files.

    uv run python -m scripts.build_eval_dataset          # write evals/dataset.json
    uv run python -m scripts.build_eval_dataset --check  # fail if the file is out of date

Run it again after changing any source file. The test in tests/unit fails when they differ.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "evals" / "dataset.json"

# suite name -> (source file, the field that holds the question)
SOURCES: dict[str, tuple[str, str]] = {
    "order_actions": (
        "src/ai_commerce_marketplace/agents/order_actions/eval/questions.json",
        "question",
    ),
    "planner": ("src/ai_commerce_marketplace/agents/router/eval/plans.json", "message"),
    "router": ("src/ai_commerce_marketplace/agents/router/eval/messages.json", "message"),
    "retrieval": ("src/ai_commerce_marketplace/rag/eval/retrieval_questions.json", "question"),
    "seller": ("src/ai_commerce_marketplace/agents/seller/eval/questions.json", "question"),
    "shopping": ("src/ai_commerce_marketplace/agents/shopping/eval/questions.json", "question"),
    "support_answers": (
        "src/ai_commerce_marketplace/agents/support/eval/answer_cases.json",
        "question",
    ),
    "support_questions": (
        "src/ai_commerce_marketplace/agents/support/eval/questions.json",
        "question",
    ),
}


def build() -> dict[str, Any]:
    """The whole dataset as a dict, with cases in suite order and then by their own id."""
    cases: list[dict[str, Any]] = []
    for suite, (path, text_field) in SOURCES.items():
        source = ROOT / path
        entries = json.loads(source.read_text(encoding="utf-8"))
        for entry in sorted(entries, key=lambda e: e["id"]):
            cases.append(
                {
                    "key": f"{suite}:{entry['id']}",
                    "suite": suite,
                    "source": path,
                    "input": entry[text_field],
                    "data": entry,
                }
            )
    keys = [c["key"] for c in cases]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate case keys across the source files")
    return {"version": 1, "count": len(cases), "cases": cases}


def render(dataset: dict[str, Any]) -> str:
    return json.dumps(dataset, ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if the file is out of date")
    args = parser.parse_args(argv)

    text = render(build())
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != text:
            print(f"{OUTPUT} is out of date: run uv run python -m scripts.build_eval_dataset")
            return 1
        print(f"{OUTPUT} is up to date")
        return 0

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT.relative_to(ROOT)}: {build()['count']} cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
