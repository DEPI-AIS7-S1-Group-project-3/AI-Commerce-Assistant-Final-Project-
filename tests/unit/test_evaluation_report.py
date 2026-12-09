"""The evaluation report's calculations, on made-up observations (no network)."""

from scripts.evaluation_report import percentile, render, routing_scores, summarize


def test_percentile_is_nearest_rank():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert percentile(values, 50) == 3.0
    assert percentile(values, 95) == 5.0
    assert percentile(values, 0.1) == 1.0
    assert percentile([], 50) is None


def test_summary_counts_turns_and_groups_calls_by_provider():
    rows = [
        {"name": "assistant_turn", "latency": 4.0},
        {"name": "assistant_turn", "latency": 6.0},
        {"name": "diagnostic-ping", "latency": 9.0},  # not a turn
        {"name": "llm:gemini", "latency": 5.0, "level": "WARNING", "usageDetails": {}},
        {
            "name": "llm:groq",
            "latency": 0.5,
            "level": "DEFAULT",
            "usageDetails": {"input": 100, "output": 20},
            "totalCost": 0.001,
        },
        {
            "name": "llm:groq",
            "latency": 0.7,
            "level": "DEFAULT",
            "usageDetails": {"input": 50, "output": 10},
            "totalCost": 0.002,
        },
        {"name": "tool:policy_search", "latency": 0.1},  # tools are not model calls
    ]
    s = summarize(rows)
    assert s["turns"] == 2
    assert s["turn_p50"] == 4.0
    gemini, groq = s["providers"]["gemini"], s["providers"]["groq"]
    assert gemini["calls"] == 1 and gemini["failed"] == 1 and gemini["cost"] is None
    assert groq["calls"] == 2 and groq["failed"] == 0
    assert groq["input_tokens"] == 150 and groq["output_tokens"] == 30
    assert abs(groq["cost"] - 0.003) < 1e-9
    assert set(s["providers"]) == {"gemini", "groq"}


def test_no_traces_gives_no_turn_latency():
    s = summarize([])
    assert s["turns"] == 0 and s["turn_p50"] is None and s["providers"] == {}


def test_report_says_when_langfuse_was_not_read():
    scores = {
        "planner_total": 2,
        "planner_right": 2,
        "router_total": 3,
        "router_by_rules": 1,
        "router_by_rules_right": 1,
    }
    text = render(scores, None, "now")
    assert "| Planner cases placed correctly | 2/2 |" in text
    assert "1/3" in text  # the router row
    assert "--no-langfuse" in text


def test_report_shows_the_provider_table():
    scores = {
        "planner_total": 1,
        "planner_right": 1,
        "router_total": 1,
        "router_by_rules": 1,
        "router_by_rules_right": 1,
    }
    traces = {
        "turns": 3,
        "turn_p50": 2.0,
        "turn_p95": 3.0,
        "providers": {
            "groq": {
                "calls": 4,
                "failed": 1,
                "p50": 0.5,
                "p95": 0.9,
                "input_tokens": 200,
                "output_tokens": 40,
                "cost": None,
            }
        },
    }
    text = render(scores, traces, "now")
    assert "| groq | 4 | 1 | 0.50 s | 0.90 s | 200 | 40 | n/a |" in text
    assert "small sample" in text


def test_routing_scores_come_from_the_dataset():
    from scripts.build_eval_dataset import build

    cases = build()["cases"]
    scores = routing_scores(cases)
    assert scores["planner_total"] == 46
    assert scores["router_total"] == 35
    assert scores["planner_right"] == scores["planner_total"]
    assert scores["router_by_rules_right"] == scores["router_by_rules"]
