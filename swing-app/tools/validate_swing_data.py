"""CLI tools for validating saved swing JSONs against the baseline estimator.

Usage:
    python -m tools.validate_swing_data --dir data/swings

Outputs a short report per file and a CSV summary to stdout.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from typing import Any

import numpy as np

from analysis.preprocess import preprocess_dataset
from analysis.velocity import compute_sensor_velocity
from analysis.phase_detection import detect_swing_phase

BYTES_PER_SAMPLE = 18


def load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_structure(data: dict[str, Any]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    meta = data.get("meta", {})
    raw = data.get("raw", {})

    samples_meta = meta.get("samples")
    header_body_len = meta.get("header_body_len")

    if samples_meta is None:
        errors.append("meta.samples missing")
    if header_body_len is None:
        errors.append("meta.header_body_len missing")

    if samples_meta is not None and header_body_len is not None:
        if header_body_len != samples_meta * BYTES_PER_SAMPLE:
            errors.append(f"header_body_len mismatch: {header_body_len} != samples({samples_meta}) * {BYTES_PER_SAMPLE}")

    # check axis lengths
    def _len(k: str) -> int:
        v = raw.get(k, [])
        return len(v) if v is not None else 0

    ax_len = _len("ax_mg")
    ay_len = _len("ay_mg")
    az_len = _len("az_mg")
    gx_len = _len("gx_dps")
    gy_len = _len("gy_dps")
    gz_len = _len("gz_dps")

    lens = {"ax": ax_len, "ay": ay_len, "az": az_len, "gx": gx_len, "gy": gy_len, "gz": gz_len}
    nonzero = [k for k, v in lens.items() if v > 0]

    # if any accel axis present, require all to be same length
    if ax_len or ay_len or az_len:
        if not (ax_len == ay_len == az_len):
            errors.append(f"inconsistent accel lengths: ax={ax_len}, ay={ay_len}, az={az_len}")
        if samples_meta is not None and ax_len != samples_meta:
            errors.append(f"accel length != meta.samples: {ax_len} != {samples_meta}")

    if gx_len or gy_len or gz_len:
        if not (gx_len == gy_len == gz_len):
            errors.append(f"inconsistent gyro lengths: gx={gx_len}, gy={gy_len}, gz={gz_len}")
        if samples_meta is not None and gx_len != samples_meta:
            errors.append(f"gyro length != meta.samples: {gx_len} != {samples_meta}")

    ok = len(errors) == 0
    return ok, errors


def basic_stats(raw: dict[str, Any]) -> dict[str, Any]:
    ax = np.asarray(raw.get("ax_mg", []), dtype=float)
    ay = np.asarray(raw.get("ay_mg", []), dtype=float)
    az = np.asarray(raw.get("az_mg", []), dtype=float)
    gx = np.asarray(raw.get("gx_dps", []), dtype=float)
    gy = np.asarray(raw.get("gy_dps", []), dtype=float)
    gz = np.asarray(raw.get("gz_dps", []), dtype=float)

    def _arr_stats(a: np.ndarray) -> dict[str, Any]:
        if a.size == 0:
            return {"min": None, "max": None, "mean": None}
        return {"min": float(a.min()), "max": float(a.max()), "mean": float(float(a.mean()))}

    return {
        "ax": _arr_stats(ax),
        "ay": _arr_stats(ay),
        "az": _arr_stats(az),
        "gx": _arr_stats(gx),
        "gy": _arr_stats(gy),
        "gz": _arr_stats(gz),
    }


def validate_baseline(raw: dict[str, Any], sample_rate_hz: int = 960) -> dict[str, Any]:
    preprocess_info = preprocess_dataset(raw, sample_rate_hz=sample_rate_hz)
    processed_raw = preprocess_info["raw"]
    quality = preprocess_info["quality"]

    phase = detect_swing_phase(processed_raw, sample_rate_hz)
    if not phase.get("ok", False):
        return {"ok": False, "error": "phase detection failed"}

    try:
        sens = compute_sensor_velocity(processed_raw, phase, sample_rate_hz)
        speed = sens.get("speed")
        peak_speed = float(np.max(speed)) if speed is not None else None
    except Exception as exc:
        return {"ok": False, "error": f"velocity computation failed: {exc}"}

    return {
        "ok": True,
        "phase": phase,
        "quality": quality,
        "sensor": {
            "impact_speed": float(sens.get("impact_speed", 0.0)),
            "impact_speed_mean": float(sens.get("impact_speed_mean", 0.0)),
            "peak_speed": peak_speed,
            "g_norm": float(sens.get("g_norm", 0.0)),
            "orientation_mode": sens.get("orientation_mode"),
            "saturated_count": int(sens.get("saturated_count", 0)),
        },
    }


def process_file(path: str, sample_rate_hz: int = 960) -> dict[str, Any]:
    data = load_json(path)
    ok, errors = validate_structure(data)
    stats = basic_stats(data.get("raw", {}))
    cmp = {}
    meta = data.get("meta", {})
    try:
        effective_hz = int(meta.get("hz_nominal") or sample_rate_hz)
    except Exception:
        effective_hz = int(sample_rate_hz)
    if ok:
        try:
            cmp = validate_baseline(data.get("raw", {}), sample_rate_hz=effective_hz)
        except Exception as exc:
            cmp = {"ok": False, "error": f"velocity computation error: {exc}"}

    return {
        "path": path,
        "ok": ok,
        "errors": errors,
        "stats": stats,
        "compare": cmp,
        "sample_rate_hz": effective_hz,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Validate premo swing JSON files against the baseline sensor velocity estimator")
    p.add_argument("--dir", default="data/swings", help="Directory containing swing JSON files")
    p.add_argument("--pattern", default="*.json", help="Filename glob pattern")
    p.add_argument("--sample_rate", type=int, default=960, help="Sample rate for phase detection/velocity")
    p.add_argument("--csv", action="store_true", help="Emit CSV summary to stdout")
    args = p.parse_args()

    base = args.dir
    pattern = os.path.join(base, args.pattern)
    files = sorted(glob.glob(pattern))

    if not files:
        print(f"No files found: {pattern}")
        return

    rows = []
    for f in files:
        try:
            res = process_file(f, sample_rate_hz=args.sample_rate)
        except Exception as exc:
            res = {"path": f, "ok": False, "errors": [f"exception: {exc}"], "stats": {}, "compare": {"ok": False, "error": str(exc)}}
        rows.append(res)
        # concise print
        cmp = res.get("compare", {})
        sensor_peak = None
        sensor_speed = None
        stationary_idx = None
        deglitch_total = None
        if cmp and cmp.get("ok"):
            sensor_speed = cmp.get("sensor", {}).get("impact_speed")
            sensor_peak = cmp.get("sensor", {}).get("peak_speed")
            stationary_idx = cmp.get("phase", {}).get("stationary_idx")
            q = cmp.get("quality", {})
            deglitch_total = sum(int(v) for v in q.get("deglitch_counts", {}).values())
        print(
            f"{os.path.basename(f)} | hz={res.get('sample_rate_hz')} ok={res['ok']} "
            f"errors={len(res['errors'])} stationary_idx={stationary_idx} "
            f"sensor_peak={sensor_peak} sensor_impact={sensor_speed} deglitch={deglitch_total}"
        )

    # summary
    good = sum(1 for r in rows if r.get("ok"))
    print("---")
    print(f"Processed {len(rows)} files, {good} OK")

    if args.csv:
        import csv

        writer = csv.writer(os.sys.stdout)
        writer.writerow([
            "file",
            "samples",
            "stationary_idx",
            "impact_idx",
            "g_norm_m_s2",
            "sensor_peak_m_s",
            "sensor_impact_m_s",
            "sensor_mean_m_s",
            "orientation_mode",
            "near_full_scale_count",
            "deglitch_count",
            "ok",
            "errors",
        ])
        for r in rows:
            fn = os.path.basename(r.get("path", ""))
            samples = r.get("ok") and r.get("compare", {}).get("phase", {}).get("n") or 0
            sensor_speed = None
            sensor_mean = None
            sensor_peak = None
            g_norm = None
            orientation_mode = None
            near_full_scale_count = None
            deglitch_count = None
            stationary_idx = None
            impact_idx = None
            if r.get("compare", {}).get("ok"):
                stationary_idx = r["compare"]["phase"].get("stationary_idx")
                impact_idx = r["compare"]["phase"].get("impact_idx")
                sensor_peak = r["compare"]["sensor"].get("peak_speed")
                sensor_speed = r["compare"]["sensor"].get("impact_speed")
                sensor_mean = r["compare"]["sensor"].get("impact_speed_mean")
                g_norm = r["compare"]["sensor"].get("g_norm")
                orientation_mode = r["compare"]["sensor"].get("orientation_mode")
                quality = r["compare"].get("quality", {})
                near_full_scale_count = sum(int(v) for v in quality.get("near_full_scale_counts", {}).values())
                deglitch_count = sum(int(v) for v in quality.get("deglitch_counts", {}).values())

            writer.writerow([
                fn,
                samples,
                stationary_idx,
                impact_idx,
                g_norm,
                sensor_peak,
                sensor_speed,
                sensor_mean,
                orientation_mode,
                near_full_scale_count,
                deglitch_count,
                bool(r.get("ok")),
                ";".join(r.get("errors", [])) if r.get("errors") else "",
            ])


if __name__ == "__main__":
    main()
