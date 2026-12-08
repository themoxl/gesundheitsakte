"""ECG studio API with synthetic material: traces, reconstruction ("Übersetzen"), vector PDF, smartwatch import,
analysis, comments and the contracts (Thea, search, timeline, export). Access: read vs write vs none."""

from __future__ import annotations

import io

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.modules.ecg import synthetic
from tests.helpers import upload

ROOT = "/api/v1/ecg"
FS = 500.0


def _exam(client: TestClient, person_id: str, **extra) -> dict:
    body = {"personId": person_id, "title": "EKG Synthetik", "kind": "holter", "performedOn": "2026-03-12", **extra}
    response = client.post(ROOT, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _strip_png() -> tuple[bytes, synthetic.StripLayout, list[np.ndarray]]:
    leads = [synthetic.synthetic_ecg(8, FS, 72, seed=i).values for i in range(3)]
    image, layout = synthetic.strip_image(leads, FS, noise=4)
    # put the strip on a larger "page" like a phone photo of a printout (white margins)
    page = Image.new("RGB", (image.width + 200, image.height + 400), (245, 245, 243))
    page.paste(image, (100, 150))
    return synthetic.png_bytes(page), layout, leads


def _linked_document(client: TestClient, exam: dict, data: bytes, filename: str) -> dict:
    doc = upload(client, exam["personId"], data, filename=filename, kind="other")["document"]
    assert client.post(f"{ROOT}/{exam['id']}/reports", json={"documentId": doc["id"]}).status_code == 201
    return doc


def _crop(page_w: int, page_h: int, strip_w: int, strip_h: int) -> dict:
    return {"x": 100 / page_w, "y": 150 / page_h, "w": strip_w / page_w, "h": strip_h / page_h}


def test_digitize_preview_save_and_side_by_side_sources(admin_client: TestClient, person: dict) -> None:
    client = admin_client
    exam = _exam(client, person["id"])
    png, layout, leads = _strip_png()
    doc = _linked_document(client, exam, png, "holter-scan.png")
    sources = client.get(f"{ROOT}/{exam['id']}/sources").json()
    assert sources == [{"documentId": doc["id"], "label": doc["title"], "mime": "image/png", "pageCount": 1}]
    page = Image.open(io.BytesIO(png))
    strip_w, strip_h = page.width - 200, page.height - 400
    crop = _crop(page.width, page.height, strip_w, strip_h)
    body = {"documentId": doc["id"], "pageNo": 1, "crop": crop, "leads": ["I", "II", "III"], "save": False}
    preview = client.post(f"{ROOT}/{exam['id']}/traces/digitize", json=body)
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["trace"] is None and result["source"] == "digitized"
    assert list(result["data"]["leads"]) == ["I", "II", "III"] and result["data"]["fs"] == 500
    assert result["quality"] > 0.8 and result["params"]["grid"]["method"] == "detected"
    assert abs(result["params"]["grid"]["pxPerMmX"] - layout.px_per_mm) < 0.05
    assert [a["beats"] for a in result["analysis"]] == [9, 9, 9]
    assert client.get(f"{ROOT}/{exam['id']}/traces").json() == []  # preview stores nothing

    saved = client.post(f"{ROOT}/{exam['id']}/traces/digitize", json={**body, "save": True, "label": "Streifen 1"})
    assert saved.status_code == 200, saved.text
    trace = saved.json()["trace"]
    assert trace["reconstructed"] is True and trace["source"] == "digitized" and trace["label"] == "Streifen 1"
    assert trace["documentId"] == doc["id"] and trace["pageNo"] == 1 and trace["crop"]["w"] == crop["w"]
    assert trace["algorithm"] == "ga-ecg-digitize/1" and trace["params"]["paperSpeedMmS"] == 25
    assert trace["analysisSummary"]["beats"] == 9 and trace["analysisSummary"]["hrMean"] == 72.0
    assert trace["createdBy"] is not None

    data = client.get(f"{ROOT}/traces/{trace['id']}/data").json()
    assert data["fs"] == 500 and len(data["timeMs"]) == len(data["leads"]["II"])
    values = np.array([np.nan if v is None else v for v in data["leads"]["I"]])
    offset = round((100 + layout.origin_x - 100) / layout.px_per_mm / 25 * FS)
    part = values[offset : offset + leads[0].size]
    ok = np.isfinite(part)
    assert ok.mean() > 0.9 and float(np.sqrt(np.mean((part[ok] - leads[0][: part.size][ok]) ** 2))) < 0.06

    analysis = client.get(f"{ROOT}/traces/{trace['id']}/analysis").json()
    assert analysis["primary"] in ("I", "II", "III") and len(analysis["leads"]) == 3
    assert len(analysis["leads"][0]["rPeaksMs"]) == 9 and analysis["leads"][0]["sdnnMs"] is not None
    original = client.get(f"{ROOT}/traces/{trace['id']}/original")
    assert original.status_code == 200 and original.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(original.content)).size == (strip_w, strip_h)
    plotted = client.get(f"{ROOT}/traces/{trace['id']}/plot", params={"lead": "II", "from_ms": 0, "to_ms": 4000})
    assert plotted.status_code == 200 and Image.open(io.BytesIO(plotted.content)).width > 400
    assert client.get(f"{ROOT}/traces/{trace['id']}/plot", params={"lead": "V9"}).status_code == 400
    region = client.get(
        f"{ROOT}/{exam['id']}/sources/{doc['id']}/pages/1/crop", params={"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.2}
    )
    assert region.status_code == 200 and region.headers["content-type"] == "image/png"

    listed = client.get(ROOT, params={"person_id": person["id"]}).json()["items"][0]
    assert listed["traceCount"] == 1 and listed["reconstructedCount"] == 1

    renamed = client.patch(f"{ROOT}/traces/{trace['id']}", json={"label": "Holter Streifen", "leads": ["A", "B", "C"]})
    assert renamed.status_code == 200 and renamed.json()["leads"] == ["A", "B", "C"]
    assert renamed.json()["analysisSummary"]["lead"] in ("A", "B", "C")
    assert client.patch(f"{ROOT}/traces/{trace['id']}", json={"leads": ["A"]}).status_code == 400
    assert client.patch(f"{ROOT}/traces/{trace['id']}", json={"leads": ["A", "A", "B"]}).status_code == 422


def test_digitize_errors(admin_client: TestClient, person: dict) -> None:
    exam = _exam(admin_client, person["id"])
    blank = Image.new("RGB", (800, 400), (250, 250, 250))
    doc = _linked_document(admin_client, exam, synthetic.png_bytes(blank), "leer.png")
    body = {"documentId": doc["id"], "crop": {"x": 0, "y": 0, "w": 1, "h": 1}}
    response = admin_client.post(f"{ROOT}/{exam['id']}/traces/digitize", json=body)
    assert response.status_code == 400 and response.json()["detail"]["code"] == "ecg_grid_not_found"
    outside = {**body, "crop": {"x": 0.8, "y": 0, "w": 0.5, "h": 1}}
    assert admin_client.post(f"{ROOT}/{exam['id']}/traces/digitize", json=outside).status_code == 422
    other = _exam(admin_client, person["id"])
    response = admin_client.post(f"{ROOT}/{other['id']}/traces/digitize", json={**body, "pageNo": 2})
    assert response.status_code == 404 and response.json()["detail"]["code"] == "page_not_found"


def test_vector_pdf_import(admin_client: TestClient, person: dict) -> None:
    exam = _exam(admin_client, person["id"], kind="resting")
    leads = [synthetic.synthetic_ecg(10, FS, 72, seed=i).values for i in range(3)]
    pdf, _origin = synthetic.vector_pdf(leads, FS)
    doc = _linked_document(admin_client, exam, pdf, "geraet.pdf")
    probe = admin_client.post(
        f"{ROOT}/{exam['id']}/traces/vector", json={"documentId": doc["id"], "save": False, "leads": ["I", "II"]}
    )
    assert probe.status_code == 200, probe.text
    result = probe.json()
    assert result["trace"] is None and list(result["data"]["leads"]) == ["I", "II", "K1"]
    assert result["params"]["gridMethod"] == "grid" and result["params"]["polylines"] == 3
    assert all(a["beats"] == 12 for a in result["analysis"])
    saved = admin_client.post(
        f"{ROOT}/{exam['id']}/traces/vector", json={"documentId": doc["id"], "layout": "sequential"}
    )
    trace = saved.json()["trace"]
    assert trace["source"] == "pdf_vector" and trace["reconstructed"] is False and trace["leads"] == ["K1"]
    assert trace["analysisSummary"]["beats"] == 36
    # a scan PDF has no vector curve; images are no PDFs
    png, _layout, _leads = _strip_png()
    image_doc = _linked_document(admin_client, exam, png, "scan.png")
    response = admin_client.post(f"{ROOT}/{exam['id']}/traces/vector", json={"documentId": image_doc["id"]})
    assert response.json()["detail"]["code"] == "ecg_not_a_pdf"
    from tests.helpers import make_pdf

    text_doc = _linked_document(admin_client, exam, make_pdf([["Nur Text"]]), "text.pdf")
    response = admin_client.post(f"{ROOT}/{exam['id']}/traces/vector", json={"documentId": text_doc["id"]})
    assert response.status_code == 400 and response.json()["detail"]["code"] == "ecg_no_vector_trace"


def test_smartwatch_import_and_csv_trace(admin_client: TestClient, person: dict) -> None:
    client = admin_client
    ecg = synthetic.synthetic_ecg(30, 512, 64)
    text = synthetic.apple_health_csv(ecg.values, lang="de").encode()
    created = client.post(
        f"{ROOT}/import/smartwatch",
        data={"person_id": person["id"]},
        files={"file": ("ecg_2026-03-12.csv", text, "text/csv")},
    )
    assert created.status_code == 201, created.text
    exam = created.json()
    assert exam["kind"] == "wearable" and exam["performedOn"] == "2026-03-12" and exam["recordedBy"] == "Watch7,1"
    assert exam["title"] == "Smartwatch-EKG" and exam["traceCount"] == 1 and exam["durationMinutes"] == 0.5
    [trace] = client.get(f"{ROOT}/{exam['id']}/traces").json()
    assert trace["source"] == "smartwatch" and trace["sampleRateHz"] == 512 and trace["leads"] == ["I"]
    assert trace["sourceMeta"]["classification"] == "Beispielklassifizierung"
    assert "name" not in trace["sourceMeta"] and "Demo Beispielperson" not in str(trace)
    assert trace["analysisSummary"]["hrMean"] == 64.0
    english = synthetic.apple_health_csv(ecg.values, lang="en").encode()
    added = client.post(f"{ROOT}/{exam['id']}/traces/smartwatch", files={"file": ("ecg.csv", english, "text/csv")})
    assert added.status_code == 201 and added.json()["sourceMeta"]["classification"] == "Example classification"
    bad = client.post(
        f"{ROOT}/{exam['id']}/traces/smartwatch", files={"file": ("x.csv", b"time_ms,I_mV\n0,1\n", "text/csv")}
    )
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_smartwatch_csv"

    # the explicit CSV interchange format becomes a trace, too (original stays downloadable)
    csv_exam = _exam(client, person["id"])
    rows = "".join(f"{i * 2},{v:.4f}\n" for i, v in enumerate(synthetic.synthetic_ecg(6, FS, 70).values))
    csv_text = ("time_ms,II_mV\n" + rows).encode()
    assert (
        client.put(f"{ROOT}/{csv_exam['id']}/waveform", files={"file": ("demo.csv", csv_text, "text/csv")}).status_code
        == 200
    )
    [csv_trace] = client.get(f"{ROOT}/{csv_exam['id']}/traces").json()
    assert csv_trace["source"] == "csv" and csv_trace["sampleRateHz"] == 500 and csv_trace["label"] == "demo.csv"
    assert csv_trace["analysisSummary"]["beats"] == 7
    assert client.get(f"{ROOT}/{csv_exam['id']}/waveform/file").content == csv_text
    assert client.delete(f"{ROOT}/traces/{csv_trace['id']}").status_code == 204
    after = client.get(f"{ROOT}/{csv_exam['id']}").json()
    assert after["waveformSampleCount"] == 0 and after["traceCount"] == 0


def test_comments_crud_filters_and_cascade(admin_client: TestClient, person: dict) -> None:
    client = admin_client
    exam = _exam(client, person["id"])
    png, *_ = _strip_png()
    doc = _linked_document(client, exam, png, "scan.png")
    ecg = synthetic.synthetic_ecg(30, 512, 64)
    trace = client.post(
        f"{ROOT}/{exam['id']}/traces/smartwatch",
        files={"file": ("ecg.csv", synthetic.apple_health_csv(ecg.values).encode(), "text/csv")},
    ).json()
    path = f"{ROOT}/{exam['id']}/comments"
    page = client.post(path, json={"target": "page", "documentId": doc["id"], "pageNo": 1, "level": "question",
                                   "shape": {"kind": "rect", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.1},
                                   "text": "Was bedeutet die Notiz am Rand?", "tags": ["Arzt", "Rand"]})  # fmt: skip
    assert page.status_code == 201, page.text
    point = client.post(
        path, json={"target": "trace", "traceId": trace["id"], "lead": "I", "fromMs": 2000, "text": "Zacke hier"}
    )
    assert point.status_code == 201 and point.json()["toMs"] == 2000 and point.json()["traceLabel"] == trace["label"]
    window = client.post(
        path,
        json={"target": "trace", "traceId": trace["id"], "fromMs": 1000, "toMs": 4000, "level": "interesting"},
    )
    assert window.status_code == 201
    whole = client.post(path, json={"text": "Ganzes EKG", "level": "flagged", "tags": ["arzt"]})
    assert whole.status_code == 201 and whole.json()["target"] == "exam"
    for bad in (
        {"target": "page", "pageNo": 1},
        {"target": "page", "documentId": doc["id"], "pageNo": 3},
        {"target": "trace", "traceId": "0" * 32},
        {"target": "trace", "traceId": trace["id"], "lead": "V7"},
        {"target": "trace", "traceId": trace["id"], "fromMs": 5000, "toMs": 1000},
        {"target": "trace", "traceId": trace["id"], "fromMs": 999999},
        {"kind": "ai", "text": "Erfundene KI-Antwort"},
    ):
        assert client.post(path, json=bad).status_code in (400, 404), bad
    everything = client.get(path).json()
    assert everything["total"] == 4
    assert [c["id"] for c in client.get(path, params={"target": "trace"}).json()["items"]] == [
        point.json()["id"],
        window.json()["id"],
    ]
    assert client.get(path, params={"level": "question"}).json()["items"][0]["id"] == page.json()["id"]
    assert client.get(path, params={"tag": "ARZT"}).json()["total"] == 2
    assert client.get(path, params={"q": "rand"}).json()["total"] == 1
    assert client.get(path, params={"documentId": doc["id"], "page_no": 1}).json()["total"] == 1
    tags = client.get(f"{ROOT}/comments/tags", params={"person_id": person["id"]}).json()
    assert tags[0] == {"tag": "Arzt", "count": 2}
    updated = client.patch(f"{ROOT}/comments/{point.json()['id']}", json={"toMs": 2500, "level": "flagged"})
    assert updated.status_code == 200 and updated.json()["toMs"] == 2500 and updated.json()["level"] == "flagged"
    assert client.patch(f"{ROOT}/comments/{point.json()['id']}", json={"fromMs": 3000}).status_code == 400
    moved = client.patch(f"{ROOT}/comments/{page.json()['id']}", json={"shape": {"kind": "point", "x": 0.5, "y": 0.5}})
    assert moved.json()["shape"] == {"kind": "point", "x": 0.5, "y": 0.5, "w": None, "h": None}
    assert client.get(ROOT, params={"person_id": person["id"]}).json()["items"][0]["commentCount"] == 4
    assert client.get(f"{ROOT}/{exam['id']}/traces").json()[0]["commentCount"] == 2

    # contracts: Thea (statements + facts without raw signals), search on comments, export, timeline
    thea = client.post(
        "/api/v1/thea/statements",
        json={
            "module": "ecg",
            "screen": "detail",
            "personId": person["id"],
            "selection": {"type": "ecg_exam", "id": exam["id"]},
        },
    ).json()["statements"]
    texts = " ".join(s["text"] for s in thea)
    assert (
        "1 Kurve gespeichert" in texts
        and "Signalanalyse" in texts
        and "4 Kommentare" in texts
        and "1 als Frage" in texts
    )
    hits = client.get("/api/v1/search", params={"q": "Notiz am Rand", "person_id": person["id"]}).json()["items"]
    assert any(h["id"] == exam["id"] and h["url"].endswith("?tab=comments") for h in hits)
    export = client.get("/api/v1/export", params={"person_id": person["id"]}).json()["modules"]["ecg"]
    assert len(export["ecg_trace"]) == 1 and len(export["ecg_comment"]) == 4
    timeline = client.get("/api/v1/timeline", params={"person_id": person["id"]}).json()["items"]
    assert any(e["summary"] == "Langzeit-EKG · 1 Kurve" for e in timeline)

    # deleting the trace removes its comments; deleting the exam removes everything else
    assert client.delete(f"{ROOT}/traces/{trace['id']}").status_code == 204
    assert client.get(path).json()["total"] == 2
    assert client.delete(f"{ROOT}/{exam['id']}").status_code == 204
    assert client.get(path).status_code == 404
    assert client.get(f"{ROOT}/comments/tags", params={"person_id": person["id"]}).json() == []
    assert client.get(f"/api/v1/documents/{doc['id']}").status_code == 200  # the original stays


def test_access_read_write(admin_client: TestClient, member_client: TestClient, grant, person: dict) -> None:
    exam = _exam(admin_client, person["id"])
    ecg = synthetic.synthetic_ecg(10, 512, 64)
    csv_bytes = synthetic.apple_health_csv(ecg.values).encode()
    trace = admin_client.post(
        f"{ROOT}/{exam['id']}/traces/smartwatch", files={"file": ("ecg.csv", csv_bytes, "text/csv")}
    ).json()
    comment = admin_client.post(f"{ROOT}/{exam['id']}/comments", json={"text": "Privat"}).json()
    reads = [
        f"{ROOT}/{exam['id']}/traces",
        f"{ROOT}/traces/{trace['id']}",
        f"{ROOT}/traces/{trace['id']}/data",
        f"{ROOT}/traces/{trace['id']}/analysis",
        f"{ROOT}/{exam['id']}/comments",
        f"{ROOT}/{exam['id']}/sources",
    ]
    for url in reads:
        assert member_client.get(url).status_code == 403, url
    assert member_client.get(f"{ROOT}/comments/tags", params={"person_id": person["id"]}).status_code == 403
    grant(person["id"], "read")
    for url in reads:
        assert member_client.get(url).status_code == 200, url
    writes = [
        member_client.post(f"{ROOT}/{exam['id']}/comments", json={"text": "x"}),
        member_client.patch(f"{ROOT}/comments/{comment['id']}", json={"text": "y"}),
        member_client.delete(f"{ROOT}/comments/{comment['id']}"),
        member_client.patch(f"{ROOT}/traces/{trace['id']}", json={"label": "z"}),
        member_client.delete(f"{ROOT}/traces/{trace['id']}"),
        member_client.post(f"{ROOT}/{exam['id']}/traces/smartwatch", files={"file": ("e.csv", csv_bytes, "text/csv")}),
        member_client.post(
            f"{ROOT}/import/smartwatch",
            data={"person_id": person["id"]},
            files={"file": ("e.csv", csv_bytes, "text/csv")},
        ),
    ]
    assert all(r.status_code == 403 for r in writes), [r.status_code for r in writes]
    grant(person["id"], "write")
    assert member_client.post(f"{ROOT}/{exam['id']}/comments", json={"text": "Jetzt erlaubt"}).status_code == 201
