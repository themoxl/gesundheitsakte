"""ATC import (xlsx, txt, CLI) with synthetic files and the demo seed on a fresh database."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings
from app.modules.medcommon.models import MedicationSupply, PznEntry
from app.modules.medications.atc_import import AtcImportError, import_atc, parse_rows
from app.modules.medications.demo import seed_demo, synthetic_pzn
from app.modules.medications.models import AtcCode, Medication
from app.modules.medications.plugin import plugin
from app.plugins import CliContext, Registry
from tests.helpers import create_person

TODAY = date(2026, 12, 3)


def test_parse_rows_heuristics() -> None:
    rows = [
        ["Amtliche Fassung 2026"],
        ["ATC-Code", "ATC-Bedeutung", "DDD", "Einheit", "Appl.-Form"],
        ["A", "Alimentäres System und Stoffwechsel"],
        ["A02BC01", "Omeprazol", "20", "mg", "O"],
        ["", "A02BC01", "Doppelt"],  # first occurrence wins
        ["X99", "kein ATC-Präfix"],
    ]
    parsed = parse_rows(rows)
    assert parsed == {"A": ("Alimentäres System und Stoffwechsel", []), "A02BC01": ("Omeprazol", ["20", "mg", "O"])}


def test_import_xlsx_and_txt(app: FastAPI, client: TestClient, tmp_path: Path) -> None:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["ATC-Code", "ATC-Bedeutung", "DDD-Info"])
    sheet.append(["N", "Nervensystem", None])
    sheet.append(["N02BE01", "Paracetamol", "3 g O"])
    xlsx = tmp_path / "atc.xlsx"
    workbook.save(xlsx)
    txt = tmp_path / "atc.txt"
    txt.write_bytes("C09AA05  Ramipril\nC09AA     ACE-Hemmer, rein\nKopfzeile ohne Code\n".encode("cp1252"))
    with app.state.db.session() as session:
        assert import_atc(session, xlsx, source_version="2026") == 2
        assert import_atc(session, txt) == 2
        session.commit()
        codes = {a.code: a for a in session.scalars(select(AtcCode))}
    assert set(codes) == {"N", "N02BE01", "C09AA05", "C09AA"}
    assert codes["N02BE01"].level == 5 and codes["N02BE01"].extra == ["3 g O"] and codes["C09AA"].level == 4
    with app.state.db.session() as session, pytest.raises(AtcImportError):
        import_atc(session, tmp_path / "missing.csv")
    empty = tmp_path / "empty.csv"
    empty.write_text("a;b;c\n1;2;3\n", encoding="utf-8")
    with app.state.db.session() as session, pytest.raises(AtcImportError):
        import_atc(session, empty)


def test_cli_import_atc(settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "atc.csv"
    source.write_text("ATC-Code;Bedeutung\nR03AC02;Salbutamol\n", encoding="utf-8")
    command = next(c for c in plugin.cli_commands if c.name == "import-atc")
    parser = argparse.ArgumentParser()
    assert command.configure is not None
    command.configure(parser)
    args = parser.parse_args([str(source), "--source-version", "Test", "--replace"])
    ctx = CliContext(settings=settings, registry=Registry.discover())
    assert command.run(args, ctx) == 0
    assert "1 ATC-Codes" in capsys.readouterr().out
    with ctx.session() as session:
        assert session.scalar(select(func.count()).select_from(AtcCode)) == 1
    bad = parser.parse_args([str(tmp_path / "nope.xlsx")])
    assert command.run(bad, ctx) == 1


def test_synthetic_pzn_is_valid() -> None:
    from app.modules.medcommon.codes import is_valid_pzn

    assert all(is_valid_pzn(synthetic_pzn(n)) for n in range(0, 200, 7))


def test_seed_demo_on_fresh_db(admin_client: TestClient, app: FastAPI) -> None:
    persons = {
        "mara": create_person(admin_client, "Mara Beispiel", birthDate="1984-05-14")["id"],
        "jonas": create_person(admin_client, "Jonas Beispiel", birthDate="1981-09-02")["id"],
        "paul": create_person(admin_client, "Paul Beispiel", birthDate="2023-11-08")["id"],
    }  # "lina" missing on purpose
    with app.state.db.session() as session:
        seed_demo(session, persons, TODAY)
        session.rollback()  # must not commit
        assert session.scalar(select(func.count()).select_from(Medication)) == 0
        seed_demo(session, persons, TODAY)
        session.commit()
        assert session.scalar(select(func.count()).select_from(Medication)) == 5
        assert session.scalar(select(func.count()).select_from(MedicationSupply)) == 5
        assert session.scalar(select(func.count()).select_from(PznEntry)) == 5
    ramipril = next(
        m
        for m in admin_client.get("/api/v1/medications/medications", params={"person_id": persons["jonas"]}).json()[
            "items"
        ]
        if m["name"].startswith("Ramipril")
    )
    detail = admin_client.get(f"/api/v1/medications/medications/{ramipril['id']}").json()
    assert len(detail["schedules"]) == 2 and detail["schedule"]["label"] == "1-0-0-0"
