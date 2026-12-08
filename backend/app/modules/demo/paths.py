"""Where the demo set and the eval configuration live (repo checkout or Docker image: ``/app/demo``)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT


def demo_dir() -> Path:
    """``GA_DEMO_DIR`` or ``<repo>/demo``."""
    override = os.environ.get("GA_DEMO_DIR")
    return Path(override).expanduser().resolve() if override else REPO_ROOT / "demo"


def evals_dir() -> Path:
    """``GA_EVALS_DIR`` or ``<repo>/evals``."""
    override = os.environ.get("GA_EVALS_DIR")
    return Path(override).expanduser().resolve() if override else REPO_ROOT / "evals"


def load_manifest(directory: Path | None = None) -> dict[str, Any] | None:
    """``demo/manifest.json`` or ``None`` if the demo set is not available."""
    path = (directory or demo_dir()) / "manifest.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
