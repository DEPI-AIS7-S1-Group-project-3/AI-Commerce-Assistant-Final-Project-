"""What is known about a chunk: its language, its policy type and where it came from."""

import unicodedata
from collections.abc import Mapping
from typing import Any

from ai_commerce_marketplace.core.enums import PolicyType
from ai_commerce_marketplace.nlp.arabic import normalize_ar
from ai_commerce_marketplace.rag.types import Language

# Word stems per policy type, matched at the start of a word (after the Arabic article).
_KEYWORDS: dict[PolicyType, tuple[str, ...]] = {
    # "تسليم" is left out: "after delivery" appears in return and cancellation headings too
    PolicyType.SHIPPING: ("شحن", "توصيل", "shipping", "delivery", "courier"),
    PolicyType.RETURNS: (
        "ارجاع",
        "استرجاع",
        "استبدال",
        "مرتجع",
        "استرداد",
        "return",
        "refund",
        "exchange",
    ),
    PolicyType.WARRANTY: ("ضمان", "صيانه", "warranty", "guarantee", "repair"),
    PolicyType.CANCELLATION: ("الغاء", "cancel"),
    PolicyType.PAYMENT: ("دفع", "تقسيط", "فاتوره", "payment", "installment", "invoice"),
    PolicyType.PRIVACY: ("خصوصيه", "بياناتك", "privacy", "personal data"),
}
_PREFIXES = ("وال", "بال", "فال", "لل", "ال", "و")


def _word_forms(text: str) -> list[set[str]]:
    """Every word as written and without a leading article or "and".

    Both are kept: in "الغاء" (cancellation) the first two letters are not an article.
    """
    forms = []
    for word in normalize_ar(text).split():
        word = word.strip(".,:;!?()[]{}«»\"'،؛؟-_#*|")
        variants = {word}
        for prefix in _PREFIXES:
            if word.startswith(prefix) and len(word) - len(prefix) >= 3:
                variants.add(word[len(prefix) :])
        forms.append(variants)
    return forms


def _scores(text: str) -> dict[PolicyType, int]:
    words = _word_forms(text)
    joined = " ".join(sorted(w, key=len)[0] for w in words)  # for two-word keywords
    scores = {}
    for kind, keys in _KEYWORDS.items():
        total = 0
        for key in (normalize_ar(k) for k in keys):
            if " " in key:
                total += joined.count(key)
            else:
                total += sum(any(form.startswith(key) for form in word) for word in words)
        scores[kind] = total
    return scores


def detect_policy_type(title: str, body: str = "") -> PolicyType | None:
    """The topic a heading (or, failing that, the text) is clearly about, else None.

    A title decides on its own when it names one topic. The body decides only when one topic
    has at least three mentions and twice as many as the next one.
    """
    in_title = sorted(_scores(title).items(), key=lambda s: -s[1])
    if in_title[0][1] and in_title[0][1] > in_title[1][1]:
        return in_title[0][0]
    in_body = sorted(_scores(body).items(), key=lambda s: -s[1])
    if in_body[0][1] >= 3 and in_body[0][1] >= 2 * in_body[1][1]:
        return in_body[0][0]
    return None


def detect_language(text: str) -> Language:
    """ "ar" or "en" when at least 80% of the letters are of that script, else "mixed"."""
    arabic = latin = 0
    for ch in text:
        if not ch.isalpha():
            continue
        name = unicodedata.name(ch, "")
        arabic += name.startswith("ARABIC")
        latin += name.startswith("LATIN")
    total = arabic + latin
    if total and arabic / total >= 0.8:
        return "ar"
    if total and latin / total >= 0.8:
        return "en"
    return "mixed"


def chunk_payload(document: Any, chunk: Any, store_name: str) -> Mapping[str, Any]:
    """The flat metadata of one chunk, as it will be stored next to its vector.

    ``document`` and ``chunk`` are the database rows; ``store_name`` is read from the seller
    at call time, so a renamed store is not stuck with its old name. ``store_id`` is what
    keeps one store's text out of another store's answers, so every search must filter on it.
    """
    return {
        "store_id": document.store_id,
        "store_name": store_name,
        "document_id": document.id,
        "source": document.filename,
        "file_type": document.file_type,
        "policy_type": chunk.policy_type,
        "language": chunk.language,
        "section_title": chunk.section_title,
        "section_no": chunk.section_no,
        "page_start": chunk.page_start,
        "page_end": chunk.page_end,
        "chunk_id": chunk.id,
        "chunk_index": chunk.chunk_index,
    }
