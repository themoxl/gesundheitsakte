"""JSON helpers for structured extraction: schema preparation per vendor and tolerant parsing of model output."""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from pydantic import BaseModel

from app.core.ai.contract import ProviderError

# Keys Anthropic structured outputs do not accept (validated client side by the caller instead).
_UNSUPPORTED_STRICT = frozenset(
    {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "pattern",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
        "default",
        "examples",
    }
)
_SUPPORTED_FORMATS = frozenset(
    {"date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid"}
)


def schema_dict(schema: type[BaseModel] | dict[str, Any]) -> dict[str, Any]:
    if isinstance(schema, dict):
        return copy.deepcopy(schema)
    return schema.model_json_schema()


def inline_refs(schema: dict[str, Any], max_depth: int = 12) -> dict[str, Any]:
    """Replace local ``$ref`` (``#/$defs/X``) by their definitions and drop ``$defs``."""
    defs: dict[str, Any] = {**schema.get("definitions", {}), **schema.get("$defs", {})}

    def walk(node: Any, depth: int) -> Any:
        if isinstance(node, list):
            return [walk(item, depth) for item in node]
        if not isinstance(node, dict):
            return node
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith(("#/$defs/", "#/definitions/")):
            target = defs.get(ref.rsplit("/", 1)[-1])
            if target is None or depth >= max_depth:
                return {k: walk(v, depth) for k, v in node.items() if k != "$ref"}
            merged = {**copy.deepcopy(target), **{k: v for k, v in node.items() if k != "$ref"}}
            return walk(merged, depth + 1)
        return {k: walk(v, depth) for k, v in node.items() if k not in ("$defs", "definitions")}

    return walk(schema, 0)


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Anthropic structured outputs: every object ``additionalProperties: false``, unsupported constraints dropped."""

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in _UNSUPPORTED_STRICT:
                continue
            if key == "format" and value not in _SUPPORTED_FORMATS:
                continue
            if key == "properties" and isinstance(value, dict):
                out[key] = {name: walk(sub) for name, sub in value.items()}
            else:
                out[key] = walk(value)
        is_object = out.get("type") == "object" or "properties" in out
        if is_object:
            out["additionalProperties"] = False
            out.setdefault("properties", {})
        return out

    return walk(inline_refs(schema))


# Anthropic structured outputs compile the schema into a grammar and reject (HTTP 400) a schema with more than
# 24 optional parameters or more than 16 parameters with union types (``anyOf``, type arrays such as nullable
# fields), counted over the whole schema.
STRICT_MAX_OPTIONAL = 24
STRICT_MAX_UNION = 16


def _is_union(node: Any) -> bool:
    return isinstance(node, dict) and ("anyOf" in node or isinstance(node.get("type"), list))


def strict_complexity(schema: dict[str, Any]) -> tuple[int, int]:
    """(optional parameters, parameters with union types) of a schema, counted like Anthropic does."""
    optional = union = 0

    def walk(node: Any) -> None:
        nonlocal optional, union
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        props = node.get("properties")
        if isinstance(props, dict):
            required = set(node.get("required") or ())
            for name, sub in props.items():
                optional += name not in required
                union += _is_union(sub)
        items = node.get("items")
        union += _is_union(items)  # list[str | None]: counted too (erring towards the prompt is harmless)
        for value in node.values():
            walk(value)

    walk(inline_refs(schema))
    return optional, union


def strict_schema_fits(schema: dict[str, Any]) -> bool:
    """Whether Anthropic accepts the schema as structured output (else: schema in the prompt)."""
    optional, union = strict_complexity(schema)
    return optional <= STRICT_MAX_OPTIONAL and union <= STRICT_MAX_UNION


def schema_instruction(schema: dict[str, Any], lang: str = "de") -> str:
    text = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    if lang == "en":
        return "Answer with exactly one JSON object matching this JSON schema, without any other text:\n" + text
    return "Antworte ausschließlich mit genau einem JSON-Objekt nach diesem JSON-Schema, ohne weiteren Text:\n" + text


_FENCE = re.compile(r"^\s*```(?:json|JSON)?\s*\n?(.*?)\n?```\s*$", re.DOTALL)
_TRAILING_COMMA = re.compile(r",\s*([}\]])")


def _balanced_object(text: str) -> str | None:
    start = text.find("{")
    while start != -1:
        depth, in_string, escape = 0, False, False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]
        start = text.find("{", start + 1)
    return None


def parse_json_object(text: str) -> dict[str, Any]:
    """Strict parse first, then repair: code fences, surrounding prose, trailing commas, smart quotes."""
    if not text or not text.strip():
        raise ProviderError("invalid_json", "Das Modell hat kein JSON geliefert.")
    candidates: list[str] = [text.strip()]
    fence = _FENCE.match(text)
    if fence:
        candidates.append(fence.group(1).strip())
    balanced = _balanced_object(text)
    if balanced:
        candidates.append(balanced)
    for candidate in list(candidates):
        candidates.append(_TRAILING_COMMA.sub(r"\1", candidate))
        candidates.append(_TRAILING_COMMA.sub(r"\1", candidate.replace("“", '"').replace("”", '"')))
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ProviderError("invalid_json", "Das Modell hat kein gültiges JSON-Objekt geliefert.")
