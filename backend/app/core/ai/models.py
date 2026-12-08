from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdMixin, TimestampMixin, utcnow


class AiProviderConfig(IdMixin, TimestampMixin, Base):
    """Configured AI endpoint. API keys come from an environment variable (``api_key_env`` or the preset's
    ``GA_<…>_API_KEY``) or are stored encrypted (``api_key_encrypted``, Fernet) - never sent to the browser. A stored
    key is bound to ``key_target`` (``scheme://host:port``) and never sent anywhere else.
    ``is_local`` is derived from kind + base URL on save (``netpolicy.classify``), never user supplied.
    ``preset`` is the catalog entry the user chose (``app.core.ai.catalog``), ``kind`` the wire protocol."""

    __tablename__ = "ai_provider"

    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))  # openai_compatible | anthropic | openai | azure | thea_service
    base_url: Mapped[str | None] = mapped_column(String(300))
    model: Mapped[str] = mapped_column(String(120))
    vision_model: Mapped[str | None] = mapped_column(String(120))
    api_key_env: Mapped[str | None] = mapped_column(String(120))
    api_key_encrypted: Mapped[str | None] = mapped_column(Text)
    is_local: Mapped[bool] = mapped_column(default=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    is_default: Mapped[bool] = mapped_column(default=False)
    max_tokens: Mapped[int] = mapped_column(default=2048)
    timeout_seconds: Mapped[int] = mapped_column(default=120)
    # additive (agent B)
    api_key_hint: Mapped[str | None] = mapped_column(String(8))  # last 4 characters of a stored key
    supports_vision: Mapped[bool] = mapped_column(default=False)
    last_test_at: Mapped[datetime | None]
    last_test_ok: Mapped[bool | None]
    # provider catalog (Provider-Oberflaeche parity)
    preset: Mapped[str] = mapped_column(String(32), default="custom", server_default="custom")
    parallel_requests: Mapped[int] = mapped_column(default=1, server_default="1")  # 1..16, enforced in ai.slots
    reasoning: Mapped[str | None] = mapped_column(String(16))  # None = model default; off|low|medium|high|on
    api_version: Mapped[str | None] = mapped_column(String(40))  # Azure ``api-version`` (None = v1 API)
    key_target: Mapped[str | None] = mapped_column(String(300))  # scheme://host:port of the stored key
    check_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # last "Modell prüfen" result (no content)


class AiEgress(IdMixin, Base):
    """An egress preview: the exact outgoing body, hashed. Execution needs the confirmed ``sha256`` and sends
    ``body_text`` verbatim. Body and display data are deleted after sending or expiry; the row stays as audit
    trail without content. ``subject_person_id`` (not ``person_id``) so previews do not bump ``data_version``."""

    __tablename__ = "ai_egress"

    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|confirmed|sent|failed|expired
    purpose: Mapped[str] = mapped_column(String(80))
    subject_person_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("person.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("app_user.id", ondelete="SET NULL"))
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("ai_provider.id", ondelete="SET NULL"))
    provider_kind: Mapped[str] = mapped_column(String(32))
    is_local: Mapped[bool] = mapped_column(default=False)
    model: Mapped[str] = mapped_column(String(120))
    method: Mapped[str] = mapped_column(String(8), default="POST")
    url: Mapped[str] = mapped_column(String(400))
    task: Mapped[str] = mapped_column(String(16))
    structured: Mapped[bool] = mapped_column(default=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    bytes_out: Mapped[int] = mapped_column(default=0)
    body_text: Mapped[str | None] = mapped_column(Text)
    display_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    confirmed_at: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]


class AiUsageLog(IdMixin, Base):
    """One AI call without content: provider, model, sizes, tokens, duration, status."""

    __tablename__ = "ai_usage"

    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    provider_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("ai_provider.id", ondelete="SET NULL"))
    provider_kind: Mapped[str] = mapped_column(String(32))
    provider_name: Mapped[str] = mapped_column(String(120), default="")
    is_local: Mapped[bool] = mapped_column(default=False)
    model: Mapped[str] = mapped_column(String(120), default="")
    operation: Mapped[str] = mapped_column(String(16))  # chat | extract | vision | models
    purpose: Mapped[str] = mapped_column(String(80), default="")
    subject_person_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("person.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(8))  # ok | error
    error_code: Mapped[str | None] = mapped_column(String(40))
    duration_ms: Mapped[int] = mapped_column(default=0)
    bytes_out: Mapped[int] = mapped_column(default=0)
    bytes_in: Mapped[int] = mapped_column(default=0)
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    egress_id: Mapped[str | None] = mapped_column(String(32))
