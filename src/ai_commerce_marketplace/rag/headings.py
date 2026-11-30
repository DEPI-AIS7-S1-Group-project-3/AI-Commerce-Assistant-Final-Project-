"""Recognize headings in text that carries no styling (TXT files and PDF lines)."""

import re

MAX_HEADING_CHARS = 80

_MARKDOWN = re.compile(r"^(#{1,6})\s+(.+)$")
_NAMED = re.compile(
    r"^(?:(?:ال)?(?:باب|فصل)|(?:ال)?(?:ماده|مادة|بند|قسم)|chapter|section|article|part)"
    r"\s*[\(\[]?(?:\d+|[٠-٩]+|الاول[ىي]?|الأول[ىي]?|الثاني[ةه]?|الثالث[ةه]?)",
    re.I,
)
_NUMBERED = re.compile(r"^(\d{1,3}(?:\.\d{1,3})*)\s*[.)\-:]\s*(\D.*)$")
_SENTENCE_END = (".", "،", "؛", ",", ";", "!", "؟", "?")
_NUMBER_IN_HEADING = re.compile(r"\d{1,4}")


def heading_level(line: str) -> int:
    """0 when ``line`` is ordinary text, otherwise its depth (1 is the highest)."""
    line = line.strip()
    markdown = _MARKDOWN.match(line)
    if markdown:
        return len(markdown.group(1))
    if len(line) > MAX_HEADING_CHARS or line.endswith(_SENTENCE_END):
        return 0
    if _NAMED.match(line):
        return 2
    numbered = _NUMBERED.match(line)
    # A numbered list item reads like a sentence; a heading is only a few words.
    if numbered and len(numbered.group(2).split()) <= 8:
        return 2 + numbered.group(1).count(".")
    return 0


def heading_text(line: str) -> str:
    markdown = _MARKDOWN.match(line.strip())
    return markdown.group(2).strip() if markdown else line.strip()


def section_number(title: str) -> int | None:
    """The number a heading starts with ("3. Fees", "المادة 3"), used in citations."""
    title = title.strip()
    if not (_NUMBERED.match(title) or _NAMED.match(title)):
        return None
    found = _NUMBER_IN_HEADING.search(title)
    return int(found.group(0)) if found else None
