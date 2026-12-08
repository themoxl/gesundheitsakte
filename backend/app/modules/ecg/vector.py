"""Vector import: ECG curves drawn as paths in device-generated PDFs (ECG machines, smartwatch PDF exports).

Higher fidelity than a scan: the polyline points are the device's own plot. Steps:

1. pdfplumber lists the page's ``curve`` and ``line`` objects (points in PDF points, ``top`` downwards).
2. **Grid**: axis-parallel lines give the 1 mm spacing (most frequent distance between neighbouring grid lines;
   a 5 mm-only grid is recognised). Without a grid the PDF's own scale is used (1 mm = 72/25.4 pt).
3. **Trace**: dark, non-axis-parallel segments are chained into polylines (end point = start point of the next);
   long polylines that run left to right are kept and grouped into rows (overlapping vertical range).
4. **Units**: x -> ms via the paper speed, y -> mV via the gain and the row's isoelectric line (histogram mode);
   the 1 mV calibration pulse is detected (gain when not given) and blanked; resampled to 500 Hz.

Rows are either simultaneous leads ("parallel", e.g. I/II/III) or consecutive sections of one lead
("sequential", e.g. a 30 s smartwatch recording printed as three 10 s rows).
"""

from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np

from app.modules.ecg.dsp import TARGET_FS, baseline, detect_calibration, resample

ALGORITHM = "ga-ecg-vector/1"
PT_PER_MM = 72.0 / 25.4
DEFAULT_GAIN = 10.0
Layout = Literal["parallel", "sequential"]


class VectorError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class VectorParams:
    speed: float = 25.0
    gain: float | None = None
    crop: tuple[float, float, float, float] | None = None  # x, y, w, h as fractions of the page
    layout: Layout = "parallel"
    detect_calibration: bool = True
    fs: float = TARGET_FS


@dataclass
class VectorRow:
    values: np.ndarray  # mV at fs (NaN = no signal), time 0 = left edge of the region
    top_pt: float
    bottom_pt: float
    points: int
    gain: float
    calibration: dict | None


@dataclass
class VectorResult:
    fs: float
    rows: list[VectorRow]
    pt_per_mm: float
    grid_method: str  # "grid" | "page_scale"
    region: tuple[float, float, float, float]  # x0, top, x1, bottom in pt
    page_size: tuple[float, float]
    duration_ms: float
    polylines: int
    warnings: list[str] = field(default_factory=list)


def _points(obj: dict[str, Any]) -> list[tuple[float, float]]:
    pts = obj.get("pts") or []
    out: list[tuple[float, float]] = []
    for p in pts:
        try:
            out.append((float(p[0]), float(p[1])))
        except (TypeError, ValueError, IndexError):
            continue
    if not out and obj.get("object_type") == "line":
        out = [(float(obj["x0"]), float(obj["top"])), (float(obj["x1"]), float(obj["bottom"]))]
    return out


def _rgb(color: Any) -> tuple[float, float, float] | None:
    if color is None:
        return None
    if isinstance(color, int | float):
        return float(color), float(color), float(color)
    values = list(color) if isinstance(color, list | tuple) else []
    try:
        if len(values) == 1:
            gray = float(values[0])
            return gray, gray, gray
        if len(values) == 3:
            return float(values[0]), float(values[1]), float(values[2])
        if len(values) == 4:  # CMYK
            c, m, y, k = (float(v) for v in values)
            return (1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k)
    except (TypeError, ValueError):
        return None
    return None


def _is_grid_color(rgb: tuple[float, float, float] | None) -> bool:
    if rgb is None:
        return False
    r, g, b = rgb
    return r - (g + b) / 2 > 0.12 or (min(rgb) > 0.6)  # reddish/pink or very light


def _spacing(positions: list[float]) -> float | None:
    """Most frequent distance between neighbouring grid lines, averaged over the lines that share it."""
    unique = sorted({round(p, 3) for p in positions})
    if len(unique) < 6:
        return None
    raw = [b - a for a, b in itertools.pairwise(unique) if b - a > 0.5]
    if not raw:
        return None
    common, count = Counter(round(d, 1) for d in raw).most_common(1)[0]
    if count < 4:
        return None
    close = [d for d in raw if abs(d - common) <= 0.15]
    return float(np.median(close))


def _chain(segments: list[list[tuple[float, float]]], tolerance: float = 0.6) -> list[list[tuple[float, float]]]:
    """Join segments whose end meets the next start (devices often stroke a curve as many short pieces)."""
    pending = sorted(segments, key=lambda s: s[0][0])
    chains: list[list[tuple[float, float]]] = []
    by_end: dict[tuple[int, int], int] = {}

    def key(p: tuple[float, float]) -> tuple[int, int]:
        return round(p[0] / tolerance), round(p[1] / tolerance)

    for seg in pending:
        k = key(seg[0])
        hit = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                cand = by_end.get((k[0] + dx, k[1] + dy))
                if cand is not None:
                    end = chains[cand][-1]
                    if abs(end[0] - seg[0][0]) <= tolerance and abs(end[1] - seg[0][1]) <= tolerance:
                        hit = cand
                        break
            if hit is not None:
                break
        if hit is None:
            chains.append(list(seg))
            by_end[key(seg[-1])] = len(chains) - 1
        else:
            by_end.pop(key(chains[hit][-1]), None)
            chains[hit].extend(seg[1:])
            by_end[key(chains[hit][-1])] = hit
    return chains


def _rows(polylines: list[list[tuple[float, float]]]) -> list[list[list[tuple[float, float]]]]:
    """Group polylines into rows by overlapping vertical extent (top to bottom)."""
    boxes = sorted(
        ((min(p[1] for p in pl), max(p[1] for p in pl), pl) for pl in polylines), key=lambda b: (b[0] + b[1]) / 2
    )
    rows: list[list[Any]] = []
    for top, bottom, pl in boxes:
        if rows and top <= rows[-1][1] - 0.25 * (rows[-1][1] - rows[-1][0]):
            rows[-1][0], rows[-1][1] = min(rows[-1][0], top), max(rows[-1][1], bottom)
            rows[-1][2].append(pl)
        else:
            rows.append([top, bottom, [pl]])
    return [row[2] for row in rows]


def extract(path: Path, page_no: int, params: VectorParams) -> VectorResult:
    """Read the vector curves of one PDF page. Raises :class:`VectorError` (``ecg_no_vector_trace``)."""
    import pdfplumber

    with pdfplumber.open(str(path)) as pdf:
        if not 1 <= page_no <= len(pdf.pages):
            raise VectorError("page_not_found", "Page out of range")
        page = pdf.pages[page_no - 1]
        width, height = float(page.width), float(page.height)
        objects = list(page.curves) + list(page.lines)
    if params.crop:
        cx, cy, cw, ch = params.crop
        region = (cx * width, cy * height, (cx + cw) * width, (cy + ch) * height)
    else:
        region = (0.0, 0.0, width, height)
    x0, top, x1, bottom = region

    def inside(p: tuple[float, float]) -> bool:
        return x0 - 0.01 <= p[0] <= x1 + 0.01 and top - 0.01 <= p[1] <= bottom + 0.01

    vertical: list[float] = []
    horizontal: list[float] = []
    segments: list[list[tuple[float, float]]] = []
    for obj in objects:
        pts = [p for p in _points(obj) if inside(p)]
        if len(pts) < 2:
            continue
        color = _rgb(obj.get("stroking_color"))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if max(xs) - min(xs) < 0.05 and len(pts) == 2:
            vertical.append(xs[0])
            continue
        flat = max(ys) - min(ys) < 0.05 and len(pts) == 2
        if flat and (_is_grid_color(color) or max(xs) - min(xs) > 0.5 * (x1 - x0)):
            horizontal.append(ys[0])
            continue
        if _is_grid_color(color):
            continue
        segments.append(pts)
    warnings: list[str] = []
    spacing = _spacing(vertical) or _spacing(horizontal)
    if spacing is None:
        pt_per_mm, method = PT_PER_MM, "page_scale"
        warnings.append("grid_page_scale")
    else:
        # a grid of 5 mm lines only: pick the interpretation closer to the PDF's 1:1 scale
        as_minor, as_major = spacing, spacing / 5
        pt_per_mm = as_minor if abs(np.log(as_minor / PT_PER_MM)) <= abs(np.log(as_major / PT_PER_MM)) else as_major
        method = "grid"
    polylines = []
    for chain in _chain(segments):
        xs = np.array([p[0] for p in chain])
        if xs.size < 8 or (xs.max() - xs.min()) < 8 * pt_per_mm:
            continue
        steps = np.diff(xs)
        if (steps < -0.05).sum() > 0.05 * steps.size:  # not a left-to-right curve (text, symbols, frames)
            continue
        polylines.append(chain)
    if not polylines:
        raise VectorError("ecg_no_vector_trace", "No vector ECG curve found on this page")
    end_ms = (x1 - x0) / pt_per_mm / params.speed * 1000.0
    rows: list[VectorRow] = []
    for row in _rows(polylines):
        rows.append(_row(row, x0, pt_per_mm, params, end_ms, warnings))
    duration = end_ms
    if params.layout == "sequential" and len(rows) > 1:
        rows, duration = _concatenate(rows, params.fs)
    return VectorResult(
        fs=params.fs,
        rows=rows,
        pt_per_mm=pt_per_mm,
        grid_method=method,
        region=region,
        page_size=(width, height),
        duration_ms=duration,
        polylines=len(polylines),
        warnings=sorted(set(warnings)),
    )


def _row(
    polylines: list[list[tuple[float, float]]],
    x0: float,
    pt_per_mm: float,
    params: VectorParams,
    end_ms: float,
    warnings: list[str],
) -> VectorRow:
    xs_parts, ys_parts = [], []
    ordered = sorted(polylines, key=lambda pl: pl[0][0])
    for index, pl in enumerate(ordered):
        xs = np.array([p[0] for p in pl], dtype=float)
        ys = np.array([p[1] for p in pl], dtype=float)
        xs_parts.append(xs)
        ys_parts.append(ys)
        if index + 1 < len(ordered) and ordered[index + 1][0][0] - pl[-1][0] > 1.5 * pt_per_mm:
            xs_parts.append(np.array([pl[-1][0] + 0.01, ordered[index + 1][0][0] - 0.01]))
            ys_parts.append(np.array([np.nan, np.nan]))  # an explicit gap between pieces
    x = np.concatenate(xs_parts)
    y = np.concatenate(ys_parts)
    x = np.maximum.accumulate(x + np.arange(x.size) * 1e-7)  # keep the drawing order of vertical edges
    finite = np.isfinite(y)
    t_raw = (x - x0) / pt_per_mm / params.speed * 1000.0
    up_mm = resample(t_raw, -y / pt_per_mm, params.fs, 0.0, end_ms)
    base = baseline(up_mm, round(1.5 * params.fs), 0.02)
    y_mm = up_mm - base
    x_mm = np.arange(up_mm.size) / params.fs * params.speed
    gain = params.gain or DEFAULT_GAIN
    calibration = None
    if params.detect_calibration:
        found = detect_calibration(x_mm, y_mm)
        if found is not None:
            start_mm, end_mm = float(x_mm[found.start]) - 1.0, float(x_mm[found.end]) + 1.0
            y_mm[(x_mm >= start_mm) & (x_mm <= end_mm)] = np.nan
            calibration = {
                "heightMm": round(found.height, 2),
                "widthMm": round(found.width, 2),
                "startMs": round(max(0.0, start_mm) / params.speed * 1000.0, 1),
                "endMs": round(end_mm / params.speed * 1000.0, 1),
            }
            if params.gain is None:
                gain = found.height
            elif abs(found.height - params.gain) / params.gain > 0.15:
                warnings.append("calibration_mismatch")
    if calibration is None and params.gain is None:
        warnings.append("gain_assumed")
    values = y_mm / gain
    return VectorRow(
        values=values,
        top_pt=float(np.nanmin(y)),
        bottom_pt=float(np.nanmax(y)),
        points=int(finite.sum()),
        gain=round(float(gain), 3),
        calibration=calibration,
    )


def _concatenate(rows: list[VectorRow], fs: float) -> tuple[list[VectorRow], float]:
    """Sequential rows -> one lead: each row's signal (without its leading/trailing empty part) one after another."""
    parts = []
    for row in rows:
        finite = np.flatnonzero(np.isfinite(row.values))
        if finite.size:
            parts.append(row.values[finite[0] : finite[-1] + 1])
    values = np.concatenate(parts) if parts else np.zeros(0)
    first = rows[0]
    merged = VectorRow(
        values=values,
        top_pt=min(r.top_pt for r in rows),
        bottom_pt=max(r.bottom_pt for r in rows),
        points=sum(r.points for r in rows),
        gain=first.gain,
        calibration=first.calibration,
    )
    return [merged], (values.size - 1) * 1000.0 / fs if values.size else 0.0
