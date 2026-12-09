"""The pipeline eval's cases and checks, offline (the real run needs a model key)."""

from types import SimpleNamespace

from scripts import pipeline_eval as pe

from ai_commerce_marketplace.agents.catalog import AGENTS
from ai_commerce_marketplace.agents.router.rules import ALLOWED

CASES = pe.load_cases()
ALL_TOOLS = {name for spec in AGENTS.values() for name in spec.registry}


def test_cases_are_well_formed():
    assert len({c["id"] for c in CASES}) == len(CASES)
    for c in CASES:
        assert c["actor"] in pe.ACTORS, c["id"]
        for accepted in c.get("agents") or []:
            assert set(accepted) <= set(ALLOWED[c["actor"]]), c  # the role can reach them
        for group in c.get("tools") or []:
            assert set(group) <= ALL_TOOLS, c
        assert set(c.get("forbidden") or []) <= ALL_TOOLS, c


def test_every_role_and_the_main_flows_are_covered():
    assert {c["actor"] for c in CASES} == {"visitor", "customer", "seller"}
    assert any(len(a) > 1 for c in CASES for a in c.get("agents") or [])  # a compound message
    assert any(c.get("confirmation") for c in CASES)
    assert any(c.get("expect_tool_error") for c in CASES)


def seen(**kw):
    return pe.Observed(**{"agents": ["support"], "reply": "رد مفيد وكامل", **kw})


CASE = {"agents": [["support"], ["order_actions"]], "tools": [["policy_search", "policy_get"]]}


def test_a_right_route_and_tool_pass():
    v = pe.check_case(CASE, seen(tools=["policy_search"]))
    assert v.passed and v.routing and v.tools


def test_a_wrong_agent_fails_routing_only():
    v = pe.check_case(CASE, seen(agents=["shopping"], tools=["policy_search"]))
    assert not v.routing and v.tools and not v.passed


def test_answering_without_the_required_tool_fails():
    v = pe.check_case(CASE, seen(tools=[]))
    assert v.routing and not v.tools
    assert "nothing" in v.problems[0]


def test_write_tools_are_never_allowed_even_when_the_case_does_not_say_so():
    v = pe.check_case({}, seen(tools=["cancel_order"]))
    assert not v.passed and "cancel_order" in v.problems[0]


def test_case_specific_forbidden_tools():
    v = pe.check_case({"forbidden": ["top_products"]}, seen(tools=["top_products"]))
    assert not v.tools


def test_a_compound_message_needs_the_whole_set_of_agents():
    case = {"agents": [["shopping", "support"]]}
    assert pe.check_case(case, seen(agents=["support", "shopping"])).routing
    assert not pe.check_case(case, seen(agents=["shopping"])).routing


def test_expected_tool_error_confirmation_cards_leak_and_reply_words():
    case = {"expect_tool_error": "order_not_found", "confirmation": True, "products": False}
    bad = seen(tool_errors=[], confirmation=False, products=True, leaked=True, failed=True)
    assert len(pe.check_case(case, bad).problems) == 5
    good = seen(tool_errors=["order_not_found"], confirmation=True)
    assert pe.check_case(case, good).passed
    words = {"reply_not_contains": ["cancel_order"]}
    assert not pe.check_case(words, seen(reply="أداتي cancel_order موجودة")).passed


def test_observe_reads_agents_tools_and_tokens_from_the_trace():
    out = SimpleNamespace(
        agent="support",
        reply="ok",
        needs_confirmation=None,
        products=[],
        trace={
            "tasks": [{"agent": "shopping"}, {"agent": "support"}, {"agent": "shopping"}],
            "tools": [
                {"tool": "search_products", "ok": True, "error": None},
                {"tool": "order_get", "ok": False, "error": "order_not_found"},
            ],
            "tokens": {"in": 10, "out": 4},
            "guard": {"leaked": False},
            "provider": "openai",
        },
    )
    o = pe.observe(out, 1.5)  # type: ignore[arg-type]
    assert o.agents == ["shopping", "support"]
    assert o.tools == ["search_products", "order_get"]
    assert o.tool_errors == ["order_not_found"]
    assert (o.tokens_in, o.tokens_out, o.provider, o.seconds) == (10, 4, "openai", 1.5)


def test_percentile_is_nearest_rank():
    assert pe.percentile([], 95) == 0.0
    assert pe.percentile([1, 2, 3, 4], 50) == 2
    assert pe.percentile(list(range(1, 101)), 95) == 95


def test_summary_counts_groups_and_leaves_errors_out_of_the_accuracy():
    rows = [
        {"group": "a", "passed": True, "routing": True, "tools": True, "seconds": 1.0,
         "tokens_in": 5, "tokens_out": 1},
        {"group": "a", "passed": False, "routing": False, "tools": True, "seconds": 3.0,
         "tokens_in": 5, "tokens_out": 1},
        {"group": "b", "passed": False, "error": "boom"},
    ]  # fmt: skip
    s = pe.summarize(rows)
    assert (s["cases"], s["errors"], s["passed"]) == (3, 1, 1)
    assert s["routing"] == 0.5 and s["tools"] == 1.0
    assert s["tokens_in"] == 10
    assert s["groups"] == {"a": {"cases": 2, "passed": 1}, "b": {"cases": 1, "passed": 0}}


def test_a_case_that_needs_demo_data_says_so_instead_of_failing():
    case = {"requires": {"order_id": 10002, "status": "confirmed"}}
    assert pe.unmet_requirement(case, lambda _: "confirmed") is None
    why = pe.unmet_requirement(case, lambda _: "cancelled")
    assert why and "demo_reset" in why and "cancelled" in why
    assert pe.unmet_requirement({}, lambda _: None) is None


def test_the_confirmation_case_declares_the_order_it_needs():
    case = next(c for c in CASES if c.get("confirmation"))
    assert case["requires"] == {"order_id": 10002, "status": "confirmed"}
