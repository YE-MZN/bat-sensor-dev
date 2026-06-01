"""
tests/make_test_data.py
=======================
テスト用センサデータを生成して data/swings/ に保存するスクリプト。

BLE デバイスがなくても Review タブで動作を確認できる。

生成シナリオ
------------
1. test_1_static.json
    センサを Z 上向き（az ≈ 1000 mg）で 1.2 秒間完全静止。
   期待値: Euler 全軸 ≈ 0°、加速度ノルム ≈ 1000 mg 一定。

2. test_2_pitch_tilt.json
   Y 軸まわりに ±45° 往復回転。姿勢計算の数値検証用。
   期待値: ΔPitch が 0° → +45° → +45° → 0° と変化。

3. test_3_up_down.json
   回転なし・上下並進のみ（ジャイロ ≈ 0）。
   期待値: 加速度ノルムが振動するが Euler 全軸 ≈ 0°。

使い方
------
    python tests/make_test_data.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA_DIR = ROOT / "data" / "swings"
DATA_DIR.mkdir(parents=True, exist_ok=True)

HZ  = 960
N   = 1152          # 1.2 秒 = 1152 サンプル (1000 ms pre + 200 ms post)
DT  = 1.0 / HZ
RNG = np.random.default_rng(42)

_NA = 5.0        # 加速度ノイズ (mg)
_NG = 0.3        # ジャイロノイズ (dps)
_NM = 1.0        # 磁気ノイズ (μT)
_G  = 1000.0     # 重力加速度標準値 (mg)


# ── 基本ユーティリティ ─────────────────────────────────────────────────

def _skew(v: np.ndarray) -> np.ndarray:
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def _dR(wx: float, wy: float, wz: float, dt: float) -> np.ndarray:
    """Rodrigues の微小回転行列 (rad/s × dt)"""
    theta = math.sqrt(wx*wx + wy*wy + wz*wz) * dt
    if theta < 1e-12:
        return np.eye(3)
    mag = math.sqrt(wx*wx + wy*wy + wz*wz)
    K = _skew(np.array([wx/mag, wy/mag, wz/mag]))
    return np.eye(3) + math.sin(theta)*K + (1 - math.cos(theta))*(K @ K)


def _gyro_to_accel(
    gx_dps: np.ndarray,
    gy_dps: np.ndarray,
    gz_dps: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    ジャイロ信号から R(t) を Rodrigues 積分し、
    各時刻のセンサ座標系での重力加速度を計算する。

    初期姿勢: R = I (センサ Z 軸 = 世界 Z 軸 = 上向き)
             → ax=0, ay=0, az=_G がスタート地点。
    """
    G_WORLD = np.array([0.0, 0.0, _G])   # 世界座標系での重力 (mg)
    R  = np.eye(3)
    ax = np.empty(N)
    ay = np.empty(N)
    az = np.empty(N)

    for t in range(N):
        if t > 0:
            R = R @ _dR(
                gx_dps[t] * (math.pi / 180),
                gy_dps[t] * (math.pi / 180),
                gz_dps[t] * (math.pi / 180),
                DT,
            )
        g_s = R.T @ G_WORLD          # センサ座標での重力
        ax[t] = g_s[0] + RNG.normal(0, _NA)
        ay[t] = g_s[1] + RNG.normal(0, _NA)
        az[t] = g_s[2] + RNG.normal(0, _NA)

    return ax, ay, az


def _mag() -> tuple[list, list, list]:
    """東京近郊の地磁気（ほぼ一定）を模擬する。"""
    return (
        (25  + RNG.normal(0, _NM, N)).tolist(),
        (5   + RNG.normal(0, _NM, N)).tolist(),
        (-45 + RNG.normal(0, _NM, N)).tolist(),
    )


def _save(fname: str, hour: int, desc: str, raw: dict) -> None:
    ds = {
        "meta": {
            "dataset_id":  fname.replace(".json", ""),
            "received_at": f"2026-04-06 {hour:02d}:00:00",
            "hz_nominal":  HZ,
            "samples":     N,
            "header_body_len": N * 18,
            "window_ms":   int(round(1000.0 * N / HZ)),
            "description": desc,
        },
        "raw": raw,
    }
    out = DATA_DIR / fname
    with open(out, "w", encoding="utf-8") as f:
        json.dump(ds, f, ensure_ascii=False)
    print(f"  → {fname}  ({N} サンプル, {N/HZ:.1f} 秒)")


# ── シナリオ 1: 完全静止 ────────────────────────────────────────────

def make_static() -> None:
    """センサを Z 上向き水平に置いて静止させたケース。"""
    gx = RNG.normal(0, _NG, N)
    gy = RNG.normal(0, _NG, N)
    gz = RNG.normal(0, _NG, N)
    ax = RNG.normal(0, _NA, N)
    ay = RNG.normal(0, _NA, N)
    az = _G + RNG.normal(0, _NA, N)
    mx, my, mz = _mag()

    _save(
        "test_1_static.json", 1,
        (
            "【ベースライン: 完全静止】センサを Z 軸上向きで 1.2 秒間静止。\n"
            "期待値 ▶ 加速度ノルム ≈ 1000 mg (一定) / "
            "ジャイロ ≈ 0 dps / "
            "Euler 全軸 ≈ 0° / "
            "重力推定ノルム ≈ 1000 mg"
        ),
        {
            "ax_mg": ax.tolist(), "ay_mg": ay.tolist(), "az_mg": az.tolist(),
            "gx_dps": gx.tolist(), "gy_dps": gy.tolist(), "gz_dps": gz.tolist(),
            "mx_ut": mx, "my_ut": my, "mz_ut": mz,
        },
    )


# ── シナリオ 2: Y 軸 Pitch 往復回転 ──────────────────────────────────

def make_pitch_tilt() -> None:
    """
    姿勢計算の数値検証用テスト。
        gy = +150 dps で 0.3 秒 → Pitch が +45° になり、
        gy = -150 dps で 0.3 秒 → 0° に戻る。

    タイムライン:
            0.0-0.3 s : 静止 (address)
            0.3-0.6 s : gy = +150 dps → Pitch 徐々に +45°
            0.6-0.9 s : 静止 (45° ホールド)
            0.9-1.2 s : gy = -150 dps → Pitch 0° に戻る
    """
    gx = RNG.normal(0, _NG, N)
    gy = RNG.normal(0, _NG, N)
    gz = RNG.normal(0, _NG, N)

    gy[int(0.3*HZ):int(0.6*HZ)] += 150.0     # 前傾き (pitch+)
    gy[int(0.9*HZ):]            += -150.0    # 元に戻す

    ax, ay, az = _gyro_to_accel(gx, gy, gz)
    mx, my, mz = _mag()

    _save(
        "test_2_pitch_tilt.json", 2,
        (
            "【姿勢計算検証: Y 軸回転 ±45°】\n"
            "0.0-0.3s: 静止(address) | "
            "0.3-0.6s: gy=+150 dps で回転 → Pitch+45° | "
            "0.6-0.9s: 45° ホールド | "
            "0.9-1.2s: gy=-150 dps で復帰 → Pitch 0°\n"
            "期待値 ▶ ΔPitch: 0° → +45° → +45° → 0° | ΔRoll/ΔYaw: ほぼ 0° 維持\n"
            "確認ポイント ▶ gy チャートの±スパイク / az: 1000→707→1000 mg / "
            "Euler ΔPitch が +45° に達しているか"
        ),
        {
            "ax_mg": ax.tolist(), "ay_mg": ay.tolist(), "az_mg": az.tolist(),
            "gx_dps": gx.tolist(), "gy_dps": gy.tolist(), "gz_dps": gz.tolist(),
            "mx_ut": mx, "my_ut": my, "mz_ut": mz,
        },
    )


# ── シナリオ 3: 上下並進（回転なし） ──────────────────────────────────

def make_up_down() -> None:
    """
    ユーザーがその場でセンサを上下に動かすケースを模擬。
    回転は一切なし（ジャイロ ≈ 0）。

    0.2-1.0 s に振幅 400 mg / 1 Hz の sin 波状並進加速度を az に加算する。
    → 加速度ノルムは 600～1400 mg で振動するが、
      Euler は 0° のまま変化しないはず（姿勢計算はジャイロ積分なので並進に無反応）。
    """
    gx = RNG.normal(0, _NG, N)
    gy = RNG.normal(0, _NG, N)
    gz = RNG.normal(0, _NG, N)

    ax = RNG.normal(0, _NA, N)
    ay = RNG.normal(0, _NA, N)
    az = _G + RNG.normal(0, _NA, N)

    # 上下並進加速度パターン
    t_arr = np.arange(N) * DT
    mask  = (t_arr >= 0.2) & (t_arr < 1.0)
    az[mask] += (400.0 * np.sin(2 * math.pi * 1.0 * (t_arr[mask] - 0.2)))

    mx, my, mz = _mag()

    _save(
        "test_3_up_down.json", 3,
        (
            "【上下移動テスト: 並進のみ・回転なし】\n"
            "0.2-1.0s に振幅 400 mg / 1 Hz の上下並進加速度を印加。ジャイロはほぼ 0。\n"
            "期待値 ▶ 加速度ノルム: 600～1400 mg で振動 | "
            "ジャイロノルム: ≈ 0 dps | "
            "Euler 全軸: ≈ 0°（加速度が大きくても姿勢計算は変化しない）\n"
            "確認ポイント ▶ 加速度が振動 → そのまま Euler に影響が出ていないか確認"
        ),
        {
            "ax_mg": ax.tolist(), "ay_mg": ay.tolist(), "az_mg": az.tolist(),
            "gx_dps": gx.tolist(), "gy_dps": gy.tolist(), "gz_dps": gz.tolist(),
            "mx_ut": mx, "my_ut": my, "mz_ut": mz,
        },
    )


# ── エントリーポイント ─────────────────────────────────────────────────

if __name__ == "__main__":
    print(f"テストデータを生成中... → {DATA_DIR}\n")
    make_static()
    make_pitch_tilt()
    make_up_down()
    print("\n完了。Review タブでファイルを選択してください。")
