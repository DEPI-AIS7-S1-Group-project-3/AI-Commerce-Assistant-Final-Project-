"""Make extracted text consistent without changing what it says.

Stored text is quoted back to customers, so Arabic letters are **not** normalized here
(no hamza or taa marbuta folding). Search normalizes its own copy with ``nlp.arabic``.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence

from ai_commerce_marketplace.rag.types import Block

# Zero-width and direction marks, soft hyphen, byte-order mark, tatweel (kashida)
_INVISIBLE = re.compile("[­؜​-‏‪-‮⁠⁦-⁩﻿ـ]")
_PRESENTATION = re.compile("[ﬀ-﷿ﹰ-ﻼ]+")  # ligatures and Arabic glyph forms
# Control codes, unmapped PDF glyphs, and lone surrogates (the database cannot store them)
_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffd]|\(cid:\d+\)")
_SPACES = re.compile(r"[^\S\n]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_SPACE_BEFORE_PUNCT = re.compile(r" +([،؛؟.,;:!?])(?=\s|$)")

_PAGE_NUMBER = re.compile(
    r"^[\W_]*(?:(?:page|صفحة|صفحه|ص)\s*)?\d{1,4}(?:\s*(?:/|of|من)\s*\d{1,4})?[\W_]*$", re.I
)
_PAGE_REFERENCE = re.compile(r"((?:page|صفحة|صفحه)\s*)\d+", re.I)
_EDGE_LINES = 2  # how many lines at the top and bottom of a page may be header or footer
_MIN_PAGES = 3  # fewer pages than this cannot show that a line repeats
_REPEAT_SHARE = 0.6


def clean_text(text: str) -> str:
    """Normalize one piece of text. Safe to run twice."""
    text = _PRESENTATION.sub(lambda m: unicodedata.normalize("NFKC", m.group(0)), text)
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub("", text)
    text = _SPACES.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    return _BLANK_LINES.sub("\n\n", text).strip()


def clean_blocks(blocks: Sequence[Block]) -> tuple[Block, ...]:
    """Clean every block and drop the ones left empty."""
    cleaned = (Block(clean_text(b.text), b.kind, b.level, b.page) for b in blocks)
    return tuple(b for b in cleaned if b.text)


def _signature(line: str) -> str:
    return _PAGE_REFERENCE.sub(r"\1#", clean_text(line))


def strip_page_furniture(pages: Sequence[Sequence[str]]) -> list[set[int]]:
    """Find headers, footers and page numbers.

    Takes the lines of every page (top to bottom) and returns, for each page, the indexes of
    the lines to drop. Only lines at the edges of a page are candidates.
    """
    edges: list[set[int]] = []
    seen: Counter[str] = Counter()
    for lines in pages:
        n = len(lines)
        edge = {i for i in range(n) if i < _EDGE_LINES or i >= n - _EDGE_LINES}
        edges.append(edge)
        seen.update({_signature(lines[i]) for i in edge})
    repeated: set[str] = set()
    if len(pages) >= _MIN_PAGES:
        needed = max(_MIN_PAGES, round(len(pages) * _REPEAT_SHARE))
        repeated = {s for s, count in seen.items() if s and count >= needed}
    drop: list[set[int]] = []
    for lines, edge in zip(pages, edges, strict=True):
        outermost = {0, len(lines) - 1} if len(pages) > 1 else set()
        drop.append(
            {
                i
                for i in edge
                if _signature(lines[i]) in repeated
                or (i in outermost and _PAGE_NUMBER.match(clean_text(lines[i])))
            }
        )
    return drop
