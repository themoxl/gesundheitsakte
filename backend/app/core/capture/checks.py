"""Generic capture checks (plan.md §7 step 6), run before the schema's own ``checks``:

* ``value_in_text`` - every extracted number/string/date must literally appear in the source text (decimal comma
  and point, thousands separators, date formats tolerated). Found values carry ``page_no`` and, from the word
  boxes, a ``bbox`` so the review screen can highlight the evidence. Catches invented values.
* ``required`` - required fields of the payload JSON schema must not be empty.

Fields with ``enum``/``const`` (normalised codes) and the schema's ``verbatim_exclude`` are skipped.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from pydantic import BaseModel

from app.core.ai.jsonutil import inline_refs
from app.core.capture.contract import CaptureCheck, CaptureContext, CaptureSchema
from app.core.documents.contract import DocumentText
from app.i18n import translator

t = translator("app.core.capture")

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−"), "-")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}).*)?$")
MAX_STRING = 300


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_DASHES).casefold()
    return " ".join(text.split())


@dataclass
class PageIndex:
    page_no: int
    text: str
    words: list[tuple[str, list[float]]] = field(default_factory=list)


@dataclass
class SourceIndex:
    pages: list[PageIndex]

    @classmethod
    def build(cls, document: DocumentText | None) -> SourceIndex | None:
        if document is None or not any(p.text.strip() for p in document.pages):
            return None
        pages = [
            PageIndex(
                page_no=p.page_no,
                text=norm(p.text),
                words=[(norm(w.text), [w.x0, w.y0, w.x1, w.y1]) for w in p.words if w.text.strip()],
            )
            for p in document.pages
        ]
        return cls(pages)


def _bounded(text: str, start: int, end: int, numeric: bool) -> bool:
    before = text[start - 1] if start > 0 else " "
    after = text[end] if end < len(text) else " "
    if numeric:
        if before.isdigit() or after.isdigit():
            return False
        if before in ".," and start > 1 and text[start - 2].isdigit():
            return False
        return not (after in ".," and end + 1 < len(text) and text[end + 1].isdigit())
    first, last = text[start] if start < len(text) else " ", text[end - 1] if end > 0 else " "
    return not ((first.isalnum() and before.isalnum()) or (last.isalnum() and after.isalnum()))


def _occurs(text: str, needle: str, numeric: bool) -> bool:
    start = text.find(needle)
    while start != -1:
        if _bounded(text, start, start + len(needle), numeric):
            return True
        start = text.find(needle, start + 1)
    return False


def _bbox(words: list[tuple[str, list[float]]], needle: str, numeric: bool) -> list[float] | None:
    tokens = needle.split(" ")
    for index in range(len(words)):
        boxes: list[list[float]] = []
        for offset, token in enumerate(tokens):
            if index + offset >= len(words):
                break
            word, box = words[index + offset]
            if word == token or (len(tokens) == 1 and _occurs(word, token, numeric)):
                boxes.append(box)
            else:
                break
        if len(boxes) == len(tokens):
            return [
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            ]
    return None


def find_in_source(index: SourceIndex, variants: list[str], numeric: bool) -> tuple[int, list[float] | None] | None:
    for page in index.pages:
        for variant in variants:
            if variant and _occurs(page.text, variant, numeric):
                return page.page_no, _bbox(page.words, variant, numeric)
    return None


def number_variants(value: float | int) -> list[str]:
    if isinstance(value, bool):
        return []
    out: list[str] = []
    as_float = float(value)
    if as_float.is_integer() and abs(as_float) < 1e15:
        integer = int(as_float)
        out.append(str(integer))
        if abs(integer) >= 1000:
            out += [f"{integer:,}".replace(",", "."), f"{integer:,}", f"{integer:,}".replace(",", " ")]
        if isinstance(value, float):
            out += [f"{integer},0", f"{integer}.0", f"{integer},00", f"{integer}.00"]
    else:
        text = f"{as_float:.10f}".rstrip("0").rstrip(".")
        out += [text, text.replace(".", ","), text + "0", text.replace(".", ",") + "0"]
        whole, _, frac = text.partition(".")
        if abs(int(whole or 0)) >= 1000:
            grouped = f"{int(whole):,}"
            out += [f"{grouped.replace(',', '.')},{frac}", f"{grouped}.{frac}"]
    return list(dict.fromkeys(out))


def date_variants(text: str) -> list[str]:
    match = _ISO_DATE.match(text)
    if not match:
        return [norm(text)]
    year, month, day = match.group(1), match.group(2), match.group(3)
    try:
        date(int(year), int(month), int(day))
    except ValueError:
        return [norm(text)]
    d, m = str(int(day)), str(int(month))
    variants = [
        f"{year}-{month}-{day}",
        f"{day}.{month}.{year}",
        f"{d}.{m}.{year}",
        f"{day}.{month}.{year[2:]}",
        f"{d}.{m}.{year[2:]}",
        f"{day}/{month}/{year}",
    ]
    return list(dict.fromkeys(variants))


def _enum_fields(schema: Any, out: set[str] | None = None, name: str | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(schema, dict):
        if name and ("enum" in schema or "const" in schema):
            out.add(name)
        for key, value in schema.items():
            if key == "properties" and isinstance(value, dict):
                for prop, sub in value.items():
                    _enum_fields(sub, out, prop)
            elif isinstance(value, dict | list):
                _enum_fields(value, out, name if key in ("anyOf", "oneOf", "allOf", "items") else None)
    elif isinstance(schema, list):
        for item in schema:
            _enum_fields(item, out, name)
    return out


def leaves(value: Any, pointer: str = "", key: str = "") -> Iterator[tuple[str, str, Any]]:
    """``(json_pointer, field_name, value)`` for every scalar in the payload."""
    if isinstance(value, dict):
        for name, inner in value.items():
            yield from leaves(inner, f"{pointer}/{name}", str(name))
    elif isinstance(value, list):
        for position, inner in enumerate(value):
            yield from leaves(inner, f"{pointer}/{position}", key)
    else:
        yield pointer, key, value


def _object_schema(schema: Any) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {}
    if "properties" in schema or schema.get("type") == "object":
        return schema
    for branch in schema.get("anyOf", []) + schema.get("oneOf", []) + schema.get("allOf", []):
        if isinstance(branch, dict) and ("properties" in branch or branch.get("type") == "object"):
            return branch
    return {}


def _array_items(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return {}
    if schema.get("type") == "array":
        return schema.get("items", {})
    for branch in schema.get("anyOf", []) + schema.get("oneOf", []):
        if isinstance(branch, dict) and branch.get("type") == "array":
            return branch.get("items", {})
    return {}


def _nullable(schema: Any) -> bool:
    if not isinstance(schema, dict):
        return True
    if schema.get("type") == "null" or (isinstance(schema.get("type"), list) and "null" in schema["type"]):
        return True
    return any(
        isinstance(b, dict) and b.get("type") == "null" for b in schema.get("anyOf", []) + schema.get("oneOf", [])
    )


def required_checks(schema: dict[str, Any], data: Any, pointer: str, lang: str) -> list[CaptureCheck]:
    out: list[CaptureCheck] = []
    obj = _object_schema(schema)
    if isinstance(data, dict) and obj:
        props = obj.get("properties", {})
        for name in obj.get("required", []):
            sub = props.get(name, {})
            value = data.get(name)
            if (value is None and not _nullable(sub)) or (isinstance(value, str) and not value.strip()):
                out.append(
                    CaptureCheck(
                        item=f"{pointer}/{name}",
                        rule="required",
                        status="fail",
                        message=t("checks.required", lang, field=sub.get("title") or name),
                    )
                )
        for name, sub in props.items():
            if name in data:
                out.extend(required_checks(sub, data[name], f"{pointer}/{name}", lang))
    elif isinstance(data, list):
        items = _array_items(schema)
        for position, inner in enumerate(data):
            out.extend(required_checks(items, inner, f"{pointer}/{position}", lang))
    return out


def value_checks(schema: CaptureSchema[Any], data: dict[str, Any], index: SourceIndex, lang: str) -> list[CaptureCheck]:
    skip = set(schema.verbatim_exclude) | _enum_fields(inline_refs(schema.json_schema()))
    only = schema.verbatim_fields
    out: list[CaptureCheck] = []
    for pointer, name, value in leaves(data):
        if name in skip or (only is not None and name not in only):
            continue
        if value is None or isinstance(value, bool):
            continue
        if isinstance(value, int | float):
            variants, numeric, shown = number_variants(value), True, str(value)
        elif isinstance(value, str):
            stripped = value.strip()
            if len(stripped) < 2 or len(stripped) > MAX_STRING:
                continue
            numeric = bool(re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", stripped))
            variants = date_variants(stripped) if _ISO_DATE.match(stripped) else [norm(stripped)]
            if numeric:
                variants = list(dict.fromkeys([norm(stripped), stripped.replace(",", "."), stripped.replace(".", ",")]))
            shown = stripped
        else:
            continue
        hit = find_in_source(index, [norm(v) for v in variants], numeric)
        if hit is None:
            out.append(
                CaptureCheck(
                    item=pointer,
                    rule="value_in_text",
                    status="warn",
                    message=t("checks.not_in_text", lang, value=shown),
                )
            )
        else:
            page_no, bbox = hit
            out.append(
                CaptureCheck(
                    item=pointer,
                    rule="value_in_text",
                    status="ok",
                    message=t("checks.in_text", lang, page=page_no),
                    page_no=page_no,
                    bbox=bbox,
                )
            )
    return out


def generic_checks(schema: CaptureSchema[Any], payload: BaseModel, ctx: CaptureContext) -> list[CaptureCheck]:
    if not schema.generic_checks:
        return []
    data = payload.model_dump(mode="json")
    out = required_checks(inline_refs(schema.json_schema()), data, "", ctx.lang)
    index = SourceIndex.build(ctx.document_text)
    if index is not None:
        out.extend(value_checks(schema, data, index, ctx.lang))
    return out


def merge_checks(generic: list[CaptureCheck], specific: list[CaptureCheck]) -> list[CaptureCheck]:
    """Schema checks win over generic ones with the same ``(item, rule)``."""
    keys = {(c.item, c.rule) for c in specific}
    return [c for c in generic if (c.item, c.rule) not in keys] + specific
