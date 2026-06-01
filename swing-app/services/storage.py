from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data" / "swings"


def list_saved_datasets() -> list[Path]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(DATA_DIR.glob("*.json"), reverse=True)


def load_dataset(path_like: str | Path) -> dict[str, Any]:
    path = Path(path_like)
    return json.loads(path.read_text(encoding="utf-8"))


def save_dataset(dataset: dict[str, Any]) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    meta = dataset.setdefault("meta", {})
    dataset_id = meta.get("dataset_id") or datetime.now().strftime("%Y%m%d_%H%M%S")
    meta.setdefault("dataset_id", dataset_id)
    meta.setdefault("created_at", datetime.now().isoformat(timespec="seconds"))
    # record save timestamp
    meta.setdefault("saved_at", datetime.now().isoformat(timespec="seconds"))

    # ensure sample count is recorded if raw arrays are present
    raw = dataset.get("raw", {})
    if "samples" not in meta:
        ax = raw.get("ax_mg") or []
        meta["samples"] = len(ax)
    path = DATA_DIR / f"{dataset_id}.json"
    path.write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")
    return path