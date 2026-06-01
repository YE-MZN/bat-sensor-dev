from __future__ import annotations

import math
from typing import Any


def _series(data: dict[str, Any], key: str) -> list[float]:
    values = data.get(key, [])
    return [float(value) for value in values]


def _norm3(x: list[float], y: list[float], z: list[float]) -> list[float]:
    count = min(len(x), len(y), len(z))
    return [math.sqrt(x[i] * x[i] + y[i] * y[i] + z[i] * z[i]) for i in range(count)]


def _argmax(values: list[float]) -> int | None:
    if not values:
        return None
    return max(range(len(values)), key=values.__getitem__)


def _stationary_candidate(ax: list[float], ay: list[float], az: list[float], window: int = 25) -> int | None:
    count = min(len(ax), len(ay), len(az))
    if count < window:
        return None

    best_index = 0
    best_score = None
    for start in range(0, count - window + 1):
        sx = ax[start:start + window]
        sy = ay[start:start + window]
        sz = az[start:start + window]
        score = (max(sx) - min(sx)) + (max(sy) - min(sy)) + (max(sz) - min(sz))
        if best_score is None or score < best_score:
            best_score = score
            best_index = start
    return best_index


def compute_basic_metrics(data: dict[str, Any], sample_rate_hz: int) -> dict[str, Any]:
    ax = _series(data, "ax_mg")
    ay = _series(data, "ay_mg")
    az = _series(data, "az_mg")
    gx = _series(data, "gx_dps")
    gy = _series(data, "gy_dps")
    gz = _series(data, "gz_dps")
    mx = _series(data, "mx_ut")
    my = _series(data, "my_ut")
    mz = _series(data, "mz_ut")

    accel_norm = _norm3(ax, ay, az)
    gyro_norm = _norm3(gx, gy, gz)
    mag_norm = _norm3(mx, my, mz)
    samples = min(len(ax), len(ay), len(az), len(gx), len(gy), len(gz), len(mx), len(my), len(mz))
    duration_sec = samples / sample_rate_hz if sample_rate_hz else None

    return {
        "samples": samples,
        "sample_rate_hz": sample_rate_hz,
        "duration_sec": round(duration_sec, 4) if duration_sec is not None else None,
        "max_accel_norm": round(max(accel_norm), 3) if accel_norm else None,
        "max_gyro_norm": round(max(gyro_norm), 3) if gyro_norm else None,
        "max_mag_norm": round(max(mag_norm), 3) if mag_norm else None,
        "peak_accel_index": _argmax(accel_norm),
        "peak_gyro_index": _argmax(gyro_norm),
        "stationary_candidate_index": _stationary_candidate(ax, ay, az),
    }