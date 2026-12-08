"""Database layer: SQLAlchemy 2 declarative base, SQLite engine (WAL, foreign keys), sessions.

Conventions (docs/architecture.md "Datenbank"):
* primary keys are ``String(32)`` uuid4 hex strings from :func:`new_id` (use :class:`IdMixin`)
* timestamps are timezone-aware UTC ``datetime`` (column type :class:`UTCDateTime`, mapped automatically)
* person-owned tables use :class:`PersonOwnedMixin` (``person_id`` FK with ``ON DELETE CASCADE``)
* endpoints call ``session.commit()`` themselves
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import JSON, Date, DateTime, ForeignKey, MetaData, String, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, declared_attr, mapped_column, sessionmaker
from sqlalchemy.types import TypeDecorator

if TYPE_CHECKING:
    from app.config import Settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def new_id() -> str:
    """New primary key: uuid4 as 32 lowercase hex characters."""
    return uuid.uuid4().hex


def utcnow() -> datetime:
    """Current time, timezone-aware UTC. Use this instead of ``datetime.now()``."""
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Stores naive UTC in SQLite, returns aware UTC datetimes. Naive input is interpreted as UTC."""

    impl = DateTime(timezone=False)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise TypeError("UTCDateTime expects datetime values")
        if value.tzinfo is not None:
            value = value.astimezone(UTC).replace(tzinfo=None)
        return value

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy API
        datetime: UTCDateTime(),
        date: Date(),
        dict[str, Any]: JSON(),
        list[Any]: JSON(),
        list[str]: JSON(),
        list[dict[str, Any]]: JSON(),
    }


class IdMixin:
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class PersonOwnedMixin:
    """Adds ``person_id`` (FK person.id, cascade delete, indexed). Mutations bump ``person.data_version``."""

    @declared_attr
    def person_id(cls) -> Mapped[str]:
        return mapped_column(String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True)


def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


class Database:
    """Engine + session factory. One instance per app (``app.state.db``).

    ``info`` is attached to every session (``session.info``): ``settings`` and ``registry``.
    """

    def __init__(self, url: str, *, info: dict[str, Any] | None = None, echo: bool = False) -> None:
        self.url = url
        # hide_parameters: database errors are logged with their SQL; the bound values (titles, file names,
        # values) are health data and stay out of the log.
        self.engine: Engine = create_engine(
            url, echo=echo, hide_parameters=True, connect_args={"check_same_thread": False, "timeout": 30}
        )
        if url.startswith("sqlite"):
            event.listen(self.engine, "connect", _sqlite_pragmas)
        self.info: dict[str, Any] = dict(info or {})
        self.sessionmaker = sessionmaker(self.engine, expire_on_commit=False, info=self.info)

    @classmethod
    def for_settings(cls, settings: Settings, **info: Any) -> Database:
        return cls(settings.database_url, info={"settings": settings, **info})

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.sessionmaker()
        try:
            yield session
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()


def get_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one session per request (endpoints commit explicitly)."""
    db: Database = request.app.state.db
    with db.session() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def session_settings(session: Session) -> Settings:
    """Settings of the app that created this session (services use this instead of globals)."""
    settings = session.info.get("settings")
    if settings is None:
        from app.config import get_settings

        return get_settings()
    return settings
