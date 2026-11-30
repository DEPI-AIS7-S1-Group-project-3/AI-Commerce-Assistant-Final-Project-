"""Store documents for retrieval: take a file, keep its chunks.

Every function takes the ``store_id`` of the signed-in seller, taken from the token by the
caller. A document of another store behaves exactly like a missing one.
"""

import hashlib
import unicodedata
from pathlib import PurePosixPath

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.core.enums import PolicyType
from ai_commerce_marketplace.core.exceptions import ConflictError, NotFoundError
from ai_commerce_marketplace.database.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    Seller,
)
from ai_commerce_marketplace.rag.chunking import chunk_blocks
from ai_commerce_marketplace.rag.errors import FileTooLargeError
from ai_commerce_marketplace.rag.parsers import parse_document
from ai_commerce_marketplace.schemas.knowledge import ChunkOut, DocumentDetailOut, DocumentOut

MAX_FILENAME_CHARS = 200
_NOT_FOUND = "Document not found"


def max_file_bytes() -> int:
    return settings.rag_max_file_mb * 1024 * 1024


def safe_filename(raw: str) -> str:
    """The last part of the name, without control characters. It is only ever displayed."""
    name = PurePosixPath(raw.replace("\\", "/")).name
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    if len(name) > MAX_FILENAME_CHARS:
        suffix = PurePosixPath(name).suffix[:10]
        name = name[: MAX_FILENAME_CHARS - len(suffix)] + suffix
    return name or "document"


def _store_name(session: Session, store_id: int) -> str:
    return str(session.scalar(select(Seller.store_name).where(Seller.id == store_id)))


def _out(doc: KnowledgeDocument, store_name: str, chunk_count: int) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        store_id=doc.store_id,
        store_name=store_name,
        filename=doc.filename,
        file_type=doc.file_type,
        policy_type=doc.policy_type,
        size_bytes=doc.size_bytes,
        page_count=doc.page_count,
        chunk_count=chunk_count,
        created_at=doc.created_at,
    )


def _detail(doc: KnowledgeDocument, store_name: str) -> DocumentDetailOut:
    chunks = [ChunkOut.model_validate(c, from_attributes=True) for c in doc.chunks]
    return DocumentDetailOut(
        **_out(doc, store_name, len(chunks)).model_dump(),
        chunks=chunks,
    )


def _duplicate(existing_id: int | None) -> ConflictError:
    return ConflictError(
        "This file was already uploaded",
        code="duplicate_document",
        details={"document_id": existing_id} if existing_id else None,
    )


def _existing_id(session: Session, store_id: int, digest: str) -> int | None:
    return session.scalar(
        select(KnowledgeDocument.id).where(
            KnowledgeDocument.store_id == store_id,
            KnowledgeDocument.content_sha256 == digest,
        )
    )


def ingest_document(
    session: Session,
    store_id: int,
    filename: str,
    data: bytes,
    policy_type: PolicyType | None = None,
) -> DocumentDetailOut:
    """Parse, clean, chunk and save one file. The caller commits."""
    if len(data) > max_file_bytes():
        raise FileTooLargeError(f"The file is larger than {settings.rag_max_file_mb} MB")
    digest = hashlib.sha256(data).hexdigest()
    if existing := _existing_id(session, store_id, digest):
        raise _duplicate(existing)
    count = session.scalar(
        select(func.count())
        .select_from(KnowledgeDocument)
        .where(KnowledgeDocument.store_id == store_id)
    )
    if (count or 0) >= settings.rag_max_documents_per_store:
        raise ConflictError(
            "The store reached its document limit; delete one first", code="document_limit"
        )

    name = safe_filename(filename)
    parsed = parse_document(name, data)
    chunks = chunk_blocks(
        parsed.blocks,
        policy_type=policy_type,
        title=PurePosixPath(name).stem.replace("_", " ").replace("-", " "),
        size=settings.rag_chunk_size,
        overlap=settings.rag_chunk_overlap,
    )
    doc = KnowledgeDocument(
        store_id=store_id,
        filename=name,
        file_type=parsed.file_type,
        policy_type=policy_type,
        content_sha256=digest,
        size_bytes=len(data),
        page_count=parsed.page_count,
        chunks=[
            KnowledgeChunk(
                chunk_index=c.index,
                content=c.content,
                section_title=c.section_title,
                section_no=c.section_no,
                page_start=c.page_start,
                page_end=c.page_end,
                language=c.language,
                policy_type=c.policy_type,
            )
            for c in chunks
        ],
    )
    try:
        with session.begin_nested():
            session.add(doc)
    except IntegrityError as e:
        # The same file uploaded twice at the same moment: the unique constraint decides.
        if "uq_knowledge_documents_content" not in str(e.orig):
            raise
        raise _duplicate(_existing_id(session, store_id, digest)) from e
    return _detail(doc, _store_name(session, store_id))


def list_documents(session: Session, store_id: int) -> list[DocumentOut]:
    rows = session.execute(
        select(KnowledgeDocument, func.count(KnowledgeChunk.id))
        .outerjoin(KnowledgeChunk)
        .where(KnowledgeDocument.store_id == store_id)
        .group_by(KnowledgeDocument.id)
        .order_by(KnowledgeDocument.id.desc())
    ).all()
    name = _store_name(session, store_id)
    return [_out(doc, name, count) for doc, count in rows]


def _owned(session: Session, store_id: int, document_id: int) -> KnowledgeDocument:
    doc = session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id, KnowledgeDocument.store_id == store_id
        )
    )
    if doc is None:
        raise NotFoundError(_NOT_FOUND, code="document_not_found")
    return doc


def get_document(session: Session, store_id: int, document_id: int) -> DocumentDetailOut:
    return _detail(_owned(session, store_id, document_id), _store_name(session, store_id))


def delete_document(session: Session, store_id: int, document_id: int) -> None:
    """Remove a document and its chunks. The caller commits."""
    session.delete(_owned(session, store_id, document_id))
    session.flush()
