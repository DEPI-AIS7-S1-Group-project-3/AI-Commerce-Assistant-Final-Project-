"""Keyword vectors for Qdrant, so exact words count next to meaning.

A passage becomes a sparse vector: one number per distinct term, saturating with repetition and
lower in long passages (the term part of BM25). Qdrant multiplies each term by how rare it is
(the IDF modifier of the collection). Terms come from the same Arabic handling as the keyword
search the Support Agent uses.
"""

import hashlib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

K1 = 1.2
B = 0.75
AVERAGE_TERMS = 60  # about the length of one chunk or policy section, in terms
TITLE_WEIGHT = 2  # a word in the heading says more than the same word in the text


@dataclass(frozen=True)
class SparseTerms:
    indices: tuple[int, ...]
    values: tuple[float, ...]


def _index(term: str) -> int:
    """A stable 32-bit id for a term (Python's own hash changes between runs)."""
    return int.from_bytes(hashlib.blake2b(term.encode(), digest_size=4).digest(), "big")


def passage_terms(body: Sequence[str], title: Sequence[str] = ()) -> SparseTerms:
    counts = Counter(_index(t) for t in body)
    for term in title:
        counts[_index(term)] += TITLE_WEIGHT
    length = len(body) + len(title)
    norm = K1 * (1 - B + B * length / AVERAGE_TERMS)
    items = sorted(counts.items())
    return SparseTerms(
        tuple(i for i, _ in items),
        tuple(round(tf * (K1 + 1) / (tf + norm), 6) for _, tf in items),
    )


def query_terms(terms: Sequence[str]) -> SparseTerms:
    indices = tuple(sorted({_index(t) for t in terms}))
    return SparseTerms(indices, (1.0,) * len(indices))
