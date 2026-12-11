"""Lab panels at their organ in the body view (synthetic values only)."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.core.body.catalog import AREA_BY_ID, SYSTEM_BY_ID
from app.modules.labs.body import PANEL_TARGETS
from app.modules.labs.service import PANELS
from app.modules.labs.tests.helpers import add_entry

URL = "/api/v1/body/measurements"


def _groups(client: TestClient, person_id: str, **filters: str) -> dict[str, dict]:
    response = client.get(URL, params={"person_id": person_id, **filters})
    assert response.status_code == 200, response.text
    return {group["id"]: group for group in response.json()}


def test_panels_appear_at_their_organ_with_latest_value_reference_and_history(
    labs_client: TestClient, labs_person: dict
) -> None:
    pid = labs_person["id"]
    add_entry(labs_client, pid, "2025-11-03", [("alt", "41", "U/l", "< 50"), ("tsh", "4,8", "mU/l", "0,4 - 4,0")])
    add_entry(
        labs_client,
        pid,
        "2026-03-02",
        [("alt", "58", "U/l", "< 50"), ("ggt", "72", "U/l", "< 60"), ("hb", "14,2", "g/dl", "12 - 16")],
    )

    liver = _groups(labs_client, pid, body_area="liver")
    assert list(liver) == ["labs:leber"]
    group = liver["labs:leber"]
    assert (group["module"], group["key"], group["url"]) == ("labs", "leber", "/labs")
    alt, ggt = group["items"]
    assert (alt["code"], alt["value"], alt["unit"], alt["out"], alt["url"]) == ("alt", 58, "U/L", "H", "/labs/alt")
    assert (alt["refHigh"], alt["refComparator"], alt["precision"]) == (50, "<", "date")
    assert alt["at"].startswith("2026-03-02")
    assert [point["value"] for point in alt["series"]] == [41, 58]
    assert (ggt["code"], ggt["out"], len(ggt["series"])) == ("ggt", "H", 1)

    # a body part that bundles several areas, a whole region and a body system reach the same panel
    assert list(_groups(labs_client, pid, body_area="abdomen,liver,kidney")) == ["labs:leber"]
    assert list(_groups(labs_client, pid, body_area="abdomen_pelvis")) == ["labs:leber"]
    assert list(_groups(labs_client, pid, body_system="digestive")) == ["labs:leber"]

    thyroid = _groups(labs_client, pid, body_area="thyroid")["labs:schilddruese"]["items"]
    assert [(item["code"], item["out"]) for item in thyroid] == [("tsh", "H")]
    blood = _groups(labs_client, pid, body_system="blood")
    assert [item["code"] for item in blood["labs:blutbild"]["items"]] == ["hb"]
    assert blood["labs:blutbild"]["items"][0]["out"] is None

    assert _groups(labs_client, pid, body_area="knee") == {}
    assert _groups(labs_client, pid) == {}

    # the overview says where values exist, so a part with lab values but no record can be marked
    overview = labs_client.get("/api/v1/body/overview", params={"person_id": pid}).json()
    areas = {area["id"]: area for region in overview["regions"] for area in region["areas"]}
    systems = {system["id"]: system for system in overview["systems"]}
    regions = {region["id"]: region for region in overview["regions"]}
    assert (areas["liver"]["measurements"], areas["gallbladder"]["measurements"]) == (2, 2)
    assert (areas["thyroid"]["measurements"], areas["knee"]["measurements"], areas["liver"]["count"]) == (1, 0, 0)
    assert (regions["abdomen_pelvis"]["measurements"], regions["head_neck"]["measurements"]) == (2, 1)
    assert (systems["digestive"]["measurements"], systems["blood"]["measurements"]) == (2, 1)
    by_type = labs_client.get("/api/v1/body/overview", params={"person_id": pid, "ref_type": "condition"}).json()
    assert all(area["measurements"] == 0 for region in by_type["regions"] for area in region["areas"])
    assert labs_client.get(URL, params={"person_id": pid, "body_area": "nope"}).status_code == 400
    assert labs_client.get(URL, params={"person_id": pid, "body_system": "nope"}).status_code == 400


def test_measurements_need_read_access(
    labs_client: TestClient, labs_member: TestClient, labs_person: dict, labs_grant: Callable[[str, str], None]
) -> None:
    pid = labs_person["id"]
    add_entry(labs_client, pid, "2026-03-02", [("alt", "58", "U/l", "< 50")])
    assert labs_member.get(URL, params={"person_id": pid, "body_area": "liver"}).status_code == 403
    labs_grant(pid, "read")
    assert list(_groups(labs_member, pid, body_area="liver")) == ["labs:leber"]


def test_every_mapped_panel_is_a_known_panel_with_a_known_target() -> None:
    for panel, targets in PANEL_TARGETS.items():
        assert panel in PANELS, panel
        for target in targets:
            assert target.area is None or target.area in AREA_BY_ID, (panel, target)
            assert target.system is None or target.system in SYSTEM_BY_ID, (panel, target)
            assert target.area is not None or target.system is not None, (panel, target)
