"""Regenerate the synthetic demo documents (deterministic).

Usage (from the repository root)::

    py -3.12 -m uv run --project backend python demo/generate/build.py           # write into demo/
    py -3.12 -m uv run --project backend python demo/generate/build.py --check   # compare with demo/
    py -3.12 -m uv run --project backend python demo/generate/build.py --out X   # write elsewhere

Uses only backend dependencies (reportlab, pillow, numpy, ppf-datamatrix, openpyxl).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEMO_DIR = HERE.parent
sys.path.insert(0, str(HERE))

from demogen import build_all, generate  # noqa: E402

TEXT_SUFFIXES = {".json", ".xml"}


def _comparable(relpath: str, data: bytes) -> bytes:
    """Manifest hashes depend on binary output (zlib/FreeType builds); compare the manifest without them."""
    if relpath != "manifest.json":
        return data
    manifest = json.loads(data)
    for entry in manifest["files"]:
        if Path(entry["file"]).suffix not in TEXT_SUFFIXES:
            entry.pop("sha256", None)
            entry.pop("bytes", None)
    return json.dumps(manifest, sort_keys=True).encode()


def check(demo_dir: Path) -> int:
    outputs = generate()
    problems, warnings = [], []
    for relpath, data in sorted(outputs.items()):
        existing = demo_dir / relpath
        if not existing.is_file():
            problems.append(f"missing: {relpath}")
            continue
        current = existing.read_bytes()
        suffix = Path(relpath).suffix
        if suffix in TEXT_SUFFIXES or relpath.startswith("golden/"):
            if _comparable(relpath, current) != _comparable(relpath, data):
                problems.append(f"differs: {relpath}")
        elif current != data:
            warnings.append(f"binary differs (platform-dependent encoder?): {relpath}")
    for line in warnings:
        print(f"warning: {line}")
    for line in problems:
        print(f"error: {line}")
    print("demo documents up to date" if not problems else "run demo/generate/build.py to regenerate")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the synthetic demo documents")
    parser.add_argument("--out", type=Path, default=DEMO_DIR, help="target directory (default: demo/)")
    parser.add_argument("--check", action="store_true", help="only compare with the committed files")
    args = parser.parse_args(argv)
    if args.check:
        return check(args.out)
    outputs = build_all(args.out)
    for relpath, data in sorted(outputs.items()):
        print(f"{len(data):>9}  {relpath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
