"""Tests for scripts/hygiene_check.py (data hygiene pre-commit check, plan.md §15)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from app.config import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "hygiene_check.py"


@pytest.fixture(scope="module")
def hygiene() -> ModuleType:
    spec = importlib.util.spec_from_file_location("hygiene_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses need the module registered
    spec.loader.exec_module(module)
    return module


def dicom_bytes() -> bytes:
    return b"\0" * 128 + b"DICM" + b"\0" * 64


def test_blob_rules(hygiene: ModuleType) -> None:
    assert hygiene.check_blob("docs/readme.md", b"hello") == []
    assert hygiene.check_blob("befund.pdf", b"%PDF-1.7")
    assert hygiene.check_blob("renamed.txt", b"%PDF-1.4 sneaky")  # signature, not only the extension
    assert hygiene.check_blob("demo/labor/befund.pdf", b"%PDF-1.7") == []
    assert hygiene.check_blob("ct/IM0001", dicom_bytes())
    assert hygiene.check_blob("demo/dicom/IM0001", dicom_bytes()) == []
    big = hygiene.check_blob("data.bin", b"x", size=2 * 1024 * 1024)
    assert big and "MB" in big[0].reason
    assert hygiene.check_blob("./demo/big.bin", b"x", size=5 * 1024 * 1024) == []


def test_denylist(hygiene: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    denylist = tmp_path / "denylist.txt"
    denylist.write_text("# comment\nErika Mustermann\n01.02.1980\n\n", encoding="utf-8")
    monkeypatch.setenv(hygiene.DENYLIST_ENV, str(denylist))
    entries = hygiene.load_denylist()
    assert entries == ["erika mustermann", "01.02.1980"]
    found = hygiene.check_lines("notes.md", ["ok", "Patientin ERIKA MUSTERMANN"], entries)
    assert len(found) == 1 and "line 2" in found[0].reason
    assert "erika" not in str(found[0]).lower()  # the sensitive entry is never echoed
    monkeypatch.setenv(hygiene.DENYLIST_ENV, str(tmp_path / "missing.txt"))
    assert hygiene.load_denylist() == []


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_staged_mode(hygiene: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    run = lambda *args: subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    denylist = tmp_path / "deny.txt"
    denylist.write_text("Geheimname\n", encoding="utf-8")
    monkeypatch.setenv(hygiene.DENYLIST_ENV, str(denylist))
    monkeypatch.chdir(repo)

    (repo / "ok.md").write_text("harmlos\n", encoding="utf-8")
    run("add", "ok.md")
    assert hygiene.main([]) == 0

    (repo / "brief.pdf").write_bytes(b"%PDF-1.7 synthetic")
    (repo / "demo").mkdir()
    (repo / "demo" / "ok.pdf").write_bytes(b"%PDF-1.7 synthetic")
    (repo / "notiz.md").write_text("Termin mit geheimname\n", encoding="utf-8")
    run("add", "brief.pdf", "demo/ok.pdf", "notiz.md")
    violations = hygiene.check_staged(hygiene.load_denylist())
    paths = sorted(v.path for v in violations)
    assert paths == ["brief.pdf", "notiz.md"]
    assert hygiene.main([]) == 1


def test_install_hook(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("install_hooks", REPO_ROOT / "scripts" / "install_hooks.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    hook = module.install(tmp_path / "hooks")
    assert hook.read_text(encoding="utf-8").startswith("#!/bin/sh")
    assert "hygiene_check.py" in hook.read_text(encoding="utf-8")
