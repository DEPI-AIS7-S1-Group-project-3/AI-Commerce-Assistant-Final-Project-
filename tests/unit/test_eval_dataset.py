"""The combined evaluation dataset must match the per-agent case files it is built from."""

import json

from scripts.build_eval_dataset import OUTPUT, ROOT, SOURCES, build, render


def test_the_dataset_file_is_up_to_date():
    # Fails after a source file changes without running: uv run python -m scripts.build_eval_dataset
    assert OUTPUT.read_text(encoding="utf-8") == render(build())


def test_every_source_case_is_in_the_dataset_once():
    dataset = json.loads(OUTPUT.read_text(encoding="utf-8"))
    total = 0
    for suite, (path, _) in SOURCES.items():
        source = json.loads((ROOT / path).read_text(encoding="utf-8"))
        in_dataset = [c for c in dataset["cases"] if c["suite"] == suite]
        assert len(in_dataset) == len(source), suite
        total += len(source)
    assert dataset["count"] == total == len(dataset["cases"])


def test_cases_have_unique_keys_and_inputs():
    cases = build()["cases"]
    keys = [c["key"] for c in cases]
    assert len(keys) == len(set(keys))
    assert all(c["input"].strip() for c in cases)
    assert all(c["suite"] in SOURCES for c in cases)
