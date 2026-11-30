"""Split a parsed document into pieces that are searched and cited on their own.

Chunks follow the structure of the document: a chunk never crosses a heading, so each one has
one section to cite. A section longer than ``size`` characters is split between paragraphs,
then between sentences, then between words. Neighbouring chunks of the same section share
about ``overlap`` characters of whole sentences, so a rule is not cut from its condition.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from ai_commerce_marketplace.core.enums import PolicyType
from ai_commerce_marketplace.rag.headings import section_number
from ai_commerce_marketplace.rag.metadata import detect_language, detect_policy_type
from ai_commerce_marketplace.rag.types import Block, Chunk

DEFAULT_SIZE = 900
DEFAULT_OVERLAP = 150
_SENTENCE_BREAK = re.compile(r"(?<=[.!?؟۔])\s+|\n+")


@dataclass(frozen=True)
class _Piece:
    """A sentence (or part of a very long one) with what separates it from the previous."""

    text: str
    separator: str
    page: int | None


@dataclass(frozen=True)
class _Section:
    path: tuple[str, ...]
    blocks: tuple[Block, ...]


def _sections(blocks: Sequence[Block]) -> list[_Section]:
    """Group the text under its heading path.

    A heading that has text below it, directly or through sub-headings, becomes part of the
    path. A heading with nothing below it is kept as text, so that a short numbered list read
    as headings is never lost.
    """
    sections: list[_Section] = []
    stack: list[tuple[int, Block]] = []  # (position in the document, heading)
    body: list[Block] = []
    used: set[int] = set()  # headings that already label some text
    orphans: list[tuple[int, Block, tuple[str, ...]]] = []  # with the path above each

    def close() -> None:
        if body:
            sections.append(_Section(tuple(h.text for _, h in stack), tuple(body)))
            body.clear()

    def keep_orphans() -> None:
        if not orphans:
            return
        orphans.sort(key=lambda item: item[0])
        path = min(orphans, key=lambda item: item[1].level)[2]
        text = "\n".join(h.text for _, h, _ in orphans)
        sections.append(_Section(path, (Block(text, page=orphans[0][1].page),)))
        orphans.clear()

    def pop_to(level: int) -> None:
        while stack and stack[-1][1].level >= level:
            position, heading = stack.pop()
            if position not in used:
                above = tuple(h.text for i, h in stack if i in used)
                orphans.append((position, heading, above))

    for position, block in enumerate(blocks):
        if block.kind == "heading":
            close()
            pop_to(block.level)
            stack.append((position, block))
        else:
            if not body:
                used.update(i for i, _ in stack)
                keep_orphans()
            body.append(block)
    close()
    pop_to(0)
    keep_orphans()
    return sections


def _split_long(sentence: str, size: int) -> list[str]:
    """Cut a sentence longer than ``size`` between words (or inside a huge word)."""
    parts: list[str] = []
    current = ""
    for word in sentence.split(" "):
        while len(word) > size:
            if current:
                parts.append(current)
                current = ""
            parts.append(word[:size])
            word = word[size:]
        if current and len(current) + 1 + len(word) > size:
            parts.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current:
        parts.append(current)
    return parts


def _pieces(blocks: Sequence[Block], size: int) -> list[_Piece]:
    pieces: list[_Piece] = []
    for block in blocks:
        separator = "\n\n"
        position = 0
        breaks = [*_SENTENCE_BREAK.finditer(block.text), None]
        for found in breaks:
            end = found.start() if found else len(block.text)
            for part in _split_long(block.text[position:end], size):
                pieces.append(_Piece(part, separator, block.page))
                separator = " "
            if found:
                separator = "\n" if "\n" in found.group(0) else " "
                position = found.end()
    return pieces


def _joined(pieces: Sequence[_Piece]) -> str:
    return "".join((p.separator if i else "") + p.text for i, p in enumerate(pieces))


def _pack(pieces: list[_Piece], size: int, overlap: int) -> list[list[_Piece]]:
    groups: list[list[_Piece]] = []
    current: list[_Piece] = []
    fresh = 0  # pieces in ``current`` that are not repeated from the previous group
    for piece in pieces:
        if fresh and len(_joined([*current, piece])) > size:
            groups.append(current)
            tail: list[_Piece] = []
            for old in reversed(current):
                if len(_joined([old, *tail])) > overlap:
                    break
                tail.insert(0, old)
            current, fresh = tail, 0
            # Drop repeated sentences if the new piece would not fit beside them.
            while current and len(_joined([*current, piece])) > size:
                current.pop(0)
        current.append(piece)
        fresh += 1
    if fresh:
        groups.append(current)
    return groups


def chunk_blocks(
    blocks: Sequence[Block],
    *,
    policy_type: PolicyType | None = None,
    title: str = "",
    size: int = DEFAULT_SIZE,
    overlap: int = DEFAULT_OVERLAP,
) -> list[Chunk]:
    """Chunks in reading order.

    ``policy_type`` is the uploader's choice and applies to every chunk. Without it, each
    section is labelled from its own headings, falling back to the type of the whole
    document (``title`` is usually the file name).
    """
    if size < 100 or not 0 <= overlap < size // 2:
        raise ValueError("size must be at least 100 and overlap less than half of it")
    first_heading = next((b.text for b in blocks if b.kind == "heading"), "")
    document_type = detect_policy_type(f"{title} {first_heading}", " ".join(b.text for b in blocks))
    chunks: list[Chunk] = []
    for section in _sections(blocks):
        path = " > ".join(section.path) or None
        own = section.path[-1] if section.path else ""
        number = section_number(own) if own else None
        for group in _pack(_pieces(section.blocks, size), size, overlap):
            content = _joined(group)
            kind = policy_type
            if kind is None:
                # The deepest heading that names a topic wins.
                named = (detect_policy_type(h) for h in reversed(section.path))
                kind = next((n for n in named if n), None) or document_type or PolicyType.GENERAL
            pages = [p.page for p in group if p.page is not None]
            chunks.append(
                Chunk(
                    index=len(chunks),
                    content=content,
                    section_title=path,
                    section_no=number,
                    page_start=min(pages) if pages else None,
                    page_end=max(pages) if pages else None,
                    language=detect_language(f"{own} {content}"),
                    policy_type=str(kind),
                )
            )
    return chunks
