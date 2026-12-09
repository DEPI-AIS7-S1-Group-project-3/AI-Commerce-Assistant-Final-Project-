"""Run Seller Agent evaluation questions through the full agent with a real LLM.

Usage:
    uv run python -m scripts.seller_llm_eval
    uv run python -m scripts.seller_llm_eval --limit 8
    uv run python -m scripts.seller_llm_eval --start 5 --limit 4

Checks:
    1. Expected tool selection and order.
    2. Exact tool arguments.
    3. Actual tool results against expected values.
    4. Expected numbers in the final answer.
    5. Forbidden argument rejection.
    6. No unsupported causal claims when requested.

Seed the database first using:
    --anchor-date 2026-11-04T12:00:00
"""

import argparse
import json
import re
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ai_commerce_marketplace.agents.seller.graph import run_agent
from ai_commerce_marketplace.agents.seller.tools import ToolContext
from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.llm import get_llm_client

QUESTIONS = Path("src/ai_commerce_marketplace/agents/seller/eval/questions.json")
TODAY = date(2026, 11, 4)

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
WORDS = {"2": ["طلبين", "اتنين"]}

# Common explicit causal-claim expressions in Arabic and English.
CAUSE_PATTERNS = [
    r"السبب(?:\s+الرئيسي)?\s+(?:هو|يرجع|يعود)",
    r"بسبب",
    r"يرجع(?:\s+ذلك)?\s+إلى",
    r"يعود(?:\s+ذلك)?\s+إلى",
    r"ناتج(?:ة)?\s+عن",
    r"أدّى?\s+(?:ذلك\s+)?إلى",
    r"نتيجة\s+ل",
    r"because of",
    r"due to",
    r"caused by",
    r"the cause is",
    r"resulted from",
]


def normalize_number_text(value: str) -> str:
    """Normalize digits and common formatting separators."""
    value = value.translate(AR_DIGITS)

    for char in ("\u00a0", "\u202f", "\u2009", "\u2007"):
        value = value.replace(char, "")

    return value.replace(",", "").replace("٬", "").replace("٫", ".").replace(" ", "")


def has_number(answer: str, n: str) -> bool:
    """Check numbers while ignoring formatting spaces and separators."""
    text = normalize_number_text(answer)
    normalized_number = normalize_number_text(n)

    if normalized_number in text:
        return True

    return any(word in answer for word in WORDS.get(n, []))


def claims_cause(answer: str) -> list:
    """Return causal expressions and their surrounding sentences.

    This is a lightweight text check, not a semantic judge.
    """
    matches = []

    for pattern in CAUSE_PATTERNS:
        for match in re.finditer(
            pattern,
            answer,
            flags=re.IGNORECASE,
        ):
            prefix = answer[max(0, match.start() - 40) : match.start()]

            # Ignore directly negated expressions such as:
            # "مش بسبب" or "ليس بسبب".
            if re.search(
                r"(?:مش|ليس|ليست|لا|لم|ما|غير)\s*$",
                prefix,
            ):
                continue

            # Find the beginning of the sentence.
            start_candidates = [
                answer.rfind(marker, 0, match.start()) for marker in [".", "\n", "!", "؟", "؛"]
            ]

            start = max(start_candidates) + 1

            # Find the end of the sentence.
            end_candidates = [
                pos
                for marker in [".", "\n", "!", "؟", "؛"]
                if (pos := answer.find(marker, match.end())) != -1
            ]

            end = min(end_candidates) if end_candidates else len(answer)

            matches.append(
                {
                    "pattern": pattern,
                    "expression": match.group(),
                    "sentence": answer[start:end].strip(),
                }
            )

    return matches


def get_nested_value(data: dict, path: str):
    """Read nested values using dot notation, e.g. revenue.delta."""
    value = data

    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return None

        value = value[key]

    return value


def values_equal(actual, expected) -> bool:
    """Compare values while allowing numeric strings and numbers."""
    if actual == expected:
        return True

    if isinstance(actual, bool) or isinstance(expected, bool):
        return False

    try:
        return Decimal(str(actual)) == Decimal(str(expected))
    except (InvalidOperation, ValueError, TypeError):
        return False


def check_expected_result(actual: dict, expected: dict) -> bool:
    """Check expected fields against the actual tool result."""
    for key, expected_value in expected.items():
        if key == "product_ids":
            products = actual.get("products", [])

            actual_ids = [
                product.get("product_id", product.get("id"))
                for product in products
                if isinstance(product, dict)
            ]

            if actual_ids != expected_value:
                return False

            continue

        actual_value = get_nested_value(actual, key)

        if not values_equal(actual_value, expected_value):
            return False

    return True


def get_question_steps(question: dict) -> list:
    """Normalize single-step and multi-step questions."""
    if question.get("steps"):
        return question["steps"]

    return [
        {
            "tool": question["tool"],
            "args": question.get("args", {}),
            "expect": question["expect"],
        }
    ]


def main() -> None:
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--start",
        type=int,
        default=1,
        help="First question position to run (default: 1)",
    )

    ap.add_argument(
        "--limit",
        type=int,
        default=16,
        help="Maximum number of questions to run (default: 16)",
    )

    args = ap.parse_args()

    if args.start < 1:
        ap.error("--start must be 1 or greater")

    if args.limit < 1:
        ap.error("--limit must be 1 or greater")

    all_questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))

    # Select questions using their position in questions.json.
    questions = all_questions[args.start - 1 : args.start - 1 + args.limit]

    if not questions:
        ap.error("No questions found for the selected range")

    print(f"Running questions {args.start} to {args.start + len(questions) - 1}")

    llm = get_llm_client()
    rows = []

    with SessionLocal() as session:
        for q in questions:
            steps = get_question_steps(q)

            ctx = ToolContext(
                session=session,
                seller_id=q["seller"],
            )

            t0 = time.monotonic()

            r = run_agent(
                ctx,
                q["question"],
                llm,
                TODAY,
            )

            secs = time.monotonic() - t0

            # 1. Tool selection and order.
            expected_tools = [step["tool"] for step in steps]
            actual_tools = [item["tool"] for item in r.tool_trace]

            tool_ok = actual_tools == expected_tools

            # 2. Exact tool arguments.
            args_ok = tool_ok and all(
                actual["args"] == expected["args"]
                for actual, expected in zip(
                    r.tool_trace,
                    steps,
                    strict=True,
                )
            )

            # 3. Actual tool results.
            results_ok = tool_ok and all(
                (actual["result"].get("error") == expected["expect"]["error"])
                if "error" in expected["expect"]
                else check_expected_result(
                    actual["result"],
                    expected["expect"],
                )
                for actual, expected in zip(
                    r.tool_trace,
                    steps,
                    strict=True,
                )
            )

            # 4. Expected numbers in the final answer.
            expected_nums = q.get("answer_has", [])

            nums_ok = all(has_number(r.answer, number) for number in expected_nums)

            # 5. Do not claim an unsupported cause.
            cause_check_required = q.get("must_not_claim_cause", False)

            cause_matches = claims_cause(r.answer) if cause_check_required else []

            cause_ok = not cause_matches

            rows.append(
                {
                    "id": q["id"],
                    "tool_ok": tool_ok,
                    "args_ok": args_ok,
                    "results_ok": results_ok,
                    "nums_ok": nums_ok,
                    "cause_ok": cause_ok,
                    "cause_check_required": cause_check_required,
                    "seconds": secs,
                    "error": r.error,
                }
            )

            # Print question result.
            output = (
                f"q{q['id']:>2} "
                f"tool={'OK' if tool_ok else 'NO'} "
                f"args={'OK' if args_ok else 'NO'} "
                f"results={'OK' if results_ok else 'NO'} "
                f"numbers={'OK' if nums_ok else 'NO'} "
            )

            if cause_check_required:
                output += f"cause={'OK' if cause_ok else 'NO'} "

            output += f"{secs:.1f}s {r.error or ''}"
            print(output)

            # Show debugging details for failed checks.
            if not tool_ok:
                print("   expected tools:", expected_tools)
                print("   actual tools:  ", actual_tools)

            if not args_ok:
                print("   Expected and actual arguments do not match.")

                # Print exact argument differences for debugging.
                for i, (actual, expected) in enumerate(
                    zip(r.tool_trace, steps, strict=False),
                    start=1,
                ):
                    if actual["args"] != expected["args"]:
                        print(f"   Step {i} - Tool: {expected['tool']}")

                        print("   Expected args:")
                        print(
                            json.dumps(
                                expected["args"],
                                ensure_ascii=False,
                                indent=2,
                                sort_keys=True,
                            )
                        )

                        print("   Actual args:")
                        print(
                            json.dumps(
                                actual["args"],
                                ensure_ascii=False,
                                indent=2,
                                sort_keys=True,
                            )
                        )

            if not results_ok:
                print("   Expected tool results do not match actual results.")

            if not nums_ok:
                print("   expected numbers:", expected_nums)
                print("   answer:", r.answer[:400])

                print("   NUMBER CHECK DETAILS:")
                for number in expected_nums:
                    found = has_number(r.answer, number)
                    print(f"   {number}: {'FOUND' if found else 'MISSING'}")

            # Detailed diagnostics for causal-analysis questions.
            if cause_check_required:
                print("\n   FULL ANSWER:")
                print(r.answer)

                print("\n   ACTUAL TOOL TRACE:")
                print(
                    json.dumps(
                        r.tool_trace,
                        ensure_ascii=False,
                        indent=2,
                        default=str,
                    )
                )

                print("\n   CAUSAL PATTERN MATCHES:")

                if cause_matches:
                    for item in cause_matches:
                        print("   Pattern:", item["pattern"])
                        print("   Expression:", item["expression"])
                        print("   Sentence:", item["sentence"])
                else:
                    print("   No causal pattern matched.")

                if not cause_ok:
                    print("\n   Possible unsupported causal claim detected.")

            if r.error:
                print("   agent error:", r.error)

            # Keep a delay between questions to reduce API rate pressure.
            time.sleep(12)

    # Final report.
    total = len(rows)

    tool_passed = sum(row["tool_ok"] for row in rows)
    args_passed = sum(row["args_ok"] for row in rows)
    results_passed = sum(row["results_ok"] for row in rows)
    numbers_passed = sum(row["nums_ok"] for row in rows)

    cause_rows = [row for row in rows if row["cause_check_required"]]
    cause_passed = sum(row["cause_ok"] for row in cause_rows)

    fully_passed = sum(
        1
        for row in rows
        if (
            row["tool_ok"]
            and row["args_ok"]
            and row["results_ok"]
            and row["nums_ok"]
            and row["cause_ok"]
            and not row["error"]
        )
    )

    print("\n========== SELLER AGENT EVALUATION ==========")
    print(f"Total questions:  {total}")
    print(f"Tool selection:   {tool_passed}/{total}")
    print(f"Arguments:        {args_passed}/{total}")
    print(f"Tool results:     {results_passed}/{total}")
    print(f"Answer numbers:   {numbers_passed}/{total}")

    if cause_rows:
        print(f"No-cause check:   {cause_passed}/{len(cause_rows)}")

    print("---------------------------------------------")
    print(f"FULLY PASSED:     {fully_passed}/{total}")
    print("=============================================")


if __name__ == "__main__":
    main()
