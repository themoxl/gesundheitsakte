"""Deterministic generator for the synthetic demo documents of the Gesundheitsakte.

``build_all(out_dir)`` writes::

    <out_dir>/documents/*.pdf|png|jpg   uploadable demo documents (``app seed-demo`` stores them)
    <out_dir>/imports/*.xlsx|json|xml   import samples for the vitals module
    <out_dir>/golden/<file>.json        expected extraction per file (ground truth for ``app eval``)
    <out_dir>/manifest.json             list of all files with person, kind, provider, sha256

All content is fictional and marked "DEMO – fiktive Daten".
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import bmp, cards, imports, labs, letters, packages
from .common import DEMO_LABEL, FAMILY, PROVIDERS

GOLDEN_VERSION = 1
MAX_FILE_BYTES = 1024 * 1024

Generator = Callable[[], tuple[bytes, dict[str, Any]]]

# (relative path, generator, document title used when stored)
FILES: list[tuple[str, Generator, str]] = [
    ("documents/labor-klassisch.pdf", labs.classic, "Laborbefund MVZ Labor Musterstadt"),
    ("documents/labor-kumulativ.pdf", labs.cumulative, "Kumulativbefund MVZ Labor Musterstadt"),
    ("documents/labor-scan.pdf", labs.scan, "Laborbefund (Scan)"),
    ("documents/arztbrief-hausarzt.pdf", letters.arztbrief, "Arztbrief Hausarztpraxis am Lindenplatz"),
    ("documents/mrt-befund-knie.pdf", letters.mrt_befund, "MRT rechtes Knie"),
    ("documents/impfbuch-seite.jpg", cards.impfbuch, "Impfbuch – Standardimpfungen"),
    ("documents/allergiepass.jpg", cards.allergiepass, "Allergiepass"),
    ("documents/medikationsplan.pdf", bmp.medikationsplan, "Medikationsplan"),
    ("documents/packung-rx-datamatrix.png", packages.rx_package, "Packung Ramipril DEMO 5 mg"),
    ("documents/packung-otc-code39.png", packages.otc_package, "Packung Ibuprofen DEMO 400 mg"),
    ("imports/blutdruck-format-a.xlsx", imports.bp_format_a, "Blutdruck-Tabelle Format A"),
    ("imports/blutdruck-format-b.xlsx", imports.bp_format_b, "Blutdruck-Tabelle Format B"),
    ("imports/health-auto-export.json", imports.health_auto_export, "Health Auto Export"),
    ("imports/apple-health-export.xml", imports.apple_health_export, "Apple Health export.xml"),
]

MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".json": "application/json",
    ".xml": "application/xml",
}


def golden_name(relpath: str) -> str:
    return f"golden/{Path(relpath).name}.json"


def dump_json(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def generate() -> dict[str, bytes]:
    """All output files in memory: ``{relative path: bytes}`` (incl. golden files and manifest)."""
    outputs: dict[str, bytes] = {}
    entries: list[dict[str, Any]] = []
    for relpath, generator, title in FILES:
        data, golden = generator()
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"{relpath} is larger than 1 MB ({len(data)} bytes)")
        outputs[relpath] = data
        record = {"version": GOLDEN_VERSION, "file": relpath, "label": DEMO_LABEL, **golden}
        outputs[golden_name(relpath)] = dump_json(record)
        entries.append(
            {
                "file": relpath,
                "type": "import" if golden["documentKind"] == "import" else "document",
                "person": golden["person"],
                "kind": golden["documentKind"],
                "title": title,
                "documentDate": golden.get("documentDate"),
                "provider": golden.get("provider"),
                "strategy": golden["strategy"],
                "golden": golden_name(relpath),
                "mime": MIME[Path(relpath).suffix],
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    manifest = {
        "version": GOLDEN_VERSION,
        "label": DEMO_LABEL,
        "generator": "demo/generate/build.py",
        "family": [
            {"key": p.key, "name": p.display_name, "birthDate": p.birth_date.isoformat(), "sex": p.sex}
            for p in FAMILY.values()
        ],
        "providers": [{"key": p.key, "name": p.name, "kind": p.kind} for p in PROVIDERS.values()],
        "files": entries,
    }
    outputs["manifest.json"] = dump_json(manifest)
    return outputs


def build_all(out_dir: Path) -> dict[str, bytes]:
    outputs = generate()
    for relpath, data in outputs.items():
        target = out_dir / relpath
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return outputs
