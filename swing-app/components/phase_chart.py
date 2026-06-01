from __future__ import annotations

import math
from typing import Any

import numpy as np
import plotly.graph_objects as go
import streamlit as st

# ── カラーパレット（ダーク） ───────────────────────────────────────────
_BG    = "#0e1117"   # 外側背景
_PLOT  = "#161b22"   # プロットエリア
_GRID  = "#21262d"   # グリッド
_ZERO  = "#30363d"   # 0 ライン
_FG    = "#8b949e"   # 軸ラベル・目盛
_TITLE = "#c9d1d9"   # グラフタイトル

_COLORS = [
    "#79c0ff",   # 青
    "#ffa657",   # オレンジ
    "#56d364",   # 緑
    "#d2a8ff",   # 紫
    "#ff7b72",   # 赤
    "#e3b341",   # 黄
]

_PHASE_FILL = {
    "stationary": "rgba(139,148,158,0.08)",
    "address":    "rgba(121,192,255,0.10)",
    "swing":      "rgba(86,211,100,0.10)",
    "impact":     "rgba(255,123,114,0.15)",
}
_PHASE_LABEL = {
    "stationary": "静止",
    "address":    "アドレス",
    "swing":      "スイング",
    "impact":     "インパクト",
}


# ── 共通レイアウト生成 ─────────────────────────────────────────────────
def _layout(title: str, height: int, xlabel: str, ylabel: str) -> dict:
    return dict(
        title={"text": title, "font": {"size": 13, "color": _TITLE}},
        height=height,
        margin={"l": 52, "r": 20, "t": 44, "b": 36},
        paper_bgcolor=_BG,
        plot_bgcolor=_PLOT,
        font={"color": _FG, "size": 11},
        xaxis=dict(
            title={"text": xlabel, "font": {"color": _FG}},
            gridcolor=_GRID, zerolinecolor=_ZERO,
            tickfont={"color": _FG},
        ),
        yaxis=dict(
            title={"text": ylabel, "font": {"color": _FG}},
            gridcolor=_GRID, zerolinecolor=_ZERO,
            tickfont={"color": _FG},
        ),
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02,
            xanchor="right", x=1,
            font={"size": 11, "color": _FG},
            bgcolor="rgba(0,0,0,0)",
        ),
    )


# ── フェーズ区間の背景塗り + インパクト縦線 ──────────────────────────
def _add_phase(fig: go.Figure, phase: dict, hz: int, n: int, time_shift_ms: float = 0.0) -> None:
    """静止区間とスイング区間を背景色で塗り、データ末尾（インパクト）に縦線を引く。"""
    def ms(i: int) -> float:
        return i / hz * 1000.0

    stat = phase.get("stationary_idx", 0)
    imp  = phase.get("impact_idx", n - 1)   # 通常 = n-1

    # 静止区間（先頭〜静止代表点付近）
    stat_end = min(stat + 25, imp)
    if stat_end > 0:
        fig.add_vrect(
            x0=0 + time_shift_ms, x1=ms(stat_end) + time_shift_ms,
            fillcolor=_PHASE_FILL["stationary"], layer="below", line_width=0,
            annotation_text=_PHASE_LABEL["stationary"],
            annotation_position="top left",
            annotation_font={"size": 9, "color": _FG},
        )

    # スイング区間（静止終了〜インパクト）
    if imp > stat_end:
        fig.add_vrect(
            x0=ms(stat_end) + time_shift_ms, x1=ms(imp) + time_shift_ms,
            fillcolor=_PHASE_FILL["swing"], layer="below", line_width=0,
            annotation_text=_PHASE_LABEL["swing"],
            annotation_position="top left",
            annotation_font={"size": 9, "color": _FG},
        )

    # インパクト縦線（データ末尾）
    fig.add_vline(
        x=ms(imp) + time_shift_ms, line_width=1.5,
        line_dash="dash", line_color="rgba(255,123,114,0.8)",
        annotation_text="Impact",
        annotation_position="top right",
        annotation_font={"size": 9, "color": "#ff7b72"},
    )


def _add_impact_line(fig: go.Figure, phase: dict, hz: int, n: int, time_shift_ms: float = 0.0) -> None:
    """インパクト位置に赤い点線の縦線を引く（背景塗りは行わない）"""
    def ms(i: int) -> float:
        return i / hz * 1000.0

    imp = phase.get("impact_idx", n - 1)
    fig.add_vline(
        x=ms(imp) + time_shift_ms, line_width=1.5,
        line_dash="dot", line_color="rgba(255,0,0,0.9)",
    )


# ── センサ 3 軸チャート ────────────────────────────────────────────────
def render_phase_chart(
    title: str,
    data: dict[str, Any],
    keys: list[str],
    labels: list[str],
    sample_rate_hz: int,
    unit: str,
    phase: dict[str, Any] | None = None,
    height: int = 270,
    yrange: tuple[float, float] | None = None,
    mark_impact: bool = False,
    center_impact_ms: float | None = None,
    key: str | None = None,
) -> None:
    lengths = [len(data.get(k, [])) for k in keys]
    n = min(lengths) if lengths else 0
    if n == 0:
        st.warning(f"{title}: データなし")
        return

    hz = sample_rate_hz or 1
    time_ms = [i / hz * 1000.0 for i in range(n)]

    # インパクトを任意の ms に合わせるオプション
    time_shift_ms = 0.0
    if center_impact_ms is not None and phase is not None:
        imp = int(phase.get("impact_idx", n - 1))
        imp_ms = imp / hz * 1000.0
        time_shift_ms = float(center_impact_ms) - imp_ms
        time_ms = [t + time_shift_ms for t in time_ms]
        # NOTE: ここでは指定した `center_impact_ms` に合わせるため、
        # プロット開始時刻が負になっても補正を行わずそのまま表示します。
        # （負の時間軸が問題となる場合は別途パラメータでクリッピングを追加します）

    fig = go.Figure()
    for i, (series_key, label) in enumerate(zip(keys, labels)):
        fig.add_trace(go.Scatter(
            x=time_ms, y=list(data[series_key])[:n],
            mode="lines", name=label,
            line={"width": 1.5, "color": _COLORS[i % len(_COLORS)]},
        ))

    if phase is not None:
        if mark_impact:
            _add_impact_line(fig, phase, hz, n, time_shift_ms=time_shift_ms)
        else:
            _add_phase(fig, phase, hz, n, time_shift_ms=time_shift_ms)

    x_min = min(time_ms) if time_ms else 0.0
    x_max = max(time_ms) if time_ms else 0.0
    # センターシフトしていない場合はデータ総長に合わせる（例: 1920 samples → 2000 ms）
    if time_shift_ms == 0.0:
        x_max = n / hz * 1000.0

    fig.update_layout(**_layout(title, height, "時間 (ms)", unit))
    fig.update_xaxes(range=[x_min, x_max])
    if yrange is not None:
        fig.update_layout(yaxis_range=list(yrange))
    st.plotly_chart(fig, width="stretch", key=key)


# ── 加速度・ジャイロ ノルム（合成値）─────────────────────────────────
def render_norm_chart(
    raw: dict[str, Any],
    sample_rate_hz: int,
    phase: dict[str, Any] | None = None,
    key: str | None = None,
) -> None:
    ax = np.asarray(raw.get("ax_mg",  []), float)
    ay = np.asarray(raw.get("ay_mg",  []), float)
    az = np.asarray(raw.get("az_mg",  []), float)
    gx = np.asarray(raw.get("gx_dps", []), float)
    gy = np.asarray(raw.get("gy_dps", []), float)
    gz = np.asarray(raw.get("gz_dps", []), float)
    n  = min(len(ax), len(ay), len(az), len(gx), len(gy), len(gz))
    if n == 0:
        return

    a_norm = np.sqrt(ax[:n]**2 + ay[:n]**2 + az[:n]**2)
    g_norm = np.sqrt(gx[:n]**2 + gy[:n]**2 + gz[:n]**2)

    hz = sample_rate_hz or 1
    time_ms = [i / hz * 1000.0 for i in range(n)]

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=time_ms, y=a_norm.tolist(),
        mode="lines", name="加速度 ノルム (mg)",
        line={"width": 2, "color": _COLORS[0]}, yaxis="y",
    ))
    fig.add_trace(go.Scatter(
        x=time_ms, y=g_norm.tolist(),
        mode="lines", name="ジャイロ ノルム (dps)",
        line={"width": 2, "color": _COLORS[1]}, yaxis="y2",
    ))

    if phase is not None:
        _add_phase(fig, phase, hz, n)

    ly = _layout("合成ノルム — 加速度センサ / ジャイロセンサ", 260, "時間 (ms)", "加速度 (mg)")
    ly["yaxis2"] = dict(
        title={"text": "ジャイロ (dps)", "font": {"color": _COLORS[1]}},
        overlaying="y", side="right",
        gridcolor=_GRID, zerolinecolor=_ZERO,
        tickfont={"color": _COLORS[1]},
    )
    fig.update_layout(**ly)
    # 固定 Y 軸レンジをセンサ最大レンジ基準に設定（LSM6DSV 想定: ±16g, ±4000 dps）
    # 加速度ノルム最大 = sqrt(16000² × 3) ≈ 27,713 mg → 28,000 mg
    # ジャイロノルム最大 = sqrt(4000² × 3) ≈ 6,928 dps → 7,000 dps
    fig.update_layout(yaxis_range=[0, 28_000], yaxis2={"range": [0, 7_000]})
    fig.update_xaxes(range=[0, n / hz * 1000.0])
    st.plotly_chart(fig, width="stretch", key=key)


# ── 地磁気 ノルム + heading_raw ────────────────────────────────────────
def render_mag_chart(
    raw: dict[str, Any],
    sample_rate_hz: int,
    phase: dict[str, Any] | None = None,
    key: str | None = None,
) -> None:
    """mag_norm と heading_raw を2軸チャートで表示。
    データは960Hzの配列長だが地磁気は50Hz相当（~19サンプルごと更新）のため階段状になる。"""
    mx = np.asarray(raw.get("mx_ut", []), float)
    my = np.asarray(raw.get("my_ut", []), float)
    mz = np.asarray(raw.get("mz_ut", []), float)
    n = min(len(mx), len(my), len(mz))
    if n == 0:
        return

    mag_norm = np.sqrt(mx[:n] ** 2 + my[:n] ** 2 + mz[:n] ** 2)
    heading_raw = np.degrees(np.arctan2(my[:n], mx[:n]))

    hz = sample_rate_hz or 1
    time_ms = [i / hz * 1000.0 for i in range(n)]

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=time_ms, y=mag_norm.tolist(),
        mode="lines", name="mag_norm (uT)",
        line={"width": 1.5, "color": _COLORS[3]}, yaxis="y",
    ))
    fig.add_trace(go.Scatter(
        x=time_ms, y=heading_raw.tolist(),
        mode="lines", name="heading_raw (deg)",
        line={"width": 1.5, "color": _COLORS[4]}, yaxis="y2",
    ))

    if phase is not None:
        _add_phase(fig, phase, hz, n)

    ly = _layout("地磁気 — mag_norm / heading_raw (50 Hz 相当、階段状は正常)", 260, "時間 (ms)", "mag_norm (uT)")
    ly["yaxis2"] = dict(
        title={"text": "heading_raw (deg)", "font": {"color": _COLORS[4]}},
        overlaying="y", side="right",
        gridcolor=_GRID, zerolinecolor=_ZERO,
        tickfont={"color": _COLORS[4]},
        range=[-180, 180],
    )
    fig.update_layout(**ly)
    fig.update_xaxes(range=[0, n / hz * 1000.0])
    st.plotly_chart(fig, width="stretch", key=key)


# ── オイラー角 ────────────────────────────────────────────────────────
def render_euler_chart(
    euler_deg: np.ndarray,
    phase: dict[str, Any],
    sample_rate_hz: int,
    title: str = "センサ姿勢 — オイラー角",
    labels: list[str] | None = None,
    height: int = 270,
    key: str | None = None,
) -> None:
    n = len(euler_deg)
    if n == 0:
        return

    labs = labels or ["Roll", "Pitch", "Yaw"]
    hz = sample_rate_hz or 1
    time_ms = [i / hz * 1000.0 for i in range(n)]

    fig = go.Figure()
    for i, label in enumerate(labs):
        fig.add_trace(go.Scatter(
            x=time_ms, y=euler_deg[:, i].tolist(),
            mode="lines", name=label,
            line={"width": 1.5, "color": _COLORS[i]},
        ))

    _add_phase(fig, phase, hz, n)
    fig.update_layout(**_layout(title, height, "時間 (ms)", "deg"))
    fig.update_xaxes(range=[0, n / hz * 1000.0])
    st.plotly_chart(fig, width="stretch", key=key)


# ── センサ姿勢 3D アニメーション ─────────────────────────────────────
def render_sensor_animation(
    orient: dict,
    phase: dict,
    sample_rate_hz: int,
    height: int = 640,
    pos_series: np.ndarray | None = None,
    pilot_mode: bool = False,
    base_key: str | None = None,
    center_origin: bool = True,
    max_time_ms: int | None = 1000,
    auto_fit_camera: bool = True,
    min_view_size: float = 0.6,
    use_sphere: bool = False,
    show_axes: bool = True,
    sphere_radius: float = 0.075,
    axis_length: float = 0.08,
    axis_style: str = "line",
    zoom_ratio: float = 1.0,
    main_marker_mode: bool = False,
    main_fixed_half_range_m: float = 0.8,
    main_show_trail: bool = True,
    show_inset_board: bool = False,
    inset_position: str = "right_top",
    inset_size_ratio: float = 0.28,
    inset_half_range_m: float = 0.44,
    return_figure: bool = False,
) -> go.Figure | None:
    """
    センサを平べったい円柱（コイン状）として可視化する 3D アニメーション。

    表示要素
    --------
    - 緑の円:     Z+ 上面（センサの「上」方向 — アドレス時は重力反対）
    - 灰の円:     Z- 底面
    - 側面線:     グレーの縦線
    - 赤いライン: 上面 X+ 方向（センサの「前」方向）
    - 緑の軌跡:   上面中心が描いた全軌跡
    - 床グリッド: 水平基準
    - 鉛直点線:   世界 Z 軸（真の「上」方向）
    - タイトル:   各フレームで Euler 角をリアルタイム表示
    - スライダー + Play/Pause ボタン付き
    """
    R_series: np.ndarray = orient["R_series"]         # (n, 3, 3)
    eu_delta: np.ndarray = orient["euler_delta_deg"]  # (n, 3)
    orig_n   = len(R_series)
    hz  = sample_rate_hz or 1

    # ズーム倍率（>1で拡大、<1で縮小）
    try:
        zoom_ratio = float(zoom_ratio)
    except Exception:
        zoom_ratio = 1.0
    zoom_ratio = max(0.2, zoom_ratio)

    if base_key is None:
        _bk = "anim"
    else:
        _bk = str(base_key).replace(" ", "_")

    # 先頭から max_time_ms までにクリップ（デフォルト 1000ms）
    if max_time_ms is not None:
        max_idx = min(orig_n - 1, int(hz * (max_time_ms / 1000.0)))
    else:
        max_idx = orig_n - 1
    # 有効サンプル数
    n = max_idx + 1

    # フェーズのインデックスはクリップ後の範囲にクランプする
    stat = min(phase.get("stationary_idx", 0), max_idx)
    imp = min(phase.get("impact_idx", orig_n - 1), max_idx)

    # Plotly 3D は 1 秒あたり 100 フレーム前後だと実時間再生に追従しにくい。
    # 実時間 1.0 倍は約 24fps 相当に間引いて、描画負荷を先に抑える。
    T_real_ms = (n / hz) * 1000.0
    target_visual_fps = 24.0
    target_frame_count = max(12, int(math.ceil((T_real_ms / 1000.0) * target_visual_fps)))
    step = max(1, int(math.ceil(n / float(target_frame_count))))
    idxs = list(range(0, n, step))
    if idxs[-1] != n - 1:
        idxs.append(n - 1)
    init_idx = idxs[0] if isinstance(idxs, (list, tuple)) and len(idxs) > 0 else 0

    # 再生速度設定: 実時間再生か手動(ms)かを選べるようにする
    base_frame_dur = max(1, int(round(T_real_ms / max(1, len(idxs)))))
    min_realtime_frame_ms = 17
    if pilot_mode:
        # パイロット用の固定設定: 実時間再生、倍率=1、初期視点はトップにセットして表示領域を確保
        use_real_time = True
        speed_mul = 1.0
        frame_duration_ms = max(min_realtime_frame_ms, int(round(base_frame_dur / float(speed_mul))))
        use_default_camera = True
    else:
        # Ensure stable widget keys when the animation is rendered multiple times
        with st.expander("再生設定", expanded=False):
            st.caption(f"実時間 1.0x は約 {len(idxs)} フレーム（約 {target_visual_fps:.0f} fps 相当）に自動調整します。")
            use_real_time = st.checkbox("実時間再生 (データ長に合わせる)", value=True, key=f"{_bk}_use_real_time")
            if use_real_time:
                speed_mul = st.slider("実時間倍率", 0.25, 4.0, 1.0, step=0.25, key=f"{_bk}_speed_mul")
                frame_duration_ms = max(min_realtime_frame_ms, int(round(base_frame_dur / float(speed_mul))))
                st.caption("高倍率ではブラウザ描画の都合で実効速度が頭打ちになる場合があります。")
            else:
                frame_duration_ms = int(st.slider("フレーム表示時間 (ms)", 5, 1000, base_frame_dur, step=5, key=f"{_bk}_frame_ms"))
            # 初期視点を固定するかどうか（False にするとユーザが視点を変えたまま再生できる）
            use_default_camera = st.checkbox("初期視点をトップに固定", value=False, key=f"{_bk}_use_default_camera")

    # ── 円柱パラメータ（センサ座標系）──────────────────────────────────────
    RCYL  = 0.55          # 半径
    HCYL  = 0.09          # 半高さ（扁平）
    N_CIR = 40            # 円の分割数
    TH    = np.linspace(0, 2 * math.pi, N_CIR, endpoint=False)
    COS_T = np.cos(TH)
    SIN_T = np.sin(TH)

    # 閉じた円の点列（センサ座標）
    def _circle_s(z_s: float) -> np.ndarray:
        pts = np.column_stack([RCYL * COS_T, RCYL * SIN_T, np.full(N_CIR, z_s)])
        return np.vstack([pts, pts[0]])   # 閉じる

    TOP_S = _circle_s(+HCYL)   # (N_CIR+1, 3)
    BOT_S = _circle_s(-HCYL)

    # 回転適用
    def _rot(R: np.ndarray, pts: np.ndarray) -> np.ndarray:
        return (R @ pts.T).T

    # 円トレース（上面 / 底面）
    def _circle_trace(R: np.ndarray, pts_s: np.ndarray, color: str, width: int,
                      name: str = "", showlegend: bool = False, tvec: np.ndarray | None = None) -> go.Scatter3d:
        wc = _rot(R, pts_s)
        if tvec is not None:
            wc = wc + tvec.reshape(1, 3)
        return go.Scatter3d(
            x=wc[:, 0].tolist(), y=wc[:, 1].tolist(), z=wc[:, 2].tolist(),
            mode="lines", line=dict(color=color, width=width),
            name=name, showlegend=showlegend, hoverinfo="skip",
        )

    # 側面の縦線
    def _side_trace(R: np.ndarray, tvec: np.ndarray | None = None) -> go.Scatter3d:
        N_SIDE = 14
        xs, ys, zs = [], [], []
        for i in range(N_SIDE):
            t = i / N_SIDE * 2 * math.pi
            cx, cy = RCYL * math.cos(t), RCYL * math.sin(t)
            pt = R @ np.array([cx, cy, +HCYL])
            pb = R @ np.array([cx, cy, -HCYL])
            if tvec is not None:
                pt = pt + tvec
                pb = pb + tvec
            xs += [float(pt[0]), float(pb[0]), None]
            ys += [float(pt[1]), float(pb[1]), None]
            zs += [float(pt[2]), float(pb[2]), None]
        return go.Scatter3d(x=xs, y=ys, z=zs, mode="lines",
                            line=dict(color="#3d444d", width=2),
                            showlegend=False, hoverinfo="skip")

    # 上面の「前方ライン」（中心 → X+ 端）
    def _front_trace(R: np.ndarray, tvec: np.ndarray | None = None) -> go.Scatter3d:
        p0 = R @ np.array([0.0,  0.0, HCYL + 0.01])
        p1 = R @ np.array([RCYL, 0.0, HCYL + 0.01])
        if tvec is not None:
            p0 = p0 + tvec
            p1 = p1 + tvec
        return go.Scatter3d(
            x=[float(p0[0]), float(p1[0])],
            y=[float(p0[1]), float(p1[1])],
            z=[float(p0[2]), float(p1[2])],
            mode="lines+markers",
            line=dict(color="#ff7b72", width=4),
            marker=dict(size=[3, 8], color="#ff7b72"),
            name="前方向 (X+)", showlegend=False, hoverinfo="skip",
        )

    # ラベル（上面と前面に追従）
    def _label_trace(R: np.ndarray, tvec: np.ndarray | None = None) -> go.Scatter3d:
        top   = R @ np.array([0.0,        0.0, HCYL + 0.28])
        front = R @ np.array([RCYL + 0.2, 0.0, 0.0])
        if tvec is not None:
            top = top + tvec
            front = front + tvec
        return go.Scatter3d(
            x=[float(top[0]), float(front[0])],
            y=[float(top[1]), float(front[1])],
            z=[float(top[2]), float(front[2])],
            mode="text",
            text=["↑ 上(Z+)", "→ 前(X+)"],
            textfont=dict(size=12, color=["#56d364", "#ff7b72"]),
            showlegend=False, hoverinfo="skip",
        )

    # NOTE: Sphere visualization removed — use board mesh representation only.

    def _make_axes_traces(origin: np.ndarray, Rmat: np.ndarray, axis_len: float = 0.08, style: str = "line") -> list:
        # X=赤, Y=青, Z=緑 の色分け（既存の色と合わせる）
        vx = origin + (Rmat @ np.array([axis_len, 0.0, 0.0]))
        vy = origin + (Rmat @ np.array([0.0, axis_len, 0.0]))
        vz = origin + (Rmat @ np.array([0.0, 0.0, axis_len]))
        ax_x = go.Scatter3d(x=[origin[0], float(vx[0])], y=[origin[1], float(vx[1])], z=[origin[2], float(vx[2])],
                            mode="lines+markers", marker=dict(size=[3, 6], color="#ff7b72"),
                            line=dict(color="#ff7b72", width=4), name="X+", showlegend=False, hoverinfo="skip")
        ax_y = go.Scatter3d(x=[origin[0], float(vy[0])], y=[origin[1], float(vy[1])], z=[origin[2], float(vy[2])],
                            mode="lines+markers", marker=dict(size=[3, 6], color="#79c0ff"),
                            line=dict(color="#79c0ff", width=4), name="Y+", showlegend=False, hoverinfo="skip")
        ax_z = go.Scatter3d(x=[origin[0], float(vz[0])], y=[origin[1], float(vz[1])], z=[origin[2], float(vz[2])],
                            mode="lines+markers", marker=dict(size=[3, 6], color="#56d364"),
                            line=dict(color="#56d364", width=4), name="Z+", showlegend=False, hoverinfo="skip")
        lab_x = go.Scatter3d(x=[float(vx[0])], y=[float(vx[1])], z=[float(vx[2])], mode="text", text=["X+"],
                             textfont=dict(size=12, color="#ff7b72"), showlegend=False, hoverinfo="skip")
        lab_y = go.Scatter3d(x=[float(vy[0])], y=[float(vy[1])], z=[float(vy[2])], mode="text", text=["Y+"],
                             textfont=dict(size=12, color="#79c0ff"), showlegend=False, hoverinfo="skip")
        lab_z = go.Scatter3d(x=[float(vz[0])], y=[float(vz[1])], z=[float(vz[2])], mode="text", text=["Z+"],
                             textfont=dict(size=12, color="#56d364"), showlegend=False, hoverinfo="skip")

        traces = [ax_x, ax_y, ax_z, lab_x, lab_y, lab_z]

        # Cone arrows at axis tips when requested: place them slightly beyond axis_len
        try:
            if style and style.lower() == "cone":
                vec_x = (Rmat @ np.array([axis_len, 0.0, 0.0]))
                vec_y = (Rmat @ np.array([0.0, axis_len, 0.0]))
                vec_z = (Rmat @ np.array([0.0, 0.0, axis_len]))

                mult = 1.1
                end_x = origin + vec_x * mult
                end_y = origin + vec_y * mult
                end_z = origin + vec_z * mult

                # update labels to the extended end points
                lab_x = go.Scatter3d(x=[float(end_x[0])], y=[float(end_x[1])], z=[float(end_x[2])], mode="text", text=["X+"],
                                     textfont=dict(size=12, color="#ff7b72"), showlegend=False, hoverinfo="skip")
                lab_y = go.Scatter3d(x=[float(end_y[0])], y=[float(end_y[1])], z=[float(end_y[2])], mode="text", text=["Y+"],
                                     textfont=dict(size=12, color="#79c0ff"), showlegend=False, hoverinfo="skip")
                lab_z = go.Scatter3d(x=[float(end_z[0])], y=[float(end_z[1])], z=[float(end_z[2])], mode="text", text=["Z+"],
                                     textfont=dict(size=12, color="#56d364"), showlegend=False, hoverinfo="skip")

                # replace label traces in traces list
                traces[-3:] = [lab_x, lab_y, lab_z]

                # cone tail slightly before the end, direction small but visible
                tail_x = origin + vec_x * (mult * 0.9)
                tail_y = origin + vec_y * (mult * 0.9)
                tail_z = origin + vec_z * (mult * 0.9)
                dir_x = vec_x * (0.2 * mult)
                dir_y = vec_y * (0.2 * mult)
                dir_z = vec_z * (0.2 * mult)
                cref = max(0.001, axis_len * 0.28 * mult)

                cone_x = go.Cone(x=[float(tail_x[0])], y=[float(tail_x[1])], z=[float(tail_x[2])],
                                 u=[float(dir_x[0])], v=[float(dir_x[1])], w=[float(dir_x[2])],
                                 colorscale=[[0, "#ff7b72"], [1, "#ff7b72"]],
                                 showscale=False, sizemode="absolute", sizeref=cref, anchor="tail", hoverinfo="skip")
                cone_y = go.Cone(x=[float(tail_y[0])], y=[float(tail_y[1])], z=[float(tail_y[2])],
                                 u=[float(dir_y[0])], v=[float(dir_y[1])], w=[float(dir_y[2])],
                                 colorscale=[[0, "#79c0ff"], [1, "#79c0ff"]],
                                 showscale=False, sizemode="absolute", sizeref=cref, anchor="tail", hoverinfo="skip")
                cone_z = go.Cone(x=[float(tail_z[0])], y=[float(tail_z[1])], z=[float(tail_z[2])],
                                 u=[float(dir_z[0])], v=[float(dir_z[1])], w=[float(dir_z[2])],
                                 colorscale=[[0, "#56d364"], [1, "#56d364"]],
                                 showscale=False, sizemode="absolute", sizeref=cref, anchor="tail", hoverinfo="skip")
                traces += [cone_x, cone_y, cone_z]
        except Exception:
            pass

        return traces

    def _frame_data(R: np.ndarray, tvec: np.ndarray, use_sphere: bool = False, show_axes: bool = True, sphere_radius: float = 0.075, axis_length: float = 0.08, axis_style: str = "line", board_style: str = "mesh") -> list:
        # ボード長方形の寸法（長辺=X, 短辺=Y, 法線=Z）
        BOARD_LX = 0.16
        BOARD_LY = 0.115

        def _board_traces(Rmat: np.ndarray, t: np.ndarray, board_style: str = "mesh") -> list:
            # 厚みのない平面ボードを描く
            lx = BOARD_LX / 2.0
            ly = BOARD_LY / 2.0
            corners = np.array([
                [ lx,  ly, 0.0],
                [ lx, -ly, 0.0],
                [-lx, -ly, 0.0],
                [-lx,  ly, 0.0],
            ], dtype=float)
            wc = (Rmat @ corners.T).T + t.reshape(1, 3)

            # 平面は二つの三角形で表現する
            i = [0, 0]
            j = [1, 2]
            k = [2, 3]

            traces: list = []
            if board_style == "mesh":
                # 照明を均一にして視点による全体の明暗変化を抑える
                traces.append(
                    go.Mesh3d(
                        x=wc[:, 0].tolist(), y=wc[:, 1].tolist(), z=wc[:, 2].tolist(),
                        i=i, j=j, k=k,
                        color="#c9d1d9", opacity=1.0, flatshading=True,
                        lighting=dict(ambient=0.8, diffuse=0.2, specular=0.0),
                        name="Board", showscale=False, hoverinfo="skip",
                    )
                )

            # 外周線（軽量モードではこれを主表現として使う）
            edges = [(0,1),(1,2),(2,3),(3,0)]
            xs, ys, zs = [], [], []
            for a,b in edges:
                xs += [float(wc[a,0]), float(wc[b,0]), None]
                ys += [float(wc[a,1]), float(wc[b,1]), None]
                zs += [float(wc[a,2]), float(wc[b,2]), None]
            edge_line = go.Scatter3d(x=xs, y=ys, z=zs, mode="lines",
                                     line=dict(color="#c9d1d9" if board_style != "mesh" else "#0f1113", width=3 if board_style != "mesh" else 4), showlegend=False, hoverinfo="skip")
            traces.append(edge_line)

            if board_style != "mesh":
                top_center = t
                front_tip = t + (Rmat @ np.array([BOARD_LX * 0.45, 0.0, 0.0]))
                traces.append(
                    go.Scatter3d(
                        x=[float(top_center[0]), float(front_tip[0])],
                        y=[float(top_center[1]), float(front_tip[1])],
                        z=[float(top_center[2]), float(front_tip[2])],
                        mode="lines",
                        line=dict(color="#ff7b72", width=4),
                        showlegend=False,
                        hoverinfo="skip",
                    )
                )

            # ボード中心（ワールド座標）
            center = t

            # 軸ベクトル（ローカル -> ワールド）: 長辺方向 X, 短辺 Y, 法線 Z
            # 軸長はボードサイズに対して適度に短めに設定
            axis_len = max(BOARD_LX, BOARD_LY) * 0.5
            vx = t + (Rmat @ np.array([axis_len, 0.0, 0.0]))
            vy = t + (Rmat @ np.array([0.0, axis_len, 0.0]))
            vz = t + (Rmat @ np.array([0.0, 0.0, axis_len]))

            # 軸ラインとラベル（目立ちすぎない程度に縮小）
            ax_x = go.Scatter3d(x=[center[0], float(vx[0])], y=[center[1], float(vx[1])], z=[center[2], float(vx[2])],
                                mode="lines+markers", marker=dict(size=[3, 8], color="#ff7b72"),
                                line=dict(color="#ff7b72", width=4), name="X+", showlegend=False, hoverinfo="skip")
            ax_y = go.Scatter3d(x=[center[0], float(vy[0])], y=[center[1], float(vy[1])], z=[center[2], float(vy[2])],
                                mode="lines+markers", marker=dict(size=[3, 8], color="#79c0ff"),
                                line=dict(color="#79c0ff", width=4), name="Y+", showlegend=False, hoverinfo="skip")
            ax_z = go.Scatter3d(x=[center[0], float(vz[0])], y=[center[1], float(vz[1])], z=[center[2], float(vz[2])],
                                mode="lines+markers", marker=dict(size=[3, 8], color="#56d364"),
                                line=dict(color="#56d364", width=4), name="Z+", showlegend=False, hoverinfo="skip")

            # 軸ラベル（テキスト） — 少し小さめで控えめに表示
            lab_x = go.Scatter3d(x=[float(vx[0])], y=[float(vx[1])], z=[float(vx[2])], mode="text", text=["X+"],
                                 textfont=dict(size=12, color="#ff7b72"), showlegend=False, hoverinfo="skip")
            lab_y = go.Scatter3d(x=[float(vy[0])], y=[float(vy[1])], z=[float(vy[2])], mode="text", text=["Y+"],
                                 textfont=dict(size=12, color="#79c0ff"), showlegend=False, hoverinfo="skip")
            lab_z = go.Scatter3d(x=[float(vz[0])], y=[float(vz[1])], z=[float(vz[2])], mode="text", text=["Z+"],
                                 textfont=dict(size=12, color="#56d364"), showlegend=False, hoverinfo="skip")

            return traces + [ax_x, ax_y, ax_z, lab_x, lab_y, lab_z]

        # メッシュ（ボード）表現を標準とする。軸表示は axis_style に従って差し替える。
        base = _board_traces(R, tvec, board_style=board_style)
        base_trace_count = 2 if board_style == "mesh" else 2
        traces = base[:base_trace_count]
        if show_axes:
            if axis_style and axis_style.lower() == "cone":
                traces += _make_axes_traces(tvec, R, axis_len=axis_length, style=axis_style)
            else:
                traces += base[base_trace_count:]
        return traces

    # ── 上面中心の全軌跡（静的）──────────────────────────────────────────
    trail_step = max(1, n // 300)

    # pos_series が与えられていればそれを並進成分として利用する（形状補正）
    if pos_series is None:
        pos_arr = np.zeros((n, 3), dtype=float)
    else:
        pos_arr = np.asarray(pos_series, dtype=float)
        # 形状調整: (3,) -> (n,3), (3,n) -> (n,3), (k,3) を (n,3) に合わせる
        if pos_arr.ndim == 1 and pos_arr.size == 3:
            pos_arr = np.tile(pos_arr.reshape(1, 3), (n, 1))
        elif pos_arr.ndim == 2:
            if pos_arr.shape[0] == n and pos_arr.shape[1] == 3:
                pass
            elif pos_arr.shape[1] == n and pos_arr.shape[0] == 3:
                pos_arr = pos_arr.T
            else:
                # 長さが一致しない場合は切り詰め/パディングで n に合わせる
                try:
                    if pos_arr.shape[0] > n:
                        pos_arr = pos_arr[:n]
                    elif pos_arr.shape[0] < n:
                        last = pos_arr[-1].reshape(1, 3)
                        pad = np.tile(last, (n - pos_arr.shape[0], 1))
                        pos_arr = np.vstack([pos_arr, pad])
                    else:
                        pos_arr = np.reshape(pos_arr, (n, 3))
                except Exception:
                    pos_arr = np.zeros((n, 3), dtype=float)
        else:
            pos_arr = np.zeros((n, 3), dtype=float)

    # 既存の描画方法を維持: 明示的に要求 (`center_origin=True`) でなければ
    # 初期位置を引き算してセンタリングしない（オリジナルの挙動を保持）
    if center_origin:
        try:
            if pos_arr.ndim == 1 and pos_arr.size == 3:
                origin = pos_arr
            elif pos_arr.ndim == 2 and pos_arr.shape[0] >= 1:
                # Use the first displayed frame as the strict origin
                origin = pos_arr[init_idx].copy()
            else:
                origin = None
            if origin is not None:
                pos_arr = pos_arr - origin
        except Exception:
            pos_arr = np.zeros((n, 3), dtype=float)

    # ── 新モード: メイン=球体マーカー, ミニ=センサ姿勢のみ ─────────────────
    if main_marker_mode:
        def _with_scene(traces: list, scene_name: str) -> list:
            for tr in traces:
                try:
                    tr.update(scene=scene_name)
                except Exception:
                    pass
            return traces

        def _marker_title(idx: int) -> str:
            eu = eu_delta[min(idx, len(eu_delta) - 1)]
            if pos_arr.ndim == 2 and pos_arr.shape[0] > 0:
                p = pos_arr[min(idx, pos_arr.shape[0] - 1)]
            else:
                p = np.zeros(3)
            return (
                f"{idx / hz * 1000:.0f} ms  ｜  "
                f"Pos [{p[0]:+.3f}, {p[1]:+.3f}, {p[2]:+.3f}] m  ｜  "
                f"ΔRoll {eu[0]:+.0f}°  ΔPitch {eu[1]:+.0f}°  ΔYaw {eu[2]:+.0f}°"
            )

        def _main_marker_trace(pos: np.ndarray, is_impact: bool = False) -> go.Scatter3d:
            marker_color = "#ff7b72" if is_impact else "#56d364"
            # 非インパクト時はラベル表示を行わず、インパクト時のみ英語ラベルを出す
            if is_impact:
                return go.Scatter3d(
                    x=[float(pos[0])], y=[float(pos[1])], z=[float(pos[2])],
                    mode="markers+text",
                    marker=dict(size=10, color=marker_color, symbol="circle"),
                    text=["Impact"], textposition="top center",
                    textfont=dict(size=11, color=marker_color),
                    showlegend=False, hoverinfo="skip",
                )
            else:
                return go.Scatter3d(
                    x=[float(pos[0])], y=[float(pos[1])], z=[float(pos[2])],
                    mode="markers",
                    marker=dict(size=10, color=marker_color, symbol="circle"),
                    showlegend=False, hoverinfo="skip",
                )

        def _inset_board_traces(Rmat: np.ndarray) -> list:
            return _frame_data(
                Rmat,
                np.zeros(3, dtype=float),
                use_sphere=False,
                show_axes=show_axes,
                sphere_radius=sphere_radius,
                axis_length=axis_length,
                axis_style=axis_style,
                board_style="wireframe",
            )

        # ユーザ要件: 左側メイン（球体）は固定でややズーム（±1.2 m）
        main_half = 1.2

        try:
            inset_half = float(inset_half_range_m)
        except Exception:
            inset_half = 0.44
        inset_half = max(0.08, inset_half)

        if pos_arr.ndim == 2 and pos_arr.shape[0] > 0:
            trail_pts_main = pos_arr[::trail_step]
            p0 = pos_arr[min(idxs[0], pos_arr.shape[0] - 1)]
        else:
            trail_pts_main = np.zeros((0, 3), dtype=float)
            p0 = np.zeros(3, dtype=float)

        main_static: list = []
        if main_show_trail and trail_pts_main.shape[0] >= 2:
            main_static.append(
                go.Scatter3d(
                    x=trail_pts_main[:, 0].tolist(),
                    y=trail_pts_main[:, 1].tolist(),
                    z=trail_pts_main[:, 2].tolist(),
                    mode="lines",
                    line=dict(color="rgba(121,192,255,0.9)", width=4, dash="dot"),
                    showlegend=False,
                    hoverinfo="skip",
                )
            )

        main_static += [
            go.Scatter3d(
                x=[-main_half, main_half], y=[0.0, 0.0], z=[0.0, 0.0],
                mode="lines", line=dict(color="rgba(255,123,114,0.35)", width=2),
                showlegend=False, hoverinfo="skip",
            ),
            go.Scatter3d(
                x=[0.0, 0.0], y=[-main_half, main_half], z=[0.0, 0.0],
                mode="lines", line=dict(color="rgba(121,192,255,0.35)", width=2),
                showlegend=False, hoverinfo="skip",
            ),
            go.Scatter3d(
                x=[0.0, 0.0], y=[0.0, 0.0], z=[-main_half, main_half],
                mode="lines", line=dict(color="rgba(86,211,100,0.35)", width=2),
                showlegend=False, hoverinfo="skip",
            ),
        ]

        init_is_impact = int(idxs[0]) >= int(imp)
        main_init = _with_scene(main_static + [_main_marker_trace(p0, is_impact=init_is_impact)], "scene")
        inset_init: list = []
        if show_inset_board:
            inset_init = _with_scene(_inset_board_traces(R_series[idxs[0]]), "scene2")

        frames = []
        for idx in idxs:
            if pos_arr.ndim == 2 and idx < pos_arr.shape[0]:
                p = pos_arr[idx]
            else:
                p = np.zeros(3, dtype=float)
            is_impact_frame = int(idx) >= int(imp)
            frame_data = _with_scene(main_static + [_main_marker_trace(p, is_impact=is_impact_frame)], "scene")
            if show_inset_board:
                frame_data += _with_scene(_inset_board_traces(R_series[idx]), "scene2")
            frames.append(go.Frame(data=frame_data, name=str(int(idx))))

        buttons = [
            dict(
                label="Play",
                method="animate",
                args=[None, {"frame": {"duration": frame_duration_ms, "redraw": True}, "fromcurrent": True, "transition": {"duration": 0}}],
            ),
            dict(
                label="Pause",
                method="animate",
                args=[[None], {"frame": {"duration": 0, "redraw": True}, "mode": "immediate", "transition": {"duration": 0}}],
            ),
        ]

        steps = []
        for idx in idxs:
            idx_num = int(idx)
            label = f"{idx_num / hz * 1000:.0f}ms"
            steps.append(
                {
                    "method": "animate",
                    "args": [[str(int(idx))], {"mode": "immediate", "frame": {"duration": 0, "redraw": True}, "transition": {"duration": 0}}],
                    "label": label,
                }
            )

        sliders = [{
            "active": 0,
            "pad": {"b": 10, "t": 40},
            "len": 0.85,
            "x": 0.5,
            "xanchor": "center",
            "y": -0.06,
            "yanchor": "top",
            "bgcolor": "#21262d",
            "bordercolor": "#30363d",
            "font": {"color": _FG, "size": 9},
            "steps": steps,
        }]

        # 左右2分割レイアウト（左:球体位置 / 右:ボード姿勢）
        if show_inset_board:
            # インセット幅をパラメータに従って決定（小さめに表示）
            gap = 0.02
            try:
                inset_w = float(inset_size_ratio)
            except Exception:
                inset_w = 0.28
            inset_w = max(0.10, min(0.48, inset_w))
            inset_x1 = 0.99
            inset_x0 = inset_x1 - inset_w
            main_domain_x = [0.01, max(0.02, inset_x0 - gap)]
            inset_y0 = 0.0
            inset_y1 = 1.0
        else:
            main_domain_x = [0.01, 0.99]
            inset_x0 = inset_x1 = inset_y0 = inset_y1 = 0.0

        # 左グラフの見た目サイズを固定スケール値（±main_half）に合わせ、カメラ距離を調整
        main_cam_dist = max(0.6, main_half * 1.1)
        # 視点をやや下側から見るように z を下げる
        main_camera = dict(
            eye={"x": main_cam_dist * 0.65, "y": -main_cam_dist * 0.85, "z": main_cam_dist * 0.10},
            center={"x": 0.0, "y": 0.0, "z": 0.0},
            up={"x": 0.0, "y": 0.0, "z": 1.0},
        )
        inset_camera = dict(
            eye={"x": 0.28, "y": -0.32, "z": 0.24},
            center={"x": 0.0, "y": 0.0, "z": 0.0},
            up={"x": 0.0, "y": 0.0, "z": 1.0},
        )

        ly: dict[str, Any] = dict(
            uirevision="marker_scene_v1",
            height=height,
            paper_bgcolor=_BG,
            font={"color": _FG},
            title=dict(text=_marker_title(idxs[0]), font={"size": 12, "color": _TITLE}),
            scene=dict(
                domain={"x": main_domain_x, "y": [0.0, 1.0]},
                bgcolor="#0d1117",
                uirevision="marker_scene_v1",
                dragmode="turntable",
                xaxis=dict(title="X", range=[-main_half, main_half], dtick=0.5,
                           showbackground=True, backgroundcolor="#0d1117", gridcolor=_GRID,
                           zerolinecolor=_ZERO, showticklabels=True, tickfont={"color": _FG}),
                yaxis=dict(title="Y", range=[-main_half, main_half], dtick=0.5,
                           showbackground=True, backgroundcolor="#0d1117", gridcolor=_GRID,
                           zerolinecolor=_ZERO, showticklabels=True, tickfont={"color": _FG}),
                zaxis=dict(title="Z", range=[-main_half, main_half], dtick=0.5,
                           showbackground=True, backgroundcolor="#0d1117", gridcolor=_GRID,
                           zerolinecolor=_ZERO, showticklabels=True, tickfont={"color": _FG}),
                aspectmode="cube",
                camera=main_camera,
            ),
            updatemenus=[{
                "buttons": buttons,
                "direction": "left",
                "pad": {"r": 10, "t": 10},
                "showactive": False,
                "type": "buttons",
                "x": 0.5,
                "xanchor": "center",
                "y": 1.06,
                "yanchor": "top",
                "bgcolor": "#21262d",
                "bordercolor": "#30363d",
                "font": {"color": _FG, "size": 11},
            }],
            sliders=sliders,
            margin=dict(l=0, r=0, t=45, b=0),
        )

        if show_inset_board:
            ly["scene2"] = dict(
                domain={"x": [inset_x0, inset_x1], "y": [inset_y0, inset_y1]},
                bgcolor="rgba(13,17,23,0.98)",
                dragmode="turntable",
                xaxis=dict(range=[-inset_half, inset_half], showbackground=False,
                           showgrid=False, zeroline=False, showticklabels=False,
                           title=dict(text="X", font={"size": 10, "color": "#ff7b72"})),
                yaxis=dict(range=[-inset_half, inset_half], showbackground=False,
                           showgrid=False, zeroline=False, showticklabels=False,
                           title=dict(text="Y", font={"size": 10, "color": "#79c0ff"})),
                zaxis=dict(range=[-inset_half, inset_half], showbackground=False,
                           showgrid=False, zeroline=False, showticklabels=False,
                           title=dict(text="Z", font={"size": 10, "color": "#56d364"})),
                aspectmode="cube",
                camera=inset_camera,
            )
            # 注釈位置をドメインに合わせて中央に配置し、英語表記で表示
            left_annot_x = main_domain_x[0] + (main_domain_x[1] - main_domain_x[0]) * 0.5
            right_annot_x = inset_x0 + (inset_x1 - inset_x0) * 0.5
            ly["annotations"] = [
                dict(
                    x=left_annot_x,
                    y=1.0,
                    xref="paper",
                    yref="paper",
                    text=f"Position (sphere) ±{main_half:.1f}m",
                    showarrow=False,
                    font={"size": 10, "color": _FG},
                    bgcolor="rgba(14,17,23,0.6)",
                    bordercolor="#30363d",
                    borderwidth=1,
                ),
                dict(
                    x=right_annot_x,
                    y=1.0,
                    xref="paper",
                    yref="paper",
                    text="Pose (sensor)",
                    showarrow=False,
                    font={"size": 10, "color": _FG},
                    bgcolor="rgba(14,17,23,0.6)",
                    bordercolor="#30363d",
                    borderwidth=1,
                )
            ]

        fig = go.Figure(
            data=main_init + inset_init,
            frames=frames,
            layout=go.Layout(**ly),
        )

        plotly_config = {
            "scrollZoom": False,
            "doubleClick": False,
            "displaylogo": False,
            "modeBarButtonsToRemove": [
                "zoom3d",
                "pan3d",
                "resetCameraDefault3d",
                "resetCameraLastSave3d",
            ],
        }
        if return_figure:
            return fig
        st.plotly_chart(fig, width="stretch", config=plotly_config, key=f"{_bk}_sensor_anim_sphere")
        return None

    # ボード中心（ワールド座標）を用いて軌跡を描く
    def _board_center_world(i: int) -> np.ndarray:
        return pos_arr[i]

    trail_pts = np.array([_board_center_world(i) for i in range(0, n, trail_step)])
    tc_stat   = _board_center_world(min(stat, n - 1))
    tc_imp    = _board_center_world(min(imp,  n - 1))

    # ── 補助参照（ボード中心の軌跡 + 鉛直・水平マーカー）────────────────────
    # 表示高さを ±1.0m に拡張
    FLOOR_Z = -1.0
    # 垂直参照ライン／ラベル（中心をスタート地点に合わせる）
    ref_z_top = 1.0
    ref_z_bottom = -1.0
    try:
        center_x = float(pos_arr[init_idx, 0]) if pos_arr.shape[0] > init_idx else 0.0
        center_y = float(pos_arr[init_idx, 1]) if pos_arr.shape[0] > init_idx else 0.0
        center_z = float(pos_arr[init_idx, 2]) if pos_arr.shape[0] > init_idx else 0.0
    except Exception:
        center_x = 0.0
        center_y = 0.0
        center_z = 0.0

    vert_line = go.Scatter3d(
        x=[center_x, center_x], y=[center_y, center_y], z=[ref_z_bottom, ref_z_top],
        mode="lines", line=dict(color="rgba(139,148,158,0.45)", width=2, dash="dot"),
        showlegend=False, hoverinfo="skip",
    )
    vert_label = go.Scatter3d(
        x=[center_x], y=[center_y], z=[ref_z_top], mode="markers+text",
        marker=dict(size=8, color="#56d364"), text=["Z+"], textposition="top center",
        textfont=dict(size=12, color="#56d364"), showlegend=False, hoverinfo="skip",
    )
    # 水平参照: 円周上の方向を示すための半径線と先端矢印を表示する
    arrow_len = 0.16
    cone_sizeref = max(0.01, arrow_len * 0.6)
    # 半径線・矢印は horizon_circle の定義後に作成します（H_RAD を使用するため）

    # 水平基準の丸は表示しない（ユーザ要望）
    H_RAD = 1.2
    H_N = 180
    TH_H = np.linspace(0.0, 2.0 * math.pi, H_N)
    # hx/hy/hz_line を生成するが描画には追加しない
    hx = (center_x + H_RAD * np.cos(TH_H)).tolist()
    hy = (center_y + H_RAD * np.sin(TH_H)).tolist()
    hz_line = [center_z] * len(hx)

    # 半径線（X+, Y+）を表示する（単純な線）。先端に小さなマーカーとラベルを添える。
    x_radial = go.Scatter3d(
        x=[center_x, center_x + H_RAD], y=[center_y, center_y], z=[center_z, center_z],
        mode="lines", line=dict(color="rgba(139,148,158,0.35)", width=3),
        showlegend=False, hoverinfo="skip",
    )
    y_radial = go.Scatter3d(
        x=[center_x, center_x], y=[center_y, center_y + H_RAD], z=[center_z, center_z],
        mode="lines", line=dict(color="rgba(139,148,158,0.35)", width=3),
        showlegend=False, hoverinfo="skip",
    )
    # 先端マーカーとラベル（X+/Y+）
    x_tip = go.Scatter3d(x=[center_x + H_RAD], y=[center_y], z=[center_z], mode="markers+text",
                         marker=dict(size=4, color="rgba(139,148,158,0.9)"),
                         text=["X+"], textposition="top center", textfont=dict(size=12, color="#ff7b72"),
                         showlegend=False, hoverinfo="skip")
    y_tip = go.Scatter3d(x=[center_x], y=[center_y + H_RAD], z=[center_z], mode="markers+text",
                         marker=dict(size=4, color="rgba(139,148,158,0.9)"),
                         text=["Y+"], textposition="top center", textfont=dict(size=12, color="#79c0ff"),
                         showlegend=False, hoverinfo="skip")

    static_traces = [
        go.Scatter3d(                                    # ボード中心の軌跡
            x=trail_pts[:, 0].tolist(), y=trail_pts[:, 1].tolist(), z=trail_pts[:, 2].tolist(),
            mode="lines", line=dict(color="rgba(86,211,100,0.9)", width=3, dash="dot"),
            name="ボード中心の軌跡", showlegend=False, hoverinfo="skip",
        ),
        vert_line,
        # 垂直矢印は頂点近くに小さな Cone を置く
        go.Cone(x=[center_x], y=[center_y], z=[ref_z_top - 0.06], u=[0.0], v=[0.0], w=[0.12],
            colorscale=[[0, "#56d364"], [1, "#56d364"]], showscale=False,
            sizemode="absolute", sizeref=0.06, anchor="tail", hoverinfo="skip"),
        x_radial,
        y_radial,
        x_tip,
        y_tip,
    ]
    n_static = len(static_traces)
    anim_idx = list(range(n_static, n_static + 5))

    # ── 初期アニメーショントレース ────────────────────────────────────────
    R0 = R_series[idxs[0]]
    # 初期フレームには初期並進を適用
    t0 = pos_arr[idxs[0]] if len(pos_arr) > 0 else np.zeros(3)
    # 初期フレームのトレースはフレームで更新されるデータと同じ構成にする
    # （redraw=False の場合、フレームの data の長さと順序が一致している必要がある）
    anim_init = _frame_data(R0, t0, use_sphere=use_sphere, show_axes=show_axes, sphere_radius=sphere_radius, axis_length=axis_length, axis_style=axis_style)

    # ── フレーム生成 ─────────────────────────────────────────────────────
    def _euler_title(idx: int) -> str:
        eu = eu_delta[min(idx, len(eu_delta) - 1)]
        return (f"{idx / hz * 1000:.0f} ms  ｜  "
                f"ΔRoll {eu[0]:+.0f}°  ΔPitch {eu[1]:+.0f}°  ΔYaw {eu[2]:+.0f}°")

    # フレーム生成（カメラは固定、ボードのみを更新する）
    # カメラをややズーム（原点を上方から少し近づけて見る）
    # カメラをやや引いて高い位置から見るが、初期表示は少しズームアップする
    # (ユーザ要求: 初期画面をアップに)。y の絶対値を小さくして近づける。
    # 初期表示はややズームアップ（ユーザ要望）: カメラをスタート位置に向け、少し近づける
    # カメラを少し下方向（より水平寄り）にして、初期表示を近めにする
    # y の絶対値を小さくし、z を少し下げることで視線を下方向に調整
    # カメラをアニメーション中心の X に合わせることで
    # 画面上で X 軸が水平（鉛直軸と直交）に見えるようにする
    # ユーザ提示のスクリーンショットに合わせ、カメラを少し近づけ水平寄りに調整
    cam_dist = max(0.10, 0.45 / zoom_ratio)
    # デフォルトカメラ: 少し下側寄りに（z の倍率を小さくする）
    camera0 = dict(
        eye={"x": center_x, "y": center_y - cam_dist, "z": center_z + cam_dist * 0.25},
        center={"x": center_x, "y": center_y, "z": center_z},
        up={"x": 0.0, "y": 0.0, "z": 1.0},
    )
    # 自動フィット: pos_arr のバウンディングボックスに基づいて scene の range と camera を計算
    try:
        pts = pos_arr if (isinstance(pos_arr, np.ndarray) and pos_arr.size) else np.array([[0.0, 0.0, 0.0]])
        if pts.ndim == 2 and pts.shape[0] > 0:
            min_xyz = pts.min(axis=0)
            max_xyz = pts.max(axis=0)
        else:
            min_xyz = np.array([-0.5, -0.5, -0.5])
            max_xyz = np.array([0.5, 0.5, 0.5])

        # ボードサイズを考慮したパディング（簡易値）
        BOARD_LX = 0.16
        BOARD_LY = 0.115
        half_diag = math.sqrt((BOARD_LX / 2.0) ** 2 + (BOARD_LY / 2.0) ** 2)
        span = max_xyz - min_xyz
        pad = max(half_diag, 0.02, 0.1 * float(span.max()))

        # 各軸について原点対称にするため、abs(min)/abs(max) の大きい方を取り、パディングを加える
        half_abs = np.maximum(np.abs(min_xyz), np.abs(max_xyz)) + pad
        half_span = float(max(half_abs.max(), min_view_size / 2.0))
        half_span = max(0.05, half_span / zoom_ratio)

        cx = 0.0
        cy = 0.0
        cz = 0.0

        xr = [-half_span, half_span]
        yr = [-half_span, half_span]
        zr = [-half_span, half_span]

        distance = half_span * 2.0 * 1.8 + 0.2
        # 自動フィット時のカメラも下側寄りに調整（z 値を低く）
        auto_camera = dict(
            eye={"x": cx + distance * 0.55, "y": cy - distance * 0.55, "z": cz + distance * 0.15},
            center={"x": cx, "y": cy, "z": cz},
            up={"x": 0.0, "y": 0.0, "z": 1.0},
        )
    except Exception:
        base_half = max(0.10, 1.0 / zoom_ratio)
        xr = [-base_half, base_half]; yr = [-base_half, base_half]; zr = [-base_half, base_half]
        auto_camera = camera0 if use_default_camera else None
    # フレームは図形データのみ更新し、camera はフレームで上書きしない
    frames = []
    for idx in idxs:
        Rmat = R_series[idx]
        tvec = pos_arr[idx] if idx < pos_arr.shape[0] else np.zeros(3)
        frames.append(
            go.Frame(
                data=static_traces + _frame_data(Rmat, tvec, use_sphere=use_sphere, show_axes=show_axes, sphere_radius=sphere_radius, axis_length=axis_length, axis_style=axis_style),
                name=str(int(idx)),
            )
        )

    # ── スライダー ────────────────────────────────────────────────────────
    # アニメーション用の Play / Pause ボタン
    buttons = [
        dict(
            label="Play",
            method="animate",
            # 実時間基準のフレーム間隔を適用
            args=[None, {"frame": {"duration": frame_duration_ms, "redraw": True}, "fromcurrent": True, "transition": {"duration": 0}}],
        ),
        dict(
            label="Pause",
            method="animate",
            args=[[None], {"frame": {"duration": 0, "redraw": True}, "mode": "immediate", "transition": {"duration": 0}}],
        ),
    ]

    # スライダーステップ（各フレームのラベルを ms で表示）
    steps = []
    for idx in idxs:
        try:
            idx_num = int(idx)
        except Exception:
            try:
                idx_num = int(float(idx))
            except Exception:
                idx_num = 0
        label = f"{idx_num / hz * 1000:.0f}ms"
        steps.append({
            "method": "animate",
            "args": [[str(int(idx))], {"mode": "immediate", "frame": {"duration": 0, "redraw": True}, "transition": {"duration": 0}}],
            "label": label,
        })

    sliders = [{
        "active": 0,
        "pad": {"b": 10, "t": 40},
        "len": 0.85, "x": 0.5, "xanchor": "center", "y": -0.06, "yanchor": "top",
        "bgcolor": "#21262d", "bordercolor": "#30363d",
        "font": {"color": _FG, "size": 9},
        "steps": steps,
    }]

    # camera0 は固定済み（上方から原点を見る設定）

    fig = go.Figure(
        data=static_traces + anim_init,
        frames=frames,
        layout=go.Layout(
            # uirevision を固定することで、ユーザが操作したカメラ位置を
            # アニメーション更新時に維持させる（Play 中に視点変更可能）
            uirevision="scene_v1",
            height=height,
            paper_bgcolor=_BG,
            font={"color": _FG},
            title=dict(
                text=_euler_title(idxs[0]),
                font={"size": 12, "color": _TITLE},
            ),
            scene=dict(
                bgcolor="#0d1117",
                uirevision="scene_v1",
                dragmode="turntable",
                xaxis=dict(range=xr, tick0=xr[0], dtick=(xr[1]-xr[0])/4, showbackground=False,
                           showgrid=False, zeroline=False, showticklabels=False,
                           title=dict(text="", font={"size": 11, "color": _FG}), tickfont={"color": _FG, "size": 10}),
                yaxis=dict(range=yr, tick0=yr[0], dtick=(yr[1]-yr[0])/4, showbackground=False,
                           showgrid=False, zeroline=False, showticklabels=False,
                           title=dict(text="", font={"size": 11, "color": _FG}), tickfont={"color": _FG, "size": 10}),
                zaxis=dict(range=zr, tick0=zr[0], dtick=(zr[1]-zr[0])/4, showbackground=False,
                           showgrid=False, zeroline=False, showticklabels=False,
                           title=dict(text="", font={"size": 11, "color": _FG}), tickfont={"color": _FG, "size": 10}),
                aspectratio=dict(x=1, y=1, z=1.0),
                # camera の選択: auto_fit_camera が True なら auto_camera を優先
                **(({"camera": auto_camera} if auto_fit_camera and auto_camera is not None else ({"camera": camera0} if use_default_camera else {}))),
            ),
            updatemenus=[{
                "buttons": buttons,
                "direction": "left",
                "pad": {"r": 10, "t": 10},
                "showactive": False, "type": "buttons",
                "x": 0.5, "xanchor": "center",
                "y": 1.06,   "yanchor": "top",
                "bgcolor": "#21262d", "bordercolor": "#30363d",
                "font": {"color": _FG, "size": 11},
            }],
            sliders=sliders,
            legend=dict(
                x=0.01, y=0.99,
                bgcolor="rgba(14,17,23,0.75)",
                bordercolor="#30363d", borderwidth=1,
                font={"color": _FG, "size": 11},
            ),
            margin=dict(l=0, r=0, t=45, b=0),
        ),
    )

    plotly_config = {
        "scrollZoom": False,
        "doubleClick": False,
        "displaylogo": False,
        "modeBarButtonsToRemove": [
            "zoom3d",
            "pan3d",
            "resetCameraDefault3d",
            "resetCameraLastSave3d",
        ],
    }
    if return_figure:
        return fig
    st.plotly_chart(fig, width="stretch", config=plotly_config, key=f"{_bk}_sensor_anim_board")
    return None


# ── グリップ 3D 軌跡 ──────────────────────────────────────────────────
def render_3d_trajectory(
    Xg: np.ndarray,
    phase: dict[str, Any],
    sample_rate_hz: int,
) -> None:
    n    = len(Xg)
    hz   = sample_rate_hz or 1
    stat = phase.get("stationary_idx", 0)
    imp  = phase.get("impact_idx", n - 1)

    # 原点: 取得開始付近（最初の最大50サンプルの平均）でセンタリング
    origin = Xg[0:min(50, n)].mean(axis=0) if n > 0 else np.zeros(3)
    Xc = Xg - origin

    # 描画範囲: データ先頭 (0) からインパクトまで（インクルーシブ）
    s = 0
    e = min(n, imp + 1)
    seg = Xc[s:e]
    ni = min(max(0, imp - s), len(seg) - 1)

    fig = go.Figure()

    # タイムグラデーション軌跡
    fig.add_trace(go.Scatter3d(
        x=seg[:, 0].tolist(), y=seg[:, 1].tolist(), z=seg[:, 2].tolist(),
        mode="lines",
        name="グリップ軌跡",
        line=dict(color=list(range(len(seg))), colorscale="Turbo", width=5),
    ))

    # キーポイント
    if 0 <= ni < len(seg):
        fig.add_trace(go.Scatter3d(
            x=[seg[ni, 0]], y=[seg[ni, 1]], z=[seg[ni, 2]],
            mode="markers+text",
            marker=dict(size=7, color="#ff7b72"),
            text=["Impact"], textposition="top center",
            textfont={"size": 10, "color": "#ff7b72"},
            showlegend=False,
        ))

    stat_rel = stat - s
    if 0 <= stat_rel < len(seg):
        fig.add_trace(go.Scatter3d(
            x=[seg[stat_rel, 0]], y=[seg[stat_rel, 1]], z=[seg[stat_rel, 2]],
            mode="markers+text",
            marker=dict(size=7, color="#79c0ff"),
            text=["Address"], textposition="top center",
            textfont={"size": 10, "color": "#79c0ff"},
            showlegend=False,
        ))

    fig.update_layout(
        title={"text": "グリップ 3D 軌跡  (青→赤 = 時系列)", "font": {"size": 13, "color": _TITLE}},
        height=460,
        margin={"l": 0, "r": 0, "t": 48, "b": 0},
        paper_bgcolor=_BG,
        scene=dict(
            bgcolor=_PLOT,
            xaxis=dict(range=[-1.0, 1.0], tick0=-1.0, dtick=0.2, title="X (m)", gridcolor=_GRID, color=_FG, showbackground=True, backgroundcolor=_PLOT, showticklabels=True, tickfont={"color": _FG}),
            yaxis=dict(range=[-1.0, 1.0], tick0=-1.0, dtick=0.2, title="Y (m)", gridcolor=_GRID, color=_FG, showbackground=True, backgroundcolor=_PLOT, showticklabels=True, tickfont={"color": _FG}),
            zaxis=dict(range=[-1.0, 1.0], tick0=-1.0, dtick=0.2, title="Z (m)", gridcolor=_GRID, color=_FG, showbackground=True, backgroundcolor=_PLOT, showticklabels=True, tickfont={"color": _FG}),
            aspectmode="cube",
        ),
        legend=dict(font={"color": _FG}, bgcolor="rgba(0,0,0,0)"),
    )
    st.plotly_chart(fig, width="stretch")


# ── グリップ 2D 投影 ──────────────────────────────────────────────────
def render_2d_projections(
    Xg: np.ndarray,
    phase: dict[str, Any],
    sample_rate_hz: int,
) -> None:
    n    = len(Xg)
    hz   = sample_rate_hz or 1
    stat = phase.get("stationary_idx", 0)
    imp  = phase.get("impact_idx", n - 1)

    s_end  = min(stat + 50, n)
    origin = Xg[max(0, stat - 10):s_end].mean(axis=0) if s_end > 0 else np.zeros(3)
    Xc = Xg - origin

    pad = int(0.05 * hz)
    s   = max(0, stat - pad)
    e   = min(n, imp + pad)
    seg     = Xc[s:e]
    imp_rel = imp - s
    stat_rel = stat - s
    n_seg   = len(seg)

    def _proj(xi: int, yi: int, xlabel: str, ylabel: str, title: str) -> go.Figure:
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=seg[:, xi].tolist(), y=seg[:, yi].tolist(),
            mode="lines", name="グリップ",
            line={"width": 2, "color": _COLORS[0]},
        ))
        if 0 <= imp_rel < n_seg:
            fig.add_trace(go.Scatter(
                x=[seg[imp_rel, xi]], y=[seg[imp_rel, yi]],
                mode="markers", name="Impact",
                marker={"size": 10, "color": "#ff7b72", "symbol": "x"},
                showlegend=False,
            ))
        if 0 <= stat_rel < n_seg:
            fig.add_trace(go.Scatter(
                x=[seg[stat_rel, xi]], y=[seg[stat_rel, yi]],
                mode="markers", name="Address",
                marker={"size": 9, "color": "#79c0ff"},
                showlegend=False,
            ))
        ly = _layout(title, 260, xlabel, ylabel)
        ly["yaxis"]["scaleanchor"] = "x"
        ly["yaxis"]["scaleratio"]  = 1
        fig.update_layout(**ly)
        return fig

    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(_proj(0, 1, "X (m)", "Y (m)", "XY 投影"), width="stretch")
    with c2:
        st.plotly_chart(_proj(0, 2, "X (m)", "Z (m)", "XZ 投影"), width="stretch")
