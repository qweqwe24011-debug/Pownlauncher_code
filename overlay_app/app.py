"""Полноэкранный оверлей Pownlauncher поверх Minecraft."""
from __future__ import annotations

import argparse
import os
import sys
import time

from PySide6.QtCore import QLockFile, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout,
                               QLabel, QPushButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from . import theme
from .browser import BrowserPage
from .hotkey import HotkeyListener
from .settings import DEFAULT_HOTKEY, DEFAULT_OPACITY, StateStore
from .widgets import (AlarmPage, CalculatorPage, ClockPage, NotesPage,
                      TimerPage, TodoPage)


def parse_args(argv):
    p = argparse.ArgumentParser(prog="PownlauncherOverlay")
    p.add_argument("--game-pid", type=int, default=0,
                   help="PID игры: оверлей закроется, когда игра завершится")
    p.add_argument("--hotkey", default=DEFAULT_HOTKEY)
    p.add_argument("--opacity", type=float, default=DEFAULT_OPACITY)
    p.add_argument("--state", default="overlay_state.json")
    p.add_argument("--show", action="store_true", help="открыть сразу (для теста)")
    return p.parse_args(argv)


def pid_alive(pid: int) -> bool:
    """Жив ли процесс игры (для авто-закрытия оверлея)."""
    if not pid:
        return True
    if os.name == "nt":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


class OverlayWindow(QWidget):
    """Полупрозрачный фон на весь экран и панель по центру."""

    PAGES = (("🌐", "Браузер"), ("🧮", "Калькулятор"), ("☑", "Todo"),
             ("⏱", "Таймер"), ("📝", "Заметки"), ("🕒", "Часы"),
             ("⏰", "Будильник"))

    def __init__(self, opts, state: StateStore):
        super().__init__()
        self.opts = opts
        self.state = state
        self.setWindowTitle("Pownlauncher Overlay")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._backdrop_alpha = int(max(0.15, min(1.0, opts.opacity)) * 255)
        self._last_toggle = 0.0

        self._pid_timer = QTimer(self)
        self._pid_timer.timeout.connect(self._check_game)
        if opts.game_pid:
            self._pid_timer.start(2000)

        self.hotkey = HotkeyListener(opts.hotkey, self)
        self.hotkey.triggered.connect(self.toggle)
        self._hotkey_ok = self.hotkey.start()

        self._build()

        # Локальная копия хоткея: страхует глобальный слушатель, когда окно
        # в фокусе; дебаунс в toggle() не даёт сработать дважды.
        self._local_shortcut = QShortcut(QKeySequence(self.opts.hotkey), self)
        self._local_shortcut.activated.connect(self.toggle)

    # ---------- построение интерфейса ----------

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 24)
        outer.setSpacing(0)

        # Прозрачная «сцена»: игра видна вокруг компактной панели.
        row = QHBoxLayout()
        row.addStretch(1)
        self.panel = QFrame()
        self.panel.setObjectName("panel")
        self.panel.setMaximumSize(1100, 740)
        self.panel.setMinimumSize(720, 460)
        row.addWidget(self.panel, 6)
        row.addStretch(1)
        outer.addStretch(1)
        outer.addLayout(row, 7)
        outer.addStretch(1)

        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(10)

        # Сверху плашка с выбором вкладок (как в Steam).
        self.topbar = QFrame()
        self.topbar.setObjectName("topbar")
        tb = QHBoxLayout(self.topbar)
        tb.setContentsMargins(14, 8, 14, 8)
        tb.setSpacing(6)
        logo = QLabel("⛏ Pownlauncher")
        logo.setObjectName("title")
        tb.addWidget(logo)
        tb.addSpacing(10)

        self.stack = QStackedWidget()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for i, (icon, label) in enumerate(self.PAGES):
            b = QPushButton(icon)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setFixedSize(42, 30)
            b.setToolTip(label)
            self.group.addButton(b, i)
            b.clicked.connect(lambda _checked=False, idx=i: self._select(idx))
            tb.addWidget(b)
        self.page_title = QLabel("")
        self.page_title.setObjectName("page_title")
        tb.addSpacing(8)
        tb.addWidget(self.page_title)
        tb.addStretch(1)
        if not self._hotkey_ok:
            hint = QLabel("⚠ глобальная клавиша недоступна")
            hint.setObjectName("muted")
            tb.addWidget(hint)
        close_btn = QPushButton("✕")
        close_btn.setFixedWidth(34)
        close_btn.setToolTip(f"Скрыть оверлей ({self.opts.hotkey} / Esc)")
        close_btn.clicked.connect(self.hide)
        tb.addWidget(close_btn)
        pl.addWidget(self.topbar)

        content = QWidget()
        content.setObjectName("content")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(14, 12, 14, 14)
        cl.addWidget(self.stack)
        pl.addWidget(content, 1)

        base = os.path.dirname(os.path.abspath(self.opts.state)) or "."

        def save(key):
            return lambda value: self.state.set(key, value)

        self.browser = BrowserPage(os.path.join(base, "overlay_browser"))
        self.calc = CalculatorPage()
        self.todo = TodoPage(on_save=save("todo"))
        self.todo.load(self.state.get("todo", []))
        self.timer = TimerPage(on_save=save("timer_input"))
        if self.state.get("timer_input"):
            self.timer.input.setText(str(self.state.get("timer_input")))
        self.notes = NotesPage(on_save=save("notes"))
        self.notes.load(self.state.get("notes", ""))
        self.clock = ClockPage()
        self.alarm = AlarmPage(on_save=save("alarm"))
        self.alarm.load(self.state.get("alarm", {}))
        for page in (self.browser, self.calc, self.todo, self.timer,
                     self.notes, self.clock, self.alarm):
            self.stack.addWidget(page)

        try:
            last = int(self.state.get("last_tab", 0))
        except (TypeError, ValueError):
            last = 0
        last = max(0, min(last, self.stack.count() - 1))
        self.group.button(last).setChecked(True)
        self.stack.setCurrentIndex(last)
        self.page_title.setText(self.PAGES[last][1])

    def _select(self, index: int):
        self.stack.setCurrentIndex(index)
        self.page_title.setText(self.PAGES[index][1])
        self.state.set("last_tab", index)

    # ---------- показ/скрытие ----------

    def show_overlay(self):
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def toggle(self):
        now = time.monotonic()
        if now - self._last_toggle < 0.35:
            # Глобальный и локальный хоткеи могут прийти одновременно.
            return
        self._last_toggle = now
        if self.isVisible():
            self.hide()
        else:
            self.show_overlay()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        try:
            inside = self.panel.geometry().contains(event.position().toPoint())
        except Exception:
            inside = True
        if not inside:
            self.hide()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, self._backdrop_alpha))

    # ---------- жизнь окна ----------

    def _check_game(self):
        if self.opts.game_pid and not pid_alive(self.opts.game_pid):
            self.close()
            QApplication.quit()

    def closeEvent(self, event):
        self.hotkey.stop()
        self._pid_timer.stop()
        try:
            self.notes.save()
        except Exception:
            pass
        self.state.save()
        super().closeEvent(event)


def main(argv=None) -> int:
    opts = parse_args(argv if argv is not None else sys.argv[1:])
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Pownlauncher Overlay")
    app.setApplicationDisplayName("Pownlauncher Overlay")
    app.setStyleSheet(theme.STYLE)
    # Один оверлей на пользователя: два процесса ловили бы один хоткей и
    # «не закрывались» (один прятался, другой показывался).
    lock_path = os.path.join(os.path.dirname(os.path.abspath(opts.state)) or ".",
                             ".overlay.lock")
    lock = QLockFile(lock_path)
    if not lock.tryLock(200):
        return 0
    state = StateStore(opts.state)
    window = OverlayWindow(opts, state)
    if opts.show or not window._hotkey_ok:
        # Без глобальной клавиши оверлей иначе не открыть (например, Wayland).
        window.show_overlay()
    code = app.exec()
    lock.unlock()
    return code
