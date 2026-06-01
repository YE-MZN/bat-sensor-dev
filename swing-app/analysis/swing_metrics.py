from __future__ import annotations

import math
from typing import Any

import numpy as np

_VSTART_THRESH_MS = 1.0  # m/s — スイング開始判定の速度閾値


def compute_swing_metrics(
    raw: dict[str, Any],
    orient: dict[str, Any],
    phase: dict[str, Any],
    sample_rate_hz: int = 960,
    bat_length_m: float = 0.84,
) -> dict[str, Any]:
    """
    swing.c の baa_analysis() 速度・変位・指標算出ブロックを Python 移植。

    処理ステップ:
      9.  重力除去済み加速度を積分 → グリップグローバル速度
      10. 速度積分 → グリップグローバル変位
      (飛球方向 X 軸整合のための M 行列を算出・適用)
      11. ヘッド変位 = グリップ変位 + ヘッドオフセット
      12. ヘッド変位を微分 → ヘッド速度
      13. 各種指標算出 (V / T / Roll / Upper / Bat_Angle / ROR / F / maxV)

    Returns dict:
        V_kmh: float          インパクト時ヘッドスピード [km/h]
        T_sec: float          スイング時間 [s]
        Roll: float           ローリング [rev/s]
        Upper_deg: float      アッパースイング角 [°]
        Bat_Angle_deg: float  ヘッドたれ角 [°]
        ROR_m: float | None   回転半径 [m]
        F: float              インパクト強度
        maxV_kmh: float       最高ヘッドスピード [km/h]
        maxV_idx: int         最高速度インデックス
        swing_start_idx: int  スイング開始インデックス
        head_velocity: list[float]   ヘッド速度時系列 [km/h]
        head_position_x: list[float] ヘッド X 変位 [m]
        head_position_y: list[float] ヘッド Y 変位 [m]
        head_position_z: list[float] ヘッド Z 変位 [m]
        grip_position_x: list[float] グリップ X 変位 [m]
        grip_position_y: list[float] グリップ Y 変位 [m]
        grip_position_z: list[float] グリップ Z 変位 [m]
    """
    n          = orient["n"]
    stat_idx   = phase["stationary_idx"]
    impact_idx = phase["impact_idx"]
    dt         = orient["dt"]

    ax2  = orient["ax2"]
    ay2  = orient["ay2"]
    az2_gf = orient["az2_gravity_free"]  # 重力除去済み
    hx2  = orient["hx2"]
    hy2  = orient["hy2"]
    hz2  = orient["hz2"]
    gz   = orient["gz_raw_rps"]

    # ------------------------------------------------------------------ #
    # 9. グリップグローバル速度の積分 (静止点を初速 0 とする)               #
    # ------------------------------------------------------------------ #
    Vgx = np.zeros(n)
    Vgy = np.zeros(n)
    Vgz = np.zeros(n)
    for t in range(stat_idx + 1, n):
        Vgx[t] = Vgx[t - 1] + ax2[t] * dt
        Vgy[t] = Vgy[t - 1] + ay2[t] * dt
        Vgz[t] = Vgz[t - 1] + az2_gf[t] * dt

    # ------------------------------------------------------------------ #
    # 10. グリップグローバル変位の積分                                      #
    # ------------------------------------------------------------------ #
    Xgx = np.zeros(n)
    Xgy = np.zeros(n)
    Xgz = np.zeros(n)
    for t in range(stat_idx + 1, n):
        Xgx[t] = Xgx[t - 1] + Vgx[t] * dt
        Xgy[t] = Xgy[t - 1] + Vgy[t] * dt
        Xgz[t] = Xgz[t - 1] + Vgz[t] * dt

    # ------------------------------------------------------------------ #
    # M 行列: インパクト時の速度方向を X 軸に揃える (飛球方向 = X 軸)      #
    # ------------------------------------------------------------------ #
    vx_imp = float(Vgx[impact_idx])
    vy_imp = float(Vgy[impact_idx])
    THETA = math.atan2(vy_imp, vx_imp) if (abs(vx_imp) > 1e-8 or abs(vy_imp) > 1e-8) else 0.0

    cT = math.cos(-THETA)
    sT = math.sin(-THETA)
    M = np.array([[cT, -sT, 0.0],
                  [sT,  cT, 0.0],
                  [0.0, 0.0, 1.0]])

    Vg3   = (M @ np.stack([Vgx, Vgy, Vgz])).T    # (n, 3)
    Xg3   = (M @ np.stack([Xgx, Xgy, Xgz])).T    # (n, 3)
    Hg3   = (M @ np.stack([hx2, hy2, hz2])).T     # (n, 3)

    # ------------------------------------------------------------------ #
    # 11. ヘッド変位 = グリップ変位 + ヘッドオフセット                      #
    # ------------------------------------------------------------------ #
    Xt3 = Xg3 + Hg3  # (n, 3)

    # ------------------------------------------------------------------ #
    # 12. ヘッド速度 (5点ステンシル微分)                                   #
    # ------------------------------------------------------------------ #
    Vt3 = np.zeros((n, 3))
    c12dt = 12.0 * dt
    for t in range(2, n - 3):
        for ax_i in range(3):
            Vt3[t, ax_i] = (
                -Xt3[t + 2, ax_i]
                + 8 * Xt3[t + 1, ax_i]
                - 8 * Xt3[t - 1, ax_i]
                + Xt3[t - 2, ax_i]
            ) / c12dt

    Vtop  = np.sqrt(Vt3[:, 0] ** 2 + Vt3[:, 1] ** 2 + Vt3[:, 2] ** 2)
    Vgrip = np.sqrt(Vg3[:, 0] ** 2 + Vg3[:, 1] ** 2 + Vg3[:, 2] ** 2)

    # ------------------------------------------------------------------ #
    # スイング開始インデックスの再検出 (Vtop がしきい値を下回る最後の点)     #
    # ------------------------------------------------------------------ #
    swing_start = max(0, stat_idx)
    for t in range(impact_idx, 0, -1):
        if Vtop[t] < _VSTART_THRESH_MS:
            swing_start = t
            break

    # ------------------------------------------------------------------ #
    # 最高ヘッドスピード                                                   #
    # ------------------------------------------------------------------ #
    s = swing_start
    e = impact_idx + 1
    if s < e:
        rel_idx = int(np.argmax(Vtop[s:e]))
        maxV_idx = rel_idx + s
    else:
        maxV_idx = impact_idx
    maxV = float(Vtop[maxV_idx])

    # ------------------------------------------------------------------ #
    # 13. 各種指標 (swing.c 手順 21)                                      #
    # ------------------------------------------------------------------ #

    # (1) V: インパクト時ヘッドスピード [km/h]
    V = float(Vtop[impact_idx]) * 3.6

    # (2) T: スイング時間 [s]
    T = (impact_idx - swing_start) / sample_rate_hz

    # (3) Roll: インパクト時 Wz [rev/s]
    Roll = float(gz[impact_idx]) / (2.0 * math.pi)

    # (4) Upper: XZ 平面でのヘッド速度の入射角 [°]
    Vt_imp = Vt3[impact_idx]
    if abs(Vt_imp[0]) > 1e-6:
        Upper = math.degrees(math.atan2(Vt_imp[2], Vt_imp[0]))
    else:
        Upper = 0.0

    # (5) Bat_Angle: YZ 平面でのバット角度 [°]
    Xg_imp = Xg3[impact_idx]
    Xt_imp = Xt3[impact_idx]
    dY = float(Xg_imp[1] - Xt_imp[1])
    dZ = float(Xg_imp[2] - Xt_imp[2])
    Bat_Angle = -math.degrees(math.atan2(dZ, dY)) if abs(dY) > 1e-6 else 0.0

    # (6) ROR: 回転半径 [m]
    Vg_bat = float(Vgrip[impact_idx])
    Vt_bat = float(Vtop[impact_idx])
    if abs(Vg_bat - Vt_bat) > 1e-6 and abs(Vt_bat) > 1e-6:
        ROR: float | None = Vg_bat * bat_length_m / abs(Vg_bat - Vt_bat)
        if ROR > 10.0 or ROR < 0:
            ROR = None
    else:
        ROR = None

    # (7) F: インパクト強度 (Vtop の5点後退微分)
    if impact_idx >= 4:
        F = float((3 * Vtop[impact_idx - 4]
                   - 16 * Vtop[impact_idx - 3]
                   + 36 * Vtop[impact_idx - 2]
                   - 48 * Vtop[impact_idx - 1]
                   + 25 * Vtop[impact_idx]) * sample_rate_hz / 12.0)
    else:
        F = 0.0

    return {
        "V_kmh":          round(V, 1),
        "T_sec":          round(T, 3),
        "Roll":           round(Roll, 2),
        "Upper_deg":      round(Upper, 1),
        "Bat_Angle_deg":  round(Bat_Angle, 1),
        "ROR_m":          round(ROR, 3) if ROR is not None else None,
        "F":              round(F, 2),
        "maxV_kmh":       round(maxV * 3.6, 1),
        "maxV_idx":       int(maxV_idx),
        "swing_start_idx": int(swing_start),
        # 時系列（可視化用）
        "head_velocity":   (Vtop * 3.6).tolist(),
        "head_position_x": Xt3[:, 0].tolist(),
        "head_position_y": Xt3[:, 1].tolist(),
        "head_position_z": Xt3[:, 2].tolist(),
        "grip_position_x": Xg3[:, 0].tolist(),
        "grip_position_y": Xg3[:, 1].tolist(),
        "grip_position_z": Xg3[:, 2].tolist(),
    }
