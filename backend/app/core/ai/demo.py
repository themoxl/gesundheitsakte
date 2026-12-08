"""Demo data for the AI layer: a disabled LM Studio provider (local) so the settings screen is not empty."""

from __future__ import annotations

import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.models import AiProviderConfig


def seed_demo(session: Session, persons: dict[str, str], today: datetime.date) -> None:
    """Purely technical demo config (no health data). Must not commit; tolerates repeated calls."""
    if session.scalar(select(AiProviderConfig.id).limit(1)) is not None:
        return
    session.add(
        AiProviderConfig(
            name="LM Studio (lokal)",
            kind="openai_compatible",
            preset="lmstudio",
            base_url="http://127.0.0.1:1234",
            model="qwen3-vl-8b",
            supports_vision=True,
            is_local=True,
            enabled=False,
            is_default=True,
            max_tokens=4096,
            timeout_seconds=180,
            parallel_requests=1,
        )
    )
