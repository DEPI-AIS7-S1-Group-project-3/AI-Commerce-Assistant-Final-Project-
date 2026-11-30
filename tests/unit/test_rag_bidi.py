"""Reading order of PDF lines. The glyphs are given as a PDF draws them: left to right."""

import pytest

from ai_commerce_marketplace.rag.bidi import Glyph, is_rtl_text, line_text


def drawn(visual: str) -> list[Glyph]:
    """One glyph per character, placed from left to right."""
    return [Glyph(ch, i * 10.0, i * 10.0 + 10.0, 10.0) for i, ch in enumerate(visual)]


def rtl_visual(logical: str) -> str:
    """How an Arabic-only line looks from left to right."""
    return logical[::-1]


def test_arabic_line_is_reversed_back():
    assert line_text(drawn(rtl_visual("مدة الإرجاع")), rtl=True) == "مدة الإرجاع"


@pytest.mark.parametrize("number", ["14", "5,000", "7.5", "2026/10/01"])
def test_numbers_inside_arabic_keep_their_digits_and_place(number):
    visual = rtl_visual("يوم") + f" {number} " + rtl_visual("خلال")
    assert line_text(drawn(visual), rtl=True) == f"خلال {number} يوم"


def test_hyphenated_date_is_drawn_reversed_and_read_back():
    visual = "01-10-2026 " + rtl_visual("بتاريخ")
    assert line_text(drawn(visual), rtl=True) == "بتاريخ 2026-10-01"


def test_english_words_inside_arabic_stay_in_order():
    visual = rtl_visual("متاح") + " Master Card " + rtl_visual("بكارت")
    assert line_text(drawn(visual), rtl=True) == "بكارت Master Card متاح"


@pytest.mark.parametrize("drawn_percent", ["%50", "50%"])
def test_percent_sign_follows_the_number(drawn_percent):
    visual = f"{drawn_percent} " + rtl_visual("خصم")
    assert line_text(drawn(visual), rtl=True) == "خصم 50%"


@pytest.mark.parametrize(("left", "right"), [("(", ")"), (")", "(")])
def test_brackets_are_repaired_for_both_kinds_of_producer(left, right):
    visual = left + rtl_visual("صحية") + right + " " + rtl_visual("لأسباب")
    assert line_text(drawn(visual), rtl=True) == "لأسباب (صحية)"


def test_spaces_come_from_gaps_when_the_pdf_has_no_space_glyph():
    glyphs = [Glyph("o", 0, 5, 10), Glyph("n", 5, 10, 10), Glyph("x", 18, 23, 10)]
    assert line_text(glyphs, rtl=False) == "on x"


def test_combining_mark_joins_the_letter_under_it():
    glyphs = [Glyph("ع", 0, 10, 10), Glyph("ج", 10, 20, 10), Glyph("ّ", 15, 15, 10)]
    glyphs.append(Glyph("ر", 20, 30, 10))
    assert line_text(glyphs, rtl=True) == "رجّع"


def test_ligature_glyph_is_not_split_or_reversed():
    glyphs = [Glyph("ع", 0, 10, 10), Glyph("لا", 10, 20, 10)]
    assert line_text(glyphs, rtl=True) == "لاع"


def test_english_line_is_untouched_in_either_page_direction():
    assert line_text(drawn("Refunds (7 days)"), rtl=True) == "Refunds (7 days)"
    assert line_text(drawn("Refunds (7 days)"), rtl=False) == "Refunds (7 days)"


def test_arabic_word_inside_an_english_line():
    visual = "Say " + rtl_visual("شكرا") + " now"
    assert line_text(drawn(visual), rtl=False) == "Say شكرا now"


def test_page_direction_follows_the_majority_of_letters():
    assert is_rtl_text("سياسة الإرجاع Visa")
    assert not is_rtl_text("Return policy سياسة")
