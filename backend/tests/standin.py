"""Stand-in for a local OpenAI-compatible model server (LM Studio, Ollama) that answers from ``demo/golden``.

It lets the capture pipeline run end to end without a real model: upload a demo document, ``POST
/api/v1/capture/extract``, review, apply. Only synthetic demo data is involved.

* ``GET /v1/models`` -> ``{"data": [{"id": "standin-golden"}]}`` (the LM Studio inventory ``/api/v1/models`` is 404)
* ``POST /v1/chat/completions`` with ``response_format.json_schema.name`` = capture kind with ``_`` instead of ``.``
  (``labs_lab_report``) -> ``choices[0].message.content`` = JSON payload of that capture kind, built from the
  golden file of the matching demo document by a small translator per kind (golden fields are neutral).
* Which demo document?
  1. a forced choice (``POST /_standin/next {"file": "documents/labor-scan.pdf"}`` or :meth:`StandIn.force`),
     used once;
  2. text strategy (no images): the golden whose printed values occur most often in the prompt text;
  3. vision strategy (page images): the demo file whose 32×32 grey thumbnail is closest to the first image
     (robust against re-rendering and re-encoding by the app).
  Requests without a JSON schema (chat, vision OCR) get a short plain-text answer.

Run standalone (from ``backend/``)::

    py -3.12 -m uv run python -m tests.standin --port 18953

then add a provider ``openai_compatible`` with base URL ``http://127.0.0.1:18953/v1`` and model ``standin-golden``
(``supports_vision: true``). In tests use :class:`StandIn` as a context manager (free port, background thread).
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import re
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

log = logging.getLogger("standin")

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO_ROOT / "demo"
MODEL = "standin-golden"
THUMB = (32, 32)

Golden = dict[str, Any]
Target = dict[str, Any]


# --- golden -> capture payload translators ------------------------------------------------------------
def _de_date(iso: str | None) -> str | None:
    """``2026-03-12`` -> ``12.03.2026`` (how the demo documents print dates)."""
    if not iso or not re.match(r"^\d{4}-\d{2}-\d{2}$", iso):
        return iso or None
    return f"{iso[8:10]}.{iso[5:7]}.{iso[0:4]}"


def _opt(value: Any) -> Any:
    return None if value in ("", [], {}) else value


def labs_report(_golden: Golden, target: Target) -> dict[str, Any]:
    fields = target.get("fields", {})
    default_date = fields.get("documentDate")
    items = [
        {
            "raw_name": item["name"],
            "raw_value": item.get("value", ""),
            "raw_unit": _opt(item.get("unit")),
            "raw_reference": _opt(item.get("reference")),
            "raw_flag": _opt(item.get("flag")),
            "raw_date": _de_date(item.get("date") or default_date),
            "page_no": 1,
        }
        for item in target.get("items", [])
    ]
    return {"lab_name": fields.get("labName"), "reported_on": fields.get("reportDate"), "items": items}


def conditions_arztbrief(_golden: Golden, target: Target) -> dict[str, Any]:
    fields = target.get("fields", {})
    diagnoses = [
        {
            "text": item["name"],
            # as printed on the letter: code plus qualifier ("I10.90 G"); the schema derives the status from it
            "icd10_code": " ".join(p for p in (item.get("icd10"), item.get("certainty")) if p) or None,
        }
        for item in target.get("items", [])
    ]
    return {
        "document_date": fields.get("documentDate"),
        "provider_name": fields.get("provider"),
        "diagnoses": diagnoses,
    }


def allergies_pass(_golden: Golden, target: Target) -> dict[str, Any]:
    fields = target.get("fields", {})
    entries = [
        {
            "substance": item["substance"],
            "reaction": _opt(item.get("reaction")),
            "test_text": _opt(item.get("verification")),
            # the pass prints month/year only ("05/2019"); a date field cannot hold that -> left empty
            "recorded_on": item["since"] if len(item.get("since") or "") == 10 else None,
        }
        for item in target.get("items", [])
    ]
    return {"issued_on": fields.get("issueDate"), "issuer": fields.get("provider"), "entries": entries}


def immunizations_page(_golden: Golden, target: Target) -> dict[str, Any]:
    entries = [
        {
            "administered_on": _de_date(item.get("date")),
            "vaccine_name": item["product"],
            "batch": _opt(item.get("batch")),
            "provider_text": _opt(item.get("provider")),
            "targets_text": ", ".join(item.get("targets") or []) or None,
        }
        for item in target.get("items", [])
    ]
    return {"entries": entries}


PROCEDURE_KINDS = {"mrt": "mri", "mri": "mri", "ct": "ct", "roentgen": "xray", "xray": "xray", "sono": "ultrasound"}


def procedures_befund(_golden: Golden, target: Target) -> dict[str, Any]:
    fields = target.get("fields", {})
    return {
        "kind": PROCEDURE_KINDS.get(str(fields.get("procedureKind") or "").casefold()),
        "title": fields.get("title"),
        "performed_on": _de_date(fields.get("date")),
        "body_region": fields.get("region"),
        "provider_name": fields.get("provider"),
        "findings_summary": fields.get("impression"),
    }


def medications_plan(_golden: Golden, target: Target) -> dict[str, Any]:
    fields = target.get("fields", {})
    items = []
    for item in target.get("items", []):
        line: dict[str, Any] = {
            "name": item.get("tradeName") or item["name"],
            "ingredients": [{"name": item["name"], "strength": _opt(item.get("strength"))}],
            "strength": _opt(item.get("strength")),
            "form": _opt(item.get("form")),
            "form_code": _opt(item.get("formCode")),
            "pzn": _opt(item.get("pzn")),
            "morning": _opt(item.get("morning")),
            "midday": _opt(item.get("noon")),
            "evening": _opt(item.get("evening")),
            "night": _opt(item.get("night")),
            "dosage_text": _opt(item.get("dosageText")) or _opt(item.get("dosage")),
            "unit": _opt(item.get("unit")),
            "instructions": _opt(item.get("hint")),
            "reason": _opt(item.get("reason")),
            "section_title": _opt(item.get("section")),
            "as_needed": bool(item.get("asNeeded")),
        }
        items.append({k: v for k, v in line.items() if v is not None})
    issued = fields.get("issuedAt")
    return {"printed_at": issued[:10] if issued else None, "author_name": fields.get("issuer"), "items": items}


def pharmacy_package(_golden: Golden, target: Target) -> dict[str, Any]:
    fields = target.get("fields", {})
    quantity, unit = None, None
    match = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*(.*)$", str(fields.get("quantity") or ""))
    if match:
        quantity, unit = float(match.group(1).replace(",", ".")), match.group(2).strip() or None
    expiry = str(fields.get("expiry") or "")
    expiry_text = f"Verw. bis: {expiry[5:7]}/{expiry[0:4]}" if re.match(r"^\d{4}-\d{2}", expiry) else None
    return {
        "name": fields.get("name"),
        "pzn": fields.get("pzn"),
        "batch": fields.get("batch"),
        "expiry_text": expiry_text,
        "quantity": quantity,
        "unit": unit,
    }


Translator = Callable[[Golden, Target], dict[str, Any]]
# capture kind -> (golden target module, translator)
TRANSLATORS: dict[str, tuple[str, Translator]] = {
    "labs.lab_report": ("labs", labs_report),
    "conditions.arztbrief": ("conditions", conditions_arztbrief),
    "allergies.allergiepass": ("allergies", allergies_pass),
    "immunizations.impfbuch_page": ("immunizations", immunizations_page),
    "procedures.befund": ("procedures", procedures_befund),
    "medications.plan_photo": ("medications", medications_plan),
    "pharmacy.package_photo": ("pharmacy", pharmacy_package),
}


# Capture kinds without a demo document: a fixed synthetic answer for any page (invented values, as printed on a
# made-up hearing test printout; only for trying the flow). The made-up printout has a table for air conduction
# only; bone conduction is "read from the chart", so the review shows both kinds of values.
SYNTHETIC_PAYLOADS: dict[str, dict[str, Any]] = {
    "procedures.hearing": {
        "performed_on": None,
        "provider_name": "HNO-Praxis Beispielstadt (fiktiv)",
        "audiogram": [
            {"ear": ear, "conduction": "air", "frequency_hz": hz, "db_hl": db}
            for ear, values in (("right", (10, 10, 15, 15, 20, 30, 35)), ("left", (5, 10, 10, 15, 25, 40, 45)))
            for hz, db in zip((250, 500, 1000, 2000, 4000, 6000, 8000), values, strict=True)
        ]
        + [
            {"ear": ear, "conduction": "bone", "frequency_hz": hz, "db_hl": db, "from_chart": True}
            for ear, values in (("right", (5, 10, 15, 20)), ("left", (5, 10, 20, 35)))
            for hz, db in zip((500, 1000, 2000, 4000), values, strict=True)
        ],
        "teoae": [
            {"ear": "right", "reproducibility_pct": 86, "snr_db": 9.5, "stability_pct": 93, "peak_db": 81.5},
            {"ear": "left", "reproducibility_pct": 71, "snr_db": 6.0, "stability_pct": 88, "peak_db": "79,0 dB"},
        ],
        # rows of the caloric table as printed: "LU 44° R", "LU 44° L", "LU 30° L", "LU 30° R"
        "caloric": [
            {"ear": ear, "temperature_c": temperature, "medium": "LU", "direction": direction, "beats": beats}
            | {"glp_deg_per_second": glp, "time_s": seconds}
            for ear, temperature, direction, beats, glp, seconds in (
                ("R", "44°", "R", 41, 16.5, 92),
                ("L", "44°", "L", "-37", "-11,5", 85),
                ("L", "30°", "R", 33, 12.0, 78),
                ("R", "30°", "L", -39, -14.0, 88),
            )
        ],
        "caloric_summary": {
            "spontaneous": {
                "direction": "L",
                "beats": 4,
                "glp_deg_per_second": -1.5,
                "time_s": 30,
                "considered": "Nicht berücksichtigt",
            },
            "side_difference": {"beats": 6, "glp": "11,2", "time_s": None},
            "directional_preponderance": {"beats": 4, "glp": "9,5", "time_s": None},
        },
    }
}


# --- matching ---------------------------------------------------------------------------------------
def _norm(text: str) -> str:
    """Case- and space-insensitive text with single spaces (matching works on word boundaries)."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _needles(target: Target) -> list[str]:
    """Strings of a golden target that are printed on its document (for text matching; dates as printed)."""
    out: list[str] = []
    for value in target.get("fields", {}).values():
        if isinstance(value, str) and len(value) >= 3:
            out.append((_de_date(value[:10]) or value) if re.match(r"^\d{4}-\d{2}-\d{2}", value) else value)
    for item in target.get("items", []):
        for key in ("name", "tradeName", "value", "icd10", "batch", "substance", "product", "pzn"):
            value = item.get(key)
            if isinstance(value, str) and len(value) >= 2:
                out.append(value)
    return list(dict.fromkeys(_norm(n) for n in out if n))  # unique: repeated names must not outweigh


def _fingerprint(image: Any) -> list[int]:
    small = image.convert("L").resize(THUMB)
    flat = getattr(small, "get_flattened_data", None) or small.getdata  # Pillow >= 12.1 renamed it
    return [int(v) for v in flat()]


def _file_fingerprint(path: Path) -> list[int] | None:
    from PIL import Image

    try:
        if path.suffix.lower() == ".pdf":
            import pypdfium2

            pdf = pypdfium2.PdfDocument(str(path))
            try:
                return _fingerprint(pdf[0].render(scale=1).to_pil())
            finally:
                pdf.close()
        with Image.open(path) as image:
            return _fingerprint(image)
    except Exception:  # unreadable demo file: never matched by image
        return None


@dataclass
class Case:
    file: str  # relative to demo/, e.g. "documents/labor-scan.pdf"
    golden: Golden
    targets: dict[str, Target]  # module -> target
    needles: dict[str, list[str]] = field(default_factory=dict)
    fingerprint: list[int] | None = None


def load_cases(demo_dir: Path = DEMO_DIR) -> list[Case]:
    cases: list[Case] = []
    for path in sorted((demo_dir / "golden").glob("*.json")):
        golden = json.loads(path.read_text(encoding="utf-8"))
        targets = {t.get("module"): t for t in golden.get("targets", []) if t.get("module")}
        if not targets or not golden.get("file"):
            continue
        case = Case(file=golden["file"], golden=golden, targets=targets)
        case.needles = {module: _needles(target) for module, target in targets.items()}
        case.fingerprint = _file_fingerprint(demo_dir / golden["file"])
        cases.append(case)
    return cases


def _distance(a: list[int], b: list[int]) -> int:
    return sum(abs(x - y) for x, y in zip(a, b, strict=False))


class GoldenModel:
    """Chooses the demo document for a request and builds the payload of the requested capture kind."""

    def __init__(self, demo_dir: Path = DEMO_DIR) -> None:
        self.cases = load_cases(demo_dir)
        self.forced: list[str] = []
        self.log: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    def force(self, file: str) -> None:
        with self.lock:
            self.forced.append(file)

    def _candidates(self, module: str) -> list[Case]:
        return [c for c in self.cases if module in c.targets]

    def choose(self, kind: str, text: str, images: list[bytes]) -> tuple[Case, str]:
        module, _translator = TRANSLATORS[kind]
        candidates = self._candidates(module)
        with self.lock:
            forced = self.forced.pop(0) if self.forced else None
        if forced:
            case = next((c for c in candidates if c.file == forced or c.file.endswith("/" + forced)), None)
            if case is None:
                raise LookupError(f"forced file {forced} has no {module} target")
            return case, "forced"
        # The page images go along whenever the model reads images, together with the page text: a document
        # whose printed values are in the text is recognised by them; a scan (no text) by its page image.
        # most printed values found wins (share of found values breaks ties); at least half must be found
        haystack = _norm(text)
        best: tuple[int, float, Case | None] = (0, 0.0, None)
        for case in candidates:
            needles = case.needles.get(module) or []
            found = sum(1 for n in needles if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", haystack))
            share = found / len(needles) if needles else 0.0
            if share >= 0.5 and (found, share) > best[:2]:
                best = (found, share, case)
        if best[2] is not None:
            return best[2], "text"
        if images:
            from PIL import Image

            with Image.open(io.BytesIO(images[0])) as image:
                probe = _fingerprint(image)
            scored = [(_distance(probe, c.fingerprint), c) for c in candidates if c.fingerprint is not None]
            if scored:
                return min(scored, key=lambda pair: pair[0])[1], "vision"
        raise LookupError(f"no demo document matches this {kind} request")

    def answer(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        model = str(body.get("model") or MODEL)
        schema = (body.get("response_format") or {}).get("json_schema") or {}
        kind = str(schema.get("name") or "").replace("_", ".", 1)
        text_parts: list[str] = []
        images: list[bytes] = []
        for message in body.get("messages") or []:
            content = message.get("content")
            if isinstance(content, str):
                text_parts.append(content)
            elif isinstance(content, list):
                for part in content:
                    if part.get("type") == "text":
                        text_parts.append(str(part.get("text") or ""))
                    elif part.get("type") == "image_url":
                        url = str((part.get("image_url") or {}).get("url") or "")
                        if "," in url:
                            images.append(base64.b64decode(url.split(",", 1)[1]))
        if kind in SYNTHETIC_PAYLOADS:
            self.log.append({"kind": kind, "file": None, "strategy": "synthetic"})
            return 200, _completion(model, json.dumps(SYNTHETIC_PAYLOADS[kind], ensure_ascii=False))
        if kind not in TRANSLATORS:
            reply = "Stand-in: keine Antwort ohne Erfassungs-Schema."
            self.log.append({"kind": kind or None, "file": None, "strategy": "chat"})
            return 200, _completion(model, reply)
        try:
            case, how = self.choose(kind, "\n".join(text_parts), images)
        except LookupError as exc:
            self.log.append({"kind": kind, "file": None, "strategy": "error"})
            return 422, {"error": {"message": str(exc), "type": "invalid_request_error"}}
        module, translator = TRANSLATORS[kind]
        payload = translator(case.golden, case.targets[module])
        self.log.append({"kind": kind, "file": case.file, "strategy": how})
        log.info("stand-in answered %s from %s (%s)", kind, case.file, how)
        return 200, _completion(model, json.dumps(payload, ensure_ascii=False))


def _completion(model: str, content: str) -> dict[str, Any]:
    return {
        "id": "chatcmpl-standin",
        "object": "chat.completion",
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


# --- HTTP ---------------------------------------------------------------------------------------------
def _handler(model: GoldenModel) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "standin/1"

        def log_message(self, format: str, *args: Any) -> None:
            log.debug(format, *args)

        def _json(self, status: int, data: Any) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length) or b"{}")
            return data if isinstance(data, dict) else {}

        def do_GET(self) -> None:
            if self.path.rstrip("/") in ("/v1/models", "/models"):
                self._json(200, {"object": "list", "data": [{"id": MODEL, "object": "model"}]})
            elif self.path.rstrip("/") == "/_standin/log":
                self._json(200, model.log)
            else:
                self._json(404, {"error": {"message": "not found"}})

        def do_POST(self) -> None:
            try:
                body = self._body()
            except ValueError:
                self._json(400, {"error": {"message": "invalid JSON"}})
                return
            path = self.path.rstrip("/")
            if path in ("/v1/chat/completions", "/chat/completions"):
                status, data = model.answer(body)
                self._json(status, data)
            elif path == "/_standin/next":
                model.force(str(body.get("file") or ""))
                self._json(200, {"ok": True})
            else:
                self._json(404, {"error": {"message": "not found"}})

    return Handler


class StandIn:
    """``with StandIn() as standin: standin.base_url`` - a stand-in model server on a free loopback port."""

    def __init__(self, port: int = 0, demo_dir: Path = DEMO_DIR) -> None:
        self.model = GoldenModel(demo_dir)
        self.server = ThreadingHTTPServer(("127.0.0.1", port), _handler(self.model))
        self.thread = threading.Thread(target=self.server.serve_forever, name="standin", daemon=True)

    @property
    def port(self) -> int:
        return int(self.server.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    @property
    def log(self) -> list[dict[str, Any]]:
        return self.model.log

    def force(self, file: str) -> None:
        self.model.force(file)

    def start(self) -> StandIn:
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def __enter__(self) -> StandIn:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenAI-compatible stand-in that answers from demo/golden")
    parser.add_argument("--port", type=int, default=18953)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    standin = StandIn(args.port)
    print(f"stand-in model server on {standin.base_url} (model {MODEL})", flush=True)
    try:
        standin.server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        standin.server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
