"""
pilot_premo_animation.py

簡易パイロット: `components.phase_chart.render_sensor_animation` を
ダミーデータで呼び出して、カメラ固定でボードが動く様子を確認するための
Streamlit スクリプト。

実行:
    conda activate base
    python -m streamlit run pilot_premo_animation.py

"""

import numpy as np
import streamlit as st
from components.phase_chart import render_sensor_animation

st.set_page_config(page_title="Pilot: Board animation", layout="wide")
st.title("Pilot: Board animation（固定カメラ）")

col1, col2 = st.columns([1, 2])
with col1:
    n = st.slider("Frames (n)", 20, 1000, 240, 10)
    hz = st.slider("Sample rate (Hz)", 10, 1000, 200, 10)
    amp_roll = st.slider("Roll amplitude (deg)", 0.0, 60.0, 20.0)
    amp_pitch = st.slider("Pitch amplitude (deg)", 0.0, 60.0, 15.0)
    amp_yaw = st.slider("Yaw amplitude (deg)", 0.0, 60.0, 10.0)
    amp_trans = st.slider("Translation amplitude (m)", 0.0, 0.5, 0.08, 0.01)
    seed = st.number_input("Random seed", value=0, step=1)
    run_btn = st.button("Generate & Show")
with col2:
    st.markdown("このパイロットではボードの回転をシミュレーションします。カメラは固定され、ボードだけが時系列で動きます。")


def euler_to_R(roll_deg: float, pitch_deg: float, yaw_deg: float) -> np.ndarray:
    """Z(yaw) -> Y(pitch) -> X(roll) の順で回転行列を作る。"""
    r = np.deg2rad(roll_deg)
    p = np.deg2rad(pitch_deg)
    y = np.deg2rad(yaw_deg)
    Rx = np.array([[1, 0, 0], [0, np.cos(r), -np.sin(r)], [0, np.sin(r), np.cos(r)]])
    Ry = np.array([[np.cos(p), 0, np.sin(p)], [0, 1, 0], [-np.sin(p), 0, np.cos(p)]])
    Rz = np.array([[np.cos(y), -np.sin(y), 0], [np.sin(y), np.cos(y), 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


if run_btn:
    np.random.seed(int(seed))
    t = np.linspace(0, 2 * np.pi, int(n))
    roll = amp_roll * np.sin(t)
    pitch = amp_pitch * np.sin(1.3 * t + 0.2)
    yaw = amp_yaw * np.sin(0.8 * t - 0.1)

    R_series = np.stack([euler_to_R(float(roll[i]), float(pitch[i]), float(yaw[i])) for i in range(int(n))], axis=0)
    euler_deg = np.column_stack([roll, pitch, yaw])
    orient = {"R_series": R_series, "euler_delta_deg": (euler_deg - euler_deg[0]).astype(float)}
    phase = {"stationary_idx": 0, "impact_idx": int(n) - 1}

    # 簡易並進系列（小さな円弧運動：X,Y に sin/cos を与える）
    trans_x = amp_trans * np.cos(0.7 * t)
    trans_y = amp_trans * np.sin(0.7 * t)
    trans_z = 0.0 * t
    pos_series = np.column_stack([trans_x, trans_y, trans_z])

    render_sensor_animation(orient, phase, sample_rate_hz=int(hz), height=820, pos_series=pos_series, pilot_mode=True, use_sphere=False)
else:
    st.info("左のパラメータを調整して「Generate & Show」を押してください。")
