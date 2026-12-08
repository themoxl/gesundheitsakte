"""Signal analysis ("automatisch berechnet (Signalanalyse) – keine Diagnose").

A self-contained Pan-Tompkins-style QRS detector (band-pass 5-15 Hz, derivative, squaring, 150 ms moving-window
integration, adaptive signal/noise thresholds, refractory period, T-wave check and search-back), refined to the
R-peak extremum of the dominant polarity. From the beat positions it derives counts, RR intervals and the usual
time-domain variability numbers (SDNN, RMSSD), plus a signal-quality index (correlation of each beat with the median
beat) and the coverage of usable signal.

Deliberately **not** here: rhythm or disease labels, QTc, any clinical threshold or rating. The only limits are
technical: a 200 ms refractory period between detections and at least two seconds of continuous signal per segment.
"""

from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass, field

import numpy as np

from app.modules.ecg.dsp import bandpass, moving_average, resample, valid_runs

VERSION = "ga-ecg-analysis/1"
REFRACTORY_S = 0.2
MIN_SEGMENT_S = 2.0


@dataclass
class LeadAnalysis:
    lead: str
    version: str
    fs: float
    duration_ms: float
    usable_ms: float
    coverage: float  # usable samples / all samples (0..1)
    beats: int
    r_peaks_ms: list[float] = field(default_factory=list)
    rr_ms: list[float] = field(default_factory=list)
    rr_at_ms: list[float] = field(default_factory=list)  # time of the second beat of each RR interval
    hr_mean: float | None = None
    hr_min: float | None = None
    hr_max: float | None = None
    rr_mean_ms: float | None = None
    sdnn_ms: float | None = None
    rmssd_ms: float | None = None
    sqi: float | None = None  # mean correlation of beats with the median beat (0..1)

    def as_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> dict:
        """Everything except the per-beat lists (stored with the trace for Thea, search and the list view)."""
        data = self.as_dict()
        for key in ("r_peaks_ms", "rr_ms", "rr_at_ms"):
            data.pop(key)
        return data


def _local_maxima(x: np.ndarray) -> np.ndarray:
    if x.size < 3:
        return np.zeros(0, dtype=int)
    inner = (x[1:-1] >= x[:-2]) & (x[1:-1] > x[2:])
    return np.flatnonzero(inner) + 1


def _suppress(candidates: np.ndarray, heights: np.ndarray, distance: int) -> np.ndarray:
    """Keep the highest candidate within every ``distance`` window (non-maximum suppression)."""
    keep: list[int] = []
    for i in np.argsort(-heights[candidates], kind="stable"):
        c = int(candidates[i])
        if all(abs(c - k) >= distance for k in keep):
            keep.append(c)
    return np.array(sorted(keep), dtype=int)


def detect_qrs(x: np.ndarray, fs: float) -> np.ndarray:
    """Indices of QRS complexes (Pan-Tompkins decision rules on the integrated signal)."""
    if x.size < int(MIN_SEGMENT_S * fs) or fs < 50:
        return np.zeros(0, dtype=int)
    filtered = bandpass(x, fs, 5.0, 15.0)
    deriv = np.zeros_like(filtered)
    deriv[2:-2] = (-filtered[:-4] - 2 * filtered[1:-3] + 2 * filtered[3:-1] + filtered[4:]) / 8.0
    integrated = moving_average(deriv**2, round(0.150 * fs))
    refractory = int(REFRACTORY_S * fs)
    candidates = _suppress(_local_maxima(integrated), integrated, refractory)
    if candidates.size == 0:
        return candidates
    learn = integrated[: int(2 * fs)]
    spki = 0.25 * float(learn.max())
    npki = 0.5 * float(learn.mean())
    threshold = npki + 0.25 * (spki - npki)
    slope = np.abs(deriv)
    accepted: list[int] = []
    rr: list[int] = []
    skipped: list[int] = []
    for c in candidates:
        c = int(c)
        peak = float(integrated[c])
        if accepted and c - accepted[-1] < refractory:
            continue
        # search-back: a long pause since the last beat -> accept the best skipped candidate above half threshold
        if accepted and rr:
            mean_rr = float(np.mean(rr[-8:]))
            if c - accepted[-1] > 1.66 * mean_rr:
                window = [s for s in skipped if s - accepted[-1] >= refractory and c - s >= refractory]
                best = max(window, key=lambda s: integrated[s], default=None)
                if best is not None and integrated[best] > 0.5 * threshold:
                    rr.append(best - accepted[-1])
                    accepted.append(best)
                    spki = 0.25 * float(integrated[best]) + 0.75 * spki
                    threshold = npki + 0.25 * (spki - npki)
        if peak > threshold and (not accepted or c - accepted[-1] >= refractory):
            if accepted and c - accepted[-1] < int(0.36 * fs):
                # T-wave check: a candidate soon after a beat needs at least half its slope
                here = float(slope[max(0, c - refractory // 2) : c + 1].max(initial=0.0))
                last = float(slope[max(0, accepted[-1] - refractory // 2) : accepted[-1] + 1].max(initial=0.0))
                if here < 0.5 * last:
                    npki = 0.125 * peak + 0.875 * npki
                    threshold = npki + 0.25 * (spki - npki)
                    skipped.append(c)
                    continue
            if accepted:
                rr.append(c - accepted[-1])
            accepted.append(c)
            spki = 0.125 * peak + 0.875 * spki
        else:
            npki = 0.125 * peak + 0.875 * npki
            skipped.append(c)
        threshold = npki + 0.25 * (spki - npki)
    return np.array(accepted, dtype=int)


def refine_r_peaks(x: np.ndarray, fs: float, qrs: np.ndarray) -> np.ndarray:
    """Move each detection to the extremum of the dominant QRS polarity within ±90 ms (0.5-40 Hz signal)."""
    if qrs.size == 0:
        return qrs
    clean = bandpass(x, fs, 0.5, 40.0)
    half = int(0.09 * fs)
    windows = [(max(0, q - half), min(x.size, q + half + 1)) for q in qrs]
    highs = np.array([clean[a:b].max() for a, b in windows])
    lows = np.array([clean[a:b].min() for a, b in windows])
    positive = float(np.median(highs)) >= float(np.median(-lows))
    peaks = [a + int(np.argmax(clean[a:b]) if positive else np.argmin(clean[a:b])) for a, b in windows]
    out: list[int] = []
    for p in peaks:
        if out and p - out[-1] < int(REFRACTORY_S * fs):
            if (clean[p] if positive else -clean[p]) > (clean[out[-1]] if positive else -clean[out[-1]]):
                out[-1] = p
            continue
        out.append(p)
    return np.array(out, dtype=int)


def _sqi(x: np.ndarray, fs: float, peaks: np.ndarray) -> float | None:
    before, after = int(0.2 * fs), int(0.4 * fs)
    clean = bandpass(x, fs, 0.5, 40.0)
    beats = [clean[p - before : p + after] for p in peaks if p - before >= 0 and p + after <= clean.size]
    if len(beats) < 3:
        return None
    matrix = np.array(beats)
    template = np.median(matrix, axis=0)
    template = template - template.mean()
    norm_t = float(np.linalg.norm(template))
    if norm_t == 0:
        return None
    scores = []
    for beat in matrix:
        centred = beat - beat.mean()
        norm_b = float(np.linalg.norm(centred))
        scores.append(0.0 if norm_b == 0 else max(0.0, float(centred @ template) / (norm_b * norm_t)))
    return float(np.mean(scores))


def analyze_lead(values: np.ndarray, fs: float, lead: str = "", *, start_ms: float = 0.0) -> LeadAnalysis:
    """Analyse one uniformly sampled lead (NaN = no signal). Segments shorter than two seconds are not used."""
    values = values.astype(float)
    total = values.size
    runs = valid_runs(values, int(MIN_SEGMENT_S * fs))
    peaks_all: list[int] = []
    rr: list[float] = []
    rr_at: list[float] = []
    sqis: list[tuple[float, int]] = []
    for a, b in runs:
        segment = values[a:b] - float(np.median(values[a:b]))
        peaks = refine_r_peaks(segment, fs, detect_qrs(segment, fs))
        peaks_all.extend(int(a + p) for p in peaks)
        for p, q in itertools.pairwise(peaks):
            rr.append(float(q - p) * 1000.0 / fs)
            rr_at.append(start_ms + float(a + q) * 1000.0 / fs)
        quality = _sqi(segment, fs, peaks)
        if quality is not None:
            sqis.append((quality, len(peaks)))
    usable = sum(b - a for a, b in runs)
    result = LeadAnalysis(
        lead=lead,
        version=VERSION,
        fs=fs,
        duration_ms=round(total * 1000.0 / fs, 1),
        usable_ms=round(usable * 1000.0 / fs, 1),
        coverage=round(usable / total, 4) if total else 0.0,
        beats=len(peaks_all),
        r_peaks_ms=[round(start_ms + p * 1000.0 / fs, 1) for p in peaks_all],
        rr_ms=[round(v, 1) for v in rr],
        rr_at_ms=[round(v, 1) for v in rr_at],
    )
    if rr:
        arr = np.array(rr)
        result.rr_mean_ms = round(float(arr.mean()), 1)
        result.hr_mean = round(60000.0 / float(arr.mean()), 1)
        result.hr_min = round(60000.0 / float(arr.max()), 1)
        result.hr_max = round(60000.0 / float(arr.min()), 1)
        if arr.size >= 2:
            result.sdnn_ms = round(float(np.std(arr, ddof=1)), 1)
            result.rmssd_ms = round(float(np.sqrt(np.mean(np.diff(arr) ** 2))), 1)
    if sqis:
        weight = sum(n for _, n in sqis)
        result.sqi = round(sum(q * n for q, n in sqis) / weight, 3)
    return result


def uniform(time_ms: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, float, float]:
    """``(values, fs, start_ms)`` on a uniform grid; irregular timestamps (CSV) are resampled at their median step."""
    if time_ms.size < 2:
        return values.astype(float), 1.0, float(time_ms[0]) if time_ms.size else 0.0
    steps = np.diff(time_ms)
    step = float(time_ms[-1] - time_ms[0]) / (time_ms.size - 1)  # mean step: robust to jitter
    if step <= 0:
        return values.astype(float), 1.0, float(time_ms[0])
    fs = 1000.0 / step
    if np.allclose(steps, step, rtol=1e-3, atol=1e-6):
        return values.astype(float), fs, float(time_ms[0])
    return resample(time_ms, values, fs, float(time_ms[0]), float(time_ms[-1])), fs, float(time_ms[0])
