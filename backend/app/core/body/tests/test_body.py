from fastapi.testclient import TestClient

from tests.helpers import create_person, make_pdf, make_png, upload

BODY = "/api/v1/body"


def _condition(client: TestClient, person_id: str, code: str, document_id: str | None = None) -> str:
    response = client.post(
        "/api/v1/conditions",
        json={
            "personId": person_id,
            "displayText": "Synthetische Diagnose",
            "icd10Code": code,
            "recordedOn": "2026-03-12",
            "sourceDocumentId": document_id,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_linked_report_uses_live_assignments_and_manual_override(admin_client: TestClient, person: dict) -> None:
    person_id = person["id"]
    doc = upload(admin_client, person_id, make_pdf([["HNO Synthetik"]]), kind="examination_report")["document"]
    condition_id = _condition(admin_client, person_id, "H65.0 G L", doc["id"])
    doc_ref = {"ref_type": "document", "ref_id": doc["id"]}

    def timeline_ids(**filters: str) -> set[str]:
        response = admin_client.get("/api/v1/timeline", params={"person_id": person_id, **filters})
        assert response.status_code == 200, response.text
        return {event["ref"]["id"] for event in response.json()["items"]}

    automatic = {"area": "ear", "side": "left", "system": "sensory"}
    assert admin_client.get(f"{BODY}/assignments", params=doc_ref).json() == {
        "assignments": [automatic],
        "origin": "derived",
        "canWrite": True,
    }
    assert timeline_ids(body_area="head_neck", body_side="left") == {condition_id, doc["id"]}
    assert timeline_ids(body_area="ear", modules="documents") == {doc["id"]}

    response = admin_client.put(
        f"{BODY}/assignments",
        json={"refType": "document", "refId": doc["id"], "assignments": [{"area": "ear", "side": "right"}]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"assignments": [{**automatic, "side": "right"}], "origin": "manual", "canWrite": True}
    assert timeline_ids(body_area="ear", body_side="left") == {condition_id}
    assert timeline_ids(body_area="ear", body_side="right") == {doc["id"]}

    response = admin_client.put(f"{BODY}/assignments", json={**doc_ref, "assignments": []})
    assert response.json()["origin"] == "manual"
    assert timeline_ids(body_area="unassigned") == {doc["id"]}
    response = admin_client.delete(f"{BODY}/assignments", params=doc_ref)
    assert response.json()["assignments"] == [automatic]
    assert response.json()["origin"] == "derived"

    overview = admin_client.get(f"{BODY}/overview", params={"person_id": person_id}).json()
    assert overview["total"] == 2 and overview["unassigned"] == 0
    head = next(region for region in overview["regions"] if region["id"] == "head_neck")
    assert head["count"] == 2
    assert next(area for area in head["areas"] if area["id"] == "ear")["count"] == 2

    # Only records that normally have a body area are left to assign: a letter is, a lab report is not.
    letter = upload(admin_client, person_id, make_pdf([["Brief"]]), "brief.pdf", kind="letter")["document"]
    upload(admin_client, person_id, make_pdf([["Labor"]]), "labor.pdf", kind="lab_report")
    overview = admin_client.get(f"{BODY}/overview", params={"person_id": person_id}).json()
    assert overview["total"] == 4 and overview["unassigned"] == 1
    assert timeline_ids(body_area="unassigned") == {letter["id"]}


def test_a_document_no_record_points_to_is_placed_by_its_name(admin_client: TestClient, person: dict) -> None:
    person_id = person["id"]
    photo = upload(admin_client, person_id, make_png(), "IMG_0001.png", kind="other", title="Ohrentest")["document"]
    by_file = upload(admin_client, person_id, make_pdf([["Synthetik"]]), "MRT_Knie_links.pdf", kind="letter")
    invoice = upload(admin_client, person_id, make_pdf([["Synthetik"]]), "r.pdf", kind="invoice", title="Zahnarzt")

    def placed(document: dict) -> dict:
        params = {"ref_type": "document", "ref_id": document["id"]}
        return admin_client.get(f"{BODY}/assignments", params=params).json()

    assert placed(photo) == {
        "assignments": [{"area": "ear", "side": None, "system": "sensory"}],
        "origin": "derived",
        "canWrite": True,
    }
    assert placed(by_file["document"])["assignments"] == [{"area": "knee", "side": "left", "system": "musculoskeletal"}]
    assert placed(invoice["document"])["assignments"] == []  # an invoice never describes a body part
    ear = admin_client.get(f"{BODY}/refs", params={"person_id": person_id, "ref_type": "document", "body_area": "ent"})
    assert ear.json()["ids"] == [photo["id"]]

    # A record that points to the document wins over its name.
    _condition(admin_client, person_id, "H65.0 G L", photo["id"])
    assert placed(photo)["assignments"] == [{"area": "ear", "side": "left", "system": "sensory"}]


def test_procedure_title_and_imaging_description_fill_missing_region(admin_client: TestClient, person: dict) -> None:
    def procedure(title: str, body_region: str | None = None) -> dict:
        body = {"personId": person["id"], "title": title, "bodyRegion": body_region, "performedOn": "2026-03-12"}
        response = admin_client.post("/api/v1/procedures", json=body)
        assert response.status_code == 201, response.text
        ref = {"ref_type": "procedure", "ref_id": response.json()["id"]}
        return admin_client.get(f"{BODY}/assignments", params=ref).json()

    by_title = procedure("Tonaudiogramm bds.")
    assert by_title["assignments"] == [{"area": "ear", "side": "bilateral", "system": "sensory"}]
    assert by_title["origin"] == "derived"
    # an explicit region field wins over the title
    assert procedure("MRT Schädel", "Knie rechts")["assignments"] == [
        {"area": "knee", "side": "right", "system": "musculoskeletal"}
    ]
    assert procedure("Kontrolltermin")["assignments"] == []


def test_system_only_assignments_and_access(admin_client: TestClient, member_client: TestClient, person: dict, grant):
    person_id = person["id"]
    condition_id = _condition(admin_client, person_id, "I10")
    ref = {"ref_type": "condition", "ref_id": condition_id}
    assert member_client.get(f"{BODY}/overview", params={"person_id": person_id}).status_code == 403
    assert member_client.get(f"{BODY}/assignments", params=ref).status_code == 403

    grant(person_id, "read")
    assert member_client.get(f"{BODY}/assignments", params=ref).json() == {
        "assignments": [{"area": None, "side": None, "system": "cardiovascular"}],
        "origin": "derived",
        "canWrite": False,
    }
    assert member_client.put(f"{BODY}/assignments", json={**ref, "assignments": []}).status_code == 403
    assert member_client.delete(f"{BODY}/assignments", params=ref).status_code == 403
    other = create_person(admin_client, "Synthetische zweite Person")
    assert member_client.get(f"{BODY}/overview", params={"person_id": other["id"]}).status_code == 403
    overview = member_client.get(f"{BODY}/overview", params={"person_id": person_id}).json()
    assert overview["unassigned"] == 0
    assert next(system for system in overview["systems"] if system["id"] == "cardiovascular")["count"] == 1
    assert next(region for region in overview["regions"] if region["id"] == "chest")["count"] == 0

    grant(person_id, "write")
    invalid = member_client.put(f"{BODY}/assignments", json={**ref, "assignments": [{"area": "heart", "side": "left"}]})
    assert invalid.status_code == 400
    response = member_client.put(f"{BODY}/assignments", json={**ref, "assignments": [{"area": "heart"}]})
    assert response.status_code == 200, response.text

    def exported_overrides() -> list:
        export = admin_client.get("/api/v1/export", params={"person_id": person_id}).json()
        return export["modules"]["body"]["body_override"]

    assert exported_overrides()[0]["ref_id"] == condition_id
    assert admin_client.delete(f"/api/v1/conditions/{condition_id}").status_code == 204
    assert admin_client.get(f"{BODY}/assignments", params=ref).status_code == 404
    assert exported_overrides() == []


def test_episodes_use_title_then_symptoms_and_are_never_left_to_assign(admin_client: TestClient, person: dict) -> None:
    person_id = person["id"]

    def episode(title: str, *symptoms: str) -> list[dict]:
        body = {"personId": person_id, "title": title, "startedAt": "2026-02-01T08:00:00Z"}
        response = admin_client.post("/api/v1/episodes", json=body)
        assert response.status_code == 201, response.text
        episode_id = response.json()["id"]
        for symptom in symptoms:
            entry = {"personId": person_id, "episodeId": episode_id, "at": "2026-02-01T09:00:00Z", "symptom": symptom}
            assert admin_client.post("/api/v1/episodes/symptoms", json=entry).status_code == 201
        ref = {"ref_type": "episode", "ref_id": episode_id}
        return admin_client.get(f"{BODY}/assignments", params=ref).json()["assignments"]

    assert episode("Erkältung") == [{"area": None, "side": None, "system": "respiratory"}]
    assert episode("Krank", "cough", "earache", "fever") == [
        {"area": None, "side": None, "system": "respiratory"},
        {"area": "ear", "side": None, "system": "sensory"},
    ]
    assert episode("Fieber", "fever") == []

    overview = admin_client.get(f"{BODY}/overview", params={"person_id": person_id}).json()
    assert overview["unassigned"] == 0
    assert next(system for system in overview["systems"] if system["id"] == "respiratory")["count"] == 2


def test_overview_counts_each_side_of_paired_areas(admin_client: TestClient, person: dict) -> None:
    person_id = person["id"]
    _condition(admin_client, person_id, "M17.1 L")  # knee, left
    _condition(admin_client, person_id, "M17.9")  # knee, no side recorded: shown under both sides
    _condition(admin_client, person_id, "S52.5 R")  # arms & hands (whole region), right
    _condition(admin_client, person_id, "I10")  # system only

    overview = admin_client.get(f"{BODY}/overview", params={"person_id": person_id}).json()
    areas = {area["id"]: area for region in overview["regions"] for area in region["areas"]}
    assert (areas["knee"]["count"], areas["knee"]["left"], areas["knee"]["right"]) == (2, 2, 1)
    assert (areas["lower_limb"]["left"], areas["lower_limb"]["right"]) == (2, 1)
    assert (areas["upper_limb"]["left"], areas["upper_limb"]["right"]) == (0, 1)
    assert (areas["heart"]["left"], areas["heart"]["right"]) == (None, None)
    # "direct" leaves out what is recorded for an area inside the region
    assert (areas["lower_limb"]["direct"], areas["lower_limb"]["directLeft"]) == (0, 0)
    upper = areas["upper_limb"]
    assert (upper["count"], upper["direct"], upper["directLeft"], upper["directRight"]) == (1, 1, 0, 1)
    assert (areas["knee"]["direct"], areas["knee"]["directLeft"], areas["knee"]["directRight"]) == (2, 2, 1)


def test_area_group_ent_combines_ear_nose_and_throat(admin_client: TestClient, person: dict) -> None:
    person_id = person["id"]
    ear = _condition(admin_client, person_id, "H65.1 L G")
    nose = _condition(admin_client, person_id, "J32.0")
    _condition(admin_client, person_id, "H52.1")  # eye: same region, not part of the group

    overview = admin_client.get(f"{BODY}/overview", params={"person_id": person_id}).json()
    head = next(region for region in overview["regions"] if region["id"] == "head_neck")
    assert head["groups"] == [
        {
            "id": "ent",
            "label": "HNO: Hals, Nase, Ohren",
            "count": 2,
            "measurements": 0,
            "members": ["ear", "nose_sinuses", "throat_larynx"],
        }
    ]

    def timeline_ids(**filters: str) -> set[str]:
        response = admin_client.get("/api/v1/timeline", params={"person_id": person_id, **filters})
        assert response.status_code == 200, response.text
        return {event["ref"]["id"] for event in response.json()["items"]}

    assert timeline_ids(body_area="ent") == {ear, nose}
    assert timeline_ids(body_area="ent", body_side="right") == {nose}  # the ear entry is recorded for the left
    assert admin_client.get("/api/v1/timeline", params={"person_id": person_id, "body_area": "nope"}).status_code == 400
    # several IDs: any of them
    assert timeline_ids(body_area="eye,nose_sinuses") == timeline_ids(body_area="eye") | {nose}
    assert len(timeline_ids(body_area="eye,nose_sinuses")) == 2
    assert (
        admin_client.get("/api/v1/timeline", params={"person_id": person_id, "body_area": "eye,nope"}).status_code
        == 400
    )


def test_module_lists_can_ask_for_their_records_at_a_body_part(
    admin_client: TestClient, member_client: TestClient, person: dict
) -> None:
    person_id = person["id"]
    knee_left = _condition(admin_client, person_id, "M17.1 L")
    knee_any = _condition(admin_client, person_id, "M23.2")
    _condition(admin_client, person_id, "H65.1 L G")
    doc = upload(admin_client, person_id, make_pdf([["Knie"]]), "knie.pdf", kind="letter")["document"]
    linked = _condition(admin_client, person_id, "M17.1 R", doc["id"])

    def ids(**params: str) -> set[str]:
        response = admin_client.get(f"{BODY}/refs", params={"person_id": person_id, **params})
        assert response.status_code == 200, response.text
        return set(response.json()["ids"])

    assert ids(ref_type="condition", body_area="knee") == {knee_left, knee_any, linked}
    assert ids(ref_type="condition", body_area="knee", body_side="left") == {knee_left, knee_any}
    assert ids(ref_type="condition", body_area="lower_limb,ent") == {knee_left, knee_any, linked} | ids(
        ref_type="condition", body_area="ear"
    )
    assert ids(ref_type="condition", body_system="sensory") == ids(ref_type="condition", body_area="ear")
    assert ids(ref_type="document", body_area="knee") == {doc["id"]}  # inherited from its diagnosis
    assert ids(ref_type="procedure", body_area="knee") == set()

    by_type = admin_client.get(f"{BODY}/overview", params={"person_id": person_id, "ref_type": "document"}).json()
    areas = {area["id"]: area for region in by_type["regions"] for area in region["areas"]}
    assert (by_type["total"], areas["knee"]["count"], areas["ear"]["count"]) == (1, 1, 0)

    params = {"person_id": person_id, "ref_type": "condition", "body_area": "knee"}
    assert admin_client.get(f"{BODY}/refs", params={**params, "ref_type": "nope"}).status_code == 400
    assert admin_client.get(f"{BODY}/refs", params={**params, "body_area": "nope"}).status_code == 400
    assert member_client.get(f"{BODY}/refs", params=params).status_code == 403
