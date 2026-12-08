from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.auth import AdminUser, CurrentUser
from app.core.settings import service
from app.db import SessionDep
from app.errors import bad_request
from app.schemas import ApiModel

router = APIRouter()


class SettingsRead(ApiModel):
    values: dict[str, Any]  # effective values for the current user
    global_values: dict[str, Any]
    user_values: dict[str, Any]


class SettingsUpdate(ApiModel):
    values: dict[str, Any]  # value null = remove the override


def _read(session: SessionDep, user_id: str) -> SettingsRead:
    return SettingsRead(
        values=service.effective(session, user_id),
        global_values=service.global_values(session),
        user_values=service.user_values(session, user_id),
    )


@router.get("", response_model=SettingsRead)
def get_settings(user: CurrentUser, session: SessionDep) -> SettingsRead:
    return _read(session, user.id)


@router.put("/user", response_model=SettingsRead)
def update_user_settings(body: SettingsUpdate, user: CurrentUser, session: SessionDep) -> SettingsRead:
    try:
        for key, value in body.values.items():
            service.set_setting(session, key, value, user_id=user.id)
    except service.SettingError as exc:
        raise bad_request("invalid_setting", str(exc)) from exc
    session.commit()
    return _read(session, user.id)


@router.put("/global", response_model=SettingsRead)
def update_global_settings(body: SettingsUpdate, admin: AdminUser, session: SessionDep) -> SettingsRead:
    try:
        for key, value in body.values.items():
            service.set_setting(session, key, value)
    except service.SettingError as exc:
        raise bad_request("invalid_setting", str(exc)) from exc
    session.commit()
    return _read(session, admin.id)
