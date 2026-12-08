"""Backend translations (de/en) for texts the server generates (Thea statements, summaries, exports).

Each plugin package may contain ``i18n/de.json`` and ``i18n/en.json`` (nested objects are flattened to
dotted keys). Usage::

    from app.i18n import translator
    t = translator(__package__)          # e.g. "app.modules.labs"
    t("thea.last_value", "de", value=format_number(5.9, "de"), date=format_date(d, "de"))

Placeholders use ``str.format`` syntax. Missing keys fall back to German, then to the key itself.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from functools import cache
from importlib import resources
from typing import Any
from zoneinfo import ZoneInfo

SUPPORTED_LANGS = ("de", "en")
DEFAULT_LANG = "de"
DISPLAY_TZ = ZoneInfo("Europe/Berlin")


def normalize_lang(lang: str | None) -> str:
    if not lang:
        return DEFAULT_LANG
    short = lang.split("-")[0].split("_")[0].lower()
    return short if short in SUPPORTED_LANGS else DEFAULT_LANG


def _flatten(prefix: str, value: Any, out: dict[str, str]) -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            _flatten(f"{prefix}.{key}" if prefix else str(key), inner, out)
    else:
        out[prefix] = str(value)


class Translator:
    def __init__(self, package: str) -> None:
        self.package = package
        self.tables: dict[str, dict[str, str]] = {}
        for lang in SUPPORTED_LANGS:
            table: dict[str, str] = {}
            try:
                text = resources.files(package).joinpath("i18n", f"{lang}.json").read_text(encoding="utf-8")
            except (FileNotFoundError, ModuleNotFoundError, NotADirectoryError):
                text = "{}"
            _flatten("", json.loads(text), table)
            self.tables[lang] = table

    def __call__(self, key: str, lang: str | None = DEFAULT_LANG, **params: Any) -> str:
        lang = normalize_lang(lang)
        template = self.tables.get(lang, {}).get(key) or self.tables[DEFAULT_LANG].get(key) or key
        try:
            return template.format(**params)
        except (KeyError, IndexError, ValueError):
            return template


@cache
def translator(package: str) -> Translator:
    return Translator(package)


def format_number(value: float | int, lang: str | None = DEFAULT_LANG, decimals: int | None = None) -> str:
    """``5.9`` -> ``"5,9"`` (de) / ``"5.9"`` (en); thousands separators as in the locale."""
    lang = normalize_lang(lang)
    if decimals is None:
        text = f"{value:,}" if isinstance(value, int) else f"{value:,.6f}".rstrip("0").rstrip(".")
    else:
        text = f"{value:,.{decimals}f}"
    if lang == "de":
        text = text.replace(",", "\0").replace(".", ",").replace("\0", ".")
    return text


def format_date(value: date | datetime, lang: str | None = DEFAULT_LANG) -> str:
    """``12.03.2026`` (de) / ``2026-03-12`` (en). Datetimes are shown in Europe/Berlin."""
    if isinstance(value, datetime):
        value = value.astimezone(DISPLAY_TZ).date() if value.tzinfo else value.date()
    return value.strftime("%d.%m.%Y") if normalize_lang(lang) == "de" else value.isoformat()
