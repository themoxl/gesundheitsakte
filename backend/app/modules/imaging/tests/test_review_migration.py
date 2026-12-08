"""Revision eb3222bcfe9e moves the notes of the old viewer (core ``note`` on imaging series/studies with slice
anchors) into ``imaging_comment`` without loss, and its downgrade moves them back."""

from __future__ import annotations

from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.notes.models import Note
from app.initdb import alembic_config
from app.modules.imaging.models import ImagingComment
from app.modules.imaging.tests.util import series_by_name

BEFORE = "d460ba81b2f3"


def _note(client: TestClient, **body) -> dict:
    response = client.post("/api/v1/notes", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_old_notes_become_comments_and_return_on_downgrade(
    admin_client: TestClient, app: FastAPI, person: dict, imported: dict
) -> None:
    t2 = series_by_name(imported, "T2 tra")
    anchor = {"seriesUid": t2["seriesUid"], "instanceNumber": 3, "sopUid": "1.2.3", "frame": 0, "index": 2, "x": 0.4,
              "y": 0.6}  # fmt: skip
    on_slice = _note(admin_client, targetType="imaging_series", targetId=t2["id"], text="Alte Schichtnotiz",
                     anchor=anchor, tags=["arztfrage", "Termin"])  # fmt: skip
    on_series = _note(admin_client, targetType="imaging_series", targetId=t2["id"], text="Ganze Serie", level="flagged")
    on_study = _note(
        admin_client, targetType="imaging_study", targetId=imported["id"], text="Untersuchung", level="interesting"
    )
    elsewhere = _note(admin_client, targetType="person", targetId=person["id"], text="Bleibt eine Notiz")

    db = app.state.db
    config = alembic_config(db)
    command.downgrade(config, BEFORE)
    command.upgrade(config, "head")

    with db.session() as session:
        comments = {c.id: c for c in session.scalars(select(ImagingComment))}
        assert set(comments) == {on_slice["id"], on_series["id"], on_study["id"]}
        slice_ = comments[on_slice["id"]]
        assert (slice_.scope, slice_.series_id, slice_.from_index, slice_.to_index) == ("slice", t2["id"], 2, 2)
        assert slice_.sop_uid == "1.2.3" and slice_.frame == 0
        assert slice_.shape == {"kind": "point", "x": 0.4, "y": 0.6}
        assert slice_.level == "question" and slice_.tags == ["arztfrage", "Termin"]
        assert slice_.text == "Alte Schichtnotiz" and slice_.person_id == person["id"]
        assert slice_.created_at.isoformat().startswith(on_slice["createdAt"][:19])
        assert comments[on_series["id"]].scope == "series" and comments[on_series["id"]].level == "flagged"
        study = comments[on_study["id"]]
        assert (study.scope, study.series_id, study.level) == ("study", None, "interesting")
        remaining = {n.id for n in session.scalars(select(Note))}
        assert remaining == {elsewhere["id"]}

    listed = admin_client.get(f"/api/v1/imaging/studies/{imported['id']}/comments").json()
    assert listed["total"] == 3
    here = admin_client.get(
        f"/api/v1/imaging/studies/{imported['id']}/comments", params={"series_id": t2["id"], "index": 2}
    ).json()
    assert {c["text"] for c in here["items"]} == {"Alte Schichtnotiz", "Ganze Serie", "Untersuchung"}

    # a region and a range made with the new viewer survive the way back as point/anchor notes
    admin_client.post(
        f"/api/v1/imaging/studies/{imported['id']}/comments",
        json={"scope": "range", "seriesId": t2["id"], "fromIndex": 1, "toIndex": 3, "text": "Bereich",
              "shape": {"kind": "rect", "x": 0.2, "y": 0.2, "w": 0.2, "h": 0.4}},
    )  # fmt: skip
    command.downgrade(config, BEFORE)
    with db.session() as session:
        notes = {n.text: n for n in session.scalars(select(Note))}
        assert set(notes) == {"Alte Schichtnotiz", "Ganze Serie", "Untersuchung", "Bereich", "Bleibt eine Notiz"}
        restored = notes["Alte Schichtnotiz"]
        assert restored.id == on_slice["id"] and restored.target_type == "imaging_series"
        assert restored.anchor_json is not None
        assert {k: restored.anchor_json[k] for k in ("index", "sopUid", "x", "y")} == {
            "index": 2,
            "sopUid": "1.2.3",
            "x": 0.4,
            "y": 0.6,
        }
        assert restored.level == "info" and restored.tags == ["arztfrage", "Termin"]
        assert notes["Untersuchung"].target_type == "imaging_study" and notes["Untersuchung"].anchor_json is None
        region = notes["Bereich"].anchor_json or {}
        assert (region["index"], region["toIndex"], region["x"], region["y"]) == (1, 3, 0.3, 0.4)
    command.upgrade(config, "head")
