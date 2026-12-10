"""Палитра и общий стиль оверлея (в тон лаунчеру)."""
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

DANGER = "#ff0000"
DANGER_HOVER = "#B02020"
WARNING = "#D4A017"
SUCCESS = "#2FCB54"
ERROR = "#FF3B3B"

TEXT_PRIMARY = "#E5E0D0"
TEXT_SECONDARY = "#A0A0A0"
TEXT_MUTED = "#7A7A7A"

FONT_FAMILY = '"Consolas", "DejaVu Sans Mono", monospace'


def font(size: int = 13, bold: bool = False) -> QFont:
    """Моноширинный шрифт с фолбэком (Consolas есть на Windows)."""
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
    background: rgba(30, 30, 32, 235);
    border: 1px solid rgba(255, 255, 255, 30);
    border-radius: 14px;
}}
QFrame#topbar {{
    background: transparent;
    border-bottom: 1px solid rgba(255, 255, 255, 22);
}}
QLabel {{
    background: transparent;
}}
QLabel#title {{
    font-size: 17px;
    font-weight: bold;
}}
QLabel#muted {{
    color: {TEXT_MUTED};
}}
QLabel#page_title {{
    color: {TEXT_PRIMARY};
    font-weight: bold;
    font-size: 15px;
}}
QLabel#big {{
    font-size: 34px;
    font-weight: bold;
    color: {TEXT_PRIMARY};
}}
QLabel#accent {{
    color: {ACCENT};
    font-weight: bold;
}}
QPushButton {{
    background: {STONE_DARK};
    color: {TEXT_PRIMARY};
    border: none;
    border-radius: 4px;
    padding: 7px 12px;
}}
QPushButton:hover {{
    background: {STONE_LIGHT};
}}
QPushButton:pressed {{
    background: {ACCENT};
}}
QPushButton:checked {{
    background: {ACCENT};
}}
QPushButton#accent {{
    background: {ACCENT};
}}
QPushButton#accent:hover {{
    background: {ACCENT_HOVER};
}}
QPushButton#danger {{
    background: {DANGER};
}}
QPushButton#danger:hover {{
    background: {DANGER_HOVER};
}}
QPushButton#tab {{
    padding: 4px;
    font-size: 15px;
    background: transparent;
    border-radius: 6px;
}}
QPushButton#tab:hover {{
    background: {STONE_DARK};
}}
QPushButton#tab:checked {{
    background: {ACCENT};
}}
QLineEdit, QPlainTextEdit, QTextEdit, QListWidget, QTimeEdit, QSpinBox,
QComboBox {{
    background: {BG_INPUT};
    color: {TEXT_PRIMARY};
    border: 2px solid {STONE_BORDER};
    border-radius: 4px;
    padding: 6px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus {{
    border-color: {ACCENT};
}}
QListWidget::item {{
    padding: 6px;
}}
QListWidget::item:selected {{
    background: {ACCENT};
    color: {TEXT_PRIMARY};
}}
QCheckBox {{
    background: transparent;
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 2px solid {STONE_BORDER};
    background: {BG_INPUT};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
}}
QTabWidget::pane {{
    border: 2px solid {STONE_BORDER};
    top: -2px;
}}
QTabBar::tab {{
    background: {STONE_DARK};
    color: {TEXT_PRIMARY};
    padding: 6px 12px;
    border: none;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    background: {ACCENT};
}}
QScrollBar:vertical {{
    background: {BG_INPUT};
    width: 12px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {STONE_DARK};
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {STONE_LIGHT};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: {BG_INPUT};
    height: 12px;
    margin: 0;
}}
QScrollBar::handle:horizontal {{
    background: {STONE_DARK};
    min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QProgressBar {{
    background: {BG_INPUT};
    border: 2px solid {STONE_BORDER};
    text-align: center;
}}
QProgressBar::chunk {{
    background: {ACCENT};
}}
"""
