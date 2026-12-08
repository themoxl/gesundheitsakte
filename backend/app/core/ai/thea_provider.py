"""Thea statements for the AI settings screen (module ``ai``): status of the AI layer, no health values."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai.catalog import BY_ID
from app.core.ai.keystore import resolve_api_key
from app.core.ai.models import AiProviderConfig
from app.core.ai.service import config_for, global_local_only
from app.core.persons.models import Person
from app.core.thea.contract import ResolvedTheaContext, TheaFact, TheaStatement, statement_id
from app.i18n import translator

t = translator("app.core.ai")


class AiTheaProvider:
    module = "ai"

    def statements(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaStatement]:
        out: list[TheaStatement] = []

        def add(key: str, text: str, tone: str = "neutral") -> None:
            out.append(
                TheaStatement(
                    id=statement_id("hinweis", "ai", [key], ctx.data_version),
                    kind="hinweis",
                    tone="beachten" if tone == "beachten" else "neutral",
                    text=text[:200],
                    module="ai",
                )
            )

        config = config_for(session, "chat")
        local_only = global_local_only(session)
        if config is None:
            add("off", t("thea.off", ctx.lang))
        else:
            name, model = config.name, config.model
            key = "thea.default_local" if config.is_local else "thea.default_cloud"
            add(f"default:{config.id}:{model}", t(key, ctx.lang, name=name, model=model))
            if not config.is_local and local_only:
                add("blocked", t("thea.blocked", ctx.lang), "beachten")
        if local_only:
            add("local_only_global", t("thea.local_only_global", ctx.lang))
        visible = ctx.person_ids
        persons = (
            session.scalar(
                select(func.count()).select_from(Person).where(Person.local_only.is_(True), Person.id.in_(visible))
            )
            or 0
        )
        if persons:
            plural = "one" if persons == 1 else "other"
            add(f"local_only_persons:{persons}", t(f"thea.local_only_persons.{plural}", ctx.lang, count=persons))
        for provider in session.scalars(select(AiProviderConfig).where(AiProviderConfig.enabled.is_(True))):
            entry = BY_ID.get(provider.preset or "")
            if entry is not None and entry.key == "required" and resolve_api_key(session, provider)[0] is None:
                add(f"no_key:{provider.id}", t("thea.no_key", ctx.lang, name=provider.name), "beachten")
            if provider.last_test_ok is False:
                add(f"test_failed:{provider.id}", t("thea.test_failed", ctx.lang, name=provider.name))
        return out

    def facts(self, ctx: ResolvedTheaContext, session: Session) -> list[TheaFact]:
        return []
