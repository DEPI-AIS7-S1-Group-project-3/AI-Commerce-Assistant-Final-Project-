"""Documents a store uploads for the assistant, and the chunks they are split into.

PostgreSQL is the source of truth for the text. A vector index is built from these rows and
can be rebuilt from them at any time.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Identity, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ai_commerce_marketplace.core.enums import PolicyType, enum_check
from ai_commerce_marketplace.database.base import Base

FILE_TYPES = "('pdf', 'docx', 'txt')"
LANGUAGES = "('ar', 'en', 'mixed')"


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[int] = mapped_column(Identity(always=False), primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("sellers.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(Text)
    file_type: Mapped[str] = mapped_column(Text)
    # The uploader's choice; NULL means each chunk was labelled automatically.
    policy_type: Mapped[str | None] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int]
    page_count: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )

    chunks: Mapped[list["KnowledgeChunk"]] = relationship(
        back_populates="document",
        order_by="KnowledgeChunk.chunk_index",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        CheckConstraint(f"file_type IN {FILE_TYPES}", name="file_type"),
        CheckConstraint(
            f"policy_type IS NULL OR {enum_check('policy_type', PolicyType)}", name="policy_type"
        ),
        # The same file twice would double its weight in search results. The constraint's
        # index also serves every "documents of this store" query.
        UniqueConstraint("store_id", "content_sha256", name="uq_knowledge_documents_content"),
    )


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"

    id: Mapped[int] = mapped_column(Identity(always=False), primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="CASCADE")
    )
    chunk_index: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    section_title: Mapped[str | None] = mapped_column(Text)
    section_no: Mapped[int | None]
    page_start: Mapped[int | None]
    page_end: Mapped[int | None]
    language: Mapped[str] = mapped_column(Text)
    policy_type: Mapped[str] = mapped_column(Text)

    document: Mapped[KnowledgeDocument] = relationship(back_populates="chunks")

    __table_args__ = (
        CheckConstraint(f"language IN {LANGUAGES}", name="language"),
        CheckConstraint(enum_check("policy_type", PolicyType), name="policy_type"),
        UniqueConstraint("document_id", "chunk_index", name="uq_knowledge_chunks_position"),
    )
