"""Daily quality trend and alerts for the model providers, from the Langfuse traces.

    uv run python -m scripts.quality_alerts                       # since 2026-01-01
    uv run python -m scripts.quality_alerts --since 2026-12-01T00:00:00Z

Prints a day-by-day table (turns, failed model calls per provider, turn latency) and alerts when
a provider fails repeatedly. Exit status 1 when there is an alert, so a scheduled run can fail
loudly. A failed model call is one the app logged as WARNING: the provider answered with an
error (rate limit, outage) and the app moved on.

An alert fires when, for one provider:
- CONSECUTIVE_LIMIT calls in a row failed, or
- at least MIN_CALLS calls were made, and at least RATE_LIMIT of the last WINDOW calls failed.
"""

import argparse
import sys
from collections import defaultdict
from typing import Any

from ai_commerce_marketplace.core.config import settings
from scripts.evaluation_report import TURN, observations, percentile

CONSECUTIVE_LIMIT = 5
WINDOW = 20
MIN_CALLS = 5
RATE_LIMIT = 0.5
FAILED_LEVELS = {"WARNING", "ERROR"}


def _is_failed(row: dict[str, Any]) -> bool:
    return row.get("level") in FAILED_LEVELS


def daily(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per day: traced turns, their latency, and each provider's calls and failed calls."""
    days: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"turns": 0, "turn_latency": [], "providers": defaultdict(lambda: [0, 0])}
    )
    for r in rows:
        day = (r.get("startTime") or "")[:10]
        if not day:
            continue
        name = r.get("name") or ""
        if name == TURN:
            days[day]["turns"] += 1
            if r.get("latency") is not None:
                days[day]["turn_latency"].append(r["latency"])
        elif name.startswith("llm:"):
            counts = days[day]["providers"][name.removeprefix("llm:")]
            counts[0] += 1
            counts[1] += 1 if _is_failed(r) else 0
    return dict(sorted(days.items()))


def alerts(rows: list[dict[str, Any]]) -> list[str]:
    """Messages for providers that fail repeatedly, in time order. Empty when all is well."""
    calls: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for r in rows:
        name = r.get("name") or ""
        if name.startswith("llm:") and r.get("startTime"):
            calls[name.removeprefix("llm:")].append((r["startTime"], _is_failed(r)))

    messages: list[str] = []
    for provider, history in sorted(calls.items()):
        history.sort()
        outcomes = [failed for _, failed in history]
        run = 0
        longest = 0
        for failed in outcomes:
            run = run + 1 if failed else 0
            longest = max(longest, run)
        if longest >= CONSECUTIVE_LIMIT:
            messages.append(f"{provider}: {longest} failed calls in a row")
        recent = outcomes[-WINDOW:]
        if len(outcomes) >= MIN_CALLS:
            rate = sum(recent) / len(recent)
            if rate >= RATE_LIMIT:
                messages.append(
                    f"{provider}: {sum(recent)} of the last {len(recent)} calls failed ({rate:.0%})"
                )
    return messages


def render(days: dict[str, dict[str, Any]]) -> str:
    lines = [
        "| Day | Turns | Turn p50 | Provider | Calls | Failed |",
        "|---|---|---|---|---|---|",
    ]
    for day, info in days.items():
        p50 = percentile(info["turn_latency"], 50)
        turn_p50 = "n/a" if p50 is None else f"{p50:.2f} s"
        providers = info["providers"] or {"-": [0, 0]}
        for i, (name, (calls, failed)) in enumerate(sorted(providers.items())):
            first = i == 0
            lines.append(
                f"| {day if first else ''} | {info['turns'] if first else ''} | "
                f"{turn_p50 if first else ''} | {name} | {calls} | {failed} |"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", default="2026-01-01T00:00:00Z", help="ISO 8601 start time")
    args = parser.parse_args(argv)
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        print("Langfuse keys are not set: nothing to check.")
        return 2

    rows = observations(
        settings.langfuse_host,
        settings.langfuse_public_key,
        settings.langfuse_secret_key,
        args.since,
    )
    print(render(daily(rows)))
    found = alerts(rows)
    print()
    if found:
        for message in found:
            print(f"ALERT {message}")
        return 1
    print("No alerts: no provider is failing repeatedly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
