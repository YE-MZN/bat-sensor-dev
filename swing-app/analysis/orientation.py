from __future__ import annotations

import math
from typing import Any

import numpy as np

from analysis.accel_source import build_analysis_raw

_G_TO_MS2  = 9.81
_MG_TO_MS2 = _G_TO_MS2 / 1000.0
_DPS_TO_RPS = math.pi / 180.0

# 静止区間の平均に使うサンプル幅（前後 N/2 サンプル）
_STAT_HALF = 20
_INIT_WINDOW_MIN_SEC = 0.12
_INIT_WINDOW_MAX_SEC = 0.24


def _skew(v: np.ndarray) -> np.ndarray:
    return np.array([
        [0.0,  -v[2],  v[1]],
        [v[2],  0.0,  -v[0]],
        [-v[1], v[0],  0.0],
    ])


def _rodrigues_dR(wx: float, wy: float, wz: float, dt: float) -> np.ndarray:
    theta = math.sqrt(wx*wx + wy*wy + wz*wz) * dt
    if theta < 1e-12:
        return np.eye(3)
    mag = math.sqrt(wx*wx + wy*wy + wz*wz)
    nv = np.array([wx/mag, wy/mag, wz/mag])
    K = _skew(nv)
    return np.eye(3) + math.sin(theta)*K + (1-math.cos(theta))*(K @ K)


def _euler_from_R(R: np.ndarray) -> tuple[float, float, float]:
    """ZYX Euler  (roll, pitch, yaw)  単位: degree"""
    r31 = float(R[2, 0])
    r32 = float(R[2, 1])
    r33 = float(R[2, 2])
    pitch = math.atan2(-r31, math.sqrt(r32**2 + r33**2))
    cp = math.cos(pitch)
    if abs(cp) > 1e-6:
        roll = math.atan2(r32/cp, r33/cp)
        yaw  = math.atan2(float(R[1,0])/cp, float(R[0,0])/cp)
    else:
        roll = math.atan2(-r33, r32)
        yaw  = 0.0
    return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)


def _R0_from_gravity(g_sensor: np.ndarray) -> np.ndarray:
    """
    静止時のセンサ加速度ベクトル g_sensor（センサ座標系での重力方向）から
    初期回転行列 R0 を求める。

    R0 の意味:
      R0 @ g_hat = [0, 0, 1]   (世界座標でZ上向き = 重力方向)

    求め方: g_hat から世界Z軸 [0,0,1] への最少回転 (axis-angle → R)

    ※ yaw（水平方向の向き）は情報がないため 0 固定。
      → pitch/roll だけが重力基準で初期化される。
    """
    g_hat = g_sensor / (np.linalg.norm(g_sensor) + 1e-12)
    z_world = np.array([0.0, 0.0, 1.0])
    cos_a = float(np.clip(np.dot(g_hat, z_world), -1.0, 1.0))

    if cos_a >= 1.0 - 1e-8:          # すでに Z 上向き
        return np.eye(3)
    if cos_a <= -1.0 + 1e-8:         # 完全に逆向き
        return np.diag([1.0, -1.0, -1.0])

    axis  = np.cross(g_hat, z_world)
    axis /= np.linalg.norm(axis)
    angle = math.acos(cos_a)
    K = _skew(axis)
    return np.eye(3) + math.sin(angle)*K + (1-math.cos(angle))*(K @ K)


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


def _init_window_bounds(phase: dict[str, Any], n: int, sample_rate_hz: int) -> tuple[int, int]:
    stat_idx = int(phase.get("stationary_idx", 0))
    metrics = phase.get("stationary_metrics") or {}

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


def _quat_mul(q1: np.ndarray, q2: np.ndarray) -> np.ndarray:
    """Hamilton product: q = q1 ⊗ q2. Quaternions as [w, x, y, z]."""
    w1, x1, y1, z1 = q1
    w2, x2, y2, z2 = q2
    return np.array([
        w1*w2 - x1*x2 - y1*y2 - z1*z2,
        w1*x2 + x1*w2 + y1*z2 - z1*y2,
        w1*y2 - x1*z2 + y1*w2 + z1*x2,
        w1*z2 + x1*y2 - y1*x2 + z1*w2,
    ], dtype=float)


def _quat_normalize(q: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(q))
    if n < 1e-12:
        return np.array([1.0, 0.0, 0.0, 0.0])
    return q / n


def _quat_from_axis_angle(axis: np.ndarray, angle: float) -> np.ndarray:
    if angle == 0 or np.linalg.norm(axis) < 1e-12:
        return np.array([1.0, 0.0, 0.0, 0.0])
    a = axis / (np.linalg.norm(axis) + 1e-12)
    s = math.sin(angle * 0.5)
    return np.array([math.cos(angle * 0.5), a[0] * s, a[1] * s, a[2] * s], dtype=float)


def _quat_to_R(q: np.ndarray) -> np.ndarray:
    w, x, y, z = q
    xx = x * x
    yy = y * y
    zz = z * z
    xy = x * y
    xz = x * z
    yz = y * z
    wx = w * x
    wy = w * y
    wz = w * z
    return np.array([
        [1 - 2 * (yy + zz),     2 * (xy - wz),         2 * (xz + wy)],
        [2 * (xy + wz),         1 - 2 * (xx + zz),     2 * (yz - wx)],
        [2 * (xz - wy),         2 * (yz + wx),         1 - 2 * (xx + yy)],
    ], dtype=float)


def compute_orientation(
    raw: dict[str, Any],
    phase: dict[str, Any],
    sample_rate_hz: int = 960,
    bat_length_m: float = 0.84,
    mode: str = "default",
) -> dict[str, Any]:
    """
    センサデータから姿勢を推定する。

    初期姿勢 R0:
      - 静止区間の加速度平均 → 重力方向を推定 → roll/pitch を初期化
      - yaw は 0 固定（絶対的な水平向きは不明）

    出力の euler_deg の意味:
      - roll / pitch:  重力を基準とした傾き。アドレス時点が origin(0,0)
      - yaw:           センサが水平面内で何度回転したか（相対量）

    Returns
    -------
    ok, n, euler_deg (n,3), R_series (n,3,3), AA (n,),
    euler_delta_deg (n,3)  ← アドレス基準の相対回転角,
    g_sensor (3,)          ← 静止時重力方向ベクトル (センサ座標),
    dt, using_hi_accel
    """
    analysis_raw, accel_info = build_analysis_raw(raw)

    n = phase["n"]
    stat_idx = phase["stationary_idx"]
    has_hi = accel_info["selected"] in ("hi", "legacy")
    dt = 1.0 / sample_rate_hz

    # ── センサ生データ読み込み ─────────────────────────────────────────
    ax_raw = np.asarray(analysis_raw.get("ax_mg", [])[:n], float)
    ay_raw = np.asarray(analysis_raw.get("ay_mg", [])[:n], float)
    az_raw = np.asarray(analysis_raw.get("az_mg", [])[:n], float)
    gx_raw = np.asarray(raw.get("gx_dps", [])[:n], float) * _DPS_TO_RPS
    gy_raw = np.asarray(raw.get("gy_dps", [])[:n], float) * _DPS_TO_RPS
    gz_raw = np.asarray(raw.get("gz_dps", [])[:n], float) * _DPS_TO_RPS

    # mg → m/s²
    ax = ax_raw * _MG_TO_MS2
    ay = ay_raw * _MG_TO_MS2
    az = az_raw * _MG_TO_MS2

    init_s0, init_s1 = _init_window_bounds(phase, n, sample_rate_hz)

    # 初期化窓を少し長めに取り、trimmed mean で重力方向と gyro bias を安定化する。
    g_sensor = _robust_vector_center(
        ax[init_s0:init_s1],
        ay[init_s0:init_s1],
        az[init_s0:init_s1],
    )
    gyro_bias = _robust_vector_center(
        gx_raw[init_s0:init_s1],
        gy_raw[init_s0:init_s1],
        gz_raw[init_s0:init_s1],
    )
    gx = gx_raw - gyro_bias[0]
    gy = gy_raw - gyro_bias[1]
    gz = gz_raw - gyro_bias[2]

    # デフォルト（既存）実装を保持
    if mode != "swing_c":
        g_norm = float(np.linalg.norm(g_sensor))
        if g_norm < 1e-3:
            g_norm = _G_TO_MS2

        R0 = _R0_from_gravity(g_sensor)

        R = R0.copy()
        AA = np.empty(n)
        euler = np.empty((n, 3))
        R_series = np.empty((n, 3, 3))

        for t in range(n):
            if t > 0:
                dR = _rodrigues_dR(float(gx[t]), float(gy[t]), float(gz[t]), dt)
                R = R @ dR
            R_series[t] = R
            euler[t] = _euler_from_R(R)
            AA[t] = math.sqrt(ax[t] ** 2 + ay[t] ** 2 + az[t] ** 2)
        euler_addr = euler[stat_idx]
        euler_delta = euler - euler_addr

        # head vector in local coordinates
        H_local = np.array([0.0, 0.0, -float(bat_length_m)])
        head_offset = np.empty((n, 3))
        for t in range(n):
            head_offset[t] = R_series[t] @ H_local

        return {
            "ok": True,
            "n": n,
            "euler_deg": euler,
            "euler_delta_deg": euler_delta,
            "R_series": R_series,
            "AA": AA,
            "g_sensor": g_sensor,
            "g_norm": g_norm,
            "init_window": {"start": init_s0, "end": init_s1, "samples": init_s1 - init_s0},
            "gyro_bias_rps": gyro_bias,
            "gyro_bias_dps": gyro_bias / _DPS_TO_RPS,
            "stationary_ok": bool(phase.get("stationary_ok", False)),
            "stationary_confidence": float(phase.get("stationary_confidence", 0.0)),
            "stationary_reason": phase.get("stationary_reason", "unknown"),
            "dt": dt,
            "gz_raw_rps": gz_raw,
            "using_hi_accel": has_hi,
            "accel_source": accel_info["selected"],
            "head_offset": head_offset,
        }

    # ── swing.c に合わせたクォータニオンベース実装（磁気未使用）
    # ローカル角速度は rad/s。前時刻のグローバル回転軸を用いて
    # グローバル座標系まわりの回転をクォータニオンで計算し，
    # 累積クォータニオンを左乗（q <- q_delta ⊗ q）で更新する。

    local_a = np.stack([ax, ay, az], axis=1)
    local_w = np.stack([gx, gy, gz], axis=1)

    W = np.sqrt(gx * gx + gy * gy + gz * gz)

    # series containers
    q_series = np.empty((n, 4), dtype=float)   # quaternion [w,x,y,z]
    RO_series = np.empty((n, 3, 3), dtype=float)
    AXg = np.empty((n, 3), dtype=float)
    HXg = np.empty((n, 3), dtype=float)
    AA = np.empty(n, dtype=float)

    # head vector in local coordinates
    H_local = np.array([0.0, 0.0, -float(bat_length_m)])

    # normalization arrays for global angular axis (WX,WY,WZ)
    WX = np.zeros(n, dtype=float)
    WY = np.zeros(n, dtype=float)
    WZ = np.zeros(n, dtype=float)

    # t=0 初期化
    q = np.array([1.0, 0.0, 0.0, 0.0], dtype=float)
    q_series[0] = q.copy()
    Rmat = _quat_to_R(q)
    RO_series[0] = Rmat
    AXg[0] = Rmat @ local_a[0]
    AA[0] = float(np.linalg.norm(AXg[0]))
    HXg[0] = Rmat @ H_local

    if W[0] == 0:
        WX[0] = WY[0] = WZ[0] = 0.0
    else:
        WX[0] = float(gx[0] / W[0])
        WY[0] = float(gy[0] / W[0])
        WZ[0] = float(gz[0] / W[0])

    for t in range(1, n):
        # use previous global normalized axis and previous magnitude to form delta rotation
        prev_axis = np.array([WX[t - 1], WY[t - 1], WZ[t - 1]], dtype=float)
        prev_w_mag = float(W[t - 1])

        if prev_w_mag <= 0.0 or np.linalg.norm(prev_axis) < 1e-12:
            qd = np.array([1.0, 0.0, 0.0, 0.0], dtype=float)
        else:
            theta = prev_w_mag * dt
            qd = _quat_from_axis_angle(prev_axis, theta)

        # left-multiply: q <- qd ⊗ q (global-axis rotation)
        q = _quat_mul(qd, q)
        q = _quat_normalize(q)

        # record
        q_series[t] = q.copy()
        Rmat = _quat_to_R(q)
        RO_series[t] = Rmat

        # transform local angular velocity to global and normalize for next step
        tmpW = Rmat @ local_w[t]
        WX[t] = float(tmpW[0])
        WY[t] = float(tmpW[1])
        WZ[t] = float(tmpW[2])

        # transform accel and head vector
        AXg[t] = Rmat @ local_a[t]
        AA[t] = float(np.linalg.norm(AXg[t]))
        HXg[t] = Rmat @ H_local

        # normalize global axis for next iteration
        if W[t] == 0:
            WX[t] = WY[t] = WZ[t] = 0.0
        else:
            WX[t] = float(WX[t] / W[t])
            WY[t] = float(WY[t] / W[t])
            WZ[t] = float(WZ[t] / W[t])

    # 方向余弦行列 L を静止時の global accel (AXg,AA) から算出（既存ロジックと同じ）
    L = np.zeros((3, 3))
    stat = int(stat_idx)
    AA_stat = AA[stat] if stat >= 0 and stat < n else 1.0
    if AA_stat == 0:
        AA_stat = 1.0

    L[2, 0] = AXg[stat, 0] / AA_stat
    L[2, 1] = AXg[stat, 1] / AA_stat
    L[0, 1] = 0.0

    v = 1.0 - L[0, 1] * L[0, 1] - L[2, 1] * L[2, 1]
    L[1, 1] = math.sqrt(v) if v > 0.0 else 1.0

    if abs(L[1, 1]) < 1e-12:
        L[1, 1] = 1.0

    L[1, 0] = -(L[2, 0] * L[2, 1]) / L[1, 1]

    v2 = 1.0 - L[1, 0] * L[1, 0] - L[2, 0] * L[2, 0]
    L[0, 0] = math.sqrt(v2) if v2 > 0.0 else 1.0

    if AXg[0, 2] < 0:
        L[0, 0] *= -1.0

    L[0, 2] = L[1, 0] * L[2, 1] - L[2, 0] * L[1, 1]
    L[1, 2] = L[2, 0] * L[0, 1] - L[0, 0] * L[2, 1]
    L[2, 2] = L[0, 0] * L[1, 1] - L[1, 0] * L[0, 1]

    # L を掛けて最終的な world (重力基準) 座標に変換
    AX2 = np.empty_like(AXg)
    HX2 = np.empty_like(HXg)
    AA2 = np.empty_like(AA)
    R_series_final = np.empty_like(RO_series)
    for t in range(n):
        AX2[t] = L @ AXg[t]
        HX2[t] = L @ HXg[t]
        AA2[t] = float(np.linalg.norm(AX2[t]))
        R_series_final[t] = L @ RO_series[t]

    # euler from final R
    euler = np.empty((n, 3))
    for t in range(n):
        euler[t] = _euler_from_R(R_series_final[t])

    euler_addr = euler[stat_idx]
    euler_delta = euler - euler_addr

    g_norm = float(AA2[stat])

    return {
        "ok": True,
        "n": n,
        "euler_deg": euler,
        "euler_delta_deg": euler_delta,
        "R_series": R_series_final,
        "AA": AA2,
        "g_sensor": g_sensor,
        "g_norm": g_norm,
        "init_window": {"start": init_s0, "end": init_s1, "samples": init_s1 - init_s0},
        "gyro_bias_rps": gyro_bias,
        "gyro_bias_dps": gyro_bias / _DPS_TO_RPS,
        "stationary_ok": bool(phase.get("stationary_ok", False)),
        "stationary_confidence": float(phase.get("stationary_confidence", 0.0)),
        "stationary_reason": phase.get("stationary_reason", "unknown"),
        "dt": dt,
        "gz_raw_rps": gz_raw,
        "using_hi_accel": has_hi,
        "accel_source": accel_info["selected"],
        "head_offset": HX2,
    }
