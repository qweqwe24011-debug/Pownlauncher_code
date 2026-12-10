"""Виджеты оверлея: калькулятор, todo, таймер, заметки, часы, будильник."""
from __future__ import annotations

import ast
import datetime as dt
import math
import operator

from PySide6.QtCore import Qt, QTime, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
    QTimeEdit, QVBoxLayout, QWidget,
)

from . import theme

# ---------------------------------------------------------------- калькулятор

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod, ast.Pow: operator.pow}
_FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
          "log": math.log, "log10": math.log10, "abs": abs, "round": round,
          "floor": math.floor, "ceil": math.ceil}
_CONSTS = {"pi": math.pi, "e": math.e}


def safe_eval(text: str) -> float:
    """Безопасно посчитать арифметику: без eval и доступа к объектам."""
    node = ast.parse(text.replace("^", "**"), mode="eval")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp):
            if isinstance(n.op, ast.USub):
                return -ev(n.operand)
            if isinstance(n.op, ast.UAdd):
                return ev(n.operand)
        if isinstance(n, ast.Name) and n.id in _CONSTS:
            return _CONSTS[n.id]
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id in _FUNCS and not n.keywords):
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError("недопустимое выражение")

    return ev(node)


class CalculatorPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        self.expr = QLineEdit()
        self.expr.setPlaceholderText("Выражение: 2*(3+4), sqrt(16), pi*2…")
        self.expr.setFont(theme.mono(18))
        self.expr.returnPressed.connect(self.calculate)
        lay.addWidget(self.expr)

        self.result = QLabel("0")
        self.result.setObjectName("accent")
        self.result.setFont(theme.mono(28, True))
        lay.addWidget(self.result)

        row = QHBoxLayout()
        calc_btn = QPushButton("Посчитать")
        calc_btn.setObjectName("accent")
        calc_btn.clicked.connect(self.calculate)
        clear_btn = QPushButton("Очистить историю")
        clear_btn.clicked.connect(self.clear_history)
        row.addWidget(calc_btn)
        row.addWidget(clear_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self.history = QListWidget()
        lay.addWidget(self.history, 1)

    def calculate(self):
        text = self.expr.text().strip()
        if not text:
            return
        try:
            value = safe_eval(text)
            out = f"{value:g}" if isinstance(value, float) else str(value)
        except ZeroDivisionError:
            out = "деление на ноль"
        except Exception:
            out = "ошибка"
        self.result.setText(out)
        self.history.insertItem(0, f"{text} = {out}")

    def clear_history(self):
        self.history.clear()


# ----------------------------------------------------------------------- todo

class TodoPage(QWidget):
    def __init__(self, on_save=None, parent=None):
        super().__init__(parent)
        self.on_save = on_save
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Новая задача…")
        self.edit.returnPressed.connect(self.add)
        add_btn = QPushButton("Добавить")
        add_btn.setObjectName("accent")
        add_btn.clicked.connect(self.add)
        top.addWidget(self.edit, 1)
        top.addWidget(add_btn)
        lay.addLayout(top)

        self.list = QListWidget()
        self.list.itemChanged.connect(lambda *_: self.save())
        lay.addWidget(self.list, 1)

        bottom = QHBoxLayout()
        del_btn = QPushButton("Удалить выбранное")
        del_btn.setObjectName("danger")
        del_btn.clicked.connect(self.remove_selected)
        clear_done = QPushButton("Убрать выполненные")
        clear_done.clicked.connect(self.remove_done)
        bottom.addWidget(del_btn)
        bottom.addWidget(clear_done)
        bottom.addStretch(1)
        lay.addLayout(bottom)

    def add(self):
        text = self.edit.text().strip()
        if not text:
            return
        item = QListWidgetItem(text)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Unchecked)
        self.list.addItem(item)
        self.edit.clear()
        self.save()

    def remove_selected(self):
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))
        self.save()

    def remove_done(self):
        for i in reversed(range(self.list.count())):
            if self.list.item(i).checkState() == Qt.CheckState.Checked:
                self.list.takeItem(i)
        self.save()

    def load(self, items):
        self.list.blockSignals(True)
        self.list.clear()
        for it in items or []:
            if not isinstance(it, dict):
                continue
            item = QListWidgetItem(str(it.get("text", "")))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if it.get("done")
                               else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)

    def items(self):
        return [{"text": self.list.item(i).text(),
                 "done": self.list.item(i).checkState() == Qt.CheckState.Checked}
                for i in range(self.list.count())]

    def save(self):
        if self.on_save:
            self.on_save(self.items())


# --------------------------------------------------------------------- таймер

def parse_duration(text: str) -> int:
    """'MM:SS', 'HH:MM:SS' или просто минуты -> секунды."""
    parts = [p.strip() for p in (text or "").replace(",", ".").split(":")]
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return 0
    if len(nums) == 1:
        return int(nums[0] * 60)
    if len(nums) == 2:
        return int(nums[0] * 60 + nums[1])
    if len(nums) == 3:
        return int(nums[0] * 3600 + nums[1] * 60 + nums[2])
    return 0


def fmt_duration(sec: int) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class TimerPage(QWidget):
    def __init__(self, on_save=None, parent=None):
        super().__init__(parent)
        self.on_save = on_save
        self.remaining = 0
        self.total = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        self.label = QLabel("00:00")
        self.label.setObjectName("big")
        self.label.setFont(theme.mono(56, True))
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.label)

        self.input = QLineEdit("05:00")
        self.input.setPlaceholderText("MM:SS или HH:MM:SS")
        self.input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.input.setFont(theme.mono(18))
        lay.addWidget(self.input)

        row = QHBoxLayout()
        start_btn = QPushButton("▶ Старт")
        start_btn.setObjectName("accent")
        start_btn.clicked.connect(self.start)
        pause_btn = QPushButton("⏸ Пауза")
        pause_btn.clicked.connect(self.pause)
        reset_btn = QPushButton("⟲ Сброс")
        reset_btn.clicked.connect(self.reset)
        row.addWidget(start_btn)
        row.addWidget(pause_btn)
        row.addWidget(reset_btn)
        lay.addLayout(row)
        lay.addStretch(1)

        self.qtimer = QTimer(self)
        self.qtimer.setInterval(1000)
        self.qtimer.timeout.connect(self.tick)

    def start(self):
        secs = parse_duration(self.input.text())
        if secs <= 0:
            return
        if self.remaining <= 0 or self.total != secs:
            self.total = secs
            self.remaining = secs
        self.qtimer.start()
        self.update_label()
        if self.on_save:
            self.on_save(self.input.text())

    def pause(self):
        self.qtimer.stop()

    def reset(self):
        self.qtimer.stop()
        self.remaining = 0
        self.total = 0
        self.label.setText("00:00")

    def tick(self):
        self.remaining -= 1
        if self.remaining <= 0:
            self.qtimer.stop()
            self.remaining = 0
            self.label.setText("ВРЕМЯ ВЫШЛО")
            QApplication.beep()
            QApplication.alert(self.window(), 3000)
            return
        self.update_label()

    def update_label(self):
        self.label.setText(fmt_duration(self.remaining))


# -------------------------------------------------------------------- заметки

class NotesPage(QWidget):
    def __init__(self, on_save=None, parent=None):
        super().__init__(parent)
        self.on_save = on_save
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Заметки сохраняются автоматически…")
        lay.addWidget(self.editor, 1)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(600)
        self._save_timer.timeout.connect(self.save)
        self.editor.textChanged.connect(lambda: self._save_timer.start())

    def load(self, text):
        self.editor.blockSignals(True)
        self.editor.setPlainText(text or "")
        self.editor.blockSignals(False)

    def save(self):
        if self.on_save:
            self.on_save(self.editor.toPlainText())


# ----------------------------------------------------------------------- часы

class ClockPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.addStretch(1)
        self.time_lbl = QLabel("")
        self.time_lbl.setObjectName("big")
        self.time_lbl.setFont(theme.mono(72, True))
        self.time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.date_lbl = QLabel("")
        self.date_lbl.setObjectName("muted")
        self.date_lbl.setFont(theme.font(16))
        self.date_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.time_lbl)
        lay.addWidget(self.date_lbl)
        lay.addStretch(1)
        self._t = QTimer(self)
        self._t.setInterval(1000)
        self._t.timeout.connect(self.update_time)
        self._t.start()
        self.update_time()

    def update_time(self):
        now = dt.datetime.now()
        self.time_lbl.setText(now.strftime("%H:%M:%S"))
        days = ("Понедельник", "Вторник", "Среда", "Четверг",
                "Пятница", "Суббота", "Воскресенье")
        months = ("января", "февраля", "марта", "апреля", "мая", "июня",
                  "июля", "августа", "сентября", "октября", "ноября", "декабря")
        self.date_lbl.setText(
            f"{days[now.weekday()]}, {now.day} {months[now.month - 1]} {now.year}")


# ------------------------------------------------------------------ будильник

class AlarmPage(QWidget):
    DAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

    def __init__(self, on_save=None, parent=None):
        super().__init__(parent)
        self.on_save = on_save
        self._fired_minute = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        row = QHBoxLayout()
        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.setFont(theme.mono(28))
        self.time_edit.timeChanged.connect(lambda *_: self.save())
        row.addWidget(self.time_edit)
        self.enabled = QCheckBox("Включить")
        self.enabled.toggled.connect(lambda *_: self.save())
        row.addWidget(self.enabled)
        row.addStretch(1)
        lay.addLayout(row)

        days_row = QHBoxLayout()
        days_row.addWidget(QLabel("Дни:"))
        self.day_boxes = []
        for label in self.DAYS:
            cb = QCheckBox(label)
            cb.toggled.connect(lambda *_: self.save())
            days_row.addWidget(cb)
            self.day_boxes.append(cb)
        days_row.addStretch(1)
        lay.addLayout(days_row)

        self.status = QLabel("Будильник выключен")
        self.status.setObjectName("muted")
        lay.addWidget(self.status)
        lay.addStretch(1)

        self._t = QTimer(self)
        self._t.setInterval(1000)
        self._t.timeout.connect(self.check)
        self._t.start()

    def load(self, data):
        data = data or {}
        hhmm = str(data.get("time") or "07:30")
        try:
            h, m = (int(x) for x in hhmm.split(":")[:2])
        except ValueError:
            h, m = 7, 30
        self.time_edit.setTime(QTime(h, m))
        self.enabled.setChecked(bool(data.get("enabled")))
        days = set(data.get("days") or [])
        for i, cb in enumerate(self.day_boxes):
            cb.setChecked(i in days)
        self._update_status()

    def data(self):
        days = [i for i, cb in enumerate(self.day_boxes) if cb.isChecked()]
        return {"time": self.time_edit.time().toString("HH:mm"),
                "enabled": self.enabled.isChecked(), "days": days}

    def save(self):
        self._update_status()
        if self.on_save:
            self.on_save(self.data())

    def _update_status(self):
        if not self.enabled.isChecked():
            self.status.setText("Будильник выключен")
            return
        days = [self.DAYS[i] for i, cb in enumerate(self.day_boxes) if cb.isChecked()]
        when = ", ".join(days) if days else "каждый день"
        self.status.setText(f"Будильник на {self.time_edit.time().toString('HH:mm')} · {when}")

    def check(self):
        if not self.enabled.isChecked():
            return
        now = dt.datetime.now()
        hhmm = now.strftime("%H:%M")
        if hhmm != self.time_edit.time().toString("HH:mm") or \
                self._fired_minute == hhmm:
            return
        days = [i for i, cb in enumerate(self.day_boxes) if cb.isChecked()]
        if days and now.weekday() not in days:
            return
        self._fired_minute = hhmm
        QApplication.beep()
        QApplication.alert(self.window(), 5000)
        QMessageBox.information(self, "Будильник", "⏰ Пора!\n" + hhmm)
