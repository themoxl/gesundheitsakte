"""Vitals tests: the test catalog is empty by default - copy the repo's vitals catalog into it so every
standard fixture (``admin_client``, ``member_client``, ``person`` ...) has the vital-sign codes."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.config import REPO_ROOT, Settings

VITALS_CATALOG = REPO_ROOT / "catalog" / "observations" / "vitals.yaml"


@pytest.fixture
def settings(settings: Settings) -> Settings:
    shutil.copy(VITALS_CATALOG, Path(settings.catalog_dir) / "observations" / "vitals.yaml")
    return settings
