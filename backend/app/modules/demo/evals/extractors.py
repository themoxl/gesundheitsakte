"""Where predictions come from.

* :class:`ApiExtractor` drives the documented HTTP API (architecture.md §3.3): upload the document
  (``POST /api/v1/documents``), wait for text extraction, ``POST /api/v1/capture/extract`` with
  ``{documentId, kind}``, poll ``GET /api/v1/capture/{id}`` until the capture is in ``review``.
  It works with any ``httpx.Client`` - a real server (``--provider http``) or an in-process app with a
  temporary DATA_DIR (``--provider inprocess``, the default, via Starlette's TestClient).
* :class:`ReplayExtractor` re-scores predictions saved by an earlier run (``--provider replay``).
* Tests plug in their own fake (anything with ``schemas()`` and ``extract()``).
"""

from __future__ import annotations

import json
import logging
import secrets
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.modules.demo.evals.golden import EvalCase, Target

log = logging.getLogger(__name__)

DONE_STATES = frozenset({"review", "applied", "discarded"})
DOCUMENT_KINDS_FALLBACK = "other"


@dataclass
class Prediction:
    status: str  # ok | error | not_implemented | no_schema | timeout | missing
    capture_kind: str | None = None
    payload: dict[str, Any] | None = None
    capture_status: str | None = None
    method: str | None = None
    model: str | None = None
    text_source: str | None = None
    duration_ms: int = 0
    error: str | None = None  # error code / exception type - never values

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "captureKind": self.capture_kind,
            "captureStatus": self.capture_status,
            "method": self.method,
            "model": self.model,
            "textSource": self.text_source,
            "durationMs": self.duration_ms,
            "error": self.error,
            "payload": self.payload,
        }


class Extractor(Protocol):
    name: str

    def schemas(self) -> list[dict[str, Any]] | None:
        """Capture schema infos (``kind``, ``module``, ``documentKinds``, ``jsonSchema``) or ``None``."""
        ...

    def extract(self, case: EvalCase, target: Target, capture_kind: str) -> Prediction: ...


def _error_code(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        return f"http_{response.status_code}"
    if isinstance(detail, dict) and isinstance(detail.get("code"), str):
        return f"http_{response.status_code}:{detail['code']}"
    return f"http_{response.status_code}"


@dataclass
class ApiExtractor:
    client: httpx.Client
    person_ids: dict[str, str] = field(default_factory=dict)  # demo person key -> person id
    default_person_id: str | None = None
    run_jobs: Callable[[], object] | None = None  # in-process: run due jobs synchronously
    timeout: float = 600.0
    poll_interval: float = 1.0
    name: str = "api"
    _documents: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    _schemas: list[dict[str, Any]] | None = None

    def schemas(self) -> list[dict[str, Any]] | None:
        if self._schemas is None:
            response = self.client.get("/api/v1/capture/schemas")
            response.raise_for_status()
            self._schemas = list(response.json())
        return self._schemas

    def _wait(
        self, fetch: Callable[[], dict[str, Any]], done: Callable[[dict[str, Any]], bool]
    ) -> dict[str, Any] | None:
        deadline = time.monotonic() + self.timeout
        while True:
            if self.run_jobs is not None:
                self.run_jobs()
            data = fetch()
            if done(data):
                return data
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.05 if self.run_jobs is not None else self.poll_interval)

    def _person_for(self, case: EvalCase) -> str:
        person_id = self.person_ids.get(case.person or "") or self.default_person_id
        if not person_id:
            raise RuntimeError("no person for this case (use --person-id)")
        return person_id

    def document(self, case: EvalCase) -> tuple[str, str | None]:
        """Upload once per case; returns ``(document_id, text_source)``."""
        if case.case_id in self._documents:
            return self._documents[case.case_id]
        mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(
            case.path.suffix.lower(), "application/octet-stream"
        )
        with case.path.open("rb") as handle:
            response = self.client.post(
                "/api/v1/documents",
                data={"person_id": self._person_for(case), "kind": case.document_kind, "title": f"Eval {case.case_id}"},
                files={"file": (case.path.name, handle, mime)},
            )
        if response.status_code == 422:  # unknown document kind for this server -> "other"
            with case.path.open("rb") as handle:
                response = self.client.post(
                    "/api/v1/documents",
                    data={"person_id": self._person_for(case), "kind": DOCUMENT_KINDS_FALLBACK},
                    files={"file": (case.path.name, handle, mime)},
                )
        if response.status_code not in (200, 201):
            raise RuntimeError(f"upload failed ({_error_code(response)})")
        document_id = response.json()["document"]["id"]

        def fetch() -> dict[str, Any]:
            result = self.client.get(f"/api/v1/documents/{document_id}")
            result.raise_for_status()
            return result.json()

        data = self._wait(fetch, lambda d: d.get("status") in ("ready", "error"))
        text_source = data.get("textSource") if data else None
        self._documents[case.case_id] = (document_id, text_source)
        return document_id, text_source

    def extract(self, case: EvalCase, target: Target, capture_kind: str) -> Prediction:
        started = time.monotonic()
        try:
            document_id, text_source = self.document(case)
        except (RuntimeError, httpx.HTTPError) as exc:
            return Prediction(
                "error", capture_kind, error=str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            )
        response = self.client.post("/api/v1/capture/extract", json={"documentId": document_id, "kind": capture_kind})
        if response.status_code == 501:
            return Prediction("not_implemented", capture_kind, text_source=text_source, error="http_501")
        if response.status_code not in (200, 201, 202):
            return Prediction("error", capture_kind, text_source=text_source, error=_error_code(response))
        capture = response.json()
        capture_id = capture["id"]

        def fetch() -> dict[str, Any]:
            result = self.client.get(f"/api/v1/capture/{capture_id}")
            result.raise_for_status()
            return result.json()

        if capture.get("status") not in DONE_STATES | {"error"}:
            waited = self._wait(fetch, lambda c: c.get("status") in DONE_STATES | {"error"})
            if waited is None:
                return Prediction(
                    "timeout",
                    capture_kind,
                    text_source=text_source,
                    error="timeout",
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            capture = waited
        prediction = Prediction(
            "ok" if capture.get("status") in DONE_STATES else "error",
            capture_kind,
            payload=capture.get("payload") or {},
            capture_status=capture.get("status"),
            method=capture.get("method"),
            model=capture.get("model"),
            text_source=text_source,
            duration_ms=int((time.monotonic() - started) * 1000),
            error=None if capture.get("status") in DONE_STATES else (capture.get("error") or "capture_error")[:200],
        )
        return prediction


@dataclass
class ReplayExtractor:
    """Predictions saved by a previous run: ``<dir>/predictions/<case_id>/<target_id>.json``."""

    directory: Path
    name: str = "replay"

    def schemas(self) -> list[dict[str, Any]] | None:
        return None

    def extract(self, case: EvalCase, target: Target, capture_kind: str) -> Prediction:
        base = self.directory / "predictions" if (self.directory / "predictions").is_dir() else self.directory
        path = base / case.case_id / f"{target.id}.json"
        if not path.is_file():
            return Prediction("missing", capture_kind, error="no saved prediction")
        data = json.loads(path.read_text(encoding="utf-8"))
        return Prediction(
            str(data.get("status") or "ok"),
            data.get("captureKind") or capture_kind,
            payload=data.get("payload"),
            capture_status=data.get("captureStatus"),
            method=data.get("method"),
            model=data.get("model"),
            text_source=data.get("textSource"),
            duration_ms=int(data.get("durationMs") or 0),
            error=data.get("error"),
        )


# --- clients ---------------------------------------------------------------------------------------
@contextmanager
def inprocess_client(
    settings_json: dict[str, Any] | None = None,
    persons: list[str] | None = None,
    ai_provider: dict[str, Any] | None = None,
) -> Iterator[tuple[httpx.Client, dict[str, str], Callable[[], object]]]:
    """A fresh app with a temporary DATA_DIR (outside the repo, deleted afterwards), logged in as admin.

    Yields ``(client, person ids by demo key, run_jobs)``. ``settings_json`` is applied with
    ``set_setting`` (e.g. ``ai.local_only``); ``ai_provider`` is a ``POST /api/v1/ai/providers`` body (camelCase)
    that becomes the default AI provider (providers live in their own table, not in settings).
    """
    from fastapi.testclient import TestClient

    from app.config import Settings, ensure_outside_repo
    from app.core.settings.service import set_setting
    from app.main import create_app
    from app.modules.demo.family import FAMILY

    origin = "http://127.0.0.1:8000"
    tmp = Path(tempfile.mkdtemp(prefix="ga-eval-"))
    try:
        ensure_outside_repo(tmp)
        settings = Settings(data_dir=tmp / "data", worker_enabled=False, secret_key=secrets.token_hex(32))
        app = create_app(settings)
        with TestClient(app, base_url=origin, headers={"Origin": origin}) as client:
            password = secrets.token_urlsafe(16)
            response = client.post("/api/v1/auth/setup", json={"username": "eval", "password": password})
            response.raise_for_status()
            if settings_json:
                with app.state.db.session() as session:
                    for key, value in settings_json.items():
                        set_setting(session, key, value)
                    session.commit()
            if ai_provider:
                created_provider = client.post("/api/v1/ai/providers", json={"isDefault": True, **ai_provider})
                if created_provider.status_code != 201:
                    raise RuntimeError(f"AI provider rejected ({_error_code(created_provider)})")
            person_ids: dict[str, str] = {}
            wanted = set(persons or [])
            for person in FAMILY:
                if wanted and person.key not in wanted:
                    continue
                created = client.post(
                    "/api/v1/persons",
                    json={
                        "displayName": person.display_name,
                        "birthDate": person.birth_date.isoformat(),
                        "sexForReference": person.sex_for_reference,
                    },
                )
                created.raise_for_status()
                person_ids[person.key] = created.json()["id"]
            yield client, person_ids, app.state.job_runner.run_until_idle
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@contextmanager
def http_client(url: str, username: str, password: str, timeout: float = 120.0) -> Iterator[httpx.Client]:
    """Logged-in client for a running server (sends a matching ``Origin`` header)."""
    origin = url.rstrip("/")
    with httpx.Client(base_url=origin, headers={"Origin": origin}, timeout=timeout, follow_redirects=False) as client:
        response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
        if response.status_code != 200:
            raise RuntimeError(f"login failed ({_error_code(response)})")
        yield client
