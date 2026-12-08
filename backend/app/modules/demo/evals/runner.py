"""Run all cases of a set through an extractor and score them."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.modules.demo.evals.extractors import Extractor, Prediction
from app.modules.demo.evals.golden import EvalCase, Target
from app.modules.demo.evals.mapping import Mapping, header_schema_keys, schema_keys
from app.modules.demo.evals.scoring import Counts, TargetScore, score_target

log = logging.getLogger(__name__)

# Targets that could not be attempted (no schema, AI extraction unavailable, nothing saved) are listed but not
# scored - they say nothing about extraction quality. Errors and timeouts count as "nothing extracted".
NOT_SCORED = frozenset({"no_schema", "not_implemented", "missing"})


@dataclass
class TargetResult:
    target: Target
    prediction: Prediction
    score: TargetScore


@dataclass
class CaseResult:
    case: EvalCase
    targets: list[TargetResult] = field(default_factory=list)

    @property
    def counts(self) -> Counts:
        total = Counts()
        for result in self.targets:
            total.add(result.score.counts)
        return total

    @property
    def status(self) -> str:
        statuses = {r.prediction.status for r in self.targets}
        if statuses == {"ok"}:
            return "ok"
        for status in ("not_implemented", "error", "timeout", "no_schema", "missing"):
            if status in statuses:
                return status if len(statuses) == 1 else f"partial:{status}"
        return ",".join(sorted(statuses))


@dataclass
class EvalRun:
    set_name: str
    provider: str
    results: list[CaseResult] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def counts(self, group: Callable[[CaseResult], str] | None = None) -> dict[str, Counts]:
        groups: dict[str, Counts] = {}
        for result in self.results:
            key = group(result) if group else "all"
            groups.setdefault(key, Counts()).add(result.counts)
        return groups

    @property
    def overall(self) -> Counts:
        return self.counts().get("all", Counts())

    @property
    def models(self) -> list[str]:
        return sorted({r.prediction.model for c in self.results for r in c.targets if r.prediction.model})

    @property
    def scored(self) -> int:
        """Number of targets that were actually attempted and scored."""
        return sum(1 for c in self.results for r in c.targets if r.prediction.status not in NOT_SCORED)

    @property
    def not_implemented(self) -> bool:
        statuses = [r.prediction.status for c in self.results for r in c.targets]
        return bool(statuses) and all(s == "not_implemented" for s in statuses)


def resolve_capture_kind(target: Target, case: EvalCase, schemas: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Pick the capture schema for a target: a hinted kind, else module + document kind, else the module's
    only schema. Without schema information (fake/replay), the first hint is used."""
    if schemas is None:
        return {"kind": target.capture_kinds[0]} if target.capture_kinds else None
    by_kind = {s.get("kind"): s for s in schemas}
    for hint in target.capture_kinds:
        if hint in by_kind:
            return by_kind[hint]
    module_schemas = [s for s in schemas if s.get("module") == target.module]
    for schema in module_schemas:
        if case.document_kind in (schema.get("documentKinds") or []):
            return schema
    return module_schemas[0] if len(module_schemas) == 1 else None


def run_cases(
    cases: list[EvalCase],
    extractor: Extractor,
    mapping: Mapping,
    *,
    set_name: str,
    progress: Callable[[str], None] | None = None,
) -> EvalRun:
    run = EvalRun(set_name=set_name, provider=getattr(extractor, "name", "custom"))
    schemas = extractor.schemas()
    for index, case in enumerate(cases, start=1):
        result = CaseResult(case)
        for target in case.targets:
            schema = resolve_capture_kind(target, case, schemas)
            kind = schema.get("kind") if schema else None
            if not kind:
                prediction = Prediction("no_schema", None, error="no capture schema for this target")
            else:
                try:
                    prediction = extractor.extract(case, target, str(kind))
                except Exception as exc:  # keep going with the other documents
                    log.warning("Extraction failed for case %d (%s)", index, type(exc).__name__)
                    prediction = Prediction("error", str(kind), error=type(exc).__name__)
            if prediction.status in NOT_SCORED:
                score = TargetScore(target.id)
            else:
                json_schema = schema.get("jsonSchema") if schema else None
                kind_mapping = mapping.for_kind(prediction.capture_kind, target.module)
                payload = prediction.payload if prediction.status == "ok" else None
                score = score_target(
                    target, payload, kind_mapping, schema_keys(json_schema), header_schema_keys(json_schema)
                )
            result.targets.append(TargetResult(target, prediction, score))
        run.results.append(result)
        if progress:
            progress(f"[{index}/{len(cases)}] {case.case_id}: {result.status}")
        if index == 1 and run.not_implemented:
            # every target answered 501 - the AI extraction is not available on this server
            for rest in cases[1:]:
                skipped = CaseResult(rest)
                for target in rest.targets:
                    prediction = Prediction("not_implemented", None, error="http_501")
                    skipped.targets.append(TargetResult(target, prediction, TargetScore(target.id)))
                run.results.append(skipped)
            break
    return run
