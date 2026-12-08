"""Trace storage and the cached signal analysis (service layer, never commits)."""

from __future__ import annotations

from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.ecg import analysis as ana
from app.modules.ecg.dsp import as_array, to_json_list
from app.modules.ecg.models import EcgComment, EcgExam, EcgTrace
from app.modules.ecg.schemas import EcgAnalysisSummary, EcgRect, EcgTraceData, EcgTraceRead

DECIMALS = {"csv": 6, "smartwatch": 6, "pdf_vector": 4, "digitized": 4}


def pack(
    fs: float | None,
    leads: dict[str, np.ndarray],
    *,
    t0_ms: float = 0.0,
    time_ms: np.ndarray | None = None,
    decimals: int = 4,
) -> dict[str, Any]:
    """Storage format of ``EcgTrace.data`` (NaN -> null)."""
    data: dict[str, Any] = {
        "fs": fs,
        "t0Ms": t0_ms,
        "leads": {name: to_json_list(values, decimals) for name, values in leads.items()},
    }
    if time_ms is not None:
        data["timeMs"] = [round(float(t), 6) for t in time_ms]
    return data


def unpack(trace: EcgTrace) -> tuple[np.ndarray, dict[str, np.ndarray], float | None]:
    """``(time_ms, leads, fs)`` of a stored trace."""
    data = trace.data or {}
    leads = {name: as_array(values) for name, values in (data.get("leads") or {}).items()}
    count = max((v.size for v in leads.values()), default=0)
    fs = data.get("fs")
    if data.get("timeMs") is not None:
        time_ms = np.array(data["timeMs"], dtype=float)
    else:
        time_ms = float(data.get("t0Ms") or 0.0) + np.arange(count) * 1000.0 / float(fs or 1.0)
    return time_ms, leads, float(fs) if fs else None


def trace_data(trace: EcgTrace) -> EcgTraceData:
    time_ms, leads, fs = unpack(trace)
    return EcgTraceData(
        trace_id=trace.id,
        fs=fs,
        time_ms=[round(float(t), 3) for t in time_ms],
        leads={name: to_json_list(values, DECIMALS.get(trace.source, 4)) for name, values in leads.items()},
    )


def _analyze_all(trace: EcgTrace) -> dict[str, Any]:
    time_ms, leads, fs = unpack(trace)
    results = []
    for name, values in leads.items():
        if fs:
            uniform, rate, start = values, fs, float(time_ms[0]) if time_ms.size else 0.0
        else:
            uniform, rate, start = ana.uniform(time_ms, values)
        results.append(ana.analyze_lead(uniform, rate, name, start_ms=start).as_dict())
    primary = None
    if results:
        best = max(results, key=lambda r: (r["beats"] > 0, (r["sqi"] or 0.0) * r["coverage"], r["beats"]))
        primary = best["lead"]
    return {"version": ana.VERSION, "primary": primary, "leads": results}


def ensure_analysis(trace: EcgTrace) -> dict[str, Any]:
    """The cached analysis, recomputed when missing or from an older algorithm version (caller commits)."""
    cached = trace.analysis
    if not cached or cached.get("version") != ana.VERSION:
        cached = _analyze_all(trace)
        trace.analysis = cached
        trace.analysis_summary = summary_of(cached)
    return cached


def summary_of(analysis: dict[str, Any]) -> dict[str, Any] | None:
    primary = analysis.get("primary")
    for lead in analysis.get("leads", []):
        if lead["lead"] == primary:
            return {k: v for k, v in lead.items() if k not in ("r_peaks_ms", "rr_ms", "rr_at_ms")}
    return None


def build_trace(
    exam: EcgExam,
    *,
    source: str,
    label: str,
    fs: float | None,
    leads: dict[str, np.ndarray],
    time_ms: np.ndarray | None = None,
    t0_ms: float = 0.0,
    user_id: str | None = None,
    **provenance: Any,
) -> EcgTrace:
    """A trace with its analysis, not yet added to a session (a preview stays transient)."""
    count = max((v.size for v in leads.values()), default=0)
    if time_ms is not None and time_ms.size:
        duration = float(time_ms[-1] - time_ms[0])
    else:
        duration = (count - 1) * 1000.0 / fs if fs and count else 0.0
    trace = EcgTrace(
        person_id=exam.person_id,
        exam_id=exam.id,
        source=source,
        label=label[:200],
        leads=list(leads),
        sample_rate_hz=fs,
        sample_count=count,
        duration_ms=round(duration, 3),
        data=pack(fs, leads, t0_ms=t0_ms, time_ms=time_ms, decimals=DECIMALS.get(source, 4)),
        created_by=user_id,
        params=provenance.pop("params", {}) or {},
        source_meta=provenance.pop("source_meta", {}) or {},
        **provenance,
    )
    ensure_analysis(trace)
    return trace


def new_trace(session: Session, exam: EcgExam, **kwargs: Any) -> EcgTrace:
    """Create a trace with its analysis (added to the session, not committed)."""
    trace = build_trace(exam, **kwargs)
    session.add(trace)
    return trace


def comment_counts(session: Session, trace_ids: list[str]) -> dict[str, int]:
    if not trace_ids:
        return {}
    rows = session.execute(
        select(EcgComment.trace_id, func.count())
        .where(EcgComment.trace_id.in_(trace_ids))
        .group_by(EcgComment.trace_id)
    )
    return {trace_id: count for trace_id, count in rows if trace_id}


def trace_read(trace: EcgTrace, comment_count: int = 0) -> EcgTraceRead:
    summary = trace.analysis_summary
    return EcgTraceRead(
        id=trace.id,
        exam_id=trace.exam_id,
        person_id=trace.person_id,
        source=trace.source,  # type: ignore[arg-type]
        label=trace.label,
        leads=list(trace.leads or []),
        sample_rate_hz=trace.sample_rate_hz,
        sample_count=trace.sample_count,
        duration_ms=trace.duration_ms,
        reconstructed=trace.source == "digitized",
        document_id=trace.document_id,
        page_no=trace.page_no,
        crop=EcgRect(**trace.crop) if trace.crop else None,
        params=trace.params or {},
        algorithm=trace.algorithm,
        quality=trace.quality,
        source_meta=trace.source_meta or {},
        analysis_summary=EcgAnalysisSummary(**summary) if summary else None,
        comment_count=comment_count,
        created_by=trace.created_by,
        created_at=trace.created_at,
        updated_at=trace.updated_at,
    )


def exam_traces(session: Session, exam_id: str) -> list[EcgTrace]:
    return list(session.scalars(select(EcgTrace).where(EcgTrace.exam_id == exam_id).order_by(EcgTrace.created_at)))
