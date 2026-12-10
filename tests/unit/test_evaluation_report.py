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


# Cost per key (step 9): calls are tied to their turn through the trace id, and grouped by a
# value from the turn's metadata (agent or user_id today, tenant_id once stores exist).


def _turn(trace: str, latency: float = 1.0, **metadata: object) -> dict:
    return {"name": "assistant_turn", "traceId": trace, "latency": latency, "metadata": metadata}


def _call(trace: str, provider: str = "openai", **fields: object) -> dict:
    row: dict = {"name": f"llm:{provider}", "traceId": trace, "latency": 0.5, "level": "DEFAULT"}
    row.update(fields)
    return row


def test_calls_are_grouped_by_a_metadata_key_of_their_turn():
    rows = [
        _turn("t1", agent="support"),
        _turn("t2", agent="shopping"),
        _turn("t3", agent="support"),
        _call("t1", usageDetails={"input": 100, "output": 10}, totalCost=0.01),
        _call("t1", usageDetails={"input": 50, "output": 5}, totalCost=0.02),
        _call("t2", usageDetails={"input": 7, "output": 1}, totalCost=0.5),
        _call("t3", level="WARNING", totalCost=0.03),
    ]
    s = summarize(rows, by="agent")
    assert s["by"] == "agent"
    support, shopping = s["groups"]["support"], s["groups"]["shopping"]
    assert support["calls"] == 3 and support["failed"] == 1
    assert support["input_tokens"] == 150 and support["output_tokens"] == 15
    assert abs(support["cost"] - 0.06) < 1e-9
    assert shopping["calls"] == 1 and abs(shopping["cost"] - 0.5) < 1e-9
    # The provider table is still there, and counts every call.
    assert s["providers"]["openai"]["calls"] == 4


def test_numeric_metadata_values_group_with_their_text_form():
    rows = [_turn("t1", user_id=7), _turn("t2", user_id="7"), _call("t1"), _call("t2")]
    assert summarize(rows, by="user_id")["groups"]["7"]["calls"] == 2


def test_calls_whose_turn_has_no_value_for_the_key_go_under_none():
    rows = [
        _turn("t1", agent="support"),
        _turn("t2"),  # no agent in the metadata
        _turn("t3", agent=None),
        _call("t1"),
        _call("t2"),
        _call("t3"),
        _call("orphan"),  # no turn in the rows at all
        {"name": "llm:openai", "latency": 0.5},  # no trace id
    ]
    s = summarize(rows, by="agent")
    assert s["groups"]["support"]["calls"] == 1
    assert s["groups"]["(none)"]["calls"] == 4


def test_turn_metadata_that_is_not_an_object_is_ignored():
    rows = [
        {"name": "assistant_turn", "traceId": "t1", "latency": 1.0, "metadata": "oops"},
        _call("t1"),
    ]
    assert summarize(rows, by="agent")["groups"]["(none)"]["calls"] == 1


def test_without_by_there_are_no_groups():
    s = summarize([_turn("t1", agent="support"), _call("t1")])
    assert "groups" not in s and "by" not in s


def test_cost_comes_from_the_price_list_when_langfuse_has_none():
    # gpt-6-luna: $0.10 per million input tokens, $0.50 per million output tokens.
    rows = [
        _call("t1", model="gpt-6-luna", usageDetails={"input": 1_000_000, "output": 200_000}),
    ]
    p = summarize(rows)["providers"]["openai"]
    assert abs(p["cost"] - (0.10 + 0.10)) < 1e-9
    assert p["unpriced"] == 0


def test_langfuse_cost_wins_over_the_price_list():
    rows = [
        _call("t1", model="gpt-6-luna", usageDetails={"input": 1_000_000}, totalCost=0.42),
    ]
    assert abs(summarize(rows)["providers"]["openai"]["cost"] - 0.42) < 1e-9


def test_a_model_without_any_price_is_counted_as_unpriced():
    rows = [
        _call("t1", provider="groq", model="some-groq-model", usageDetails={"input": 10}),
        _call("t1", provider="groq", model="some-groq-model", totalCost=0.25),
    ]
    p = summarize(rows)["providers"]["groq"]
    assert p["unpriced"] == 1
    assert abs(p["cost"] - 0.25) < 1e-9


def test_a_group_with_no_priced_call_has_no_cost():
    rows = [_call("t1", provider="groq", model="some-groq-model")]
    p = summarize(rows)["providers"]["groq"]
    assert p["cost"] is None and p["unpriced"] == 1


def test_report_shows_partly_priced_cost_with_the_unpriced_count():
    traces = summarize(
        [
            _call("t1", provider="groq", model="x", totalCost=0.25),
            _call("t1", provider="groq", model="x"),
            _call("t1", provider="groq", model="x"),
        ]
    )
    text = render(_scores(), traces, "now")
    assert "$0.2500 (2 calls unpriced)" in text


def test_report_adds_the_table_by_key_only_when_asked():
    rows = [_turn("t1", agent="support"), _call("t1", totalCost=0.01)]
    plain = render(_scores(), summarize(rows), "now")
    assert "Model calls by" not in plain

    grouped = render(_scores(), summarize(rows, by="agent"), "now")
    assert "## Model calls by `agent`" in grouped
    assert "| support | 1 | 0 | 0 | 0 | $0.0100 |" in grouped


def test_report_without_by_is_unchanged():
    traces = {
        "turns": 1,
        "turn_p50": 1.0,
        "turn_p95": 1.0,
        "providers": {
            "openai": {
                "calls": 2,
                "failed": 0,
                "p50": 0.5,
                "p95": 0.5,
                "input_tokens": 10,
                "output_tokens": 2,
                "cost": 0.001,
                "unpriced": 0,
            }
        },
    }
    text = render(_scores(), traces, "now")
    assert "| openai | 2 | 0 | 0.50 s | 0.50 s | 10 | 2 | $0.0010 |" in text
    assert "Model calls by" not in text


def _scores() -> dict:
    return {
        "planner_total": 1,
        "planner_right": 1,
        "router_total": 1,
        "router_by_rules": 1,
        "router_by_rules_right": 1,
    }
