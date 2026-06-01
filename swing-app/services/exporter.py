from __future__ import annotations

import io
import logging
from pathlib import Path

import plotly.graph_objects as go

from services.storage import ROOT_DIR


EXPORT_DIR = ROOT_DIR / "data" / "exports"


for _logger_name in ("choreographer", "kaleido"):
    logging.getLogger(_logger_name).setLevel(logging.WARNING)


class ExportError(RuntimeError):
    pass


def _safe_dataset_id(dataset_id: str) -> str:
    text = (dataset_id or "dataset").strip()
    safe_chars = []
    for ch in text:
        if ch.isalnum() or ch in {"-", "_", "."}:
            safe_chars.append(ch)
        else:
            safe_chars.append("_")
    safe = "".join(safe_chars).strip("._")
    return safe or "dataset"


def get_export_dir(dataset_id: str) -> Path:
    export_dir = EXPORT_DIR / _safe_dataset_id(dataset_id)
    export_dir.mkdir(parents=True, exist_ok=True)
    return export_dir


def save_animation_html(fig: go.Figure, dataset_id: str, file_name: str = "dual_3d.html") -> Path:
    export_dir = get_export_dir(dataset_id)
    path = export_dir / file_name
    path.write_text(fig.to_html(full_html=True, include_plotlyjs=True), encoding="utf-8")
    return path


def save_animation_gif(
    fig: go.Figure,
    dataset_id: str,
    file_name: str = "dual_3d.gif",
    width: int = 1400,
    height: int = 800,
    fps: int = 18,
    max_frames: int = 48,
) -> Path:
    try:
        from PIL import Image
    except Exception as exc:
        raise ExportError("GIF 保存には Pillow が必要です。") from exc

    export_dir = get_export_dir(dataset_id)
    path = export_dir / file_name

    frames = list(fig.frames or [])
    if not frames:
        frames_to_render: list[go.Figure] = [go.Figure(data=fig.data, layout=fig.layout)]
    else:
        if max_frames > 0 and len(frames) > max_frames:
            stride = max(1, len(frames) // max_frames)
            frames = frames[::stride]
            if frames[-1].name != (fig.frames[-1].name if fig.frames else None):
                frames.append(fig.frames[-1])
        frames_to_render = [go.Figure(data=frame.data, layout=fig.layout) for frame in frames]

    images: list[Image.Image] = []
    for frame_fig in frames_to_render:
        try:
            png_bytes = frame_fig.to_image(format="png", width=width, height=height, scale=1)
        except Exception as exc:
            raise ExportError(
                "GIF 保存用の静止画生成に失敗しました。kaleido の導入状況を確認してください。"
            ) from exc
        image = Image.open(io.BytesIO(png_bytes)).convert("RGB").quantize(colors=255)
        images.append(image)

    if not images:
        raise ExportError("GIF 化するフレームがありません。")

    duration_ms = max(20, int(round(1000 / max(1, fps))))
    images[0].save(
        path,
        save_all=True,
        append_images=images[1:],
        duration=duration_ms,
        loop=0,
        disposal=2,
    )
    return path