"""ICD-10-GM import with tiny synthetic sample files generated in the test (the real data is never shipped)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.initdb import init_db
from app.modules.conditions.icd10gm import Icd10gmImportError, base_code, import_file, parse_text, read_codes
from app.modules.conditions.models import Icd10gmCode
from app.plugins import CliContext, Registry

# Same structure as the BfArM "Systematik" export (*_kodes.txt); titles are synthetic placeholders.
KODES_TXT = "\n".join(
    [
        "3;N;X;10;J40;J45.-;J45;J45;Synthetische Gruppe Atemweg;Synthetische Gruppe Atemweg;;;P;P;J45;",
        "4;T;X;10;J40;J45.0;J45.0;J450;Synthetischer Code Allergie;Synthetische Gruppe Atemweg;Synth Allergie;;P;P;",
        "4;T;X;10;J40;J45.9;J45.9;J459;Synthetischer Code Ünbekannt;Synthetische Gruppe Atemweg;;;P;P;",
        "5;T;S;13;M50;M54.5-;M54.5;M545;Synthetischer Rückencode;;;;P;P;",
        "4;T;X;22;U00;U07.1!;U07.1;U071;Synthetischer Sondercode;;;;P;P;",
    ]
)

CLAML = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE ClaML SYSTEM "ClaML.dtd">
<ClaML version="2.0.0">
  <Title name="ICD-10-GM" version="2099">Synthetische Testklassifikation</Title>
  <Class code="X" kind="chapter"><Rubric kind="preferred"><Label xml:lang="de">Kapitel</Label></Rubric></Class>
  <Class code="J40-J47" kind="block"><Rubric kind="preferred"><Label xml:lang="de">Block</Label></Rubric></Class>
  <Class code="J45" kind="category">
    <SubClass code="J45.0"/>
    <Rubric kind="preferred"><Label xml:lang="de">Synthetisches <Fragment>Asthma</Fragment> Gruppe</Label></Rubric>
  </Class>
  <Class code="J45.0" kind="category">
    <SuperClass code="J45"/>
    <Rubric kind="preferred"><Label xml:lang="de">Synthetisch   allergisch</Label></Rubric>
    <Rubric kind="inclusion"><Label xml:lang="de">Einschluss</Label></Rubric>
  </Class>
  <Class code="G63.2*" kind="category">
    <Rubric kind="preferred"><Label xml:lang="de">Synthetischer Sterncode</Label></Rubric>
  </Class>
</ClaML>
"""


def test_base_code() -> None:
    assert base_code("J45.0 G") == "J45.0"
    assert base_code("m54.5r") == "M54.5"
    assert base_code("E11.90 V L") == "E11.90"
    assert base_code("Asthma") is None
    assert base_code(None) is None


def test_parse_text_formats() -> None:
    codes = {c.code: c for c in parse_text(KODES_TXT)}
    assert set(codes) == {"J45", "J45.0", "J45.9", "M54.5", "U07.1"}
    assert codes["J45.0"].title == "Synthetischer Code Allergie" and codes["J45.0"].terminal is True
    assert codes["J45"].terminal is False
    simple = list(parse_text("# Kommentar\nA00.0;Erster Titel\nB01\tZweiter Titel\nC02.1 Dritter Titel\nkein code\n"))
    assert [(c.code, c.title) for c in simple] == [
        ("A00.0", "Erster Titel"),
        ("B01", "Zweiter Titel"),
        ("C02.1", "Dritter Titel"),
    ]


def test_read_claml_zip_and_cp1252(tmp_path: Path) -> None:
    xml = tmp_path / "icd10gm2099syst_claml.xml"
    xml.write_text(CLAML, encoding="utf-8")
    codes, version, fmt = read_codes(xml)
    assert fmt == "claml" and version == "2099"
    by_code = {c.code: c for c in codes}
    assert set(by_code) == {"J45", "J45.0", "G63.2"}
    assert by_code["J45"].title == "Synthetisches Asthma Gruppe" and by_code["J45"].terminal is False
    assert by_code["J45.0"].title == "Synthetisch allergisch"

    archive = tmp_path / "icd10gm2098syst-meta.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("Klassifikationsdateien/icd10gm2098syst_kodes.txt", KODES_TXT.encode("cp1252"))
        zf.writestr("readme.txt", "nichts")
    codes, version, fmt = read_codes(archive)
    assert fmt == "text" and version == "2098" and len(codes) == 5
    assert any(c.title == "Synthetischer Code Ünbekannt" for c in codes)

    with pytest.raises(Icd10gmImportError):
        read_codes(tmp_path / "missing.txt")
    empty = tmp_path / "leer.txt"
    empty.write_text("keine codes\n", encoding="utf-8")
    assert read_codes(empty)[0] == []


def test_import_and_autocomplete(admin_client: TestClient, app: FastAPI, tmp_path: Path) -> None:
    status = admin_client.get("/api/v1/conditions/icd10gm/status").json()
    assert status["count"] == 0 and status["version"] is None
    assert admin_client.get("/api/v1/conditions/icd10gm", params={"q": "J45"}).json() == []

    source = tmp_path / "icd10gm2099syst_kodes.txt"
    source.write_text(KODES_TXT, encoding="utf-8")
    with app.state.db.session() as session:
        result = import_file(session, source)
        session.commit()
    assert result.count == 5 and result.version == "2099"

    empty = tmp_path / "leer.txt"
    empty.write_text("keine codes", encoding="utf-8")
    with app.state.db.session() as session, pytest.raises(Icd10gmImportError):
        import_file(session, empty)

    status = admin_client.get("/api/v1/conditions/icd10gm/status").json()
    assert status["count"] == 5 and status["version"] == "2099" and status["sourceFormat"] == "text"
    by_prefix = admin_client.get("/api/v1/conditions/icd10gm", params={"q": "j45"}).json()
    assert [c["code"] for c in by_prefix] == ["J45", "J45.0", "J45.9"]
    assert [c["code"] for c in admin_client.get("/api/v1/conditions/icd10gm", params={"q": "J450"}).json()] == ["J45.0"]
    by_title = admin_client.get("/api/v1/conditions/icd10gm", params={"q": "ünbekannt synthetischer"}).json()
    assert [c["code"] for c in by_title] == ["J45.9"]
    assert admin_client.get("/api/v1/conditions/icd10gm", params={"q": "100%"}).json() == []

    # re-import replaces the table
    with app.state.db.session() as session:
        import_file(session, source, version="2100")
        session.commit()
        assert session.query(Icd10gmCode).count() == 5
    assert admin_client.get("/api/v1/conditions/icd10gm/status").json()["version"] == "2100"


def test_cli_command(settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    registry = Registry.discover()
    command = registry.cli_commands["import-icd10gm"]
    source = tmp_path / "icd10gm2099syst_claml.xml"
    source.write_text(CLAML, encoding="utf-8")
    parser_args = type("Args", (), {"path": str(source), "version": None})()
    ctx = CliContext(settings=settings, registry=registry)
    try:
        assert command.run(parser_args, ctx) == 0  # type: ignore[arg-type]
        assert "3 Codes" in capsys.readouterr().out
        bad = type("Args", (), {"path": str(tmp_path / "fehlt.xml"), "version": None})()
        assert command.run(bad, ctx) == 1  # type: ignore[arg-type]
    finally:
        if ctx._db is not None:
            ctx._db.dispose()
    db = Database.for_settings(settings, registry=registry)
    init_db(db)
    with db.session() as session:
        assert session.query(Icd10gmCode).count() == 3
    db.dispose()
