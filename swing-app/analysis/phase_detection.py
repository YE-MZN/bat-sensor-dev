from __future__ import annotations

from typing import Any

import numpy as np

from analysis.accel_source import build_analysis_raw

_STATIONARY_WINDOW = 50          # samples — 静止判定ウィンドウ
_STATIONARY_SEARCH_RATIO = 1.00  # プレトリガー区間の全域を静止候補として探索する
                                 # （スコア競争でスイング区間は自然に除外される）
_POST_TRIGGER_MS = 200           # ファームウェア EVENT_POST_TRIGGER_MS に対応
_STATIONARY_GYRO_RMS_OK_DPS = 8.0
_STATIONARY_DIR_STABILITY_OK = 0.998
_STATIONARY_NORM_CV_OK = 0.03


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _stationary_confidence(metrics: dict[str, float]) -> tuple[bool, float, str]:
    gyro_rms = float(metrics.get("gyro_rms", float("inf")))
    dir_stability = float(metrics.get("accel_dir_stability", 0.0))
    norm_cv = float(metrics.get("accel_norm_cv", float("inf")))

    gyro_conf = _clip01(1.0 - gyro_rms / _STATIONARY_GYRO_RMS_OK_DPS)
    dir_conf = _clip01((dir_stability - 0.995) / (_STATIONARY_DIR_STABILITY_OK - 0.995))
    norm_conf = _clip01(1.0 - norm_cv / _STATIONARY_NORM_CV_OK)
    confidence = 0.45 * gyro_conf + 0.35 * dir_conf + 0.20 * norm_conf

    reasons: list[str] = []
    if gyro_rms > _STATIONARY_GYRO_RMS_OK_DPS:
        reasons.append("gyro_rms_high")
    if dir_stability < _STATIONARY_DIR_STABILITY_OK:
        reasons.append("accel_dir_unstable")
    if norm_cv > _STATIONARY_NORM_CV_OK:
        reasons.append("accel_norm_unstable")

    stationary_ok = not reasons
    reason = "ok" if stationary_ok else ",".join(reasons)
    return stationary_ok, float(confidence), reason


def _window_stationary_score(
    ax: np.ndarray,
    ay: np.ndarray,
    az: np.ndarray,
    gx: np.ndarray,
    gy: np.ndarray,
    gz: np.ndarray,
) -> tuple[float, dict[str, float]]:
    a = np.stack([ax, ay, az], axis=1)
    g = np.stack([gx, gy, gz], axis=1)

    gyro_rms = float(np.sqrt(np.mean(np.sum(g * g, axis=1))))

    a_norm = np.linalg.norm(a, axis=1)
    mean_norm = float(np.mean(a_norm)) if a_norm.size else 0.0
    if mean_norm > 1e-9:
        a_unit = a / np.maximum(a_norm[:, None], 1e-9)
        dir_mean = np.mean(a_unit, axis=0)
        dir_stability = float(np.linalg.norm(dir_mean))
        dir_score = 1.0 - dir_stability
        norm_cv = float(np.std(a_norm) / mean_norm)
    else:
        dir_stability = 0.0
        dir_score = 1.0
        norm_cv = 1.0

    score = gyro_rms + 400.0 * dir_score + 200.0 * norm_cv
    metrics = {
        "gyro_rms": gyro_rms,
        "accel_dir_score": dir_score,
        "accel_dir_stability": dir_stability,
        "accel_norm_cv": norm_cv,
        "accel_norm_mean": mean_norm,
        "score": score,
    }
    return score, metrics


def detect_swing_phase(
    raw: dict[str, Any],
    sample_rate_hz: int = 960,
) -> dict[str, Any]:
    """
    データ構造前提:
      - ファームウェアがインパクトをトリガーにバッファを送信する
            - データ = インパクト直前 1800 ms + 直後 200 ms = 計 2000 ms / 1920 samples
            - インパクト = n - post_samples（ポストトリガー末尾から逆算）
      - 静止区間 = プレトリガー全域から最良スコアの窓を選択
            - 加速度方向安定性・ノルム変動・ジャイロRMS を合成スコアで評価
            - 動的区間（スイング・インパクト）はスコアが極端に悪く自然に除外される
            - 完全な静止がない場合は confidence が低くなり呼び出し元が警告を出す

    Returns dict:
        ok: bool
        error: str | None
        n: int
        stationary_idx: int   — 最も静止している区間の代表インデックス
        impact_idx: int       — インパクト推定インデックス（= n - post_samples）
        stationary_ok: bool   — 静止判定が閾値を満たすか
        stationary_confidence: float  — 0.0〜1.0（IMU単独の限界: 静止がない場合は低値になる）
        using_hi_accel: bool
    """
    analysis_raw, accel_info = build_analysis_raw(raw)

    ax = np.asarray(analysis_raw.get("ax_mg", []), float)
    ay = np.asarray(analysis_raw.get("ay_mg", []), float)
    az = np.asarray(analysis_raw.get("az_mg", []), float)
    gx = np.asarray(raw.get("gx_dps", []), float)
    gy = np.asarray(raw.get("gy_dps", []), float)
    gz = np.asarray(raw.get("gz_dps", []), float)

    n = min(len(ax), len(ay), len(az), len(gx), len(gy), len(gz))
    if n == 0:
        return {
            "ok": False,
            "error": "データがありません",
            "using_hi_accel": False,
            "accel_source": accel_info["selected"],
            "has_hi_accel": accel_info["has_hi"],
            "has_lo_accel": accel_info["has_lo"],
        }

    ax, ay, az = ax[:n], ay[:n], az[:n]
    gx, gy, gz = gx[:n], gy[:n], gz[:n]

    # ── インパクト位置をデータ長から算出（ポストトリガー分を末尾から引く） ───
    # ファームウェアの EVENT_POST_TRIGGER_MS (= _POST_TRIGGER_MS) は固定200ms。
    # プレトリガー長は変更される可能性があるため、データ長から逆算する。
    post_samples = int(round(_POST_TRIGGER_MS / 1000.0 * sample_rate_hz))
    impact_idx = max(0, min(n - 1, n - post_samples))

    # ── 静止区間の検出（プレトリガー全域を探索）────────────────────────────────
    # RATIO=1.0: プレトリガー区間（= impact_idx まで）の全サンプルを候補とする。
    # スイング・インパクト区間はスコアが極端に悪いため競争で自然に除外される。
    # 完全な静止がない場合は confidence が低くなり、呼び出し元で警告を表示する。
    # （IMU単独での限界: 静止なし時の根本解決は Step2 以降の磁気センサ統合で行う）
    search_end = min(n, max(_STATIONARY_WINDOW + 1, int(round(_STATIONARY_SEARCH_RATIO * impact_idx))))
    win = _STATIONARY_WINDOW

    stationary_idx = win // 2   # デフォルト: 先頭付近
    stationary_metrics = {
        "gyro_rms": float("nan"),
        "accel_dir_score": float("nan"),
        "accel_dir_stability": float("nan"),
        "accel_norm_cv": float("nan"),
        "accel_norm_mean": float("nan"),
        "score": float("nan"),
        "window_start": 0,
        "window_end": min(search_end, win),
    }
    stationary_ok = False
    stationary_confidence = 0.0
    stationary_reason = "insufficient_window"

    if search_end > win:
        best_score: float | None = None
        # ジャイロRMSに加え、加速度方向と大きさの安定性を使って静止区間を選ぶ
        for t in range(0, search_end - win):
            score, metrics = _window_stationary_score(
                ax[t: t + win],
                ay[t: t + win],
                az[t: t + win],
                gx[t: t + win],
                gy[t: t + win],
                gz[t: t + win],
            )
            if best_score is None or score < best_score:
                best_score = score
                stationary_idx = t + win // 2   # ウィンドウ中央を代表点に
                stationary_metrics = {
                    **metrics,
                    "window_start": t,
                    "window_end": t + win,
                }

        stationary_ok, stationary_confidence, stationary_reason = _stationary_confidence(stationary_metrics)

    return {
        "ok":              True,
        "error":           None,
        "n":               n,
        "stationary_idx":  int(stationary_idx),
        "impact_idx":      int(impact_idx),
        "stationary_metrics": stationary_metrics,
        "stationary_ok":   stationary_ok,
        "stationary_confidence": stationary_confidence,
        "stationary_reason": stationary_reason,
        "using_hi_accel":  accel_info["selected"] in ("hi", "legacy"),
        "accel_source":    accel_info["selected"],
        "has_hi_accel":    accel_info["has_hi"],
        "has_lo_accel":    accel_info["has_lo"],
    }
