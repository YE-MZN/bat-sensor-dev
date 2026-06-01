from __future__ import annotations

from typing import Any


_HI_KEYS = ("ax_hi_mg", "ay_hi_mg", "az_hi_mg")
_LO_KEYS = ("ax_lo_mg", "ay_lo_mg", "az_lo_mg")
_LEGACY_KEYS = ("ax_mg", "ay_mg", "az_mg")


def _has_triplet(raw: dict[str, Any], keys: tuple[str, str, str]) -> bool:
    lengths = [len(raw.get(key, [])) for key in keys]
    return min(lengths) > 0 if lengths else False


def _copy_triplet(raw: dict[str, Any], keys: tuple[str, str, str]) -> tuple[list[Any], list[Any], list[Any]]:
    return list(raw.get(keys[0], [])), list(raw.get(keys[1], [])), list(raw.get(keys[2], []))


def resolve_accel_source(raw: dict[str, Any]) -> dict[str, Any]:
    has_hi = _has_triplet(raw, _HI_KEYS)
    has_lo = _has_triplet(raw, _LO_KEYS)
    has_legacy = _has_triplet(raw, _LEGACY_KEYS)

    if has_hi:
        selected = "hi"
        selected_label = "高レンジ"
    elif has_lo:
        selected = "lo"
        selected_label = "低レンジ"
    elif has_legacy:
        selected = "legacy"
        selected_label = "単一レンジ"
    else:
        selected = "none"
        selected_label = "なし"

    return {
        "has_hi": has_hi,
        "has_lo": has_lo,
        "has_legacy": has_legacy,
        "selected": selected,
        "selected_label": selected_label,
    }


def build_analysis_raw(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    info = resolve_accel_source(raw)
    analysis_raw = dict(raw)

    if info["selected"] == "hi":
        ax, ay, az = _copy_triplet(raw, _HI_KEYS)
        analysis_raw["ax_mg"] = ax
        analysis_raw["ay_mg"] = ay
        analysis_raw["az_mg"] = az
    elif info["selected"] == "lo":
        ax, ay, az = _copy_triplet(raw, _LO_KEYS)
        analysis_raw["ax_mg"] = ax
        analysis_raw["ay_mg"] = ay
        analysis_raw["az_mg"] = az

    return analysis_raw, info
