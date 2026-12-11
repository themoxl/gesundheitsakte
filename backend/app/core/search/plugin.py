from __future__ import annotations

import argparse
import logging

from sqlalchemy import text

from app.core.jobs.contract import JobContext
from app.core.search import index
from app.core.search.api import router
from app.plugins import CliCommand, CliContext, Plugin, StartupContext

log = logging.getLogger(__name__)
REINDEX_JOB = "search.reindex"


class StripQueryFilter(logging.Filter):
    """Removes query strings from uvicorn access log lines: search terms (``?q=``) and calendar tokens
    (``?token=``) must not end up in logs (plan.md §15)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str) and "?" in args[2]:
            record.args = (args[0], args[1], args[2].split("?", 1)[0] + "?...", args[3], args[4])
        return True


def install_access_log_filter() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, StripQueryFilter) for f in access.filters):
        access.addFilter(StripQueryFilter())


def _startup(ctx: StartupContext) -> None:
    """Create the FTS table. A fresh table next to existing documents/notes is filled by a background job."""
    from app.core.jobs.service import enqueue

    install_access_log_filter()
    with ctx.db.session() as session:
        connection = session.connection()
        existed = bool(
            connection.execute(text("SELECT 1 FROM sqlite_master WHERE name = :n"), {"n": index.TABLE}).first()
        )
        if not index.ensure_fts(connection):
            return
        if existed:
            index.purge_deleted_persons(connection)
        else:
            has_content = connection.execute(
                text("SELECT EXISTS(SELECT 1 FROM document) OR EXISTS(SELECT 1 FROM note)")
            ).scalar()
            if has_content:
                enqueue(session, REINDEX_JOB, {}, target=("system", REINDEX_JOB), dedupe=True, max_attempts=3)
        session.commit()


def _reindex_job(ctx: JobContext) -> dict | None:
    return index.reindex_all(ctx.session, checkpoint=ctx.session.commit)


def _reindex_cli(_args: argparse.Namespace, ctx: CliContext) -> int:
    with ctx.session() as session:
        result = index.reindex_all(session, checkpoint=session.commit)
        session.commit()
    print(f"Suchindex neu aufgebaut: {result['documents']} Dokumente, {result['notes']} Notizen")
    return 0


plugin = Plugin(
    name="search",
    router=router,
    job_handlers={REINDEX_JOB: _reindex_job},
    cli_commands=[CliCommand(name="search-reindex", help="Volltext-Suchindex (FTS5) neu aufbauen", run=_reindex_cli)],
    startup=_startup,
    description="Search aggregator with SQLite FTS5 index over document text and notes",
)
