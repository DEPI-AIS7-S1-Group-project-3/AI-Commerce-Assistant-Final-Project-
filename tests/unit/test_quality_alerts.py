"""The quality trend and the alert rules, on made-up traces (no network)."""

from scripts.quality_alerts import CONSECUTIVE_LIMIT, MIN_CALLS, alerts, daily, render


def call(provider, at, failed=False):
    return {
        "name": f"llm:{provider}",
        "startTime": at,
        "level": "WARNING" if failed else "DEFAULT",
    }


def turn(at, latency=2.0, level="DEFAULT"):
    return {"name": "assistant_turn", "startTime": at, "latency": latency, "level": level}


def test_a_run_of_failed_calls_alerts():
    rows = [
        call("gemini", f"2026-12-05T10:0{i}:00Z", failed=True) for i in range(CONSECUTIVE_LIMIT)
    ]
    found = alerts(rows)
    assert f"gemini: {CONSECUTIVE_LIMIT} failed calls in a row" in found
    assert all(message.startswith("gemini:") for message in found)


def test_a_failure_broken_by_a_success_is_not_a_run():
    # Longest run of failures is 4, and only 8 of 18 calls failed (44%): no alert.
    pattern = [True, True, True, True, False] * 2 + [False] * 8
    rows = [call("groq", f"2026-12-05T10:{i:02d}:00Z", failed=f) for i, f in enumerate(pattern)]
    assert alerts(rows) == []


def test_a_high_failure_rate_alerts_even_without_a_run():
    # 8 of 13 failed, and the longest run of failures is 4, so only the rate can fire.
    pattern = [True, False] * 3 + [True, False, True, True, True, True, False]
    rows = [call("gemini", f"2026-12-05T10:{i:02d}:00Z", failed=f) for i, f in enumerate(pattern)]
    found = alerts(rows)
    assert len(found) == 1 and found[0].startswith("gemini:")
    assert "failed" in found[0]


def test_too_few_calls_do_not_alert_on_rate():
    rows = [call("groq", f"2026-12-05T10:0{i}:00Z", failed=True) for i in range(MIN_CALLS - 1)]
    assert alerts(rows) == []


def test_each_provider_is_judged_on_its_own():
    rows = [call("gemini", f"2026-12-05T10:0{i}:00Z", failed=True) for i in range(5)]
    rows += [call("groq", f"2026-12-05T10:0{i}:00Z") for i in range(5)]
    found = alerts(rows)
    assert found
    assert all(message.startswith("gemini:") for message in found)


def test_non_model_rows_are_ignored():
    rows = [turn("2026-12-05T10:00:00Z", level="ERROR"), {"name": "tool:policy_search"}]
    assert alerts(rows) == []


def test_the_daily_trend_groups_by_day_and_provider():
    rows = [
        turn("2026-12-04T09:00:00Z", latency=4.0),
        turn("2026-12-04T10:00:00Z", latency=6.0),
        call("gemini", "2026-12-04T09:00:01Z", failed=True),
        call("gemini", "2026-12-04T09:00:02Z"),
        call("groq", "2026-12-05T11:00:00Z"),
        turn("2026-12-05T11:00:01Z", latency=3.0),
    ]
    days = daily(rows)
    assert list(days) == ["2026-12-04", "2026-12-05"]
    assert days["2026-12-04"]["turns"] == 2
    assert dict(days["2026-12-04"]["providers"]) == {"gemini": [2, 1]}
    assert dict(days["2026-12-05"]["providers"]) == {"groq": [1, 0]}


def test_the_trend_table_shows_each_day():
    rows = [turn("2026-12-04T09:00:00Z", latency=4.0), call("gemini", "2026-12-04T09:00:01Z")]
    text = render(daily(rows))
    assert "| 2026-12-04 | 1 | 4.00 s | gemini | 1 | 0 |" in text
