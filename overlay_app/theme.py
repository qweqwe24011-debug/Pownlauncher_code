"""Палитра и общий стиль оверлея (в тон лаунчеру, но современнее)."""
from __future__ import annotations

from PySide6.QtGui import QFont

BG = "#222223"
BG_CARD = "#2B2B2B"
BG_CARD_HOVER = "#383838"
BG_INPUT = "#1A1A1A"

STONE_LIGHT = "#7F7F7F"
STONE_DARK = "#4E4B4C"
STONE_BORDER = "#3B3B3B"

ACCENT = "#728F24"
ACCENT_HOVER = "#75932E"
ACCENT_TEXT = "#101408"

DANGER = "#ff0000"
DANGER_HOVER = "#B02020"
WARNING = "#D4A017"
SUCCESS = "#2FCB54"
ERROR = "#FF3B3B"

TEXT_PRIMARY = "#E5E0D0"
TEXT_SECONDARY = "#A0A0A0"
TEXT_MUTED = "#7A7A7A"

FONT_FAMILY = ('"Inter", "Segoe UI", "Ubuntu", "Cantarell", '
               '"Noto Sans", sans-serif')


def font(size: int = 13, bold: bool = False) -> QFont:
    """Шрифт интерфейса с фолбэком на системный sans."""
    f = QFont("Inter")
    f.setStyleHint(QFont.StyleHint.SansSerif)
    f.setPointSize(size)
    f.setBold(bold)
    return f


def mono(size: int = 13, bold: bool = False) -> QFont:
    """Моноширинный шрифт для времени, выражений и т.п."""
    f = QFont("Consolas")
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPointSize(size)
    f.setBold(bold)
    return f


STYLE = f"""
* {{
    font-family: {FONT_FAMILY};
    font-size: 13px;
}}
QWidget {{
    background: transparent;
    color: {TEXT_PRIMARY};
}}
QFrame#panel {{
    background: rgba(18, 20, 24, 244);
    border: 1px solid rgba(255, 255, 255, 26);
    border-radius: 18px;
}}
QFrame#topbar {{
    background: transparent;
    border-bottom: 1px solid rgba(255, 255, 255, 14);
}}
QLabel {{
    background: transparent;
}}
QLabel#logo {{
    font-size: 20px;
}}
QLabel#title {{
    font-size: 17px;
    font-weight: 700;
}}
QLabel#muted {{
    color: {TEXT_MUTED};
}}
QLabel#big {{
    font-size: 34px;
    font-weight: 700;
}}
QLabel#accent {{
    color: #9DCC35;
    font-weight: 700;
}}
QPushButton {{
    background: rgba(255, 255, 255, 10);
    color: {TEXT_PRIMARY};
    border: none;
    border-radius: 8px;
    padding: 8px 12px;
    font-weight: 600;
}}
QPushButton:hover {{
    background: rgba(255, 255, 255, 22);
}}
QPushButton:pressed {{
    background: {ACCENT};
}}
QPushButton:checked {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}
QPushButton#accent {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}
QPushButton#accent:hover {{
    background: {ACCENT_HOVER};
}}
QPushButton#danger {{
    background: rgba(255, 60, 60, 190);
}}
QPushButton#danger:hover {{
    background: {DANGER_HOVER};
}}
QPushButton#tab {{
    padding: 7px 12px;
    border-radius: 9px;
    background: transparent;
    color: {TEXT_SECONDARY};
    font-weight: 600;
}}
QPushButton#tab:hover {{
    background: rgba(255, 255, 255, 12);
    color: {TEXT_PRIMARY};
}}
QPushButton#tab:checked {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}
QLineEdit, QPlainTextEdit, QTextEdit, QListWidget, QTimeEdit, QSpinBox,
QComboBox {{
    background: rgba(255, 255, 255, 6);
    color: {TEXT_PRIMARY};
    border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 8px;
    padding: 8px 10px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus {{
    border-color: {ACCENT};
}}
QListWidget {{
    background: rgba(0, 0, 0, 80);
}}
QListWidget::item {{
    padding: 8px;
    border-radius: 6px;
}}
QListWidget::item:selected {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}
QCheckBox {{
    background: transparent;
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid rgba(255, 255, 255, 40);
    border-radius: 4px;
    background: rgba(255, 255, 255, 8);
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}
QTabWidget::pane {{
    border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 8px;
    top: -1px;
}}
QTabBar::tab {{
    background: rgba(255, 255, 255, 8);
    color: {TEXT_PRIMARY};
    padding: 7px 12px;
    border: none;
    border-radius: 6px;
    margin-right: 4px;
}}
QTabBar::tab:selected {{
    background: {ACCENT};
    color: {ACCENT_TEXT};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 12px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 40);
    border-radius: 6px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(255, 255, 255, 70);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 12px;
    margin: 0;
}}
QScrollBar::handle:horizontal {{
    background: rgba(255, 255, 255, 40);
    border-radius: 6px;
    min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QProgressBar {{
    background: rgba(255, 255, 255, 8);
    border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 6px;
    text-align: center;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 5px;
}}
QToolTip {{
    background: #111317;
    color: {TEXT_PRIMARY};
    border: 1px solid rgba(255, 255, 255, 24);
    padding: 4px;
}}
"""
