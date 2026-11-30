"""Rebuild the reading order of a PDF line from the position of its glyphs.

A PDF stores where each glyph is drawn, not the order in which it is read. For Arabic, the
common extractors return reversed words or move numbers to the wrong place ("14 days" ends up
at the other end of the line). So a line is rebuilt from the page itself: take the glyphs from
left to right (the visual order) and undo the right-to-left layout.

1. In a right-to-left page, reverse the whole line.
2. Runs that are read left to right (Latin words, numbers) are reversed back.
3. Brackets are repaired, because PDF producers disagree on which character a mirrored
   bracket maps to.

This covers the Arabic + English + numbers mix of store policies. It is not a full
implementation of the Unicode bidirectional algorithm.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace

_RTL = {"R", "AL"}
_LTR_CHARS = {"L", "EN", "AN"}
_BRACKETS = {"(": ")", ")": "(", "[": "]", "]": "["}
_NUMBER_SPLITTERS = {"-", "+", "\u2212"}
_SPACE_GAP = 0.25  # a horizontal gap wider than this share of the font size is a space


@dataclass(frozen=True)
class Glyph:
    text: str  # usually one character; a ligature carries several, already in reading order
    x0: float
    x1: float
    size: float


def direction(text: str) -> str:
    """ "rtl", "ltr" or "neutral", from the first strong or numeric character."""
    for ch in text:
        kind = unicodedata.bidirectional(ch)
        if kind in _RTL:
            return "rtl"
        if kind in _LTR_CHARS:
            return "ltr"
    return "neutral"


def is_rtl_text(text: str) -> bool:
    """True when most of the letters are right-to-left (used as the page direction)."""
    rtl = ltr = 0
    for ch in text:
        kind = unicodedata.bidirectional(ch)
        rtl += kind in _RTL
        ltr += kind == "L"
    return rtl > ltr


def _is_mark(text: str) -> bool:
    return all(unicodedata.combining(ch) for ch in text)


def _attach_marks(glyphs: Sequence[Glyph]) -> list[Glyph]:
    """Join each combining mark (shadda, fatha) to the letter it is drawn on."""
    bases = [g for g in glyphs if not _is_mark(g.text)]
    marks: dict[int, str] = {}
    for mark in (g for g in glyphs if _is_mark(g.text)):
        if not bases:
            break
        centre = (mark.x0 + mark.x1) / 2

        def distance(i: int, at: float = centre) -> float:
            g = bases[i]
            return 0.0 if g.x0 <= at <= g.x1 else min(abs(g.x0 - at), abs(g.x1 - at))

        nearest = min(range(len(bases)), key=distance)
        marks[nearest] = marks.get(nearest, "") + mark.text
    return [replace(g, text=g.text + marks.get(i, "")) for i, g in enumerate(bases)]


def _with_spaces(glyphs: Sequence[Glyph]) -> list[str]:
    """Glyph texts from left to right, with a space wherever the page leaves a gap."""
    out: list[str] = []
    right_edge: float | None = None
    for g in glyphs:
        if right_edge is not None and g.x0 - right_edge > g.size * _SPACE_GAP:
            if out and not out[-1].isspace() and not g.text.isspace():
                out.append(" ")
        out.append(g.text)
        right_edge = g.x1 if right_edge is None else max(right_edge, g.x1)
    return out


def _reverse_runs(items: list[str], run_direction: str) -> list[str]:
    """Reverse every maximal run of ``run_direction`` text inside ``items``.

    Neutral characters join a run when they sit between two letters of that direction
    ("Master Card"), or between two numbers with no space ("5,000", "2026/10/01"). Numbers
    separated by a space or a hyphen stay apart: in Arabic text the page already placed them
    from right to left ("2026-10-01" is drawn as "01-10-2026").
    """
    kinds = [direction(t) for t in items]
    out = list(items)
    i = 0
    while i < len(items):
        if kinds[i] != run_direction:
            i += 1
            continue
        end = i
        j = i + 1
        while j < len(items):
            if kinds[j] == "neutral":
                j += 1
                continue
            if kinds[j] != run_direction:
                break
            gap = items[end + 1 : j]
            splits = any(t.isspace() or t in _NUMBER_SPLITTERS for t in gap)
            has_letter = any(
                unicodedata.bidirectional(c) in _RTL | {"L"} for c in items[end] + items[j]
            )
            if splits and not has_letter:
                break
            end = j
            j += 1
        out[i : end + 1] = reversed(items[i : end + 1])
        i = end + 1
    return out


def _unmatched(text: str) -> int:
    """How many brackets are out of order in ``text``."""
    bad = 0
    for opening, closing in (("(", ")"), ("[", "]")):
        depth = 0
        for ch in text:
            if ch == opening:
                depth += 1
            elif ch == closing:
                if depth:
                    depth -= 1
                else:
                    bad += 1
        bad += depth
    return bad


def _repair_brackets(text: str) -> str:
    mirrored = "".join(_BRACKETS.get(ch, ch) for ch in text)
    return mirrored if _unmatched(mirrored) < _unmatched(text) else text


def line_text(glyphs: Sequence[Glyph], *, rtl: bool) -> str:
    """The text of one line in reading order. ``rtl`` is the direction of the page."""
    ordered = sorted(glyphs, key=lambda g: (g.x0, g.x1))
    items = _with_spaces(_attach_marks(ordered))
    if not rtl:
        if any(direction(t) == "rtl" for t in items):
            items = _reverse_runs(items, "rtl")
        return "".join(items).strip()
    if not any(direction(t) == "rtl" for t in items):
        return "".join(items).strip()  # an English line inside an Arabic page
    text = "".join(_reverse_runs(items[::-1], "ltr"))
    text = re.sub(r"%(\d+(?:[.,]\d+)*)", r"\1%", text)  # "%50" -> "50%"
    return _repair_brackets(text).strip()
