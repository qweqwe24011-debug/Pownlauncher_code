import glob
import html
import importlib
import io
import json
import os
import re
import subprocess
import sys
import time
import threading
import urllib.parse
import urllib.request
import uuid
import webbrowser

import customtkinter as ctk
from PIL import Image, ImageFilter, ImageOps

import clodmain

ctk.set_appearance_mode("dark")

# ============================================================
#  REAL MINECRAFT BLOCKS THEME (база #222223)
# ============================================================
BG = "#222223"                # Гладкий базальт — основной фон (нейтральный графит)
BG_CARD = "#2B2B2B"           # Уголь — карточки, блоки
BG_CARD_HOVER = "#383838"     # Светлее при наведении
BG_INPUT = "#1A1A1A"          # Обсидиан — поля ввода (глубина)

STONE_LIGHT = "#7F7F7F"       # Камень — светлые кнопки
STONE_DARK = "#4E4B4C"        # Гладкий базальт — тёмные кнопки
STONE_BORDER = "#3B3B3B"      # Рамка блоков

ACCENT = "#728F24"            # Мох — основной акцент, кнопка ИГРАТЬ
ACCENT_HOVER = "#75932E"      # Светлее при наведении
ACCENT_DARK = "#728F24"       # Тёмный мох

DANGER = "#ff0000"            # Редстоуновый блок — кнопки удаления
DANGER_HOVER = "#B02020"      # Светлее при наведении
DANGER_DARK = "#a90e00"       # Тёмный редстоун

WARNING = "#D4A017"           # Золотой блок (приглушённый) — обновления
SUCCESS = "#2FCB54"           # Изумрудный блок — успех
ERROR = "#FF3B3B"             # Редстоун (яркий) — тексты ошибок

TEXT_PRIMARY = "#E5E0D0"      # Костный блок — основной текст
TEXT_SECONDARY = "#A0A0A0"    # Камень — вторичный текст
TEXT_MUTED = "#7A7A7A"        # Приглушённый текст
TEXT_SHADOW = "#100D17"       # Обсидиан — тень текста

BORDER = "#3B3B3B"            # Границы блоков

# Шрифт в стиле Minecraft (monospace bold)
MC_FONT = ("Consolas", 13, "bold")
MC_FONT_BIG = ("Consolas", 22, "bold")
MC_FONT_SMALL = ("Consolas", 11, "bold")
MC_FONT_TITLE = ("Consolas", 26, "bold")

LOADER_INFO = {
    "vanilla":  {"label": "Vanilla",   "color": "#7CBD6B", "bg": "#2A3B1A"},  # Трава
    "forge":    {"label": "Forge",     "color": "#D8D8D8", "bg": "#3A3A3A"},  # Железо
    "fabric":   {"label": "Fabric",    "color": "#62E5D8", "bg": "#1A3A3A"},  # Алмаз
    "neoforge": {"label": "NeoForge",  "color": "#B4653A", "bg": "#3A2A1A"},  # Медь
    "quilt":    {"label": "Quilt",     "color": "#A97DAB", "bg": "#2A1A2A"},  # Пурпур
    "build":    {"label": "Сборка",    "color": "#E5E0D0", "bg": "#3B3B3B"},  # Кость
}

_all_loaders = [("Vanilla", "vanilla"), ("Forge", "forge"), ("Fabric", "fabric"),
                ("NeoForge", "neoforge"), ("Quilt", "quilt")]
LOADERS = [(lbl, key) for lbl, key in _all_loaders
           if key not in ("neoforge", "quilt") or getattr(clodmain, f"_has_{key}")()]

settings = clodmain.load_settings()
username = settings.get("username", "Player")
ram_gb = settings.get("ram_gb", clodmain.get_recommended_ram())

OVERLAY_DEFAULT_HOTKEY = "Ctrl+Shift+O"


def _overlay_cfg() -> dict:
    """Настройки оверлея из profile.json (с значениями по умолчанию)."""
    cfg = settings.get("overlay")
    if not isinstance(cfg, dict):
        cfg = {}
    try:
        opacity = float(cfg.get("opacity", 0.5))
    except (TypeError, ValueError):
        opacity = 0.5
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "windowed": bool(cfg.get("windowed", True)),
        "hotkey": str(cfg.get("hotkey") or OVERLAY_DEFAULT_HOTKEY),
        "opacity": max(0.3, min(1.0, opacity)),
    }


def _force_windowed(instance: str, width: int = 0, height: int = 0) -> None:
    """Переключить игру в оконный режим: в fullscreen оверлей её сворачивает."""
    path = os.path.join(clodmain.custom_dir(instance), "options.txt")
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return
    changed = False
    for i, line in enumerate(lines):
        key, _, val = line.strip().partition(":")
        if key == "fullscreen" and val == "true":
            lines[i] = "fullscreen:false\n"
            changed = True
        elif key == "overrideWidth" and val == "0" and width:
            lines[i] = f"overrideWidth:{width}\n"
            changed = True
        elif key == "overrideHeight" and val == "0" and height:
            lines[i] = f"overrideHeight:{height}\n"
            changed = True
    if not changed:
        return
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(lines)
        clodmain._get_engine().logger.info(
            f"Overlay: switched {instance} to windowed mode")
    except OSError:
        pass
TOTAL_RAM = int(clodmain.get_total_ram_gb())

MAX_VISIBLE_VERSIONS = 60

# ---------- icons ----------

def _load_icon(filename, size):
    try:
        return ctk.CTkImage(Image.open(clodmain.resource_path(filename)), size=size)
    except Exception as e:
        clodmain.log_error(f"Не удалось загрузить иконку {filename}: {e}")
        return None


_icon_img = _load_icon("icon.png", (64, 64))
_chest_img = _load_icon("chest.png", (32, 32))
_chest_big = _load_icon("chest.png", (48, 48))
_trash_img = _load_icon("trash.png", (20, 20))
_trash_img_big = _load_icon("trash.png", (32, 32))
_player_img = _load_icon("player.png", (36, 36))

# ---------- ленивая загрузка (идея 3): никакой сети на старте ----------
# Ничего не качаем при импорте. Список версий тянем в фоне при открытии
# окна установки; манифест сборок — при открытии «Готовые сборки».
# Старт из локального кэша; сеть вызывается явно.
_versions_cache_state = {"data": [], "ready": False}

def _prefetch_versions():
    """Подгрузить список версий Minecraft в фоне (по требованию)."""
    try:
        _versions_cache_state["data"] = clodmain.get_available_versions()
    except Exception:
        pass
    _versions_cache_state["ready"] = True


# ---------- utils ----------

def _wheel(scrollable_frame, speed=6, on_scroll=None):
    canvas = scrollable_frame._parent_canvas
    def on_wheel(event):
        if event.num == 4:
            d = 1
        elif event.num == 5:
            d = -1
        else:
            d = event.delta / 120
        canvas.yview_scroll(int(-speed * d), "units")
        if on_scroll is not None:
            try:
                canvas.after(20, on_scroll)
            except Exception:
                pass
        return "break"
    def bind_tree(widget):
        widget.bind("<MouseWheel>", on_wheel)
        widget.bind("<Button-4>", on_wheel)
        widget.bind("<Button-5>", on_wheel)
        for child in widget.winfo_children():
            bind_tree(child)
    bind_tree(scrollable_frame)


def _modal(parent, title, w, h):
    win = ctk.CTkToplevel(parent)
    win.title(title)
    win.resizable(False, False)
    win.configure(fg_color=BG)
    try:
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        x = px + (pw - w) // 2
        y = py + (ph - h) // 2
        x = max(0, min(x, sw - w))
        y = max(0, min(y, sh - h - 60))
        geo = f"{w}x{h}+{x}+{y}"
        win.geometry(geo)

        # Оконный менеджер иногда ужимает окно, созданное до показа,
        # и ставит его ниже. После появления подгоняем высоту под экран,
        # чтобы списки модов получили максимум места и низ не обрезался.
        def _fit_geometry():
            try:
                if not win.winfo_exists():
                    return
                avail = win.winfo_screenheight() - win.winfo_rooty() - 8
                hh = h if h <= avail else max(480, avail)
                win.geometry(f"{w}x{hh}")
            except Exception:
                pass
        win.after(80, _fit_geometry)
    except Exception:
        win.geometry(f"{w}x{h}")

    # grab_set() падает с «window not viewable», если окно ещё не показано.
    # Ставим захват, как только окно реально стало видимым.
    def _grab():
        try:
            if not win.winfo_exists():
                return
            if win.winfo_viewable():
                win.grab_set()
            else:
                win.after(40, _grab)
        except Exception:
            pass
    win.after(40, _grab)
    return win


def _mc_button(parent, text, command=None, width=200, height=40,
               fg_color=STONE_LIGHT, hover_color=STONE_DARK,
               text_color=TEXT_PRIMARY, border_color=STONE_BORDER,
               font=None, **kwargs):
    if font is None:
        font = MC_FONT
    return ctk.CTkButton(
        parent, text=text, command=command,
        width=width, height=height,
        corner_radius=0,
        fg_color=fg_color,
        hover_color=hover_color,
        text_color=text_color,
        border_width=2,
        border_color=border_color,
        font=font,
        **kwargs
    )


def _mc_frame(parent, fg_color=BG_CARD, border_color=STONE_BORDER, **kwargs):
    return ctk.CTkFrame(parent, corner_radius=0, fg_color=fg_color,
                        border_width=2, border_color=border_color, **kwargs)


def _mc_entry(parent, width=300, height=40, **kwargs):
    return ctk.CTkEntry(parent, width=width, height=height,
                        corner_radius=0,
                        fg_color=BG_INPUT,
                        border_color=STONE_BORDER,
                        border_width=2,
                        text_color=TEXT_PRIMARY,
                        font=MC_FONT,
                        **kwargs)


def _header(parent, icon_text, title, compact=False):
    top = 10 if compact else 20
    icon_size = 22 if compact else 28
    gap = 10 if compact else 12
    f = ctk.CTkFrame(parent, fg_color="transparent", height=44 if compact else 60)
    f.pack(fill="x", padx=24, pady=(top, 0))
    ctk.CTkLabel(f, text=icon_text, font=("Consolas", icon_size, "bold")).pack(side="left", padx=(0, gap))
    ctk.CTkLabel(f, text=title, font=MC_FONT_BIG, text_color=TEXT_PRIMARY).pack(side="left")
    ctk.CTkFrame(parent, fg_color=STONE_BORDER, height=2).pack(
        fill="x", padx=24, pady=(6, 8) if compact else (12, 16))
    return f


# ============================================================
#  UITaskManager — централизованный менеджер задач (EventBus)
# ============================================================

class UITaskManager:
    """Подписка на события ядра с потокобезопасным обновлением UI."""

    def __init__(self, event_bus, window):
        self.event_bus = event_bus
        self.window = window
        self._handlers: dict[str, tuple[callable, callable]] = {}

    def start_task(self, task_id, on_progress, on_finished):
        """Подписаться на download_progress и task_finished для task_id."""
        target_task_id = task_id
        
        def progress_handler(task_id, current, total, status_text):
            if task_id != target_task_id:
                return
            _safe_after(self.window, lambda: on_progress(current, total, status_text))

        def finished_handler(task_id, success, message):
            if task_id != target_task_id:
                return
            _safe_after(self.window, lambda: on_finished(success, message))
            # Автоотписка
            self.cancel_task(target_task_id)

        self.event_bus.subscribe("download_progress", progress_handler)
        self.event_bus.subscribe("task_finished", finished_handler)
        self._handlers[target_task_id] = (progress_handler, finished_handler)

    def cancel_task(self, target_task_id):
        """Принудительная отписка по task_id."""
        handlers = self._handlers.pop(target_task_id, None)
        if handlers:
            prog, fin = handlers
            self.event_bus.unsubscribe("download_progress", prog)
            self.event_bus.unsubscribe("task_finished", fin)

    def cleanup(self):
        """Отписать все активные задачи (при закрытии окна)."""
        for target_task_id in list(self._handlers.keys()):
            self.cancel_task(target_task_id)


# ---------- main window ----------

if sys.platform == "win32":
    # отдельный AppUserModelID — иконка на панели задач не сливается с иконкой Python
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pownlauncher.Launcher")
    except Exception:
        pass

win = ctk.CTk()
win.geometry("900x800")
win.title(f"Pownlauncher {clodmain.APP_VERSION}")
win.resizable(False, False)
win.configure(fg_color=BG)

# Иконка окна. customtkinter на Windows через ~200 мс ставит свою синюю иконку,
# поэтому свою задаём позже.
def _apply_window_icon():
    try:
        if sys.platform == "win32":
            ico = clodmain.resource_path("icon.ico")
            if os.path.isfile(ico):
                win.iconbitmap(ico)
                return
        from PIL import ImageTk
        icon_pil = Image.open(clodmain.resource_path("icon.png"))
        icon_tk = ImageTk.PhotoImage(icon_pil)
        win.iconphoto(True, icon_tk)
        win._icon_ref = icon_tk
    except Exception:
        pass


win.after(400, _apply_window_icon)

selected_entry = {"data": None}
row_frames = []
updating_builds = {}
# БЛОКИРОВКА ПОВТОРНОГО ЗАПУСКА
running_process = {"popen": None}
launching = {"active": False}

# Глобальный task manager для главного окна (update_from_list)
_main_engine = clodmain._get_engine()
main_task_mgr = UITaskManager(_main_engine.event_bus, win)


# ---------- shared actions ----------

def _safe_after(widget, fn):
    """Запланировать вызов в UI-потоке, если окно ещё живо (иначе TclError)."""
    try:
        if widget.winfo_exists():
            widget.after(0, fn)
    except Exception:
        pass


def _fmt_bytes(n) -> str:
    n = float(n or 0)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024 or unit == "ГБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ГБ"


def _open_path(path):
    if not path or not os.path.exists(path):
        bottom_status.configure(text="Файл не найден", text_color=WARNING)
        return
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        import subprocess
        try:
            subprocess.Popen(["xdg-open", path])
        except Exception:
            webbrowser.open(f"file://{path}")


def _read_tail(path, max_chars=300_000) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            data = f.read()
        return data[-max_chars:] if len(data) > max_chars else data
    except Exception as e:
        return f"Не удалось прочитать файл:\n{path}\n{e}"


def _instance_reports(instance):
    """Crash-report и latest.log выбранной версии (или всех версий)."""
    if instance:
        roots = [clodmain.custom_dir(instance)]
    else:
        base = clodmain.custom_dir("")
        roots = [os.path.join(base, n) for n in sorted(os.listdir(base))] \
            if os.path.isdir(base) else []
    out = []
    for root in roots:
        for sub in ("crash-reports", "logs"):
            folder = os.path.join(root, sub)
            if not os.path.isdir(folder):
                continue
            for fn in sorted(os.listdir(folder), reverse=True):
                p = os.path.join(folder, fn)
                if os.path.isfile(p) and fn.endswith((".txt", ".log")):
                    out.append(p)
    return out[:40]


def open_logs_viewer():
    """Просмотр лога лаунчера, latest.log и crash-report внутри лаунчера."""
    entry = selected_entry["data"]
    inst = entry["folder_name"] if entry else None
    lwin = _modal(win, "Логи и краши", 1000, 720)
    _header(lwin, "📜", "Логи и краши")
    current = {"path": None, "label": ""}

    body = ctk.CTkFrame(lwin, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=24, pady=(0, 16))
    left = ctk.CTkScrollableFrame(body, fg_color=BG_INPUT, width=280,
                                 scrollbar_button_color=STONE_BORDER,
                                 scrollbar_button_hover_color=STONE_LIGHT)
    left.pack(side="left", fill="y", padx=(0, 12))
    right = ctk.CTkFrame(body, fg_color="transparent")
    right.pack(side="left", fill="both", expand=True)

    top = ctk.CTkFrame(right, fg_color="transparent")
    top.pack(fill="x", pady=(0, 6))
    title_lbl = ctk.CTkLabel(top, text="Выберите файл слева",
                            font=MC_FONT_SMALL, text_color=TEXT_MUTED, anchor="w")
    title_lbl.pack(side="left", fill="x", expand=True)
    _mc_button(top, text="🔄", width=40, height=28, fg_color=STONE_DARK,
               hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY,
               font=MC_FONT_SMALL, command=lambda: rebuild()).pack(side="right")
    _mc_button(top, text="Открыть файлом", width=140, height=28, fg_color=STONE_DARK,
               hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
               command=lambda: _open_path(current["path"])).pack(side="right", padx=6)
    tb = ctk.CTkTextbox(right, fg_color=BG_CARD, text_color=TEXT_PRIMARY,
                       font=("Consolas", 11), wrap="word",
                       scrollbar_button_color=STONE_BORDER,
                       scrollbar_button_hover_color=STONE_LIGHT)
    tb.pack(fill="both", expand=True)

    def load(path, label):
        current["path"], current["label"] = path, label
        title_lbl.configure(text=label)
        tb.configure(state="normal")
        tb.delete("1.0", "end")
        tb.insert("1.0", _read_tail(path))
        tb.configure(state="disabled")

    def files():
        out = []
        if os.path.isfile(clodmain.LOG_PATH):
            out.append(("Лог лаунчера", clodmain.LOG_PATH))
        for p in _instance_reports(inst):
            rel = os.path.relpath(p, clodmain.custom_dir(inst) if inst else clodmain.custom_dir(""))
            out.append((_short(rel, 36), p))
        return out

    def rebuild():
        for w in left.winfo_children():
            w.destroy()
        items = files()
        if not items:
            ctk.CTkLabel(left, text="Логов и крашей нет.", font=MC_FONT_SMALL,
                         text_color=TEXT_MUTED).pack(padx=6, pady=10)
            return
        for label, path in items:
            _mc_button(left, text=label, width=250, height=28, anchor="w",
                       fg_color=BG_CARD, hover_color=STONE_LIGHT,
                       text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
                       command=lambda p=path, l=label: load(p, l)).pack(
                fill="x", padx=2, pady=2)
        load(items[0][1], items[0][0])

    rebuild()


def open_missing_deps(entry, deps):
    """После краша: каких модов не хватает и кнопка установки с Modrinth."""
    dwin = _modal(win, "Не хватает зависимостей", 840, 600)
    _header(dwin, "🧩", "Не хватает зависимостей")
    name = entry["folder_name"]
    mc = entry.get("mc_version", "")
    loader = (entry.get("loader") or "vanilla").lower()
    engine = clodmain._get_engine()
    task_mgr = UITaskManager(engine.event_bus, dwin)
    busy = {"task": None}

    status = ctk.CTkLabel(dwin, text="Игра упала при запуске: не хватает обязательных модов.",
                         font=MC_FONT_SMALL, text_color=TEXT_SECONDARY, anchor="w")
    status.pack(fill="x", padx=24)
    bar = ctk.CTkProgressBar(dwin, height=6, corner_radius=0, progress_color=ACCENT,
                            mode="determinate", fg_color=STONE_DARK)
    bar.set(0)
    bar.pack(fill="x", padx=24, pady=(8, 8))

    bottom = ctk.CTkFrame(dwin, fg_color="transparent")
    bottom.pack(side="bottom", fill="x", padx=24, pady=(4, 14))
    log_path = next((d.get("log") for d in deps if d.get("log")), None)
    _mc_button(bottom, text="📜 Открыть лог", width=150, height=34, fg_color=STONE_DARK,
               hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
               command=lambda: _open_path(log_path)).pack(side="left")
    _mc_button(bottom, text="Закрыть", width=120, height=34, fg_color=STONE_DARK,
               hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
               command=dwin.destroy).pack(side="right")

    box = ctk.CTkScrollableFrame(dwin, fg_color="transparent",
                                scrollbar_button_color=STONE_BORDER,
                                scrollbar_button_hover_color=STONE_LIGHT)
    box.pack(fill="both", expand=True, padx=20, pady=(0, 8))

    def install(dep, state_lbl, btn):
        if busy["task"]:
            status.configure(text="Дождитесь окончания текущей установки", text_color=WARNING)
            return
        task_id = f"ui:deps:{name}:{dep['mod_id']}:{uuid.uuid4().hex[:6]}"
        busy["task"] = task_id
        btn.configure(state="disabled")
        state_lbl.configure(text="Поиск на Modrinth…", text_color=TEXT_MUTED)
        bar.set(0)

        def on_progress(current, total, text):
            bar.set(min(current / total, 1.0) if total else 0)
            state_lbl.configure(text=text or "Загрузка…", text_color=TEXT_SECONDARY)

        def on_finished(success, message):
            busy["task"] = None
            if success:
                state_lbl.configure(text="Установлено ✓", text_color=SUCCESS)
                btn.configure(text="✓", fg_color=STONE_DARK,
                              hover_color=STONE_DARK, state="disabled")
                bar.set(1)
                refresh_custom_list()
            else:
                state_lbl.configure(text=f"Ошибка: {_short(message, 90)}",
                                    text_color=ERROR)
                btn.configure(state="normal")

        task_mgr.start_task(task_id, on_progress, on_finished)

        def worker():
            try:
                mod_loader = loader if loader in getattr(clodmain, "MOD_LOADERS", ()) else None
                hits = clodmain.search_mods_modrinth(
                    dep["mod_id"], loader=mod_loader, mc=mc or None,
                    limit=8, project_type="mod")
                if not hits:
                    raise RuntimeError("не найден на Modrinth")
                hit = next((h for h in hits
                            if (h.get("slug") or "").lower() == dep["mod_id"].lower()),
                           hits[0])
                clodmain.download_modrinth(name, hit["project_id"],
                                           loader=mod_loader, mc=mc or None,
                                           task_id=task_id)
            except Exception as e:
                engine.event_bus.emit("task_finished", task_id=task_id,
                                      success=False, message=str(e))
        threading.Thread(target=worker, daemon=True).start()

    for dep in deps:
        row = ctk.CTkFrame(box, fg_color=BG_CARD, corner_radius=0,
                          border_width=1, border_color=STONE_BORDER)
        row.pack(fill="x", padx=2, pady=4)
        info = ctk.CTkFrame(row, fg_color="transparent")
        info.pack(side="left", fill="x", expand=True, padx=10, pady=8)
        ctk.CTkLabel(info, text=dep["mod_id"], font=MC_FONT,
                     text_color=TEXT_PRIMARY, anchor="w").pack(anchor="w")
        sub = f"нужен для {dep.get('requested_by') or '?'}"
        if dep.get("range"):
            sub += f" · версия {dep['range']}"
        ctk.CTkLabel(info, text=sub, font=MC_FONT_SMALL,
                     text_color=TEXT_MUTED, anchor="w").pack(anchor="w")
        state_lbl = ctk.CTkLabel(info, text="", font=MC_FONT_SMALL,
                                text_color=TEXT_MUTED, anchor="w")
        state_lbl.pack(anchor="w")
        btn = _mc_button(row, text="⬇ Установить", width=150, height=32,
                         fg_color=ACCENT, hover_color=ACCENT_HOVER,
                         font=MC_FONT_SMALL,
                         command=lambda d=dep, s=state_lbl: install(d, s, btn))
        btn.pack(side="right", padx=10, pady=8)

    if loader not in getattr(clodmain, "MOD_LOADERS", ()):
        status.configure(text=f"Версия {loader} не грузит моды — нужен Forge/Fabric/NeoForge/Quilt.",
                         text_color=WARNING)


def _cleanup_groups():
    base = os.path.dirname(clodmain.LOG_PATH)
    groups = []
    logs = sorted(glob.glob(os.path.join(base, "pownlauncher.log*")))
    if logs:
        groups.append(("Логи лаунчера", logs))
    vc = os.path.join(base, "versions_cache.json")
    if os.path.isfile(vc):
        groups.append(("Кэш списка версий", [vc]))
    try:
        mp = clodmain._get_engine().config.manifest_cache_path
    except Exception:
        mp = None
    if mp and os.path.isfile(mp):
        groups.append(("Кэш манифеста сборок", [mp]))
    tmps = []
    root = clodmain.custom_dir("")
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if fn.endswith((".tmp", ".part")):
                tmps.append(os.path.join(dirpath, fn))
    if tmps:
        groups.append(("Недокачанные/временные файлы", tmps))
    return groups


def open_cleanup():
    """Удаление логов, кэшей и недокачанных файлов."""
    cwin = _modal(win, "Очистка", 680, 600)
    _header(cwin, "🧹", "Очистка")
    rows = []

    bottom = ctk.CTkFrame(cwin, fg_color="transparent")
    bottom.pack(side="bottom", fill="x", padx=24, pady=(4, 14))
    status = ctk.CTkLabel(bottom, text="", font=MC_FONT_SMALL,
                         text_color=TEXT_MUTED, anchor="w")
    status.pack(side="left", fill="x", expand=True)
    box = ctk.CTkScrollableFrame(cwin, fg_color="transparent",
                                scrollbar_button_color=STONE_BORDER,
                                scrollbar_button_hover_color=STONE_LIGHT)
    box.pack(fill="both", expand=True, padx=20, pady=(0, 8))

    def clean():
        freed = 0
        for var, paths in rows:
            if not var.get():
                continue
            for p in paths:
                try:
                    size = os.path.getsize(p) if os.path.isfile(p) else 0
                    os.remove(p)
                    freed += size
                except OSError:
                    pass
        refresh()
        status.configure(text=f"Освобождено: {_fmt_bytes(freed)}", text_color=SUCCESS)

    def refresh():
        for w in box.winfo_children():
            w.destroy()
        rows.clear()
        groups = _cleanup_groups()
        if not groups:
            ctk.CTkLabel(box, text="Нечего чистить.", font=MC_FONT_SMALL,
                         text_color=TEXT_MUTED).pack(pady=30)
            return
        for label, paths in groups:
            size = sum(os.path.getsize(p) for p in paths if os.path.isfile(p))
            var = ctk.BooleanVar(value=True)
            ctk.CTkCheckBox(box, text=f"{label} · {len(paths)} шт · {_fmt_bytes(size)}",
                            variable=var, font=MC_FONT_SMALL, text_color=TEXT_PRIMARY,
                            fg_color=ACCENT, hover_color=ACCENT_HOVER,
                            checkbox_width=18, checkbox_height=18, corner_radius=0,
                            border_width=2).pack(anchor="w", padx=6, pady=5)
            rows.append((var, paths))

    _mc_button(bottom, text="Очистить выбранное", width=200, height=36,
               fg_color=DANGER, hover_color=DANGER_HOVER, font=MC_FONT_SMALL,
               command=clean).pack(side="right")
    _mc_button(bottom, text="🔄 Обновить", width=130, height=36, fg_color=STONE_DARK,
               hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY,
               font=MC_FONT_SMALL, command=lambda: refresh()).pack(side="right", padx=8)
    refresh()


# ---------- profile ----------

def open_overlay_settings():
    """Настройки оверлея: горячая клавиша, прозрачность, включение."""
    cfg = _overlay_cfg()
    owin = _modal(win, "Настройки оверлея", 540, 540)
    _header(owin, "⚙", "Настройки")

    enabled_var = ctk.BooleanVar(value=cfg["enabled"])
    ctk.CTkCheckBox(owin, text="Запускать оверлей вместе с игрой",
                    variable=enabled_var, font=MC_FONT_SMALL,
                    text_color=TEXT_PRIMARY, fg_color=ACCENT,
                    hover_color=ACCENT_HOVER, checkbox_width=20, checkbox_height=20,
                    corner_radius=0, border_width=2).pack(anchor="w", padx=28,
                                                         pady=(0, 14))
    windowed_var = ctk.BooleanVar(value=cfg["windowed"])
    ctk.CTkCheckBox(owin, text="Оконный режим игры (иначе оверлей её сворачивает)",
                    variable=windowed_var, font=MC_FONT_SMALL,
                    text_color=TEXT_PRIMARY, fg_color=ACCENT,
                    hover_color=ACCENT_HOVER, checkbox_width=20, checkbox_height=20,
                    corner_radius=0, border_width=2).pack(anchor="w", padx=28,
                                                         pady=(0, 14))

    ctk.CTkLabel(owin, text="ГОРЯЧАЯ КЛАВИША", font=MC_FONT_SMALL,
                 text_color=TEXT_MUTED).pack(anchor="w", padx=28)
    hk_row = ctk.CTkFrame(owin, fg_color="transparent")
    hk_row.pack(fill="x", padx=24, pady=(6, 2))
    hk_entry = _mc_entry(hk_row, width=200, height=36, justify="center")
    hk_entry.insert(0, cfg["hotkey"])
    hk_entry.configure(state="readonly")
    hk_entry.pack(side="left")
    hk = {"v": cfg["hotkey"], "recording": False}

    hint = ctk.CTkLabel(owin, text="Комбинация срабатывает поверх игры.",
                       font=MC_FONT_SMALL, text_color=TEXT_MUTED, anchor="w")
    hint.pack(fill="x", padx=28, pady=(2, 10))

    _KEYMAP = {"space": "Space", "Return": "Enter", "Escape": "Esc", "Tab": "Tab",
               "BackSpace": "Backspace", "Delete": "Delete", "Insert": "Insert",
               "Home": "Home", "End": "End", "Prior": "PageUp", "Next": "PageDown",
               "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right"}
    _MOD_KEYS = {"Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "Alt_R",
                 "Super_L", "Super_R", "Win_L", "Win_R", "Meta_L", "Meta_R"}

    def stop_record():
        hk["recording"] = False
        owin.unbind("<KeyPress>")
        rec_btn.configure(text="🎯 Записать")
        hint.configure(text="Комбинация срабатывает поверх игры.",
                       text_color=TEXT_MUTED)

    def on_key(event):
        if not hk["recording"] or event.keysym in _MOD_KEYS:
            return
        parts = []
        st = event.state
        if st & 0x4:
            parts.append("Ctrl")
        if st & 0x1:
            parts.append("Shift")
        if st & 0x8 or st & 0x20000:
            parts.append("Alt")
        ks = event.keysym
        if len(ks) == 1:
            key = ks.upper()
        elif ks.startswith("F") and ks[1:].isdigit():
            key = ks
        else:
            key = _KEYMAP.get(ks, ks)
        parts.append(key)
        combo = "+".join(parts)
        hk["v"] = combo
        hk_entry.configure(state="normal")
        hk_entry.delete(0, "end")
        hk_entry.insert(0, combo)
        hk_entry.configure(state="readonly")
        stop_record()
        return "break"

    def record():
        if hk["recording"]:
            stop_record()
            return
        hk["recording"] = True
        rec_btn.configure(text="■ Стоп")
        hint.configure(text="Нажмите комбинацию…", text_color=WARNING)
        owin.focus_force()
        owin.bind("<KeyPress>", on_key)

    rec_btn = _mc_button(hk_row, text="🎯 Записать", width=130, height=36,
                         fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                         text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
                         command=record)
    rec_btn.pack(side="left", padx=(8, 0))

    ctk.CTkLabel(owin, text="ЗАТЕМНЕНИЕ ФОНА", font=MC_FONT_SMALL,
                 text_color=TEXT_MUTED).pack(anchor="w", padx=28, pady=(8, 0))
    op_val = ctk.CTkLabel(owin, text=f"{int(cfg['opacity'] * 100)}%", font=MC_FONT,
                         text_color=TEXT_SECONDARY)
    op_val.pack(anchor="w", padx=28)
    op_slider = ctk.CTkSlider(owin, from_=0.15, to=1.0, number_of_steps=17,
                             progress_color=ACCENT, button_color=ACCENT,
                             button_hover_color=ACCENT_HOVER,
                             command=lambda v: op_val.configure(
                                 text=f"{int(float(v) * 100)}%"))
    op_slider.set(cfg["opacity"])
    op_slider.pack(fill="x", padx=24, pady=(4, 12))

    ctk.CTkLabel(owin, text="Работает поверх игры в оконном/безрамочном режиме.\n"
                           "На Linux Wayland глобальная клавиша может не работать.",
                 font=MC_FONT_SMALL, text_color=TEXT_MUTED, justify="left",
                 anchor="w").pack(fill="x", padx=28)

    def save():
        new = {"enabled": bool(enabled_var.get()),
               "windowed": bool(windowed_var.get()), "hotkey": hk["v"],
               "opacity": round(float(op_slider.get()), 2)}
        settings["overlay"] = new
        clodmain.save_settings({"overlay": new})
        owin.destroy()

    _mc_button(owin, text="Сохранить", command=save, width=320, height=42,
               fg_color=ACCENT, hover_color=ACCENT_HOVER,
               font=MC_FONT).pack(side="bottom", pady=(10, 18))


def prof():
    prwin = _modal(win, "Профиль", 380, 600)
    h = ctk.CTkFrame(prwin, fg_color="transparent", height=60)
    h.pack(fill="x", padx=24, pady=(20, 0))
    if _player_img:
        ctk.CTkLabel(h, image=_player_img, text="").pack(side="left", padx=(0, 12))
    ctk.CTkLabel(h, text="Профиль", font=MC_FONT_BIG, text_color=TEXT_PRIMARY).pack(side="left")
    ctk.CTkFrame(prwin, fg_color=STONE_BORDER, height=2).pack(fill="x", padx=24, pady=(12, 16))

    ctk.CTkLabel(prwin, text="НИК", font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(anchor="w", padx=28)
    prent = _mc_entry(prwin, width=320, height=42, justify="center")
    prent.insert(0, username)
    prent.pack(pady=(6, 18), padx=24)

    ctk.CTkLabel(prwin, text="ПАМЯТЬ ДЛЯ ИГРЫ", font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(anchor="w", padx=28)
    ram_val = ctk.CTkLabel(prwin, text=f"{ram_gb} ГБ из {TOTAL_RAM} ГБ",
                           font=MC_FONT, text_color=TEXT_SECONDARY)
    ram_val.pack(pady=(4, 8))

    ram_max = max(4, TOTAL_RAM)

    ram_row = ctk.CTkFrame(prwin, fg_color="transparent")
    ram_row.pack(pady=(0, 4), padx=24, fill="x")
    ctk.CTkLabel(ram_row, text="2", font=MC_FONT_SMALL, text_color=TEXT_MUTED, width=20).pack(side="left")
    ram_slider = ctk.CTkSlider(ram_row, from_=2, to=ram_max,
                                  number_of_steps=max(2, ram_max - 2),
                                  progress_color=ACCENT, button_color=ACCENT,
                                  button_hover_color=ACCENT_HOVER,
                                  command=lambda v: ram_val.configure(text=f"{int(float(v))} ГБ из {TOTAL_RAM} ГБ"))
    ram_slider.set(ram_gb)
    ram_slider.pack(side="left", fill="x", expand=True, padx=8)
    ctk.CTkLabel(ram_row, text=str(ram_max), font=MC_FONT_SMALL, text_color=TEXT_MUTED, width=24).pack(side="left")

    _mc_button(prwin, text="⚙ Настройки", command=open_overlay_settings, width=320, height=36,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY,
               font=MC_FONT_SMALL).pack(pady=(8, 0))
    _mc_button(prwin, text="📜 Логи и краши", command=open_logs_viewer, width=320, height=36,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY,
               font=MC_FONT_SMALL).pack(pady=(8, 0))
    _mc_button(prwin, text="🧹 Очистка", command=open_cleanup, width=320, height=36,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY,
               font=MC_FONT_SMALL).pack(pady=(8, 0))
    _mc_button(prwin, text="🔄 Проверить обновление", command=_check_update_bg,
               width=320, height=36, fg_color=STONE_DARK, hover_color=STONE_LIGHT,
               text_color=TEXT_SECONDARY, font=MC_FONT_SMALL).pack(pady=(8, 0))

    def save():
        global username, ram_gb
        new_nick = prent.get().strip()
        if not clodmain.is_valid_username(new_nick):
            return
        username = new_nick
        ram_gb = int(ram_slider.get())
        clodmain.save_settings({"username": username, "ram_gb": ram_gb})
        prwin.destroy()
        title_label.configure(text=f"Играете как {username}")

    _mc_button(prwin, text="Сохранить", command=save, width=320, height=44,
               fg_color=ACCENT, hover_color=ACCENT_HOVER, font=MC_FONT).pack(pady=(20, 20))


# ---------- custom installer ----------

def open_custom_installer():
    clodmain.cleanup_broken()
    cwin = _modal(win, "Установить версию", 460, 660)
    _header(cwin, "⬇", "Установить версию")

    engine = clodmain._get_engine()
    task_mgr = UITaskManager(engine.event_bus, cwin)

    busy = {"active": False}

    ctk.CTkLabel(cwin, text="ЛОАДЕР", font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(anchor="w", padx=28)

    mode_var = ctk.StringVar(value="vanilla")
    loader_frame = ctk.CTkFrame(cwin, fg_color="transparent")
    loader_frame.pack(pady=(6, 12), padx=24)
    loader_btns = {}

    def select_loader(value):
        mode_var.set(value)
        status_lbl.configure(text="")
        for b in loader_btns.values():
            b.configure(fg_color=STONE_DARK, border_color=STONE_BORDER)
        loader_btns[value].configure(fg_color=ACCENT_DARK, border_color=ACCENT)

    for label, value in LOADERS:
        b = ctk.CTkButton(loader_frame, text=label, width=78, height=34, corner_radius=0,
                          fg_color=STONE_DARK, border_color=STONE_BORDER, border_width=2,
                          text_color=TEXT_PRIMARY, hover_color=STONE_LIGHT,
                          font=MC_FONT_SMALL,
                          command=lambda v=value: select_loader(v))
        b.pack(side="left", padx=3)
        loader_btns[value] = b

    ctk.CTkLabel(cwin, text="ВЕРСИЯ MINECRAFT", font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(anchor="w", padx=28)

    versions_holder = {"list": list(_versions_cache_state["data"]) if _versions_cache_state["ready"] else []}
    versions = versions_holder["list"]
    picked = ctk.StringVar(value=versions[0] if versions else "")

    ver_frame = _mc_frame(cwin, fg_color=BG_INPUT, height=42)
    ver_frame.pack(fill="x", padx=24, pady=(6, 6))
    ver_lbl = ctk.CTkLabel(ver_frame, text=picked.get() or "Загрузка версий...",
                           font=("Consolas", 15, "bold"), text_color=ACCENT)
    ver_lbl.pack(pady=8)

    search_var = ctk.StringVar()
    search_entry = _mc_entry(cwin, width=380, height=32, textvariable=search_var,
                              placeholder_text="Поиск версии...")
    search_entry.pack(pady=(0, 6), padx=24)

    ver_list = ctk.CTkScrollableFrame(cwin, width=380, height=180, corner_radius=0,
                                     fg_color=BG_INPUT, scrollbar_button_color=STONE_BORDER,
                                     scrollbar_button_hover_color=STONE_LIGHT)
    ver_list.pack(padx=24)

    visible_buttons = {}
    filter_job = {"id": None}

    def pick_version(v, btn):
        picked.set(v)
        ver_lbl.configure(text=v)
        status_lbl.configure(text="")
        for vv, b in visible_buttons.items():
            if vv == v:
                b.configure(fg_color=ACCENT_DARK, text_color=TEXT_PRIMARY)
            else:
                b.configure(fg_color="transparent", text_color=TEXT_SECONDARY)

    def render_versions(filtered):
        for w in ver_list.winfo_children():
            w.destroy()
        visible_buttons.clear()

        if not versions_holder["list"] and not _versions_cache_state["ready"]:
            ctk.CTkLabel(ver_list, text="Загрузка списка версий...",
                         font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(pady=6)
            return

        shown = filtered[:MAX_VISIBLE_VERSIONS]
        for v in shown:
            b = ctk.CTkButton(ver_list, text=v, height=28, fg_color="transparent", anchor="w",
                               corner_radius=0, text_color=TEXT_SECONDARY, hover_color=STONE_DARK,
                               font=MC_FONT_SMALL)
            b.configure(command=lambda v=v, b=b: pick_version(v, b))
            b.pack(fill="x", pady=1, padx=4)
            visible_buttons[v] = b
            if v == picked.get():
                b.configure(fg_color=ACCENT_DARK, text_color=TEXT_PRIMARY)

        remaining = len(filtered) - len(shown)
        if remaining > 0:
            ctk.CTkLabel(ver_list, text=f"… ещё {remaining}, уточните поиск",
                         font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(pady=6)
        elif not filtered:
            ctk.CTkLabel(ver_list, text="Ничего не найдено",
                         font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(pady=6)

        _wheel(ver_list)

    def do_filter():
        filter_job["id"] = None
        q = search_var.get().strip().lower()
        filtered = [v for v in versions_holder["list"] if q in v.lower()] if q else versions_holder["list"]
        render_versions(filtered)

    def on_search_change(*_):
        if filter_job["id"] is not None:
            cwin.after_cancel(filter_job["id"])
        filter_job["id"] = cwin.after(120, do_filter)

    search_var.trace_add("write", on_search_change)

    def _wait_versions():
        if not cwin.winfo_exists():
            return
        if _versions_cache_state["ready"]:
            versions_holder["list"] = list(_versions_cache_state["data"]) or ["1.20.1"]
            if not picked.get():
                picked.set(versions_holder["list"][0])
                ver_lbl.configure(text=picked.get())
            do_filter()
            return
        cwin.after(200, _wait_versions)

    status_lbl = ctk.CTkLabel(cwin, text="", font=MC_FONT, text_color=TEXT_SECONDARY, wraplength=400)
    status_lbl.pack(pady=(10, 4))
    bar = ctk.CTkProgressBar(cwin, width=380, height=12, corner_radius=0,
                              progress_color=ACCENT, mode="determinate", fg_color=STONE_DARK)
    bar.set(0)
    bar.pack(pady=4, padx=24)
    pct_lbl = ctk.CTkLabel(cwin, text="", font=MC_FONT_SMALL, text_color=TEXT_MUTED)
    pct_lbl.pack(pady=(0, 4))

    select_loader("vanilla")
    render_versions(versions_holder["list"])
    if not _versions_cache_state["ready"]:
        # лениво: тянем список версий в фоне при открытии окна установки
        threading.Thread(target=_prefetch_versions, daemon=True).start()
        cwin.after(200, _wait_versions)

    install_btn = _mc_button(cwin, text="Установить", width=380, height=48,
                              fg_color=ACCENT, hover_color=ACCENT_HOVER, font=MC_FONT_BIG)

    def do_install(force=False):
        if busy["active"]:
            return
        mc = picked.get().strip()
        if not mc:
            status_lbl.configure(text="Дождитесь загрузки списка версий", text_color=WARNING)
            return
        loader = mode_var.get()
        folder = f"{mc}-{loader}"

        if not force and clodmain.is_custom_installed(folder):
            ask = _modal(cwin, "Переустановить?", 340, 180)
            ctk.CTkLabel(ask, text="⚠", font=("Consolas", 32, "bold"), text_color=WARNING).pack(pady=(16, 4))
            ctk.CTkLabel(ask, text=f"{folder} уже установлена.",
                         font=MC_FONT, text_color=TEXT_PRIMARY).pack()
            ctk.CTkLabel(ask, text="Миры сохранятся. Переустановить?",
                         font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(pady=(0, 12))
            f = ctk.CTkFrame(ask, fg_color="transparent")
            f.pack()
            _mc_button(f, text="Отмена", command=ask.destroy, width=110, height=36,
                       fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                       text_color=TEXT_SECONDARY, font=MC_FONT_SMALL).pack(side="left", padx=4)
            _mc_button(f, text="Переустановить", command=lambda: [ask.destroy(), do_install(force=True)],
                       width=140, height=36,
                       fg_color=DANGER, hover_color=DANGER_HOVER,
                       text_color=TEXT_PRIMARY, font=MC_FONT_SMALL).pack(side="left", padx=4)
            return

        task_id = f"ui:install:{folder}:{uuid.uuid4().hex[:6]}"

        def on_progress(current, total, status_text):
            p = min(current / total, 1.0) if total > 0 else 0.0
            bar.set(p)
            pct_lbl.configure(text=f"{int(p * 100)}%", text_color=ACCENT)
            status_lbl.configure(text=status_text, text_color=TEXT_SECONDARY)

        def on_finished(success, message):
            install_btn.configure(state="normal", text="Установить")
            busy["active"] = False
            if success:
                bar.set(1)
                pct_lbl.configure(text="Готово!", text_color=SUCCESS)
                status_lbl.configure(text="Установлено!", text_color=SUCCESS)
                refresh_custom_list()
            else:
                bar.set(0)
                pct_lbl.configure(text="Ошибка", text_color=ERROR)
                status_lbl.configure(text=message, text_color=ERROR)

        task_mgr.start_task(task_id, on_progress, on_finished)

        busy["active"] = True
        install_btn.configure(state="disabled", text="Установка...")
        bar.set(0)
        pct_lbl.configure(text="0%", text_color=TEXT_MUTED)
        status_lbl.configure(text="Подготовка...", text_color=TEXT_SECONDARY)

        def worker():
            try:
                if not clodmain.is_loader_supported(mc, loader):
                    raise RuntimeError(f"Версия {mc} не поддерживается лоадером {loader.capitalize()}")
                if force:
                    # миры сохраняются в backups и вернутся после установки
                    clodmain.delete_custom(folder, keep_worlds=True)
                clodmain.install_custom(mc, loader, folder, task_id=task_id)
            except Exception as e:
                engine.event_bus.emit("task_finished", task_id=task_id, success=False, message=str(e))

        threading.Thread(target=worker, daemon=True).start()

    install_btn.configure(command=lambda: do_install(force=False))
    install_btn.pack(pady=(8, 24), padx=24)

    def on_close():
        task_mgr.cleanup()
        cwin.destroy()

    cwin.protocol("WM_DELETE_WINDOW", on_close)


# ---------- build downloader ----------

def open_build_downloader(host=None):
    clodmain.cleanup_broken()
    if host is not None:
        bwin = host
    else:
        bwin = _modal(win, "Скачать сборку", 460, 620)
        h = ctk.CTkFrame(bwin, fg_color="transparent", height=60)
        h.pack(fill="x", padx=24, pady=(20, 0))
        if _chest_img:
            ctk.CTkLabel(h, image=_chest_img, text="").pack(side="left", padx=(0, 12))
        ctk.CTkLabel(h, text="Готовые сборки", font=MC_FONT_BIG, text_color=TEXT_PRIMARY).pack(side="left")
        ctk.CTkFrame(bwin, fg_color=STONE_BORDER, height=2).pack(fill="x", padx=24, pady=(12, 16))

    engine = clodmain._get_engine()
    task_mgr = UITaskManager(engine.event_bus, bwin)
    build_tasks: dict[str, str] = {}

    busy = {"active": False}
    # лениво: стартуем из кэша, сетевую подгрузку делаем ниже через load_manifest
    local_builds = {"data": {}}
    local_loading = {"value": True}

    status_lbl = ctk.CTkLabel(bwin, text="", font=MC_FONT, text_color=TEXT_SECONDARY)
    bar = ctk.CTkProgressBar(bwin, width=380, height=12, corner_radius=0,
                              progress_color=ACCENT, mode="determinate", fg_color=STONE_DARK)
    bar.set(0)
    pct_lbl = ctk.CTkLabel(bwin, text="", font=MC_FONT_SMALL, text_color=TEXT_MUTED)

    manifest_lbl = ctk.CTkLabel(bwin, text="", font=MC_FONT_SMALL)
    manifest_lbl.pack(pady=(0, 4))

    btn_row = ctk.CTkFrame(bwin, fg_color="transparent")
    btn_row.pack(pady=(0, 8))

    refresh_btn = _mc_button(btn_row, text="🔄 Обновить список", width=180, height=32,
                              fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                              text_color=TEXT_SECONDARY, font=MC_FONT_SMALL)
    refresh_btn.pack(side="left", padx=4)

    update_all_btn = _mc_button(btn_row, text="⬆ Обновить всё", width=140, height=32,
                                 fg_color=WARNING, hover_color="#d97706",
                                 text_color=BG, font=MC_FONT_SMALL)
    update_all_btn.pack(side="left", padx=4)

    # Прогресс скачивания: упаковываем снизу ДО списка, чтобы им хватило места
    # (сверху вниз: статус, полоса, проценты)
    pct_lbl.pack(side="bottom", pady=(0, 10))
    bar.pack(side="bottom", pady=4, padx=24)
    status_lbl.pack(side="bottom", pady=(6, 0))

    rows_frame = ctk.CTkScrollableFrame(bwin, fg_color="transparent", width=400, height=280,
                                         scrollbar_button_color=STONE_BORDER, scrollbar_button_hover_color=STONE_LIGHT)
    rows_frame.pack(fill="both", expand=True, padx=20, pady=(0, 8))

    def update_status():
        if not bwin.winfo_exists():
            return
        info = clodmain.manifest_info()
        if info["online"]:
            manifest_lbl.configure(text=f"✓ Онлайн · {info['count']} сборок", text_color=SUCCESS)
        elif info["cached"]:
            age = int(info['age_seconds'] / 60) if info['age_seconds'] else "?"
            manifest_lbl.configure(text=f"⚠ Офлайн · кэш ({age} мин) · {info['count']} сборок", text_color=WARNING)
        else:
            manifest_lbl.configure(text="✗ Нет связи и нет кэша", text_color=ERROR)

    def _reset_button(btn, name):
        """Восстановить текст/цвет кнопки после ошибки."""
        if not bwin.winfo_exists():
            return
        installed = os.path.isdir(clodmain.custom_dir(name))
        has_update = installed and clodmain.is_build_update_available(name, local_builds["data"])
        if has_update:
            btn.configure(text="Обновить", fg_color=WARNING, hover_color="#d97706", state="normal")
        elif installed:
            btn.configure(text="Установлено", fg_color="#334155", hover_color="#334155", state="disabled")
        else:
            btn.configure(text="Скачать", fg_color=ACCENT, hover_color=ACCENT_HOVER, state="normal")

    def refresh_rows():
        if not bwin.winfo_exists():
            return
        for w in rows_frame.winfo_children():
            w.destroy()
        build_tasks.clear()

        builds = local_builds["data"]
        if not builds:
            if local_loading["value"]:
                for _ in range(3):
                    sk = _mc_frame(rows_frame, fg_color=BG_CARD, border_color=STONE_BORDER)
                    sk.pack(fill="x", padx=4, pady=5)
                    ctk.CTkLabel(sk, text="", height=44).pack(fill="x", padx=16)
            else:
                empty = ctk.CTkFrame(rows_frame, fg_color="transparent")
                empty.pack(pady=40)
                ctk.CTkLabel(empty, text="Нет доступных сборок", font=MC_FONT, text_color=TEXT_MUTED).pack()
            return

        for name, info in builds.items():
            if name.startswith("_"):
                continue
            row = _mc_frame(rows_frame, fg_color=BG_CARD, border_color=STONE_BORDER)
            row.pack(fill="x", padx=4, pady=5)

            left = ctk.CTkFrame(row, fg_color="transparent")
            left.pack(side="left", padx=16, pady=12)
            ctk.CTkLabel(left, text=name, font=MC_FONT, text_color=TEXT_PRIMARY).pack(anchor="w")
            desc = info.get("description", "")
            if desc:
                ctk.CTkLabel(left, text=desc, font=MC_FONT_SMALL,
                             text_color=TEXT_MUTED).pack(anchor="w")
            ver = info.get("version", "")
            if ver:
                ctk.CTkLabel(left, text=f"версия {ver}", font=MC_FONT_SMALL,
                             text_color=TEXT_MUTED).pack(anchor="w")

            installed = os.path.isdir(clodmain.custom_dir(name))
            # Передаем манифест из кэша, чтобы не делать лишний сетевой запрос в главном потоке
            has_update = installed and clodmain.is_build_update_available(name, local_builds["data"])

            if has_update:
                text, color, hover, state = "Обновить", WARNING, "#d97706", "normal"
            elif installed:
                text, color, hover, state = "Установлено", "#334155", "#334155", "disabled"
            else:
                text, color, hover, state = "Скачать", ACCENT, ACCENT_HOVER, "normal"

            btn = _mc_button(row, text=text, width=100, height=30,
                              fg_color=color, hover_color=hover, state=state,
                              text_color=TEXT_PRIMARY, font=MC_FONT_SMALL)

            if has_update:
                def make_cmd(n=name, b=btn):
                    start_build_task(n, b, "update")
                btn.configure(command=make_cmd)
            elif not installed:
                url = info.get("url", "")
                if url:
                    def make_cmd(n=name, u=url, b=btn):
                        start_build_task(n, b, "download", u)
                    btn.configure(command=make_cmd)
            btn.pack(side="right", padx=12)

        _wheel(rows_frame)

    def start_build_task(name, btn, action, url=None):
        if busy.get("active", False):
            return
        task_id = f"ui:{action}:{name}:{uuid.uuid4().hex[:6]}"
        build_tasks[name] = task_id

        def on_progress(current, total, status_text):
            p = min(current / total, 1.0) if total > 0 else 0.0
            bar.set(p)
            pct_lbl.configure(text=f"{int(p * 100)}%", text_color=ACCENT)
            status_lbl.configure(text=status_text, text_color=TEXT_SECONDARY)

        def on_finished(success, message):
            busy["active"] = False
            if not bwin.winfo_exists():
                return
            if success:
                bar.set(1)
                pct_lbl.configure(text="Готово!", text_color=SUCCESS)
                status_lbl.configure(text=message, text_color=SUCCESS)
                refresh_rows()
                refresh_custom_list()
            else:
                bar.set(0)
                pct_lbl.configure(text="Ошибка", text_color=ERROR)
                status_lbl.configure(text=message, text_color=ERROR)
                _reset_button(btn, name)

        task_mgr.start_task(task_id, on_progress, on_finished)
        busy["active"] = True
        btn.configure(state="disabled", text="0%")
        bar.set(0)
        pct_lbl.configure(text="0%", text_color=TEXT_MUTED)

        def worker():
            try:
                if action == "update":
                    clodmain.update_build(name, task_id=task_id)
                else:
                    clodmain.download_build(name, url, task_id=task_id)
            except Exception as e:
                engine.event_bus.emit("task_finished", task_id=task_id, success=False, message=str(e))

        threading.Thread(target=worker, daemon=True).start()

    def load_manifest(force=False):
        local_loading["value"] = True
        refresh_btn.configure(state="disabled", text="Загрузка...")
        refresh_rows()

        def worker():
            try:
                builds = clodmain.fetch_manifest(force=force)
                local_builds["data"] = builds
                local_loading["value"] = False
                if bwin.winfo_exists():
                    bwin.after(0, lambda: [
                        refresh_btn.configure(state="normal", text="🔄 Обновить список"),
                        update_status(),
                        refresh_rows()
                    ])
            except Exception as e:
                local_loading["value"] = False
                err_msg = str(e)
                if bwin.winfo_exists():
                    bwin.after(0, lambda m=err_msg: [
                        refresh_btn.configure(state="normal", text="🔄 Обновить список"),
                        manifest_lbl.configure(text=f"Ошибка загрузки: {m}", text_color=ERROR),
                        refresh_rows()
                    ])

        threading.Thread(target=worker, daemon=True).start()

    def update_all_builds():
        if busy.get("active", False):
            return
        builds = local_builds["data"]
        to_update = [name for name, _info in builds.items()
                     if not name.startswith("_")
                     and os.path.isdir(clodmain.custom_dir(name))
                     and clodmain.is_build_update_available(name, local_builds["data"])]
        if not to_update:
            manifest_lbl.configure(text="Все сборки актуальны", text_color=SUCCESS)
            return

        total = len(to_update)
        current_idx = [0]
        busy["active"] = True
        update_all_btn.configure(state="disabled", text="Обновление...")

        def update_next():
            if not bwin.winfo_exists():
                busy["active"] = False
                return
            if current_idx[0] >= total:
                manifest_lbl.configure(text=f"✓ Обновлено {total} сборок", text_color=SUCCESS)
                busy["active"] = False
                update_all_btn.configure(state="normal", text="⬆ Обновить всё")
                refresh_rows()
                refresh_custom_list()
                return

            name = to_update[current_idx[0]]
            current_idx[0] += 1
            task_id = f"ui:batch:{name}:{uuid.uuid4().hex[:6]}"

            def on_progress(current, dl_total, status_text):
                if not bwin.winfo_exists():
                    return
                manifest_lbl.configure(text=f"Обновление {current_idx[0]}/{total}: {name}...", text_color=WARNING)
                if dl_total > 0:
                    bar.set(min(current / dl_total, 1.0))
                    pct_lbl.configure(text=f"{int(min(current / dl_total, 1.0) * 100)}%", text_color=ACCENT)

            def on_finished(success, message):
                if not bwin.winfo_exists():
                    return
                if not success:
                    manifest_lbl.configure(text=f"Ошибка {name}: {message}", text_color=ERROR)
                bwin.after(100, update_next)

            task_mgr.start_task(task_id, on_progress, on_finished)

            def worker():
                try:
                    clodmain.update_build(name, task_id=task_id)
                except Exception as e:
                    engine.event_bus.emit("task_finished", task_id=task_id, success=False, message=str(e))

            threading.Thread(target=worker, daemon=True).start()

        update_next()

    refresh_btn.configure(command=lambda: load_manifest(force=True))
    update_all_btn.configure(command=update_all_builds)
    update_status()
    refresh_rows()
    # лениво: сетевая подгрузка манифеста при открытии экрана сборок
    load_manifest(force=False)

    def on_close():
        task_mgr.cleanup()
        bwin.destroy()

    if host is None:
        bwin.protocol("WM_DELETE_WINDOW", on_close)
    else:
        # Хаб вызовет это при своём закрытии, чтобы отписать вкладку от EventBus.
        return task_mgr.cleanup


# ---------- моды (Modrinth) ----------

def _strip_md(text: str) -> str:
    """Грубо убрать Markdown/HTML для отображения в Tk."""
    t = text or ""
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)                 # комменты
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)                 # переносы
    t = re.sub(r"</p\s*>", "\n\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)                                # html-теги
    for _ in range(3):                                           # вложенные ![..](..) / [..](..)
        t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)               # картинки ![..](..)
        t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)           # ссылки [..](..)->текст
    t = re.sub(r"\[([^\]]*)\]\[[^\]]*\]", r"\1", t)              # ссылки ref
    t = html.unescape(t)
    t = re.sub(r"^[#>\-\*\+\s]+", "", t, flags=re.M)             # заголовки/цитаты/списки
    t = re.sub(r"[*_`~]", "", t)                                 # выделение
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _short(text: str, limit: int = 70) -> str:
    """Обрезать по границе слова и добавить многоточие."""
    t = " ".join((text or "").split())
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(" ", 1)[0] or t[:limit]
    return cut.rstrip(" ,.;:-") + "…"


def _fmt_downloads(n) -> str:
    try:
        n = int(n or 0)
    except Exception:
        return "0"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}K"
    return str(n)


def _sharpen_if_upscaled(im, src_size):
    """Слегка поднять резкость, если картинку пришлось растянуть."""
    if im.width <= src_size[0] and im.height <= src_size[1]:
        return im
    alpha = im.getchannel("A") if im.mode == "RGBA" else None
    rgb = im.convert("RGB").filter(
        ImageFilter.UnsharpMask(radius=1.2, percent=150, threshold=2))
    out = rgb.convert("RGBA")
    if alpha is not None:
        out.putalpha(alpha)
    return out


def _load_remote_image(url, size, label, host, refs, key, cover=False,
                       contain=False, upscale=True, check=None, max_upscale=None):
    """Скачать картинку (PNG/WEBP/JPEG...) в потоке и повесить на label. Без блокировки UI."""
    if not url or not str(url).lower().startswith("https://"):
        return
    def worker():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Pownlauncher"})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = r.read()
            im = Image.open(io.BytesIO(data)).convert("RGBA")
            src_size = im.size
            if contain:
                # Показать картинку целиком на спокойном тёмном фоне.
                if upscale:
                    if max_upscale:
                        scale = min(size[0] / im.width, size[1] / im.height,
                                    max_upscale)
                        if scale > 1:
                            fg = im.resize(
                                (max(1, round(im.width * scale)),
                                 max(1, round(im.height * scale))), Image.LANCZOS)
                            fg = _sharpen_if_upscaled(fg, src_size)
                        else:
                            fg = im.copy()
                            fg.thumbnail(size, Image.LANCZOS)
                    else:
                        fg = ImageOps.contain(im, size, Image.LANCZOS)
                        fg = _sharpen_if_upscaled(fg, src_size)
                else:
                    # Режим 1:1 — не растягиваем, только уменьшаем большие.
                    im.thumbnail(size, Image.LANCZOS)
                    fg = im
                bg = Image.new("RGBA", size, (18, 18, 20, 255))
                bg.alpha_composite(fg, ((size[0] - fg.width) // 2,
                                        (size[1] - fg.height) // 2))
                im = bg
            elif cover:
                target_ratio = size[0] / size[1]
                img_ratio = im.width / im.height
                mismatch = max(target_ratio / img_ratio, img_ratio / target_ratio)
                if mismatch > 1.5:
                    # Очень широкая/высокая картинка: не режем её, а кладём
                    # целиком на затемнённый размытый фон того же изображения.
                    bg = ImageOps.fit(im.convert("RGB"), size, Image.LANCZOS)
                    bg = bg.filter(ImageFilter.GaussianBlur(14))
                    bg = Image.blend(bg, Image.new("RGB", size, (18, 18, 20)), 0.55).convert("RGBA")
                    fg = ImageOps.contain(im, size, Image.LANCZOS)
                    fg = _sharpen_if_upscaled(fg, src_size)
                    bg.alpha_composite(fg, ((size[0] - fg.width) // 2,
                                            (size[1] - fg.height) // 2))
                    im = bg
                else:
                    im = ImageOps.fit(im, size, Image.LANCZOS)
                    im = _sharpen_if_upscaled(im, src_size)
            else:
                # Только уменьшаем, а маленькие иконки растягиваем максимум в 2 раза.
                scale = min(size[0] / im.width, size[1] / im.height)
                if scale > 1:
                    scale = min(scale, 2.0)
                    im = im.resize((max(1, round(im.width * scale)),
                                    max(1, round(im.height * scale))), Image.LANCZOS)
                    im = _sharpen_if_upscaled(im, src_size)
                else:
                    im.thumbnail(size, Image.LANCZOS)
            img = ctk.CTkImage(im, size=im.size)
            def apply():
                try:
                    if check is not None and not check():
                        return
                    if host.winfo_exists() and label.winfo_exists():
                        # Сначала ставим новую картинку и только потом убираем
                        # ссылку на старую: иначе Tk успевает удалить её
                        # PhotoImage и падает на устаревшем имени.
                        label.configure(image=img, text="")
                        refs[key] = img
                        if key.startswith("main:"):
                            for k in list(refs):
                                if k.startswith("main:") and k != key:
                                    refs.pop(k, None)
                except Exception:
                    pass
            _safe_after(host, apply)
        except Exception:
            pass
    threading.Thread(target=worker, daemon=True).start()


# ---------- перевод описания ----------
# Цепочка переводчиков: Google (без ключа) → MyMemory (без ключа) →
# Yandex Cloud (если заданы YANDEX_TRANSLATE_API_KEY и YANDEX_FOLDER_ID) →
# локальный Argos Translate (если установлен). Кэш живёт только в памяти.

TRANSLATE_TARGET = "ru"


def _translate_http_json(url, data=None, headers=None, timeout=25):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw)


def _translate_google(text):
    body = urllib.parse.urlencode({
        "client": "gtx", "sl": "auto", "tl": TRANSLATE_TARGET,
        "dt": "t", "q": text,
    }).encode("utf-8")
    data = _translate_http_json(
        "https://translate.googleapis.com/translate_a/single",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": "Mozilla/5.0"})
    parts = data[0] if isinstance(data, list) and data else []
    out = "".join(seg[0] for seg in parts
                  if isinstance(seg, list) and seg and seg[0])
    if not out.strip():
        raise RuntimeError("Google: пустой ответ")
    return out


def _translate_mymemory(text):
    url = "https://api.mymemory.translated.net/get?" + urllib.parse.urlencode({
        "q": text, "langpair": "en|" + TRANSLATE_TARGET})
    data = _translate_http_json(url, headers={"User-Agent": "Pownlauncher"})
    if data.get("responseStatus") != 200:
        raise RuntimeError(
            f"MyMemory: {data.get('responseDetails') or data.get('responseStatus')}")
    out = html.unescape((data.get("responseData") or {}).get("translatedText") or "")
    if not out.strip():
        raise RuntimeError("MyMemory: пустой ответ")
    return out


def _translate_yandex(text):
    key = os.environ.get("YANDEX_TRANSLATE_API_KEY") or os.environ.get("YANDEX_API_KEY")
    folder = (os.environ.get("YANDEX_FOLDER_ID")
              or os.environ.get("YANDEX_TRANSLATE_FOLDER_ID"))
    if not key or not folder:
        raise RuntimeError("Yandex: не заданы ключ и folder id")
    body = json.dumps({"folderId": folder, "texts": [text],
                       "targetLanguageCode": TRANSLATE_TARGET}).encode("utf-8")
    data = _translate_http_json(
        "https://translate.api.cloud.yandex.net/translate/v2/translate",
        data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Api-Key {key}"})
    out = "".join(t.get("text", "") for t in data.get("translations") or [])
    if not out.strip():
        raise RuntimeError("Yandex: пустой ответ")
    return out


def _translate_local(text):
    try:
        # importlib, а не обычный import: PyInstaller не тащит тяжёлый
        # Argos в сборку, если он не установлен.
        argos = importlib.import_module("argostranslate.translate")
    except Exception as e:
        raise RuntimeError("локальный переводчик не установлен") from e
    out = argos.translate(text, "en", TRANSLATE_TARGET)
    if not out or not out.strip():
        raise RuntimeError("локальный переводчик: пустой ответ")
    return out


_TRANSLATORS = (_translate_google, _translate_mymemory,
                _translate_yandex, _translate_local)


def _translate_chunk(text):
    last = None
    for fn in _TRANSLATORS:
        try:
            out = fn(text)
            if out and out.strip():
                return out
        except Exception as e:
            last = e
    raise RuntimeError(f"Перевод недоступен: {last}")


def _split_for_translation(text, limit=3000):
    chunks = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n\n", 0, limit)
        if cut < limit // 3:
            cut = rest.rfind("\n", 0, limit)
        if cut < limit // 3:
            cut = rest.rfind(". ", 0, limit)
            if cut > 0:
                cut += 1
        if cut < limit // 3:
            cut = rest.rfind(" ", limit // 2, limit)
            if cut <= 0:
                cut = limit
        chunks.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        chunks.append(rest)
    return chunks


def _translate_text(text):
    parts = _split_for_translation(text)
    out = []
    for i, part in enumerate(parts):
        if part.strip():
            out.append(_translate_chunk(part))
            if i < len(parts) - 1:
                time.sleep(0.15)
        else:
            out.append(part)
    return "".join(out)


def _description_block(parent, body_text, pid, host, status_lbl,
                       translate_cache, selected_pid, height=110, font_size=14):
    """Блок «ОПИСАНИЕ» с кнопкой перевода. Кэш переводов живёт в памяти."""
    wrap = ctk.CTkFrame(parent, fg_color="transparent")
    head = ctk.CTkFrame(wrap, fg_color="transparent")
    head.pack(fill="x", pady=(2, 2))
    ctk.CTkLabel(head, text="ОПИСАНИЕ", font=MC_FONT_SMALL,
                 text_color=TEXT_MUTED, anchor="w").pack(side="left")
    trans_btn = _mc_button(head, text="🌐 Перевести", width=124, height=26,
                           fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                           text_color=TEXT_SECONDARY, font=MC_FONT_SMALL)
    trans_btn.pack(side="right")
    tb = ctk.CTkTextbox(wrap, height=height, corner_radius=0, border_width=0,
                        fg_color=BG_CARD, text_color=TEXT_PRIMARY,
                        font=("Consolas", font_size), wrap="word",
                        scrollbar_button_color=STONE_BORDER,
                        scrollbar_button_hover_color=STONE_LIGHT)
    tb.pack(fill="both", expand=True)

    state = {"text": body_text,
             "translated": translate_cache.get(pid),
             "showing": "orig", "busy": False}

    def show_body(t):
        try:
            tb.configure(state="normal")
            tb.delete("1.0", "end")
            tb.insert("1.0", t)
            tb.configure(state="disabled")
            tb.see("1.0")
        except Exception:
            pass

    def set_btn(text, enabled=True):
        try:
            if tb.winfo_exists() and trans_btn.winfo_exists():
                trans_btn.configure(text=text, state="normal" if enabled else "disabled")
        except Exception:
            pass

    def toggle_translate():
        if state["busy"] or not tb.winfo_exists():
            return
        if state["showing"] == "trans":
            state["showing"] = "orig"
            show_body(state["text"])
            set_btn("🌐 Перевести")
            return
        if state["translated"] is not None:
            state["showing"] = "trans"
            show_body(state["translated"])
            set_btn("Оригинал")
            return
        if not state["text"].strip():
            return
        state["busy"] = True
        set_btn("Перевод…", False)
        src = state["text"]

        def worker():
            try:
                translated, err = _translate_text(src), None
            except Exception as e:
                translated, err = None, str(e)

            def apply():
                if not tb.winfo_exists() or selected_pid["v"] != pid:
                    return
                state["busy"] = False
                if translated:
                    state["translated"] = translated
                    state["showing"] = "trans"
                    translate_cache[pid] = translated
                    show_body(translated)
                    set_btn("Оригинал")
                else:
                    set_btn("🌐 Перевести")
                    try:
                        status_lbl.configure(
                            text=f"Перевод недоступен: {_short(str(err or ''), 70)}",
                            text_color=WARNING)
                    except Exception:
                        pass
            _safe_after(host, apply)
        threading.Thread(target=worker, daemon=True).start()

    show_body(body_text)
    if not body_text.strip():
        set_btn("🌐 Нет описания", False)
    else:
        trans_btn.configure(command=toggle_translate)
    return wrap


def _open_gallery(parent, mod_title, gallery):
    """Окно просмотра всех картинок мода: стрелки, счётчик и миниатюры."""
    images = []
    for g in gallery or []:
        # url — превью 350 px, raw_url — оригинал в полном разрешении.
        thumb = g.get("url") or g.get("raw_url")
        full = g.get("raw_url") or thumb
        if full and str(full).lower().startswith("https://"):
            images.append((full, thumb or full,
                           g.get("title") or g.get("description") or ""))
    if not images:
        return

    gwin = _modal(parent, f"Галерея — {_short(mod_title, 50)}", 1100, 800)
    _header(gwin, "🖼", "Галерея")
    refs = {}
    current = {"i": 0, "gen": 0}

    bottom = ctk.CTkFrame(gwin, fg_color="transparent")
    bottom.pack(side="bottom", fill="x", padx=24, pady=(0, 14))
    prev_btn = _mc_button(bottom, text="‹ Назад", width=110, height=36,
                          fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                          text_color=TEXT_PRIMARY, font=MC_FONT_SMALL)
    prev_btn.pack(side="left")
    next_btn = _mc_button(bottom, text="Вперёд ›", width=110, height=36,
                          fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                          text_color=TEXT_PRIMARY, font=MC_FONT_SMALL)
    next_btn.pack(side="left", padx=(8, 0))
    counter = ctk.CTkLabel(bottom, text="", font=MC_FONT_SMALL, text_color=TEXT_MUTED)
    counter.pack(side="left", padx=14)
    close_btn = _mc_button(bottom, text="Закрыть", width=120, height=36,
                           fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                           text_color=TEXT_SECONDARY, font=MC_FONT_SMALL)
    close_btn.pack(side="right")

    thumbs = ctk.CTkScrollableFrame(gwin, orientation="horizontal", height=84,
                                    fg_color="transparent", corner_radius=0,
                                    scrollbar_button_color=STONE_BORDER,
                                    scrollbar_button_hover_color=STONE_LIGHT)
    thumbs.pack(side="bottom", fill="x", padx=24, pady=(0, 10))
    caption = ctk.CTkLabel(gwin, text="", font=MC_FONT_SMALL, text_color=TEXT_MUTED,
                           anchor="w")
    caption.pack(side="bottom", fill="x", padx=24, pady=(0, 6))

    img_frame = ctk.CTkFrame(gwin, fg_color=BG_INPUT, corner_radius=0,
                             border_width=1, border_color=STONE_BORDER)
    img_frame.pack(fill="both", expand=True, padx=24, pady=(0, 8))
    main_lbl = ctk.CTkLabel(img_frame, text="Загрузка…", font=MC_FONT_SMALL,
                            text_color=TEXT_MUTED, width=1040, height=500)
    main_lbl.pack(expand=True)

    thumb_btns = []
    for i, (_full_url, thumb_url, _cap) in enumerate(images):
        b = ctk.CTkButton(thumbs, text="", width=100, height=60, corner_radius=0,
                          fg_color=BG_CARD, hover_color=STONE_LIGHT,
                          border_width=2, border_color=STONE_BORDER,
                          command=lambda i=i: show(i))
        b.pack(side="left", padx=3, pady=3)
        _load_remote_image(thumb_url, (96, 56), b, gwin, refs, f"thumb:{i}", cover=True)
        thumb_btns.append(b)

    def show(i):
        i %= len(images)
        current["i"] = i
        current["gen"] += 1
        gen = current["gen"]
        counter.configure(text=f"{i + 1} / {len(images)}")
        caption.configure(text=_short(images[i][2], 140))
        for j, b in enumerate(thumb_btns):
            b.configure(border_color=ACCENT if j == i else STONE_BORDER)
        prev_btn.configure(state="normal" if len(images) > 1 else "disabled")
        next_btn.configure(state="normal" if len(images) > 1 else "disabled")
        main_lbl.configure(image=None, text="Загрузка…")
        _load_remote_image(images[i][0], (1040, 500), main_lbl, gwin, refs,
                           f"main:{i}", contain=True, upscale=True,
                           check=lambda: current["gen"] == gen and gwin.winfo_exists())

    def prev():
        show(current["i"] - 1)

    def next_():
        show(current["i"] + 1)

    def on_close():
        try:
            gwin.grab_release()
        except Exception:
            pass
        try:
            gwin.destroy()
        except Exception:
            pass
        try:
            parent.grab_set()
        except Exception:
            pass

    prev_btn.configure(command=prev)
    next_btn.configure(command=next_)
    close_btn.configure(command=on_close)
    gwin.bind("<Left>", lambda e: prev())
    gwin.bind("<Right>", lambda e: next_())
    gwin.bind("<Escape>", lambda e: on_close())
    gwin.protocol("WM_DELETE_WINDOW", on_close)
    show(0)
    gwin.focus_force()


# ---------- моды (Modrinth) ----------

# ---------- installed list ----------


def select_row(entry, row):
    selected_entry["data"] = entry
    clodmain.save_settings({"last_selected": entry["folder_name"]})
    for r in row_frames:
        r.configure(border_width=2, border_color=STONE_BORDER, fg_color=BG_CARD)
    row.configure(border_width=2, border_color=ACCENT, fg_color=BG_CARD_HOVER)
    label = LOADER_INFO.get(entry["loader"], {"label": entry["loader"]})["label"]
    bottom_status.configure(text=f"Выбрано: {entry['mc_version']} · {label}", text_color=SUCCESS)


def confirm_delete(entry):
    dwin = _modal(win, "Удалить версию", 420, 280)
    info = LOADER_INFO.get(entry["loader"], {"label": entry["loader"]})
    if _trash_img_big:
        ctk.CTkLabel(dwin, image=_trash_img_big, text="").pack(pady=(16, 4))
    ctk.CTkLabel(dwin, text=f"Удалить {entry['mc_version']} · {info['label']}?",
                 font=MC_FONT, text_color=TEXT_PRIMARY, wraplength=380).pack(pady=(4, 4))
    ctk.CTkLabel(dwin, text="Миры можно сохранить перед удалением.",
                 font=MC_FONT_SMALL, text_color=TEXT_MUTED, wraplength=360).pack(pady=(0, 12))

    def do_delete(keep_worlds=False):
        clodmain.delete_custom(entry["folder_name"], keep_worlds=keep_worlds)
        if selected_entry["data"] == entry:
            selected_entry["data"] = None
        dwin.destroy()
        refresh_custom_list()
        if keep_worlds:
            bottom_status.configure(text="Миры сохранены в backups/worlds/", text_color=SUCCESS)

    f = ctk.CTkFrame(dwin, fg_color="transparent")
    f.pack(pady=8)
    _mc_button(f, text="Отмена", command=dwin.destroy, width=110, height=36,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT,
               text_color=TEXT_SECONDARY, font=MC_FONT_SMALL).pack(side="left", padx=4)
    _mc_button(f, text="Сохранить миры", command=lambda: do_delete(keep_worlds=True),
               width=140, height=36, fg_color=WARNING, hover_color="#d97706",
               text_color=BG, font=MC_FONT_SMALL).pack(side="left", padx=4)
    _mc_button(f, text="Удалить все", command=lambda: do_delete(keep_worlds=False),
               width=110, height=36, fg_color=DANGER, hover_color=DANGER_HOVER,
               text_color=TEXT_PRIMARY, font=MC_FONT_SMALL).pack(side="left", padx=4)


def update_from_list(entry):
    key = entry["folder_name"]
    if updating_builds.get(key):
        return
    updating_builds[key] = True

    task_id = f"ui:list_update:{key}:{uuid.uuid4().hex[:6]}"

    def on_progress(current, total, status_text):
        bottom_status.configure(text=status_text, text_color=WARNING)

    def on_finished(success, message):
        if success:
            bottom_status.configure(text="Сборка обновлена!", text_color=SUCCESS)
            refresh_custom_list()
        else:
            bottom_status.configure(text=f"Ошибка обновления: {message}", text_color=ERROR)

    main_task_mgr.start_task(task_id, on_progress, on_finished)

    def worker():
        try:
            if not win.winfo_exists():
                return
            clodmain.update_build(key, task_id=task_id)
        except Exception as e:
            _main_engine.event_bus.emit("task_finished", task_id=task_id, success=False, message=str(e))
        finally:
            updating_builds[key] = False

    threading.Thread(target=worker, daemon=True).start()


def refresh_custom_list():
    global row_frames
    for widget in custom_list_frame.winfo_children():
        widget.destroy()
    row_frames = []

    entries = clodmain.list_installed()

    row_h = 70
    new_height = min(460, max(140, len(entries) * row_h + 20))
    custom_list_frame.configure(height=new_height)

    if not entries:
        empty = ctk.CTkFrame(custom_list_frame, fg_color="transparent")
        empty.pack(pady=40)
        if _chest_big:
            ctk.CTkLabel(empty, image=_chest_big, text="").pack()
        ctk.CTkLabel(empty, text="Пока ничего не установлено",
                     text_color=TEXT_MUTED, font=MC_FONT).pack(pady=(12, 4))
        ctk.CTkLabel(empty, text="Нажмите «+ Установить версию» вверху",
                     text_color=TEXT_MUTED, font=MC_FONT_SMALL).pack()
        return

    for entry in entries:
        row = _mc_frame(custom_list_frame, fg_color=BG_CARD, border_color=STONE_BORDER)
        row.pack(fill="x", pady=5, padx=4)
        row_frames.append(row)

        info = LOADER_INFO.get(entry["loader"], {"label": entry["loader"],
                                                   "color": TEXT_SECONDARY, "bg": BG_CARD})

        left = ctk.CTkFrame(row, fg_color="transparent")
        left.pack(side="left", padx=16, pady=12)

        display = entry.get("display_name") or entry["mc_version"]
        title_lbl = ctk.CTkLabel(left, text=display,
                                  font=("Consolas", 15, "bold"), text_color=TEXT_PRIMARY)
        title_lbl.pack(side="left")

        badge = ctk.CTkLabel(left, text=info["label"], font=MC_FONT_SMALL,
                              fg_color=info["bg"], text_color=info["color"],
                              corner_radius=0, width=60, height=22)
        badge.pack(side="left", padx=(12, 0))

        if entry["loader"] == "build" and entry.get("update_available"):
            ctk.CTkLabel(left, text="есть обновление", font=MC_FONT_SMALL,
                         text_color=WARNING).pack(side="left", padx=(10, 0))

        # Статистика игры
        play_time = entry.get("play_time_minutes", 0)
        if play_time <= 0:
            time_str = "0 мин"
        elif play_time < 60:
            time_str = f"{play_time} мин"
        elif play_time < 1440:
            time_str = f"{play_time // 60} ч"
        else:
            time_str = f"{play_time // 1440} д"
        ctk.CTkLabel(left, text=f"· {time_str}", font=MC_FONT_SMALL,
                     text_color=TEXT_MUTED).pack(side="left", padx=(6, 0))

        for widget in (row, left, title_lbl, badge):
            widget.bind("<Button-1>", lambda e, en=entry, r=row: select_row(en, r))

        ctk.CTkButton(row, image=_trash_img, text="" if _trash_img else "✕", width=32, height=28, corner_radius=0,
                      fg_color="transparent", hover_color=STONE_DARK,
                      command=lambda e=entry: confirm_delete(e)).pack(side="right", padx=(4, 14))
        _mc_button(row, text="Папка", width=70, height=28,
                   fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                   text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
                   command=lambda e=entry: clodmain.open_instance_folder_path(clodmain.custom_dir(e["folder_name"]))).pack(side="right", padx=4)
        _mc_button(row, text="🧩 Контент", width=100, height=28,
                   fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                   text_color=TEXT_PRIMARY, font=MC_FONT_SMALL,
                   command=lambda e=entry: open_content_hub(e)).pack(side="right", padx=4)
        if entry["loader"] == "build" and entry.get("update_available"):
            _mc_button(row, text="Обновить", width=80, height=28,
                       fg_color=WARNING, hover_color="#d97706",
                       text_color=TEXT_PRIMARY, font=MC_FONT_SMALL,
                       command=lambda e=entry: update_from_list(e)).pack(side="right", padx=4)

    _wheel(custom_list_frame)

    last = settings.get("last_selected", "")
    if len(entries) == 1:
        select_row(entries[0], row_frames[0])
    elif last and row_frames:
        for i, e in enumerate(entries):
            if e["folder_name"] == last:
                select_row(e, row_frames[i])
                break
        else:
            select_row(entries[0], row_frames[0])
    elif row_frames:
        select_row(entries[0], row_frames[0])


# БЛОКИРОВКА ПОВТОРНОГО ЗАПУСКА + СТАТУСЫ
overlay_process = {"popen": None}


def _overlay_state_path() -> str:
    return os.path.join(os.path.dirname(clodmain.LOG_PATH), "overlay_state.json")


def _overlay_command(game_pid: int) -> list[str] | None:
    """Команда запуска оверлея (или None, если он выключен/не установлен)."""
    cfg = _overlay_cfg()
    if not cfg["enabled"]:
        return None
    here = os.path.dirname(os.path.abspath(__file__))
    if getattr(sys, "frozen", False):
        base = os.path.dirname(os.path.abspath(sys.executable))
        exe = None
        # onefile рядом с лаунчером или onedir (PownlauncherOverlay/…)
        for sub, fname in (("", "PownlauncherOverlay.exe"), ("", "PownlauncherOverlay"),
                           ("overlay", "PownlauncherOverlay.exe"),
                           ("overlay", "PownlauncherOverlay"),
                           ("PownlauncherOverlay", "PownlauncherOverlay.exe"),
                           ("PownlauncherOverlay", "PownlauncherOverlay")):
            p = os.path.join(base, sub, fname) if sub else os.path.join(base, fname)
            if os.path.isfile(p):
                exe = p
                break
        if exe is None:
            return None
        cmd = [exe]
    else:
        entry = os.path.join(here, "overlay.py")
        if not os.path.isfile(entry):
            return None
        cmd = [sys.executable, entry]
    cmd += ["--game-pid", str(game_pid),
            "--hotkey", cfg["hotkey"],
            "--opacity", str(cfg["opacity"]),
            "--state", _overlay_state_path()]
    return cmd


def _start_overlay(game_pid: int):
    """Запустить оверлей рядом с игрой (в отдельном процессе)."""
    _stop_overlay()
    cmd = _overlay_command(game_pid)
    if not cmd:
        return None
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # LD_PRELOAD (нативный оверлей) не должен попадать в Qt-оверлей:
    # он перехватывает GL и ломает отрисовку QtWebEngine.
    env = dict(os.environ)
    env.pop("LD_PRELOAD", None)
    try:
        popen = subprocess.Popen(cmd, cwd=os.path.dirname(clodmain.LOG_PATH) or None,
                                 env=env, **kwargs)
    except Exception as e:
        msg = f"Оверлей не запустился: {_short(str(e), 60)}"
        win.after(0, lambda m=msg: bottom_status.configure(text=m, text_color=WARNING))
        return None
    overlay_process["popen"] = popen
    return popen


def _stop_overlay():
    popen = overlay_process["popen"]
    overlay_process["popen"] = None
    if popen is not None and popen.poll() is None:
        try:
            popen.terminate()
        except Exception:
            pass


def play_selected():
    entry = selected_entry["data"]
    if not entry:
        bottom_status.configure(text="Сначала выберите версию из списка", text_color=ERROR)
        return
    if not clodmain.is_valid_username(username):
        bottom_status.configure(text="Некорректный ник! Откройте профиль.", text_color=ERROR)
        return

    if running_process["popen"] is not None and running_process["popen"].poll() is None:
        bottom_status.configure(text="Minecraft уже запущен!", text_color=WARNING)
        return
    if launching["active"]:
        bottom_status.configure(text="Запуск уже выполняется...", text_color=WARNING)
        return
    launching["active"] = True

    def worker():
        win.after(0, lambda: bottom_status.configure(text="Запуск...", text_color=WARNING))
        start_time = time.time()
        try:
            cfg = _overlay_cfg()
            if cfg["enabled"] and cfg["windowed"]:
                _force_windowed(entry["folder_name"],
                                max(1024, win.winfo_screenwidth() - 120),
                                max(640, win.winfo_screenheight() - 160))
            proc = clodmain.launch_custom(entry["folder_name"], entry["mc_version"], entry["loader"], username, ram_gb)
            running_process["popen"] = proc
            launching["active"] = False
            win.after(0, lambda: bottom_status.configure(text="Minecraft запущен", text_color=SUCCESS))
            _start_overlay(proc.pid)
            proc.wait()
            code = proc.returncode
            elapsed = int((time.time() - start_time) / 60)
            if elapsed > 0:
                clodmain.add_play_time(entry["folder_name"], elapsed)
            win.after(0, lambda: bottom_status.configure(text="Minecraft закрыт", text_color=TEXT_MUTED))
            win.after(0, refresh_custom_list)
            if code not in (0, None):
                # Краш при запуске: если игра пишет о нехватке обязательных
                # зависимостей, предложим доустановить их с Modrinth.
                try:
                    missing = clodmain.find_missing_dependencies(
                        entry["folder_name"], since=start_time)
                except Exception:
                    missing = []
                if missing:
                    e = dict(entry)
                    win.after(0, lambda m=missing, en=e: open_missing_deps(en, m))
        except Exception as e:
            err_msg = str(e)
            win.after(0, lambda m=err_msg: bottom_status.configure(text=f"Ошибка: {m}", text_color=ERROR))
        finally:
            _stop_overlay()
            running_process["popen"] = None
            launching["active"] = False

    threading.Thread(target=worker, daemon=True).start()


# ---------- контент (Modrinth) ----------

CONTENT_TITLES = {"mod": "Моды", "resourcepack": "Ресурспаки", "shader": "Шейдеры",
                  "datapack": "Датапаки", "map": "Карты"}
CONTENT_ICONS = {"mod": "🧩", "resourcepack": "🎨", "shader": "✨",
                 "datapack": "📜", "map": "🗺"}


def open_content_browser(kind, host=None, entry=None):
    """Каталог Modrinth (моды/паки/датапаки/карты) в общем интерфейсе."""
    ktitle = CONTENT_TITLES.get(kind, kind)
    kicon = CONTENT_ICONS.get(kind, "📦")
    is_mod = kind == "mod"
    is_map = kind == "map"
    store_kind = kind
    entry = entry if entry is not None else selected_entry["data"]
    name = entry["folder_name"] if entry else None
    mc = entry.get("mc_version", "") if entry else ""
    loader = (entry.get("loader") or "vanilla").lower() if entry else "vanilla"
    disp = (entry.get("display_name") or mc or name) if entry else "версия не выбрана"
    # «Карты» на Modrinth - это сборки (.mrpack), они ставятся отдельным
    # экземпляром; без выбранной версии панель установленного тоже не нужна.
    show_side = not is_map and entry is not None

    # Один интерфейс для всех типов контента: различаются только папка
    # и способ скачивания.
    if is_mod:
        def list_installed():
            return clodmain.list_mods(name)

        def remove_installed(fn):
            return clodmain.remove_mod(name, fn)

        def open_folder():
            return clodmain.open_mods_folder(name)
        installed_title = "МОИ МОДЫ"
        folder_text = "📁 Папка модов"
    elif show_side:
        def list_installed():
            return clodmain.list_content(name, store_kind)

        def remove_installed(fn):
            return clodmain.remove_content(name, store_kind, fn)

        def open_folder():
            return clodmain.open_content_folder(name, store_kind)
        installed_title = "УСТАНОВЛЕННЫЕ"
        folder_text = "📁 Папка"

    if host is not None:
        cwin = host
        hdr = ctk.CTkFrame(cwin, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(10, 0))
    else:
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        mw = min(1280, max(1040, sw - 160))
        mh = min(980, max(700, sh - 100))
        cwin = _modal(win, f"{ktitle} — {disp}", mw, mh)
        cwin.resizable(True, True)
        cwin.minsize(1040, 680)
        hdr = _header(cwin, kicon, f"{ktitle} (Modrinth)", compact=True)
    search_btn = _mc_button(hdr, text="Найти", width=100, height=34,
                            fg_color=ACCENT, hover_color=ACCENT_HOVER,
                            font=MC_FONT_SMALL)
    search_btn.pack(side="right")
    search_entry = _mc_entry(hdr, width=300, height=34,
                             placeholder_text="Поиск на Modrinth…",
                             placeholder_text_color=TEXT_MUTED)
    search_entry.pack(side="right", padx=(8, 0))

    # Фильтры карт (категории/сортировка/open-source). Только для вкладки «Карты».
    map_filter = {"cats": [], "open": False, "sort": "relevance",
                  "chips": {}, "sort_btns": {}, "open_var": None}
    # Карты на Modrinth - только сборки, поэтому категории модпаков.
    MAP_CATEGORIES = (("adventure", "Приключения"), ("challenging", "Сложные"),
                      ("combat", "Бой"), ("quests", "Квесты"),
                      ("multiplayer", "Мультиплеер"), ("magic", "Магия"),
                      ("technology", "Технологии"), ("optimization", "Оптимизация"),
                      ("kitchen-sink", "Всё сразу"), ("lightweight", "Лёгкие"))
    MAP_SORTS = (("relevance", "По релевантности"), ("downloads", "По скачиваниям"),
                 ("follows", "По подписчикам"), ("newest", "Новые"),
                 ("updated", "Обновлённые"))

    if is_map:
        # У Modrinth нет типа «карта»: карты - это сборки (.mrpack).
        map_filter["open_var"] = ctk.BooleanVar(value=False)

        def on_open_source():
            map_filter["open"] = bool(map_filter["open_var"].get())
            _reset()

        def paint_sort():
            for key, b in map_filter["sort_btns"].items():
                on = key == map_filter["sort"]
                b.configure(fg_color=ACCENT if on else STONE_DARK,
                            hover_color=ACCENT_HOVER if on else STONE_LIGHT)

        def set_sort(key):
            if map_filter["sort"] == key:
                return
            map_filter["sort"] = key
            paint_sort()
            _reset()

        chips_row = ctk.CTkFrame(cwin, fg_color="transparent")
        chips_row.pack(fill="x", padx=24, pady=(6, 0))
        chips = ctk.CTkScrollableFrame(chips_row, orientation="horizontal", height=40,
                                       fg_color="transparent",
                                       scrollbar_fg_color="transparent",
                                       scrollbar_button_color=STONE_BORDER,
                                       scrollbar_button_hover_color=STONE_LIGHT)
        chips.pack(side="left", fill="x", expand=True)

        def paint_chip(key):
            b = map_filter["chips"].get(key)
            if b is None:
                return
            on = key in map_filter["cats"]
            b.configure(fg_color=ACCENT if on else STONE_DARK,
                        hover_color=ACCENT_HOVER if on else STONE_LIGHT)

        for key, label in MAP_CATEGORIES:
            b = _mc_button(chips, text=label, width=118, height=26,
                           fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                           text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
                           command=lambda k=key: toggle_cat(k))
            b.pack(side="left", padx=(0, 6), pady=4)
            map_filter["chips"][key] = b

        def toggle_cat(key):
            if key in map_filter["cats"]:
                map_filter["cats"].remove(key)
            else:
                map_filter["cats"].append(key)
            paint_chip(key)
            _reset()

        def reset_filters():
            map_filter["cats"].clear()
            map_filter["open"] = False
            map_filter["open_var"].set(False)
            map_filter["sort"] = "relevance"
            paint_sort()
            for key in map_filter["chips"]:
                paint_chip(key)
            _reset()

        _mc_button(chips_row, text="Сбросить фильтры", width=160, height=30,
                   fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                   text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
                   command=reset_filters).pack(side="right", padx=(8, 0))
        ctk.CTkCheckBox(chips_row, text="Open source", variable=map_filter["open_var"],
                        command=on_open_source, font=MC_FONT_SMALL,
                        text_color=TEXT_SECONDARY, fg_color=ACCENT,
                        hover_color=ACCENT_HOVER, checkbox_width=18,
                        checkbox_height=18, corner_radius=0,
                        border_width=2).pack(side="right", padx=(8, 0))
        search_entry.insert(0, "map")

    engine = clodmain._get_engine()
    task_mgr = UITaskManager(engine.event_bus, cwin)
    busy = {"active": False, "task_id": None}
    img_refs = {}
    project_cache = {}
    translate_cache = {}
    selected_pid = {"v": None}

    status_row = ctk.CTkFrame(cwin, fg_color="transparent")
    status_lbl = ctk.CTkLabel(status_row, text="", font=MC_FONT_SMALL,
                             text_color=TEXT_SECONDARY, anchor="w")
    cancel_btn = _mc_button(status_row, text="✕ Отмена", width=90, height=24,
                           fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                           text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
                           state="disabled", command=lambda: cancel_current())
    bar = ctk.CTkProgressBar(cwin, height=6, corner_radius=0, progress_color=ACCENT,
                             mode="determinate", fg_color=STONE_DARK)
    bar.set(0)
    bar.pack(side="bottom", fill="x", padx=24, pady=(2, 12))
    status_row.pack(side="bottom", fill="x", padx=24)
    status_lbl.pack(side="left", fill="x", expand=True)
    cancel_btn.pack(side="right")
    if store_kind == "datapack":
        status_lbl.configure(
            text="Датапаки: папка datapacks/ версии; для мира — saves/<мир>/datapacks",
            text_color=TEXT_MUTED)

    body = ctk.CTkFrame(cwin, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=24, pady=(8, 6))
    body.grid_rowconfigure(0, weight=1)
    if show_side:
        body.grid_columnconfigure(0, weight=0, minsize=260)
        body.grid_columnconfigure(1, weight=1)
    else:
        body.grid_columnconfigure(0, weight=1)

    # слева: уже установленное (для карт-сборок не нужно)
    if show_side:
        side = ctk.CTkFrame(body, fg_color=BG_INPUT, corner_radius=0,
                           border_width=1, border_color=STONE_BORDER)
        side.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        side.grid_rowconfigure(2, weight=1)
        side.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(side, text=f"{mc} · {loader}", font=MC_FONT,
                     text_color=TEXT_PRIMARY, anchor="w").grid(
            row=0, column=0, sticky="w", padx=10, pady=(10, 2))
        side_head = ctk.CTkFrame(side, fg_color="transparent")
        side_head.grid(row=1, column=0, sticky="ew", padx=8, pady=(4, 4))
        installed_count = ctk.CTkLabel(side_head, text=installed_title,
                                       font=MC_FONT_SMALL, text_color=TEXT_MUTED)
        installed_count.pack(side="left")
        _mc_button(side_head, text=folder_text, width=110, height=26, fg_color=STONE_DARK,
                   hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
                   command=open_folder).pack(side="right")
        installed = ctk.CTkScrollableFrame(side, fg_color="transparent",
                                          scrollbar_button_color=STONE_BORDER,
                                          scrollbar_button_hover_color=STONE_LIGHT)
        installed.grid(row=2, column=0, sticky="nsew", padx=4, pady=(0, 4))

    # справа: витрина выбранного + результаты Modrinth
    main = ctk.CTkFrame(body, fg_color="transparent")
    main.grid(row=0, column=1 if show_side else 0, sticky="nsew")
    main.grid_columnconfigure(0, weight=1)
    main.grid_rowconfigure(1, weight=1)

    hero = ctk.CTkFrame(main, fg_color=BG_INPUT, corner_radius=0,
                       border_width=1, border_color=STONE_BORDER)
    hero.grid(row=0, column=0, sticky="ew", pady=(0, 10))

    right = ctk.CTkFrame(main, fg_color=BG_INPUT, corner_radius=0,
                        border_width=1, border_color=STONE_BORDER)
    right.grid(row=1, column=0, sticky="nsew")
    right.grid_rowconfigure(1, weight=1, minsize=190)
    right.grid_columnconfigure(0, weight=1)
    res_head = ctk.CTkFrame(right, fg_color="transparent")
    res_head.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 4))
    ctk.CTkLabel(res_head, text="РЕЗУЛЬТАТЫ", font=MC_FONT_SMALL,
                 text_color=TEXT_MUTED).pack(side="left")
    if is_map:
        # Сортировка - рядом с результатами, обычными кнопками (без попапа,
        # который у CTkOptionMenu открывался в левом верхнем углу).
        for key, label in reversed(MAP_SORTS):
            b = _mc_button(res_head, text=label, width=104, height=24,
                           fg_color=ACCENT if key == map_filter["sort"] else STONE_DARK,
                           hover_color=(ACCENT_HOVER if key == map_filter["sort"]
                                        else STONE_LIGHT),
                           text_color=TEXT_PRIMARY, font=MC_FONT_SMALL,
                           command=lambda k=key: set_sort(k))
            b.pack(side="right", padx=(4, 0))
            map_filter["sort_btns"][key] = b
    results = ctk.CTkScrollableFrame(right, fg_color="transparent",
                                    scrollbar_button_color=STONE_BORDER,
                                    scrollbar_button_hover_color=STONE_LIGHT)
    results.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))

    PER_PAGE = 20
    feed = {"offset": 0, "items": [], "loading": False, "done": False,
            "query": "", "index": "downloads", "gen": 0, "foot": None,
            "cats": [], "open": False}
    result_btns = {}
    installed_ids = {"v": set()}

    def refresh_installed():
        if not show_side or not cwin.winfo_exists():
            return
        for w in installed.winfo_children():
            w.destroy()
        items = list_installed()
        installed_ids["v"] = {m.get("project_id") for m in items if m.get("project_id")}
        installed_count.configure(text=f"{installed_title} ({len(items)})" if items
                                  else installed_title)
        if not items:
            ctk.CTkLabel(installed, text="Пока ничего нет.", font=MC_FONT_SMALL,
                         text_color=TEXT_MUTED, justify="left").pack(anchor="w", padx=6, pady=8)
            return
        for m in items:
            row = ctk.CTkFrame(installed, fg_color=BG_CARD, corner_radius=0,
                               border_width=1, border_color=STONE_BORDER)
            row.pack(fill="x", padx=2, pady=3)
            txt = m["filename"]
            if m.get("version_number"):
                txt += f"\n{m['version_number']}"
            lbl = ctk.CTkLabel(row, text=txt, font=MC_FONT_SMALL, text_color=TEXT_PRIMARY,
                               anchor="w", justify="left", wraplength=170)
            lbl.pack(side="left", padx=8, pady=5, fill="x", expand=True)
            if m.get("project_id"):
                hit = {"project_id": m["project_id"],
                       "title": m.get("name") or m["filename"]}
                for w in (row, lbl):
                    w.bind("<Button-1>", lambda e, h=hit: select_item(h))
                    try:
                        w.configure(cursor="hand2")
                    except Exception:
                        pass
            _mc_button(row, text="✕", width=28, height=24, fg_color=DANGER,
                       hover_color=DANGER_HOVER, font=MC_FONT_SMALL,
                       command=lambda fn=m["filename"]: [remove_installed(fn),
                                                         refresh_installed()]
                       ).pack(side="right", padx=6, pady=4)
        _wheel(installed)

    # ---------- витрина выбранного пака ----------

    def _swap_hero(new):
        old = [w for w in hero.winfo_children() if w is not new]
        hero.grid_columnconfigure(0, weight=1)
        hero.grid_rowconfigure(0, weight=1)
        new.grid(row=0, column=0, sticky="nsew")
        hero.update_idletasks()
        for w in old:
            w.destroy()

    def render_hero_placeholder(text):
        content = ctk.CTkFrame(hero, fg_color="transparent")
        ctk.CTkLabel(content, text=kicon, font=("Consolas", 36, "bold")).pack(pady=(30, 4))
        ctk.CTkLabel(content, text=text, font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(pady=(0, 20))
        _swap_hero(content)

    def render_hero(hit, proj=None):
        if not cwin.winfo_exists():
            return
        content = ctk.CTkFrame(hero, fg_color="transparent")
        pid = hit.get("project_id") or hit.get("slug")
        data = proj or hit
        title = data.get("title") or hit.get("title") or pid
        desc = _short(data.get("description") or hit.get("description") or "", 74)
        cats = data.get("categories") or hit.get("categories") or []
        dl = data.get("downloads") or hit.get("downloads") or 0
        gallery = (proj or {}).get("gallery") or []
        img_url = None
        if gallery:
            g0 = gallery[0]
            img_url = g0.get("raw_url") or g0.get("url")
        if not img_url:
            img_url = hit.get("icon_url")

        content.grid_columnconfigure(0, weight=0)
        content.grid_columnconfigure(1, weight=1)
        content.grid_rowconfigure(0, weight=1)

        img_col = ctk.CTkFrame(content, fg_color="transparent", width=400, height=255)
        img_col.grid(row=0, column=0, padx=(10, 14), pady=8, sticky="n")
        img_col.grid_propagate(False)
        img_lbl = ctk.CTkLabel(img_col, text="", width=400, height=225)
        img_lbl.pack()
        _load_remote_image(img_url, (400, 225), img_lbl, cwin, img_refs,
                           f"hero:res:{pid}", cover=bool(gallery),
                           contain=not gallery, max_upscale=2 if not gallery else None)
        if gallery:
            hint_text = f"🖼 Все картинки ({len(gallery)})"
            hint_color = ACCENT
            hint_cmd = lambda: _open_gallery(cwin, title, gallery)
        else:
            hint_text = "🖼 Скриншотов нет"
            hint_color = TEXT_MUTED
            hint_cmd = None
        hint = ctk.CTkButton(img_col, text=hint_text,
                             font=MC_FONT_SMALL, text_color=hint_color,
                             fg_color="transparent", hover_color=BG_CARD,
                             border_width=0, corner_radius=0,
                             height=24, width=200, command=hint_cmd,
                             state="normal" if gallery else "disabled")
        hint.pack(pady=(2, 0))
        if gallery:
            img_lbl.configure(cursor="hand2")
            img_lbl.bind("<Button-1>", lambda e: _open_gallery(cwin, title, gallery))

        info = ctk.CTkFrame(content, fg_color="transparent")
        info.grid(row=0, column=1, sticky="nsew", padx=(0, 12), pady=8)
        title_lbl = ctk.CTkLabel(info, text=_short(title, 60), height=44,
                                 font=("Consolas", 17, "bold"),
                                 text_color=TEXT_PRIMARY, anchor="w", justify="left",
                                 wraplength=380)
        title_lbl.pack(anchor="w", fill="x")

        def _fit_text(event):
            title_lbl.configure(wraplength=max(220, event.width - 8))
        info.bind("<Configure>", _fit_text)
        meta = f"⬇ {_fmt_downloads(dl)}"
        if cats:
            meta += "  ·  " + ", ".join(map(str, cats[:4]))
        ctk.CTkLabel(info, text=meta, font=MC_FONT_SMALL, text_color=TEXT_MUTED,
                     anchor="w").pack(anchor="w", pady=(0, 6))

        acts = ctk.CTkFrame(info, fg_color="transparent")
        acts.pack(fill="x", pady=(0, 6))
        _mc_button(acts, text="⬇ Скачать", width=140, height=34, fg_color=ACCENT,
                   hover_color=ACCENT_HOVER, font=MC_FONT_SMALL,
                   command=lambda h=hit: start_download(h)).pack(side="left", padx=(0, 8))
        if is_map:
            page_kind = "modpack"
        else:
            page_kind = {"mod": "mod", "shader": "shader",
                         "datapack": "datapack"}.get(kind, "resourcepack")
        page = f"https://modrinth.com/{page_kind}/{data.get('slug') or hit.get('slug') or pid}"
        _mc_button(acts, text="Открыть на Modrinth", width=170, height=34,
                   fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY,
                   font=MC_FONT_SMALL, command=lambda u=page: webbrowser.open(u)).pack(side="left")

        body_text = (_strip_md((proj or {}).get("body") or "") or desc)[:6000]
        _description_block(info, body_text, pid, cwin, status_lbl,
                            translate_cache, selected_pid,
                            height=96, font_size=13).pack(fill="both", expand=True)
        _swap_hero(content)
        for k in list(img_refs):
            if k.startswith("hero:res:") and k != f"hero:res:{pid}":
                img_refs.pop(k, None)

    def select_item(hit):
        pid = hit.get("project_id") or hit.get("slug")
        if not pid:
            return
        selected_pid["v"] = pid
        highlight(pid)
        cached = project_cache.get(pid)
        render_hero(hit, cached)
        if cached:
            return

        def worker():
            try:
                p = clodmain.modrinth_project(pid)
                project_cache[pid] = p
                if selected_pid["v"] != pid:
                    return

                def apply():
                    if cwin.winfo_exists():
                        render_hero(hit, p)
                _safe_after(cwin, apply)
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def on_progress(current, total, status_text):
        bar.set(min(current / total, 1.0) if total else 0)
        status_lbl.configure(text=status_text, text_color=TEXT_SECONDARY)

    def on_finished(success, message):
        busy["active"] = False
        busy["task_id"] = None
        if not cwin.winfo_exists():
            return
        cancel_btn.configure(state="disabled")
        if success:
            status_lbl.configure(text=message, text_color=SUCCESS)
            refresh_installed()
            if is_map:
                # Карта-сборка ставится как отдельная версия в главном списке.
                refresh_custom_list()
            for pid, b in result_btns.items():
                if pid in installed_ids["v"]:
                    try:
                        b.configure(text="✓", fg_color=STONE_DARK,
                                    hover_color=STONE_DARK, state="disabled")
                    except Exception:
                        pass
        else:
            status_lbl.configure(text=f"Ошибка: {message}", text_color=ERROR)
        bar.set(1 if success else 0)

    def cancel_current():
        tid = busy.get("task_id")
        if not tid:
            return
        if clodmain.cancel_download(tid):
            cancel_btn.configure(state="disabled")
            status_lbl.configure(text="Отмена…", text_color=WARNING)

    def start_download(hit):
        if not entry:
            status_lbl.configure(text="Сначала выберите версию в списке слева",
                                 text_color=WARNING)
            return
        if busy["active"] or not cwin.winfo_exists():
            return
        pid = hit.get("project_id") or hit.get("slug")
        if not pid:
            return
        busy["active"] = True
        task_id = f"ui:{kind}:{name}:{uuid.uuid4().hex[:6]}"
        busy["task_id"] = task_id
        cancel_btn.configure(state="normal")
        task_mgr.start_task(task_id, on_progress, on_finished)
        bar.set(0)
        status_lbl.configure(text="Качаю…", text_color=TEXT_SECONDARY)

        def worker():
            try:
                if is_map:
                    clodmain.install_modpack_project(pid, task_id=task_id)
                elif is_mod:
                    clodmain.download_modrinth(name, pid, loader=loader,
                                               mc=mc, task_id=task_id)
                else:
                    clodmain.download_modrinth_content(name, pid, store_kind,
                                                       mc=mc or None, task_id=task_id)
            except Exception as e:
                engine.event_bus.emit("task_finished", task_id=task_id,
                                      success=False, message=str(e))
        threading.Thread(target=worker, daemon=True).start()

    def _footer(text=None):
        if feed["foot"] is not None:
            try:
                feed["foot"].destroy()
            except Exception:
                pass
            feed["foot"] = None
        if text:
            lbl = ctk.CTkLabel(results, text=text, font=MC_FONT_SMALL,
                               text_color=TEXT_MUTED, anchor="w")
            lbl.pack(fill="x", padx=6, pady=6)
            feed["foot"] = lbl

    def _maybe_load():
        if not cwin.winfo_exists() or feed["loading"] or feed["done"]:
            return
        try:
            _first, last = results._parent_canvas.yview()
        except Exception:
            return
        if last >= 0.995:
            _load_more()

    def highlight(pid):
        for row in results.winfo_children():
            try:
                row.configure(border_color=ACCENT if getattr(row, "_pid", None) == pid
                              else STONE_BORDER)
            except Exception:
                pass

    def _add(hits):
        _footer(None)
        start = feed["offset"]
        if not hits:
            feed["done"] = True
            if not feed["items"]:
                ctk.CTkLabel(results, text=f"Ничего не найдено · {mc} · Modrinth",
                             font=MC_FONT_SMALL, text_color=TEXT_MUTED,
                             wraplength=500, justify="left").pack(anchor="w", padx=6, pady=10)
            return
        for i, h in enumerate(hits):
            pid = h.get("project_id") or h.get("slug")
            row = ctk.CTkFrame(results, fg_color=BG_CARD, corner_radius=0,
                               border_width=1, border_color=STONE_BORDER)
            row.pack(fill="x", padx=2, pady=2)
            row._pid = pid
            icon = ctk.CTkLabel(row, text="", width=30, height=30)
            icon.pack(side="left", padx=(6, 6), pady=4)
            _load_remote_image(h.get("icon_url"), (30, 30), icon, cwin, img_refs,
                               f"row:res:{start + i}")
            box = ctk.CTkFrame(row, fg_color="transparent")
            box.pack(side="left", fill="x", expand=True, pady=3)
            title_lbl = ctk.CTkLabel(box, text=_short(h.get("title") or h.get("slug") or pid, 44),
                                    font=MC_FONT_SMALL, text_color=TEXT_PRIMARY,
                                    anchor="w")
            title_lbl.pack(anchor="w")
            dl_text = f"⬇ {_fmt_downloads(h.get('downloads'))}"
            if is_map:
                dl_text += "  ·  сборка"
            dl_lbl = ctk.CTkLabel(box, text=dl_text,
                                 font=MC_FONT_SMALL, text_color=TEXT_MUTED,
                                 anchor="w")
            dl_lbl.pack(anchor="w")
            btn = _mc_button(row, text="⬇", width=48, height=28, fg_color=ACCENT,
                             hover_color=ACCENT_HOVER, font=MC_FONT_SMALL,
                             command=lambda h=h: start_download(h))
            btn.pack(side="right", padx=6)
            if pid:
                result_btns[pid] = btn
                if pid in installed_ids["v"]:
                    btn.configure(text="✓", fg_color=STONE_DARK,
                                  hover_color=STONE_DARK, state="disabled")
            for w in (row, icon, box, title_lbl, dl_lbl):
                w.bind("<Button-1>", lambda e, h=h: select_item(h))
        if start == 0 and not selected_pid["v"]:
            select_item(hits[0])
        highlight(selected_pid["v"])
        feed["items"].extend(hits)
        feed["offset"] += len(hits)
        if len(hits) < PER_PAGE:
            feed["done"] = True
        _wheel(results, on_scroll=_maybe_load)
        if not feed["done"]:
            cwin.after(60, _maybe_load)

    def _load_more():
        if feed["loading"] or feed["done"] or not cwin.winfo_exists():
            return
        feed["loading"] = True
        gen = feed["gen"]
        q, index, offset = feed["query"], feed["index"], feed["offset"]
        cats, open_source = list(feed["cats"]), feed["open"]
        _footer("Загрузка…")

        def worker():
            err = None
            try:
                mod_loader = loader if is_mod and loader in getattr(
                    clodmain, "MOD_LOADERS", ()) else None
                project_type = "modpack" if is_map else kind
                # Карта-сборка ставится в новую версию со своим Minecraft,
                # поэтому версию текущего экземпляра не фильтруем.
                search_mc = None if is_map else (mc or None)
                hits = clodmain.search_mods_modrinth(
                    q, loader=mod_loader, mc=search_mc,
                    limit=PER_PAGE, offset=offset, index=index,
                    project_type=project_type, categories=cats,
                    open_source=open_source)
            except Exception as e:
                hits, err = [], str(e)

            def apply():
                if not cwin.winfo_exists() or feed["gen"] != gen:
                    return
                feed["loading"] = False
                if err:
                    feed["done"] = True
                    _footer(f"Ошибка загрузки: {_short(err, 50)}")
                    return
                _add(hits)
            _safe_after(cwin, apply)
        threading.Thread(target=worker, daemon=True).start()

    def _reset():
        feed["gen"] += 1
        feed["query"] = search_entry.get().strip()
        if is_map:
            feed["index"] = map_filter["sort"]
            feed["cats"] = list(map_filter["cats"])
            feed["open"] = bool(map_filter["open"])
        else:
            feed["index"] = "relevance" if feed["query"] else "downloads"
            feed["cats"] = []
            feed["open"] = False
        feed["offset"] = 0
        feed["items"] = []
        feed["loading"] = False
        feed["done"] = False
        result_btns.clear()
        selected_pid["v"] = None
        _footer(None)
        for w in results.winfo_children():
            w.destroy()
        for k in list(img_refs):
            if k.startswith("row:res:"):
                img_refs.pop(k, None)
        render_hero_placeholder("Выберите пак из списка…")
        _load_more()

    search_btn.configure(command=_reset)
    search_entry.bind("<Return>", lambda e: _reset())

    def _watch():
        if not cwin.winfo_exists():
            return
        _maybe_load()
        cwin.after(350, _watch)

    def on_close():
        task_mgr.cleanup()
        cwin.destroy()
    if host is None:
        cwin.protocol("WM_DELETE_WINDOW", on_close)
    else:
        # Хаб вызовет это при своём закрытии, чтобы отписать вкладку от EventBus.
        cleanup_hook = task_mgr.cleanup

    refresh_installed()
    _reset()
    cwin.after(400, _watch)
    if host is not None:
        return cleanup_hook


# ---------- общий интерфейс контента ----------

CONTENT_TABS = (("mod", "🧩 Моды"), ("resourcepack", "🎨 Ресурспаки"),
                ("shader", "✨ Шейдеры"), ("datapack", "📜 Датапаки"),
                ("map", "🗺 Карты"), ("modpack", "📦 Модпаки"))


def open_content_hub(entry=None):
    """Одно окно для модов, ресурспаков, шейдеров и сборок лаунчера."""
    entry = entry if entry is not None else selected_entry["data"]
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    mw = min(1280, max(1040, sw - 160))
    mh = min(980, max(700, sh - 100))
    hwin = _modal(win, "Контент", mw, mh)
    hwin.resizable(True, True)
    hwin.minsize(1040, 680)
    _header(hwin, "🧩", "Контент")

    tabbar = ctk.CTkFrame(hwin, fg_color="transparent")
    tabbar.pack(fill="x", padx=24, pady=(0, 8))
    body = ctk.CTkFrame(hwin, fg_color="transparent")
    body.pack(fill="both", expand=True)
    body.grid_rowconfigure(0, weight=1)
    body.grid_columnconfigure(0, weight=1)

    frames, btns, cleanups = {}, {}, {}
    active = {"v": None}

    def show(kind):
        if active["v"] == kind:
            return
        active["v"] = kind
        for k, b in btns.items():
            b.configure(fg_color=ACCENT if k == kind else STONE_DARK,
                        hover_color=ACCENT_HOVER if k == kind else STONE_LIGHT)
        f = frames.get(kind)
        if f is None:
            f = ctk.CTkFrame(body, fg_color="transparent")
            f.grid(row=0, column=0, sticky="nsew")
            frames[kind] = f
            if kind == "modpack":
                cleanups[kind] = open_build_downloader(host=f)
            else:
                cleanups[kind] = open_content_browser(kind, host=f, entry=entry)
        f.tkraise()

    def close_hub():
        for fn in cleanups.values():
            try:
                if callable(fn):
                    fn()
            except Exception:
                pass
        hwin.destroy()
    hwin.protocol("WM_DELETE_WINDOW", close_hub)

    for kind, text in CONTENT_TABS:
        b = _mc_button(tabbar, text=text, width=170, height=34,
                       fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                       text_color=TEXT_PRIMARY, font=MC_FONT_SMALL,
                       command=lambda k=kind: show(k))
        b.pack(side="left", padx=(0, 8))
        btns[kind] = b
    show("mod" if entry else "modpack")


# ---------- header ----------

header = ctk.CTkFrame(win, fg_color="transparent", height=70)
header.pack(fill="x", padx=32, pady=(20, 4))

title_block = ctk.CTkFrame(header, fg_color="transparent")
title_block.pack(side="left")
if _icon_img:
    ctk.CTkLabel(title_block, image=_icon_img, text="").pack(side="left", padx=(0, 6))

ctk.CTkLabel(title_block, text="Pownlauncher", font=MC_FONT_TITLE, text_color=TEXT_PRIMARY).pack(anchor="w")
title_label = ctk.CTkLabel(title_block, text=f"Играете как {username}",
                            font=MC_FONT_SMALL, text_color=TEXT_MUTED)
title_label.pack(anchor="w")

ctk.CTkButton(header, command=prof, image=_player_img, text="" if _player_img else "👤",
              width=40, height=40, corner_radius=0,
              fg_color=BG_CARD, border_width=2, border_color=STONE_BORDER,
              hover_color=BG_CARD_HOVER).pack(side="right", padx=6)

_mc_button(header, text="🧩 Контент",
           command=lambda: open_content_hub(selected_entry["data"]),
           width=150, height=40, fg_color=BG_CARD, hover_color=BG_CARD_HOVER,
           text_color=TEXT_SECONDARY, font=MC_FONT_SMALL, border_color=STONE_BORDER).pack(side="right", padx=6)

_mc_button(header, text="➕ Установить версию", command=open_custom_installer,
           width=200, height=40, fg_color=ACCENT, hover_color=ACCENT_HOVER,
           text_color=TEXT_PRIMARY, font=MC_FONT).pack(side="right", padx=6)

ctk.CTkLabel(win, text="ВАШИ ВЕРСИИ", font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(anchor="w", padx=38, pady=(20, 6))

custom_list_frame = ctk.CTkScrollableFrame(win, fg_color="transparent", height=460,
                                            scrollbar_button_color=STONE_BORDER, scrollbar_button_hover_color=STONE_LIGHT)
custom_list_frame.pack(fill="both", expand=True, padx=30, pady=(0, 10))

# ---------- footer ----------

bottom_status = ctk.CTkLabel(win, text="", font=MC_FONT, text_color=TEXT_SECONDARY, height=20)
bottom_status.pack(pady=(0, 6))

refresh_custom_list()

_mc_button(win, text="▶  ИГРАТЬ", command=play_selected, width=500, height=60,
           fg_color=ACCENT, hover_color=ACCENT_HOVER,
           text_color=TEXT_PRIMARY, font=("Consolas", 22, "bold")).pack(pady=(0, 24))

# Идея 3: никакой автоматической проверки зависимостей и pip на старте.
# Зависимости фиксируются в requirements.txt / сборке PyInstaller.
# `clodmain.ensure_dependencies()` оставлен как ручная диагностика (не вызывается автоматически).


# ---------- автообновление лаунчера ----------
def _show_update_dialog(info):
    dlg = _modal(win, "Обновление Pownlauncher", 440, 300)
    ctk.CTkLabel(dlg, text="Доступно обновление", font=MC_FONT_BIG,
                 text_color=ACCENT).pack(pady=(18, 4))
    ctk.CTkLabel(dlg, text=f"Версия {info['version']}  (у вас {clodmain.APP_VERSION})",
                 font=MC_FONT, text_color=TEXT_PRIMARY).pack()
    notes = info.get("notes", "").strip()
    if notes:
        ctk.CTkLabel(dlg, text=notes[:300], font=MC_FONT_SMALL, text_color=TEXT_SECONDARY,
                     wraplength=380, justify="left").pack(pady=(10, 0), padx=20)
    status_lbl = ctk.CTkLabel(dlg, text="", font=MC_FONT_SMALL, text_color=TEXT_MUTED,
                              wraplength=380)
    status_lbl.pack(pady=(10, 0))
    bar = ctk.CTkProgressBar(dlg, width=380, height=14, corner_radius=0,
                             progress_color=ACCENT, fg_color=STONE_DARK)
    bar.set(0)

    btns = ctk.CTkFrame(dlg, fg_color="transparent")
    btns.pack(side="bottom", pady=16)
    later_btn = _mc_button(btns, text="Позже", command=dlg.destroy, width=130, height=38,
                           fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                           text_color=TEXT_SECONDARY, font=MC_FONT_SMALL)
    later_btn.pack(side="left", padx=4)

    if not clodmain.can_self_update():
        status_lbl.configure(text="Лаунчер запущен из исходников — обновите файлы вручную.",
                             text_color=WARNING)
        return

    def start_update():
        update_btn.configure(state="disabled")
        later_btn.configure(state="disabled")
        dlg.protocol("WM_DELETE_WINDOW", lambda: None)
        bar.pack(pady=(6, 0))
        task_id = f"ui:launcher_update:{uuid.uuid4().hex[:6]}"

        def on_progress(current, total, status_text):
            if total > 0:
                p = min(current / total, 1.0)
                bar.set(p)
                status_lbl.configure(text=f"{status_text}  {int(p * 100)}%",
                                     text_color=TEXT_SECONDARY)
            else:
                status_lbl.configure(text=status_text, text_color=TEXT_SECONDARY)

        def on_finished(success, message):
            if success:
                status_lbl.configure(text="Перезапуск...", text_color=SUCCESS)
                try:
                    clodmain.restart_launcher()
                except Exception as e:
                    status_lbl.configure(text=f"Обновлено. Запустите лаунчер вручную ({e})",
                                         text_color=WARNING)
                    later_btn.configure(state="normal", text="Закрыть", command=win.destroy)
                    return
                win.destroy()
            else:
                status_lbl.configure(text=f"Ошибка: {message}", text_color=ERROR)
                dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
                later_btn.configure(state="normal", text="Закрыть")

        main_task_mgr.start_task(task_id, on_progress, on_finished)

        def worker():
            try:
                path = clodmain.download_launcher_update(info, task_id)
                clodmain.apply_launcher_update(path)
                _main_engine.event_bus.emit("task_finished", task_id=task_id,
                                            success=True, message="ok")
            except Exception as e:
                _main_engine.event_bus.emit("task_finished", task_id=task_id,
                                            success=False, message=str(e))

        threading.Thread(target=worker, daemon=True).start()

    update_btn = _mc_button(btns, text="Обновить", command=start_update, width=150, height=38,
                            fg_color=ACCENT, hover_color=ACCENT_HOVER,
                            text_color=TEXT_PRIMARY, font=MC_FONT_SMALL)
    update_btn.pack(side="left", padx=4)


def _check_update_bg():
    def worker():
        info = clodmain.check_launcher_update()
        if info:
            win.after(0, lambda: _show_update_dialog(info))
    threading.Thread(target=worker, daemon=True).start()


clodmain.cleanup_update_leftovers()
# Проверка обновления — по требованию из профиля, не на старте.

win.mainloop()