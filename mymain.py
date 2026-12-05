import html
import importlib
import io
import json
import os
import re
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
            self.window.after(0, lambda: on_progress(current, total, status_text))

        def finished_handler(task_id, success, message):
            if task_id != target_task_id:
                return
            self.window.after(0, lambda: on_finished(success, message))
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

def _open_logs():
    log_path = clodmain.LOG_PATH
    if os.path.isfile(log_path):
        if os.name == "nt":
            os.startfile(log_path)
        else:
            import subprocess
            try:
                subprocess.Popen(["xdg-open", log_path])
            except Exception:
                webbrowser.open(f"file://{log_path}")
    else:
        bottom_status.configure(text="Лог-файл еще не создан", text_color=WARNING)


# ---------- profile ----------

def prof():
    prwin = _modal(win, "Профиль", 380, 440)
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

    _mc_button(prwin, text="Открыть логи", command=_open_logs, width=320, height=36,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY,
               font=MC_FONT_SMALL).pack(pady=(8, 0))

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

def open_build_downloader():
    clodmain.cleanup_broken()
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
        to_update = [name for name, info in builds.items()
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

    bwin.protocol("WM_DELETE_WINDOW", on_close)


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
            host.after(0, apply)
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
    for i, (full_url, thumb_url, _cap) in enumerate(images):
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

def open_mods(entry):
    name = entry["folder_name"]
    mc = entry.get("mc_version", "")
    loader = (entry.get("loader") or "vanilla").lower()
    disp = entry.get("display_name") or mc or name
    MOD_LOADERS = getattr(clodmain, "MOD_LOADERS", ("fabric", "forge", "neoforge", "quilt"))

    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    mw = min(1280, max(1040, sw - 160))
    mh = min(980, max(700, sh - 100))
    mwin = _modal(win, f"Моды — {disp}", mw, mh)
    mwin.resizable(True, True)
    mwin.minsize(1040, 680)
    hdr = _header(mwin, "🧩", "Моды (Modrinth)", compact=True)
    search_btn = _mc_button(hdr, text="Найти", width=100, height=34,
                            fg_color=ACCENT, hover_color=ACCENT_HOVER,
                            font=MC_FONT_SMALL, command=lambda: do_search())
    search_btn.pack(side="right")
    search_entry = _mc_entry(hdr, width=300, height=34,
                             placeholder_text="Поиск мода на Modrinth…",
                             placeholder_text_color=TEXT_MUTED)
    search_entry.pack(side="right", padx=(8, 0))
    search_entry.bind("<Return>", lambda e: do_search())

    engine = clodmain._get_engine()
    task_mgr = UITaskManager(engine.event_bus, mwin)
    busy = {"active": False}
    img_refs = {}
    project_cache = {}
    translate_cache = {}
    selected_pid = {"v": None}

    # нижняя панель — компактная, резервируем до body
    bottom = ctk.CTkFrame(mwin, fg_color="transparent")
    bottom.pack(side="bottom", fill="x", padx=24, pady=(4, 10))
    _mc_button(bottom, text="Закрыть", width=120, height=32, fg_color=STONE_DARK,
               hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
               command=lambda: on_close()).pack(side="right", padx=(12, 0))
    status_box = ctk.CTkFrame(bottom, fg_color="transparent")
    status_box.pack(side="left", fill="x", expand=True)
    status_lbl = ctk.CTkLabel(status_box, text="Загрузка популярных модов…",
                              font=MC_FONT_SMALL, text_color=TEXT_MUTED, anchor="w")
    status_lbl.pack(fill="x")
    bar = ctk.CTkProgressBar(status_box, height=6, corner_radius=0, progress_color=ACCENT,
                             mode="determinate", fg_color=STONE_DARK)
    bar.set(0)
    bar.pack(fill="x", pady=(2, 0))

    body = ctk.CTkFrame(mwin, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=24)
    body.grid_rowconfigure(0, weight=1)
    body.grid_columnconfigure(0, weight=0, minsize=250)
    body.grid_columnconfigure(1, weight=1)

    # ---------- слева: версия + мои моды ----------
    side = ctk.CTkFrame(body, fg_color=BG_INPUT, corner_radius=0,
                        border_width=1, border_color=STONE_BORDER)
    side.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
    side.grid_rowconfigure(2, weight=1)
    side.grid_columnconfigure(0, weight=1)

    ctk.CTkLabel(side, text=f"{mc} · {loader}", font=MC_FONT,
                 text_color=TEXT_PRIMARY, anchor="w").grid(row=0, column=0, sticky="w",
                                                          padx=14, pady=(14, 0))
    side_head = ctk.CTkFrame(side, fg_color="transparent")
    side_head.grid(row=1, column=0, sticky="ew", padx=14, pady=(18, 4))
    ctk.CTkLabel(side_head, text="МОИ МОДЫ", font=MC_FONT_SMALL,
                 text_color=TEXT_MUTED).pack(side="left")
    installed_count = ctk.CTkLabel(side_head, text="", font=MC_FONT_SMALL, text_color=TEXT_MUTED)
    installed_count.pack(side="right")

    installed = ctk.CTkScrollableFrame(side, fg_color="transparent", corner_radius=0,
                                       scrollbar_button_color=STONE_BORDER,
                                       scrollbar_button_hover_color=STONE_LIGHT)
    installed.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 8))

    _mc_button(side, text="📁 Папка модов", height=34, fg_color=STONE_DARK,
               hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
               command=lambda: clodmain.open_mods_folder(name)).grid(
        row=3, column=0, sticky="ew", padx=10, pady=(0, 10))

    # ---------- справа: поиск, витрина, списки ----------
    main = ctk.CTkFrame(body, fg_color="transparent")
    main.grid(row=0, column=1, sticky="nsew")
    main.grid_columnconfigure(0, weight=1)
    main.grid_rowconfigure(1, weight=1)

    hero = ctk.CTkFrame(main, fg_color=BG_INPUT, corner_radius=0,
                        border_width=1, border_color=STONE_BORDER)
    hero.grid(row=0, column=0, sticky="ew", pady=(0, 10))

    lists = ctk.CTkFrame(main, fg_color="transparent")
    lists.grid(row=1, column=0, sticky="nsew")
    lists.grid_rowconfigure(0, weight=1)
    lists.grid_columnconfigure(0, weight=1, uniform="modlists")
    lists.grid_columnconfigure(1, weight=1, uniform="modlists")

    def make_list(title):
        box = ctk.CTkFrame(lists, fg_color=BG_INPUT, corner_radius=0,
                           border_width=1, border_color=STONE_BORDER)
        box.grid_rowconfigure(1, weight=1)
        box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(box, text=title, font=MC_FONT_SMALL, text_color=TEXT_MUTED,
                     anchor="w").grid(row=0, column=0, sticky="w", padx=10, pady=(8, 2))
        sc = ctk.CTkScrollableFrame(box, fg_color="transparent", corner_radius=0,
                                    scrollbar_button_color=STONE_BORDER,
                                    scrollbar_button_hover_color=STONE_LIGHT)
        sc.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))
        return box, sc

    search_box, search_list = make_list("МОДЫ")
    search_box.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
    pop_box, pop_list = make_list("ПОПУЛЯРНЫЕ")
    pop_box.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

    PER_PAGE = 20
    search_feed = {
        "sc": search_list, "tag": "search", "mode": "recent",
        "query": "", "index": "updated", "offset": 0, "items": [],
        "loading": False, "done": False, "gen": 0, "foot": None,
        "empty": "Нет модов для этой версии.",
    }
    pop_feed = {
        "sc": pop_list, "tag": "pop", "mode": "popular",
        "query": "", "index": "downloads", "offset": 0, "items": [],
        "loading": False, "done": False, "gen": 0, "foot": None,
        "empty": "Популярных модов не найдено.",
    }

    def _swap_hero(new):
        # Строим новое содержимое поверх старого и убираем старое только
        # после этого — витрина не мигает и не «прыгает» при выборе мода.
        old = [w for w in hero.winfo_children() if w is not new]
        hero.grid_columnconfigure(0, weight=1)
        hero.grid_rowconfigure(0, weight=1)
        new.grid(row=0, column=0, sticky="nsew")
        hero.update_idletasks()
        for w in old:
            w.destroy()

    def render_hero_placeholder(text):
        content = ctk.CTkFrame(hero, fg_color="transparent")
        ctk.CTkLabel(content, text="🧩", font=("Consolas", 36, "bold")).pack(pady=(30, 4))
        ctk.CTkLabel(content, text=text, font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack(pady=(0, 20))
        _swap_hero(content)

    def render_hero(hit, proj=None):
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
        _load_remote_image(img_url, (400, 225), img_lbl, mwin, img_refs,
                           f"hero:{pid}", cover=bool(gallery),
                           contain=not gallery, max_upscale=2 if not gallery else None)
        if gallery:
            hint_text = f"🖼 Все картинки ({len(gallery)})"
            hint_color = ACCENT
            hint_cmd = lambda: _open_gallery(mwin, title, gallery)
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
            img_lbl.bind("<Button-1>", lambda e: _open_gallery(mwin, title, gallery))

        info = ctk.CTkFrame(content, fg_color="transparent")
        info.grid(row=0, column=1, sticky="nsew", padx=(0, 12), pady=8)
        title_lbl = ctk.CTkLabel(info, text=_short(title, 60), height=44,
                                 font=("Consolas", 17, "bold"),
                                 text_color=TEXT_PRIMARY, anchor="w", justify="left",
                                 wraplength=380)
        title_lbl.pack(anchor="w", fill="x")

        def _fit_text(event):
            width = max(220, event.width - 8)
            title_lbl.configure(wraplength=width)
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
                   command=lambda p=pid: start_mod(p)).pack(side="left", padx=(0, 8))
        page = f"https://modrinth.com/mod/{data.get('slug') or hit.get('slug') or pid}"
        _mc_button(acts, text="Открыть на Modrinth", width=170, height=34,
                   fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY,
                   font=MC_FONT_SMALL, command=lambda u=page: webbrowser.open(u)).pack(side="left")

        body_text = (_strip_md((proj or {}).get("body") or "") or desc)[:6000]
        head = ctk.CTkFrame(info, fg_color="transparent")
        head.pack(fill="x", pady=(2, 2))
        ctk.CTkLabel(head, text="ОПИСАНИЕ", font=MC_FONT_SMALL,
                     text_color=TEXT_MUTED, anchor="w").pack(side="left")
        trans_btn = _mc_button(head, text="🌐 Перевести", width=124, height=26,
                               fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                               text_color=TEXT_SECONDARY, font=MC_FONT_SMALL)
        trans_btn.pack(side="right")
        tb = ctk.CTkTextbox(info, height=210, corner_radius=0, border_width=0,
                            fg_color=BG_CARD, text_color=TEXT_PRIMARY,
                            font=("Consolas", 14), wrap="word",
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
                mwin.after(0, apply)
            threading.Thread(target=worker, daemon=True).start()

        show_body(body_text)
        if not body_text.strip():
            set_btn("🌐 Нет описания", False)
        else:
            trans_btn.configure(command=toggle_translate)
        _swap_hero(content)
        # Старые картинки витрины больше не нужны.
        for k in list(img_refs):
            if k.startswith("hero:") and k != f"hero:{pid}":
                img_refs.pop(k, None)

    def highlight(pid):
        for sc in (search_list, pop_list, installed):
            for row in sc.winfo_children():
                try:
                    row.configure(border_color=ACCENT if getattr(row, "_pid", None) == pid
                                  else STONE_BORDER)
                except Exception:
                    pass

    def select_mod(hit):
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
                if selected_pid["v"] == pid:
                    mwin.after(0, lambda: render_hero(hit, p))
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _feed_footer(feed, text=None):
        foot = feed.get("foot")
        if foot is not None:
            try:
                foot.destroy()
            except Exception:
                pass
            feed["foot"] = None
        if text:
            lbl = ctk.CTkLabel(feed["sc"], text=text, font=MC_FONT_SMALL,
                               text_color=TEXT_MUTED, anchor="w")
            lbl.pack(fill="x", padx=6, pady=6)
            feed["foot"] = lbl

    def _maybe_load(feed):
        if not mwin.winfo_exists() or feed["loading"] or feed["done"]:
            return
        try:
            _first, last = feed["sc"]._parent_canvas.yview()
        except Exception:
            return
        if last >= 0.995:
            _load_more(feed)

    def _feed_add(feed, hits):
        _feed_footer(feed, None)
        first = feed["offset"] == 0
        start = feed["offset"]
        if not hits:
            feed["done"] = True
            if not feed["items"]:
                ctk.CTkLabel(feed["sc"], text=feed["empty"], font=MC_FONT_SMALL,
                             text_color=TEXT_MUTED, wraplength=330,
                             justify="left").pack(anchor="w", padx=6, pady=10)
                if feed is search_feed and feed["mode"] == "search":
                    search_btn.configure(state="normal")
                    status_lbl.configure(text="Ничего не найдено", text_color=TEXT_MUTED)
                elif feed is pop_feed:
                    status_lbl.configure(
                        text=f"Популярные не загрузились · {mc} · {loader}",
                        text_color=WARNING)
                    if not selected_pid["v"] and search_feed["items"]:
                        select_mod(search_feed["items"][0])
            return

        for i, h in enumerate(hits):
            pid = h.get("project_id") or h.get("slug")
            row = ctk.CTkFrame(feed["sc"], fg_color=BG_CARD, corner_radius=0,
                               border_width=1, border_color=STONE_BORDER)
            row.pack(fill="x", padx=2, pady=3)
            row._pid = pid
            icon = ctk.CTkLabel(row, text="", width=30, height=30)
            icon.pack(side="left", padx=(6, 6), pady=6)
            _load_remote_image(h.get("icon_url"), (30, 30), icon, mwin, img_refs,
                               f"row:{feed['tag']}:{start + i}")
            box = ctk.CTkFrame(row, fg_color="transparent")
            box.pack(side="left", fill="x", expand=True, pady=5)
            title = ctk.CTkLabel(box, text=_short(h.get("title") or h.get("slug") or pid, 34),
                                 font=MC_FONT_SMALL, text_color=TEXT_PRIMARY, anchor="w")
            title.pack(anchor="w")
            dl = ctk.CTkLabel(box, text=f"⬇ {_fmt_downloads(h.get('downloads'))}",
                              font=MC_FONT_SMALL, text_color=TEXT_MUTED, anchor="w")
            dl.pack(anchor="w")
            for w in (row, icon, box, title, dl):
                w.bind("<Button-1>", lambda e, hit=h: select_mod(hit))

        feed["items"].extend(hits)
        feed["offset"] += len(hits)
        if len(hits) < PER_PAGE:
            feed["done"] = True

        if first and feed is pop_feed:
            status_lbl.configure(text=f"Популярное и обновлённые · {mc} · {loader}",
                                 text_color=TEXT_MUTED)
            if not selected_pid["v"]:
                select_mod(hits[0])
        elif feed is search_feed and feed["mode"] == "search":
            search_btn.configure(state="normal")
            if first:
                more = "" if feed["done"] else "+"
                status_lbl.configure(
                    text=f"Найдено: {feed['offset']}{more} · {mc} · {loader}",
                    text_color=TEXT_MUTED)
                select_mod(hits[0])
            else:
                status_lbl.configure(
                    text=f"Загружено: {feed['offset']} · {mc} · {loader}",
                    text_color=TEXT_MUTED)
        elif (feed is search_feed and feed["mode"] == "recent"
              and not selected_pid["v"] and pop_feed["done"]
              and not pop_feed["items"]):
            select_mod(hits[0])

        _wheel(feed["sc"], on_scroll=lambda f=feed: _maybe_load(f))
        highlight(selected_pid["v"])
        if not feed["done"]:
            mwin.after(60, lambda f=feed: _maybe_load(f))

    def _load_more(feed):
        if feed["loading"] or feed["done"] or not mwin.winfo_exists():
            return
        feed["loading"] = True
        gen = feed["gen"]
        q, index, offset = feed["query"], feed["index"], feed["offset"]
        _feed_footer(feed, "Загрузка…")

        def worker():
            err = None
            try:
                hits = clodmain.search_mods_modrinth(
                    q, loader=loader, mc=mc, limit=PER_PAGE,
                    offset=offset, index=index)
            except Exception as e:
                hits, err = [], str(e)

            def apply():
                if not mwin.winfo_exists() or feed["gen"] != gen:
                    return
                feed["loading"] = False
                if err:
                    feed["done"] = True
                    _feed_footer(feed, f"Ошибка загрузки: {_short(err, 50)}")
                    if feed is search_feed and feed["mode"] == "search":
                        search_btn.configure(state="normal")
                        status_lbl.configure(text=f"Ошибка поиска: {_short(str(err), 80)}",
                                             text_color=ERROR)
                    elif feed is pop_feed:
                        status_lbl.configure(
                            text=f"Популярные не загрузились · {mc} · {loader}",
                            text_color=WARNING)
                        if not selected_pid["v"] and search_feed["items"]:
                            select_mod(search_feed["items"][0])
                    return
                _feed_add(feed, hits)
            mwin.after(0, apply)
        threading.Thread(target=worker, daemon=True).start()

    def _reset_feed(feed, query, index, empty=None, mode=None):
        feed["gen"] += 1
        feed["query"] = query
        feed["index"] = index
        if empty is not None:
            feed["empty"] = empty
        if mode is not None:
            feed["mode"] = mode
        feed["offset"] = 0
        feed["items"] = []
        feed["loading"] = False
        feed["done"] = False
        _feed_footer(feed, None)
        for w in feed["sc"].winfo_children():
            w.destroy()
        for k in list(img_refs):
            if k.startswith(f"row:{feed['tag']}:"):
                img_refs.pop(k, None)
        _load_more(feed)

    def reset_home():
        selected_pid["v"] = None
        status_lbl.configure(text="Загрузка популярных модов…", text_color=TEXT_MUTED)
        _reset_feed(search_feed, "", "updated", mode="recent")
        _reset_feed(pop_feed, "", "downloads", mode="popular")

    def do_search():
        q = search_entry.get().strip()
        status_lbl.configure(text="Поиск на Modrinth…", text_color=TEXT_SECONDARY)
        search_btn.configure(state="disabled")
        _reset_feed(
            search_feed, q, "relevance",
            empty=f"Ничего не найдено для {mc} · {loader}.\nМод может поддерживать другую версию.",
            mode="search")

    def _watch(feed):
        if not mwin.winfo_exists():
            return
        _maybe_load(feed)
        mwin.after(350, lambda f=feed: _watch(f))

    def render_installed_card(m):
        """Карточка для мода, установленного вручную (без данных Modrinth)."""
        content = ctk.CTkFrame(hero, fg_color="transparent")
        content.grid_columnconfigure(1, weight=1)
        content.grid_rowconfigure(0, weight=1)
        box = ctk.CTkFrame(content, fg_color=BG_CARD, corner_radius=0,
                           width=200, height=180)
        box.grid(row=0, column=0, sticky="ns", padx=(8, 12), pady=8)
        box.grid_propagate(False)
        ctk.CTkLabel(box, text="📦", font=("Consolas", 40, "bold")).pack(pady=(38, 4))
        ctk.CTkLabel(box, text=_short(m.get("version_number") or "локальный", 22),
                     font=MC_FONT_SMALL, text_color=TEXT_MUTED).pack()
        info = ctk.CTkFrame(content, fg_color="transparent")
        info.grid(row=0, column=1, sticky="nsew", padx=(0, 12), pady=8)
        ctk.CTkLabel(info, text=_short(m.get("name") or m.get("filename") or "Мод", 60),
                     height=44, font=("Consolas", 17, "bold"), text_color=TEXT_PRIMARY,
                     anchor="w", justify="left", wraplength=380).pack(anchor="w", fill="x")
        size = m.get("size") or 0
        meta = m.get("filename") or ""
        if size:
            meta += f"  ·  {size / (1024 * 1024):.1f} МБ"
        ctk.CTkLabel(info, text=_short(meta, 80), font=MC_FONT_SMALL,
                     text_color=TEXT_MUTED, anchor="w", justify="left",
                     wraplength=380).pack(anchor="w", pady=(2, 8))
        ctk.CTkLabel(info, text="Файл добавлен вручную — данных Modrinth для него нет.",
                     font=MC_FONT_SMALL, text_color=TEXT_MUTED, anchor="w",
                     justify="left", wraplength=380).pack(anchor="w", pady=(0, 8))
        _mc_button(info, text="📁 Папка модов", width=160, height=34,
                   fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                   text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
                   command=lambda: clodmain.open_mods_folder(name)).pack(anchor="w")
        _swap_hero(content)

    def open_installed(m):
        pid = m.get("project_id")
        if pid:
            select_mod({"project_id": pid,
                        "title": m.get("name") or m.get("filename"),
                        "slug": m.get("slug")})
            return
        for row in installed.winfo_children():
            try:
                row.configure(border_color=ACCENT
                              if getattr(row, "_filename", None) == m.get("filename")
                              else STONE_BORDER)
            except Exception:
                pass
        render_installed_card(m)

    def refresh_installed():
        if not mwin.winfo_exists():
            return
        for w in installed.winfo_children():
            w.destroy()
        mods = clodmain.list_mods(name)
        installed_count.configure(text=str(len(mods)) if mods else "")
        if not mods:
            ctk.CTkLabel(installed, text="Нет модов.\nВыберите мод справа.",
                         font=MC_FONT_SMALL, text_color=TEXT_MUTED,
                         justify="left").pack(anchor="w", padx=6, pady=8)
            return
        for m in mods:
            row = ctk.CTkFrame(installed, fg_color=BG_CARD, corner_radius=0,
                               border_width=1, border_color=STONE_BORDER)
            row.pack(fill="x", padx=2, pady=3)
            row._pid = m.get("project_id")
            row._filename = m["filename"]
            txt = m["filename"]
            if m.get("version_number"):
                txt += f"\n{m['version_number']}"
            lbl = ctk.CTkLabel(row, text=txt, font=MC_FONT_SMALL, text_color=TEXT_PRIMARY,
                               anchor="w", justify="left", wraplength=170)
            lbl.pack(side="left", padx=8, pady=5, fill="x", expand=True)
            for w in (row, lbl):
                w.bind("<Button-1>", lambda e, mod=m: open_installed(mod))
                try:
                    w.configure(cursor="hand2")
                except Exception:
                    pass
            _mc_button(row, text="✕", width=28, height=24, fg_color=DANGER,
                       hover_color=DANGER_HOVER, font=MC_FONT_SMALL,
                       command=lambda fn=m["filename"]: [clodmain.remove_mod(name, fn),
                                                         refresh_installed()]
                       ).pack(side="right", padx=6, pady=4)
        _wheel(installed)
        highlight(selected_pid["v"])

    def on_progress(current, total, status_text):
        p = min(current / total, 1.0) if total > 0 else 0.0
        bar.set(p)
        status_lbl.configure(text=status_text, text_color=TEXT_SECONDARY)

    def on_finished(success, message):
        busy["active"] = False
        if not mwin.winfo_exists():
            return
        if success:
            status_lbl.configure(text=message, text_color=SUCCESS)
            refresh_installed()
            refresh_custom_list()
        else:
            status_lbl.configure(text=f"Ошибка: {message}", text_color=ERROR)
        bar.set(1 if success else 0)

    def start_mod(project):
        if busy["active"] or not project:
            return
        busy["active"] = True
        task_id = f"ui:mod:{name}:{uuid.uuid4().hex[:6]}"
        task_mgr.start_task(task_id, on_progress, on_finished)
        bar.set(0)
        status_lbl.configure(text="Качаю мод…", text_color=TEXT_SECONDARY)

        def worker():
            try:
                clodmain.download_modrinth(name, project, loader=loader, mc=mc, task_id=task_id)
            except Exception as e:
                engine.event_bus.emit("task_finished", task_id=task_id, success=False, message=str(e))
        threading.Thread(target=worker, daemon=True).start()

    render_hero_placeholder("Загрузка популярных модов…")
    refresh_installed()
    reset_home()
    mwin.after(400, lambda: _watch(search_feed))
    mwin.after(400, lambda: _watch(pop_feed))

    def on_close():
        task_mgr.cleanup()
        mwin.destroy()
    mwin.protocol("WM_DELETE_WINDOW", on_close)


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
        if (entry.get("loader") or "").lower() in getattr(clodmain, "MOD_LOADERS", ("fabric", "forge", "neoforge", "quilt")):
            _mc_button(row, text="🧩 Моды", width=84, height=28,
                       fg_color=STONE_DARK, hover_color=STONE_LIGHT,
                       text_color=TEXT_PRIMARY, font=MC_FONT_SMALL,
                       command=lambda e=entry: open_mods(e)).pack(side="right", padx=4)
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
            proc = clodmain.launch_custom(entry["folder_name"], entry["mc_version"], entry["loader"], username, ram_gb)
            running_process["popen"] = proc
            launching["active"] = False
            win.after(0, lambda: bottom_status.configure(text="Minecraft запущен", text_color=SUCCESS))
            proc.wait()
            elapsed = int((time.time() - start_time) / 60)
            if elapsed > 0:
                clodmain.add_play_time(entry["folder_name"], elapsed)
            win.after(0, lambda: bottom_status.configure(text="Minecraft закрыт", text_color=TEXT_MUTED))
            win.after(0, refresh_custom_list)
        except Exception as e:
            err_msg = str(e)
            win.after(0, lambda m=err_msg: bottom_status.configure(text=f"Ошибка: {m}", text_color=ERROR))
        finally:
            running_process["popen"] = None
            launching["active"] = False

    threading.Thread(target=worker, daemon=True).start()


# ---------- «Дополнительно»: всё вторичное в одном месте (идея 1) ----------

def open_advanced():
    awin = _modal(win, "Дополнительно", 380, 300)
    _header(awin, "⚙", "Дополнительно")
    _mc_button(awin, text="📦 Готовые сборки", width=320, height=44,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_PRIMARY, font=MC_FONT,
               command=lambda: [awin.destroy(), open_build_downloader()]).pack(pady=6, padx=24)
    _mc_button(awin, text="🔄 Проверить обновление", width=320, height=44,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_PRIMARY, font=MC_FONT,
               command=lambda: [awin.destroy(), _check_update_bg()]).pack(pady=6, padx=24)
    _mc_button(awin, text="📄 Открыть логи", width=320, height=44,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY, font=MC_FONT,
               command=_open_logs).pack(pady=6, padx=24)
    _mc_button(awin, text="Закрыть", width=320, height=38,
               fg_color=STONE_DARK, hover_color=STONE_LIGHT, text_color=TEXT_SECONDARY, font=MC_FONT_SMALL,
               command=awin.destroy).pack(pady=(12, 6), padx=24)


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

_mc_button(header, text="⚙ Дополнительно", command=open_advanced,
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
# Идея 3: проверка обновления — по требованию из «Дополнительно», не на старте.
# `_check_update_bg` оставлен и вызывается вручную.

win.mainloop()