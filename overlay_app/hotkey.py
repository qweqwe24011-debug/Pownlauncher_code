"""Глобальная горячая клавиша оверлея (pynput) и разбор комбинаций."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

_ALIASES = {
    "ctrl": "ctrl", "control": "ctrl",
    "shift": "shift",
    "alt": "alt",
    "win": "cmd", "cmd": "cmd", "super": "cmd", "meta": "cmd",
    "esc": "esc", "escape": "esc",
    "enter": "enter", "return": "enter",
    "pageup": "page_up", "pagedown": "page_down",
    "backspace": "backspace", "delete": "delete", "insert": "insert",
    "space": "space", "tab": "tab",
}


def parse_combo(combo: str) -> frozenset[str]:
    """'Ctrl+Shift+O' -> {'ctrl', 'shift', 'o'} (регистр и алиасы нормализуются)."""
    out = set()
    for raw in (combo or "").split("+"):
        p = raw.strip().lower()
        if not p:
            continue
        out.add(_ALIASES.get(p, p))
    return frozenset(out)


def _norm(key) -> str:
    """pynput-клавиша -> короткое имя ('ctrl', 'shift', 'o', 'f5', ...)."""
    from pynput.keyboard import KeyCode
    if isinstance(key, KeyCode):
        if key.char and key.char.isprintable():
            return key.char.lower()
        # При Ctrl/Shift char может быть управляющим символом или None:
        # восстанавливаем букву/цифру из vk (keysym на X11, VK на Windows).
        vk = key.vk
        if vk and 0x20 <= vk <= 0x7E:
            return chr(vk).lower()
        return f"vk{vk}"
    name = getattr(key, "name", None)
    if name:
        return _ALIASES.get(name.lower(), name.lower())
    return str(key).lower()


class HotkeyListener(QObject):
    """Слушает глобальную комбинацию в отдельном потоке pynput.

    Своя логика вместо GlobalHotKeys: та сравнивает клавиши строго
    с учётом регистра, поэтому Ctrl+Shift+O не срабатывала.
    """

    triggered = Signal()

    def __init__(self, combo: str, parent=None, log=None):
        super().__init__(parent)
        self.combo = combo
        self.target = parse_combo(combo)
        self._pressed: set[str] = set()
        self._listener = None
        self.error = ""
        self._log = log or (lambda msg: None)

    def _on_press(self, key):
        k = _norm(key)
        if k in self._pressed:
            return
        self._pressed.add(k)
        if k in self.target:
            self._log(f"key down: {k} (pressed={sorted(self._pressed)})")
        if self.target and self._pressed == set(self.target):
            self._log("hotkey fired")
            self.triggered.emit()

    def _on_release(self, key):
        k = _norm(key)
        self._pressed.discard(k)
        if k in self.target:
            self._log(f"key up: {k} (pressed={sorted(self._pressed)})")

    def start(self) -> bool:
        if not self.target:
            self.error = "пустая комбинация"
            return False
        try:
            from pynput import keyboard
            self._listener = keyboard.Listener(on_press=self._on_press,
                                               on_release=self._on_release)
            self._listener.start()
            self._pressed.clear()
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
