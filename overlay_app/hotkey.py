"""Глобальная горячая клавиша оверлея (pynput) и разбор комбинаций."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

_MODS = {"ctrl": "<ctrl>", "control": "<ctrl>", "shift": "<shift>",
         "alt": "<alt>", "win": "<cmd>", "cmd": "<cmd>", "super": "<cmd>"}
_KEYS = {"enter": "<enter>", "return": "<enter>", "space": "<space>",
         "tab": "<tab>", "esc": "<esc>", "escape": "<esc>",
         "backspace": "<backspace>", "delete": "<delete>", "insert": "<insert>",
         "home": "<home>", "end": "<end>", "pageup": "<page_up>",
         "pagedown": "<page_down>", "up": "<up>", "down": "<down>",
         "left": "<left>", "right": "<right>"}


def to_pynput(combo: str) -> str:
    """'Ctrl+Shift+O' -> '<ctrl>+<shift>+o' (формат pynput)."""
    parts = []
    for raw in (combo or "").split("+"):
        p = raw.strip().lower()
        if not p:
            continue
        if p in _MODS:
            parts.append(_MODS[p])
        elif p in _KEYS:
            parts.append(_KEYS[p])
        elif len(p) == 1:
            parts.append(p)
        elif p.startswith("f") and p[1:].isdigit():
            parts.append(f"<{p}>")
        else:
            parts.append(f"<{p}>")
    return "+".join(parts)


class HotkeyListener(QObject):
    """Слушает глобальную комбинацию в отдельном потоке pynput."""

    triggered = Signal()

    def __init__(self, combo: str, parent=None):
        super().__init__(parent)
        self.combo = combo
        self._listener = None
        self.error = ""

    def start(self) -> bool:
        seq = to_pynput(self.combo)
        if not seq:
            self.error = "пустая комбинация"
            return False
        try:
            from pynput import keyboard
            self._listener = keyboard.GlobalHotKeys({seq: self.triggered.emit})
            self._listener.start()
            return True
        except Exception as e:  # Wayland, нет дисплея, нет прав и т.п.
            self._listener = None
            self.error = str(e)
            return False

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
