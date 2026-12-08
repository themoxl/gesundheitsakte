"""Explicit, unit-labelled interchange format; never infer leads, units or timing."""

import csv
import io
import math

from app.errors import bad_request
from app.modules.ecg.schemas import EcgWaveform

MAX_BYTES = 8 * 1024 * 1024
MAX_SAMPLES = 50_000
LEADS = frozenset({"ECG", "I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"})


def parse_waveform(text: str) -> EcgWaveform:
    """UTF-8 CSV: time_ms, then one or more channels named <lead>_mV, all finite."""
    try:
        reader = csv.reader(io.StringIO(text.removeprefix("\ufeff")), strict=True)
        header = next(reader)
        if not 2 <= len(header) <= 13 or header[0] != "time_ms":
            raise ValueError
        names = [h.removesuffix("_mV") for h in header[1:]]
        if any(h != f"{name}_mV" or name not in LEADS for h, name in zip(header[1:], names, strict=True)):
            raise ValueError
        if len(set(names)) != len(names):
            raise ValueError
        times: list[float] = []
        leads: dict[str, list[float]] = {name: [] for name in names}
        for row in reader:
            if not row:
                continue
            if len(row) != len(header) or len(times) >= MAX_SAMPLES:
                raise ValueError
            values = [float(v) for v in row]
            if not all(math.isfinite(v) for v in values):
                raise ValueError
            if values[0] < 0 or (times and values[0] <= times[-1]):
                raise ValueError
            times.append(values[0])
            for name, value in zip(names, values[1:], strict=True):
                leads[name].append(value)
        if len(times) < 2:
            raise ValueError
        return EcgWaveform(time_ms=times, leads=leads)
    except (ValueError, StopIteration, csv.Error, OverflowError) as exc:
        raise bad_request("invalid_ecg_csv", "Expected time_ms and unique lead_mV columns with finite samples") from exc
