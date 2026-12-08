"""Server-side settings: defaults < global (admin) < per-user override.

Keys are dotted snake_case (``theme``, ``thea.proactive_ai``, ``labs.matrix_density``). Modules may use
their own ``<module>.*`` keys without registering them. Keys under ``ai.`` and ``system.`` are global-only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings.models import GLOBAL_OWNER, AppSetting
from app.db import session_settings

KEY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")
GLOBAL_ONLY_PREFIXES = ("ai.", "system.")
MAX_VALUE_BYTES = 16 * 1024
THEMES = ("daemmerung", "sternenlicht", "polarlicht")
LANGUAGES = ("de", "en")

DEFAULTS: dict[str, Any] = {
    "theme": "daemmerung",
    "language": "de",
    "thea.enabled": True,
    "thea.proactive_ai": False,
    "thea.modules": {},
}


def _one_of(options: tuple[str, ...]) -> Callable[[Any], bool]:
    return lambda value: value in options


VALIDATORS: dict[str, Callable[[Any], bool]] = {
    "theme": _one_of(THEMES),
    "language": _one_of(LANGUAGES),
    "thea.enabled": lambda v: isinstance(v, bool),
    "thea.proactive_ai": lambda v: isinstance(v, bool),
    "thea.modules": lambda v: isinstance(v, dict) and all(isinstance(x, bool) for x in v.values()),
    "ai.local_only": lambda v: isinstance(v, bool),
}


class SettingError(ValueError):
    pass


def is_global_only(key: str) -> bool:
    return key.startswith(GLOBAL_ONLY_PREFIXES)


def validate(key: str, value: Any) -> None:
    if not KEY_RE.match(key):
        raise SettingError(f"invalid setting key {key!r}")
    if len(json.dumps(value)) > MAX_VALUE_BYTES:
        raise SettingError(f"value of {key!r} too large")
    check = VALIDATORS.get(key)
    if value is not None and check is not None and not check(value):
        raise SettingError(f"invalid value for {key!r}")


def defaults(session: Session) -> dict[str, Any]:
    values = dict(DEFAULTS)
    values["ai.local_only"] = session_settings(session).local_only  # GA_LOCAL_ONLY is the default
    return values


def _rows(session: Session, owner: str) -> dict[str, Any]:
    return {row.key: row.value for row in session.scalars(select(AppSetting).where(AppSetting.owner == owner))}


def global_values(session: Session) -> dict[str, Any]:
    return _rows(session, GLOBAL_OWNER)


def user_values(session: Session, user_id: str) -> dict[str, Any]:
    return {k: v for k, v in _rows(session, user_id).items() if not is_global_only(k)}


def effective(session: Session, user_id: str | None = None) -> dict[str, Any]:
    values = defaults(session)
    values.update(global_values(session))
    if user_id:
        values.update(user_values(session, user_id))
    return values


def get_setting(session: Session, key: str, user_id: str | None = None, default: Any = None) -> Any:
    return effective(session, user_id).get(key, default)


def set_setting(session: Session, key: str, value: Any, user_id: str | None = None) -> None:
    """Set (or with ``value=None`` remove) a global or per-user value. Caller commits."""
    validate(key, value)
    if user_id is not None and is_global_only(key):
        raise SettingError(f"{key!r} can only be set globally")
    owner = user_id or GLOBAL_OWNER
    row = session.scalar(select(AppSetting).where(AppSetting.owner == owner, AppSetting.key == key))
    if value is None:
        if row is not None:
            session.delete(row)
        return
    if row is None:
        session.add(AppSetting(owner=owner, key=key, value=value))
    else:
        row.value = value
