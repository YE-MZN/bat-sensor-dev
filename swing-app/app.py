from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

import traceback
from analysis.mag_quality import compute_mag_quality
from analysis.phase_detection import detect_swing_phase
from analysis.preprocess import preprocess_dataset
from components.phase_chart import (
    render_mag_chart,
    render_norm_chart,
    render_phase_chart,
)
from components.charts import render_3d_trajectory
from components.phase_chart import render_sensor_animation
from analysis.velocity import compute_sensor_velocity
from analysis.hpf_velocity import compute_hpf_velocity
from services.exporter import ExportError, get_export_dir, save_animation_gif
from services.local_bridge import get_local_bridge
from services.storage import DATA_DIR, list_saved_datasets, load_dataset, save_dataset

# ── 起動ガード ────────────────────────────────────────────────────────
def _ensure_streamlit_runtime() -> None:
    if get_script_run_ctx() is None:
        print("This app must be started with: python -m streamlit run app.py")
        raise SystemExit(0)

_ensure_streamlit_runtime()
PAGE_ICON_PATH = Path(__file__).resolve().parent / "assets" / "icons" / "baseball_bat.png"
st.set_page_config(
    page_title="Premo Analyzer",
    layout="wide",
    page_icon=str(PAGE_ICON_PATH) if PAGE_ICON_PATH.exists() else "⚾",
)

# ── ナビゲーション定数 ────────────────────────────────────────────────
_NAV_PAGES    = ["⚡ Live", "📂 Review"]
_NAV_SECTIONS = ["📊 サマリ", "📈 センサ波形", "🏃 速度", "🔄 3D 姿勢", "🌊 HPF 速度"]

# ── セッション初期化 ──────────────────────────────────────────────────
def _ensure_state() -> None:
    st.session_state.setdefault("live_dataset", None)
    st.session_state.setdefault("last_live_swing_id", "")
    st.session_state.setdefault("last_live_swing_seq", "")
    st.session_state.setdefault("displayed_live_swing_seq", "")
    st.session_state.setdefault("pending_analysis", False)
    st.session_state.setdefault("live_status", "waiting")
    st.session_state.setdefault("last_received_at", "")
    st.session_state.setdefault("cached_analysis", None)
    st.session_state.setdefault("debug_host_rx_seq", 1)
    st.session_state.setdefault("selected_device_address", "")
    st.session_state.setdefault("scanned_devices", [])
    st.session_state.setdefault("scan_timeout_sec", 5)
    st.session_state.setdefault("premo_only", True)
    st.session_state.setdefault("bat_length_m", 0.84)
    st.session_state.setdefault("nav_page",    _NAV_PAGES[0])
    st.session_state.setdefault("nav_section", _NAV_SECTIONS[0])

_ensure_state()


def _live_event_seq(dataset: dict[str, Any] | None) -> str:
    if not dataset:
        return ""
    meta = dataset.get("meta", {}) or {}
    seq = meta.get("host_rx_seq")
    if seq is not None and seq != "":
        return f"seq:{seq}"
    received_at = meta.get("received_at", "")
    if received_at:
        return f"ts:{received_at}"
    dataset_id = meta.get("dataset_id", "")
    if dataset_id:
        return f"id:{dataset_id}"
    return ""

# ── 解析パイプライン ──────────────────────────────────────────────────
def _run_pipeline(dataset: dict[str, Any]) -> tuple[dict, dict[str, Any], dict[str, Any]] | None:
    raw  = dataset.get("raw", {})
    meta = dataset.get("meta", {})
    hz   = int(meta.get("hz_nominal", 960) or 960)

    preprocess_info = preprocess_dataset(raw, sample_rate_hz=hz)
    processed_raw = preprocess_info["raw"]
    quality = preprocess_info["quality"]

    phase = detect_swing_phase(processed_raw, hz)
    if not phase["ok"]:
        st.error(f"フェーズ検出失敗: {phase['error']}")
        return None

    return phase, processed_raw, quality

# ── 速度計算（base_key 単位でキャッシュ） ──────────────────────────
def _get_vel_info(processed_raw: dict, phase: dict, hz: int, base_key: str) -> dict | None:
    cache_key = f"_vel_{base_key}"
    if cache_key not in st.session_state:
        try:
            st.session_state[cache_key] = compute_sensor_velocity(
                processed_raw, phase, hz, impact_window=5
            )
        except Exception:
            st.session_state[cache_key] = None
    return st.session_state[cache_key]

# ── メタ情報バー（全セクション共通） ─────────────────────────────────
def _render_meta_bar(meta: dict, hz: int, phase: dict, n_samples: int) -> None:
    _n_display = n_samples or phase["n"]
    _dur_ms    = (_n_display / hz) * 1000
    _impact_ms = (phase["impact_idx"] / hz) * 1000
    _post_ms   = _dur_ms - _impact_ms
    mc = st.columns(5)
    mc[0].caption(f"**{meta.get('dataset_id', '-')}**")
    mc[1].caption(meta.get("received_at", "-"))
    mc[2].caption(f"{_n_display} samples  @  {hz} Hz")
    mc[3].caption(f"データ長: {_dur_ms:.0f} ms")
    mc[4].caption(f"インパクト: {_impact_ms:.0f} ms  (+{_post_ms:.0f} ms)")

    if meta.get("description"):
        st.info(meta["description"].replace("\n", "  \n"), icon="📋")

# ══════════════════════════════════════════════════════════════════════
# セクション描画関数
# ══════════════════════════════════════════════════════════════════════

def _render_section_summary(
    phase: dict,
    processed_raw: dict,
    signal_quality: dict,
    meta: dict,
    hz: int,
    base_key: str,
) -> None:
    """📊 サマリ: 速度メトリクス + 信号品質 + 診断情報"""
    deglitch_counts = signal_quality.get("deglitch_counts", {})
    near_counts = signal_quality.get("near_full_scale_counts", {})
    st.caption(
        "signal conditioning: "
        f"accel_source={signal_quality.get('accel_source', '-')}  |  "
        f"deglitch accel={sum(int(deglitch_counts.get(k, 0)) for k in ('ax_mg', 'ay_mg', 'az_mg'))}  "
        f"gyro={sum(int(deglitch_counts.get(k, 0)) for k in ('gx_dps', 'gy_dps', 'gz_dps'))}  |  "
        f"near full scale accel={sum(int(near_counts.get(k, 0)) for k in ('ax_mg', 'ay_mg', 'az_mg'))}"
    )

    vel_info = _get_vel_info(processed_raw, phase, hz, base_key)
    if vel_info is None:
        st.error("速度算出に失敗しました。")
        return

    speed             = vel_info["speed"]
    impact_speed      = vel_info["impact_speed"]
    impact_speed_mean = vel_info["impact_speed_mean"]
    peak_kmh          = float(speed.max()) * 3.6

    orient = vel_info.get("orient", {})
    stationary_metrics    = phase.get("stationary_metrics", {})
    init_window           = orient.get("init_window", {})
    gyro_bias_dps         = orient.get("gyro_bias_dps", [0.0, 0.0, 0.0])
    stationary_confidence = float(orient.get("stationary_confidence", phase.get("stationary_confidence", 0.0)))
    stationary_reason     = orient.get("stationary_reason", phase.get("stationary_reason", "unknown"))
    stationary_ok         = bool(orient.get("stationary_ok", phase.get("stationary_ok", False)))

    if (not stationary_ok) or stationary_confidence < 0.6:
        st.warning("初期姿勢の静止信頼度が低めです。速度と姿勢の結果が不安定になる可能性があります。")

    st.subheader("センサ速度")
    c1, c2, c3 = st.columns(3)
    c1.metric("インパクト",       f"{impact_speed:.3f} m/s",      f"{impact_speed * 3.6:.2f} km/h")
    c2.metric("直前平均 (5 smp)", f"{impact_speed_mean:.3f} m/s", f"{impact_speed_mean * 3.6:.2f} km/h")
    c3.metric("ピーク",           f"{float(speed.max()):.3f} m/s", f"{peak_kmh:.2f} km/h")

    x_tip_speed             = vel_info.get("x_tip_speed")
    x_tip_impact_speed      = float(vel_info.get("x_tip_impact_speed", 0.0))
    x_tip_impact_speed_mean = float(vel_info.get("x_tip_impact_speed_mean", 0.0))
    x_tip_peak_speed        = float(x_tip_speed.max()) if x_tip_speed is not None else 0.0

    st.subheader("x 先端速度（剛体モデル）")
    c4, c5, c6 = st.columns(3)
    c4.metric("インパクト",       f"{x_tip_impact_speed:.3f} m/s",      f"{x_tip_impact_speed * 3.6:.2f} km/h")
    c5.metric("直前平均 (5 smp)", f"{x_tip_impact_speed_mean:.3f} m/s", f"{x_tip_impact_speed_mean * 3.6:.2f} km/h")
    c6.metric("ピーク",           f"{x_tip_peak_speed:.3f} m/s",        f"{x_tip_peak_speed * 3.6:.2f} km/h")

    if peak_kmh > 500:
        st.warning(f"算出したピーク速度が大きすぎます: {peak_kmh:.1f} km/h。単位やセンサデータを確認してください。")

    st.subheader("初期姿勢品質")
    _conf_pct = f"{stationary_confidence * 100:.0f} %"
    _conf_delta = "OK" if stationary_ok else "NG"
    _reason_ja = {
        "high_confidence":   "高信頼 (静止窓明確)",
        "medium_confidence": "中信頼 (静止窓あり)",
        "low_confidence":    "低信頼 (静止窓弱)",
        "forced":            "強制使用 (静止窓なし)",
        "no_data":           "データなし",
    }.get(stationary_reason, stationary_reason)
    ci1, ci2, ci3 = st.columns(3)
    ci1.metric("信頼度", _conf_pct, _conf_delta)
    ci2.metric("静止窓", f"{init_window.get('samples', '-')} smp",
               f"{init_window.get('start', '-')}–{init_window.get('end', '-')}")
    ci3.metric("判定理由", _reason_ja)

    # ── 地磁気品質 ──
    mag_q = compute_mag_quality(processed_raw)
    _mq = mag_q["mag_quality"]
    _mq_color = {"good": "🟢", "medium": "🟡", "bad": "🔴"}.get(_mq, "⚪")
    st.subheader("地磁気品質")
    mq1, mq2, mq3 = st.columns(3)
    mq1.metric("判定", f"{_mq_color} {_mq}")
    mq2.metric("更新回数", f"{mag_q['stats']['n_updates']}")
    mq3.metric("norm平均", f"{mag_q['stats']['mag_norm_mean']:.1f} uT")
    _checks = mag_q["checks"]
    st.caption(
        f"fixed={_checks['fixed']}  |  update_rate_ok={_checks['update_rate_ok']}  |  "
        f"range_ok={_checks['range_ok']}  |  norm_stable={_checks['norm_stable']}  |  "
        f"continuity_ok={_checks['continuity_ok']}  |  "
        f"heading_jump_max={mag_q['stats']['heading_jump_max_deg']:.1f}°  |  "
        f"avg_step={mag_q['stats']['avg_step_len']:.1f}"
    )

    with st.expander("診断情報", expanded=False):
        if vel_info.get("auto_rescaled"):
            st.info(f"注: 加速度データを自動で µg → mg にスケールしました (factor={vel_info.get('rescale_factor')})")
        st.caption(
            f"processed max_mg: {vel_info.get('max_mg', 0):.1f} mg  |  "
            f"near_full_scale_count: {sum(int(near_counts.get(k, 0)) for k in ('ax_mg', 'ay_mg', 'az_mg'))}"
        )
        st.caption(
            "stationary: "
            f"idx={phase.get('stationary_idx', '-')} "
            f"window={stationary_metrics.get('window_start', '-')}-{stationary_metrics.get('window_end', '-')}  |  "
            f"gyro_rms={stationary_metrics.get('gyro_rms', 0.0):.3f} dps  |  "
            f"dir_stability={stationary_metrics.get('accel_dir_stability', 0.0):.5f}  |  "
            f"norm_cv={stationary_metrics.get('accel_norm_cv', 0.0):.5f}"
        )
        st.caption(
            "init pose: "
            f"ok={stationary_ok}  |  confidence={stationary_confidence:.3f}  |  reason={stationary_reason}  |  "
            f"window={init_window.get('start', '-')}-{init_window.get('end', '-')} ({init_window.get('samples', '-')})  |  "
            f"gyro_bias=({float(gyro_bias_dps[0]):.3f}, {float(gyro_bias_dps[1]):.3f}, {float(gyro_bias_dps[2]):.3f}) dps  |  "
            f"gravity_used={vel_info.get('g_norm', 0.0):.3f} m/s²"
        )
        board_assumption = vel_info.get("board_assumption", {})
        st.caption(
            "board assumption: "
            f"rectangle {board_assumption.get('x_m', 0.0) * 100:.1f} cm x {board_assumption.get('y_m', 0.0) * 100:.1f} cm  |  "
            "sensor at center  |  x tip = [+8.0 cm, 0, 0] local"
        )

    with st.expander("メタデータ JSON", expanded=False):
        import json as _json
        st.code(_json.dumps(meta, ensure_ascii=False, indent=2), language="json")


def _render_section_waveforms(
    phase: dict,
    processed_raw: dict,
    hz: int,
    base_key: str,
) -> None:
    """📈 センサ波形: 加速度 / ジャイロ / ノルム / 磁気"""
    col_a, col_g = st.columns(2)
    with col_a:
        phase_plot = dict(phase)
        phase_plot["impact_idx"] = phase["impact_idx"]
        render_phase_chart(
            "加速度センサ (LSM6DSV, 処理後): ax / ay / az", processed_raw,
            ["ax_mg", "ay_mg", "az_mg"], ["ax", "ay", "az"],
            hz, "mg",
            yrange=(-16_000, 16_000),
            phase=phase_plot, mark_impact=True, center_impact_ms=None,
            key=f"{base_key}_phase_accel",
        )
    with col_g:
        phase_plot = dict(phase)
        phase_plot["impact_idx"] = phase["impact_idx"]
        render_phase_chart(
            "ジャイロセンサ (LSM6DSV, 処理後): gx / gy / gz", processed_raw,
            ["gx_dps", "gy_dps", "gz_dps"], ["gx", "gy", "gz"],
            hz, "dps",
            yrange=(-4_000, 4_000),
            phase=phase_plot, mark_impact=True, center_impact_ms=None,
            key=f"{base_key}_phase_gyro",
        )

    render_norm_chart(processed_raw, hz, key=f"{base_key}_norm")

    if all(k in processed_raw for k in ["mx_ut", "my_ut", "mz_ut"]):
        render_phase_chart(
            "磁気センサ (MMC5983): mx / my / mz", processed_raw,
            ["mx_ut", "my_ut", "mz_ut"], ["mx", "my", "mz"],
            hz, "uT",
            phase=phase, mark_impact=True,
            key=f"{base_key}_mag",
        )
        render_mag_chart(processed_raw, hz, phase=phase, key=f"{base_key}_mag_norm")


def _render_section_velocity(
    phase: dict,
    processed_raw: dict,
    hz: int,
    base_key: str,
) -> None:
    """🏃 速度: 速度時系列チャート"""
    st.caption("速度推定: センサ本体速度 / Rodrigues 基準実装 / 出力単位: m/s")

    vel_info = _get_vel_info(processed_raw, phase, hz, base_key)
    if vel_info is None:
        st.error("速度算出に失敗しました。詳細はサマリセクションを確認してください。")
        return

    v = vel_info["v"]
    phase_plot = dict(phase)
    phase_plot["impact_idx"] = phase["impact_idx"]

    render_phase_chart(
        "センサ速度 (m/s): Vx / Vy / Vz",
        {"vx": v[:, 0].tolist(), "vy": v[:, 1].tolist(), "vz": v[:, 2].tolist()},
        ["vx", "vy", "vz"], ["Vx", "Vy", "Vz"],
        hz, "m/s",
        phase=phase_plot, mark_impact=True, center_impact_ms=None,
        key=f"{base_key}_vel_ms",
    )

    x_tip_speed = vel_info.get("x_tip_speed")
    if x_tip_speed is not None:
        import numpy as _np
        _xs = _np.asarray(x_tip_speed)
        if _xs.ndim == 1:
            render_phase_chart(
                "x先端速度 (m/s)",
                {"speed": _xs.tolist()},
                ["speed"], ["x先端速度"],
                hz, "m/s",
                phase=phase_plot, mark_impact=True,
                key=f"{base_key}_xtip_ms",
            )


def _render_section_3d(
    phase: dict,
    processed_raw: dict,
    hz: int,
    base_key: str,
    meta: dict,
    enable_exports: bool,
) -> None:
    """🔄 3D 姿勢: センサ姿勢アニメーション"""
    vel_info = _get_vel_info(processed_raw, phase, hz, base_key)
    if vel_info is None:
        st.error("速度算出に失敗しました。3D表示に必要なデータがありません。")
        return

    sensor_pos  = vel_info.get("grip_position")
    orient_data = vel_info.get("orient")

    if orient_data is None:
        st.warning("姿勢データが利用できません。3D表示をスキップします。")
        return

    try:
        if sensor_pos is not None:
            try:
                import numpy as _np
                _arr = _np.asarray(sensor_pos, dtype=float)
                if _arr.ndim == 1 and _arr.size == 3:
                    _arr = _np.tile(_arr.reshape(1, 3), (max(1, int(len(orient_data.get("R_series", [])))), 1))
                if _arr.ndim == 2 and _arr.shape[1] == 3:
                    mn, mx = _arr.min(axis=0), _arr.max(axis=0)
                    st.caption(f"pos (m): min={mn.round(3).tolist()} max={mx.round(3).tolist()} range={(mx - mn).round(3).tolist()}")
                    if _arr.shape[0] >= 2:
                        path_len  = float(_np.linalg.norm(_np.diff(_arr, axis=0), axis=1).sum())
                        start_end = float(_np.linalg.norm(_arr[-1] - _arr[0]))
                        st.caption(f"distance (m): start-end={start_end:.3f} path={path_len:.3f}")
            except Exception:
                pass

        with st.expander("3D 表示設定", expanded=False):
            marker_main_ui      = st.checkbox("メイン表示を球体マーカーにする", value=True,  key=f"{base_key}_3d_marker_main")
            main_show_trail_ui  = st.checkbox("メインに軌跡ラインを表示",       value=False, key=f"{base_key}_3d_main_trail")
            show_inset_board_ui = st.checkbox("右半分にセンサ姿勢を表示",       value=True,  key=f"{base_key}_3d_inset_board")
            inset_half_range_ui = st.slider("右グラフ スケール半径 (m)", 0.08, 0.5, 0.44, 0.01, key=f"{base_key}_3d_inset_half")
            center_origin_ui    = st.checkbox("初期センタリング",               value=True,  key=f"{base_key}_3d_center_origin")
            show_axes_ui        = st.checkbox("右グラフで軸を表示",             value=True,  key=f"{base_key}_3d_show_axes")
            axis_length_ui      = st.slider("右グラフ 軸長 (m)", 0.02, 0.3, 0.12, 0.01, key=f"{base_key}_3d_axis_length")
            auto_fit_camera_ui  = st.checkbox("自動フィットカメラ",             value=True,  key=f"{base_key}_3d_autofit")
            zoom_ratio_ui       = st.slider("ズーム倍率", 0.5, 6.0, 2.0, 0.1,             key=f"{base_key}_3d_zoom_ratio")

        render_sensor_animation(
            orient_data, phase, sample_rate_hz=hz, pos_series=sensor_pos,
            pilot_mode=False, base_key=base_key,
            center_origin=center_origin_ui, auto_fit_camera=auto_fit_camera_ui,
            zoom_ratio=zoom_ratio_ui, use_sphere=False,
            show_axes=show_axes_ui, axis_length=axis_length_ui, axis_style="line",
            main_marker_mode=marker_main_ui, main_fixed_half_range_m=2.0,
            main_show_trail=main_show_trail_ui, show_inset_board=show_inset_board_ui,
            inset_position="right_top", inset_size_ratio=0.28, inset_half_range_m=inset_half_range_ui,
        )

        if enable_exports:
            dataset_id = str(meta.get("dataset_id") or base_key or "dataset")
            with st.expander("3D エクスポート", expanded=False):
                st.caption(f"保存先: {get_export_dir(dataset_id)}")
                gif_fps_ui = st.slider("GIF 再生 FPS", 8, 24, 18, 2, key=f"{base_key}_export_gif_fps")
                if st.button("GIF を保存", key=f"{base_key}_export_gif", use_container_width=True):
                    try:
                        with st.spinner("3D GIF を保存中..."):
                            export_fig = render_sensor_animation(
                                orient_data, phase, sample_rate_hz=hz, pos_series=sensor_pos,
                                pilot_mode=True, base_key=f"{base_key}_export_gif",
                                center_origin=center_origin_ui, auto_fit_camera=auto_fit_camera_ui,
                                zoom_ratio=zoom_ratio_ui, use_sphere=False,
                                show_axes=show_axes_ui, axis_length=axis_length_ui, axis_style="line",
                                main_marker_mode=marker_main_ui, main_fixed_half_range_m=2.0,
                                main_show_trail=main_show_trail_ui, show_inset_board=show_inset_board_ui,
                                inset_position="right_top", inset_size_ratio=0.28, inset_half_range_m=inset_half_range_ui,
                                return_figure=True,
                            )
                            if export_fig is None:
                                raise ExportError("3D Figure の生成に失敗しました。")
                            gif_path = save_animation_gif(export_fig, dataset_id, fps=int(gif_fps_ui))
                        st.success(f"GIF を保存しました: {gif_path}")
                    except ExportError as exc:
                        st.error(str(exc))
                    except Exception as exc:
                        st.error(f"GIF 保存に失敗しました: {exc}")

    except Exception:
        if sensor_pos is not None:
            render_3d_trajectory(
                "3D 軌跡: sensor (grip)", sensor_pos, None,
                sample_rate_hz=hz, key=f"{base_key}_fallback_3d",
            )
        else:
            st.warning("センサ位置データが利用できません。3D表示をスキップします。")


def _render_section_hpf(
    phase: dict,
    raw: dict,
    hz: int,
    base_key: str,
) -> None:
    """🌊 HPF 速度: ハイパスフィルタによる速度推定"""
    with st.expander("HPF パラメータ", expanded=True):
        hp_cutoff_hz  = st.slider("HPF カットオフ (Hz)", 1, 5, 2, key=f"{base_key}_hp_cutoff")
        hp_order      = st.selectbox("HPF order", [1, 2], index=1, key=f"{base_key}_hp_order")
        use_filtfilt  = st.checkbox("ゼロ位相フィルタ (filtfilt)", value=True, key=f"{base_key}_hp_filtfilt")
        eval_start_ms = st.number_input("評価開始 (impact前 ms)", value=60.0, min_value=0.0, step=1.0, key=f"{base_key}_eval_start_ms")
        eval_end_ms   = st.number_input("評価終了 (impact前 ms)", value=30.0, min_value=0.0, step=1.0, key=f"{base_key}_eval_end_ms")
        impact_idx_ui = st.number_input(
            "インパクト index", value=phase["impact_idx"],
            min_value=0, max_value=phase["n"] - 1, key=f"{base_key}_impact_idx",
        )
        if eval_start_ms < eval_end_ms:
            st.warning("評価開始(impact前ms)は評価終了以上にしてください。")

    try:
        hpf_res = compute_hpf_velocity(
            raw, sample_rate_hz=hz,
            hp_cutoff_hz=hp_cutoff_hz, hp_order=hp_order,
            eval_start_ms_before_impact=float(eval_start_ms),
            eval_end_ms_before_impact=float(eval_end_ms),
            impact_idx=int(impact_idx_ui),
            use_filtfilt=use_filtfilt,
        )
        v      = hpf_res["v"]
        V_peak = hpf_res["V_peak_m_s"]
        V_mean = hpf_res["V_mean_m_s"]

        if hpf_res.get("auto_rescaled"):
            st.info(f"注: 入力を自動スケール補正しました (factor={hpf_res.get('rescale_factor')})")
        eval_s, eval_e = hpf_res.get("eval_range", (0, 0))
        st.caption(
            f"raw max_mg: {hpf_res.get('raw_max_mg', 0):.1f} mg  |  "
            f"評価窓: {eval_s}-{eval_e}  |  impact_idx: {hpf_res.get('impact_idx', '-')}"
        )

        c1, c2 = st.columns(2)
        c1.metric("V_peak", f"{V_peak:.3f} m/s", f"{V_peak * 3.6:.2f} km/h")
        c2.metric("V_mean", f"{V_mean:.3f} m/s", f"{V_mean * 3.6:.2f} km/h")

        phase_plot = dict(phase)
        phase_plot["impact_idx"] = phase["impact_idx"]
        render_phase_chart(
            "HPF 速度 (m/s): Vx / Vy / Vz",
            {"vx": v[:, 0].tolist(), "vy": v[:, 1].tolist(), "vz": v[:, 2].tolist()},
            ["vx", "vy", "vz"], ["Vx", "Vy", "Vz"],
            hz, "m/s",
            phase=phase_plot, mark_impact=True, center_impact_ms=None,
            key=f"{base_key}_hpf_ms",
        )

    except Exception:
        st.error("HPF 速度算出に失敗しました。詳細ログを表示します。")
        st.code(traceback.format_exc(), language="text")


# ── 解析結果の描画（セクション振り分け） ─────────────────────────────
def _render_analysis(
    dataset: dict[str, Any],
    precomputed: tuple[dict, dict[str, Any], dict[str, Any]] | None = None,
    base_key: str | None = None,
    enable_exports: bool = False,
) -> None:
    raw  = dataset.get("raw", {})
    meta = dataset.get("meta", {})
    hz   = int(meta.get("hz_nominal", 960) or 960)
    n_samples = int(meta.get("samples", 0))

    if precomputed is None:
        with st.spinner("解析中..."):
            result = _run_pipeline(dataset)
        if result is None:
            return
        phase, processed_raw, signal_quality = result
    else:
        phase, processed_raw, signal_quality = precomputed

    if base_key is None:
        base_key = meta.get("dataset_id") or meta.get("received_at") or "live"
    base_key = str(base_key).replace(" ", "_")

    _render_meta_bar(meta, hz, phase, n_samples)
    st.divider()

    tabs = st.tabs(_NAV_SECTIONS)
    with tabs[0]:
        _render_section_summary(phase, processed_raw, signal_quality, meta, hz, base_key)
    with tabs[1]:
        _render_section_waveforms(phase, processed_raw, hz, base_key)
    with tabs[2]:
        _render_section_velocity(phase, processed_raw, hz, base_key)
    with tabs[3]:
        _render_section_3d(phase, processed_raw, hz, base_key, meta, enable_exports)
    with tabs[4]:
        _render_section_hpf(phase, raw, hz, base_key)


# ══════════════════════════════════════════════════════════════════════
# サイドバー
# ══════════════════════════════════════════════════════════════════════

def _render_sidebar() -> None:
    with st.sidebar:
        st.markdown("### ⚾ Premo")
        st.divider()

        # ── ページ選択 ────────────────────────────────────────────
        nav_page = st.radio(
            "ページ", _NAV_PAGES,
            index=_NAV_PAGES.index(st.session_state.get("nav_page", _NAV_PAGES[0])),
            label_visibility="collapsed",
            key="nav_page_radio",
        )
        st.session_state["nav_page"] = nav_page

        st.divider()

        # ── BLE コントロール ───────────────────────────────────────
        try:
            bridge = get_local_bridge()
        except Exception as exc:
            st.error("● BLE 初期化失敗")
            st.warning(str(exc))
            st.caption(f"保存先: {DATA_DIR}")
            return

        health = bridge.health()
        if health["connected"]:
            st.success(f"● 接続中  {health['address']}")
        else:
            st.error("● 未接続")
        if health["last_error"]:
            st.warning(health["last_error"])

        addr = st.session_state.get("selected_device_address", "")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("接続", disabled=health["connected"] or not addr, use_container_width=True):
                try:
                    bridge.connect(addr); st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        with c2:
            if st.button("切断", disabled=not health["connected"], use_container_width=True):
                try:
                    bridge.disconnect()
                    st.session_state["selected_device_address"] = ""
                    st.session_state["scanned_devices"] = []
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

        with st.expander("デバイス検索"):
            st.session_state["scan_timeout_sec"] = st.slider(
                "タイムアウト (s)", 1, 15, int(st.session_state["scan_timeout_sec"]), 1)
            st.session_state["premo_only"] = st.checkbox(
                "Premo のみ", value=bool(st.session_state["premo_only"]))
            if st.button("スキャン", use_container_width=True):
                with st.spinner("スキャン中..."):
                    try:
                        scanned_devices = bridge.scan_devices(
                            timeout=float(st.session_state["scan_timeout_sec"]),
                            premo_only=bool(st.session_state["premo_only"]),
                        )
                        st.session_state["scanned_devices"] = scanned_devices
                        known_addresses = {d["address"] for d in scanned_devices}
                        current_addr = st.session_state.get("selected_device_address", "")
                        if current_addr and current_addr not in known_addresses:
                            st.session_state["selected_device_address"] = ""
                    except Exception as exc:
                        st.error(str(exc))

            devices = st.session_state.get("scanned_devices", [])
            if devices:
                known_addresses = {d["address"] for d in devices}
                if addr and addr not in known_addresses:
                    st.session_state["selected_device_address"] = ""
                    addr = ""
                opts   = [""] + [d["address"] for d in devices]
                labels = {"": "デバイスを選択..."} | {
                    d["address"]: f"{d['name']}  {d['address']}" for d in devices}
                sel = st.selectbox(
                    "デバイス", opts,
                    index=opts.index(addr) if addr in opts else 0,
                    format_func=lambda v: labels[v],
                )
                if sel != addr:
                    st.session_state["selected_device_address"] = sel
                    st.rerun()
            else:
                st.caption("スキャン結果なし")

        with st.expander("受信診断"):
            c1, c2 = st.columns(2)
            c1.metric("通知パケット数", int(health.get("rx_notify_packets", 0) or 0))
            c2.metric("Bad magic",      int(health.get("rx_bad_magic", 0) or 0))
            st.caption(f"BLE ループ: {'alive' if health.get('ble_loop_alive') else 'down'}")
            st.caption(f"最終通知: {health.get('rx_last_notify_at') or '-'}")
            st.caption(f"最終スイング組み立て: {health.get('rx_last_event_at') or '-'}")

        st.caption(f"保存先: {DATA_DIR}")


# ══════════════════════════════════════════════════════════════════════
# ページコンテンツ
# ══════════════════════════════════════════════════════════════════════

def _render_page_live() -> None:
    analysis_area = st.container()

    @st.fragment(run_every=2)
    def _live_poll() -> None:
        try:
            bridge = get_local_bridge()
        except Exception as exc:
            st.session_state["bridge_health"] = {
                "connected": False, "address": None,
                "last_error": f"BLE bridge init failed: {exc}", "ble_loop_alive": False,
            }
            st.session_state["live_status"] = "waiting"
            return

        health = bridge.health()
        latest = bridge.latest_swing()
        st.session_state["bridge_health"] = health

        if latest is not None:
            latest.setdefault("meta", {})
            sid = _live_event_seq(latest)
            if sid and sid != st.session_state.get("last_live_swing_seq", ""):
                latest["meta"].setdefault("dataset_id", datetime.now().strftime("%Y%m%d_%H%M%S"))
                st.session_state["live_dataset"]        = latest
                st.session_state["last_live_swing_id"]  = latest["meta"].get("received_at", "")
                st.session_state["last_live_swing_seq"] = sid
                st.session_state["last_received_at"]    = latest["meta"].get("received_at", "")
                st.session_state["pending_analysis"]    = True
                st.session_state["live_status"]         = "received"
                try:
                    save_dataset(latest)
                except Exception:
                    pass
                st.session_state["toast_new_swing"] = True
                try:
                    bridge.clear_latest_swing()
                except Exception:
                    pass
                try:
                    st.rerun(scope="app")
                except TypeError:
                    st.rerun()
                except Exception:
                    pass

    _live_poll()

    # 開発用テスト注入
    if st.button("開発: テスト受信を注入", key="inject_test_swing"):
        try:
            bridge = get_local_bridge()
            seq = int(st.session_state.get("debug_host_rx_seq", 1))
            st.session_state["debug_host_rx_seq"] = seq + 1
            _n = 1920  # 1800ms pre + 200ms post at 960 Hz
            ev = {
                "meta": {
                    "received_at": datetime.now().isoformat(timespec="seconds"),
                    "dataset_id":  f"debug_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
                    "host_rx_seq": f"debug_{seq}",
                    "hz_nominal":  960,
                    "samples":     _n,
                    "window_ms":   2000,
                },
                "raw": {
                    "ax_mg":  [0.0]    * _n,
                    "ay_mg":  [0.0]    * _n,
                    "az_mg":  [1000.0] * _n,
                    "gx_dps": [0.0]    * _n,
                    "gy_dps": [0.0]    * _n,
                    "gz_dps": [0.0]    * _n,
                    "mx_ut":  [0.0]    * _n,
                    "my_ut":  [0.0]    * _n,
                    "mz_ut":  [0.0]    * _n,
                },
            }
            with bridge._state_lock:
                bridge._latest_swing_event = ev
            st.success("テストイベントを注入しました")
            st.rerun()
        except Exception as exc:
            st.error(f"テスト注入に失敗しました: {exc}")

    if st.session_state.pop("toast_new_swing", False):
        st.toast("新しいスイングを受信しました！")

    ds_obj        = st.session_state.get("live_dataset")
    ds            = ds_obj if isinstance(ds_obj, dict) else None
    live_seq      = st.session_state.get("last_live_swing_seq", "")
    displayed_seq = st.session_state.get("displayed_live_swing_seq", "")
    need_analysis = (ds is not None) and bool(live_seq) and (
        bool(st.session_state.get("pending_analysis", False)) or live_seq != displayed_seq
    )

    if need_analysis and ds is not None:
        st.session_state["live_status"] = "analyzing"
        cached = _run_pipeline(ds)
        st.session_state["cached_analysis"] = cached
        st.session_state["displayed_live_swing_seq"] = live_seq
        st.session_state["pending_analysis"] = False
        # 新データ受信時は vel キャッシュをクリア
        for k in list(st.session_state.keys()):
            if k.startswith("_vel_live_"):
                del st.session_state[k]
        st.session_state["live_status"] = "waiting" if cached is None else "ready"

    cached = st.session_state.get("cached_analysis")

    if ds is not None:
        with analysis_area:
            if cached is None:
                st.error("解析に失敗しました。次の受信を待っています。")
            else:
                _render_analysis(ds, precomputed=cached, base_key=f"live_{live_seq}")
                if st.session_state.get("live_status") == "ready":
                    st.session_state["live_status"] = "waiting"
    else:
        with analysis_area:
            st.info("BLE 接続後にスイングすると自動で解析が表示されます。")

    health = st.session_state.get("bridge_health", {})
    if health.get("connected"):
        status = st.session_state.get("live_status", "waiting")
        if status == "received":
            st.info(f"新しいデータを受信しました。解析を開始します...  |  接続先: {health.get('address')}")
        elif status == "analyzing":
            st.info(f"解析中...  |  接続先: {health.get('address')}")
        else:
            st.info(f"受信待機中... 2 秒自動更新  |  接続先: {health.get('address')}")
    else:
        st.warning("未接続 — サイドバーから BLE 接続してください。")


def _render_page_review() -> None:
    import json as _json

    saved = list_saved_datasets()
    if not saved:
        st.info(f"保存済みデータがありません。({DATA_DIR})")
        return

    sel = st.selectbox(
        "保存済みデータを選択",
        [str(p) for p in saved],
        format_func=lambda v: Path(v).name,
        key="review_select",
    )
    if not sel:
        return

    # ファイルが切り替わったら vel キャッシュをクリア
    prev_sel = st.session_state.get("_review_prev_sel", "")
    if sel != prev_sel:
        for k in list(st.session_state.keys()):
            if k.startswith("_vel_review_"):
                del st.session_state[k]
        st.session_state["_review_prev_sel"] = sel

    ds = load_dataset(sel)
    _render_analysis(ds, base_key=f"review_{Path(sel).stem}", enable_exports=True)

    st.divider()
    m = ds.get("meta", {})
    st.download_button(
        "JSON ダウンロード",
        data=_json.dumps(ds, ensure_ascii=False, indent=2).encode("utf-8"),
        file_name=f"{m.get('dataset_id', 'dataset')}.json",
        mime="application/json",
        use_container_width=True,
    )


# ══════════════════════════════════════════════════════════════════════
# メインエントリーポイント
# ══════════════════════════════════════════════════════════════════════

page = st.session_state.get("nav_page", _NAV_PAGES[0])

_render_sidebar()

if page == "⚡ Live":
    _render_page_live()
else:
    _render_page_review()

