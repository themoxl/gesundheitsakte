"""Readable study folders (plan.md §5) and the one-time rename of old ``<StudyInstanceUID>`` folders."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from datetime import date
from pathlib import Path, PurePosixPath

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.modules.imaging import dicom
from app.modules.imaging.models import ImagingInstance, ImagingSeries, ImagingStudy
from app.modules.imaging.relocate import relocate_legacy_studies
from app.modules.imaging.storage import short_hash, study_folder_name
from app.modules.imaging.tests.util import get_frame

UID = "1.2.826.0.1.3680043.8.498.1"
H8 = short_hash(UID, 8)


# --- naming ---------------------------------------------------------------------------------------
def test_folder_name_has_date_modality_region_and_short_id() -> None:
    assert (
        study_folder_name(UID, date(2025, 11, 12), "MR", "MRT Schädel nativ") == f"2025-11-12_mrt-schaedel-nativ_{H8}"
    )
    assert study_folder_name(UID, date(2026, 3, 1), "MR", "Ganzkörper-MRT") == f"2026-03-01_mrt-ganzkoerper_{H8}"
    assert study_folder_name(UID, date(2026, 3, 1), "CT", "CT Thorax") == f"2026-03-01_ct-thorax_{H8}"
    assert study_folder_name(UID, date(2026, 3, 1), "DX", "Röntgen Knie li.") == f"2026-03-01_roentgen-knie-li_{H8}"


def test_folder_name_fallbacks() -> None:
    assert study_folder_name(UID, None, "CT", "") == f"ohne-datum_ct_{H8}"
    assert study_folder_name(UID, date(2025, 1, 2), "MR", "HEAD") == f"2025-01-02_mrt-head_{H8}"
    # no image modality known (presentation state first, unknown code): the description keeps "mrt"
    assert study_folder_name(UID, date(2025, 1, 2), None, "MRT Knie") == f"2025-01-02_bildgebung-mrt-knie_{H8}"
    assert study_folder_name(UID, date(2025, 1, 2), "ZZ", None) == f"2025-01-02_bildgebung_{H8}"
    assert study_folder_name(UID, date(2025, 1, 2), "MR", None, hash_length=16).endswith(f"_{short_hash(UID, 16)}")


def test_folder_name_is_short_and_safe() -> None:
    name = study_folder_name(UID, date(2025, 1, 2), "MR", 'Sehr lange Beschreibung: <Kopf> / "Hals" ' * 5)
    region = name.split("_")[1].removeprefix("mrt-")
    assert len(region) <= 40 and not region.endswith("-")
    assert all(c.isalnum() or c in "-_" for c in name)


# --- helpers --------------------------------------------------------------------------------------
def _study(app: FastAPI, study_id: str) -> tuple[str, str, list[str]]:
    with app.state.db.session() as session:
        study = session.get(ImagingStudy, study_id)
        assert study is not None
        paths = list(
            session.scalars(
                select(ImagingInstance.file_path)
                .join(ImagingSeries, ImagingSeries.id == ImagingInstance.series_id)
                .where(ImagingSeries.study_id == study_id)
            )
        )
        return study.storage_path, study.study_uid, paths


def _make_legacy(app: FastAPI, settings: Settings, study_id: str, *, move_folder: bool = True) -> str:
    """Turn an imported study back into the pre-readable layout (folder = bare UID). Returns the legacy path."""
    with app.state.db.session() as session:
        study = session.get(ImagingStudy, study_id)
        assert study is not None
        readable = study.storage_path
        legacy = str(PurePosixPath(readable).parent / study.study_uid)
        instances = session.scalars(
            select(ImagingInstance)
            .join(ImagingSeries, ImagingSeries.id == ImagingInstance.series_id)
            .where(ImagingSeries.study_id == study_id)
        )
        for instance in instances:
            instance.file_path = legacy + instance.file_path.removeprefix(readable)
        study.storage_path = legacy
        session.commit()
    if move_folder:
        (settings.data_dir / readable).rename(settings.data_dir / legacy)
    dicom.FRAME_CACHE.clear()
    return legacy


def _relocate(app: FastAPI, settings: Settings) -> int:
    with app.state.db.session() as session:
        return relocate_legacy_studies(session, settings)


def _assert_files_present(settings: Settings, folder: str, paths: list[str]) -> None:
    assert paths and all(p.startswith(f"{folder}/") for p in paths)
    assert all((settings.data_dir / p).is_file() for p in paths)


# --- one-time rename ------------------------------------------------------------------------------
def test_old_uid_folder_is_renamed_and_still_readable(
    admin_client: TestClient, imported: dict, app: FastAPI, settings: Settings
) -> None:
    readable = imported["storagePath"]
    legacy = _make_legacy(app, settings, imported["id"])
    assert (settings.data_dir / legacy).is_dir() and not (settings.data_dir / readable).exists()

    assert _relocate(app, settings) == 1
    storage_path, _uid, paths = _study(app, imported["id"])
    assert storage_path == readable
    assert not (settings.data_dir / legacy).exists()
    _assert_files_present(settings, readable, paths)
    files = [p for p in (settings.data_dir / readable).rglob("*") if p.is_file()]
    assert files and not files[0].stat().st_mode & stat.S_IWRITE  # originals stay read-only
    detail = admin_client.get(f"/api/v1/imaging/studies/{imported['id']}").json()
    assert detail["storagePath"] == readable
    values, _ = get_frame(admin_client, detail["series"][0]["id"], 0)
    assert values.size > 0
    assert _relocate(app, settings) == 0  # idempotent


def test_interrupted_rename_is_repaired(imported: dict, app: FastAPI, settings: Settings) -> None:
    """Folder already renamed, but the paths were not committed (crash) -> only the paths are rewritten."""
    readable = imported["storagePath"]
    _make_legacy(app, settings, imported["id"], move_folder=False)
    assert _relocate(app, settings) == 1
    storage_path, _uid, paths = _study(app, imported["id"])
    assert storage_path == readable
    _assert_files_present(settings, readable, paths)


def test_missing_or_blocked_folder_is_left_alone(imported: dict, app: FastAPI, settings: Settings) -> None:
    readable = imported["storagePath"]
    legacy = _make_legacy(app, settings, imported["id"])
    # target exists already (e.g. restored copy): nothing is moved or merged
    (settings.data_dir / readable).mkdir()
    assert _relocate(app, settings) == 0
    assert _study(app, imported["id"])[0] == legacy and (settings.data_dir / legacy).is_dir()
    # folder missing altogether: paths stay as they are
    (settings.data_dir / readable).rmdir()
    (settings.data_dir / legacy).rename(settings.data_dir / f"{legacy}-elsewhere")
    assert _relocate(app, settings) == 0
    assert _study(app, imported["id"])[0] == legacy


def test_import_into_existing_study_uses_its_stored_folder(
    admin_client: TestClient, imported: dict, app: FastAPI, settings: Settings, synthetic, import_zip
) -> None:
    """A re-import adds missing images to the study's own folder, even an old UID folder."""
    readable = imported["storagePath"]
    legacy = _make_legacy(app, settings, imported["id"])
    with app.state.db.session() as session:
        instance = session.scalars(select(ImagingInstance).order_by(ImagingInstance.file_path)).first()
        assert instance is not None
        removed = settings.data_dir / instance.file_path
        session.delete(instance)
        session.commit()
    os.chmod(removed, stat.S_IWRITE | stat.S_IREAD)
    removed.unlink()

    result = import_zip(admin_client, imported["personId"], synthetic.zip_bytes)["result"]
    assert result["new_instances"] == 1
    assert removed.is_file()
    assert not (settings.data_dir / readable).exists()  # no second folder for the same study
    _assert_files_present(settings, legacy, _study(app, imported["id"])[2])

    assert _relocate(app, settings) == 1
    _assert_files_present(settings, readable, _study(app, imported["id"])[2])


def test_app_start_renames_old_folders(
    imported: dict, app: FastAPI, settings: Settings, make_app: Callable[..., FastAPI]
) -> None:
    readable = imported["storagePath"]
    _make_legacy(app, settings, imported["id"])
    with TestClient(make_app()):  # lifespan runs the startup hooks
        pass
    storage_path, _uid, paths = _study(app, imported["id"])
    assert storage_path == readable
    _assert_files_present(settings, readable, paths)
    assert [p.name for p in Path(settings.data_dir / readable).parent.iterdir()] == [PurePosixPath(readable).name]
