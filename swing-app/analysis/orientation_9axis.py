from __future__ import annotations

import math
from typing import Any

import numpy as np

from analysis.accel_source import build_analysis_raw
from analysis.mag_quality import compute_mag_quality

_G_TO_MS2 = 9.81
_MG_TO_MS2 = _G_TO_MS2 / 1000.0
_DPS_TO_RPS = math.pi / 180.0

# ゲインしきい値
_GYRO_HIGH_DPS = 100.0   # スイング中: 補正なし
_GYRO_MID_DPS = 30.0     # 中速区間: 弱い補正
_GAIN_LOW = 0.1          # 低速区間のyaw補正ゲイン
_GAIN_MID = 0.02         # 中速区間のyaw補正ゲイン


def _skew(v: np.ndarray) -> np.ndarray:
    return np.array([
        [0.0, -v[2], v[1]],
        [v[2], 0.0, -v[0]],
        [-v[1], v[0], 0.0],
    ])


def _robust_axis_center(values: np.ndarray) -> float:
    if values.size == 0:
        return 0.0
    if values.size < 5:
        return float(np.mean(values))
    lo, hi = np.quantile(values, [0.1, 0.9])
    trimmed = values[(values >= lo) & (values <= hi)]
    if trimmed.size == 0:
        trimmed = values
    return float(np.mean(trimmed))


def _robust_vector_center(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
    return np.array([
        _robust_axis_center(x),
        _robust_axis_center(y),
        _robust_axis_center(z),
    ], dtype=float)


def _quat_mul(q1: np.ndarray, q2: np.ndarray) -> np.ndarray:
    w1, x1, y1, z1 = q1
    w2, x2, y2, z2 = q2
    return np.array([
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    ], dtype=float)


def _quat_normalize(q: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(q))
    if n < 1e-12:
        return np.array([1.0, 0.0, 0.0, 0.0])
    return q / n


def _quat_from_axis_angle(axis: np.ndarray, angle: float) -> np.ndarray:
    if abs(angle) < 1e-12 or np.linalg.norm(axis) < 1e-12:
        return np.array([1.0, 0.0, 0.0, 0.0])
    a = axis / (np.linalg.norm(axis) + 1e-12)
    s = math.sin(angle * 0.5)
    return np.array([math.cos(angle * 0.5), a[0] * s, a[1] * s, a[2] * s], dtype=float)


def _euler_from_quat(q: np.ndarray) -> tuple[float, float, float]:
    """quaternion [w,x,y,z] → (roll, pitch, yaw) in radians (ZYX convention)."""
    w, x, y, z = q
    # roll (x-axis rotation)
    sinr_cosp = 2.0 * (w * x + y * z)
    cosr_cosp = 1.0 - 2.0 * (x * x + y * y)
    roll = math.atan2(sinr_cosp, cosr_cosp)
    # pitch (y-axis rotation)
    sinp = 2.0 * (w * y - z * x)
    sinp = max(-1.0, min(1.0, sinp))
    pitch = math.asin(sinp)
    # yaw (z-axis rotation)
    siny_cosp = 2.0 * (w * z + x * y)
    cosy_cosp = 1.0 - 2.0 * (y * y + z * z)
    yaw = math.atan2(siny_cosp, cosy_cosp)
    return roll, pitch, yaw


def _wrap_angle(a: float) -> float:
    """角度を -π ~ π に正規化する。"""
    while a > math.pi:
        a -= 2.0 * math.pi
    while a < -math.pi:
        a += 2.0 * math.pi
    return a


def _init_window_bounds(phase: dict[str, Any], n: int, sample_rate_hz: int) -> tuple[int, int]:
    stat_idx = int(phase.get("stationary_idx", 0))
    metrics = phase.get("stationary_metrics") or {}
    _STAT_HALF = 20
    _INIT_WINDOW_MIN_SEC = 0.12
    _INIT_WINDOW_MAX_SEC = 0.24

    default_start = max(0, stat_idx - _STAT_HALF)
    default_end = min(n, stat_idx + _STAT_HALF)
    win_start = int(metrics.get("window_start", default_start))
    win_end = int(metrics.get("window_end", default_end))

    base_len = max(1, win_end - win_start)
    min_len = max(base_len, int(round(_INIT_WINDOW_MIN_SEC * sample_rate_hz)))
    max_len = max(min_len, int(round(_INIT_WINDOW_MAX_SEC * sample_rate_hz)))
    target_len = min(max_len, max(base_len * 2, min_len))
    target_len = max(1, min(target_len, n))

    s0 = max(0, stat_idx - target_len // 2)
    s1 = min(n, s0 + target_len)
    s0 = max(0, s1 - target_len)
    return s0, s1


def _detect_mag_update_points(mx: np.ndarray, my: np.ndarray, mz: np.ndarray) -> np.ndarray:
    """地磁気の実更新点インデックスを返す。"""
    n = len(mx)
    if n == 0:
        return np.array([], dtype=int)
    updates = [0]
    for i in range(1, n):
        if mx[i] != mx[i - 1] or my[i] != my[i - 1] or mz[i] != mz[i - 1]:
            updates.append(i)
    return np.array(updates, dtype=int)


def _compute_heading_raw(mx: float, my: float) -> float:
    """atan2(my, mx) で heading を返す (rad)。"""
    return math.atan2(my, mx)


def _initial_quat_from_gravity_and_heading(
    g_sensor: np.ndarray, heading_rad: float,
) -> np.ndarray:
    """重力方向から roll/pitch、地磁気から yaw を設定した初期クォータニオンを返す。"""
    g_hat = g_sensor / (np.linalg.norm(g_sensor) + 1e-12)

    # roll, pitch from gravity (sensor Z up convention)
    pitch = math.asin(max(-1.0, min(1.0, -g_hat[0])))
    roll = math.atan2(g_hat[1], g_hat[2])
    yaw = heading_rad

    # ZYX euler → quaternion
    cr = math.cos(roll * 0.5)
    sr = math.sin(roll * 0.5)
    cp = math.cos(pitch * 0.5)
    sp = math.sin(pitch * 0.5)
    cy = math.cos(yaw * 0.5)
    sy = math.sin(yaw * 0.5)

    w = cr * cp * cy + sr * sp * sy
    x = sr * cp * cy - cr * sp * sy
    y = cr * sp * cy + sr * cp * sy
    z = cr * cp * sy - sr * sp * cy

    return _quat_normalize(np.array([w, x, y, z], dtype=float))


def compute_orientation_9axis(
    raw: dict[str, Any],
    phase: dict[str, Any],
    mag_quality_result: dict[str, Any] | None = None,
    sample_rate_hz: int = 960,
) -> dict[str, Any]:
    """
    9軸姿勢推定（SLERP Yaw 補正方式）。

    既存の orientation.py (Layer 1) とは独立して動作する。
    mag_quality == "bad" の場合は 6軸相当（yaw補正なし）で計算する。

    Returns
    -------
    dict:
        ok: bool
        euler_deg_9axis: ndarray (n, 3) — roll, pitch, yaw in degrees
        quaternions: ndarray (n, 4)
        initial_heading_deg: float | None
        mag_quality: str
        yaw_corrections: ndarray (n,) — 各サンプルで適用された yaw 補正量 (deg)
        n: int
    """
    analysis_raw, accel_info = build_analysis_raw(raw)
    n = phase["n"]
    dt = 1.0 / sample_rate_hz

    # 地磁気品質
    if mag_quality_result is None:
        mag_quality_result = compute_mag_quality(raw)
    mag_q = mag_quality_result["mag_quality"]

    # センサデータ
    ax_raw = np.asarray(analysis_raw.get("ax_mg", [])[:n], float) * _MG_TO_MS2
    ay_raw = np.asarray(analysis_raw.get("ay_mg", [])[:n], float) * _MG_TO_MS2
    az_raw = np.asarray(analysis_raw.get("az_mg", [])[:n], float) * _MG_TO_MS2
    gx_raw = np.asarray(raw.get("gx_dps", [])[:n], float)
    gy_raw = np.asarray(raw.get("gy_dps", [])[:n], float)
    gz_raw = np.asarray(raw.get("gz_dps", [])[:n], float)
    mx = np.asarray(raw.get("mx_ut", [])[:n], float)
    my = np.asarray(raw.get("my_ut", [])[:n], float)
    mz = np.asarray(raw.get("mz_ut", [])[:n], float)

    # 初期化窓
    init_s0, init_s1 = _init_window_bounds(phase, n, sample_rate_hz)

    # 重力方向 + gyro バイアス（trimmed mean）
    g_sensor = _robust_vector_center(
        ax_raw[init_s0:init_s1],
        ay_raw[init_s0:init_s1],
        az_raw[init_s0:init_s1],
    )
    gyro_bias = _robust_vector_center(
        gx_raw[init_s0:init_s1],
        gy_raw[init_s0:init_s1],
        gz_raw[init_s0:init_s1],
    )

    # gyro バイアス除去 → rad/s
    gx = (gx_raw - gyro_bias[0]) * _DPS_TO_RPS
    gy = (gy_raw - gyro_bias[1]) * _DPS_TO_RPS
    gz = (gz_raw - gyro_bias[2]) * _DPS_TO_RPS

    # 初期 heading（地磁気から）
    initial_heading_rad: float | None = None
    if mag_q != "bad":
        mx_init = mx[init_s0:init_s1]
        my_init = my[init_s0:init_s1]
        # 実更新点のみ使用
        updates_in_window = _detect_mag_update_points(mx_init, my_init, mz[init_s0:init_s1])
        if len(updates_in_window) >= 2:
            mx_vals = mx_init[updates_in_window]
            my_vals = my_init[updates_in_window]
            mx_mean = float(np.mean(mx_vals))
            my_mean = float(np.mean(my_vals))
            initial_heading_rad = _compute_heading_raw(mx_mean, my_mean)

    # 初期クォータニオン
    heading_for_init = initial_heading_rad if initial_heading_rad is not None else 0.0
    q = _initial_quat_from_gravity_and_heading(g_sensor, heading_for_init)

    # 地磁気更新点（全体）
    mag_update_set: set[int] = set()
    if mag_q != "bad":
        mag_updates = _detect_mag_update_points(mx, my, mz)
        mag_update_set = set(mag_updates.tolist())

    # メインループ
    quaternions = np.empty((n, 4), dtype=float)
    euler_deg = np.empty((n, 3), dtype=float)
    yaw_corrections = np.zeros(n, dtype=float)

    for t in range(n):
        # ジャイロ積分
        if t > 0:
            wx, wy, wz = float(gx[t]), float(gy[t]), float(gz[t])
            angle = math.sqrt(wx * wx + wy * wy + wz * wz) * dt
            if angle > 1e-12:
                axis = np.array([wx, wy, wz]) / (math.sqrt(wx * wx + wy * wy + wz * wz))
                dq = _quat_from_axis_angle(axis, angle)
                q = _quat_normalize(_quat_mul(q, dq))

        # Yaw補正（地磁気更新点のみ）
        if t in mag_update_set and mag_q != "bad":
            gyro_norm_dps = math.sqrt(
                float(gx_raw[t]) ** 2 + float(gy_raw[t]) ** 2 + float(gz_raw[t]) ** 2
            )

            # ゲイン決定
            if gyro_norm_dps > _GYRO_HIGH_DPS:
                gain = 0.0
            elif gyro_norm_dps > _GYRO_MID_DPS:
                gain = _GAIN_MID
            else:
                gain = _GAIN_LOW

            # medium は初期headingのみ → 以降の補正ゲインを下げる
            if mag_q == "medium":
                gain *= 0.3

            if gain > 0:
                # 地磁気から heading を取得
                heading_mag = _compute_heading_raw(float(mx[t]), float(my[t]))
                # 現在の yaw を取得
                _, _, yaw_current = _euler_from_quat(q)
                # yaw 誤差
                yaw_error = _wrap_angle(heading_mag - yaw_current)
                yaw_correction = gain * yaw_error
                # Z 軸まわりの補正クォータニオン（グローバル座標）
                q_corr = _quat_from_axis_angle(np.array([0.0, 0.0, 1.0]), yaw_correction)
                q = _quat_normalize(_quat_mul(q_corr, q))
                yaw_corrections[t] = math.degrees(yaw_correction)

        quaternions[t] = q
        roll, pitch, yaw = _euler_from_quat(q)
        euler_deg[t] = [math.degrees(roll), math.degrees(pitch), math.degrees(yaw)]

    return {
        "ok": True,
        "euler_deg_9axis": euler_deg,
        "quaternions": quaternions,
        "initial_heading_deg": math.degrees(initial_heading_rad) if initial_heading_rad is not None else None,
        "mag_quality": mag_q,
        "yaw_corrections": yaw_corrections,
        "n": n,
    }
