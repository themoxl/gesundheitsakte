"""AI layer (plan.md §8).

For modules::

    from app.core.ai.service import get_provider, ensure_allowed, local_only_for
    provider = get_provider(session, person_id=pid, purpose="chat")   # None = AI off
    if provider is not None:
        ensure_allowed(session, provider, pid)           # 403 local_only for cloud + "Nur lokal"
        if provider.is_local:
            result = await provider.chat([...])          # local: direct
        else:
            # cloud: egress preview first (app.core.ai.egress.create_preview / confirm / send) or let the
            # browser use POST /api/v1/ai/preview + POST /api/v1/ai/run with <EgressPreviewDialog/>.
            ...

Calling ``chat``/``extract``/``vision`` of a cloud provider directly raises ``PreviewRequiredError`` (428).
"""
