"""Common FastAPI dependencies. Auth dependencies live in :mod:`app.core.auth` (``CurrentUser`` ...)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.config import Settings
from app.db import SessionDep, get_session
from app.plugins import Registry, get_registry


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
RegistryDep = Annotated[Registry, Depends(get_registry)]

__all__ = ["RegistryDep", "SessionDep", "SettingsDep", "get_app_settings", "get_registry", "get_session"]
