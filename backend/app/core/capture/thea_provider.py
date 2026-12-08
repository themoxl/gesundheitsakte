"""Thea for "Erfassen und Prüfen" (module ``capture``, thea.md §7): counters on the list, check hints on the
review screen with a pointer to the field. Thea never confirms or changes fields."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.capture.checks import leaves
from app.core.capture.models import Capture
from app.core.thea.contract import (
    ResolvedTheaContext,
    TheaAction,
    TheaEntityRef,
    TheaFact,
    TheaSource,
    TheaStatement,
    statement_id,
)
from app.i18n import translator

t = translator("app.core.capture")
MAX_HINTS = 5


def _plural(key: str, count: int, lang: str) -> str:
    return t(f"{key}.{'one' if count == 1 else 'other'}", lang, count=count)


def _source(capture: Capture, check: dict[str, Any], sid: str, lang: str) -> TheaSource:
    page = check.get("page_no")
    if capture.document_id and page:
        return TheaSource(
            id=sid,
            kind="document_page",
            ref=TheaEntityRef(type="document_page", id=f"{capture.document_id}:{page}", label=capture.kind),
            locator=t("thea.source_page", lang, page=page),
        )
    return TheaSource(id=sid, kind="entry", ref=TheaEntityRef(type="capture", id=capture.id, label=capture.kind))


def _value_at(payload: dict[str, Any], pointer: str) -> Any:
    node: Any = payload
    for part in [p for p in pointer.split("/") if p]:
        if isinstance(node, list):
            try:
                node = node[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(node, dict):
            node = node.get(part)
        else:
            return None
    return node


class CaptureTheaProvider:
    module = "capture"

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        captures = [session.get(Capture, cid) for cid in ctx.entity_ids("capture")]
        if ctx.selection is not None and ctx.selection.type == "capture":
            captures.insert(0, session.get(Capture, ctx.selection.id))
        current = next((c for c in captures if c is not None), None)
        if current is not None and ctx.ctx.screen == "review":
            return self._review(ctx, current)
        return self._counts(ctx, session)

    def _counts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        person_ids = [ctx.person_id] if ctx.person_id else ctx.person_ids
        if not person_ids:
            return []
        rows = dict(
            session.execute(
                select(Capture.status, func.count()).where(Capture.person_id.in_(person_ids)).group_by(Capture.status)
            ).all()
        )
        out: list[TheaStatement] = []
        for status, key in (("review", "thea.review"), ("extracting", "thea.extracting"), ("error", "thea.errors")):
            count = int(rows.get(status, 0))
            if count:
                out.append(
                    TheaStatement(
                        id=statement_id("hinweis", "capture", [status, str(count)], ctx.data_version),
                        kind="hinweis",
                        text=_plural(key, count, ctx.lang),
                        module="capture",
                    )
                )
        return out

    def _review(self, ctx: ResolvedTheaContext, capture: Capture) -> list[TheaStatement]:
        lang = ctx.lang
        open_checks = [c for c in capture.checks_json or [] if c.get("status") in ("warn", "fail")]
        focus = ctx.ctx.field.name if ctx.ctx.field else None
        if focus:
            open_checks.sort(key=lambda c: 0 if c.get("item") == focus else 1)
        out: list[TheaStatement] = []
        if capture.status == "review":
            confirmed = set(capture.confirmed_json or [])
            if open_checks:
                pending = len({c.get("item") for c in open_checks if c.get("item") not in confirmed})
                if pending:
                    out.append(
                        TheaStatement(
                            id=statement_id("hinweis", "capture", [capture.id, "open", str(pending)], ctx.data_version),
                            kind="hinweis",
                            tone="beachten",
                            text=_plural("thea.open_checks", pending, lang),
                            module="capture",
                        )
                    )
            elif capture.checks_json:
                out.append(
                    TheaStatement(
                        id=statement_id("hinweis", "capture", [capture.id, "all_ok"], ctx.data_version),
                        kind="hinweis",
                        text=t("thea.all_ok", lang),
                        module="capture",
                    )
                )
            if capture.extracted_json:
                out.append(
                    TheaStatement(
                        id=statement_id("erklaerung", "capture", [capture.id, "unverified"], ctx.data_version),
                        kind="erklaerung",
                        text=t("thea.unverified", lang),
                        module="capture",
                    )
                )
        for index, check in enumerate(open_checks[:MAX_HINTS], start=1):
            sid = "Q1"
            item = str(check.get("item") or "")
            if check.get("rule") == "value_in_text":
                value = _value_at(capture.payload_json or {}, item)
                text = t("thea.not_in_text", lang, value=str(value)[:60], source=sid)
            elif check.get("rule") == "required":
                text = t("thea.required", lang, field=item.rsplit("/", 1)[-1], source=sid)
            else:
                text = t("thea.check", lang, message=str(check.get("message", ""))[:150], source=sid)
            target = TheaEntityRef(type="capture_field", id=f"{capture.id}:{item}", label=item) if item else None
            out.append(
                TheaStatement(
                    id=statement_id(
                        "pruefhinweis", "capture", [capture.id, item, str(check.get("rule"))], ctx.data_version
                    ),
                    kind="pruefhinweis",
                    tone="beachten" if check.get("status") == "fail" else "neutral",
                    text=text[:200],
                    sources=[_source(capture, check, sid, lang)],
                    target=target,
                    actions=[TheaAction(kind="zeigen", label=t("thea.point_hint", lang), target=target)]
                    if target
                    else [],
                    module="capture",
                )
            )
            if index >= MAX_HINTS:
                break
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        if ctx.ctx.screen != "review":
            return []
        capture = next((session.get(Capture, cid) for cid in ctx.entity_ids("capture")), None)
        if capture is None:
            return []
        checks = {c.get("item"): c for c in capture.checks_json or []}
        out: list[TheaFact] = []
        for pointer, name, value in leaves(capture.payload_json or {}):
            if value is None or isinstance(value, dict | list):
                continue
            check = checks.get(pointer, {})
            sid = f"Q{len(out) + 1}"
            out.append(
                TheaFact(
                    id=sid,
                    label=f"{name} ({pointer})",
                    value=str(value)[:200],
                    source=_source(capture, check, sid, ctx.lang),
                )
            )
            if len(out) >= 60:
                break
        return out
