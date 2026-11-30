import pytest

from ai_commerce_marketplace.core.enums import PolicyType
from ai_commerce_marketplace.rag.chunking import chunk_blocks
from ai_commerce_marketplace.rag.metadata import detect_language, detect_policy_type
from ai_commerce_marketplace.rag.types import Block


def h(text, level=1, page=None):
    return Block(text, "heading", level, page)


def test_one_chunk_per_short_section_with_its_heading_path():
    chunks = chunk_blocks(
        [h("سياسة المتجر"), h("1. الشحن", 2), Block("60 جنيه."), h("2. الضمان", 2), Block("سنة.")]
    )
    assert [(c.index, c.section_title, c.section_no, c.content) for c in chunks] == [
        (0, "سياسة المتجر > 1. الشحن", 1, "60 جنيه."),
        (1, "سياسة المتجر > 2. الضمان", 2, "سنة."),
    ]
    assert [c.policy_type for c in chunks] == ["shipping", "warranty"]


def test_sibling_and_parent_headings_replace_each_other():
    chunks = chunk_blocks(
        [h("A"), h("B", 2), Block("one"), h("C", 2), Block("two"), h("D"), Block("three")]
    )
    assert [c.section_title for c in chunks] == ["A > B", "A > C", "D"]


def test_long_section_is_split_on_sentences_with_overlap():
    sentences = [f"Rule number {i} says something useful." for i in range(30)]
    chunks = chunk_blocks([Block(" ".join(sentences))], size=200, overlap=50)
    assert len(chunks) > 1
    assert all(len(c.content) <= 200 and c.content.endswith(".") for c in chunks)
    for before, after in zip(chunks, chunks[1:], strict=False):
        assert before.content.endswith(after.content.split(". ")[0] + ".")
    assert all(any(s in c.content for c in chunks) for s in sentences)


def test_no_overlap_repeats_nothing():
    text = " ".join(f"Sentence {i}." for i in range(40))
    chunks = chunk_blocks([Block(text)], size=100, overlap=0)
    assert " ".join(c.content for c in chunks) == text


def test_arabic_question_mark_ends_a_sentence():
    text = " ".join(["ينفع ترجع المنتج بعد فتحه؟"] * 12)
    chunks = chunk_blocks([Block(text)], size=100, overlap=0)
    assert all(c.content.endswith("؟") for c in chunks)


def test_huge_sentence_and_huge_word_never_exceed_the_size():
    blocks = [Block("word " * 100 + "x" * 450)]
    chunks = chunk_blocks(blocks, size=120, overlap=30)
    assert all(0 < len(c.content) <= 120 for c in chunks)
    assert sum(c.content.count("x") for c in chunks) >= 450


def test_pages_are_tracked_across_a_section():
    chunks = chunk_blocks([h("T", page=1), Block("first.", page=1), Block("second.", page=2)])
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 2)
    assert chunks[0].content == "first.\n\nsecond."


def test_headings_without_text_are_not_lost():
    assert [c.content for c in chunk_blocks([h("Only title")])] == ["Only title"]
    trailing = chunk_blocks([h("A"), Block("body"), h("Closing note")])
    assert [c.content for c in trailing] == ["body", "Closing note"]


def test_short_list_items_read_as_headings_are_kept():
    blocks = [
        h("Areas"),
        h("1. Cairo", 2),
        h("2. Giza", 2),
        h("3. Alexandria", 2),
        h("Fees"),
        Block("60 EGP."),
    ]
    chunks = chunk_blocks(blocks)
    assert [(c.section_title, c.content) for c in chunks] == [
        (None, "Areas\n1. Cairo\n2. Giza\n3. Alexandria"),
        ("Fees", "60 EGP."),
    ]


def test_list_under_a_section_with_text_keeps_the_path():
    blocks = [h("Areas"), Block("We cover:"), h("1. Cairo", 2), h("2. Giza", 2)]
    chunks = chunk_blocks(blocks)
    assert [(c.section_title, c.content) for c in chunks] == [
        ("Areas", "We cover:"),
        ("Areas", "1. Cairo\n2. Giza"),
    ]


def test_empty_input():
    assert chunk_blocks([]) == []


def test_uploader_choice_wins_over_detection():
    chunks = chunk_blocks([h("الضمان"), Block("نص")], policy_type=PolicyType.PAYMENT)
    assert chunks[0].policy_type == "payment"


def test_document_type_is_used_when_a_section_names_no_topic():
    chunks = chunk_blocks([h("1. المدة", 2), Block("14 يوم.")], title="سياسة الإرجاع")
    assert chunks[0].policy_type == "returns"


@pytest.mark.parametrize(("size", "overlap"), [(50, 0), (200, 100), (200, -1)])
def test_bad_settings_are_rejected(size, overlap):
    with pytest.raises(ValueError):
        chunk_blocks([Block("x")], size=size, overlap=overlap)


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("سياسة الشحن والتوصيل", "shipping"),
        ("الإرجاع والاسترداد", "returns"),
        ("Warranty terms", "warranty"),
        ("إلغاء الطلب", "cancellation"),
        ("طرق الدفع", "payment"),
        ("والضمان", "warranty"),
        ("للشحن", "shipping"),
        ("بعد التسليم", None),
        ("Privacy", "privacy"),
        ("الشحن والضمان", None),
        ("مقدمة", None),
    ],
)
def test_policy_type_from_a_title(title, expected):
    assert detect_policy_type(title) == expected


def test_policy_type_from_the_body_needs_a_clear_winner():
    assert detect_policy_type("", "الضمان سنة. الضمان لا يشمل الكسر. مركز صيانة.") == "warranty"
    assert detect_policy_type("", "الضمان سنة والشحن مجاني") is None


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("الشحن مجاني", "ar"),
        ("Free shipping", "en"),
        ("الدفع بـ Visa Card", "mixed"),
        ("12", "mixed"),
    ],
)
def test_language(text, language):
    assert detect_language(text) == language
