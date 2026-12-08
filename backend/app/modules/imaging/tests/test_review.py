"""Review data: marked slices, comments with scope, checklist + templates, viewing progress, own summary, JSON backup
(round trip, idempotent merge), person access (read vs write) and deleting a study. Synthetic study only."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.auth.models import User
from app.core.persons.models import Person
from app.core.thea.contract import TheaContext
from app.core.thea.service import resolve_context
from app.modules.imaging.models import (
    ImagingChecklistItem,
    ImagingChecklistTemplate,
    ImagingComment,
    ImagingMark,
    ImagingReview,
    ImagingSeriesProgress,
)
from app.modules.imaging.providers import ImagingThea
from app.modules.imaging.tests.conftest import ImportFn, SyntheticFixture
from app.modules.imaging.tests.util import series_by_name
from tests.helpers import create_person

API = "/api/v1/imaging"


def _comment(client: TestClient, study_id: str, **body) -> dict:
    response = client.post(f"{API}/studies/{study_id}/comments", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _review_data(client: TestClient, study: dict) -> dict:
    """One of everything: mark, comments of every scope, checklist with answers, progress, own summary."""
    t2 = series_by_name(study, "T2 tra")
    t1 = series_by_name(study, "T1 sag")
    sid = study["id"]
    assert client.post(f"{API}/studies/{sid}/marks", json={"seriesId": t2["id"], "index": 2}).status_code == 201
    comments = {
        "slice": _comment(client, sid, scope="slice", seriesId=t2["id"], fromIndex=2, text="Helle Stelle oben links",
                          level="interesting", tags=["Vergleich"], shape={"kind": "point", "x": 0.25, "y": 0.3}),
        "range": _comment(client, sid, scope="range", seriesId=t2["id"], fromIndex=1, toIndex=3,
                          text="Bereich durchsehen", tags=["vergleich", "Termin"]),
        "series": _comment(client, sid, scope="series", seriesId=t1["id"], text="Ganze Serie T1", level="flagged"),
        "study": _comment(client, sid, scope="study", text="Frage zur Untersuchung", level="question"),
    }  # fmt: skip
    templates = client.get(f"{API}/checklist-templates", params={"person_id": study["personId"]}).json()["items"]
    default = templates[0]
    assert default["builtin"] is True and default["id"] == "default" and len(default["questions"]) == 8
    questions = [{"question": q["question"], "hint": q["hint"]} for q in default["questions"][:3]]
    checklist = client.put(f"{API}/studies/{sid}/checklist", json={"items": questions}).json()["items"]
    answered = client.patch(
        f"{API}/checklist-items/{checklist[0]['id']}", json={"answer": "yes", "note": "Antwort notiert"}
    )
    assert answered.status_code == 200 and answered.json()["answeredAt"]
    progress = client.post(f"{API}/series/{t1['id']}/progress", json={"indices": [0, 1, 2, 3]})
    assert progress.status_code == 200 and progress.json()["status"] == "complete"
    client.post(f"{API}/series/{t2['id']}/progress", json={"indices": [2, 3]})
    summary = client.put(f"{API}/studies/{sid}/review/summary", json={"summary": "  Eigene Worte zur Untersuchung  "})
    assert summary.status_code == 200 and summary.json()["summary"] == "Eigene Worte zur Untersuchung"
    return {"comments": comments, "checklist": checklist, "t1": t1, "t2": t2}


def test_marks_toggle_list_and_validation(admin_client: TestClient, imported: dict) -> None:
    sid = imported["id"]
    t2 = series_by_name(imported, "T2 tra")
    first = admin_client.post(f"{API}/studies/{sid}/marks", json={"seriesId": t2["id"], "index": 4, "sopUid": "1.2.3"})
    assert first.status_code == 201, first.text
    again = admin_client.post(f"{API}/studies/{sid}/marks", json={"seriesId": t2["id"], "index": 4})
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]  # idempotent
    _comment(admin_client, sid, scope="slice", seriesId=t2["id"], fromIndex=4, text="Erste Zeile\nzweite Zeile")
    [mark] = admin_client.get(f"{API}/studies/{sid}/marks").json()["items"]
    assert mark["index"] == 4 and mark["seriesLabel"] == "T2 tra" and mark["frameCount"] == 8
    assert mark["commentCount"] == 1 and mark["commentPreview"] == "Erste Zeile"
    bad = admin_client.post(f"{API}/studies/{sid}/marks", json={"seriesId": t2["id"], "index": 8})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "mark_index_out_of_range"
    foreign = admin_client.post(f"{API}/studies/{sid}/marks", json={"seriesId": "x" * 32, "index": 0})
    assert foreign.json()["detail"]["code"] == "mark_series_not_in_study"
    assert admin_client.delete(f"{API}/marks/{mark['id']}").status_code == 204
    assert admin_client.delete(f"{API}/marks/{mark['id']}").status_code == 404
    assert admin_client.get(f"{API}/studies/{sid}/marks").json()["total"] == 0


def test_comment_scopes_filters_and_validation(admin_client: TestClient, imported: dict, person: dict) -> None:
    sid = imported["id"]
    t2 = series_by_name(imported, "T2 tra")
    t1 = series_by_name(imported, "T1 sag")
    rect = {"kind": "rect", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}
    tags = ["Frage", "frage", "Termin"]
    slice_ = _comment(
        admin_client,
        sid,
        scope="slice",
        seriesId=t2["id"],
        fromIndex=2,
        toIndex=6,
        text="  Einzelbild ",
        tags=tags,
        shape=rect,
    )
    assert slice_["toIndex"] == 2 and slice_["text"] == "Einzelbild"  # slice scope ignores toIndex
    assert slice_["tags"] == ["Frage", "Termin"] and slice_["shape"]["kind"] == "rect"
    range_ = _comment(admin_client, sid, scope="range", seriesId=t2["id"], fromIndex=5, toIndex=3, text="Bereich")
    assert (range_["fromIndex"], range_["toIndex"]) == (3, 5)  # normalised order
    series = _comment(admin_client, sid, scope="series", seriesId=t1["id"], fromIndex=1, text="Serie",
                      shape={"kind": "point", "x": 0.5, "y": 0.5})  # fmt: skip
    assert series["fromIndex"] is None and series["shape"] is None
    whole = _comment(admin_client, sid, scope="study", seriesId=t1["id"], text="Untersuchung", level="question")
    assert whole["seriesId"] is None and whole["seriesLabel"] is None

    def here(series_id: str, index: int) -> list[str]:
        items = admin_client.get(f"{API}/studies/{sid}/comments", params={"series_id": series_id, "index": index})
        return sorted(c["text"] for c in items.json()["items"])

    assert here(t2["id"], 2) == ["Einzelbild", "Untersuchung"]
    assert here(t2["id"], 4) == ["Bereich", "Untersuchung"]
    assert here(t1["id"], 0) == ["Serie", "Untersuchung"]
    listing = admin_client.get(f"{API}/studies/{sid}/comments").json()
    assert listing["total"] == 4
    by_level = admin_client.get(f"{API}/studies/{sid}/comments", params={"level": "question"}).json()["items"]
    assert [c["text"] for c in by_level] == ["Untersuchung"]
    by_tag = admin_client.get(f"{API}/studies/{sid}/comments", params={"tag": "termin"}).json()["items"]
    assert [c["text"] for c in by_tag] == ["Einzelbild"]

    errors = [
        ({"scope": "slice", "text": "x"}, "comment_series_required"),
        ({"scope": "slice", "seriesId": t2["id"], "text": "x"}, "comment_index_required"),
        ({"scope": "slice", "seriesId": t2["id"], "fromIndex": 8, "text": "x"}, "comment_index_out_of_range"),
        ({"scope": "series", "seriesId": "f" * 32, "text": "x"}, "comment_series_not_in_study"),
    ]
    for body, code in errors:
        response = admin_client.post(f"{API}/studies/{sid}/comments", json=body)
        assert response.status_code == 400 and response.json()["detail"]["code"] == code, body
    outside = {"scope": "slice", "seriesId": t2["id"], "fromIndex": 1, "shape": {"kind": "rect", "x": 0.8, "y": 0,
               "w": 0.5, "h": 0.1}}  # fmt: skip
    assert admin_client.post(f"{API}/studies/{sid}/comments", json=outside).status_code == 422
    assert admin_client.post(f"{API}/studies/{sid}/comments", json={"scope": "x"}).status_code == 422

    # change scope: slice -> whole series drops the anchor; level/tags/text update
    patched = admin_client.patch(
        f"{API}/comments/{slice_['id']}", json={"scope": "series", "level": "flagged", "tags": ["neu"], "text": "Neu"}
    )
    assert patched.status_code == 200, patched.text
    assert (
        patched.json()["scope"] == "series" and patched.json()["fromIndex"] is None and patched.json()["shape"] is None
    )
    assert patched.json()["level"] == "flagged" and patched.json()["tags"] == ["neu"]
    widened = admin_client.patch(f"{API}/comments/{range_['id']}", json={"toIndex": 7})
    assert (widened.json()["fromIndex"], widened.json()["toIndex"]) == (3, 7)
    assert admin_client.patch(f"{API}/comments/{range_['id']}", json={"toIndex": 9}).status_code == 400
    assert admin_client.get(f"{API}/comments/{whole['id']}").json()["text"] == "Untersuchung"
    assert admin_client.delete(f"{API}/comments/{whole['id']}").status_code == 204
    assert admin_client.get(f"{API}/comments/{whole['id']}").status_code == 404

    tags = admin_client.get(f"{API}/comment-tags", params={"person_id": person["id"]}).json()
    assert [t["tag"] for t in tags] == ["neu"]


def test_checklist_builder_answers_and_templates(admin_client: TestClient, imported: dict, person: dict) -> None:
    sid = imported["id"]
    assert admin_client.get(f"{API}/studies/{sid}/checklist").json() == {"items": [], "total": 0}
    put = admin_client.put(
        f"{API}/studies/{sid}/checklist",
        json={"items": [{"question": " Erste Frage "}, {"question": "Zweite Frage", "hint": "Hinweis"}]},
    )
    first, second = put.json()["items"]
    assert first["question"] == "Erste Frage" and first["answer"] == "open" and second["hint"] == "Hinweis"
    admin_client.patch(f"{API}/checklist-items/{second['id']}", json={"answer": "unclear", "note": "Antwort"})
    # reorder, drop the first, add a new one: the kept question keeps its answer
    put = admin_client.put(
        f"{API}/studies/{sid}/checklist",
        json={"items": [{"question": "Neue Frage"}, {"id": second["id"], "question": "Zweite Frage (neu)"}]},
    )
    items = put.json()["items"]
    assert [i["question"] for i in items] == ["Neue Frage", "Zweite Frage (neu)"]
    assert items[1]["id"] == second["id"] and items[1]["answer"] == "unclear" and items[1]["note"] == "Antwort"
    assert [i["position"] for i in items] == [0, 1]
    reopened = admin_client.patch(f"{API}/checklist-items/{second['id']}", json={"answer": "open"})
    assert reopened.json()["answeredAt"] is None and reopened.json()["note"] == "Antwort"
    assert admin_client.patch(f"{API}/checklist-items/{second['id']}", json={"answer": "maybe"}).status_code == 422
    assert admin_client.put(f"{API}/studies/{sid}/checklist", json={"items": [{"question": ""}]}).status_code == 422

    # templates: built-in default first, then saved ones; import = create from JSON
    created = admin_client.post(
        f"{API}/checklist-templates",
        json={"personId": person["id"], "name": "Meine Vorlage", "questions": [{"question": "Q1"}, {"question": "Q2"}]},
    )
    assert created.status_code == 201 and created.json()["builtin"] is False
    template_id = created.json()["id"]
    listed = admin_client.get(f"{API}/checklist-templates", params={"person_id": person["id"]}).json()["items"]
    assert [t["name"] for t in listed] == ["Durchsicht vorbereiten", "Meine Vorlage"]
    assert not any(word in str(listed[0]) for word in ("Tumor", "Entzündung", "auffällig", "normal"))
    renamed = admin_client.patch(
        f"{API}/checklist-templates/{template_id}", json={"name": "Umbenannt", "questions": [{"question": "Nur eine"}]}
    )
    assert renamed.json()["name"] == "Umbenannt" and [q["question"] for q in renamed.json()["questions"]] == [
        "Nur eine"
    ]
    empty = admin_client.post(
        f"{API}/checklist-templates", json={"personId": person["id"], "name": "Leer", "questions": []}
    )
    assert empty.status_code == 422
    assert admin_client.delete(f"{API}/checklist-templates/{template_id}").status_code == 204
    assert admin_client.delete(f"{API}/checklist-templates/default").status_code == 404


def test_progress_is_tracked_and_summarised(admin_client: TestClient, imported: dict) -> None:
    sid = imported["id"]
    t2 = series_by_name(imported, "T2 tra")
    t1 = series_by_name(imported, "T1 sag")
    start = admin_client.get(f"{API}/studies/{sid}/progress").json()
    assert start["seriesTotal"] == 3 and start["seriesViewed"] == 0 and start["framesTotal"] == 16
    assert {s["status"] for s in start["series"]} == {"unseen"}
    viewed = admin_client.post(f"{API}/series/{t2['id']}/progress", json={"indices": [3, 4, 4, 99], "ranges": [[6, 5]]})
    assert viewed.status_code == 200, viewed.text
    assert (
        viewed.json()["viewed"] == [[3, 6]]
        and viewed.json()["viewedCount"] == 4
        and viewed.json()["status"] == "viewed"
    )
    again = admin_client.post(f"{API}/series/{t2['id']}/progress", json={"indices": [4]}).json()
    assert again["viewedCount"] == 4  # idempotent union
    done = admin_client.post(f"{API}/series/{t1['id']}/progress", json={"ranges": [[0, 3]]}).json()
    assert done["status"] == "complete" and done["completedAt"]
    summary = admin_client.get(f"{API}/studies/{sid}/progress").json()
    assert (summary["seriesViewed"], summary["seriesComplete"], summary["framesViewed"]) == (2, 1, 8)
    by_id = {s["seriesId"]: s["status"] for s in summary["series"]}
    assert by_id[t2["id"]] == "viewed" and by_id[t1["id"]] == "complete"
    assert admin_client.delete(f"{API}/studies/{sid}/progress").status_code == 204
    assert admin_client.get(f"{API}/studies/{sid}/progress").json()["seriesViewed"] == 0


def test_summary_and_last_backup(admin_client: TestClient, imported: dict) -> None:
    sid = imported["id"]
    empty = admin_client.get(f"{API}/studies/{sid}/review").json()
    assert empty["summary"] == "" and empty["exportedAt"] is None and empty["changedSinceExport"] is False
    _review_data(admin_client, imported)
    review = admin_client.get(f"{API}/studies/{sid}/review").json()
    assert review["changedSinceExport"] is True and review["markCount"] == 1 and review["commentCount"] == 4
    assert (review["checklistTotal"], review["checklistOpen"]) == (3, 2)
    bundle = admin_client.post(f"{API}/studies/{sid}/review/export")
    assert bundle.status_code == 200
    review = admin_client.get(f"{API}/studies/{sid}/review").json()
    assert review["exportedAt"] is not None and review["changedSinceExport"] is False
    admin_client.put(f"{API}/studies/{sid}/review/summary", json={"summary": "Geändert"})
    assert admin_client.get(f"{API}/studies/{sid}/review").json()["changedSinceExport"] is True


def test_export_import_round_trip_is_idempotent(
    admin_client: TestClient, imported: dict, synthetic: SyntheticFixture, import_zip: ImportFn
) -> None:
    sid = imported["id"]
    created = _review_data(admin_client, imported)
    bundle = admin_client.post(f"{API}/studies/{sid}/review/export").json()
    assert bundle["format"] == "gesundheitsakte.imaging-review" and bundle["version"] == 1
    assert bundle["study"]["studyUid"] == imported["studyUid"]
    assert len(bundle["marks"]) == 1 and len(bundle["comments"]) == 4 and len(bundle["checklist"]) == 3
    assert {c["seriesUid"] for c in bundle["comments"]} == {
        created["t2"]["seriesUid"],
        created["t1"]["seriesUid"],
        None,
    }
    assert bundle["summary"]["text"] == "Eigene Worte zur Untersuchung"
    assert {p["seriesUid"] for p in bundle["progress"]} == {created["t1"]["seriesUid"], created["t2"]["seriesUid"]}

    # importing into the same study changes nothing
    same = admin_client.post(f"{API}/studies/{sid}/review/import", json=bundle)
    assert same.status_code == 200, same.text
    result = same.json()
    for key in ("marks", "comments", "checklist", "progress", "summary"):
        assert result[key]["added"] == 0 and result[key]["updated"] == 0, key
    assert result["comments"]["unchanged"] == 4 and result["skipped"] == 0
    assert result["review"]["importedAt"] is not None

    # the same study imported for another person: the backup restores everything, twice is harmless
    other = create_person(admin_client, "Zweite Person")
    import_zip(admin_client, other["id"], synthetic.zip_bytes)
    copy_id = admin_client.get(f"{API}/studies", params={"person_id": other["id"]}).json()["items"][0]["id"]
    first = admin_client.post(f"{API}/studies/{copy_id}/review/import", json=bundle).json()
    assert first["marks"]["added"] == 1 and first["comments"]["added"] == 4 and first["checklist"]["added"] == 3
    assert first["progress"]["added"] == 2 and first["summary"]["added"] == 1
    second = admin_client.post(f"{API}/studies/{copy_id}/review/import", json=bundle).json()
    assert second["comments"] == {"added": 0, "updated": 0, "unchanged": 4}
    assert second["marks"]["unchanged"] == 1 and second["checklist"]["unchanged"] == 3
    restored = admin_client.post(f"{API}/studies/{copy_id}/review/export").json()

    def strip(data: dict) -> dict:
        drop = {"exportedAt"}
        comments = sorted((c | {"id": ""} for c in data["comments"]), key=lambda c: c["text"])
        checklist = sorted((c | {"id": ""} for c in data["checklist"]), key=lambda c: c["position"])
        return {k: v for k, v in data.items() if k not in drop} | {"comments": comments, "checklist": checklist}

    assert strip(restored) == strip(bundle)
    copy_comments = admin_client.get(f"{API}/studies/{copy_id}/comments").json()["items"]
    assert {c["personId"] for c in copy_comments} == {other["id"]}
    assert not {c["id"] for c in copy_comments} & {c["id"] for c in bundle["comments"]}  # ids stay per study

    # newer edits in the backup win, older ones do not overwrite
    edited = {
        **bundle,
        "comments": [{**bundle["comments"][0], "text": "Neuer Text", "updatedAt": "2099-01-01T00:00:00Z"}],
    }
    updated = admin_client.post(f"{API}/studies/{sid}/review/import", json=edited).json()
    assert updated["comments"]["updated"] == 1
    stale = {**bundle, "comments": [{**bundle["comments"][0], "text": "Alt", "updatedAt": "2000-01-01T00:00:00Z"}]}
    assert admin_client.post(f"{API}/studies/{sid}/review/import", json=stale).json()["comments"]["unchanged"] == 1
    texts = {c["text"] for c in admin_client.get(f"{API}/studies/{sid}/comments").json()["items"]}
    assert "Neuer Text" in texts and "Alt" not in texts

    mismatch = admin_client.post(
        f"{API}/studies/{sid}/review/import", json={**bundle, "study": {**bundle["study"], "studyUid": "2.25.9"}}
    )
    assert mismatch.status_code == 400 and mismatch.json()["detail"]["code"] == "review_study_mismatch"
    unknown = {**bundle, "marks": [{"seriesUid": "2.25.404", "index": 0}], "comments": [], "progress": []}
    assert admin_client.post(f"{API}/studies/{sid}/review/import", json=unknown).json()["skipped"] == 1
    wrong_format = admin_client.post(f"{API}/studies/{sid}/review/import", json={**bundle, "format": "other"})
    assert wrong_format.status_code == 422


def _review_routes(person_id: str, study: dict, ids: dict) -> tuple[list, list]:
    sid = study["id"]
    t2 = series_by_name(study, "T2 tra")
    template = {"personId": person_id, "name": "x", "questions": [{"question": "q"}]}
    reads = [
        ("GET", f"{API}/studies/{sid}/review", {}),
        ("GET", f"{API}/studies/{sid}/marks", {}),
        ("GET", f"{API}/studies/{sid}/comments", {}),
        ("GET", f"{API}/comments/{ids['comment']}", {}),
        ("GET", f"{API}/comment-tags?person_id={person_id}", {}),
        ("GET", f"{API}/studies/{sid}/checklist", {}),
        ("GET", f"{API}/checklist-templates?person_id={person_id}", {}),
        ("GET", f"{API}/studies/{sid}/progress", {}),
        ("POST", f"{API}/studies/{sid}/review/export", {}),
    ]
    writes = [
        ("PUT", f"{API}/studies/{sid}/review/summary", {"json": {"summary": "x"}}),
        ("POST", f"{API}/studies/{sid}/review/import", {"json": ids["bundle"]}),
        ("POST", f"{API}/studies/{sid}/marks", {"json": {"seriesId": t2["id"], "index": 0}}),
        ("DELETE", f"{API}/marks/{ids['mark']}", {}),
        ("POST", f"{API}/studies/{sid}/comments", {"json": {"scope": "study", "text": "x"}}),
        ("PATCH", f"{API}/comments/{ids['comment']}", {"json": {"text": "x"}}),
        ("DELETE", f"{API}/comments/{ids['comment']}", {}),
        ("PATCH", f"{API}/checklist-items/{ids['item']}", {"json": {"answer": "no"}}),
        ("PUT", f"{API}/studies/{sid}/checklist", {"json": {"items": []}}),
        ("POST", f"{API}/checklist-templates", {"json": template}),
        ("PATCH", f"{API}/checklist-templates/{ids['template']}", {"json": {"name": "y"}}),
        ("DELETE", f"{API}/checklist-templates/{ids['template']}", {}),
        ("POST", f"{API}/series/{t2['id']}/progress", {"json": {"indices": [0]}}),
        ("DELETE", f"{API}/studies/{sid}/progress", {}),
    ]  # fmt: skip
    return reads, writes


def test_access_read_versus_write(
    admin_client: TestClient, member_client: TestClient, person: dict, imported: dict, grant
) -> None:
    created = _review_data(admin_client, imported)
    sid = imported["id"]
    template = admin_client.post(
        f"{API}/checklist-templates", json={"personId": person["id"], "name": "T", "questions": [{"question": "q"}]}
    ).json()
    ids = {
        "comment": created["comments"]["slice"]["id"],
        "item": created["checklist"][0]["id"],
        "template": template["id"],
        "mark": admin_client.get(f"{API}/studies/{sid}/marks").json()["items"][0]["id"],
        "bundle": admin_client.post(f"{API}/studies/{sid}/review/export").json(),
    }
    exported_at = admin_client.get(f"{API}/studies/{sid}/review").json()["exportedAt"]
    reads, writes = _review_routes(person["id"], imported, ids)
    for method, url, kwargs in reads + writes:
        response = member_client.request(method, url, **kwargs)
        assert response.status_code == 403, (method, url, response.status_code)
        assert response.json()["detail"]["code"] == "person_access_denied"
    grant(person["id"], "read")
    for method, url, kwargs in reads:
        assert member_client.request(method, url, **kwargs).status_code == 200, (method, url)
    for method, url, kwargs in writes:
        assert member_client.request(method, url, **kwargs).status_code == 403, (method, url)
    # a read-only backup does not count as "zuletzt gesichert"
    assert admin_client.get(f"{API}/studies/{sid}/review").json()["exportedAt"] == exported_at
    grant(person["id"], "write")
    for method, url, kwargs in writes:
        assert member_client.request(method, url, **kwargs).status_code in (200, 201, 204), (method, url)


def test_deleting_the_study_deletes_its_review_data(
    admin_client: TestClient, app: FastAPI, imported: dict, person
) -> None:
    _review_data(admin_client, imported)
    admin_client.post(
        f"{API}/checklist-templates",
        json={"personId": person["id"], "name": "Bleibt", "questions": [{"question": "q"}]},
    )
    models = (ImagingMark, ImagingComment, ImagingChecklistItem, ImagingSeriesProgress, ImagingReview)
    with app.state.db.session() as session:
        assert all(session.scalar(select(func.count()).select_from(m)) for m in models)
    assert admin_client.delete(f"{API}/studies/{imported['id']}").status_code == 204
    with app.state.db.session() as session:
        for model in models:
            assert session.scalar(select(func.count()).select_from(model)) == 0, model.__tablename__
        assert session.scalar(select(func.count()).select_from(ImagingChecklistTemplate)) == 1  # person-owned


def test_review_in_search_export_and_thea(admin_client: TestClient, app: FastAPI, person: dict, imported: dict) -> None:
    created = _review_data(admin_client, imported)
    hits = admin_client.get("/api/v1/search", params={"q": "Helle Stelle"}).json()["items"]
    comment_hit = next(h for h in hits if h["type"] == "imaging_comment")
    comment = created["comments"]["slice"]
    assert comment_hit["url"] == (
        f"/imaging/studies/{imported['id']}?comment={comment['id']}&series={created['t2']['id']}&index=2"
    )
    assert any(
        h["url"].endswith("?tab=checklist")
        for h in admin_client.get("/api/v1/search", params={"q": "Antwort notiert"}).json()["items"]
    )
    assert any(
        h["url"].endswith("?tab=report")
        for h in admin_client.get("/api/v1/search", params={"q": "Eigene Worte"}).json()["items"]
    )

    export = admin_client.get("/api/v1/export", params={"person_id": person["id"]}).json()["modules"]["imaging"]
    for table in (
        "imaging_mark",
        "imaging_comment",
        "imaging_checklist_item",
        "imaging_series_progress",
        "imaging_review",
    ):
        assert export[table], table
    assert {c["text"] for c in export["imaging_comment"]} >= {"Helle Stelle oben links", "Frage zur Untersuchung"}

    context = {
        "module": "imaging",
        "screen": "viewer",
        "personId": person["id"],
        "entities": [{"type": "imaging_study", "id": imported["id"]}],
        "selection": {"type": "imaging_series", "id": created["t2"]["id"]},
    }
    statements = admin_client.post("/api/v1/thea/statements", json=context).json()["statements"]
    texts = [s["text"] for s in statements]
    assert "2 Kommentar(e) an Serie „T2 tra“." in texts
    assert "1 Kommentar(e) zur ganzen Untersuchung." in texts
    assert "1 Frage(n) an den Arzt in deinen Kommentaren notiert." in texts
    assert any(t.startswith("Durchsicht: 2 von 3 Serien angesehen, 1 davon vollständig") for t in texts)
    assert "Checkliste: 2 von 3 Fragen noch offen." in texts
    assert not any("Helle Stelle" in t for t in texts)  # statements count, they never quote the user's text
    question = next(s for s in statements if s["kind"] == "arztfrage")
    assert question["sources"][0]["ref"]["type"] == "imaging_comment"
    assert question["sources"][0]["ref"]["url"].startswith(f"/imaging/studies/{imported['id']}?comment=")

    with app.state.db.session() as session:
        user = session.scalars(select(User)).one()
        resolved = resolve_context(session, user, TheaContext.model_validate(context), app.state.registry)
        facts = ImagingThea().facts(resolved, session)
        assert session.get(Person, person["id"]) is not None
    by_label = {f.label: f.value for f in facts}
    assert by_label["Eigene Zusammenfassung"] == "Eigene Worte zur Untersuchung"
    assert by_label["Eigener Kommentar (Serie „T2 tra“ · Schicht 3, Stufe „Interessant“)"] == "Helle Stelle oben links"
    assert by_label["Eigener Kommentar (ganze Untersuchung, Stufe „Frage an Arzt“)"] == "Frage zur Untersuchung"
    assert any(
        label.startswith("Checkliste: ") and value == "ja – Antwort notiert" for label, value in by_label.items()
    )
    comment_fact = next(f for f in facts if f.value == "Helle Stelle oben links")
    assert comment_fact.source.ref.type == "imaging_comment"
