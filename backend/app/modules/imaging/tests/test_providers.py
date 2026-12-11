"""Contracts: entity types + notes with slice anchors, timeline, Thea (facts only), export, search, summary,
report links (incl. absent procedures module) and deleting a study."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.links.api import create_link
from app.core.links.models import Link
from app.core.notes.models import Note
from app.core.persons.models import Person
from app.modules.imaging.models import ImagingSeries, ImagingStudy
from app.modules.imaging.providers import imaging_body
from app.modules.imaging.tests.util import series_by_name
from tests.helpers import make_pdf, upload


def test_timeline_entry_per_study(admin_client: TestClient, person: dict, imported: dict) -> None:
    events = admin_client.get("/api/v1/timeline", params={"person_id": person["id"]}).json()["items"]
    event = next(e for e in events if e["module"] == "imaging")
    assert event["id"] == f"imaging:imaging_study:{imported['id']}"
    assert event["at"].startswith("2026-03-12") and event["precision"] == "date"
    assert event["url"] == f"/imaging/studies/{imported['id']}"
    assert event["ref"]["type"] == "imaging_study"


def test_body_provider_distinguishes_study_scope_from_image_series(app: FastAPI) -> None:
    with app.state.db.session() as session:
        person = Person(display_name="Synthetic example", slug="synthetic-example")
        session.add(person)
        session.flush()
        study = ImagingStudy(person_id=person.id, study_uid="1.2.3", storage_path="example")
        study.series = [
            ImagingSeries(person_id=person.id, series_uid="1.2.3.1", body_part="HEAD"),
            ImagingSeries(person_id=person.id, series_uid="1.2.3.2", body_part="KNEE"),
            ImagingSeries(person_id=person.id, series_uid="1.2.3.3", body_part="WHOLEBODY", is_image=False),
        ]
        session.add(study)
        session.flush()
        owner = {study.id: person.id}
        assert {item.area for item in imaging_body.derive(session, owner)[study.id]} == {"head", "knee"}
        assert imaging_body.derive(session, {study.id: "different-person"}) == {}

        study.description = "Ganzkörper-MRT"
        session.flush()
        assert [item.area for item in imaging_body.derive(session, owner)[study.id]] == ["whole_body"]

        study.description = ""
        study.series[0].body_part = "WHOLEBODY"
        session.flush()
        assert [item.area for item in imaging_body.derive(session, owner)[study.id]] == ["whole_body"]

        # Without a usable series tag, the study description names the region; a local tag is read as well.
        plain = ImagingStudy(person_id=person.id, study_uid="1.2.4", storage_path="plain", description="MRT Knie re.")
        plain.series = [ImagingSeries(person_id=person.id, series_uid="1.2.4.1", body_part=None)]
        local = ImagingStudy(person_id=person.id, study_uid="1.2.5", storage_path="local")
        local.series = [ImagingSeries(person_id=person.id, series_uid="1.2.5.1", body_part="LWS")]
        session.add_all([plain, local])
        session.flush()
        derived = imaging_body.derive(session, {plain.id: person.id, local.id: person.id})
        assert [(item.area, item.side) for item in derived[plain.id]] == [("knee", "right")]
        assert [item.area for item in derived[local.id]] == ["lumbar_spine"]


def test_notes_with_slice_anchor_and_entity_resolution(admin_client: TestClient, imported: dict, person) -> None:
    t2 = series_by_name(imported, "T2 tra")
    anchor = {
        "seriesUid": t2["seriesUid"],
        "instanceNumber": 3,
        "sopUid": "x",
        "frame": 0,
        "index": 2,
        "x": 0.4,
        "y": 0.6,
    }
    note = admin_client.post(
        "/api/v1/notes", json={"targetType": "imaging_series", "targetId": t2["id"], "text": "Frage", "anchor": anchor}
    )
    assert note.status_code == 201, note.text
    assert note.json()["personId"] == person["id"] and note.json()["anchor"]["instanceNumber"] == 3
    study_note = admin_client.post(
        "/api/v1/notes", json={"targetType": "imaging_study", "targetId": imported["id"], "text": "Gesamt"}
    )
    assert study_note.status_code == 201
    listed = admin_client.get("/api/v1/notes", params={"target_type": "imaging_series", "target_id": t2["id"]}).json()
    assert listed["total"] == 1


def test_thea_statements_are_facts_only(admin_client: TestClient, person: dict, imported: dict) -> None:
    library = admin_client.post(
        "/api/v1/thea/statements", json={"module": "imaging", "screen": "library", "personId": person["id"]}
    ).json()["statements"]
    assert len(library) == 1 and "12.03.2026" in library[0]["text"] and library[0]["sources"][0]["id"] == "Q1"
    with_entities = admin_client.post(
        "/api/v1/thea/statements",
        json={
            "module": "imaging",
            "screen": "library",
            "personId": person["id"],
            "entities": [{"type": "imaging_study", "id": imported["id"]}],
        },
    ).json()["statements"]
    assert [s["text"] for s in with_entities] == [library[0]["text"]]  # library = count, not one study

    t2 = series_by_name(imported, "T2 tra")
    for scope in ("slice", "series"):
        body = {"scope": scope, "seriesId": t2["id"], "fromIndex": 1, "text": "n"}
        assert admin_client.post(f"/api/v1/imaging/studies/{imported['id']}/comments", json=body).status_code == 201
    context = {
        "module": "imaging",
        "screen": "viewer",
        "personId": person["id"],
        "entities": [{"type": "imaging_study", "id": imported["id"]}],
        "selection": {"type": "imaging_series", "id": t2["id"]},
    }
    statements = admin_client.post("/api/v1/thea/statements", json=context).json()["statements"]
    texts = [s["text"] for s in statements]
    assert any("MR vom 12.03.2026: 3 Serien" in text for text in texts)
    assert any("kein Befund verknüpft" in text for text in texts)
    assert any("2 Kommentar(e) an Serie „T2 tra“" in text for text in texts)
    forbidden = ("auffällig", "normal", "Diagnose", "Tumor")
    assert not any(word in text for text in texts for word in forbidden)

    # linking a report document changes the statement
    document = upload(admin_client, person["id"], make_pdf(), filename="befund.pdf", kind="imaging_report")["document"]
    link = admin_client.post(
        f"/api/v1/imaging/studies/{imported['id']}/links", json={"toType": "document", "toId": document["id"]}
    )
    assert link.status_code == 201 and link.json()["available"] is True and link.json()["relation"] == "report"
    statements = admin_client.post("/api/v1/thea/statements", json=context).json()["statements"]
    report = next(s for s in statements if s["text"].startswith("Verknüpfter Befund"))
    assert report["sources"][0]["ref"]["type"] == "document"


def test_thea_family_view_and_foreign_entities_are_empty(admin_client: TestClient, imported: dict) -> None:
    from tests.helpers import create_person

    family = admin_client.post("/api/v1/thea/statements", json={"module": "imaging", "screen": "library"}).json()
    assert family["statements"] == []
    other = create_person(admin_client, "Andere Person")
    foreign = admin_client.post(
        "/api/v1/thea/statements",
        json={
            "module": "imaging",
            "screen": "viewer",
            "personId": other["id"],
            "entities": [{"type": "imaging_study", "id": imported["id"]}],
        },
    ).json()
    assert foreign["statements"] == []


def test_links_tolerate_absent_modules(admin_client: TestClient, app: FastAPI, person: dict, imported: dict) -> None:
    with app.state.db.session() as session:  # an entity type of a module that is not installed
        create_link(
            session,
            from_type="absent_module_item",
            from_id="p-unknown",
            to_type="imaging_study",
            to_id=imported["id"],
            relation="imaging_study",
            person_id=person["id"],
        )
        session.commit()
    links = admin_client.get(f"/api/v1/imaging/studies/{imported['id']}/links").json()["items"]
    assert links == [
        {
            "linkId": links[0]["linkId"],
            "relation": "imaging_study",
            "direction": "in",
            "type": "absent_module_item",
            "id": "p-unknown",
            "label": "absent_module_item",
            "url": None,
            "available": False,
        }
    ]
    context = {"module": "imaging", "screen": "viewer", "personId": person["id"],
               "entities": [{"type": "imaging_study", "id": imported["id"]}]}  # fmt: skip
    statements = admin_client.post("/api/v1/thea/statements", json=context)
    assert statements.status_code == 200
    unknown = admin_client.post(
        f"/api/v1/imaging/studies/{imported['id']}/links", json={"toType": "absent_module_item", "toId": "x"}
    )
    assert unknown.status_code == 400 and unknown.json()["detail"]["code"] == "unknown_target_type"


def test_export_search_summary(admin_client: TestClient, person: dict, imported: dict) -> None:
    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()["modules"]["imaging"]
    assert len(export["imaging_study"]) == 1
    assert len(export["imaging_series"]) == 4  # 3 image series + presentation-state series
    assert len(export["imaging_instance"]) > 0
    hits = admin_client.get("/api/v1/search", params={"q": "Schädel"}).json()["items"]
    assert any(h["type"] == "imaging_study" and h["url"] == f"/imaging/studies/{imported['id']}" for h in hits)
    series_hits = admin_client.get("/api/v1/search", params={"q": "FLAIR"}).json()["items"]
    assert any(h["type"] == "imaging_series" for h in series_hits)
    summary = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "doctor_visit"}).json()
    section = next(s for s in summary["sections"] if s["key"] == "imaging")
    assert section["items"][0]["value"] == "2026-03-12" and "3 Serien" in section["items"][0]["detail"]
    emergency = admin_client.get(f"/api/v1/summary/{person['id']}", params={"purpose": "emergency"}).json()
    assert not any(s["key"] == "imaging" for s in emergency["sections"])


def test_rename_and_delete_study_removes_files_notes_and_links(
    admin_client: TestClient, app: FastAPI, person: dict, imported: dict, settings
) -> None:
    renamed = admin_client.patch(f"/api/v1/imaging/studies/{imported['id']}", json={"title": "Kopf 2026"})
    assert renamed.status_code == 200 and renamed.json()["label"] == "Kopf 2026"
    t2 = series_by_name(imported, "T2 tra")
    admin_client.post("/api/v1/notes", json={"targetType": "imaging_series", "targetId": t2["id"], "text": "n"})
    document = upload(admin_client, person["id"], make_pdf(), filename="b.pdf")["document"]
    admin_client.post(
        f"/api/v1/imaging/studies/{imported['id']}/links", json={"toType": "document", "toId": document["id"]}
    )
    admin_client.get(t2["thumbnailUrl"])
    library = settings.data_dir / "library" / person["slug"] / "imaging"
    derived = settings.derived_dir / person["id"] / "imaging" / t2["id"]
    assert any(library.rglob("*.dcm")) and derived.is_dir()
    assert admin_client.delete(f"/api/v1/imaging/studies/{imported['id']}").status_code == 204
    assert admin_client.get(f"/api/v1/imaging/studies/{imported['id']}").status_code == 404
    assert not any(Path(library).rglob("*.dcm")) and not derived.exists()
    with app.state.db.session() as session:
        assert session.scalar(select(Note.id).where(Note.target_id == t2["id"])) is None
        assert session.scalar(select(Link.id).where(Link.from_id == imported["id"])) is None
    # the document itself stays
    assert admin_client.get(f"/api/v1/documents/{document['id']}").status_code == 200
