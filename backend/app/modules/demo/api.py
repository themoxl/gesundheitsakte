"""``GET /api/v1/demo/status``: is this instance running on demo data? (no login needed - for a banner)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter

from app.deps import SettingsDep
from app.modules.demo.family import DEMO_LABEL
from app.modules.demo.seed import read_marker
from app.schemas import ApiModel

router = APIRouter()


class DemoStatus(ApiModel):
    demo: bool
    seeded_at: datetime | None = None
    label: str | None = None


@router.get("/status", response_model=DemoStatus)
def demo_status(settings: SettingsDep) -> DemoStatus:
    """``demo`` is true when DATA_DIR carries the marker written by ``app seed-demo``."""
    marker = read_marker(settings)
    if not marker or marker.get("demo") is not True:
        return DemoStatus(demo=False)
    seeded_at = None
    if isinstance(marker.get("seededAt"), str):
        try:
            seeded_at = datetime.fromisoformat(marker["seededAt"])
        except ValueError:
            seeded_at = None
    return DemoStatus(demo=True, seeded_at=seeded_at, label=DEMO_LABEL)
