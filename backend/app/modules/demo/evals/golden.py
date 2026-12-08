"""Golden files (``<set>/golden/<file>.json``): the expected extraction per document.

Format (see ``demo/README.md``)::

    {"version": 1, "file": "documents/x.pdf", "person": "mara", "documentKind": "lab_report",
     "strategy": "text_layer", "targets": [{"id": "lab_values", "module": "labs",
     "captureKinds": ["labs.lab_report"], "fields": {...}, "itemKey": ["name"], "items": [{...}],
     "fieldMatch": {"impression": "fuzzy"}}]}

The same layout works for the demo set (``demo/``) and for a private set in ``PRIVATE_EVAL_DIR``.
"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class GoldenError(ValueError):
    pass


@dataclass
class Target:
    id: str
    module: str
    capture_kinds: list[str] = field(default_factory=list)
    fields: dict[str, Any] = field(default_factory=dict)
    items: list[dict[str, Any]] = field(default_factory=list)
    item_key: list[str] = field(default_factory=lambda: ["name"])
    field_match: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Target:
        if not isinstance(data.get("id"), str) or not isinstance(data.get("module"), str):
            raise GoldenError("target needs 'id' and 'module'")
        items = data.get("items") or []
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise GoldenError("target 'items' must be a list of objects")
        return cls(
            id=data["id"],
            module=data["module"],
            capture_kinds=list(data.get("captureKinds") or []),
            fields=dict(data.get("fields") or {}),
            items=items,
            item_key=list(data.get("itemKey", ["name"]) or []),
            field_match=dict(data.get("fieldMatch") or {}),
        )


@dataclass
class EvalCase:
    case_id: str  # file name of the document, e.g. "labor-klassisch.pdf"
    relpath: str  # relative to the set directory
    path: Path
    title: str
    person: str | None
    document_kind: str
    strategy: str
    targets: list[Target]

    @property
    def expected_fields(self) -> int:
        return sum(len(t.fields) + sum(len(i) for i in t.items) for t in self.targets)


@dataclass
class CaseSet:
    directory: Path
    cases: list[EvalCase]
    skipped: list[str] = field(default_factory=list)  # golden files without capture targets (imports)


def load_case(golden_path: Path, directory: Path) -> EvalCase | None:
    data = json.loads(golden_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("file"), str):
        raise GoldenError(f"{golden_path.name}: missing 'file'")
    targets = [Target.from_json(t) for t in data.get("targets") or []]
    if not targets:
        return None
    path = (directory / data["file"]).resolve()
    if not path.is_relative_to(directory.resolve()):
        raise GoldenError(f"{golden_path.name}: 'file' must stay inside the set directory")
    return EvalCase(
        case_id=Path(data["file"]).name,
        relpath=data["file"],
        path=path,
        title=str(data.get("title") or Path(data["file"]).stem),
        person=data.get("person"),
        document_kind=str(data.get("documentKind") or "other"),
        strategy=str(data.get("strategy") or "unknown"),
        targets=targets,
    )


def load_cases(directory: Path, *, only: str | None = None, kind: str | None = None) -> CaseSet:
    """All cases of a set. ``only`` = glob on the file name, ``kind`` = document kind filter."""
    golden_dir = directory / "golden"
    if not golden_dir.is_dir():
        raise GoldenError(f"no golden/ directory in {directory}")
    cases: list[EvalCase] = []
    skipped: list[str] = []
    for golden_path in sorted(golden_dir.glob("*.json")):
        case = load_case(golden_path, directory)
        if case is None:
            skipped.append(golden_path.name)
            continue
        if only and not fnmatch.fnmatch(case.case_id, only) and not fnmatch.fnmatch(case.relpath, only):
            continue
        if kind and case.document_kind != kind:
            continue
        if not case.path.is_file():
            raise GoldenError(f"{golden_path.name}: document {case.relpath} not found")
        cases.append(case)
    return CaseSet(directory=directory, cases=cases, skipped=skipped)
