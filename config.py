"""Thread-safe runtime settings backed by config.yaml."""
from __future__ import annotations

import threading
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).parent / "config.yaml"

# Keys the web UI is allowed to change at runtime.
MUTABLE = {
    "heading_deg": (int, 0, 359),
    "fov_deg": (int, 35, 100),
    "range_km": (int, 20, 300),
    "max_aircraft": (int, 1, 30),
    "labels": (bool, None, None),
    "search": (str, None, None),
}


class Settings:
    def __init__(self, path: Path = CONFIG_PATH):
        self._path = path
        self._lock = threading.Lock()
        with open(path, "r", encoding="utf-8") as f:
            self._data = yaml.safe_load(f)

    def get(self, *keys, default=None):
        with self._lock:
            node = self._data
            for k in keys:
                if not isinstance(node, dict) or k not in node:
                    return default
                node = node[k]
            return node

    def display(self) -> dict:
        """Snapshot of the display section (renderer reads this every frame)."""
        with self._lock:
            return dict(self._data.get("display", {}))

    def update_display(self, changes: dict) -> dict:
        """Validate and apply runtime changes from the web UI, then persist."""
        applied = {}
        with self._lock:
            disp = self._data.setdefault("display", {})
            for key, value in changes.items():
                if key not in MUTABLE:
                    continue
                typ, lo, hi = MUTABLE[key]
                try:
                    if typ is bool:
                        value = bool(value) if isinstance(value, bool) else str(value).lower() in ("1", "true", "on", "yes")
                    elif typ is int:
                        value = max(lo, min(hi, int(value)))
                    elif typ is str:
                        value = str(value).upper().strip()[:12]
                except (TypeError, ValueError):
                    continue
                disp[key] = value
                applied[key] = value
            snapshot = dict(self._data)
        if applied:
            with open(self._path, "w", encoding="utf-8") as f:
                yaml.safe_dump(snapshot, f, sort_keys=False)
        return applied
