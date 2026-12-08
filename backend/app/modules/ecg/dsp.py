"""Small, self-contained signal helpers (numpy only; scipy is not a dependency).

Shared by the digitizer (scan), the vector import (PDF), the smartwatch import and the signal analysis. Nothing here
interprets a signal medically; the helpers only filter, resample and locate technical features such as the
rectangular 1 mV calibration pulse of a printout.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

TARGET_FS = 500.0  # Hz - every reconstructed trace is resampled to this rate


def as_array(values: list[float | None] | np.ndarray) -> np.ndarray:
    """Float array with ``None`` -> NaN."""
    if isinstance(values, np.ndarray):
        return values.astype(float)
    return np.array([np.nan if v is None else float(v) for v in values], dtype=float)


def to_json_list(values: np.ndarray, decimals: int = 4) -> list[float | None]:
    """Rounded floats with NaN -> ``None`` (JSON has no NaN)."""
    rounded = np.round(values.astype(float), decimals)
    return [None if not np.isfinite(v) else float(v) for v in rounded]


def moving_average(x: np.ndarray, n: int) -> np.ndarray:
    """Centered moving average of length ``n`` (same length as ``x``, edges use the available samples)."""
    n = max(1, int(n))
    if n == 1 or x.size == 0:
        return x.astype(float)
    kernel = np.ones(n) / n
    padded = np.pad(x.astype(float), (n // 2, n - 1 - n // 2), mode="edge")
    return np.convolve(padded, kernel, mode="valid")


def bandpass(x: np.ndarray, fs: float, low: float, high: float) -> np.ndarray:
    """Zero-phase band-pass via FFT with cosine edges (no ringing-prone brick wall)."""
    n = x.size
    if n < 4:
        return np.zeros_like(x, dtype=float)
    size = 1 << int(np.ceil(np.log2(2 * n)))
    spectrum = np.fft.rfft(x - np.mean(x), n=size)
    freqs = np.fft.rfftfreq(size, d=1.0 / fs)
    gain = np.ones_like(freqs)
    edge = max(0.3, 0.25 * low) if low > 0 else 0.0
    if low > 0:
        gain[freqs <= low - edge] = 0.0
        ramp = (freqs > low - edge) & (freqs < low)
        gain[ramp] = 0.5 - 0.5 * np.cos(np.pi * (freqs[ramp] - (low - edge)) / edge)
    top = min(high, fs / 2)
    hedge = max(1.0, 0.25 * top)
    gain[freqs >= top + hedge] = 0.0
    ramp = (freqs > top) & (freqs < top + hedge)
    gain[ramp] = 0.5 + 0.5 * np.cos(np.pi * (freqs[ramp] - top) / hedge)
    return np.fft.irfft(spectrum * gain, n=size)[:n]


def valid_runs(values: np.ndarray, min_len: int = 1) -> list[tuple[int, int]]:
    """``[start, end)`` index ranges of consecutive finite samples with at least ``min_len`` samples."""
    finite = np.isfinite(values).astype(np.int8)
    if finite.size == 0:
        return []
    edges = np.diff(np.concatenate(([0], finite, [0])))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    return [(int(a), int(b)) for a, b in zip(starts, ends, strict=True) if b - a >= min_len]


def fill_short_gaps(values: np.ndarray, max_len: int) -> np.ndarray:
    """Linear interpolation across NaN gaps of at most ``max_len`` samples that have data on both sides."""
    out = values.astype(float).copy()
    nan = ~np.isfinite(out)
    if not nan.any() or max_len <= 0:
        return out
    edges = np.diff(np.concatenate(([0], nan.astype(np.int8), [0])))
    for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1), strict=True):
        if a == 0 or b >= out.size or b - a > max_len:
            continue
        out[a:b] = np.interp(np.arange(a, b), [a - 1, b], [out[a - 1], out[b]])
    return out


def resample(t_ms: np.ndarray, values: np.ndarray, fs: float, start_ms: float, end_ms: float) -> np.ndarray:
    """Values on the uniform grid ``start_ms + k / fs`` up to ``end_ms``; NaN where an input neighbour is NaN.

    ``t_ms`` must be non-decreasing. Gaps (NaN) stay gaps; nothing is invented across them.
    """
    count = max(0, int(np.floor((end_ms - start_ms) * fs / 1000.0 + 1e-9)) + 1)
    grid = start_ms + np.arange(count) * 1000.0 / fs
    if t_ms.size == 0 or count == 0:
        return np.full(count, np.nan)
    finite = np.isfinite(values)
    if not finite.any():
        return np.full(count, np.nan)
    filled = np.interp(t_ms, t_ms[finite], values[finite])
    out = np.interp(grid, t_ms, filled, left=np.nan, right=np.nan)
    validity = np.interp(grid, t_ms, finite.astype(float), left=0.0, right=0.0)
    out[validity < 0.999] = np.nan
    return out


def mode_value(values: np.ndarray, resolution: float) -> float:
    """Most frequent value (histogram peak, lightly smoothed) - the isoelectric level of an ECG strip."""
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return float("nan")
    low, high = float(finite.min()), float(finite.max())
    if high - low < resolution:
        return float(np.median(finite))
    bins = max(4, int(np.ceil((high - low) / resolution)))
    hist, edges = np.histogram(finite, bins=bins, range=(low, high))
    smooth = moving_average(hist.astype(float), 3)
    i = int(np.argmax(smooth))
    return float((edges[i] + edges[i + 1]) / 2)


def baseline(values: np.ndarray, window: int, resolution: float) -> np.ndarray:
    """Slowly varying isoelectric line: histogram modes of overlapping windows, fitted with a low-order polynomial.

    A slight rotation of a scan becomes a linear trend, baseline wander a gentle curve; the QRS/T waves barely move
    the mode because the isoelectric segments dominate every window.
    """
    n = values.size
    level = mode_value(values, resolution)
    if n == 0 or not np.isfinite(level):
        return np.full(n, level)
    window = max(8, int(window))
    centers, modes = [], []
    for start in range(0, max(1, n - window // 2), max(1, window // 2)):
        part = values[start : start + window]
        if np.isfinite(part).sum() >= max(8, window // 4):
            centers.append(start + min(window, part.size) / 2)
            modes.append(mode_value(part, resolution))
    if len(modes) < 3:
        return np.full(n, level)
    centers_arr, modes_arr = np.array(centers), np.array(modes)
    degree = 1 if len(modes) < 6 else 2
    # robust: drop windows far from the global level before fitting (a window full of a calibration pulse)
    spread = np.median(np.abs(modes_arr - np.median(modes_arr))) * 4 + resolution * 4
    keep = np.abs(modes_arr - np.median(modes_arr)) <= spread
    if keep.sum() < degree + 2:
        return np.full(n, level)
    coeffs = np.polyfit(centers_arr[keep], modes_arr[keep], degree)
    return np.polyval(coeffs, np.arange(n))


@dataclass
class Calibration:
    start: int  # first index of the pulse (rising edge)
    end: int  # last index of the pulse (falling edge)
    height: float  # in the units of the input (mm on paper)
    width: float  # in the units of ``x`` (mm on paper)


def detect_calibration(x_mm: np.ndarray, y_mm: np.ndarray, search_mm: float = 45.0) -> Calibration | None:
    """The rectangular reference pulse (usually 1 mV, 200 ms) at the start of a printed strip.

    ``x_mm``/``y_mm``: positions on paper, ``y`` upwards and relative to the isoelectric line. A pulse is a
    flat plateau 4-25 mm away from the baseline, 2-12 mm wide, entered and left by near-vertical edges, with
    baseline on both sides. Only the first ``search_mm`` of the strip are searched.
    """
    if x_mm.size < 10:
        return None
    region = np.flatnonzero(np.isfinite(y_mm) & (x_mm <= x_mm[np.isfinite(x_mm)].min() + search_mm))
    if region.size < 10:
        return None
    best: Calibration | None = None
    for sign in (1.0, -1.0):
        yy = sign * y_mm
        high = np.isfinite(yy) & (yy >= 4.0)
        idx = region[high[region]]
        if idx.size == 0:
            continue
        # contiguous runs (in index space) of samples above 4 mm
        breaks = np.flatnonzero(np.diff(idx) > 1)
        runs = np.split(idx, breaks + 1)
        for run in runs:
            if run.size < 3:
                continue
            a, b = int(run[0]), int(run[-1])
            width = float(x_mm[b] - x_mm[a])
            if not 2.0 <= width <= 12.0:
                continue
            plateau = yy[a : b + 1]
            core = plateau[plateau.size // 5 : max(plateau.size // 5 + 1, plateau.size - plateau.size // 5)]
            height = float(np.median(core))
            if not 4.0 <= height <= 25.0 or float(np.std(core)) > max(0.35, 0.04 * height):
                continue
            # near-vertical edges: within 0.8 mm the signal moves from baseline to the plateau
            before = np.flatnonzero((x_mm < x_mm[a]) & (x_mm >= x_mm[a] - 2.5) & np.isfinite(yy))
            after = np.flatnonzero((x_mm > x_mm[b]) & (x_mm <= x_mm[b] + 2.5) & np.isfinite(yy))
            if before.size == 0 or after.size == 0:
                continue
            if abs(float(np.median(yy[before]))) > 0.25 * height or abs(float(np.median(yy[after]))) > 0.25 * height:
                continue
            rise = x_mm[a] - x_mm[before[np.abs(yy[before]) < 0.25 * height]].max(initial=-np.inf)
            fall = x_mm[after[np.abs(yy[after]) < 0.25 * height]].min(initial=np.inf) - x_mm[b]
            if rise > 0.8 or fall > 0.8:
                continue
            candidate = Calibration(start=a, end=b, height=height, width=width)
            if best is None or candidate.start < best.start:
                best = candidate
        if best is not None:
            break  # an upward pulse wins; a downward one is unusual but measured the same way (magnitude)
    return best
