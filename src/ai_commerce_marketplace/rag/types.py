"""Plain data passed between the parsing, cleaning and chunking steps."""

from dataclasses import dataclass
from typing import Literal

FileType = Literal["pdf", "docx", "txt"]
BlockKind = Literal["heading", "text"]
Language = Literal["ar", "en", "mixed"]


@dataclass(frozen=True)
class Block:
    """A heading or a paragraph, in reading order."""

    text: str
    kind: BlockKind = "text"
    level: int = 0  # heading depth: 1 is the highest; 0 for text
    page: int | None = None  # 1-based; only PDF files have pages


@dataclass(frozen=True)
class ParsedDocument:
    file_type: FileType
    blocks: tuple[Block, ...]
    page_count: int | None = None


@dataclass(frozen=True)
class Chunk:
    """A piece of a document that is searched and cited on its own."""

    index: int
    content: str
    section_title: str | None  # heading path, e.g. "Returns policy > 2. Refunds"
    section_no: int | None
    page_start: int | None
    page_end: int | None
    language: Language
    policy_type: str
