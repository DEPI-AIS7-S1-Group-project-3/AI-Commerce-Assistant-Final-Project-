"""Read PDF, DOCX and TXT files into headings and paragraphs.

The file type is checked from the content, not only from the name. Every failure is a
``DocumentError`` with a code the API returns as it is. Scanned PDFs (pictures of text) are
rejected: there is no OCR.
"""

import io
import logging
import statistics
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from docx import Document as open_docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pdfminer.high_level import extract_pages
from pdfminer.layout import LTChar, LTContainer
from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect

from ai_commerce_marketplace.rag.bidi import Glyph, is_rtl_text, line_text
from ai_commerce_marketplace.rag.cleaning import clean_blocks, strip_page_furniture
from ai_commerce_marketplace.rag.errors import DocumentError, UnsupportedFileError
from ai_commerce_marketplace.rag.headings import (
    MAX_HEADING_CHARS,
    heading_level,
    heading_text,
)
from ai_commerce_marketplace.rag.types import Block, FileType, ParsedDocument

MAX_PDF_PAGES = 100
MAX_DOCX_UNPACKED_BYTES = 50 * 1024 * 1024  # guards against "zip bombs"
MAX_TEXT_CHARS = 500_000
_LARGE_FONT = 1.15  # a line this much bigger than the body text is a heading
_PARAGRAPH_GAP = 1.0  # vertical gap, in font sizes, that starts a new paragraph

logging.getLogger("pdfminer").setLevel(logging.ERROR)  # it warns about every odd font


def detect_file_type(filename: str, data: bytes) -> FileType:
    suffix = PurePath(filename).suffix.lower()
    if suffix == ".pdf" and data[:1024].lstrip().startswith(b"%PDF-"):
        return "pdf"
    if suffix == ".docx" and data.startswith(b"PK"):
        return "docx"
    if suffix == ".txt" and not data.startswith((b"%PDF-", b"PK\x03\x04")):
        return "txt"
    raise UnsupportedFileError()


def parse_document(filename: str, data: bytes) -> ParsedDocument:
    """Cleaned headings and paragraphs of an uploaded file."""
    if not data:
        raise DocumentError("The file is empty", code="empty_document")
    file_type = detect_file_type(filename, data)
    parser = {"pdf": _parse_pdf, "docx": _parse_docx, "txt": _parse_txt}[file_type]
    raw, pages = parser(data)
    blocks = clean_blocks(raw)
    if not blocks:
        message = "No text found in the file"
        if file_type == "pdf":
            message += ". Scanned (image only) PDFs are not supported"
        raise DocumentError(message, code="empty_document")
    if sum(len(b.text) for b in blocks) > MAX_TEXT_CHARS:
        raise DocumentError("The document has too much text", code="document_too_long")
    return ParsedDocument(file_type, blocks, pages)


# ---------------------------------------------------------------- plain text
def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        if b"\x00" in data:
            raise UnsupportedFileError("The file is not a text file")
        encodings = ["utf-8-sig", "cp1256"]  # cp1256: Arabic text saved by old Windows tools
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DocumentError("The text encoding is not supported; save the file as UTF-8")


def _text_blocks(text: str) -> list[Block]:
    blocks: list[Block] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            blocks.append(Block("\n".join(paragraph)))
            paragraph.clear()

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.strip()
        level = heading_level(line) if line else 0
        if level:
            flush()
            blocks.append(Block(heading_text(line), "heading", level))
        elif line:
            paragraph.append(line)
        else:
            flush()
    flush()
    return blocks


def _parse_txt(data: bytes) -> tuple[list[Block], None]:
    return _text_blocks(_decode(data)), None


# ---------------------------------------------------------------------- DOCX
def _docx_items(parent: Any) -> Iterator[Any]:
    """Paragraphs and tables in reading order, including those inside content controls."""
    for child in parent.iterchildren():
        if child.tag in (qn("w:p"), qn("w:tbl")):
            yield child
        elif child.tag in (qn("w:sdt"), qn("w:sdtContent")):
            yield from _docx_items(child)


def _docx_level(paragraph: Paragraph) -> int:
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    if style == "Title":
        return 1
    if style.startswith("Heading "):
        number = style.removeprefix("Heading ")
        return int(number) if number.isdigit() else 2
    return 0


def _table_text(table: Table) -> str:
    rows = []
    for row in table.rows:
        cells: list[str] = []
        previous = None
        for cell in row.cells:
            if cell._tc is previous:  # a merged cell is listed once per column
                continue
            previous = cell._tc
            cells.append(" ".join(cell.text.split()))
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _parse_docx(data: bytes) -> tuple[list[Block], None]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > MAX_DOCX_UNPACKED_BYTES:
                raise DocumentError("The document is too large when unpacked")
        document = open_docx(io.BytesIO(data))
        blocks: list[Block] = []
        for element in _docx_items(document.element.body):
            if element.tag == qn("w:tbl"):
                blocks.append(Block(_table_text(Table(element, document))))
                continue
            paragraph = Paragraph(element, document)
            text = paragraph.text.strip()
            if not text:
                continue
            level = _docx_level(paragraph) or heading_level(text)
            if level:
                blocks.append(Block(heading_text(text), "heading", level))
            else:
                blocks.append(Block(text))
    except DocumentError:
        raise
    except Exception as e:  # a damaged file can fail in many places inside the library
        raise DocumentError("The DOCX file is damaged or not a Word document") from e
    return blocks, None


# ----------------------------------------------------------------------- PDF
@dataclass(frozen=True)
class _Line:
    text: str
    top: float
    bottom: float
    size: float


def _chars(item: Any) -> Iterator[LTChar]:
    if isinstance(item, LTChar):
        yield item
    elif isinstance(item, LTContainer):
        for child in item:
            yield from _chars(child)


def _group_lines(chars: list[LTChar]) -> list[list[LTChar]]:
    """Characters that share a baseline, top line first."""
    lines: list[list[LTChar]] = []
    baseline = size = 0.0
    # Marks sit above or below the baseline, so they are placed after the letters.
    ordered = sorted(chars, key=lambda c: (-c.matrix[5], c.x0))
    marks = [c for c in ordered if c.x1 - c.x0 < 0.01]
    for char in (c for c in ordered if c.x1 - c.x0 >= 0.01):
        y = char.matrix[5]
        if lines and abs(baseline - y) <= 0.35 * max(size, char.size):
            lines[-1].append(char)
            size = max(size, char.size)
        else:
            lines.append([char])
            baseline, size = y, char.size
    for mark in marks:
        if lines:
            min(lines, key=lambda ln: abs(ln[0].matrix[5] - mark.matrix[5])).append(mark)
    return lines


def _pdf_pages(data: bytes) -> list[list[_Line]]:
    pages: list[list[list[LTChar]]] = []
    total = 0
    for number, page in enumerate(extract_pages(io.BytesIO(data), laparams=None), start=1):
        if number > MAX_PDF_PAGES:
            raise DocumentError(
                f"The PDF has more than {MAX_PDF_PAGES} pages", code="document_too_long"
            )
        chars = list(_chars(page))
        total += len(chars)
        if total > MAX_TEXT_CHARS:  # stop early: a small file can unpack into huge pages
            raise DocumentError("The document has too much text", code="document_too_long")
        pages.append(_group_lines(chars))
    result = []
    for grouped in pages:
        page_rtl = is_rtl_text("".join(c.get_text() for line in grouped for c in line))
        lines = []
        for line in grouped:
            glyphs = [Glyph(c.get_text(), c.x0, c.x1, c.size) for c in line]
            text = line_text(glyphs, rtl=page_rtl)
            if text:
                size = statistics.median(c.size for c in line)
                baseline = line[0].matrix[5]
                lines.append(_Line(text, baseline + size, baseline, size))
        result.append(lines)
    return result


def _pdf_blocks(pages: list[list[_Line]]) -> list[Block]:
    sizes = [ln.size for page in pages for ln in page for _ in ln.text]
    body = statistics.median(sizes) if sizes else 0.0
    furniture = strip_page_furniture([[ln.text for ln in page] for page in pages])
    blocks: list[Block] = []
    for number, (page, drop) in enumerate(zip(pages, furniture, strict=True), start=1):
        paragraph: list[str] = []
        previous: _Line | None = None

        def flush(page_no: int = number, parts: list[str] = paragraph) -> None:
            if parts:
                blocks.append(Block(_join_lines(parts), page=page_no))
                parts.clear()

        for index, line in enumerate(page):
            if index in drop:
                continue
            level = heading_level(line.text)
            if not level and line.size >= body * _LARGE_FONT:
                if len(line.text) <= MAX_HEADING_CHARS:
                    level = 1
            if level:
                flush()
                blocks.append(Block(heading_text(line.text), "heading", level, number))
            else:
                if previous and previous.bottom - line.top > _PARAGRAPH_GAP * line.size:
                    flush()
                paragraph.append(line.text)
            previous = line
        flush()
    return blocks


def _join_lines(lines: list[str]) -> str:
    """Join wrapped lines, repairing English words split with a hyphen."""
    text = lines[0]
    for line in lines[1:]:
        if text.endswith("-") and text[-2:-1].isascii() and text[-2:-1].isalpha():
            if line[:1].isascii() and line[:1].islower():
                text = text[:-1] + line
                continue
        # Keep list items on their own lines; join wrapped sentences with a space.
        separator = "\n" if line.startswith(("-", "•", "*", "▪", "●")) else " "
        text += separator + line
    return text


def _parse_pdf(data: bytes) -> tuple[list[Block], int]:
    try:
        pages = _pdf_pages(data)
    except DocumentError:
        raise
    except (PDFPasswordIncorrect, PDFEncryptionError) as e:
        raise DocumentError("The PDF is password protected", code="encrypted_document") from e
    except Exception as e:  # pdfminer raises many different errors on damaged files
        raise DocumentError("The PDF file is damaged or cannot be read") from e
    return _pdf_blocks(pages), len(pages)
