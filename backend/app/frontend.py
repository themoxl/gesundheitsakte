"""Serve the built frontend (``frontend/dist``) with SPA fallback - only when it exists."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from app.errors import ApiError

log = logging.getLogger(__name__)

NO_CACHE = {"Cache-Control": "no-cache"}
IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}


def mount_frontend(app: FastAPI, dist: Path) -> bool:
    dist = dist.resolve()
    index = dist / "index.html"
    if not index.is_file():
        log.info("No built frontend at %s - API only (use `pnpm dev` for the UI)", dist)
        return False

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/") or full_path == "api":
            raise ApiError(404, "not_found", "Unknown API route")
        if full_path:
            candidate = (dist / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(dist):
                headers = IMMUTABLE if candidate.parent.name == "assets" else NO_CACHE
                return FileResponse(candidate, headers=headers)
        return FileResponse(index, headers=NO_CACHE)

    return True
