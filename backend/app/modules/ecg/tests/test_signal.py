"""Signal processing on synthetic material only: R-peak analysis, scan digitizer, vector PDF, smartwatch CSV."""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.errors import ApiError
from app.modules.ecg import analysis, digitize, dsp, smartwatch, synthetic, vector

FS = 500.0


def _aligned_error(values: np.ndarray, truth: np.ndarray, offset: int, search: int = 6) -> tuple[float, int]:
    """Smallest RMSE (mV) between the reconstruction and the truth over small time shifts, and that shift."""
    best: tuple[float, int] | None = None
    for lag in range(-search, search + 1):
        part = values[offset + lag : offset + lag + truth.size]
        ok = np.isfinite(part)
        if ok.sum() < 0.5 * truth.size:
            continue
        rmse = float(np.sqrt(np.mean((part[ok] - truth[: part.size][ok]) ** 2)))
        if best is None or rmse < best[0]:
            best = (rmse, lag)
    assert best is not None
    return best


# --- analysis ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(("hr", "noise"), [(48, 0.0), (72, 0.02), (110, 0.05), (160, 0.03)])
def test_r_peaks_and_heart_rate_on_known_rates(hr: float, noise: float) -> None:
    ecg = synthetic.synthetic_ecg(30, FS, hr, noise_mv=noise, seed=3)
    result = analysis.analyze_lead(ecg.values, FS, "II")
    assert result.beats == ecg.r_peaks_ms.size
    detected = np.array(result.r_peaks_ms)
    assert max(float(np.min(np.abs(detected - peak))) for peak in ecg.r_peaks_ms) <= 6.0  # ms
    assert result.hr_mean == pytest.approx(hr, abs=0.5)
    assert result.coverage == 1.0 and result.sqi is not None and result.sqi > 0.9
    assert result.version == analysis.VERSION


def test_rr_variability_matches_ground_truth() -> None:
    ecg = synthetic.synthetic_ecg(60, FS, 75, hrv_ms=40, seed=1)
    result = analysis.analyze_lead(ecg.values, FS)
    rr = ecg.rr_ms
    assert result.sdnn_ms == pytest.approx(float(np.std(rr, ddof=1)), abs=2.0)
    assert result.rmssd_ms == pytest.approx(float(np.sqrt(np.mean(np.diff(rr) ** 2))), abs=2.0)
    assert result.hr_min is not None and result.hr_max is not None and result.hr_min < 75 < result.hr_max
    assert len(result.rr_ms) == len(result.rr_at_ms) == result.beats - 1


def test_inverted_lead_gaps_and_short_signals() -> None:
    ecg = synthetic.synthetic_ecg(20, FS, 80)
    inverted = analysis.analyze_lead(-ecg.values, FS)
    assert inverted.beats == ecg.r_peaks_ms.size
    gapped = ecg.values.copy()
    gapped[3000:3600] = np.nan  # 1.2 s without signal
    result = analysis.analyze_lead(gapped, FS)
    assert result.coverage == pytest.approx(0.94, abs=0.001)
    assert ecg.r_peaks_ms.size - 2 <= result.beats < ecg.r_peaks_ms.size
    assert all(not 6000 <= peak <= 7200 for peak in result.r_peaks_ms)
    short = analysis.analyze_lead(ecg.values[:500], FS)  # one second: below the minimum segment
    assert short.beats == 0 and short.hr_mean is None and short.coverage == 0


def test_irregular_timestamps_are_resampled() -> None:
    ecg = synthetic.synthetic_ecg(10, FS, 70)
    time_ms = ecg.time_ms + np.where(np.arange(ecg.values.size) % 2, 0.3, 0.0)
    values, fs, start = analysis.uniform(time_ms, ecg.values)
    assert fs == pytest.approx(FS, rel=0.01) and start == 0.0
    assert analysis.analyze_lead(values, fs).beats == ecg.r_peaks_ms.size


# --- dsp helpers --------------------------------------------------------------------------------------
def test_resample_keeps_gaps_and_calibration_detection() -> None:
    t = np.array([0.0, 10.0, 20.0, 30.0, 40.0])
    v = np.array([0.0, 1.0, np.nan, 3.0, 4.0])
    out = dsp.resample(t, v, 100.0, 0.0, 40.0)  # 10 ms grid
    assert out[0] == 0 and out[1] == 1 and np.isnan(out[2]) and out[4] == 4
    x = np.linspace(0, 40, 801)
    y = np.where((x >= 5) & (x <= 10), 10.0, 0.0)
    found = dsp.detect_calibration(x, y)
    assert found is not None and found.height == pytest.approx(10.0) and 4.5 <= found.width <= 5.1
    assert dsp.detect_calibration(x, np.sin(x)) is None


# --- digitizer ----------------------------------------------------------------------------------------
def _strip(**kwargs) -> tuple[Image.Image, synthetic.StripLayout, list[np.ndarray]]:
    leads = [synthetic.synthetic_ecg(10, FS, 72, seed=i, amplitude=a).values for i, a in enumerate((1.0, 0.7, 1.2))]
    image, layout = synthetic.strip_image(leads, FS, **kwargs)
    return image, layout, leads


def test_digitize_three_lead_strip_against_ground_truth() -> None:
    image, layout, leads = _strip(noise=6, shading=0.15)
    result, scale = digitize.digitize(image, digitize.DigitizeParams(speed=25))
    assert scale == 1.0 and len(result.leads) == 3
    assert result.grid.method == "detected"
    assert result.grid.px_per_mm_x == pytest.approx(layout.px_per_mm, rel=0.005)
    assert result.grid.px_per_mm_y == pytest.approx(layout.px_per_mm, rel=0.005)
    assert result.quality > 0.8 and not result.warnings
    offset = round(layout.origin_x / layout.px_per_mm / layout.speed * FS)
    truth_peaks = synthetic.synthetic_ecg(10, FS, 72).r_peaks_ms + offset * 1000 / FS
    for lead, truth in zip(result.leads, leads, strict=True):
        assert lead.calibration is not None and lead.gain == pytest.approx(10.0, abs=0.3)  # from the 1 mV pulse
        rmse, lag = _aligned_error(lead.values, truth, offset)
        assert rmse < 0.05 and abs(lag) <= 3  # mV, samples (≤ 6 ms)
        found = analysis.analyze_lead(lead.values, FS)
        assert found.beats == truth_peaks.size
        assert max(float(np.min(np.abs(np.array(found.r_peaks_ms) - p))) for p in truth_peaks) <= 10.0
        # R amplitude within 0.1 mV
        for peak in truth_peaks[:4]:
            i = round(peak * FS / 1000)
            assert np.nanmax(lead.values[i - 8 : i + 8]) == pytest.approx(np.max(truth), abs=0.1)
        # the calibration pulse is blanked, not part of the signal
        assert np.isnan(lead.values[round(lead.calibration["startMs"] * FS / 1000) + 20])


@pytest.mark.parametrize(
    "variant",
    [
        {"px_per_mm": 6.0, "ink_width": 1},
        {"px_per_mm": 16.0, "ink_width": 3},
        {"noise": 18, "shading": 0.3},
        {"speed": 50.0},
        {"calibration": False},
    ],
)
def test_digitize_variants(variant: dict) -> None:
    image, layout, leads = _strip(**variant)
    gain = 10.0 if variant.get("calibration") is False else None
    result, _ = digitize.digitize(image, digitize.DigitizeParams(speed=variant.get("speed", 25.0), gain=gain))
    assert result.grid.px_per_mm_x == pytest.approx(layout.px_per_mm, rel=0.005)
    offset = round(layout.origin_x / layout.px_per_mm / layout.speed * FS)
    for lead, truth in zip(result.leads, leads, strict=True):
        assert _aligned_error(lead.values, truth, offset)[0] < 0.06


def test_digitize_rotated_photo_jpeg_and_single_band() -> None:
    image, layout, leads = _strip(noise=5)
    rotated = image.rotate(1.2, resample=Image.Resampling.BICUBIC, fillcolor=synthetic.PAPER)
    buffer = io.BytesIO()
    rotated.save(buffer, "JPEG", quality=70)
    result, _ = digitize.digitize(Image.open(io.BytesIO(buffer.getvalue())), digitize.DigitizeParams())
    assert result.skew_deg == pytest.approx(-1.2, abs=0.15)
    assert result.grid.px_per_mm_x == pytest.approx(layout.px_per_mm, rel=0.01)
    offset = round(layout.origin_x / layout.px_per_mm / layout.speed * FS)
    for lead, truth in zip(result.leads, leads, strict=True):
        assert _aligned_error(lead.values, truth, offset, 10)[0] < 0.08
    crop = image.crop((0, 0, image.width, round(layout.baselines[0] + 12 * layout.px_per_mm)))
    single, _ = digitize.digitize(crop, digitize.DigitizeParams(bands=1))
    assert len(single.leads) == 1 and _aligned_error(single.leads[0].values, leads[0], offset)[0] < 0.05


def test_handwriting_is_ignored_and_band_options() -> None:
    image, _layout, _leads = _strip(handwriting=True)
    result, _ = digitize.digitize(image, digitize.DigitizeParams(bands=3))
    first = result.leads[0]
    # the pen loop above the first band never becomes part of the curve (≤ 1.6 mV everywhere)
    assert np.nanmax(first.values) < 1.6
    explicit, _ = digitize.digitize(image, digitize.DigitizeParams(band_ranges=[(0.0, 0.36), (0.36, 0.64)]))
    assert len(explicit.leads) == 2


def test_huge_crops_are_downscaled_consistently() -> None:
    image, layout, leads = _strip(px_per_mm=16.0, ink_width=3)
    big = image.resize((image.width * 2, image.height * 2), Image.Resampling.BICUBIC)  # 32 px/mm, ~27 MPx
    result, scale = digitize.digitize(big, digitize.DigitizeParams())
    assert scale < 1.0 and result.width_px * result.height_px <= digitize.MAX_PIXELS
    params = result.params(digitize.DigitizeParams(), scale)
    assert params["grid"]["pxPerMmX"] == pytest.approx(32.0, rel=0.01)  # reported in original pixels
    offset = round(layout.origin_x / layout.px_per_mm / layout.speed * FS)
    assert _aligned_error(result.leads[0].values, leads[0], offset)[0] < 0.05


def test_digitize_errors_and_fallbacks() -> None:
    blank = Image.new("RGB", (900, 300), (250, 250, 250))
    with pytest.raises(digitize.DigitizeError) as no_grid:
        digitize.digitize(blank, digitize.DigitizeParams())
    assert no_grid.value.code == "ecg_grid_not_found"
    with pytest.raises(digitize.DigitizeError) as tiny:
        digitize.digitize(Image.new("RGB", (30, 10)), digitize.DigitizeParams())
    assert tiny.value.code == "ecg_crop_too_small"
    # a curve without any grid: the PDF render resolution (1:1 scale) is the fallback
    leads = [synthetic.synthetic_ecg(6, FS, 72).values]
    plain, layout = synthetic.strip_image(leads, FS, px_per_mm=11.811)
    arr = np.asarray(plain).copy()
    redish = (arr[..., 0].astype(int) - (arr[..., 1].astype(int) + arr[..., 2]) // 2) > 15
    arr[redish] = synthetic.PAPER
    result, _ = digitize.digitize(Image.fromarray(arr), digitize.DigitizeParams(fallback_px_per_mm=11.811))
    assert result.grid.method == "fallback" and "grid_fallback_resolution" in result.warnings
    manual, _ = digitize.digitize(Image.fromarray(arr), digitize.DigitizeParams(px_per_mm=layout.px_per_mm))
    assert manual.grid.method == "manual"


# --- vector PDF ---------------------------------------------------------------------------------------
def _pdf(tmp_path: Path, **kwargs) -> tuple[Path, float, list[np.ndarray]]:
    leads = [synthetic.synthetic_ecg(10, FS, 72, seed=i).values for i in range(3)]
    data, origin_mm = synthetic.vector_pdf(leads, FS, **kwargs)
    path = tmp_path / "vector.pdf"
    path.write_bytes(data)
    return path, origin_mm, leads


def test_vector_pdf_extraction_against_ground_truth(tmp_path: Path) -> None:
    path, origin_mm, leads = _pdf(tmp_path)
    result = vector.extract(path, 1, vector.VectorParams())
    assert result.grid_method == "grid" and result.pt_per_mm == pytest.approx(72 / 25.4, rel=0.002)
    assert len(result.rows) == 3 and not result.warnings
    offset = round(origin_mm / 25 * FS)
    for row, truth in zip(result.rows, leads, strict=True):
        assert row.calibration is not None and row.gain == pytest.approx(10.0, abs=0.1)
        rmse, lag = _aligned_error(row.values, truth, offset)
        assert rmse < 0.02 and abs(lag) <= 1  # vector paths: higher fidelity than a scan
        assert analysis.analyze_lead(row.values, FS).beats == 12


def test_vector_pdf_without_grid_sequential_and_errors(tmp_path: Path) -> None:
    path, origin_mm, leads = _pdf(tmp_path, grid=False)
    result = vector.extract(path, 1, vector.VectorParams())
    assert result.grid_method == "page_scale" and "grid_page_scale" in result.warnings
    assert _aligned_error(result.rows[0].values, leads[0], round(origin_mm / 25 * FS))[0] < 0.02
    sequential = vector.extract(path, 1, vector.VectorParams(layout="sequential"))
    assert len(sequential.rows) == 1 and analysis.analyze_lead(sequential.rows[0].values, FS).beats == 36
    cropped = vector.extract(path, 1, vector.VectorParams(crop=(0.0, 0.0, 1.0, 0.36)))
    assert len(cropped.rows) == 1
    text_only = tmp_path / "text.pdf"
    from tests.helpers import make_pdf

    text_only.write_bytes(make_pdf([["Kein EKG, nur Text"]]))
    with pytest.raises(vector.VectorError) as missing:
        vector.extract(text_only, 1, vector.VectorParams())
    assert missing.value.code == "ecg_no_vector_trace"
    with pytest.raises(vector.VectorError):
        vector.extract(text_only, 3, vector.VectorParams())


# --- smartwatch ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(("lang", "decimal_comma"), [("de", False), ("en", False), ("de", True)])
def test_apple_health_csv(lang: str, decimal_comma: bool) -> None:
    ecg = synthetic.synthetic_ecg(30, 512, 66)
    text = synthetic.apple_health_csv(ecg.values, lang=lang, decimal_comma=decimal_comma)
    assert smartwatch.looks_like_apple(text)
    parsed = smartwatch.parse_apple_csv(text)
    assert parsed.fs == 512 and parsed.lead == "I" and parsed.raw_unit == "µV"
    assert len(parsed.values_mv) == ecg.values.size
    assert np.max(np.abs(np.array(parsed.values_mv) - ecg.values)) < 1e-5  # µV -> mV, exact to the export
    assert parsed.recorded_at is not None and parsed.recorded_at.isoformat() == "2026-03-12T08:15:00+01:00"
    expected = "Beispielklassifizierung" if lang == "de" else "Example classification"
    assert parsed.meta["classification"] == expected  # verbatim device statement
    assert "name" not in parsed.meta and "birth_date" not in parsed.meta
    assert "Demo" not in str(parsed.meta) and "1980" not in str(parsed.meta)
    assert analysis.analyze_lead(np.array(parsed.values_mv), parsed.fs).hr_mean == pytest.approx(66, abs=0.5)


@pytest.mark.parametrize(
    "bad",
    [
        "Name,X\nAbtastrate,512 Hertz\n\n",  # no values
        "Name,X\n\n1\n2\n3\n",  # no sample rate
        "Name,X\nAbtastrate,512 Hertz\nEinheit,Volt\n\n1\n2\n",  # unknown unit
        "Name,X\nAbtastrate,512 Hertz\n\n1\nabc\n",
        "time_ms,I_mV\n0,1\n2,1\n",
    ],
)
def test_apple_health_csv_rejects_other_layouts(bad: str) -> None:
    with pytest.raises(ApiError) as error:
        smartwatch.parse_apple_csv(bad)
    assert error.value.code == "invalid_smartwatch_csv"
