from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, IdMixin, PersonOwnedMixin, TimestampMixin


class Document(IdMixin, PersonOwnedMixin, TimestampMixin, Base):
    """An original file in ``DATA_DIR/library`` (never modified) plus its metadata (plan.md §6)."""

    __tablename__ = "document"
    __table_args__ = (UniqueConstraint("person_id", "sha256"),)

    kind: Mapped[str] = mapped_column(String(32), default="other", index=True)  # see contract.DocumentKind
    # True when the kind was set by guess_kind (upload "automatisch erkennen"); False once a person sets it
    kind_auto: Mapped[bool] = mapped_column(default=False, server_default=false())
    title: Mapped[str] = mapped_column(String(300), default="")
    document_date: Mapped[date | None] = mapped_column(index=True)
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("provider.id", ondelete="SET NULL"))
    file_path: Mapped[str] = mapped_column(String(500))  # relative to DATA_DIR, POSIX separators
    original_filename: Mapped[str] = mapped_column(String(300), default="")
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    mime: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(default=0)
    page_count: Mapped[int] = mapped_column(default=0)
    text_source: Mapped[str] = mapped_column(String(16), default="none")  # text_layer | ocr | vision | none
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | processing | ready | error
    error: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))

    pages: Mapped[list[DocumentPage]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DocumentPage.page_no",
    )


class DocumentPage(IdMixin, Base):
    __tablename__ = "document_page"
    __table_args__ = (UniqueConstraint("document_id", "page_no"),)

    document_id: Mapped[str] = mapped_column(String(32), ForeignKey("document.id", ondelete="CASCADE"), index=True)
    page_no: Mapped[int]  # 1-based
    text: Mapped[str] = mapped_column(Text, default="")
    words_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)  # [{text,x0,y0,x1,y1}] normalised 0..1
    width: Mapped[float | None]  # PDF points
    height: Mapped[float | None]
    image_path: Mapped[str | None] = mapped_column(String(500))  # 150 dpi PNG relative to DATA_DIR
    text_source: Mapped[str] = mapped_column(String(16), default="none")

    document: Mapped[Document] = relationship(back_populates="pages")


class DocumentSummary(IdMixin, TimestampMixin, Base):
    """AI summary of a document's text (thea.md §7 "Untersuchungen und Befunde": plain-language summary with literal
    quotes and page, never an own assessment). Derived data, one row per document. ``text_sha256`` is the hash of
    the page texts the summary was made from; a different current hash marks it stale (text recognised again).

    ``person_id`` is a plain foreign key on purpose (no ``PersonOwnedMixin``): a summary is not record data and must
    not bump the person's ``data_version``."""

    __tablename__ = "document_summary"

    document_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("document.id", ondelete="CASCADE"), unique=True, index=True
    )
    person_id: Mapped[str] = mapped_column(String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True)
    state: Mapped[str] = mapped_column(String(16), default="queued")  # queued | running | ready | error
    error: Mapped[str | None] = mapped_column(String(80))  # stable code, never content
    job_id: Mapped[str | None] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(Text, default="")
    points_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # [{text, page, quote}]
    warnings_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    text_sha256: Mapped[str] = mapped_column(String(64), default="")
    provider_name: Mapped[str] = mapped_column(String(120), default="")
    model: Mapped[str] = mapped_column(String(200), default="")
    is_local: Mapped[bool] = mapped_column(default=True)
    lang: Mapped[str] = mapped_column(String(8), default="de")
    created_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
