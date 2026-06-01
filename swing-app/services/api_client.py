from __future__ import annotations

from typing import Any

import requests


class ApiClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def _get(self, path: str) -> Any:
        response = requests.get(f"{self.base_url}{path}", timeout=10)
        if response.status_code >= 400:
            try:
                payload = response.json()
            except Exception:
                payload = response.text
            raise RuntimeError(f"GET {path} failed: {payload}")
        return response.json()

    def health(self) -> dict[str, Any]:
        return self._get("/api/health")

    def latest_swing(self) -> dict[str, Any]:
        return self._get("/api/swing/latest")