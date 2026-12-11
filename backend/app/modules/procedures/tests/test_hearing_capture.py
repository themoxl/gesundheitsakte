"""Capture ``procedures.hearing``: reading hearing measurements from a printout or its photo (synthetic data only)."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.helpers import make_png, upload
from tests.standin import MODEL, SYNTHETIC_PAYLOADS, StandIn

KIND = "procedures.hearing"


def _procedure(client: TestClient, person_id: str, title: str = "Hörtest", **extra: str) -> dict:
    body = {"personId": person_id, "kind": "function_test", "title": title, "performedOn": "2026-03-10", **extra}
    response = client.post("/api/v1/procedures", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _capture(
    client: TestClient, person_id: str, document_id: str | None, payload: dict, method: str = "manual"
) -> dict:
    body = {"personId": person_id, "kind": KIND, "documentId": document_id, "payload": payload, "method": method}
    response = client.post("/api/v1/capture", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _apply(client: TestClient, capture_id: str) -> dict:
    response = client.post(f"/api/v1/capture/{capture_id}/apply")
    assert response.status_code == 200, response.text
    return response.json()


def _photo(client: TestClient, person_id: str, name: str = "hoertest.png", **form: str) -> dict:
    return upload(client, person_id, make_png(), name, kind="examination_report", **form)["document"]


def test_photos_of_one_examination_add_up_and_printed_spellings_are_read(
    admin_client: TestClient, person: dict
) -> None:
    pid = person["id"]
    procedure = _procedure(admin_client, pid)
    first, second = _photo(admin_client, pid, "a.png"), _photo(admin_client, pid, "b.png")
    for document in (first, second):
        linked = admin_client.post(f"/api/v1/procedures/{procedure['id']}/reports", json={"documentId": document["id"]})
        assert linked.status_code == 201, linked.text

    audiogram = _capture(
        admin_client,
        pid,
        first["id"],
        {
            "audiogram": [
                {"ear": "R", "conduction": "Luft", "frequency_hz": "1 kHz", "db_hl": "-2,5"},
                {"ear": "links", "conduction": "KL", "frequency_hz": 500, "db_hl": 15},
                {"ear": "links", "conduction": "KL", "frequency_hz": 500, "db_hl": 15},  # printed twice
            ]
        },
    )
    assert audiogram["status"] == "review"
    assert audiogram["payload"]["audiogram"] == [
        {"ear": "right", "conduction": "air", "frequency_hz": 1000, "db_hl": -2.5},
        {"ear": "left", "conduction": "bone", "frequency_hz": 500, "db_hl": 15.0},
    ]
    assert not [check for check in audiogram["checks"] if check["status"] == "fail"]
    refs = _apply(admin_client, audiogram["id"])["appliedRefs"]
    assert refs == [{"type": "procedure", "id": procedure["id"], "label": "Hörtest"}]

    # a second photo adds TEOAE and the caloric test and corrects one threshold; the other values stay
    _apply(
        admin_client,
        _capture(
            admin_client,
            pid,
            second["id"],
            {
                "audiogram": [{"ear": "right", "conduction": "air", "frequency_hz": 1000, "db_hl": 5}],
                "teoae": [{"ear": "right", "reproducibility_pct": 86, "snr_db": None}, {"ear": "left"}],
                "caloric": [{"ear": "left", "temperature_c": "44 °C", "glp_deg_per_second": "-7,25"}],
            },
        )["id"],
    )
    stored = admin_client.get(f"/api/v1/procedures/{procedure['id']}/hearing").json()
    assert stored == {
        "audiogram": [
            {"ear": "right", "conduction": "air", "frequencyHz": 1000, "dbHl": 5},
            {"ear": "left", "conduction": "bone", "frequencyHz": 500, "dbHl": 15},
        ],
        "teoae": [{"ear": "right", "reproducibilityPct": 86, "snrDb": None, "stabilityPct": None, "peakDb": None}],
        "caloric": [
            {
                "ear": "left",
                "temperatureC": 44,
                "glpDegPerSecond": -7.25,
                "medium": None,
                "direction": None,
                "beats": None,
                "timeS": None,
            }
        ],
        "caloricSummary": None,
    }
    assert admin_client.get(f"/api/v1/procedures/{procedure['id']}").json()["hearingAvailable"] is True


def _caloric_payload() -> dict:
    """A synthetic caloric table with TEOAE, written the way a printout spells it."""
    return {
        "teoae": [{"ear": "re", "stability_pct": "93 %", "peak_db": "81,5 dB"}],
        "caloric": [
            {"ear": "R", "temperature_c": "44°", "medium": "LU", "direction": "R", "beats": "+41", "time_s": "92"},
            {
                "ear": "links",
                "temperature_c": "44 °C",
                "medium": "Luft",
                "direction": "li",
                "beats": "−37",
                "glp_deg_per_second": "-11,5",
                "time_s": "85,0 s",
            },
            {"ear": "L", "temperature_c": 30, "medium": "WA", "direction": "rechts", "beats": 33.0},
            {"ear": "R", "temperature_c": 30, "medium": "LU"},  # label only, no value: dropped
        ],
        "caloric_summary": {
            "spontaneous": {
                "direction": "L",
                "beats": "4",
                "glp_deg_per_second": "-1,5",
                "considered": "Nicht berücksichtigt",
            },
            "side_difference": {"beats": "6", "glp": "11,2"},
            "directional_preponderance": {"beats": None, "glp": None, "time_s": None},  # nothing printed: dropped
        },
    }


def test_caloric_table_and_teoae_details_are_read_as_printed_and_merged(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    procedure = _procedure(admin_client, pid)
    first, second = _photo(admin_client, pid, "a.png"), _photo(admin_client, pid, "b.png")
    for document in (first, second):
        admin_client.post(f"/api/v1/procedures/{procedure['id']}/reports", json={"documentId": document["id"]})

    capture = _capture(admin_client, pid, first["id"], _caloric_payload())
    assert not [check for check in capture["checks"] if check["status"] == "fail"]
    payload = capture["payload"]
    assert payload["teoae"] == [
        {"ear": "right", "reproducibility_pct": None, "snr_db": None, "stability_pct": 93.0, "peak_db": 81.5}
    ]
    assert payload["caloric"] == [
        {
            "ear": "right",
            "temperature_c": 44,
            "medium": "air",
            "direction": "right",
            "beats": 41,
            "glp_deg_per_second": None,
            "time_s": 92.0,
        },
        {
            "ear": "left",
            "temperature_c": 44,
            "medium": "air",
            "direction": "left",
            "beats": -37,
            "glp_deg_per_second": -11.5,
            "time_s": 85.0,
        },
        {
            "ear": "left",
            "temperature_c": 30,
            "medium": "water",
            "direction": "right",
            "beats": 33,
            "glp_deg_per_second": None,
            "time_s": None,
        },
    ]
    assert payload["caloric_summary"] == {
        "spontaneous": {
            "direction": "left",
            "beats": 4,
            "glp_deg_per_second": -1.5,
            "time_s": None,
            "considered": False,
        },
        "side_difference": {"beats": 6.0, "glp": 11.2, "time_s": None},
        "directional_preponderance": None,
    }
    _apply(admin_client, capture["id"])

    # A second photo replaces one run and the row "SPN"; the other runs, "SD %" and the TEOAE stay.
    _apply(
        admin_client,
        _capture(
            admin_client,
            pid,
            second["id"],
            {
                "caloric": [{"ear": "right", "temperature_c": 44, "glp_deg_per_second": 16.5}],
                "caloric_summary": {
                    "spontaneous": {"considered": "berücksichtigt"},
                    "directional_preponderance": {"glp": "9,5"},
                },
            },
        )["id"],
    )
    stored = admin_client.get(f"/api/v1/procedures/{procedure['id']}/hearing").json()
    assert stored["teoae"] == [
        {"ear": "right", "reproducibilityPct": None, "snrDb": None, "stabilityPct": 93, "peakDb": 81.5}
    ]
    assert [(run["ear"], run["temperatureC"], run["beats"], run["glpDegPerSecond"]) for run in stored["caloric"]] == [
        ("right", 44, None, 16.5),
        ("left", 30, 33, None),
        ("left", 44, -37, -11.5),
    ]
    assert stored["caloricSummary"] == {
        "spontaneous": {"direction": None, "beats": None, "glpDegPerSecond": None, "timeS": None, "considered": True},
        "sideDifference": {"beats": 6, "glp": 11.2, "timeS": None},
        "directionalPreponderance": {"beats": None, "glp": 9.5, "timeS": None},
    }


def test_caloric_checks_and_summary_alone(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    procedure = _procedure(admin_client, pid)
    photo = _photo(admin_client, pid)
    admin_client.post(f"/api/v1/procedures/{procedure['id']}/reports", json={"documentId": photo["id"]})

    def failed(payload: dict) -> list[tuple[str | None, str]]:
        capture = _capture(admin_client, pid, photo["id"], payload)
        return [(c["item"], c["rule"]) for c in capture["checks"] if c["status"] == "fail"]

    assert failed(
        {
            "teoae": [{"ear": "left", "stability_pct": 120}],
            "caloric": [{"ear": "right", "temperature_c": 30, "time_s": -3}],
            "caloric_summary": {"spontaneous": {"time_s": -1}},
        }
    ) == [
        ("/teoae/0/stability_pct", "plausible"),
        ("/caloric/0/time_s", "plausible"),
        ("/caloric_summary/spontaneous/time_s", "plausible"),
    ]
    # A run that only repeats its label and an empty summary hold no values.
    assert failed({"caloric": [{"ear": "right", "temperature_c": 30, "medium": "LU"}], "caloric_summary": {}}) == [
        (None, "values_present")
    ]
    # A fraction is no beat count: the payload is refused instead of rounded.
    fraction = {"caloric": [{"ear": "right", "temperature_c": 30, "beats": "12,5"}]}
    response = admin_client.post(
        "/api/v1/capture", json={"personId": pid, "kind": KIND, "documentId": photo["id"], "payload": fraction}
    )
    assert response.status_code == 422 and response.json()["detail"]["code"] == "invalid_payload"

    # The summary alone is a value: it creates the stored measurements.
    summary_only = {"caloric_summary": {"side_difference": {"glp": "7"}}}
    assert failed(summary_only) == []
    _apply(admin_client, _capture(admin_client, pid, photo["id"], summary_only)["id"])
    stored = admin_client.get(f"/api/v1/procedures/{procedure['id']}/hearing").json()
    assert stored["caloricSummary"] == {
        "spontaneous": None,
        "sideDifference": {"beats": None, "glp": 7, "timeS": None},
        "directionalPreponderance": None,
    }


def test_without_a_linked_examination_one_is_created_with_the_printed_date(
    admin_client: TestClient, person: dict
) -> None:
    pid = person["id"]
    payload = {"audiogram": [{"ear": "left", "conduction": "air", "frequency_hz": 2000, "db_hl": 25}]}
    undated = _capture(admin_client, pid, _photo(admin_client, pid)["id"], payload)
    response = admin_client.post(f"/api/v1/capture/{undated['id']}/apply")
    assert response.status_code == 400 and response.json()["detail"]["code"] == "missing_date"

    photo = _photo(admin_client, pid, "datiert.png")
    created = _apply(
        admin_client, _capture(admin_client, pid, photo["id"], {**payload, "performed_on": "12.03.2026"})["id"]
    )
    procedure = admin_client.get(f"/api/v1/procedures/{created['appliedRefs'][0]['id']}").json()
    assert (procedure["kind"], procedure["title"], procedure["bodyRegion"]) == (
        "function_test",
        "Hör- und Gleichgewichtstests",
        "Ohren",
    )
    assert (procedure["performedOn"], procedure["origin"]) == ("2026-03-12", "capture")
    assert [report["id"] for report in procedure["reports"]] == [photo["id"]]

    # The next photo of the same day, read on its own from Dokumente, joins that examination.
    teoae = upload(admin_client, pid, make_png(65, 48), "teoae.png", kind="examination_report")["document"]
    joined = _apply(
        admin_client,
        _capture(
            admin_client, pid, teoae["id"], {"teoae": [{"ear": "left", "snr_db": 9}], "performed_on": "12.03.2026"}
        )["id"],
    )
    assert joined["appliedRefs"] == created["appliedRefs"]
    procedure = admin_client.get(f"/api/v1/procedures/{created['appliedRefs'][0]['id']}").json()
    assert [report["id"] for report in procedure["reports"]] == [photo["id"], teoae["id"]]
    stored = admin_client.get(f"/api/v1/procedures/{procedure['id']}/hearing").json()
    assert (len(stored["audiogram"]), len(stored["teoae"])) == (1, 1)
    # Another day is another examination.
    later = upload(admin_client, pid, make_png(66, 48), "spaeter.png", kind="examination_report")["document"]
    other = _apply(
        admin_client, _capture(admin_client, pid, later["id"], {**payload, "performed_on": "13.03.2026"})["id"]
    )
    assert other["appliedRefs"] != created["appliedRefs"]


def test_a_printout_with_text_is_read_from_its_page_images(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int]
) -> None:
    from app.core.documents.contract import MIN_CHARS_PER_PAGE
    from tests.helpers import make_pdf

    pid = person["id"]
    lines = ["Synthetischer Hoertest Ausdruck mit erkanntem Text"] * (MIN_CHARS_PER_PAGE // 20 + 5)
    printout = upload(admin_client, pid, make_pdf([lines]), "hoertest.pdf", kind="examination_report")["document"]
    with StandIn() as standin:
        body = {"name": "Stand-in", "kind": "openai_compatible", "baseUrl": standin.base_url, "model": MODEL}
        provider = admin_client.post("/api/v1/ai/providers", json={**body, "supportsVision": True, "isDefault": True})
        assert provider.status_code == 201, provider.text
        run_jobs(app)
        started = admin_client.post("/api/v1/capture/extract", json={"documentId": printout["id"], "kind": KIND})
        assert started.status_code == 202, started.text
        run_jobs(app)
        capture = admin_client.get(f"/api/v1/capture/{started.json()['id']}").json()
        # Text recognition garbles tables and curves: the model gets the pages themselves (and the text).
        assert (capture["status"], capture["strategy"]) == ("review", "vision"), capture.get("error")


def test_an_audiogram_printed_only_as_a_chart_is_read_from_it_and_marked(
    admin_client: TestClient, person: dict
) -> None:
    pid = person["id"]
    procedure = _procedure(admin_client, pid)
    photo = _photo(admin_client, pid)
    admin_client.post(f"/api/v1/procedures/{procedure['id']}/reports", json={"documentId": photo["id"]})
    payload = {
        "audiogram": [
            {"ear": "rechts", "conduction": "Luft", "frequency_hz": 500, "db_hl": 20, "from_chart": True},
            {"ear": "right", "conduction": "air", "frequency_hz": "1 kHz", "db_hl": "25", "from_chart": "true"},
            # printed in a table and read from the chart as well: the printed number wins
            {"ear": "left", "conduction": "bone", "frequency_hz": 2000, "db_hl": 10},
            {"ear": "left", "conduction": "bone", "frequency_hz": 2000, "db_hl": 15, "from_chart": True},
            {"ear": "left", "conduction": "air", "frequency_hz": 4000, "db_hl": 30, "from_chart": False},
        ]
    }

    capture = _capture(admin_client, pid, photo["id"], payload, method="vision")
    assert capture["payload"]["audiogram"] == [
        {"ear": "right", "conduction": "air", "frequency_hz": 500, "db_hl": 20.0, "from_chart": True},
        {"ear": "right", "conduction": "air", "frequency_hz": 1000, "db_hl": 25.0, "from_chart": True},
        {"ear": "left", "conduction": "bone", "frequency_hz": 2000, "db_hl": 10.0},
        {"ear": "left", "conduction": "air", "frequency_hz": 4000, "db_hl": 30.0},
    ]
    assert not [check for check in capture["checks"] if check["status"] == "fail"]
    # The mark survives saving the reviewed payload again.
    saved = admin_client.put(f"/api/v1/capture/{capture['id']}/payload", json={"payload": capture["payload"]})
    assert saved.status_code == 200, saved.text
    assert [v.get("from_chart", False) for v in saved.json()["payload"]["audiogram"]] == [True, True, False, False]

    _apply(admin_client, capture["id"])
    stored = admin_client.get(f"/api/v1/procedures/{procedure['id']}/hearing").json()
    assert stored["audiogram"] == [
        {"ear": "right", "conduction": "air", "frequencyHz": 500, "dbHl": 20},
        {"ear": "right", "conduction": "air", "frequencyHz": 1000, "dbHl": 25},
        {"ear": "left", "conduction": "air", "frequencyHz": 4000, "dbHl": 30},
        {"ear": "left", "conduction": "bone", "frequencyHz": 2000, "dbHl": 10},
    ]


def test_without_the_page_image_nothing_counts_as_read_from_a_chart(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    photo = _photo(admin_client, pid)
    payload = {
        "audiogram": [
            {"ear": "right", "conduction": "air", "frequency_hz": 500, "db_hl": 20, "from_chart": True},
            {"ear": "right", "conduction": "air", "frequency_hz": 1000, "db_hl": 25},
        ]
    }
    capture = _capture(admin_client, pid, photo["id"], payload, method="llm")
    assert capture["payload"]["audiogram"] == [
        {"ear": "right", "conduction": "air", "frequency_hz": 1000, "db_hl": 25.0}
    ]


def test_the_prompt_reads_an_audiogram_chart_only_without_printed_numbers() -> None:
    from app.core.capture.contract import CaptureContext
    from app.modules.procedures.hearing_capture import HearingSchema

    schema = HearingSchema()
    prompt = schema.prompt(CaptureContext(person_id="p"))
    assert "Gedruckte Zahlen gehen vor" in prompt
    assert "from_chart auf true" in prompt
    assert "nächste 5-dB-Stufe" in prompt
    assert "Symbole mit Pfeil" in prompt and "interpoliere nichts" in prompt
    assert "Nie nach Farben" in prompt
    assert "Lies keine Werte aus einer Kurve ab" not in prompt
    # TEOAE and the caloric butterfly chart stay unread.
    assert "Schmetterlingsdiagramm" in prompt
    point = schema.json_schema()["$defs"]["HearingAudiogramValue"]
    assert point["properties"]["from_chart"]["type"] == "boolean"
    assert point["properties"]["from_chart"]["default"] is False
    assert "from_chart" not in point["required"]


def test_reading_is_offered_first_for_photos_at_the_ear(admin_client: TestClient) -> None:
    schemas = {s["kind"]: s for s in admin_client.get("/api/v1/capture/schemas").json()}
    assert schemas[KIND]["bodyAreas"] == ["ear"]
    assert schemas["procedures.befund"]["bodyAreas"] == []


def test_checks_flag_empty_duplicate_and_implausible_values(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    procedure = _procedure(admin_client, pid)
    photo = _photo(admin_client, pid)
    admin_client.post(f"/api/v1/procedures/{procedure['id']}/reports", json={"documentId": photo["id"]})

    def failed(payload: dict) -> list[tuple[str | None, str]]:
        capture = _capture(admin_client, pid, photo["id"], payload)
        return [(c["item"], c["rule"]) for c in capture["checks"] if c["status"] == "fail"]

    assert failed({}) == [(None, "values_present")]
    assert failed(
        {
            "audiogram": [
                {"ear": "right", "conduction": "air", "frequency_hz": 1000, "db_hl": 200},
                {"ear": "right", "conduction": "air", "frequency_hz": 1000, "db_hl": 10},
            ],
            "teoae": [{"ear": "left", "reproducibility_pct": 140}],
        }
    ) == [
        ("/audiogram/0/db_hl", "plausible"),
        ("/teoae/0/reproducibility_pct", "plausible"),
        ("/audiogram/1", "unique"),
    ]
    invalid = _capture(
        admin_client,
        pid,
        photo["id"],
        {"audiogram": [{"ear": "right", "conduction": "air", "frequency_hz": 1000, "db_hl": 200}]},
    )
    response = admin_client.post(f"/api/v1/capture/{invalid['id']}/apply")
    assert response.status_code == 400 and response.json()["detail"]["code"] == "invalid_measurements"
    assert admin_client.get(f"/api/v1/procedures/{procedure['id']}/hearing").json()["audiogram"] == []


def test_hearing_button_only_for_examinations_about_the_ears(admin_client: TestClient, person: dict) -> None:
    pid = person["id"]
    assert _procedure(admin_client, pid, "Lungenfunktionsprüfung")["hearingAvailable"] is False
    assert _procedure(admin_client, pid, "Funktionsdiagnostik", bodyRegion="Ohren bds.")["hearingAvailable"] is True
    assert _procedure(admin_client, pid, "Tonaudiogramm")["hearingAvailable"] is True
    listed = admin_client.get("/api/v1/procedures", params={"person_id": pid}).json()["items"]
    assert sorted(item["hearingAvailable"] for item in listed) == [False, True, True]


def test_photo_read_by_a_vision_model_end_to_end(
    admin_client: TestClient, person: dict, app: FastAPI, run_jobs: Callable[[FastAPI], int]
) -> None:
    pid = person["id"]
    with StandIn() as standin:
        provider = admin_client.post(
            "/api/v1/ai/providers",
            json={
                "name": "Stand-in",
                "kind": "openai_compatible",
                "baseUrl": standin.base_url,
                "model": MODEL,
                "supportsVision": True,
                "isDefault": True,
            },
        )
        assert provider.status_code == 201, provider.text
        procedure = _procedure(admin_client, pid)
        photo = _photo(admin_client, pid)
        admin_client.post(f"/api/v1/procedures/{procedure['id']}/reports", json={"documentId": photo["id"]})
        run_jobs(app)

        started = admin_client.post("/api/v1/capture/extract", json={"documentId": photo["id"], "kind": KIND})
        assert started.status_code == 202, started.text
        run_jobs(app)
        capture = admin_client.get(f"/api/v1/capture/{started.json()['id']}").json()
        assert (capture["status"], capture["strategy"]) == ("review", "vision"), capture.get("error")
        assert standin.log[-1]["kind"] == KIND
        # The stand-in's printout has a table for air conduction only; bone conduction comes from the chart.
        marked = {(v["conduction"], v.get("from_chart", False)) for v in capture["payload"]["audiogram"]}
        assert marked == {("air", False), ("bone", True)}

    _apply(admin_client, capture["id"])
    stored = admin_client.get(f"/api/v1/procedures/{procedure['id']}/hearing").json()
    expected = SYNTHETIC_PAYLOADS[KIND]
    assert len(stored["audiogram"]) == len(expected["audiogram"])
    # Once confirmed, a value is a value: where it was read from stays in the capture, not in the measurements.
    assert all(set(point) == {"ear", "conduction", "frequencyHz", "dbHl"} for point in stored["audiogram"])
    assert len(stored["teoae"]) == 2 and len(stored["caloric"]) == 4
    assert [(v["stabilityPct"], v["peakDb"]) for v in stored["teoae"]] == [(93, 81.5), (88, 79)]
    assert [(v["ear"], v["temperatureC"], v["medium"], v["direction"], v["beats"]) for v in stored["caloric"]] == [
        ("right", 30, "air", "left", -39),
        ("right", 44, "air", "right", 41),
        ("left", 30, "air", "right", 33),
        ("left", 44, "air", "left", -37),
    ]
    assert stored["caloricSummary"]["spontaneous"]["considered"] is False
    assert stored["caloricSummary"]["sideDifference"] == {"beats": 6, "glp": 11.2, "timeS": None}
