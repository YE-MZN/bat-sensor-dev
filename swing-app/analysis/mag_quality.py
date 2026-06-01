from __future__ import annotations

import math
from typing import Any

import numpy as np


def _detect_steps(mx: np.ndarray, my: np.ndarray, mz: np.ndarray) -> list[int]:
    """更新点（値が変わったインデックス）を検出する。"""
    n = len(mx)
    steps: list[int] = [0]
    for i in range(1, n):
        if mx[i] != mx[i - 1] or my[i] != my[i - 1] or mz[i] != mz[i - 1]:
            steps.append(i)
    return steps


def _check_fixed(mx: np.ndarray, my: np.ndarray, mz: np.ndarray) -> bool:
    """全サンプルの99%以上が同一値、または±800uT飽和なら True（取得失敗）。"""
    n = len(mx)
    if n == 0:
        return True
    # ±800 uT 飽和パターン（センサフルスケール張り付き）
    _SAT = 799.0
    for arr in (mx, my, mz):
        sat_count = int(np.sum(np.abs(arr) >= _SAT))
        if sat_count / n >= 0.5:
            return True
    # 最頻値の占有率を各軸で確認
    for arr in (mx, my, mz):
        vals, counts = np.unique(arr, return_counts=True)
        if counts.max() / n >= 0.99:
            return True
    return False


def _check_update_rate(steps: list[int], n: int) -> tuple[bool, int, float]:
    """50Hz相当の更新があるか。returns (ok, n_updates, avg_step_len)"""
    n_updates = len(steps) - 1  # 最初の点を除いた更新回数
    if n_updates < 5:
        return False, n_updates, float(n)
    avg_step = n / (n_updates + 1)
    ok = avg_step < 100  # 100サンプル以上の間隔 = 更新が極端に遅い
    return ok, n_updates, avg_step


def _check_range(mx: np.ndarray, my: np.ndarray, mz: np.ndarray) -> tuple[bool, dict[str, float]]:
    """各軸の振れ幅が合理的か。"""
    ranges = {
        "mx": float(mx.max() - mx.min()),
        "my": float(my.max() - my.min()),
        "mz": float(mz.max() - mz.min()),
    }
    max_range = max(ranges.values())
    ok = max_range >= 0.5  # 全軸 < 0.5 uT なら異常
    return ok, ranges


def _check_norm_stable(
    mx: np.ndarray, my: np.ndarray, mz: np.ndarray, steps: list[int],
) -> tuple[str, float, float]:
    """mag_normの安定性。returns (level, mean, std)  level: "good"|"medium"|"bad" """
    # 更新点でのnormだけ見る（階段状の重複を除去）
    norms = np.sqrt(mx[steps] ** 2 + my[steps] ** 2 + mz[steps] ** 2)
    mean = float(norms.mean())
    std = float(norms.std())
    if mean < 1e-6:
        return "bad", mean, std
    cv = std / mean
    if cv > 0.3:
        return "bad", mean, std
    if cv > 0.15:
        return "medium", mean, std
    return "good", mean, std


def _check_continuity(
    mx: np.ndarray, my: np.ndarray, steps: list[int],
) -> tuple[str, float]:
    """heading_rawの連続性。returns (level, max_jump_deg)"""
    if len(steps) < 2:
        return "bad", 360.0

    headings = np.degrees(np.arctan2(my[steps], mx[steps]))
    diffs = np.abs(np.diff(headings))
    # wrap around
    diffs = np.where(diffs > 180, 360 - diffs, diffs)
    max_jump = float(diffs.max())

    if max_jump > 45:
        return "bad", max_jump
    if max_jump > 20:
        return "medium", max_jump
    return "good", max_jump


def compute_mag_quality(raw: dict[str, Any]) -> dict[str, Any]:
    """
    地磁気品質判定を行う。

    Parameters
    ----------
    raw : dict
        センサ生データ (mx_ut, my_ut, mz_ut を含む)

    Returns
    -------
    dict with keys:
        mag_quality: "good" | "medium" | "bad"
        checks: dict of individual check results
        stats: dict of computed statistics
    """
    mx = np.asarray(raw.get("mx_ut", []), dtype=float)
    my = np.asarray(raw.get("my_ut", []), dtype=float)
    mz = np.asarray(raw.get("mz_ut", []), dtype=float)

    n = min(len(mx), len(my), len(mz))
    if n == 0:
        return {
            "mag_quality": "bad",
            "checks": {
                "fixed": True,
                "update_rate_ok": False,
                "range_ok": False,
                "norm_stable": False,
                "continuity_ok": False,
            },
            "stats": {
                "n_updates": 0,
                "avg_step_len": 0.0,
                "mag_norm_mean": 0.0,
                "mag_norm_std": 0.0,
                "heading_jump_max_deg": 0.0,
                "axis_range": {"mx": 0.0, "my": 0.0, "mz": 0.0},
            },
        }

    mx = mx[:n]
    my = my[:n]
    mz = mz[:n]

    # 1. 固定値チェック
    is_fixed = _check_fixed(mx, my, mz)

    # 2. 更新レートチェック
    steps = _detect_steps(mx, my, mz)
    update_ok, n_updates, avg_step = _check_update_rate(steps, n)

    # 3. レンジチェック
    range_ok, axis_range = _check_range(mx, my, mz)

    # 4. ノルム安定性
    norm_level, norm_mean, norm_std = _check_norm_stable(mx, my, mz, steps)

    # 5. 連続性
    cont_level, jump_max = _check_continuity(mx, my, steps)

    # ── 総合判定 ──
    if is_fixed or not update_ok or norm_level == "bad" or cont_level == "bad":
        quality = "bad"
    elif norm_level == "medium" or cont_level == "medium" or not range_ok:
        quality = "medium"
    else:
        quality = "good"

    return {
        "mag_quality": quality,
        "checks": {
            "fixed": is_fixed,
            "update_rate_ok": update_ok,
            "range_ok": range_ok,
            "norm_stable": norm_level != "bad",
            "continuity_ok": cont_level != "bad",
        },
        "stats": {
            "n_updates": n_updates,
            "avg_step_len": round(avg_step, 2),
            "mag_norm_mean": round(norm_mean, 3),
            "mag_norm_std": round(norm_std, 3),
            "heading_jump_max_deg": round(jump_max, 2),
            "axis_range": {k: round(v, 3) for k, v in axis_range.items()},
        },
    }
