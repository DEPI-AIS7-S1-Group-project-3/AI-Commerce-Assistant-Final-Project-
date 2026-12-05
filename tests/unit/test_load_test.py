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
    check_paths(["/health", "/policies", "/catalog/brands", "/products"])
