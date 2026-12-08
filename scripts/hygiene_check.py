#!/usr/bin/env python3
"""Data-hygiene check for staged files (plan.md section 15).

Blocks, outside ``demo/``:
  * PDF files (by extension or ``%PDF`` signature)
  * files with a DICOM signature (``DICM`` at byte 128)
  * files larger than 1 MB
Blocks everywhere:
  * private configuration, key files, database files and backup archives
  * added text lines that contain an entry of the local denylist
    ``~/.config/gesundheitsakte/denylist.txt`` (case-insensitive, one entry per line,
    ``#`` starts a comment). The file is optional and must never be committed.

Usage:
  python scripts/hygiene_check.py            # check staged files (pre-commit hook)
  python scripts/hygiene_check.py FILE...    # check the given files from the working tree

Exit code 0 = clean, 1 = violations found. Only the standard library is used.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 1024 * 1024
ALLOWED_PREFIX = "demo/"
DENYLIST_ENV = "GESUNDHEITSAKTE_DENYLIST"


@dataclass(frozen=True)
class Violation:
    path: str
    reason: str

    def __str__(self) -> str:
        return f"{self.path}: {self.reason}"


def default_denylist_path() -> Path:
    override = os.environ.get(DENYLIST_ENV)
    if override:
        return Path(override)
    return Path.home() / ".config" / "gesundheitsakte" / "denylist.txt"


def load_denylist(path: Path | None = None) -> list[str]:
    path = path or default_denylist_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError):
        return []
    entries = []
    for line in raw.splitlines():
        entry = line.strip()
        if entry and not entry.startswith("#"):
            entries.append(entry.casefold())
    return entries


def _normalize(path: str) -> str:
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def in_demo(path: str) -> bool:
    return _normalize(path).startswith(ALLOWED_PREFIX)


def is_dicom(head: bytes) -> bool:
    return len(head) >= 132 and head[128:132] == b"DICM"


def is_pdf(path: str, head: bytes) -> bool:
    return path.lower().endswith(".pdf") or head.startswith(b"%PDF")


def check_blob(path: str, data: bytes, size: int | None = None) -> list[Violation]:
    """Check one file's content. ``data`` may be the whole file or its first bytes."""
    path = _normalize(path)
    parts = path.lower().split("/")
    name = parts[-1]
    if name == ".env" or name.startswith(".env.") or "secrets" in parts[:-1]:
        return [Violation(path, "local secret or environment file")]
    if name.endswith((".key", ".pem", ".p12", ".pfx")):
        return [Violation(path, "key or certificate container")]
    if data.startswith(b"SQLite format 3\0") or name.endswith(
        (".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3", ".zip", ".zip.partial")
    ):
        return [Violation(path, "database or backup archive")]
    if in_demo(path):
        return []
    found: list[Violation] = []
    head = data[:256]
    size = len(data) if size is None else size
    if is_pdf(path, head):
        found.append(Violation(path, "PDF outside demo/ (real documents never belong in the repo)"))
    if is_dicom(head):
        found.append(Violation(path, "DICOM signature (DICM at byte 128) outside demo/"))
    if size > MAX_BYTES:
        found.append(Violation(path, f"file is {size / 1024 / 1024:.1f} MB (> 1 MB) outside demo/"))
    return found


def check_lines(path: str, lines: list[str], denylist: list[str]) -> list[Violation]:
    if not denylist:
        return []
    found: list[Violation] = []
    for number, line in enumerate(lines, start=1):
        folded = line.casefold()
        for entry in denylist:
            if entry in folded:
                # Never echo the matched entry: it is sensitive by definition.
                found.append(Violation(_normalize(path), f"line {number} matches an entry of the local denylist"))
                break
    return found


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def staged_files() -> list[str]:
    out = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def staged_blob(path: str) -> bytes:
    return _git("show", f":{path}")


def staged_added_lines(path: str) -> list[str]:
    out = _git("diff", "--cached", "-U0", "--no-color", "--", path).decode("utf-8", "replace")
    return [line[1:] for line in out.splitlines() if line.startswith("+") and not line.startswith("+++")]


def check_staged(denylist: list[str]) -> list[Violation]:
    found: list[Violation] = []
    for path in staged_files():
        data = staged_blob(path)
        found.extend(check_blob(path, data))
        if b"\0" not in data[:8192]:
            found.extend(check_lines(path, staged_added_lines(path), denylist))
    return found


def check_paths(paths: list[str], denylist: list[str]) -> list[Violation]:
    found: list[Violation] = []
    for path in paths:
        file = Path(path)
        if not file.is_file():
            continue
        size = file.stat().st_size
        with file.open("rb") as handle:
            head = handle.read(8192)
        found.extend(check_blob(path, head, size))
        if denylist and b"\0" not in head and size <= 20 * MAX_BYTES:
            text = file.read_text(encoding="utf-8", errors="replace")
            found.extend(check_lines(path, text.splitlines(), denylist))
    return found


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    denylist = load_denylist()
    violations = check_paths(argv, denylist) if argv else check_staged(denylist)
    if not violations:
        return 0
    print("Datenhygiene: Commit blockiert (plan.md §15).", file=sys.stderr)
    for violation in violations:
        print(f"  - {violation}", file=sys.stderr)
    print("Echte Gesundheitsdaten gehören nach DATA_DIR, nie ins Repo. Synthetische Dateien nach demo/.",
          file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
