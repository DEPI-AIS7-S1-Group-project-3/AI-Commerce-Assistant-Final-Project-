from datetime import datetime

from pydantic import BaseModel


class DocumentOut(BaseModel):
    id: int
    store_id: int
    store_name: str
    filename: str
    file_type: str
    policy_type: str | None  # the uploader's choice; chunks always have one
    size_bytes: int
    page_count: int | None
    chunk_count: int
    created_at: datetime


class ChunkOut(BaseModel):
    id: int
    chunk_index: int
    content: str
    section_title: str | None
    section_no: int | None
    page_start: int | None
    page_end: int | None
    language: str
    policy_type: str


class DocumentDetailOut(DocumentOut):
    chunks: list[ChunkOut]
