"""Field-level scoring of one extracted payload against one golden target.

* Header fields (``target.fields``) are compared by name.
* Entries (``target.items``) are paired greedily by the ``itemKey`` fields (exact for numbers/dates, fuzzy
  for text), then every golden field of a pair is compared.
* Per field the status is ``correct``, ``wrong``, ``missing`` (expected, nothing extracted), ``extra``
  (extracted where the golden value is empty or the entry does not exist) or ``unsupported`` (the capture
  schema has no such field - excluded from precision/recall, reported separately).

precision = correct / (correct + wrong + extra), recall = correct / (correct + wrong + missing).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.modules.demo.evals.golden import Target
from app.modules.demo.evals.mapping import KindMapping, first_value, header_value, iter_items, supported
from app.modules.demo.evals.normalize import FUZZY_THRESHOLD, is_empty, similarity, values_equal

UNIT_FIELDS = frozenset({"unit"})


@dataclass
class FieldResult:
    path: str  # "/fields/documentDate" or "/items/3/value"
    field: str
    status: str  # correct | wrong | missing | extra | unsupported
    expected: Any = None
    predicted: Any = None


@dataclass
class Counts:
    correct: int = 0
    wrong: int = 0
    missing: int = 0
    extra: int = 0
    unsupported: int = 0
    golden_items: int = 0
    predicted_items: int = 0
    matched_items: int = 0
    value_total: int = 0
    value_correct: int = 0
    unit_total: int = 0
    unit_correct: int = 0

    def add(self, other: Counts) -> None:
        for name in self.__dataclass_fields__:
            setattr(self, name, getattr(self, name) + getattr(other, name))

    @staticmethod
    def _ratio(numerator: int, denominator: int) -> float | None:
        return numerator / denominator if denominator else None

    @property
    def precision(self) -> float | None:
        return self._ratio(self.correct, self.correct + self.wrong + self.extra)

    @property
    def recall(self) -> float | None:
        return self._ratio(self.correct, self.correct + self.wrong + self.missing)

    @property
    def f1(self) -> float | None:
        p, r = self.precision, self.recall
        if p is None or r is None:
            return None
        return 0.0 if p + r == 0 else 2 * p * r / (p + r)

    @property
    def item_precision(self) -> float | None:
        return self._ratio(self.matched_items, self.predicted_items)

    @property
    def item_recall(self) -> float | None:
        return self._ratio(self.matched_items, self.golden_items)

    @property
    def value_accuracy(self) -> float | None:
        return self._ratio(self.value_correct, self.value_total)

    @property
    def unit_accuracy(self) -> float | None:
        return self._ratio(self.unit_correct, self.unit_total)

    def as_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {name: getattr(self, name) for name in self.__dataclass_fields__}
        for name in ("precision", "recall", "f1", "item_precision", "item_recall", "value_accuracy", "unit_accuracy"):
            value = getattr(self, name)
            data[name] = None if value is None else round(value, 4)
        return data


@dataclass
class TargetScore:
    target_id: str
    counts: Counts = field(default_factory=Counts)
    fields: list[FieldResult] = field(default_factory=list)
    unsupported_fields: list[str] = field(default_factory=list)


def _mode(target: Target, name: str) -> str:
    if name in UNIT_FIELDS:
        return "unit"
    return target.field_match.get(name, "exact")


def _compare(
    score: TargetScore, path: str, name: str, expected: Any, predicted: Any, mode: str, allowed: bool
) -> FieldResult:
    if not allowed:
        result = FieldResult(path, name, "unsupported", expected, None)
    elif is_empty(expected):
        result = FieldResult(path, name, "extra" if not is_empty(predicted) else "empty", expected, predicted)
    elif is_empty(predicted):
        result = FieldResult(path, name, "missing", expected, None)
    else:
        status = "correct" if values_equal(expected, predicted, mode) else "wrong"
        result = FieldResult(path, name, status, expected, predicted)
    if result.status != "empty":
        score.fields.append(result)
        counts = score.counts
        setattr(counts, result.status, getattr(counts, result.status) + 1)
    return result


def _key_similarity(target: Target, golden: dict[str, Any], predicted: dict[str, Any], mapping: KindMapping) -> float:
    """Average similarity of the item key fields, 0 if one key clearly differs."""
    keys = target.item_key or ["name"]
    total = 0.0
    for key in keys:
        expected = golden.get(key)
        value = first_value(predicted, mapping.aliases(key))
        if is_empty(expected) or is_empty(value):
            return 0.0
        sim = similarity(expected, value)
        if sim < FUZZY_THRESHOLD:
            return 0.0
        total += sim
    return total / len(keys)


def match_items(target: Target, predicted: list[dict[str, Any]], mapping: KindMapping) -> list[tuple[int, int]]:
    """Greedy one-to-one pairing ``(golden index, predicted index)`` by key similarity."""
    candidates: list[tuple[float, int, int]] = []
    for gi, golden in enumerate(target.items):
        for pi, item in enumerate(predicted):
            sim = _key_similarity(target, golden, item, mapping)
            if sim > 0:
                candidates.append((sim, gi, pi))
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
    used_g: set[int] = set()
    used_p: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _sim, gi, pi in candidates:
        if gi in used_g or pi in used_p:
            continue
        used_g.add(gi)
        used_p.add(pi)
        pairs.append((gi, pi))
    return sorted(pairs)


def score_target(
    target: Target,
    payload: dict[str, Any] | None,
    mapping: KindMapping,
    keys: set[str] | None = None,
    header_keys: set[str] | None = None,
) -> TargetScore:
    """Score one payload (``None`` = nothing extracted) against one golden target. ``keys``: all property names
    of the capture schema; ``header_keys``: those that can hold header fields (default: ``keys``)."""
    score = TargetScore(target.id)
    payload = payload or {}
    header_keys = header_keys if header_keys is not None else keys
    for name, expected in target.fields.items():
        aliases = mapping.aliases(name)
        _compare(
            score,
            f"/fields/{name}",
            name,
            expected,
            header_value(payload, aliases),
            _mode(target, name),
            supported(aliases, header_keys),
        )

    predicted = list(iter_items(payload, mapping.items)) if target.items else []
    item_fields: list[str] = []
    for golden in target.items:
        item_fields.extend(k for k in golden if k not in item_fields)
    allowed = {name: supported(mapping.aliases(name), keys) for name in item_fields}
    score.unsupported_fields = sorted(
        {n for n, ok in allowed.items() if not ok}
        | {n for n in target.fields if not supported(mapping.aliases(n), header_keys)}
    )
    counts = score.counts
    counts.golden_items = len(target.items)
    counts.predicted_items = len(predicted)
    pairs = match_items(target, predicted, mapping) if target.items else []
    counts.matched_items = len(pairs)
    matched_g = {gi for gi, _ in pairs}
    matched_p = {pi for _, pi in pairs}

    for gi, pi in pairs:
        golden, item = target.items[gi], predicted[pi]
        for name in item_fields:
            value = first_value(item, mapping.aliases(name))
            result = _compare(
                score, f"/items/{gi}/{name}", name, golden.get(name), value, _mode(target, name), allowed[name]
            )
            if name == "value" and not is_empty(golden.get(name)) and allowed[name]:
                counts.value_total += 1
                counts.value_correct += result.status == "correct"
            if name == "unit" and not is_empty(golden.get(name)) and allowed[name]:
                counts.unit_total += 1
                counts.unit_correct += result.status == "correct"
    for gi, golden in enumerate(target.items):
        if gi in matched_g:
            continue
        for name in item_fields:
            _compare(score, f"/items/{gi}/{name}", name, golden.get(name), None, _mode(target, name), allowed[name])
    for pi, item in enumerate(predicted):
        if pi in matched_p:
            continue
        for name in item_fields:
            value = first_value(item, mapping.aliases(name))
            if allowed[name] and not is_empty(value):
                _compare(score, f"/predicted/{pi}/{name}", name, None, value, "exact", True)
    return score
