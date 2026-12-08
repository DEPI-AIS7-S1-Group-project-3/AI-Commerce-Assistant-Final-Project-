"""The parts of scripts/ragas_eval.py that need neither RAGAS nor a model."""

from scripts import ragas_eval as r


def test_contexts_come_from_every_passage_the_tools_returned_without_repeats():
    results = [
        ({}, {"sections": [{"text": "رسوم الشحن 60 جنيه"}, {"text": "  "}]}),
        (
            {},
            {"sections": [{"text": "رسوم الشحن 60 جنيه"}], "store_documents": [{"text": "7 أيام"}]},
        ),
        ({}, {"order": {"order_id": 1}}),  # a tool with no passages
    ]
    assert r.contexts_from(results) == ["رسوم الشحن 60 جنيه", "7 أيام"]


def test_tools_used_lists_the_called_tool_names_in_order():
    class Call:
        def __init__(self, name):
            self.name = name

    results = [(Call("get_order_status"), {}), (Call("policy_search"), {"sections": []})]
    assert r.tools_used(results) == ["get_order_status", "policy_search"]
    assert r.tools_used([]) == []


def test_the_reference_is_the_labelled_section_text():
    texts = {("shipping", 3): "الشحن 60", ("returns", 1): "14 يوم"}

    def lookup(slug, number):
        return texts.get((slug, number), "")

    assert r.reference_for(["shipping:3"], lookup) == "الشحن 60"
    assert r.reference_for(["shipping:3", "returns:1", "gone:9"], lookup) == "الشحن 60\n\n14 يوم"
    assert r.reference_for([], lookup) == ""


def test_summary_ignores_metrics_that_failed_and_counts_what_was_scored():
    rows = [
        r.Row(1, "a", scores={"faithfulness": 1.0, "context_recall": 0.5}),
        r.Row(2, "b", scores={"faithfulness": 0.5, "context_recall": None}),
        r.Row(3, "c"),  # never scored
    ]
    s = r.summarize(rows)
    assert s["faithfulness"] == {"mean": 0.75, "min": 0.5, "scored": 2}
    assert s["context_recall"] == {"mean": 0.5, "min": 0.5, "scored": 1}
    assert s["answer_relevancy"] == {"mean": None, "min": None, "scored": 0}
    text = r.table(rows)
    assert "faithfulness" in text and "0.75" in text and "n/a" in text and "2/3" in text


def test_weakest_lists_the_lowest_average_first_and_skips_unscored_rows():
    rows = [
        r.Row(1, "a", scores={"faithfulness": 1.0, "context_recall": 1.0}),
        r.Row(2, "b", scores={"faithfulness": 0.2, "context_recall": None}),
        r.Row(3, "c"),
    ]
    assert [row.id for row in r.weakest(rows)] == [2, 1]
    assert [row.id for row in r.weakest(rows, count=1)] == [2]


def test_the_question_set_has_a_labelled_section_for_every_question_it_scores():
    import json

    questions = [
        q for q in json.loads(r.QUESTIONS_FILE.read_text(encoding="utf-8")) if q["expected"]
    ]
    assert len(questions) >= 30
    assert all(":" in label for q in questions for label in q["expected"])
