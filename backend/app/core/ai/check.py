"""„Modell prüfen“ (Provider-Oberflaeche ``modell_pruefen`` / ``compatibility``): what a provider + model really does -
measured, never inferred from the model name.

Steps (each one request, run one after another so the UI can show progress):

``reachable``  the model list answers (no content leaves); is the model listed, loaded (LM Studio/Ollama)?
``answer``     the model answers a trivial prompt ("bereit") - latency and tokens are measured
``json``       structured output: a tiny JSON schema (7 + 5) - native ``json_schema`` or, locally, the schema in the
               prompt as fallback (reported which one worked)
``vision``     a generated test image with the number 4711 - can the model read it?

No health data: every prompt and the image are fixed synthetic content defined here. Cloud providers only run the
content steps from confirmed egress previews (one per step, ``purpose="ai.model_check"``), and "Nur lokal" blocks
them like any other cloud call. The result (no content, only status, codes, durations, token counts and short model
answers to the synthetic prompts) is stored on the provider (``check_json``); a measured vision result decides
whether tasks that need images may use the model.
"""

from __future__ import annotations

import base64
import io
import re
import time
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.core.ai import egress
from app.core.ai.contract import AiChatResult, AiExtractResult, AiImage, AiMessage, AiRequest, ProviderError
from app.core.ai.models import AiEgress, AiProviderConfig
from app.core.ai.providers import HttpProvider
from app.db import utcnow

PURPOSE = "ai.model_check"
Step = Literal["reachable", "answer", "json", "vision"]
STEPS: tuple[Step, ...] = ("reachable", "answer", "json", "vision")
CONTENT_STEPS: tuple[Step, ...] = ("answer", "json", "vision")
PROBE_NUMBER = "4711"
ANSWER_WORD = "bereit"
JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"ergebnis": {"type": "integer"}, "sicher": {"type": "boolean"}},
    "required": ["ergebnis", "sicher"],
    "additionalProperties": False,
}
VISION_REJECTED = frozenset({"no_vision", "http_400", "http_415", "http_422", "stream_error"})
_SNIPPET = 80


def probe_image() -> AiImage:
    """A small generated image with a number - never a document."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (360, 160), "white")
    try:
        font: Any = ImageFont.load_default(size=96)
    except TypeError:  # pragma: no cover - very old Pillow
        font = ImageFont.load_default()
    ImageDraw.Draw(image).text((40, 20), PROBE_NUMBER, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return AiImage(mime="image/png", data_base64=base64.b64encode(buffer.getvalue()).decode("ascii"), label="Testbild")


def step_request(step: Step) -> AiRequest:
    if step == "answer":
        return AiRequest(
            system="Du hilfst beim Prüfen einer Verbindung. Antworte knapp.",
            messages=[AiMessage(role="user", content=f"Antworte nur mit dem Wort: {ANSWER_WORD}")],
        )
    if step == "json":
        return AiRequest(
            task="extract",
            system="Du hilfst beim Prüfen einer Verbindung.",
            messages=[
                AiMessage(
                    role="user",
                    content="Rechne 7 plus 5. Gib das Ergebnis im Feld ergebnis zurück und im Feld sicher, ob du "
                    "dir sicher bist.",
                )
            ],
            output_schema=JSON_SCHEMA,
            schema_name="modellpruefung",
        )
    if step == "vision":
        return AiRequest(
            task="vision",
            system="Antworte knapp.",
            messages=[AiMessage(role="user", content="Welche Zahl steht im Bild? Antworte nur mit der Zahl.")],
            images=[probe_image()],
        )
    raise ValueError(f"step {step} sends no content")


def probe_provider(provider: HttpProvider, model: str | None, step: Step) -> HttpProvider:
    """The provider set up for one probe: the checked model, images allowed for the vision step."""
    if model and model != provider.model:
        provider.model = model
        provider.vision_model = None  # another model is checked: it answers the image itself
    if step == "vision":
        provider.supports_vision = True
    return provider


def _snippet(text: str | None) -> str | None:
    if not text:
        return None
    clean = " ".join(text.split())
    return clean[:_SNIPPET] + ("…" if len(clean) > _SNIPPET else "")


def _result(
    step: Step,
    status: str,
    *,
    started: float,
    code: str | None = None,
    message: str | None = None,
    detail: str | None = None,
    answer: str | None = None,
    usage: Any = None,
) -> dict[str, Any]:
    return {
        "step": step,
        "status": status,  # ok | warn | failed | skipped
        "code": code,
        "message": message,
        "detail": detail,
        "answer": _snippet(answer),
        "durationMs": int((time.monotonic() - started) * 1000),
        "inputTokens": getattr(usage, "input_tokens", None),
        "outputTokens": getattr(usage, "output_tokens", None),
        "reasoningTokens": getattr(usage, "reasoning_tokens", None),
    }


async def check_reachable(provider: HttpProvider, model: str) -> dict[str, Any]:
    started = time.monotonic()
    try:
        listing = await provider.model_listing()
    except ProviderError as exc:
        return _result("reachable", "failed", started=started, code=exc.code, message=exc.message)
    found = next((m for m in listing.models if m.id == model), None)
    if found is None:
        base = model.split("@")[0]
        found = next((m for m in listing.models if m.id.split("@")[0] == base), None)
    count = len([m for m in listing.models if m.chat_capable])
    if listing.models and found is None:
        return _result("reachable", "warn", started=started, code="model_missing", detail=str(count))
    if found is not None and found.loaded is False:
        return _result("reachable", "warn", started=started, code="not_loaded", detail=str(count))
    return _result("reachable", "ok", started=started, detail=str(count))


def evaluate(step: Step, result: AiChatResult | AiExtractResult, started: float, mode: str | None) -> dict[str, Any]:
    if step == "answer":
        text = result.text if isinstance(result, AiChatResult) else str(result.data)
        ok = ANSWER_WORD in text.lower()
        return _result(
            step,
            "ok" if ok else "warn",
            started=started,
            code=None if ok else "unexpected_answer",
            answer=text,
            usage=result.usage,
        )
    if step == "json":
        if not isinstance(result, AiExtractResult):
            return _result(step, "failed", started=started, code="invalid_json", usage=result.usage)
        value = result.data.get("ergebnis")
        ok = value == 12 or value == "12"
        return _result(
            step,
            "ok" if ok else "warn",
            started=started,
            code=None if ok else "wrong_value",
            detail=mode,
            answer=result.raw_text,
            usage=result.usage,
        )
    text = result.text if isinstance(result, AiChatResult) else str(result.data)
    seen = PROBE_NUMBER in re.sub(r"[^0-9]", "", text)
    return _result(
        step,
        "ok" if seen else "failed",
        started=started,
        code=None if seen else "not_read",
        answer=text,
        usage=result.usage,
    )


def _error(step: Step, exc: ProviderError, started: float) -> dict[str, Any]:
    return _result(step, "failed", started=started, code=exc.code, message=exc.message)


async def run_local_step(provider: HttpProvider, step: Step) -> dict[str, Any]:
    """One content step against a local provider (direct, no preview needed)."""
    request = step_request(step)
    started = time.monotonic()
    mode: str | None = None
    try:
        if step == "json":
            try:
                result = await provider.send(provider.prepare(request))
                mode = "native"
            except ProviderError as exc:
                if exc.code not in ("http_400", "http_422", "invalid_json", "reasoning_rejected"):
                    raise
                result = await provider.send(provider.prepare(request, native_schema=False))
                mode = "prompt"
        else:
            result = await provider.send(provider.prepare(request))
    except ProviderError as exc:
        return _error(step, exc, started)
    return evaluate(step, result, started, mode)


async def run_egress_step(session: Session, row: AiEgress, step: Step) -> dict[str, Any]:
    """One content step from a confirmed egress preview (cloud): exactly the stored body is sent."""
    started = time.monotonic()
    try:
        result = await egress.send(session, row)
    except ProviderError as exc:
        return _error(step, exc, started)
    return evaluate(step, result, started, "native" if step == "json" else None)


def merge(config: AiProviderConfig, model: str, results: list[dict[str, Any]], *, fresh: bool) -> dict[str, Any]:
    """Merge step results into the stored check (a run starting with ``reachable`` or another model starts over)."""
    previous = config.check_json if isinstance(config.check_json, dict) else {}
    vision_model = config.vision_model if model == config.model and config.vision_model else model
    if fresh or previous.get("model") != model:
        previous = {}
    steps = dict(previous.get("steps") or {})
    for result in results:
        steps[result["step"]] = result
    check: dict[str, Any] = {
        "model": model,
        "visionModel": vision_model,
        "checkedAt": utcnow().isoformat().replace("+00:00", "Z"),
        "steps": steps,
        "vision": previous.get("vision"),
        "structured": previous.get("structured"),
    }
    vision = steps.get("vision")
    if vision is not None:
        if vision["status"] == "ok":
            check["vision"] = True
        elif vision["code"] == "not_read" or vision["code"] in VISION_REJECTED:
            check["vision"] = False
        else:
            check["vision"] = None  # unreachable, timeout ...: not measured
    json_step = steps.get("json")
    if json_step is not None:
        check["structured"] = json_step.get("detail") if json_step["status"] == "ok" else None
    reachable = steps.get("reachable")
    if reachable is not None:
        config.last_test_at, config.last_test_ok = utcnow(), reachable["status"] != "failed"
    config.check_json = check
    return check
