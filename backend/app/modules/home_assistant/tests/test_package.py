"""The download contains only the native integration, never runtime secrets."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from app.errors import ApiError
from app.modules.home_assistant.package import ARCHIVE_ROOT, REQUIRED_FILES, build_package


def test_package_contains_installable_source_only(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text('{"domain":"gesundheitsakte"}', encoding="utf-8")
    (tmp_path / "__init__.py").write_text("# synthetic integration", encoding="utf-8")
    (tmp_path / "services.yaml").write_text("send_measurement: {}", encoding="utf-8")
    (tmp_path / "translations").mkdir()
    (tmp_path / "translations" / "de.json").write_text("{}", encoding="utf-8")
    for filename in REQUIRED_FILES:
        path = tmp_path / filename
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# synthetic package file", encoding="utf-8")
    (tmp_path / ".env").write_text("SYNTHETIC_SECRET=x", encoding="utf-8")
    (tmp_path / "credentials.json").write_text('{"synthetic":"not included"}', encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "module.pyc").write_bytes(b"not part of download")
    (tmp_path / "local").mkdir()
    (tmp_path / "local" / "test.json").write_text("{}", encoding="utf-8")
    with ZipFile(BytesIO(build_package(tmp_path))) as archive:
        assert set(archive.namelist()) == {f"{ARCHIVE_ROOT}/{name}" for name in REQUIRED_FILES}


def test_missing_package_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(ApiError) as error:
        build_package(tmp_path)
    assert error.value.code == "ha_package_unavailable"


def test_incomplete_package_is_not_downloadable(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    (tmp_path / "__init__.py").write_text("", encoding="utf-8")
    with pytest.raises(ApiError) as error:
        build_package(tmp_path)
    assert error.value.code == "ha_package_unavailable"
