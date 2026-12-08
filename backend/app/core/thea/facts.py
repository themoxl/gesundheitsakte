"""Facts for AI statements, chat and the guard: collected from the module's TheaProviders and numbered Q1…Qn."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core.thea.contextual import MAX_JOURNAL_FACTS, journal_context, selection_note_facts
from app.core.thea.contract import ResolvedTheaContext, TheaFact
from app.plugins import Registry

log = logging.getLogger(__name__)
MAX_FACTS = 80
# Lab reports have a deliberately larger, still bounded fact budget. One
# position is reserved by the lab provider for exact dataset coverage.
MAX_LAB_REPORT_FACTS = 241


def collect_facts(session: Session, registry: Registry, resolved: ResolvedTheaContext) -> list[TheaFact]:
    """Facts of one person only (family screens: none - a prompt never mixes persons)."""
    if resolved.person is None:
        return []
    out: list[TheaFact] = []

    def append(facts: list[TheaFact], limit: int) -> None:
        for fact in facts:
            if len(out) >= limit:
                break
            new_id = f"Q{len(out) + 1}"
            source = fact.source.model_copy(update={"id": new_id})
            out.append(fact.model_copy(update={"id": new_id, "source": source}))

    # A report covers its explicitly selected verified lab dataset only. Do
    # not accidentally add selected personal notes or unrelated contextual
    # providers to a report (including its egress preview).
    if resolved.module == "labs" and resolved.ctx.screen == "report":
        for provider in registry.thea_providers_for(resolved.module):
            try:
                append(provider.facts(resolved, session), MAX_LAB_REPORT_FACTS)
            except Exception:
                log.exception("Thea provider %s facts() failed", provider.module)
        return out

    cross = journal_context(session, resolved)
    notes = selection_note_facts(session, resolved)
    journal_facts: list[TheaFact] = []
    if cross:
        for provider in registry.thea_providers_for("journal"):
            try:
                journal_facts.extend(provider.facts(cross, session)[: MAX_JOURNAL_FACTS - len(journal_facts)])
            except Exception:
                log.exception("Thea provider %s facts() failed", provider.module)
            if len(journal_facts) >= MAX_JOURNAL_FACTS:
                break
    primary_limit = MAX_FACTS - len(notes) - len(journal_facts)
    for provider in registry.thea_providers_for(resolved.module):
        try:
            append(provider.facts(resolved, session), primary_limit)
        except Exception:
            log.exception("Thea provider %s facts() failed", provider.module)
        if len(out) >= primary_limit:
            break
    append(notes, MAX_FACTS)
    append(journal_facts, MAX_FACTS)
    return out
