"""Checking the source notes of a Support reply."""

import pytest

from ai_commerce_marketplace.agents.router import guards
from ai_commerce_marketplace.agents.support.citations import (
    document_note,
    policy_note,
    policy_sections,
    strip_unsupported,
)


def results(*sections, files=()):
    return [
        (
            "policy_search",
            {
                "ok": True,
                "sections": [{"policy_slug": s, "section_no": n} for s, n in sections],
                "store_documents": [{"file": name} for name in files],
            },
        )
    ]


@pytest.mark.parametrize(
    ("text", "pairs"),
    [
        ("(سياسة الشحن والتوصيل، بند 3)", {("shipping", 3)}),
        ("(سياسة الإرجاع والاسترداد، البند 7)", {("returns", 7)}),
        ("(المصدر: سياسة إلغاء الطلب، بند ٢)", {("cancellation", 2)}),
        ("(سياسة الضمان، بنود 1 و2)", {("warranty", 1), ("warranty", 2)}),
        ("(سياسة الإلغاء، بند 3، وسياسة الإرجاع، بند 1)", {("cancellation", 3), ("returns", 1)}),
        ("(سياسة الإرجاع، بند 1: خلال 14 يوم)", {("returns", 1)}),
        ("(سياسة الإرجاع)", set()),
        ("(60 جنيه)", set()),
    ],
)
def test_reading_a_note(text, pairs):
    assert policy_sections(text) == pairs


def test_a_retrieved_source_stays():
    reply = f"الشحن 60 جنيه {policy_note('سياسة الشحن والتوصيل', 3)}."
    assert strip_unsupported(reply, results(("shipping", 3))) == (reply, [])


@pytest.mark.parametrize(
    "note",
    [
        "(سياسة الشحن، بند 9)",  # a section that was not returned
        "(سياسة الضمان، بند 3)",  # the right number of another policy
        "(سياسة الشحن، بند 3 و4)",  # only half of it is supported
        "[سياسة الشحن، بند 9]",
        "(مستند متجر المحل: guide.pdf، صفحة 2)",
    ],
)
def test_an_invented_source_is_removed(note):
    reply, removed = strip_unsupported(f"الإجابة {note}.", results(("shipping", 3)))
    assert (reply, removed) == ("الإجابة.", [note])


def test_nothing_retrieved_means_no_source_is_supported():
    reply, removed = strip_unsupported("تمام (سياسة الشحن، بند 3)", [])
    assert reply == "تمام" and removed


def test_a_whole_policy_read_supports_its_sections():
    read = [("policy_get", {"policy_slug": "returns", "sections": [{"section_no": 2}]})]
    reply = "الشروط (سياسة الإرجاع، بند 2)"
    assert strip_unsupported(reply, read) == (reply, [])


@pytest.mark.parametrize("name", ["guide.pdf", "service_guide (1).docx", "دليل المتجر.txt"])
def test_a_retrieved_store_document_stays(name):
    reply = f"المركز في الدقي {document_note('محل (فرع 2)', name, 2)}"
    assert strip_unsupported(reply, results(files=[name])) == (reply, [])


@pytest.mark.parametrize(
    "written",
    [
        "eval-seller\u2011guide.txt",  # non-breaking hyphen, as the real model wrote it
        "eval\u2013seller\u2010guide.txt",
        "eval-seller-\u200fguide.txt",  # an invisible direction mark
    ],
)
def test_look_alike_characters_still_match_the_file(written):
    reply = f"في العلبة (مستند متجر المحل: {written})"
    assert strip_unsupported(reply, results(files=["eval-seller-guide.txt"])) == (reply, [])


def test_a_non_breaking_space_in_a_file_name_still_matches():
    reply = "تمام (مستند متجر المحل: service\u202fguide.pdf)"
    assert strip_unsupported(reply, results(files=["service guide.pdf"])) == (reply, [])


def test_another_file_is_still_removed():
    reply = "تمام (مستند متجر المحل: other\u2011guide.txt)"
    cleaned, removed = strip_unsupported(reply, results(files=["eval-seller-guide.txt"]))
    assert cleaned == "تمام" and removed


def test_ordinary_brackets_are_left_alone():
    reply = "السماعات (earbuds) مش بترجع (إلا لو فيها عيب)، والرسوم (60 جنيه)."
    assert strip_unsupported(reply, []) == (reply, [])


def test_only_the_support_agent_is_checked():
    reply = "تمام (سياسة الشحن، بند 3)"
    kept, report = guards.check_reply(reply, [], "", set(), False)
    assert kept == reply and report.removed_citations == []
    cleaned, report = guards.check_reply(reply, [], "", set(), False, check_citations=True)
    assert cleaned == "تمام" and report.removed_citations == ["(سياسة الشحن، بند 3)"]
