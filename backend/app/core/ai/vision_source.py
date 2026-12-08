"""Text source "vision" (priority 80, docs/architecture.md §3.3): a **local** vision model transcribes scanned
pages during ``documents.process`` so scans get searchable text and the ``value_in_text`` check works.

Off by default (global setting ``ai.vision_ocr``). Uses the provider of the task ``ocr`` (Einstellungen › KI ›
"Texterkennung", falls back to ``vision``). Never uses a cloud provider - background processing has no egress
preview, so only a local (loopback/LAN) vision provider qualifies. No word boxes (the model returns text).

Pages are transcribed concurrently up to the provider's "parallel requests" (default 1 for local servers): the
per-provider gate in ``HttpProvider.send`` decides how many run at once.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging

from app.core.ai.contract import AiChatResult, AiExtractResult, AiImage, AiMessage, AiRequest, ProviderError
from app.core.ai.providers import HttpProvider
from app.core.ai.service import build_provider, config_for
from app.core.documents.contract import PageText, TextExtraction, TextSourceInput, TextSourceUnavailable
from app.core.settings.service import get_setting
from app.db import Database

log = logging.getLogger(__name__)

SETTING = "ai.vision_ocr"
MAX_PAGES = 20
PROMPT = (
    "Transkribiere den gesamten Text dieser Dokumentseite wörtlich, Zeile für Zeile, in Lesereihenfolge. "
    "Tabellen als Zeilen mit Leerzeichen zwischen den Spalten. Nichts weglassen, nichts ergänzen, nichts erklären."
)


class VisionTextSource:
    name = "vision"
    priority = 80

    def __init__(self) -> None:
        self.db: Database | None = None

    def bind(self, db: Database) -> None:
        self.db = db

    def _provider(self) -> HttpProvider | None:
        if self.db is None:
            return None
        with self.db.session() as session:
            if not get_setting(session, SETTING):
                return None
            config = config_for(session, "ocr")
            if config is None or not config.is_local:
                return None
            return build_provider(session, config, purpose="vision_ocr", log_usage=False)

    def supports(self, doc: TextSourceInput) -> bool:
        return doc.page_count > 0 and self._provider() is not None

    def extract(self, doc: TextSourceInput) -> TextExtraction | None:
        provider = self._provider()
        if provider is None or not provider.supports_vision:
            raise TextSourceUnavailable
        count = min(doc.page_count, MAX_PAGES)
        batch = max(1, provider.parallel_requests)
        results: list[AiChatResult | AiExtractResult] = []
        try:
            for first in range(1, count + 1, batch):  # only as many rendered pages in memory as run at once
                requests = [self._page_request(doc, n) for n in range(first, min(count, first + batch - 1) + 1)]
                results.extend(asyncio.run(_transcribe(provider, requests)))
        except ProviderError as exc:
            log.info("Vision text source unavailable (%s)", exc.code)
            raise TextSourceUnavailable from exc
        pages = [
            PageText(page_no=n, text=("" if isinstance(r, AiExtractResult) else r.text).strip())
            for n, r in enumerate(results, start=1)
        ]
        return TextExtraction(source="vision", pages=pages, model=provider.vision_model or provider.model)

    @staticmethod
    def _page_request(doc: TextSourceInput, page_no: int) -> AiRequest:
        from PIL import Image

        path = doc.render_page(page_no, 150)
        with Image.open(path) as image:
            image.thumbnail((1600, 1600))
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, "PNG")
        return AiRequest(
            task="vision",
            messages=[AiMessage(role="user", content=PROMPT)],
            images=[AiImage(data_base64=base64.b64encode(buffer.getvalue()).decode("ascii"), label=f"Seite {page_no}")],
            max_tokens=4096,
        )


async def _transcribe(provider: HttpProvider, requests: list[AiRequest]) -> list[AiChatResult | AiExtractResult]:
    """A batch of pages at once; the provider gate lets ``parallel_requests`` of them run at the same time (also
    counting requests from other threads)."""
    return list(await asyncio.gather(*(provider.run(request) for request in requests)))


vision_source = VisionTextSource()
