from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.procedures.models import Procedure


def _procedure_url(client: TestClient, person_id: str) -> str:
    response = client.post(
        "/api/v1/procedures",
        json={
            "personId": person_id,
            "kind": "function_test",
            "title": "Synthetische Messung",
            "performedOn": "2026-03-10",
        },
    )
    assert response.status_code == 201, response.text
    return f"/api/v1/procedures/{response.json()['id']}"


def _run(ear: str, temperature: int, **values: object) -> dict:
    """A caloric run in the response shape (camelCase, missing values as null)."""
    empty = {"glpDegPerSecond": None, "medium": None, "direction": None, "beats": None, "timeS": None}
    return {"ear": ear, "temperatureC": temperature, **empty, **values}


def _teoae(ear: str, **values: object) -> dict:
    return {"ear": ear, "reproducibilityPct": None, "snrDb": None, "stabilityPct": None, "peakDb": None, **values}


def test_hearing_values_preserve_signs_gaps_and_read_access(
    admin_client: TestClient, member_client: TestClient, person: dict, grant
) -> None:
    procedure = _procedure_url(admin_client, person["id"])
    url = f"{procedure}/hearing"
    empty = {"audiogram": [], "teoae": [], "caloric": [], "caloricSummary": None}
    assert admin_client.get(url).json() == empty
    assert member_client.get(url).status_code == 403
    grant(person["id"], "read")
    assert member_client.get(url).json() == empty
    assert member_client.put(url, json=empty).status_code == 403

    values = {
        "audiogram": [
            {"ear": "right", "conduction": "air", "frequencyHz": 1000, "dbHl": 0},
            {"ear": "right", "conduction": "bone", "frequencyHz": 1000, "dbHl": -2.5},
            {"ear": "left", "conduction": "air", "frequencyHz": 2000, "dbHl": 25},
        ],
        "teoae": [_teoae("right", reproducibilityPct=82, stabilityPct=91, peakDb=-1.5)],
        "caloric": [
            _run("right", 44, medium="air", direction="right", beats=41, glpDegPerSecond=16.5, timeS=92),
            _run("left", 30, direction="right", beats=-3),
            _run("left", 44, glpDegPerSecond=-7.25),
        ],
        "caloricSummary": {
            "spontaneous": {
                "direction": "left",
                "beats": 4,
                "glpDegPerSecond": -1.5,
                "timeS": None,
                "considered": False,
            },
            "sideDifference": {"beats": 6, "glp": 11.2, "timeS": None},
            "directionalPreponderance": None,
        },
    }
    response = admin_client.put(url, json=values)
    assert response.status_code == 200, response.text
    assert response.json() == values == member_client.get(url).json()
    assert "hearingMeasurements" not in admin_client.get(procedure).json()
    assert admin_client.put(url, json=empty).json() == empty
    assert admin_client.get(url).json() == empty
    assert admin_client.delete(procedure).status_code == 204
    assert admin_client.get(url).status_code == 404


def test_summary_alone_is_stored_and_empty_rows_are_dropped(admin_client: TestClient, person: dict) -> None:
    procedure = _procedure_url(admin_client, person["id"])
    url = f"{procedure}/hearing"
    saved = admin_client.put(
        url, json={"caloricSummary": {"spontaneous": {"considered": True}, "sideDifference": {"glp": None}}}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["caloricSummary"] == {
        "spontaneous": {"direction": None, "beats": None, "glpDegPerSecond": None, "timeS": None, "considered": True},
        "sideDifference": None,
        "directionalPreponderance": None,
    }
    assert admin_client.get(procedure).json()["hearingAvailable"] is True
    # A summary without any value counts as no measurement at all.
    cleared = admin_client.put(url, json={"caloricSummary": {"sideDifference": {}}})
    assert cleared.json() == {"audiogram": [], "teoae": [], "caloric": [], "caloricSummary": None}


def test_values_stored_before_the_new_fields_still_load(admin_client: TestClient, person: dict, app: FastAPI) -> None:
    procedure = _procedure_url(admin_client, person["id"])
    procedure_id = procedure.rsplit("/", 1)[-1]
    old = {
        "audiogram": [{"ear": "left", "conduction": "air", "frequency_hz": 500, "db_hl": 10.0}],
        "teoae": [{"ear": "right", "reproducibility_pct": 80.0, "snr_db": 7.5}],
        "caloric": [{"ear": "right", "temperature_c": 30, "glp_deg_per_second": -9.0}],
    }
    with app.state.db.session() as session:
        row = session.get(Procedure, procedure_id)
        assert row is not None
        row.hearing_measurements = old
        session.commit()

    loaded = admin_client.get(f"{procedure}/hearing")
    assert loaded.status_code == 200, loaded.text
    assert loaded.json() == {
        "audiogram": [{"ear": "left", "conduction": "air", "frequencyHz": 500, "dbHl": 10}],
        "teoae": [_teoae("right", reproducibilityPct=80, snrDb=7.5)],
        "caloric": [_run("right", 30, glpDegPerSecond=-9)],
        "caloricSummary": None,
    }
    # The old values can be saved back unchanged (the page editor does exactly that).
    assert admin_client.put(f"{procedure}/hearing", json=loaded.json()).json() == loaded.json()


def test_invalid_hearing_replacement_does_not_change_saved_values(admin_client: TestClient, person: dict) -> None:
    url = f"{_procedure_url(admin_client, person['id'])}/hearing"
    point = {"ear": "right", "conduction": "air", "frequencyHz": 1000, "dbHl": 17}
    saved = admin_client.put(url, json={"audiogram": [point]})
    assert saved.status_code == 200, saved.text

    for invalid in (
        {"audiogram": [point, {**point, "dbHl": 5}]},
        {"audiogram": [{**point, "frequencyHz": 0}]},
        {"audiogram": [{**point, "dbHl": "Infinity"}]},
        {"teoae": [{"ear": "left", "reproducibilityPct": 105}]},
        {"teoae": [{"ear": "left", "stabilityPct": -1}]},
        {"teoae": [{"ear": "left"}]},
        {"caloric": [{"ear": "right", "temperatureC": 37, "glpDegPerSecond": -5}]},
        {"caloric": [{"ear": "right", "temperatureC": 30, "medium": "air"}]},  # a label without a value
        {"caloric": [{"ear": "right", "temperatureC": 30, "beats": 12.5}]},
        {"caloric": [{"ear": "right", "temperatureC": 30, "timeS": -1}]},
        {"caloric": [{"ear": "right", "temperatureC": 30, "direction": "up"}]},
        {"caloricSummary": {"spontaneous": {"timeS": -2}}},
    ):
        assert admin_client.put(url, json=invalid).status_code == 422, invalid
        assert admin_client.get(url).json() == saved.json()
