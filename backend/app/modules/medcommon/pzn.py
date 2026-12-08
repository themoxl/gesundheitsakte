"""Local PZN cache (``medcommon_pzn``): names are entered once (or read from a package photo / BMP plan
photo) and then known for every later scan. Never shipped with data (no free PZN source exists)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.medcommon.codes import normalize_pzn
from app.modules.medcommon.models import PznEntry

_FIELDS = ("name", "strength", "form", "pack_size", "pack_unit", "ingredients", "atc")


def get_pzn(session: Session, pzn: str | None) -> PznEntry | None:
    normalized = normalize_pzn(pzn)
    return session.get(PznEntry, normalized) if normalized else None


def lookup_many(session: Session, pzns: list[str]) -> dict[str, PznEntry]:
    keys = sorted({p for p in (normalize_pzn(x) for x in pzns) if p})
    if not keys:
        return {}
    return {e.pzn: e for e in session.scalars(select(PznEntry).where(PznEntry.pzn.in_(keys)))}


def upsert_pzn(
    session: Session,
    pzn: str,
    *,
    source: str = "manual",
    user_id: str | None = None,
    overwrite: bool = True,
    **fields: Any,
) -> PznEntry | None:
    """Create or update a cache entry. ``overwrite=False`` only fills empty fields (used by imports).

    Returns ``None`` when ``pzn`` is malformed or no name is known.
    """
    normalized = normalize_pzn(pzn)
    if normalized is None:
        return None
    values = {k: v for k, v in fields.items() if k in _FIELDS and v not in (None, "", [])}
    entry = session.get(PznEntry, normalized)
    if entry is None:
        if not values.get("name"):
            return None
        entry = PznEntry(pzn=normalized, name=str(values["name"])[:300], source=source, ingredients=[])
        session.add(entry)
    for key, value in values.items():
        if overwrite or getattr(entry, key) in (None, "", []):
            setattr(entry, key, value)
    if overwrite:
        entry.source = source
    entry.updated_by = user_id or entry.updated_by
    session.flush()
    return entry
