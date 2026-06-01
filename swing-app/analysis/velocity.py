from __future__ import annotations

from typing import Any

import numpy as np

from analysis.accel_source import build_analysis_raw
from analysis.orientation import compute_orientation


_MG_TO_MS2 = 9.81 / 1000.0
_SAT_MG = 1_000_000.0  # 1e6 mg == 1000 g, 明らかに異常なスパイクとして扱う閾値

_BOARD_X_M = 0.16
_BOARD_Y_M = 0.115


def _rigid_point_kinematics(
    origin_position: np.ndarray,
    origin_velocity: np.ndarray,
    rotation_series: np.ndarray,
    gyro_local_rps: np.ndarray,
    point_local_offset_m: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    try:
        point_offset_world = np.einsum("nij,j->ni", rotation_series, point_local_offset_m)
        omega_world = np.einsum("nij,nj->ni", rotation_series, gyro_local_rps)
    except Exception:
        n = origin_velocity.shape[0]
        point_offset_world = np.empty((n, 3), dtype=float)
        omega_world = np.empty((n, 3), dtype=float)
        for t in range(n):
            point_offset_world[t] = rotation_series[t] @ point_local_offset_m
            omega_world[t] = rotation_series[t] @ gyro_local_rps[t]

    point_position = origin_position + point_offset_world
    point_velocity = origin_velocity + np.cross(omega_world, point_offset_world)
    point_speed = np.linalg.norm(point_velocity, axis=1)
    return point_position, point_velocity, point_speed


def compute_sensor_velocity(
    raw: dict[str, Any],
    phase: dict[str, Any],
    sample_rate_hz: int = 960,
    impact_window: int = 5,
    orientation_mode: str = "default",
    board_x_m: float = _BOARD_X_M,
    board_y_m: float = _BOARD_Y_M,
) -> dict[str, Any]:
    """
    センサ生データから「センサ固有の並進速度」を推定する。

    手順:
    - `compute_orientation` で回転行列 series と重力大きさを取得
    - 加速度 (mg) → m/s^2 に変換
    - 各サンプルでローカル加速度をワールド座標へ変換
    - 重力 [0,0,g_norm] を引いて実効並進加速度を得る
    - 静止インデックスを初期速度 0 として台形積分で速度を算出

    戻り値: dict with keys `v` (n,3), `speed` (n,), `impact_speed`, `impact_speed_mean`, `dt`, `g_norm`
    """
    analysis_raw, _ = build_analysis_raw(raw)

    # orientation によって R_series と重力基準、dt を取得
    orient = compute_orientation(raw, phase, sample_rate_hz, mode=orientation_mode)
    auto_rescaled = False
    rescale_factor = 1.0
    # 異常に大きな g_norm が得られた場合、データ単位が "µg (micro-g)" である可能性を試す
    g_norm_raw = float(orient.get("g_norm", 9.81))
    if g_norm_raw > 50.0:
        # 試しに軸データを /1000 (µg -> mg) して再計算
        raw_try = dict(raw)
        for k in ("ax_mg", "ay_mg", "az_mg"):
            if k in raw_try:
                raw_try[k] = [float(x) / 1000.0 for x in raw_try[k]]
        analysis_raw_try, _ = build_analysis_raw(raw_try)
        orient_try = compute_orientation(raw_try, phase, sample_rate_hz, mode=orientation_mode)
        g_try = float(orient_try.get("g_norm", 9.81))
        # もしスケール調整で g_norm が妥当な範囲 (5..20 m/s^2) に近づくなら採用
        if 5.0 < g_try < 20.0 or g_try < g_norm_raw:
            analysis_raw = analysis_raw_try
            orient = orient_try
            auto_rescaled = True
            rescale_factor = 1/1000.0
            g_norm_raw = g_try
    R_series = np.asarray(orient["R_series"])  # (n,3,3)
    g_norm_raw = float(orient.get("g_norm", g_norm_raw))
    gravity_mps2 = 9.81
    dt = float(orient.get("dt", 1.0 / sample_rate_hz))

    n = int(phase.get("n", R_series.shape[0]))

    # 加速度を m/s^2 に変換（同時に mg スケールでの最大値/飽和を診断）
    ax_mg = np.asarray(analysis_raw.get("ax_mg", [])[:n], float)
    ay_mg = np.asarray(analysis_raw.get("ay_mg", [])[:n], float)
    az_mg = np.asarray(analysis_raw.get("az_mg", [])[:n], float)

    max_mg = 0.0
    if ax_mg.size or ay_mg.size or az_mg.size:
        max_mg = float(max(
            ax_mg.max() if ax_mg.size else 0.0,
            ay_mg.max() if ay_mg.size else 0.0,
            az_mg.max() if az_mg.size else 0.0,
            abs(ax_mg.min()) if ax_mg.size else 0.0,
            abs(ay_mg.min()) if ay_mg.size else 0.0,
            abs(az_mg.min()) if az_mg.size else 0.0,
        ))

    ax = ax_mg * _MG_TO_MS2
    ay = ay_mg * _MG_TO_MS2
    az = az_mg * _MG_TO_MS2
    gyro_bias_rps = np.asarray(orient.get("gyro_bias_rps", [0.0, 0.0, 0.0]), float)
    if gyro_bias_rps.shape != (3,):
        gyro_bias_rps = np.array([0.0, 0.0, 0.0], dtype=float)

    gx_rps = np.asarray(raw.get("gx_dps", [])[:n], float) * (np.pi / 180.0) - gyro_bias_rps[0]
    gy_rps = np.asarray(raw.get("gy_dps", [])[:n], float) * (np.pi / 180.0) - gyro_bias_rps[1]
    gz_rps = np.asarray(raw.get("gz_dps", [])[:n], float) * (np.pi / 180.0) - gyro_bias_rps[2]

    # 飽和検出: いずれか軸で閾値を超えるサンプルがあるか
    sat_mask = None
    sat_count = 0
    if ax_mg.size:
        sat_mask = (np.abs(ax_mg) > _SAT_MG) | (np.abs(ay_mg) > _SAT_MG) | (np.abs(az_mg) > _SAT_MG)
        sat_count = int(np.sum(sat_mask))

    # 異常に大きいスパイクを抑える（クリッピング）
    if sat_count > 0:
        # 単純クリッピングはインパルスの面積を大きく残すため、
        # 飽和区間は近傍値で線形補間して滑らかにする（さらに小窓中央値で平滑化）
        idx = np.arange(n)
        mask = sat_mask

        def _interp_axis(axis_vals: np.ndarray) -> np.ndarray:
            if mask is None or mask.sum() == 0:
                return axis_vals
            good = ~mask
            if good.sum() == 0:
                # 全て飽和している場合はクリップにフォールバック
                ms2_clip = _SAT_MG * _MG_TO_MS2
                return np.clip(axis_vals, -ms2_clip, ms2_clip)
            return np.interp(idx, idx[good], axis_vals[good])

        ax = _interp_axis(ax)
        ay = _interp_axis(ay)
        az = _interp_axis(az)

        # 小窓の中央値フィルタで残存ノイズを抑える
        def _median_smooth(a: np.ndarray, window: int = 5) -> np.ndarray:
            if a.size == 0:
                return a
            w = max(1, window)
            half = w // 2
            out = np.empty_like(a)
            for i in range(len(a)):
                s = max(0, i - half)
                e = min(len(a), i + half + 1)
                out[i] = float(np.median(a[s:e]))
            return out

        ax = _median_smooth(ax, window=5)
        ay = _median_smooth(ay, window=5)
        az = _median_smooth(az, window=5)

    local_a = np.stack([ax, ay, az], axis=1)  # (n,3)

    # world_a[t] = R_series[t] @ local_a[t]
    try:
        world_a = np.einsum("nij,nj->ni", R_series, local_a)
    except Exception:
        # Fallback: broadcast matmul
        world_a = np.empty_like(local_a)
        for t in range(n):
            world_a[t] = R_series[t] @ local_a[t]

    # 重力成分を除去（world Z 上向き = [0,0,g_norm]）
    gravity = np.array([0.0, 0.0, gravity_mps2])
    transl_a = world_a - gravity[None, :]

    # 速度を台形積分（静止インデックスをゼロ開始点にする）
    v = np.zeros_like(transl_a)
    stat = int(phase.get("stationary_idx", 0))
    if stat < 0:
        stat = 0

    # 前方積分（stat -> end）
    for t in range(stat + 1, n):
        v[t] = v[t - 1] + 0.5 * (transl_a[t - 1] + transl_a[t]) * dt

    speed = np.linalg.norm(v, axis=1)

    # 変位を台形積分で算出（グリップ位置）
    Xg = np.zeros_like(v)
    Xg[stat] = 0.0
    for t in range(stat + 1, n):
        Xg[t] = Xg[t - 1] + 0.5 * (v[t - 1] + v[t]) * dt

    # ヘッド位置 = グリップ位置 + ヘッドオフセット (orientation が提供する head_offset)
    # orientation が返す head_offset を (n,3) に正規化する
    raw_head = orient.get("head_offset")
    if raw_head is None:
        head_offset = np.zeros_like(Xg)
    else:
        arr = np.asarray(raw_head)
        if arr.ndim == 1:
            # 1D: (3,) の場合は全フレームに同じオフセットを適用
            if arr.size == 3:
                head_offset = np.tile(arr.reshape(1, 3), (n, 1))
            else:
                # 長さが一致しない場合はゼロ
                head_offset = np.zeros_like(Xg)
        elif arr.ndim == 2:
            # 2D: (n,3) あるいは (k,3)
            if arr.shape[0] == n and arr.shape[1] == 3:
                head_offset = arr.copy()
            elif arr.shape[1] == 1 and arr.shape[0] == n:
                # (n,1) -> broadcast to (n,3)
                head_offset = np.tile(arr, (1, 3))
            elif arr.shape[0] == 3 and arr.shape[1] != n:
                # (3,k) unexpected -> try transpose
                try:
                    cand = arr.T
                    if cand.shape[0] == n and cand.shape[1] == 3:
                        head_offset = cand
                    else:
                        head_offset = np.tile(arr.reshape(1, 3), (n, 1))
                except Exception:
                    head_offset = np.zeros_like(Xg)
            else:
                # fallback: use first row or zeros
                if arr.shape[0] > 0 and arr.shape[1] >= 3:
                    head_offset = np.tile(arr[0, :3].reshape(1, 3), (n, 1))
                else:
                    head_offset = np.zeros_like(Xg)
        else:
            head_offset = np.zeros_like(Xg)

    # shape assert
    if head_offset.shape != Xg.shape:
        try:
            head_offset = np.reshape(head_offset, Xg.shape)
        except Exception:
            head_offset = np.zeros_like(Xg)

    head_position = Xg + head_offset

    gyro_local_rps = np.stack([gx_rps, gy_rps, gz_rps], axis=1)
    x_tip_offset_local = np.array([float(board_x_m) * 0.5, 0.0, 0.0], dtype=float)
    x_tip_position, x_tip_velocity, x_tip_speed = _rigid_point_kinematics(
        origin_position=Xg,
        origin_velocity=v,
        rotation_series=R_series,
        gyro_local_rps=gyro_local_rps,
        point_local_offset_m=x_tip_offset_local,
    )

    impact = int(phase.get("impact_idx", n - 1))
    impact = max(0, min(impact, n - 1))
    start = max(0, impact - impact_window)
    impact_speed = float(speed[impact])
    impact_speed_mean = float(speed[start : impact + 1].mean()) if impact >= start else impact_speed
    x_tip_impact_speed = float(x_tip_speed[impact])
    x_tip_impact_speed_mean = float(x_tip_speed[start : impact + 1].mean()) if impact >= start else x_tip_impact_speed

    out = {
        "v": v,
        "speed": speed,
        "impact_speed": impact_speed,
        "impact_speed_mean": impact_speed_mean,
        "x_tip_velocity": x_tip_velocity,
        "x_tip_speed": x_tip_speed,
        "x_tip_impact_speed": x_tip_impact_speed,
        "x_tip_impact_speed_mean": x_tip_impact_speed_mean,
        "dt": dt,
        "g_norm": gravity_mps2,
        "g_norm_raw": g_norm_raw,
        "max_mg": max_mg,
        "saturated_count": sat_count,
        "saturation_threshold_mg": _SAT_MG,
        "auto_rescaled": auto_rescaled,
        "rescale_factor": rescale_factor,
        "orientation_mode": orientation_mode,
        "grip_position": Xg,
        "head_position": head_position,
        "x_tip_position": x_tip_position,
        "board_assumption": {
            "x_m": float(board_x_m),
            "y_m": float(board_y_m),
            "sensor_at_center": True,
            "x_tip_local_offset_m": x_tip_offset_local.tolist(),
        },
        # include orientation output so callers can render animated board
        "orient": orient,
    }
    return out
