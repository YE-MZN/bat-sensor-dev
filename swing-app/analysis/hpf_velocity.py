"""
High-pass filter + trapezoidal integration velocity estimator.

Implements the specification: mg -> m/s^2, per-axis HPF, trapezoidal
integration, |v| computation, and evaluation-window metrics.

Provides a scipy-based Butterworth + filtfilt path when available,
and a lightweight one-pole recursive HPF fallback when scipy is absent.
"""
from typing import Dict, Any, Optional, Tuple
import numpy as np


def _highpass_fallback(x: np.ndarray, fs: float, fc: float) -> np.ndarray:
    """Simple one-pole HPF fallback (causal, single-pole) applied per-axis.

    y[n] = alpha * ( y[n-1] + x[n] - x[n-1] )
    alpha = tau / (tau + dt), tau = 1/(2*pi*fc)
    """
    dt = 1.0 / float(fs)
    tau = 1.0 / (2.0 * np.pi * float(fc))
    alpha = tau / (tau + dt)
    y = np.zeros_like(x)
    if x.shape[0] == 0:
        return y
    # initialize y[0] = 0
    for n in range(1, x.shape[0]):
        y[n] = alpha * (y[n - 1] + x[n] - x[n - 1])
    return y


def highpass_filter(x: np.ndarray, fs: float, fc: float = 2.0, order: int = 2,
                    use_filtfilt: bool = True) -> np.ndarray:
    """High-pass filter applied along axis=0 for multi-channel `x`.

    x: (N, C) array
    returns filtered array with same shape.
    """
    try:
        from scipy.signal import butter, filtfilt, lfilter

        nyq = 0.5 * fs
        wn = float(fc) / nyq
        if wn <= 0 or wn >= 1:
            # cutoff out of range -> return input unchanged
            return x.copy()
        b, a = butter(int(order), wn, btype='highpass', analog=False)
        if use_filtfilt:
            # zero-phase
            return filtfilt(b, a, x, axis=0)
        else:
            return lfilter(b, a, x, axis=0)
    except Exception:
        # fallback one-pole HPF
        return _highpass_fallback(x, fs, fc)


def compute_hpf_velocity(raw: Dict[str, Any], sample_rate_hz: int = 960,
                         hp_cutoff_hz: float = 2.0, hp_order: int = 2,
                         eval_start_ms_before_impact: float = 60.0,
                         eval_end_ms_before_impact: float = 30.0,
                         impact_idx: Optional[int] = None,
                         use_filtfilt: bool = True,
                         auto_rescale: bool = True
                         ) -> Dict[str, Any]:
    """Compute velocity timeseries from raw accelerometer data using HPF.

    Parameters
    - raw: dict-like containing 'ax_mg','ay_mg','az_mg' (iterables)
    - sample_rate_hz: sampling frequency (default 960)
    - hp_cutoff_hz: high-pass cutoff frequency in Hz
    - hp_order: Butterworth order (if scipy available)
    - eval_start_ms_before_impact/eval_end_ms_before_impact:
      evaluation window in milliseconds before impact (inclusive)
    - impact_idx: impact index. If None, assumes impact at 1.0s from start.
    - use_filtfilt: prefer zero-phase filtering (if scipy available)

    Returns dict with keys:
    - 't','dt','v' (Nx3), 'speed' (N,), 'V_peak_m_s','V_mean_m_s', 'eval_range'
    """
    # extract accel arrays (mg)
    ax_mg = np.asarray(raw.get('ax_mg', []), dtype=float)
    ay_mg = np.asarray(raw.get('ay_mg', []), dtype=float)
    az_mg = np.asarray(raw.get('az_mg', []), dtype=float)

    if ax_mg.size == 0 or ay_mg.size == 0 or az_mg.size == 0:
        raise ValueError('raw must contain ax_mg, ay_mg, az_mg')

    n = ax_mg.size
    if not (ay_mg.size == n and az_mg.size == n):
        raise ValueError('axis lengths differ')

    # auto-rescale heuristic: some files use µg or other large units. If the
    # estimated gravity magnitude is implausibly large, try dividing inputs by
    # 1000 (µg -> mg) once.
    rescale_factor = 1.0
    auto_rescaled = False
    if auto_rescale:
        # use mean vector magnitude as quick estimate
        mean_vec = np.array([np.mean(ax_mg), np.mean(ay_mg), np.mean(az_mg)])
        g_est = np.linalg.norm(mean_vec) * (9.81 / 1000.0)
        if g_est > 50.0:
            # try dividing by 1000 and re-evaluate
            ax_mg = ax_mg / 1000.0
            ay_mg = ay_mg / 1000.0
            az_mg = az_mg / 1000.0
            rescale_factor = 0.001
            auto_rescaled = True

    dt = 1.0 / float(sample_rate_hz)
    t = np.arange(n) * dt

    # mg -> m/s^2
    scale = 9.81 / 1000.0
    a = np.column_stack((ax_mg, ay_mg, az_mg)) * scale

    # HPF
    a_hp = highpass_filter(a, fs=sample_rate_hz, fc=hp_cutoff_hz,
                           order=hp_order, use_filtfilt=use_filtfilt)

    # trapezoidal integration
    v = np.zeros_like(a_hp)
    for i in range(1, n):
        v[i] = v[i - 1] + 0.5 * (a_hp[i - 1] + a_hp[i]) * dt

    speed = np.linalg.norm(v, axis=1)

    # Convert the evaluation window from time (ms before impact) to indices.
    if impact_idx is None:
        impact = min(n - 1, int(round(float(sample_rate_hz) * 1.0)))
    else:
        impact = int(impact_idx)
    impact = max(0, min(n - 1, impact))

    start_ms = float(eval_start_ms_before_impact)
    end_ms = float(eval_end_ms_before_impact)
    if start_ms < 0.0 or end_ms < 0.0:
        raise ValueError('evaluation window (ms before impact) must be >= 0')
    if start_ms < end_ms:
        raise ValueError('eval_start_ms_before_impact must be >= eval_end_ms_before_impact')

    start_offset = int(round(start_ms * float(sample_rate_hz) / 1000.0))
    end_offset = int(round(end_ms * float(sample_rate_hz) / 1000.0))

    s = max(0, impact - start_offset)
    e = min(n - 1, impact - end_offset)
    if s > e:
        raise ValueError('invalid evaluation window after index conversion')

    window = speed[s:e + 1]
    V_peak = float(np.max(window)) if window.size > 0 else 0.0
    V_mean = float(np.mean(window)) if window.size > 0 else 0.0

    return {
        't': t,
        'dt': dt,
        'v': v,
        'speed': speed,
        'V_peak_m_s': V_peak,
        'V_mean_m_s': V_mean,
        'eval_range': (s, e),
        'eval_ms_before_impact': (start_ms, end_ms),
        'impact_idx': impact,
        'hp_cutoff_hz': hp_cutoff_hz,
        'hp_order': hp_order,
        'n': n,
        'auto_rescaled': auto_rescaled,
        'rescale_factor': rescale_factor,
        'raw_max_mg': float(max(np.max(np.abs(ax_mg)), np.max(np.abs(ay_mg)), np.max(np.abs(az_mg)))),
    }
