import io
import zipfile

import pytest

from ai_commerce_marketplace.rag import parsers
from ai_commerce_marketplace.rag.errors import DocumentError, UnsupportedFileError
from ai_commerce_marketplace.rag.headings import heading_level, section_number
from ai_commerce_marketplace.rag.parsers import parse_document
from tests.rag_files import make_docx, make_pdf


def texts(doc):
    return [(b.kind, b.text) for b in doc.blocks]


def test_txt_headings_and_paragraphs():
    data = "# سياسة الشحن\n\n## 1. الرسوم\nالشحن 60 جنيه.\nسطر تاني.\n\nفقرة تانية.".encode()
    doc = parse_document("shipping.txt", data)
    assert texts(doc) == [
        ("heading", "سياسة الشحن"),
        ("heading", "1. الرسوم"),
        ("text", "الشحن 60 جنيه.\nسطر تاني."),
        ("text", "فقرة تانية."),
    ]
    assert doc.page_count is None


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1256"])
def test_txt_encodings(encoding):
    doc = parse_document("a.TXT", "سياسة الاسترجاع".encode(encoding))
    assert doc.blocks[0].text == "سياسة الاسترجاع"


def test_docx_keeps_order_headings_and_tables():
    data = make_docx(
        [("Heading 1", "Shipping"), ("Normal", "We ship everywhere.")],
        table=[["City", "Days"], ["Cairo", "2"]],
    )
    doc = parse_document("s.docx", data)
    assert texts(doc) == [
        ("heading", "Shipping"),
        ("text", "We ship everywhere."),
        ("text", "City | Days\nCairo | 2"),
    ]


def test_pdf_headings_paragraphs_pages_and_furniture():
    pages = [
        [
            (9, "Dokkan Store"),
            (18, f"Topic {word}"),
            (11, f"The {word} rule is long and wraps to a sec-"),
            (11, f"ond line about the {word} topic."),
            (9, f"Page {n}"),
        ]
        for n, word in enumerate(["first", "second", "third"], start=1)
    ]
    doc = parse_document("p.pdf", make_pdf(pages))
    assert doc.page_count == 3
    assert [(b.kind, b.text, b.page) for b in doc.blocks][:2] == [
        ("heading", "Topic first", 1),
        ("text", "The first rule is long and wraps to a second line about the first topic.", 1),
    ]
    assert all("Dokkan" not in b.text and "Page" not in b.text for b in doc.blocks)
    assert doc.blocks[-1].page == 3


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("a.exe", b"MZ"),
        ("a.pdf", b"not a pdf"),
        ("a.docx", b"%PDF-1.4"),
        ("a.txt", b"%PDF-1.4"),
        ("a.txt", b"ab\x00cd"),
        ("noextension", b"hello"),
    ],
)
def test_wrong_file_types_are_rejected(name, data):
    with pytest.raises(UnsupportedFileError):
        parse_document(name, data)


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("a.txt", b"", "empty_document"),
        ("a.txt", b"  \n \n", "empty_document"),
        ("a.pdf", make_pdf([[]]), "empty_document"),
        ("a.pdf", b"%PDF-1.4 broken", "invalid_document"),
        ("a.docx", b"PK broken", "invalid_document"),
    ],
)
def test_unreadable_files_have_a_code(name, data, code):
    with pytest.raises(DocumentError) as e:
        parse_document(name, data)
    assert e.value.code == code


def test_a_zip_that_is_not_a_word_file_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(DocumentError):
        parse_document("a.docx", buffer.getvalue())


def test_docx_that_unpacks_too_large_is_rejected(monkeypatch):
    monkeypatch.setattr(parsers, "MAX_DOCX_UNPACKED_BYTES", 100)
    with pytest.raises(DocumentError, match="unpacked"):
        parse_document("a.docx", make_docx([("Normal", "x")]))


def test_page_limit(monkeypatch):
    monkeypatch.setattr(parsers, "MAX_PDF_PAGES", 1)
    with pytest.raises(DocumentError) as e:
        parse_document("a.pdf", make_pdf([[(11, "one")], [(11, "two")]]))
    assert e.value.code == "document_too_long"


def test_text_limit(monkeypatch):
    monkeypatch.setattr(parsers, "MAX_TEXT_CHARS", 10)
    with pytest.raises(DocumentError) as e:
        parse_document("a.txt", b"x" * 11)
    assert e.value.code == "document_too_long"


def test_pdf_text_limit_stops_early(monkeypatch):
    monkeypatch.setattr(parsers, "MAX_TEXT_CHARS", 5)
    with pytest.raises(DocumentError) as e:
        parse_document("a.pdf", make_pdf([[(11, "more than five")]]))
    assert e.value.code == "document_too_long"


def test_encrypted_pdf(monkeypatch):
    def locked(*args, **kwargs):
        raise parsers.PDFPasswordIncorrect

    monkeypatch.setattr(parsers, "extract_pages", locked)
    with pytest.raises(DocumentError) as e:
        parse_document("a.pdf", make_pdf([[(11, "x")]]))
    assert e.value.code == "encrypted_document"


@pytest.mark.parametrize(
    ("line", "level"),
    [
        ("# Title", 1),
        ("### Deep", 3),
        ("2. رسوم الشحن", 2),
        ("2.1 Fees: details", 0),
        ("2.1. Fees", 3),
        ("المادة 3: الضمان", 2),
        ("بند 4", 2),
        ("Section 2", 2),
        ("1. افتح الطرد وقت الاستلام وتأكد من سلامة المنتج قبل التوقيع", 0),
        ("1. افتح الطرد.", 0),
        ("14 يوم من التسليم", 0),
        ("نص عادي", 0),
    ],
)
def test_heading_detection(line, level):
    assert heading_level(line) == level


@pytest.mark.parametrize(
    ("title", "number"),
    [("3. رسوم الشحن", 3), ("المادة 12", 12), ("Section 2", 2), ("ضمان 2 سنة", None)],
)
def test_section_number(title, number):
    assert section_number(title) == number
