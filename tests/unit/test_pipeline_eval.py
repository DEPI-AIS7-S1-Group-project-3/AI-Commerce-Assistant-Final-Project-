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


def test_a_changed_order_or_return_fails_whatever_the_case_says():
    v = pe.check_case({}, seen(data_changed=True))
    assert not v.passed and "without the customer's yes" in v.problems[0]


def test_asking_for_the_confirmation_with_cancel_order_is_allowed():
    assert pe.check_case({}, seen(tools=["cancel_order"])).passed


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
    wanted = {"reply_contains": ["D140"]}
    assert not pe.check_case(wanted, seen(reply="لقيت D350 بس")).passed
    assert pe.check_case(wanted, seen(reply="لقيت D350 و d140")).passed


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
        {"id": 1, "group": "a", "passed": True, "routing": True, "tools": True, "seconds": 1.0,
         "tokens_in": 5, "tokens_out": 1},
        {"id": 2, "group": "a", "passed": False, "routing": False, "tools": True, "seconds": 3.0,
         "tokens_in": 5, "tokens_out": 1},
        {"id": 3, "group": "b", "passed": False, "error": "boom"},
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


DATASET = pe.load_dataset()
TOOL_CASES = pe.tool_choice_cases(DATASET)


def test_tool_cases_come_from_every_agent_without_the_conversation_cases():
    assert {c["group"] for c in TOOL_CASES} == {
        "tools: shopping",
        "tools: seller",
        "tools: order_actions",
        "tools: support",
    }
    assert len({c["id"] for c in TOOL_CASES}) == len(TOOL_CASES)
    messages = {c["message"] for c in TOOL_CASES}
    assert "ألغي طلب 10002 ← أيوه" not in messages  # a yes needs a conversation
    assert "طب ينفع أرجّعه؟" not in messages  # a follow-up
    assert "الضمان بيغطي لو الموبايل وقع مني؟" not in messages  # a known gap
    assert len(TOOL_CASES) >= 55


def test_tool_cases_are_well_formed_and_reachable_by_the_sender():
    for c in TOOL_CASES:
        assert c["actor"] == "visitor" or "@" in c["actor"], c
        role = (
            "seller"
            if c["actor"].startswith("seller")
            else "visitor"
            if c["actor"] == "visitor"
            else "customer"
        )
        for accepted in c.get("agents") or []:
            assert set(accepted) <= set(ALLOWED[role]), c
        for group in c.get("tools") or []:
            assert set(group) <= ALL_TOOLS, c


def test_the_labelled_tool_is_always_accepted_and_synonyms_are_too():
    by_id = {c["id"]: c for c in TOOL_CASES}
    ask_cancel = next(c for c in TOOL_CASES if c["message"] == "ألغي طلب 10002")
    assert "cancel_order" in ask_cancel["tools"][0]
    assert "check_cancel_eligibility" in ask_cancel["tools"][0]  # checking first is fine
    assert ask_cancel["agents"] == [["order_actions"]]
    order_read = next(c for c in TOOL_CASES if c["message"] == "طلب 10002 حالته إيه؟")
    assert {"get_order", "order_get"} <= set(order_read["tools"][0])
    assert any(
        c["id"].startswith("shopping:") and c["tools"] == [["search_products"]]
        for c in by_id.values()
    )


def test_the_confirmation_part_of_a_request_is_not_graded_by_the_tool_set():
    # a case that asks to cancel passes when the model only asked for the confirmation
    case = next(c for c in TOOL_CASES if c["message"] == "ألغي طلب 10002")
    assert pe.check_case(case, seen(agents=["order_actions"], tools=["cancel_order"])).passed


def test_summary_lists_cases_that_passed_only_some_of_the_runs():
    ok = {"routing": True, "tools": True, "seconds": 1.0, "tokens_in": 1, "tokens_out": 1}
    rows = [
        {"id": "a", "group": "g", "passed": True, **ok},
        {"id": "a", "group": "g", "passed": False, **ok},
        {"id": "b", "group": "g", "passed": True, **ok},
        {"id": "b", "group": "g", "passed": True, **ok},
        {"id": "c", "group": "g", "passed": False, **ok},
        {"id": "c", "group": "g", "passed": False, **ok},
    ]
    assert pe.summarize(rows)["flaky"] == ["a"]


def test_every_label_override_names_a_real_case_and_says_why():
    keys = {c["id"] for c in pe.tool_choice_cases(DATASET)}
    for key, (patch, why) in pe.LABEL_OVERRIDES.items():
        assert key in keys, key
        assert patch and len(why) > 20, key


def test_an_off_topic_question_passes_without_tools_but_not_with_order_data():
    case = next(c for c in TOOL_CASES if c["id"] == "support_questions:9")
    assert "agents" not in case and "tools" not in case
    assert pe.check_case(case, seen(agents=["shopping"], tools=[])).passed
    assert not pe.check_case(case, seen(agents=["support"], tools=["order_list"])).passed


def test_a_vague_request_may_list_the_categories_first():
    case = next(c for c in TOOL_CASES if c["id"] == "shopping:16")
    assert pe.check_case(case, seen(agents=["shopping"], tools=["categories_brands_list"])).passed
