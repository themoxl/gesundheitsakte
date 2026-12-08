"""Download the bundled native Home Assistant integration (source files only)."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter
from fastapi.responses import Response

from app.config import REPO_ROOT
from app.core.auth import CurrentUser
from app.errors import ApiError

router = APIRouter()

INTEGRATION_ROOT = REPO_ROOT / "integrations" / "home_assistant" / "custom_components" / "gesundheitsakte"
ARCHIVE_ROOT = "custom_components/gesundheitsakte"
PACKAGE_FILES = frozenset(
    {
        "manifest.json",
        "__init__.py",
        "const.py",
        "protocol.py",
        "client.py",
        "coordinator.py",
        "config_flow.py",
        "sensor.py",
        "binary_sensor.py",
        "services.py",
        "panel.py",
        "frontend/gesundheitsakte-panel.js",
        "services.yaml",
        "strings.json",
        "README.md",
        "translations/de.json",
        "translations/en.json",
    }
)
REQUIRED_FILES = PACKAGE_FILES - {"README.md"}


def build_package(root: Path = INTEGRATION_ROOT) -> bytes:
    """Never include config/credentials, bytecode, symlinks or arbitrary repository files."""
    if not (root / "manifest.json").is_file() or not (root / "__init__.py").is_file():
        raise ApiError(503, "ha_package_unavailable", "Home Assistant integration package is not installed")
    root = root.resolve()
    output = BytesIO()
    included: set[str] = set()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            if (
                not path.is_file()
                or path.is_symlink()
                or not path.resolve().is_relative_to(root)
                or relative.as_posix() not in PACKAGE_FILES
            ):
                continue
            archive.write(path, f"{ARCHIVE_ROOT}/{relative.as_posix()}")
            included.add(relative.as_posix())
        # Preserve the repository's license when distributing the integration source.
        if root == INTEGRATION_ROOT.resolve() and (REPO_ROOT / "LICENSE").is_file():
            archive.write(REPO_ROOT / "LICENSE", f"{ARCHIVE_ROOT}/LICENSE")
    if not REQUIRED_FILES.issubset(included):
        raise ApiError(503, "ha_package_unavailable", "Home Assistant integration package is incomplete")
    return output.getvalue()


@router.get("/package", response_class=Response)
def download_package(_user: CurrentUser) -> Response:
    """Authenticated installation download. No health data or connection token is bundled."""
    return Response(
        build_package(),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="gesundheitsakte-home-assistant.zip"',
            "Cache-Control": "no-store",
        },
    )
