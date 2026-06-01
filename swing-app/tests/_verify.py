"""一時的な数値検証スクリプト"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analysis.phase_detection import detect_swing_phase
from analysis.orientation import compute_orientation
import json

for fname, label in [
    ("test_1_static.json",      "静止"),
    ("test_2_pitch_tilt.json",  "Pitch"),
    ("test_3_up_down.json",     "上下"),
]:
    with open(f"data/swings/{fname}", encoding="utf-8") as f:
        ds = json.load(f)
    raw  = ds["raw"]
    meta = ds["meta"]
    hz   = meta["hz_nominal"]

    phase  = detect_swing_phase(raw, hz)
    orient = compute_orientation(raw, phase, hz)
    eu     = orient["euler_delta_deg"]
    g_mg   = orient["g_norm"] / 9.81 * 1000

    print(f"\n=== {label} ({fname}) ===")
    print(f"  stationary_idx : {phase['stationary_idx']}  ({phase['stationary_idx']/hz*1000:.0f} ms)")
    print(f"  impact_idx     : {phase['impact_idx']}")
    print(f"  g_norm         : {g_mg:.0f} mg  (期待: 1000)")
    # 各フェーズ代表点
    n = int(phase["n"])
    pts = [
        (int(0.15 * hz), "0.15s 静止"),
        (int(0.45 * hz), "0.45s 回転中"),
        (int(0.75 * hz), "0.75s ホールド"),
        (int(1.05 * hz), "1.05s 復帰"),
        (n - 1, "end"),
    ]
    for idx, lbl in pts:
        idx = max(0, min(n - 1, idx))
        print(f"  ΔRoll/ΔPitch/ΔYaw @ {lbl}: "
              f"{eu[idx,0]:.1f} / {eu[idx,1]:.1f} / {eu[idx,2]:.1f} deg")
