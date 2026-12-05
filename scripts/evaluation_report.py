"""Write docs/evaluation-report.md: how well the router routes, and what the model calls cost.

    uv run python -m scripts.evaluation_report                  # scores + Langfuse traces
    uv run python -m scripts.evaluation_report --no-langfuse    # scores only, no network

The routing scores use the keyword rules alone, so they cost no tokens. The latency, token and
error figures come from the Langfuse traces the app sent, read through the Langfuse API. They
cover only the turns that were traced, so a small count is a small sample.
"""

import argparse
import base64
import json
import math
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from ai_commerce_marketplace.agents.router.rules import route
from ai_commerce_marketplace.core.config import settings
from scripts.build_eval_dataset import ROOT
from scripts.planner_eval import normalize, planned

OUTPUT = ROOT / "docs" / "evaluation-report.md"
DATASET = ROOT / "evals" / "dataset.json"
TURN = "assistant_turn"
FIELDS = "core,basic,time,usage,model,metrics"


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def routing_scores(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Planner and router accuracy using the keyword rules only."""
    planner = [c for c in cases if c["suite"] == "planner"]
    router = [c for c in cases if c["suite"] == "router"]
    planner_right = sum(
        1 for c in planner if planned(c["data"], "rules", None) == normalize(c["data"]["expected"])
    )
    decided = right = 0
    for c in router:
        d = c["data"]
        decision = route(d["message"], d["role"], d["last_agent"])
        if decision is not None:
            decided += 1
            right += decision.agent in d["expected"]
    return {
        "planner_total": len(planner),
        "planner_right": planner_right,
        "router_total": len(router),
        "router_by_rules": decided,
        "router_by_rules_right": right,
    }


def observations(host: str, public_key: str, secret_key: str, since: str) -> list[dict[str, Any]]:
    """Every observation since the given time, following the pagination cursor."""
    token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
    params: dict[str, Any] = {"limit": 100, "fields": FIELDS, "fromStartTime": since}
    rows: list[dict[str, Any]] = []
    for _ in range(1000):  # a hard stop; the project has far fewer traces than this
        response = httpx.get(
            f"{host.rstrip('/')}/api/public/v2/observations",
            params=params,
            headers={"Authorization": f"Basic {token}"},
            timeout=60,
        )
        response.raise_for_status()
        body = response.json()
        rows += body["data"]
        cursor = body.get("meta", {}).get("cursor")
        if not cursor:
            return rows
        params["cursor"] = cursor
    raise RuntimeError("the Langfuse list did not end; stopped after 1000 pages")


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Turn latency, and per model-call numbers grouped by provider."""
    turn_latency = [r["latency"] for r in rows if r.get("name") == TURN and r.get("latency")]
    groups: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"calls": 0, "failed": 0, "latency": [], "input": 0, "output": 0, "cost": []}
    )
    for r in rows:
        name = r.get("name") or ""
        if not name.startswith("llm:"):
            continue
        g = groups[name.removeprefix("llm:")]
        g["calls"] += 1
        if r.get("level") in {"WARNING", "ERROR"}:
            g["failed"] += 1
        if r.get("latency") is not None:
            g["latency"].append(r["latency"])
        usage = r.get("usageDetails") or {}
        g["input"] += usage.get("input") or 0
        g["output"] += usage.get("output") or 0
        if r.get("totalCost") is not None:
            g["cost"].append(r["totalCost"])
    return {
        "turns": len(turn_latency),
        "turn_p50": percentile(turn_latency, 50),
        "turn_p95": percentile(turn_latency, 95),
        "providers": {
            name: {
                "calls": g["calls"],
                "failed": g["failed"],
                "p50": percentile(g["latency"], 50),
                "p95": percentile(g["latency"], 95),
                "input_tokens": g["input"],
                "output_tokens": g["output"],
                "cost": sum(g["cost"]) if g["cost"] else None,
            }
            for name, g in sorted(groups.items())
        },
    }


def _s(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f} s"


def _money(value: float | None) -> str:
    return "n/a" if value is None else f"${value:.4f}"


def render(scores: dict[str, Any], traces: dict[str, Any] | None, when: str) -> str:
    lines = [
        "# Evaluation report",
        "",
        f"Generated {when} by `scripts/evaluation_report.py`. Regenerate it with "
        "`uv run python -m scripts.evaluation_report`.",
        "",
        "## Routing (keyword rules, no model calls)",
        "",
        "| Check | Result |",
        "|---|---|",
        f"| Planner cases placed correctly | {scores['planner_right']}/{scores['planner_total']} |",
        f"| Router messages decided by the rules | "
        f"{scores['router_by_rules']}/{scores['router_total']} |",
        f"| Of those, correct | {scores['router_by_rules_right']}/{scores['router_by_rules']} |",
        "",
        "The messages the rules do not decide go to the model, which is not scored here, since "
        "that needs a live key. Run `uv run python -m scripts.router_eval` for those.",
        "",
        "## Traced turns and model calls (Langfuse)",
        "",
    ]
    if traces is None:
        lines += ["Not included: this run did not read Langfuse (`--no-langfuse`).", ""]
        return "\n".join(lines) + "\n"

    lines += [
        f"Turns traced: **{traces['turns']}**. Turn latency p50 {_s(traces['turn_p50'])}, "
        f"p95 {_s(traces['turn_p95'])}. This is a small sample: read the numbers as a first look, "
        "not a benchmark.",
        "",
        "| Provider | Calls | Failed | Latency p50 | Latency p95 "
        "| Input tokens | Output tokens | Cost |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, p in traces["providers"].items():
        lines.append(
            f"| {name} | {p['calls']} | {p['failed']} | {_s(p['p50'])} | {_s(p['p95'])} | "
            f"{p['input_tokens']} | {p['output_tokens']} | {_money(p['cost'])} |"
        )
    lines += [
        "",
        "A failed call is one the provider answered with an error (rate limit, outage), so the "
        "app moved on to the next provider. Cost is `n/a` when Langfuse has no price for the "
        "model.",
        "",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-langfuse", action="store_true", help="skip the Langfuse API")
    parser.add_argument(
        "--since", default="2026-01-01T00:00:00Z", help="read traces from this time (ISO 8601)"
    )
    parser.add_argument("--out", type=Path, default=OUTPUT, help="where to write the report")
    args = parser.parse_args(argv)

    cases = json.loads(DATASET.read_text(encoding="utf-8"))["cases"]
    scores = routing_scores(cases)

    traces = None
    if not args.no_langfuse:
        if not (settings.langfuse_public_key and settings.langfuse_secret_key):
            print("Langfuse keys are not set: writing the report without traces.")
        else:
            rows = observations(
                settings.langfuse_host,
                settings.langfuse_public_key,
                settings.langfuse_secret_key,
                args.since,
            )
            traces = summarize(rows)

    when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(scores, traces, when), encoding="utf-8", newline="\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
