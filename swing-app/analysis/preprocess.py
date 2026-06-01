from __future__ import annotations

import math
from typing import Any

import numpy as np

from analysis.accel_source import build_analysis_raw


ACCEL_AXES = ("ax_mg", "ay_mg", "az_mg")
GYRO_AXES = ("gx_dps", "gy_dps", "gz_dps")
MAG_AXES = ("mx_ut", "my_ut", "mz_ut")
ALL_AXES = ACCEL_AXES + GYRO_AXES + MAG_AXES

DEFAULT_SIGNAL_FILTERS: dict[str, Any] = {
    "enabled": True,
    "accel_deglitch_window": 5,
    "gyro_deglitch_window": 5,
    "accel_deglitch_n_sigma": 6.0,
    "gyro_deglitch_n_sigma": 6.0,
    "accel_deglitch_min_delta": 220.0,
    "gyro_deglitch_min_delta": 25.0,
    "accel_lowpass_hz": 120.0,
    "gyro_lowpass_hz": 90.0,
    "near_full_scale_accel_mg": 15_500.0,
    "near_full_scale_gyro_dps": 3_900.0,
}


def _as_float_array(raw: dict[str, Any], key: str) -> np.ndarray:
    return np.asarray(raw.get(key, []), dtype=float)


def _odd_window(window: int) -> int:
    w = max(1, int(window))
    return w if w % 2 == 1 else w + 1


def _rolling_median(values: np.ndarray, window: int) -> np.ndarray:
    if values.size <= 1 or window <= 1:
        return values.copy()
    w = _odd_window(window)
    half = w // 2
    out = np.empty_like(values)
    for idx in range(values.size):
        start = max(0, idx - half)
        end = min(values.size, idx + half + 1)
        out[idx] = float(np.median(values[start:end]))
    return out


def _rolling_mad(values: np.ndarray, window: int, medians: np.ndarray) -> np.ndarray:
    if values.size <= 1 or window <= 1:
        return np.zeros_like(values)
    w = _odd_window(window)
    half = w // 2
    out = np.empty_like(values)
    for idx in range(values.size):
        start = max(0, idx - half)
        end = min(values.size, idx + half + 1)
        segment = values[start:end]
        out[idx] = float(np.median(np.abs(segment - medians[idx])))
    return out


def _hampel_deglitch(
    values: np.ndarray,
    *,
    window: int,
    n_sigma: float,
    min_delta: float,
) -> tuple[np.ndarray, np.ndarray]:
    if values.size <= 2 or window <= 1:
        return values.copy(), np.zeros(values.shape, dtype=bool)

    med = _rolling_median(values, window)
    mad = _rolling_mad(values, window, med)
    sigma = 1.4826 * mad
    threshold = np.maximum(float(min_delta), n_sigma * sigma)
    mask = np.abs(values - med) > threshold

    cleaned = values.copy()
    cleaned[mask] = med[mask]
    return cleaned, mask


def _lowpass_one_pole(values: np.ndarray, fs: float, cutoff_hz: float) -> np.ndarray:
    if values.size <= 1 or cutoff_hz <= 0.0 or fs <= 0.0:
        return values.copy()

    dt = 1.0 / float(fs)
    tau = 1.0 / (2.0 * math.pi * float(cutoff_hz))
    alpha = dt / (tau + dt)

    out = np.empty_like(values)
    out[0] = values[0]
    for idx in range(1, values.size):
        out[idx] = out[idx - 1] + alpha * (values[idx] - out[idx - 1])
    return out


def _zero_phase_lowpass(values: np.ndarray, fs: float, cutoff_hz: float) -> np.ndarray:
    if values.size <= 1 or cutoff_hz <= 0.0:
        return values.copy()

    try:
        from scipy.signal import butter, filtfilt

        nyq = 0.5 * fs
        wn = float(cutoff_hz) / nyq
        if 0.0 < wn < 1.0:
            b, a = butter(2, wn, btype="lowpass", analog=False)
            return np.asarray(filtfilt(b, a, values), dtype=float)
    except Exception:
        pass

    forward = _lowpass_one_pole(values, fs, cutoff_hz)
    backward = _lowpass_one_pole(forward[::-1], fs, cutoff_hz)
    return backward[::-1]


def _count_near_full_scale(values: np.ndarray, threshold: float) -> int:
    if values.size == 0:
        return 0
    return int(np.sum(np.abs(values) >= threshold))


def condition_raw_signals(
    raw: dict[str, Any],
    sample_rate_hz: int = 960,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = dict(DEFAULT_SIGNAL_FILTERS)
    if filters:
        cfg.update(filters)

    analysis_raw, accel_info = build_analysis_raw(raw)
    processed = dict(raw)
    quality: dict[str, Any] = {
        "enabled": bool(cfg.get("enabled", True)),
        "accel_source": accel_info["selected"],
        "deglitch_counts": {},
        "near_full_scale_counts": {},
        "filters": cfg,
    }

    # accel は build_analysis_raw の正規化後系列を処理対象にする
    accel_axes_map = {
        "ax_mg": _as_float_array(analysis_raw, "ax_mg"),
        "ay_mg": _as_float_array(analysis_raw, "ay_mg"),
        "az_mg": _as_float_array(analysis_raw, "az_mg"),
    }
    gyro_axes_map = {axis: _as_float_array(raw, axis) for axis in GYRO_AXES}

    if not quality["enabled"]:
        for axis, values in accel_axes_map.items():
            processed[axis] = values.tolist()
        for axis, values in gyro_axes_map.items():
            processed[axis] = values.tolist()
        return {"raw": processed, "quality": quality}

    for axis, values in accel_axes_map.items():
        cleaned, mask = _hampel_deglitch(
            values,
            window=int(cfg["accel_deglitch_window"]),
            n_sigma=float(cfg["accel_deglitch_n_sigma"]),
            min_delta=float(cfg["accel_deglitch_min_delta"]),
        )
        filtered = _zero_phase_lowpass(cleaned, float(sample_rate_hz), float(cfg["accel_lowpass_hz"]))
        processed[axis] = filtered.tolist()
        quality["deglitch_counts"][axis] = int(np.sum(mask))
        quality["near_full_scale_counts"][axis] = _count_near_full_scale(values, float(cfg["near_full_scale_accel_mg"]))

    # build_analysis_raw が将来 hi/lo を再選択しても処理済み加速度を使うよう、
    # 選択元 triplet にも同じ値を書き戻す。
    selected_accel = accel_info["selected"]
    if selected_accel == "hi":
        processed["ax_hi_mg"] = list(processed["ax_mg"])
        processed["ay_hi_mg"] = list(processed["ay_mg"])
        processed["az_hi_mg"] = list(processed["az_mg"])
    elif selected_accel == "lo":
        processed["ax_lo_mg"] = list(processed["ax_mg"])
        processed["ay_lo_mg"] = list(processed["ay_mg"])
        processed["az_lo_mg"] = list(processed["az_mg"])

    for axis, values in gyro_axes_map.items():
        cleaned, mask = _hampel_deglitch(
            values,
            window=int(cfg["gyro_deglitch_window"]),
            n_sigma=float(cfg["gyro_deglitch_n_sigma"]),
            min_delta=float(cfg["gyro_deglitch_min_delta"]),
        )
        filtered = _zero_phase_lowpass(cleaned, float(sample_rate_hz), float(cfg["gyro_lowpass_hz"]))
        processed[axis] = filtered.tolist()
        quality["deglitch_counts"][axis] = int(np.sum(mask))
        quality["near_full_scale_counts"][axis] = _count_near_full_scale(values, float(cfg["near_full_scale_gyro_dps"]))

    for axis in MAG_AXES:
        processed[axis] = _as_float_array(raw, axis).tolist()

    return {"raw": processed, "quality": quality}


def preprocess_dataset(
    raw: dict[str, Any],
    *,
    sample_rate_hz: int = 960,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return condition_raw_signals(raw, sample_rate_hz=sample_rate_hz, filters=filters)