"""Настройки и сохраняемое состояние оверлея (JSON)."""
from __future__ import annotations

import json
import os

DEFAULT_HOTKEY = "Ctrl+Shift+O"
DEFAULT_OPACITY = 0.85


class StateStore:
    """Простое JSON-хранилище: атомарная запись, тихий фолбэк при ошибках."""

    def __init__(self, path: str):
        self.path = path
        self.data: dict = {}
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.data = data if isinstance(data, dict) else {}
        except Exception:
            self.data = {}

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value, save: bool = True) -> None:
        self.data[key] = value
        if save:
            self.save()

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            pass
