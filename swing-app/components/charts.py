from __future__ import annotations

from typing import Any
import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st


COLORS = ["#0f766e", "#b45309", "#1d4ed8"]


def render_sensor_chart(
    title: str,
    data: dict[str, Any],
    keys: list[str],
    labels: list[str],
    sample_rate_hz: int,
    unit: str,
) -> None:
    lengths = [len(data.get(key, [])) for key in keys]
    sample_count = min(lengths) if lengths else 0
    if sample_count == 0:
        st.warning(f"{title}: データがありません")
        return

    hz = sample_rate_hz if sample_rate_hz and sample_rate_hz > 0 else 1
    time_ms = [(index / hz) * 1000.0 for index in range(sample_count)]
    frame = pd.DataFrame({"time_ms": time_ms})
    for key in keys:
        frame[key] = data.get(key, [])[:sample_count]

    fig = go.Figure()
    for index, (key, label) in enumerate(zip(keys, labels)):
        fig.add_trace(
            go.Scatter(
                x=frame["time_ms"],
                y=frame[key],
                mode="lines",
                name=label,
                line={"width": 2, "color": COLORS[index % len(COLORS)]},
            )
        )

    fig.update_layout(
        title=title,
        height=320,
        margin={"l": 20, "r": 20, "t": 40, "b": 20},
        xaxis_title="time (ms)",
        yaxis_title=unit,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
    )
    st.plotly_chart(fig, use_container_width=True)


def render_3d_trajectory(
    title: str,
    head_pos: Any,
    grip_pos: Any | None = None,
    sample_rate_hz: int | None = None,
    max_time_ms: int | None = 1000,
    key: str | None = None,
) -> None:
    """3D 軌跡を描画する（head_pos: (n,3), grip_pos: optional (n,3)）"""
    # head_pos を numpy 配列に変換してチェック
    try:
        pts = np.asarray(list(head_pos), dtype=float)
    except Exception:
        st.warning(f"{title}: head_pos が不正です")
        return

    if pts.ndim != 2 or pts.shape[1] != 3:
        st.warning(f"{title}: head_pos は (n,3) の形状である必要があります")
        return

    n = pts.shape[0]
    if n == 0:
        st.warning(f"{title}: データがありません")
        return

    # 時間ウィンドウでクリップ（先頭から max_time_ms まで）
    hz = sample_rate_hz or 1
    if max_time_ms is not None:
        end_idx = min(n, int(hz * (max_time_ms / 1000.0)) + 1)
    else:
        end_idx = n

    if end_idx <= 0:
        st.warning(f"{title}: 指定された表示時間が短すぎます")
        return

    pts = pts[:end_idx]
    n = pts.shape[0]

    # ユーザ指定: 原点 (0,0,0) を中心に固定表示（2m キューブ）
    x = pts[:, 0].tolist()
    y = pts[:, 1].tolist()
    z = pts[:, 2].tolist()

    # grip がある場合は表示時間でクリップして使用
    grip_pts = None
    if grip_pos is not None:
        try:
            grip_pts = np.asarray(list(grip_pos), dtype=float)
            if grip_pts.ndim == 2 and grip_pts.shape[0] >= 1:
                grip_pts = grip_pts[:end_idx]
        except Exception:
            grip_pts = None

    # 時間に沿ったカラーマップ（開始: 青 -> 終了: 黄/赤）を付与し、開始/終了を目立たせる
    color_vals = np.linspace(0.0, 1.0, n)

    fig = go.Figure()
    fig.add_trace(
        go.Scatter3d(
            x=x,
            y=y,
            z=z,
            mode="lines",
            name="head",
            line={"width": 6, "color": color_vals, "colorscale": "Viridis", "cmin": 0, "cmax": 1},
        )
    )

    # 開始点 / 終了点を明示
    fig.add_trace(
        go.Scatter3d(
            x=[x[0]], y=[y[0]], z=[z[0]], mode="markers", name="start",
            marker={"size": 6, "color": "green", "symbol": "circle"},
        )
    )
    fig.add_trace(
        go.Scatter3d(
            x=[x[-1]], y=[y[-1]], z=[z[-1]], mode="markers", name="end",
            marker={"size": 6, "color": "red", "symbol": "x"},
        )
    )

    # grip 軌跡がある場合は別色で描画（時間カラーマップは head と同様）
    if grip_pts is not None:
        try:
            gx = grip_pts[:, 0].tolist()
            gy = grip_pts[:, 1].tolist()
            gz = grip_pts[:, 2].tolist()
            fig.add_trace(
                go.Scatter3d(
                    x=gx,
                    y=gy,
                    z=gz,
                    mode="lines",
                    name="grip",
                    line={"width": 3, "color": color_vals, "colorscale": "Cividis", "cmin": 0, "cmax": 1},
                )
            )
        except Exception:
            pass

    # 固定レンジ: ±1.0m の表示（1m x 1m x 1m -> -1.0..1.0）
    # 自動フィット: head 軌跡のバウンディングボックスに基づいてレンジとカメラを決定
    try:
        pts_arr = pts if (isinstance(pts, np.ndarray) and pts.size) else np.array([[0.0, 0.0, 0.0]])
        min_xyz = pts_arr.min(axis=0)
        max_xyz = pts_arr.max(axis=0)
        # パディングと最小表示サイズ
        BOARD_LX = 0.16
        BOARD_LY = 0.115
        half_diag = math.sqrt((BOARD_LX / 2.0) ** 2 + (BOARD_LY / 2.0) ** 2)
        span = max_xyz - min_xyz
        pad = max(half_diag, 0.02, 0.1 * float(span.max()))
        min_xyz = min_xyz - pad
        max_xyz = max_xyz + pad
        span_vec = max_xyz - min_xyz
        max_span = float(max(span_vec.max(), 0.6))

        cx = float((min_xyz[0] + max_xyz[0]) / 2.0)
        cy = float((min_xyz[1] + max_xyz[1]) / 2.0)
        cz = float((min_xyz[2] + max_xyz[2]) / 2.0)

        xr = [float(min_xyz[0]), float(max_xyz[0])]
        yr = [float(min_xyz[1]), float(max_xyz[1])]
        zr = [float(min_xyz[2]), float(max_xyz[2])]

        distance = max_span * 1.8 + 0.2
        auto_camera = dict(eye=dict(x=cx + distance * 0.55, y=cy - distance * 0.55, z=cz + distance * 0.35), center=dict(x=cx, y=cy, z=cz), up=dict(x=0.0, y=0.0, z=1.0))
    except Exception:
        xr = [-1.0, 1.0]
        yr = [-1.0, 1.0]
        zr = [-1.0, 1.0]
        auto_camera = dict(eye=dict(x=1.25, y=-1.25, z=0.30))

    scene = dict(
        xaxis=dict(title="X (m)", range=xr, tick0=xr[0], dtick=(xr[1]-xr[0])/4),
        yaxis=dict(title="Y (m)", range=yr, tick0=yr[0], dtick=(yr[1]-yr[0])/4),
        zaxis=dict(title="Z (m)", range=zr, tick0=zr[0], dtick=(zr[1]-zr[0])/4),
        aspectmode="cube",
    )

    # camera を自動フィットで適用
    scene["camera"] = auto_camera

    fig.update_layout(
        title=title,
        height=600,
        margin={"l": 0, "r": 0, "t": 36, "b": 0},
        scene=scene,
    )

    st.plotly_chart(fig, use_container_width=True, key=key)