"""The source notes under a policy answer: how they are written and how they are checked.

The search tools hand the model a ready note for every passage. A note in the reply that matches
no passage retrieved in this turn is invented provenance, and is removed.

Only notes written in brackets are checked; a source mentioned in running text is not.
"""

import re
from collections.abc import Iterable, Sequence
from typing import Any

from ai_commerce_marketplace.nlp.arabic import normalize_ar

# Words (normalized) that identify a marketplace policy inside "سياسة ...".
_POLICY_WORDS = {
    "shipping": ("شحن", "توصيل"),
    "returns": ("ارجاع", "استرجاع", "استرداد"),
    "warranty": ("ضمان",),
    "cancellation": ("الغاء",),
}
_BRACKETED = r"[(\[（][^()\[\]（）\n]*(?:\([^()\n]*\)[^()\[\]（）\n]*)*[)\]）]"
_NOTE = re.compile(r"[ \t]*" + _BRACKETED)
_STORE_NOTE = re.compile(r"^\W*مستند")
_POLICY_NAME = re.compile(r"سياس[ةه]")
_SECTION_WORD = re.compile(r"(?:ال)?بن(?:د|ود)")
# The numbers right after it: "3", "1 و2", "1، 2". What follows (e.g. ": خلال 14 يوم") is not.
_NUMBERS = re.compile(r"\s*(?:رقم\s*)?\(?\s*(\d+(?:\s*(?:[،,]|و|-)\s*\d+)*)")


def policy_note(policy_title: str, section_no: int) -> str:
    return f"({policy_title}، بند {section_no})"


def document_note(store_name: str, filename: str, page: int | None) -> str:
    where = f"، صفحة {page}" if page else ""
    return f"(مستند متجر {store_name}: {filename}{where})"


def _slug(name: str) -> str | None:
    """The policy named earliest in the text."""
    text = normalize_ar(name)
    found = [
        (text.index(word), slug)
        for slug, words in _POLICY_WORDS.items()
        for word in words
        if word in text
    ]
    return min(found)[1] if found else None


def policy_sections(text: str) -> set[tuple[str, int]]:
    """The (policy, section) pairs a piece of text such as "(سياسة الشحن، بند 3)" names."""
    pairs: set[tuple[str, int]] = set()
    for part in _POLICY_NAME.split(text)[1:]:
        pieces = _SECTION_WORD.split(part, maxsplit=1)
        if len(pieces) != 2 or not (slug := _slug(pieces[0])):
            continue
        if numbers := _NUMBERS.match(pieces[1]):
            # \d also matches Arabic digits, and int() reads them.
            pairs |= {(slug, int(n)) for n in re.findall(r"\d+", numbers.group(1))}
    return pairs


def retrieved(
    tool_results: Iterable[tuple[str, dict[str, Any]]],
) -> tuple[set[tuple[str, int]], set[str]]:
    """The policy sections and store files the tools returned in this turn."""
    sections: set[tuple[str, int]] = set()
    files: set[str] = set()
    for _, result in tool_results:
        for s in result.get("sections") or []:
            slug = s.get("policy_slug") or result.get("policy_slug")
            if slug and s.get("section_no") is not None:
                sections.add((slug, s["section_no"]))
        files |= {d["file"] for d in result.get("store_documents") or []}
    return sections, files


def strip_unsupported(
    reply: str, tool_results: Sequence[tuple[str, dict[str, Any]]]
) -> tuple[str, list[str]]:
    """The reply without the source notes nothing retrieved supports, and those notes."""
    sections, files = retrieved(tool_results)
    removed: list[str] = []

    def check(match: re.Match[str]) -> str:
        note = match.group().strip()
        inner = note[1:-1]
        if _STORE_NOTE.match(inner):
            supported = any(name in inner for name in files)
        else:
            cited = policy_sections(inner)
            supported = cited <= sections  # an ordinary bracket cites nothing
        if supported:
            return match.group()
        removed.append(note)
        return ""

    return _NOTE.sub(check, reply).strip(), removed
