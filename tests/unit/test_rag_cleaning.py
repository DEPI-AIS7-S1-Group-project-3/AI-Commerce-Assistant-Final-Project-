from ai_commerce_marketplace.rag.cleaning import clean_blocks, clean_text, strip_page_furniture
from ai_commerce_marketplace.rag.types import Block


def test_presentation_forms_become_normal_letters():
    assert clean_text("ﻣﺪﺓ ﻻ") == "مدة لا"


def test_invisible_characters_and_tatweel_are_removed():
    assert clean_text("﻿الـــشحن‏ مج​اني­") == "الشحن مجاني"


def test_arabic_letters_are_not_folded():
    text = "إرجاع الأجهزة على مدى ١٤ يوم"
    assert clean_text(text) == text


def test_whitespace_and_stray_codes():
    assert clean_text("  a\t  b (cid:12)\r\n\r\n\r\n\r\nc \x07 .") == "a b\n\nc."


def test_lone_surrogates_are_removed():
    assert clean_text("a\ud800b") == "ab"


def test_cleaning_twice_changes_nothing():
    once = clean_text("مصاريف  الشحـن : 60 جنيه ؟")
    assert clean_text(once) == once


def test_empty_blocks_are_dropped():
    assert clean_blocks([Block("‏  "), Block(" x ", page=2)]) == (Block("x", page=2),)


def test_repeated_header_footer_and_page_numbers_are_found():
    pages = [
        ["Dokkan Store", f"rule {w}", f"more {w}", f"Page {i}"] for i, w in enumerate("abc", 1)
    ]
    assert strip_page_furniture(pages) == [{0, 3}] * 3


def test_bare_page_number_is_dropped_on_a_two_page_file():
    pages = [["title", "body", "1"], ["body two", "- 2 -"]]
    assert strip_page_furniture(pages) == [{2}, {1}]


def test_lines_that_differ_only_by_a_number_are_kept():
    pages = [[f"Fee is {n} EGP", "x" * n, "y" * n, f"z {n}"] for n in (1, 2, 3)]
    assert strip_page_furniture(pages) == [set(), set(), set()]


def test_a_single_page_loses_nothing():
    assert strip_page_furniture([["2026", "text"]]) == [set()]
