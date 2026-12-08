"""Terminal table and JSON report of an eval run. The table never shows values unless asked for (demo set)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.modules.demo.evals.runner import CaseResult, EvalRun
from app.modules.demo.evals.scoring import Counts

REPORT_VERSION = 1


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:5.1f}%"


def _table(headers: list[str], rows: list[list[str]], right: set[int]) -> list[str]:
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]

    def fmt(cells: list[str]) -> str:
        return "  ".join(
            c.rjust(w) if i in right else c.ljust(w) for i, (c, w) in enumerate(zip(cells, widths, strict=True))
        )

    return [fmt(headers), "  ".join("-" * w for w in widths), *(fmt(r) for r in rows)]


def _count_cells(counts: Counts) -> list[str]:
    return [
        f"{counts.matched_items}/{counts.golden_items}" if counts.golden_items else "-",
        _pct(counts.precision),
        _pct(counts.recall),
        _pct(counts.value_accuracy),
        _pct(counts.unit_accuracy),
    ]


def _duration(result: CaseResult) -> str:
    ms = sum(t.prediction.duration_ms for t in result.targets)
    return f"{ms / 1000:.1f}s" if ms else "-"


def render_table(run: EvalRun, *, show_values: bool = False) -> str:
    headers = ["Datei", "Art", "Weg", "Status", "Einträge", "Präzision", "Recall", "Werte", "Einheiten", "Zeit"]
    right = {4, 5, 6, 7, 8, 9}
    rows = [
        [r.case.case_id, r.case.document_kind, r.case.strategy, r.status, *_count_cells(r.counts), _duration(r)]
        for r in run.results
    ]
    lines = [
        f"Eval: Satz {run.set_name}, Anbieter {run.provider}"
        + (f", Modell {', '.join(run.models)}" if run.models else "")
    ]
    lines.append("")
    lines.extend(_table(headers, rows, right))
    lines.append("")
    summary_rows = [
        [kind, *_count_cells(counts)] for kind, counts in sorted(run.counts(lambda r: r.case.document_kind).items())
    ]
    summary_rows += [
        [f"Weg {strategy}", *_count_cells(counts)]
        for strategy, counts in sorted(run.counts(lambda r: r.case.strategy).items())
    ]
    summary_rows.append(["GESAMT", *_count_cells(run.overall)])
    lines.extend(
        _table(["Gruppe", "Einträge", "Präzision", "Recall", "Werte", "Einheiten"], summary_rows, {1, 2, 3, 4, 5})
    )
    unsupported = sorted(
        {
            f"{t.prediction.capture_kind}: {f}"
            for r in run.results
            for t in r.targets
            for f in t.score.unsupported_fields
            if t.prediction.capture_kind
        }
    )
    if unsupported:
        lines.append("")
        lines.append("Nicht im Erfassungs-Schema (aus der Wertung genommen): " + "; ".join(unsupported))
    errors = sorted(
        {f"{r.case.case_id}: {t.prediction.error}" for r in run.results for t in r.targets if t.prediction.error}
    )
    if errors:
        lines.append("")
        lines.append("Hinweise:")
        lines.extend(f"  {e}" for e in errors[:20])
    if not run.scored:
        lines.append("")
        lines.append("Nichts ausgewertet: kein passendes Erfassungs-Schema oder keine Extraktion verfügbar.")
    if run.not_implemented:
        lines.append("")
        lines.append(
            "Die KI-Extraktion ist auf diesem Server noch nicht verfügbar (POST /api/v1/capture/extract -> 501)."
        )
    if show_values:
        lines.append("")
        lines.append("Abweichungen (nur Demo-Satz):")
        for result in run.results:
            for target in result.targets:
                for item in target.score.fields:
                    if item.status in ("wrong", "missing", "extra"):
                        lines.append(
                            f"  {result.case.case_id} {target.target.id}{item.path}: {item.status} "
                            f"erwartet={item.expected!r} erkannt={item.predicted!r}"
                        )
    return "\n".join(lines)


def to_json(run: EvalRun, *, include_values: bool = True) -> dict[str, Any]:
    def counts(c: Counts) -> dict[str, Any]:
        return c.as_dict()

    documents = []
    for result in run.results:
        targets = []
        for target in result.targets:
            entry: dict[str, Any] = {
                "id": target.target.id,
                "module": target.target.module,
                "captureKind": target.prediction.capture_kind,
                "status": target.prediction.status,
                "captureStatus": target.prediction.capture_status,
                "method": target.prediction.method,
                "model": target.prediction.model,
                "textSource": target.prediction.text_source,
                "durationMs": target.prediction.duration_ms,
                "error": target.prediction.error,
                "metrics": counts(target.score.counts),
                "unsupportedFields": target.score.unsupported_fields,
            }
            if include_values:
                entry["fields"] = [
                    {
                        "path": f.path,
                        "field": f.field,
                        "status": f.status,
                        "expected": f.expected,
                        "predicted": f.predicted,
                    }
                    for f in target.score.fields
                ]
            else:
                entry["fields"] = [{"path": f.path, "field": f.field, "status": f.status} for f in target.score.fields]
            targets.append(entry)
        documents.append(
            {
                "file": result.case.relpath,
                "documentKind": result.case.document_kind,
                "strategy": result.case.strategy,
                "status": result.status,
                "metrics": counts(result.counts),
                "targets": targets,
            }
        )
    return {
        "version": REPORT_VERSION,
        "createdAt": datetime.now(UTC).isoformat(),
        "set": run.set_name,
        "provider": run.provider,
        "models": run.models,
        "includesValues": include_values,
        "summary": {
            "overall": counts(run.overall),
            "byKind": {k: counts(v) for k, v in sorted(run.counts(lambda r: r.case.document_kind).items())},
            "byStrategy": {k: counts(v) for k, v in sorted(run.counts(lambda r: r.case.strategy).items())},
        },
        "skipped": run.skipped,
        "documents": documents,
    }
