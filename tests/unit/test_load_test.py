"""The load-test script's arithmetic and its guard against chat paths (no network)."""

import pytest
from scripts.load_test import Sample, check_paths, summarize


def test_summary_counts_ok_and_errors_and_percentiles():
    samples = [Sample("/health", 200, 0.1), Sample("/health", 200, 0.3)]
    samples += [Sample("/products", 500, 0.9), Sample("/products", None, 2.0)]
    s = summarize(samples, elapsed=2.0)
    assert s["requests"] == 4
    assert s["ok"] == 2
    assert s["errors"] == 2
    assert s["p50"] == 0.3  # the two failed-to-connect samples have no status, so no latency
    assert s["rps"] == 2.0


def test_summary_of_nothing_is_zero():
    s = summarize([], elapsed=0.0)
    assert s["requests"] == 0 and s["rps"] == 0.0 and s["p95"] == 0.0


@pytest.mark.parametrize("path", ["/assistant/chat", "/assistant", "/assistant/anything"])
def test_chat_paths_are_refused(path):
    with pytest.raises(ValueError):
        check_paths(["/health", path])


def test_read_paths_are_allowed():
    check_paths(["/health", "/policies", "/brands", "/products"])


def test_the_default_paths_are_all_real_read_routes():
    # The defaults must be allowed and must exist: a wrong path made every request a 404.
    from fastapi.testclient import TestClient
    from scripts.load_test import DEFAULT_PATHS

    from ai_commerce_marketplace.api.main import create_app

    check_paths(list(DEFAULT_PATHS))
    client = TestClient(create_app())
    for path in DEFAULT_PATHS:
        assert client.get(path).status_code != 404, path


def test_chat_mode_refuses_more_than_the_cap_before_sending_anything():
    from scripts.load_test import MAX_CHATS, run_chat

    # An unreachable address: if the cap were not checked first, this would try to connect.
    with pytest.raises(ValueError):
        run_chat("http://127.0.0.1:9", ("hi",), MAX_CHATS + 1, 1)
    with pytest.raises(ValueError):
        run_chat("http://127.0.0.1:9", ("hi",), 0, 1)


def test_status_counts_name_each_code():
    from scripts.load_test import statuses

    samples = [Sample("/assistant/chat", 200, 1.0)] * 3
    samples += [Sample("/assistant/chat", 503, 0.5), Sample("/assistant/chat", None, 120.0)]
    assert statuses(samples) == "200 x3, 503 x1, no answer x1"


def test_the_read_test_still_refuses_chat_paths_without_the_flag():
    from scripts.load_test import main

    assert main(["--paths", "/assistant/chat", "--requests", "1"]) == 2
