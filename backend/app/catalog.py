"""Generic loader for catalog YAML files (``catalog/<subdir>/*.yaml``), validated with pydantic.

Modules with own catalogs (derived markers, checkups, immunizations) use this::

    from app.catalog import load_catalog
    files = load_catalog(settings.catalog_dir, "checkups", CheckupCatalogFile)  # [(path, model), ...]

Schemas of all catalog folders are documented in ``catalog/README.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel, ValidationError

M = TypeVar("M", bound=BaseModel)


class CatalogError(ValueError):
    def __init__(self, path: Path, message: str) -> None:
        super().__init__(f"{path.name}: {message}")
        self.path = path


@dataclass(frozen=True)
class CatalogFile[M2]:
    path: Path
    data: M2


def catalog_files(catalog_dir: Path, subdir: str) -> list[Path]:
    directory = catalog_dir / subdir
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.iterdir() if p.suffix in (".yaml", ".yml") and not p.name.startswith("_"))


def load_file(path: Path, model: type[M]) -> M:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise CatalogError(path, f"invalid YAML ({exc})") from exc
    if raw is None:
        raw = {}
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        details = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:10])
        raise CatalogError(path, details) from exc


def load_catalog(catalog_dir: Path, subdir: str, model: type[M]) -> list[CatalogFile[M]]:
    """Load and validate every YAML file of ``catalog/<subdir>``; raises :class:`CatalogError`."""
    return [CatalogFile(path, load_file(path, model)) for path in catalog_files(catalog_dir, subdir)]
