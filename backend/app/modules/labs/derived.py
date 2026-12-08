"""Derived markers (``catalog/derived/*.yaml``, schema ``derived/v1``) - computed on the fly, never stored.

Formulas are parsed with :mod:`ast` into a whitelist (numbers, input names, ``+ - * /``, unary minus,
``ln()``, ``log10()``, ``sqrt()``); nothing is ``eval``-ed. Each marker shows its formula and literature
reference; there are no targets or thresholds (no own medical limits).
"""

from __future__ import annotations

import ast
import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.catalog import CatalogError, catalog_files, load_file

SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
FUNCTIONS = {"ln": math.log, "log10": math.log10, "sqrt": math.sqrt}


class FormulaError(ValueError):
    pass


def _check_node(node: ast.AST, names: set[str]) -> None:
    if isinstance(node, ast.Expression):
        _check_node(node.body, names)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Sub | ast.Mult | ast.Div):
        _check_node(node.left, names)
        _check_node(node.right, names)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        _check_node(node.operand, names)
    elif isinstance(node, ast.Constant) and isinstance(node.value, int | float) and not isinstance(node.value, bool):
        return
    elif isinstance(node, ast.Name):
        if node.id not in names:
            raise FormulaError(f"unknown name {node.id!r} in formula")
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in FUNCTIONS
        and len(node.args) == 1
        and not node.keywords
    ):
        _check_node(node.args[0], names)
    else:
        raise FormulaError(f"unsupported expression {type(node).__name__}")


def compile_formula(formula: str, names: set[str]) -> ast.Expression:
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as exc:
        raise FormulaError("formula is not a valid expression") from exc
    _check_node(tree, names)
    return tree


def _eval(node: ast.AST, values: dict[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body, values)
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, values), _eval(node.right, values)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        return left / right
    if isinstance(node, ast.UnaryOp):
        operand = _eval(node.operand, values)
        return -operand if isinstance(node.op, ast.USub) else operand
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return float(node.value)
    if isinstance(node, ast.Name):
        return values[node.id]
    assert isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    return FUNCTIONS[node.func.id](_eval(node.args[0], values))


class DerivedMarker(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    names: dict[Literal["de", "en"], str]
    inputs: list[str] = Field(min_length=1)
    input_units: dict[str, str] = Field(default_factory=dict)
    fallback_inputs: dict[str, list[str]] = Field(default_factory=dict)  # input -> alternative code ids
    formula: str
    unit: str = "1"
    decimals: int = 2
    window: Literal["same_day", "same_week"] = "same_day"
    description: dict[Literal["de", "en"], str] | None = None
    reference: str = Field(min_length=3)
    source_url: str | None = None

    @field_validator("id")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not SLUG_RE.match(value):
            raise ValueError("id must be a slug")
        return value

    @model_validator(mode="after")
    def _formula_ok(self) -> DerivedMarker:
        if "de" not in self.names or "en" not in self.names:
            raise ValueError("names needs de and en")
        unknown = set(self.fallback_inputs) - set(self.inputs)
        if unknown:
            raise ValueError(f"fallback_inputs for unknown inputs {sorted(unknown)}")
        try:
            compile_formula(self.formula, set(self.inputs))
        except FormulaError as exc:
            raise ValueError(str(exc)) from exc
        return self

    def name(self, lang: str = "de") -> str:
        return self.names.get(lang) or self.names["de"]  # type: ignore[index]

    def candidates(self, input_id: str) -> list[str]:
        """Code ids that may provide ``input_id`` (primary first)."""
        return [input_id, *self.fallback_inputs.get(input_id, [])]

    def all_codes(self) -> set[str]:
        return {code for input_id in self.inputs for code in self.candidates(input_id)}

    def unit_for(self, input_id: str, code_id: str) -> str | None:
        return self.input_units.get(code_id) or self.input_units.get(input_id)

    def evaluate(self, values: dict[str, float]) -> float | None:
        """Values keyed by *input* id (already in ``input_units``). ``None`` if undefined (÷0, ln of <= 0)."""
        if any(input_id not in values for input_id in self.inputs):
            return None
        try:
            result = _eval(compile_formula(self.formula, set(self.inputs)), values)
        except (ZeroDivisionError, ValueError, OverflowError):
            return None
        if math.isnan(result) or math.isinf(result):
            return None
        return round(result, self.decimals)


class DerivedCatalogFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_: Literal["derived/v1"] = Field(alias="schema")
    source: str
    markers: list[DerivedMarker] = Field(default_factory=list)


_CACHE: dict[str, tuple[tuple[tuple[str, float], ...], list[DerivedMarker]]] = {}


def load_markers(catalog_dir: Path) -> list[DerivedMarker]:
    """All markers of ``catalog/derived/*.yaml`` (cached per directory + file mtimes). Raises CatalogError."""
    files = catalog_files(catalog_dir, "derived")
    stamp = tuple((str(p), p.stat().st_mtime) for p in files)
    key = str(catalog_dir)
    cached = _CACHE.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    markers: list[DerivedMarker] = []
    seen: dict[str, Path] = {}
    for path in files:
        data = load_file(path, DerivedCatalogFile)
        for marker in data.markers:
            if marker.id in seen:
                raise CatalogError(path, f"marker {marker.id!r} already defined in {seen[marker.id].name}")
            seen[marker.id] = path
            markers.append(marker)
    _CACHE[key] = (stamp, markers)
    return markers


def safe_markers(catalog_dir: Path) -> list[DerivedMarker]:
    """Like :func:`load_markers` but returns ``[]`` on catalog errors (logged once by the startup check)."""
    try:
        return load_markers(catalog_dir)
    except CatalogError:
        return []
