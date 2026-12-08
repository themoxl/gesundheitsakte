"""Digitizer ("Übersetzen"): reconstruct an ECG curve from a scan or photo of a paper printout.

The result is **always** a reconstruction ("rekonstruiert aus Scan – keine Originaldaten, nicht diagnostisch"):

1. **Paper**: the local paper brightness is estimated block-wise (95th percentile) so shading of a phone photo does
   not matter.
2. **Grid**: red/pink pixels (redness relative to the paper) are projected onto both axes; the autocorrelation of
   each profile gives the 1 mm period (verified by its multiples, refined at a far multiple, a 5 mm-only grid is
   recognised). Fallbacks: a manual px/mm or the render resolution of a PDF page (1:1 print scale).
3. **Grid removal / ink**: dark, non-red pixels are ink; the grid never enters the trace mask.
4. **Bands**: one strip may hold several leads (e.g. I/II/III of a Holter printout). Bands are detected from the
   row profile of the ink or given (count or explicit ranges).
5. **Trace**: per column the vertical ink runs are linked into connected components (run-based union-find); short
   components (handwriting, letters) are dropped; a dynamic programme picks, column by column, the run that keeps
   the curve continuous. Long runs (steep QRS edges) become two or three samples so peaks keep their height; the
   stroke width is taken off so the centre line is measured.
6. **Baseline + calibration**: the isoelectric line is the histogram mode (low-order fit across windows, handles a
   slightly rotated scan); the rectangular 1 mV pulse is found and gives the gain (mm/mV) when not set; it is
   blanked from the signal.
7. **Units + resampling**: px -> mm -> ms/mV (paper speed, gain) and linear resampling to 500 Hz; gaps longer than
   1.5 mm stay gaps (NaN), shorter ones are bridged.
8. **Quality**: coverage x continuity x grid confidence x (1 - ambiguity) per lead.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field, replace

import numpy as np
from PIL import Image

from app.modules.ecg.dsp import TARGET_FS, baseline, detect_calibration, resample

ALGORITHM = "ga-ecg-digitize/1"
MAX_WIDTH = 8000
MAX_PIXELS = 20_000_000  # bounds memory and time for huge crops (downscaled, px/mm scales along)
MAX_GAP_MM = 1.5
DEFAULT_GAIN = 10.0


class DigitizeError(ValueError):
    """``code`` is an API error code (``ecg_crop_too_small``, ``ecg_grid_not_found``, ``ecg_no_trace``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class DigitizeParams:
    speed: float = 25.0  # mm/s
    gain: float | None = None  # mm/mV; None = from the calibration pulse, else 10 mm/mV
    bands: int | None = None  # None = detect
    band_ranges: list[tuple[float, float]] | None = None  # (top, bottom) as fractions of the crop height
    detect_calibration: bool = True
    px_per_mm: float | None = None  # manual grid size (skips the detection)
    fallback_px_per_mm: float | None = None  # e.g. render resolution of a PDF page at 1:1 scale
    fs: float = TARGET_FS


@dataclass
class GridInfo:
    px_per_mm_x: float
    px_per_mm_y: float
    confidence: float  # 0..1 (autocorrelation strength); 0 for a manual/fallback value
    method: str  # "detected" | "manual" | "fallback"
    minor_visible: bool = True


@dataclass
class DigitizedLead:
    values: np.ndarray  # mV on the uniform grid (NaN = no signal)
    band: tuple[int, int]  # rows (top, bottom) inside the crop
    quality: float
    coverage: float
    continuity: float
    ambiguity: float
    gain: float  # mm/mV used
    calibration: dict | None  # {"heightMm", "widthMm", "startMs", "endMs"} if a pulse was found


@dataclass
class DigitizeResult:
    fs: float
    leads: list[DigitizedLead]
    grid: GridInfo
    width_px: int
    height_px: int
    duration_ms: float
    quality: float
    skew_deg: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def params(self, request: DigitizeParams, scale: float) -> dict:
        """Provenance stored with the trace (camelCase keys like the API)."""
        return {
            "algorithm": ALGORITHM,
            "paperSpeedMmS": request.speed,
            "gainMmMv": [lead.gain for lead in self.leads],
            "gainRequested": request.gain,
            "detectCalibration": request.detect_calibration,
            "bandsRequested": request.bands,
            "bandRanges": [[lead.band[0] / self.height_px, lead.band[1] / self.height_px] for lead in self.leads],
            "grid": {
                "pxPerMmX": round(self.grid.px_per_mm_x / scale, 4),
                "pxPerMmY": round(self.grid.px_per_mm_y / scale, 4),
                "confidence": round(self.grid.confidence, 3),
                "method": self.grid.method,
                "minorVisible": self.grid.minor_visible,
            },
            "calibration": [lead.calibration for lead in self.leads],
            "leadQuality": [round(lead.quality, 3) for lead in self.leads],
            "coverage": [round(lead.coverage, 3) for lead in self.leads],
            "cropPx": [round(self.width_px / scale), round(self.height_px / scale)],
            "skewDeg": self.skew_deg,
            "fs": self.fs,
            "warnings": self.warnings,
        }


# --- grid ------------------------------------------------------------------------------------------
def _autocorr(profile: np.ndarray) -> np.ndarray:
    x = profile.astype(float) - float(profile.mean())
    n = x.size
    size = 1 << int(np.ceil(np.log2(2 * n)))
    spectrum = np.fft.rfft(x, size)
    ac = np.fft.irfft(spectrum * np.conj(spectrum), size)[:n]
    if ac[0] <= 0:
        return np.zeros(n)
    ac = ac / ac[0]
    return ac * n / np.maximum(n - np.arange(n), 1)  # unbiased: long lags are not suppressed


def _peak_near(ac: np.ndarray, centre: float, tolerance: float) -> float | None:
    """Sub-sample position of the highest local maximum within ``centre ± tolerance``."""
    lo, hi = max(1, int(np.floor(centre - tolerance))), min(ac.size - 2, int(np.ceil(centre + tolerance)))
    if hi <= lo:
        return None
    i = lo + int(np.argmax(ac[lo : hi + 1]))
    if not (ac[i] >= ac[i - 1] and ac[i] >= ac[i + 1]):
        return None
    denom = ac[i - 1] - 2 * ac[i] + ac[i + 1]
    shift = 0.0 if denom == 0 else 0.5 * (ac[i - 1] - ac[i + 1]) / denom
    return i + float(np.clip(shift, -0.5, 0.5))


def grid_period(profile: np.ndarray) -> tuple[float | None, float, bool]:
    """``(px per mm, confidence, minor grid visible)`` from a projection profile of the grid strength.

    The strongest autocorrelation peak is usually the 5 mm period (thick lines); when four evenly spaced
    sub-peaks lie below it, the 1 mm period is a fifth of it. A uniform grid uses the smallest strong peak whose
    multiples are peaks too. The period is refined at the farthest usable multiple of the 5 mm period.
    """
    n = profile.size
    if n < 40 or float(np.ptp(profile)) <= 1e-6:
        return None, 0.0, False
    ac = _autocorr(profile)
    limit = n // 2
    inner = (ac[2:limit] >= ac[1 : limit - 1]) & (ac[2:limit] > ac[3 : limit + 1])
    peaks = np.flatnonzero(inner) + 2
    peaks = peaks[(ac[peaks] > 0.05) & (peaks >= 3) & (peaks <= 400)]
    if peaks.size == 0:
        return None, 0.0, False

    def has_peak(lag: float, tol: float, floor: float = 0.04) -> bool:
        found = _peak_near(ac, lag, tol)
        return found is not None and ac[round(found)] > floor

    best = float(ac[peaks].max())
    top_lag = int(peaks[np.flatnonzero(ac[peaks] >= 0.9 * best)[0]])  # first lag of the strongest period
    top = float(ac[top_lag])
    minor: float | None = None
    minor_visible = True
    # the strongest lag may span one or more 5 mm squares: take the finest even subdivision with peaks everywhere
    for divisor in (25, 20, 15, 10, 5):
        step = top_lag / divisor
        if step >= 3 and all(has_peak(k * step, max(1.0, 0.08 * step)) for k in range(1, min(divisor, 10))):
            minor = step
            break
    if minor is None:
        for lag in peaks:
            if ac[lag] < 0.5 * top:
                continue
            tol = max(1.0, 0.06 * lag)
            if all(has_peak(k * lag, tol * k) for k in (2, 3) if k * lag < limit):
                minor = float(lag)
                break
        if minor is not None and minor >= 30:
            minor, minor_visible = minor / 5.0, False  # only the 5 mm lines are visible
    if minor is None:
        return None, 0.0, False
    confidence = float(np.clip(top / 0.5, 0.0, 1.0))
    major = 5.0 * minor
    for k in (20, 10, 5, 4, 3, 2, 1):
        if k * major < limit - 2:
            far = _peak_near(ac, k * major, 0.03 * k * major + 1.5)
            if far is not None and abs(far / (5 * k) - minor) <= 0.06 * minor:
                minor = far / (5 * k)
                break
    return minor, confidence, minor_visible


def estimate_skew(strength: np.ndarray, max_deg: float = 4.0) -> float:
    """Rotation of the grid in degrees (positive = counter-clockwise), from the sharpness of rotated projections."""
    h, w = strength.shape
    factor = max(1, int(np.ceil(max(h, w) / 1400)))
    if factor > 1:
        hh, ww = h // factor * factor, w // factor * factor
        strength = strength[:hh, :ww].reshape(hh // factor, factor, ww // factor, factor).mean(axis=(1, 3))
    ys, xs = np.nonzero(strength > 0.04)
    if ys.size < 200:
        return 0.0
    weights = strength[ys, xs].astype(float)
    ys, xs = ys.astype(float), xs.astype(float)

    def score(deg: float) -> float:
        a = np.deg2rad(deg)
        total = 0.0
        for coord in (ys * np.cos(a) - xs * np.sin(a), xs * np.cos(a) + ys * np.sin(a)):
            bins = np.round(coord - coord.min()).astype(np.int64)
            hist = np.bincount(bins, weights=weights)
            total += float(hist @ hist)
        return total

    coarse = np.arange(-max_deg, max_deg + 1e-9, 0.25)
    best = float(coarse[int(np.argmax([score(d) for d in coarse]))])
    fine = np.arange(best - 0.25, best + 0.25 + 1e-9, 0.05)
    best = float(fine[int(np.argmax([score(d) for d in fine]))])
    return best if abs(best) >= 0.1 else 0.0


def _background(lum: np.ndarray, block: int) -> np.ndarray:
    h, w = lum.shape
    bh, bw = max(1, int(np.ceil(h / block))), max(1, int(np.ceil(w / block)))
    padded = np.pad(lum, ((0, bh * block - h), (0, bw * block - w)), mode="edge")
    blocks = padded.reshape(bh, block, bw, block).transpose(0, 2, 1, 3).reshape(bh, bw, block * block)
    level = np.percentile(blocks, 95, axis=2).astype(np.float32)
    up = Image.fromarray(level, mode="F").resize((w, h), Image.Resampling.BILINEAR)
    return np.maximum(np.asarray(up, dtype=np.float32), 30.0)


# --- runs, components, path -------------------------------------------------------------------------
def thin(mask: np.ndarray, max_iterations: int = 40) -> np.ndarray:
    """Zhang-Suen thinning (vectorised): strokes become one pixel wide, so a steep stroke no longer fills two
    columns and a turning point stays a turning point."""
    rows, cols = np.nonzero(mask)
    if rows.size == 0:
        return mask.copy()
    r0, r1, c0, c1 = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
    img = np.pad(mask[r0:r1, c0:c1].astype(np.uint8), 1)
    for _ in range(max_iterations):
        changed = False
        for step in (0, 1):
            p2, p3, p4 = img[:-2, 1:-1], img[:-2, 2:], img[1:-1, 2:]
            p5, p6, p7 = img[2:, 2:], img[2:, 1:-1], img[2:, :-2]
            p8, p9 = img[1:-1, :-2], img[:-2, :-2]
            neighbours = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            ring = (p2, p3, p4, p5, p6, p7, p8, p9, p2)
            transitions = sum(((ring[i] == 0) & (ring[i + 1] == 1)).astype(np.uint8) for i in range(8))
            if step == 0:
                first, second = p2 * p4 * p6, p4 * p6 * p8
            else:
                first, second = p2 * p4 * p8, p2 * p6 * p8
            remove = (
                (img[1:-1, 1:-1] == 1)
                & (neighbours >= 2)
                & (neighbours <= 6)
                & (transitions == 1)
                & (first == 0)
                & (second == 0)
            )
            if remove.any():
                img[1:-1, 1:-1][remove] = 0
                changed = True
        if not changed:
            break
    out = np.zeros_like(mask, dtype=bool)
    out[r0:r1, c0:c1] = img[1:-1, 1:-1].astype(bool)
    return out


def _column_runs(mask: np.ndarray) -> list[list[tuple[int, int]]]:
    """Per column, the vertical ink runs ``(top, bottom)`` (inclusive rows), top to bottom."""
    columns = mask.T.astype(np.int8)
    padded = np.pad(columns, ((0, 0), (1, 1)))
    diff = np.diff(padded, axis=1)
    sc, sr = np.nonzero(diff == 1)
    _ec, er = np.nonzero(diff == -1)
    runs: list[list[tuple[int, int]]] = [[] for _ in range(mask.shape[1])]
    for c, top, end in zip(sc.tolist(), sr.tolist(), er.tolist(), strict=True):
        runs[c].append((top, end - 1))
    return runs


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, a: int) -> int:
        while self.parent[a] != a:
            self.parent[a] = self.parent[self.parent[a]]
            a = self.parent[a]
        return a

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _components(runs: list[list[tuple[int, int]]]) -> tuple[list[list[int]], dict[int, tuple[int, int]]]:
    """Component id of every run (same nesting as ``runs``) and the column span of each component."""
    ids: list[list[int]] = []
    count = 0
    for col in runs:
        ids.append(list(range(count, count + len(col))))
        count += len(col)
    uf = _UnionFind(count)
    for c in range(len(runs) - 1):
        a_runs, b_runs = runs[c], runs[c + 1]
        i = j = 0
        while i < len(a_runs) and j < len(b_runs):
            (at, ab), (bt, bb) = a_runs[i], b_runs[j]
            if at <= bb + 1 and bt <= ab + 1:
                uf.union(ids[c][i], ids[c + 1][j])
            if ab < bb:
                i += 1
            else:
                j += 1
    spans: dict[int, tuple[int, int]] = {}
    comp: list[list[int]] = []
    for c, col_ids in enumerate(ids):
        roots = [uf.find(k) for k in col_ids]
        comp.append(roots)
        for r in roots:
            lo, hi = spans.get(r, (c, c))
            spans[r] = (min(lo, c), max(hi, c))
    return comp, spans


def _interval_gap(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(0, max(a[0], b[0]) - min(a[1], b[1]))


def _choose_path(
    runs: list[list[tuple[int, int]]], weights: list[list[float]], px_per_mm: float
) -> list[tuple[int, int] | None]:
    """Dynamic programme over columns: minimal vertical jumps, preference for long components."""
    width = len(runs)
    # back[c][k] = (column, index) of the predecessor of run k in column c (across empty columns)
    back: list[list[tuple[int, int]]] = [[] for _ in range(width)]
    prev_cost: np.ndarray | None = None
    prev_runs: list[tuple[int, int]] = []
    prev_col = -1
    for c in range(width):
        cands = runs[c]
        if not cands:
            continue
        emission = np.array([0.8 * (1.0 - w) for w in weights[c]])
        if prev_cost is None:
            cost = emission
            back[c] = [(-1, -1)] * len(cands)
        else:
            trans = np.array(
                [
                    [
                        _interval_gap(p, q) / px_per_mm + 0.01 * abs((p[0] + p[1]) - (q[0] + q[1])) / px_per_mm
                        for p in prev_runs
                    ]
                    for q in cands
                ]
            )
            total = trans + prev_cost[None, :]
            best = np.argmin(total, axis=1)
            cost = total[np.arange(len(cands)), best] + emission
            back[c] = [(prev_col, int(b)) for b in best]
        prev_cost, prev_runs, prev_col = cost, cands, c
    path: list[tuple[int, int] | None] = [None] * width
    if prev_cost is None:
        return path
    c, k = prev_col, int(np.argmin(prev_cost))
    while c >= 0:
        path[c] = runs[c][k]
        c, k = back[c][k]
    return path


def _samples(path: list[tuple[int, int] | None], thickness: float) -> tuple[list[float], list[float]]:
    """Column runs -> (x, y) samples of the stroke's centre line; long runs keep their extreme."""
    xs: list[float] = []
    ys: list[float] = []
    half = max(0.0, thickness / 2 - 0.5)
    last_y: float | None = None
    width = len(path)
    for c, run in enumerate(path):
        if run is None:
            last_y = None
            continue
        top, bottom = run
        length = bottom - top + 1
        if length <= 1.6 * thickness:
            y = (top + bottom) / 2
            xs.append(float(c))
            ys.append(y)
            last_y = y
            continue
        t_c, b_c = top + half, bottom - half
        nxt = path[c + 1] if c + 1 < width else None
        entry: float | None = None
        if last_y is not None:
            entry = t_c if abs(last_y - t_c) < abs(last_y - b_c) else b_c
        exit_: float | None = None
        if nxt is not None:
            d_top = _interval_gap((int(t_c), int(t_c)), nxt)
            d_bottom = _interval_gap((int(b_c), int(b_c)), nxt)
            if d_top < d_bottom:
                exit_ = t_c
            elif d_bottom < d_top:
                exit_ = b_c
        if entry is None and exit_ is None:
            entry, exit_ = t_c, b_c
        elif entry is None:
            entry = b_c if exit_ == t_c else t_c
        elif exit_ is None:
            exit_ = b_c if entry == t_c else t_c
        if entry == exit_:  # a spike that turns inside this column
            far = b_c if entry == t_c else t_c
            xs += [c - 0.3, float(c), c + 0.3]
            ys += [entry, far, entry]
        else:
            xs += [c - 0.25, c + 0.25]
            ys += [entry, exit_]
        last_y = ys[-1]
    return xs, ys


# --- bands --------------------------------------------------------------------------------------------
def _detect_bands(mask: np.ndarray, px_per_mm: float) -> list[tuple[int, int]]:
    h, w = mask.shape
    counts = mask.sum(axis=1).astype(float)
    window = max(1, round(px_per_mm))
    smooth = np.convolve(counts, np.ones(window) / window, mode="same")
    active = smooth > max(1.0, 0.002 * w)
    runs: list[list[int]] = []
    gap = round(1.5 * px_per_mm)
    y = 0
    while y < h:
        if not active[y]:
            y += 1
            continue
        start = y
        while y < h and active[y]:
            y += 1
        if runs and start - runs[-1][1] <= gap:
            runs[-1][1] = y
        else:
            runs.append([start, y])
    bands = []
    for top, bottom in runs:
        cols = mask[top:bottom].any(axis=0).mean()
        if cols >= 0.3 and bottom - top >= 2 * px_per_mm:
            bands.append((top, bottom))
    return bands


def _band_rows(mask: np.ndarray, params: DigitizeParams, px_per_mm: float) -> list[tuple[int, int]]:
    h = mask.shape[0]
    if params.band_ranges:
        rows = []
        for top, bottom in params.band_ranges:
            a, b = round(np.clip(top, 0, 1) * h), round(np.clip(bottom, 0, 1) * h)
            if b - a >= 4:
                rows.append((a, b))
        if rows:
            return rows
    detected = _detect_bands(mask, px_per_mm)
    if params.bands is None:
        return detected or [(0, h)]
    if len(detected) == params.bands:
        bands = detected
    else:
        step = h / params.bands
        return [(round(i * step), round((i + 1) * step)) for i in range(params.bands)]
    # widen detected bands to the midpoints between them (spikes may reach into the gap)
    widened = []
    for i, (top, bottom) in enumerate(bands):
        upper = 0 if i == 0 else (bands[i - 1][1] + top) // 2
        lower = h if i == len(bands) - 1 else (bottom + bands[i + 1][0]) // 2
        widened.append((upper, lower))
    return widened


# --- main ----------------------------------------------------------------------------------------------
def _grid(rgb: np.ndarray, bg: np.ndarray, params: DigitizeParams, warnings: list[str]) -> GridInfo:
    if params.px_per_mm:
        return GridInfo(params.px_per_mm, params.px_per_mm, 0.0, "manual")
    red = grid_strength(rgb, bg)
    px_x, conf_x, minor_x = grid_period(red.mean(axis=0))
    px_y, conf_y, minor_y = grid_period(red.mean(axis=1))
    if px_x is None and px_y is None:
        if params.fallback_px_per_mm:
            warnings.append("grid_fallback_resolution")
            return GridInfo(params.fallback_px_per_mm, params.fallback_px_per_mm, 0.0, "fallback")
        raise DigitizeError("ecg_grid_not_found", "No ECG grid found; set the grid size manually")
    px_x = px_x if px_x is not None else px_y
    px_y = px_y if px_y is not None else px_x
    assert px_x is not None and px_y is not None
    if abs(px_x - px_y) / max(px_x, px_y) > 0.08:
        warnings.append("grid_not_square")
    confidence = max(conf_x, conf_y) if min(conf_x, conf_y) == 0 else (conf_x + conf_y) / 2
    return GridInfo(px_x, px_y, confidence, "detected", minor_visible=minor_x or minor_y)


def grid_strength(rgb: np.ndarray, bg: np.ndarray) -> np.ndarray:
    """Redness above the paper's own tint (0 on plain paper and on ink); all zero without a visible grid."""
    redness = (rgb[..., 0] - (rgb[..., 1] + rgb[..., 2]) / 2) / bg
    strength = np.clip(redness - float(np.median(redness)), 0, None)
    if float(np.percentile(strength, 99)) < 0.04:
        return np.zeros_like(strength)
    return strength


def _otsu(values: np.ndarray) -> float:
    hist, edges = np.histogram(values, bins=128, range=(0.0, 1.0))
    total = hist.sum()
    if total == 0:
        return 0.5
    p = hist / total
    weight = np.cumsum(p)
    mean = np.cumsum(p * np.arange(128))
    between = (mean[-1] * weight - mean) ** 2 / np.maximum(weight * (1 - weight), 1e-12)
    return float(edges[int(np.argmax(between)) + 1])


def ink_mask(rgb: np.ndarray, lum: np.ndarray, bg: np.ndarray) -> np.ndarray:
    """Dark, non-red pixels. The darkness threshold adapts (Otsu over the non-red pixels, 0.3-0.62 of the paper
    brightness) so faded thermal paper still works and the darker 5 mm grid lines stay out."""
    norm = np.clip(lum / bg, 0.0, 1.0)
    redness = (rgb[..., 0] - (rgb[..., 1] + rgb[..., 2]) / 2) / bg
    neutral = redness < 0.13
    candidates = norm[neutral & (norm < 0.97)]
    threshold = float(np.clip(_otsu(candidates), 0.3, 0.62)) if candidates.size > 50 else 0.5
    # very dark pixels are ink even when sensor noise makes them look a little red
    return (norm < threshold) & (neutral | (norm < 0.6 * threshold))


def _planes(image: Image.Image) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rgb = np.asarray(image.convert("RGB"), dtype=np.float32)
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    return rgb, lum, _background(lum, max(24, min(96, image.width // 40)))


def digitize(image: Image.Image, params: DigitizeParams) -> tuple[DigitizeResult, float]:
    """Digitize a cropped strip. Returns the result and the scale applied to the crop (≤ 1 for huge crops)."""
    scale = min(1.0, MAX_WIDTH / max(1, image.width), (MAX_PIXELS / max(1, image.width * image.height)) ** 0.5)
    if scale < 1.0:
        size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        image = image.resize(size, Image.Resampling.LANCZOS)
    if image.width < 60 or image.height < 20:
        raise DigitizeError("ecg_crop_too_small", "The selected region is too small")
    params = replace(
        params,
        px_per_mm=params.px_per_mm * scale if params.px_per_mm else None,
        fallback_px_per_mm=params.fallback_px_per_mm * scale if params.fallback_px_per_mm else None,
    )
    warnings: list[str] = []
    rgb, lum, bg = _planes(image)
    skew = estimate_skew(grid_strength(rgb, bg))
    if skew:
        paper = tuple(int(v) for v in np.percentile(rgb.reshape(-1, 3), 90, axis=0))
        image = image.convert("RGB").rotate(skew, resample=Image.Resampling.BICUBIC, fillcolor=paper)
        rgb, lum, bg = _planes(image)
    grid = _grid(rgb, bg, params, warnings)
    mask = ink_mask(rgb, lum, bg)
    if not mask.any():
        raise DigitizeError("ecg_no_trace", "No dark trace found in the selected region")
    width = mask.shape[1]
    bands = _band_rows(mask, params, grid.px_per_mm_y)
    leads: list[DigitizedLead] = []
    end_ms = (width - 1) / grid.px_per_mm_x / params.speed * 1000.0
    for top, bottom in bands:
        leads.append(_lead(mask[top:bottom], (top, bottom), grid, params, end_ms, warnings))
    if not leads or all(lead.coverage == 0 for lead in leads):
        raise DigitizeError("ecg_no_trace", "No continuous trace found in the selected region")
    quality = float(np.mean([lead.quality for lead in leads]))
    result = DigitizeResult(
        fs=params.fs,
        leads=leads,
        grid=grid,
        width_px=width,
        height_px=mask.shape[0],
        duration_ms=end_ms,
        quality=quality,
        skew_deg=skew,
        warnings=sorted(set(warnings)),
    )
    return result, scale


def _lead(
    band: np.ndarray,
    rows: tuple[int, int],
    grid: GridInfo,
    params: DigitizeParams,
    end_ms: float,
    warnings: list[str],
) -> DigitizedLead:
    width = band.shape[1]
    ppm_x, ppm_y = grid.px_per_mm_x, grid.px_per_mm_y
    runs = _column_runs(thin(band))
    comp, spans = _components(runs)
    min_span = max(4.0 * ppm_x, 0.06 * width)
    longest = max((hi - lo + 1 for lo, hi in spans.values()), default=1)
    kept_runs: list[list[tuple[int, int]]] = []
    weights: list[list[float]] = []
    ambiguous = 0
    for c in range(width):
        col_runs, col_weights = [], []
        for run, root in zip(runs[c], comp[c], strict=True):
            lo, hi = spans[root]
            if hi - lo + 1 >= min_span:
                col_runs.append(run)
                col_weights.append((hi - lo + 1) / longest)
        if len(col_runs) > 1:
            ambiguous += 1
        kept_runs.append(col_runs)
        weights.append(col_weights)
    path = _choose_path(kept_runs, weights, ppm_y)
    lengths = [b - a + 1 for run in path if run is not None for a, b in [run]]
    empty = DigitizedLead(
        values=np.full(int(np.floor(end_ms * params.fs / 1000.0 + 1e-9)) + 1, np.nan),
        band=rows,
        quality=0.0,
        coverage=0.0,
        continuity=0.0,
        ambiguity=0.0,
        gain=params.gain or DEFAULT_GAIN,
        calibration=None,
    )
    if len(lengths) < 10:
        return empty
    xs, ys = _samples(path, 1.5)  # skeleton: one pixel wide
    x = np.array(xs)
    y = np.array(ys)
    # baseline from one centre value per column (uniform series)
    centre = np.full(width, np.nan)
    for c, run in enumerate(path):
        if run is not None:
            centre[c] = (run[0] + run[1]) / 2
    window = round(1.5 * params.speed * ppm_x)
    base = baseline(centre, window, 0.25)
    y_mm = (np.interp(x, np.arange(width), base) - y) / ppm_y
    x_mm = x / ppm_x
    calibration = None
    gain = params.gain or DEFAULT_GAIN
    blank = np.zeros(x.size, dtype=bool)
    if params.detect_calibration:
        found = detect_calibration(x_mm, y_mm)
        if found is not None:
            start_mm, end_mm = float(x_mm[found.start]) - 1.0, float(x_mm[found.end]) + 1.0
            blank = (x_mm >= start_mm) & (x_mm <= end_mm)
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
    mv = y_mm / gain
    mv[blank] = np.nan
    # explicit gap markers for long empty column runs (short ones are bridged by the interpolation)
    t_ms = x_mm / params.speed * 1000.0
    filled = [c for c, run in enumerate(path) if run is not None]
    gap_cols = MAX_GAP_MM * ppm_x
    markers_t: list[float] = []
    for a, b in itertools.pairwise(filled):
        if b - a > gap_cols:
            markers_t += [(a + 0.5) / ppm_x / params.speed * 1000.0, (b - 0.5) / ppm_x / params.speed * 1000.0]
    if markers_t:
        t_ms = np.concatenate([t_ms, markers_t])
        mv = np.concatenate([mv, np.full(len(markers_t), np.nan)])
    order = np.argsort(t_ms, kind="stable")
    t_ms, mv = np.maximum.accumulate(t_ms[order]), mv[order]
    values = resample(t_ms, mv, params.fs, 0.0, end_ms)
    # quality
    cal_cols = 0
    if calibration is not None:
        cal_cols = int((calibration["endMs"] - calibration["startMs"]) / 1000.0 * params.speed * ppm_x)
    first, last = (filled[0], filled[-1]) if filled else (0, 0)
    span_cols = max(1, last - first + 1 - cal_cols)
    covered = sum(1 for c in range(first, last + 1) if path[c] is not None) - cal_cols
    coverage_cols = float(np.clip(covered / span_cols, 0, 1)) * min(1.0, (last - first + 1) / max(1, width * 0.9))
    jumps = sum(
        1
        for a, b in itertools.pairwise(filled)
        if b - a == 1 and _interval_gap(path[a] or (0, 0), path[b] or (0, 0)) > 2 * ppm_y
    )
    continuity = float(max(0.0, 1.0 - 5.0 * jumps / max(1, len(filled))))
    ambiguity = ambiguous / max(1, width)
    quality = coverage_cols * (0.6 + 0.4 * grid.confidence) * continuity * (1.0 - 0.5 * ambiguity)
    finite = np.isfinite(values)
    return DigitizedLead(
        values=values,
        band=rows,
        quality=float(np.clip(quality, 0, 1)),
        coverage=float(finite.mean()) if values.size else 0.0,
        continuity=continuity,
        ambiguity=ambiguity,
        gain=round(float(gain), 3),
        calibration=calibration,
    )
