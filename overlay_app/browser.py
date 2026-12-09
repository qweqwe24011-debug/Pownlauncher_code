"""Встроенный браузер оверлея (QtWebEngine/Chromium)."""
from __future__ import annotations

import os
import urllib.parse

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QTabWidget, QVBoxLayout, QWidget)

DEFAULT_HOME = "https://duckduckgo.com"


def normalize_url(text: str) -> str:
    """Адрес или поисковый запрос -> URL."""
    text = (text or "").strip()
    if not text:
        return DEFAULT_HOME
    if "://" in text:
        return text
    if " " in text or "." not in text:
        return "https://duckduckgo.com/?q=" + urllib.parse.quote(text)
    return "https://" + text


class BrowserPage(QWidget):
    """Вкладки, адресная строка, навигация и скачивание файлов."""

    def __init__(self, data_dir: str, parent=None):
        super().__init__(parent)
        self._view_cls = None
        self._page_cls = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        nav = QHBoxLayout()
        nav.setSpacing(4)
        self.back_btn = QPushButton("‹")
        self.fwd_btn = QPushButton("›")
        self.reload_btn = QPushButton("⟳")
        self.home_btn = QPushButton("⌂")
        for b, tip in ((self.back_btn, "Назад"), (self.fwd_btn, "Вперёд"),
                       (self.reload_btn, "Обновить"), (self.home_btn, "Домашняя")):
            b.setFixedWidth(34)
            b.setToolTip(tip)
            nav.addWidget(b)
        self.addr = QLineEdit()
        self.addr.setPlaceholderText("Адрес или поисковый запрос…")
        self.addr.returnPressed.connect(self.navigate)
        nav.addWidget(self.addr, 1)
        new_tab_btn = QPushButton("+")
        new_tab_btn.setFixedWidth(34)
        new_tab_btn.setToolTip("Новая вкладка")
        new_tab_btn.clicked.connect(lambda: self.new_tab(DEFAULT_HOME))
        nav.addWidget(new_tab_btn)
        lay.addLayout(nav)

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_change)
        lay.addWidget(self.tabs, 1)

        self.downloads = QLabel("")
        self.downloads.setObjectName("muted")
        lay.addWidget(self.downloads)

        self._home_loaded = False
        try:
            from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
            from PySide6.QtWebEngineWidgets import QWebEngineView
        except Exception:
            self.tabs.addTab(QLabel("Браузер недоступен: не установлен QtWebEngine."),
                             "Браузер")
            return

        self._view_cls = QWebEngineView
        self._page_cls = QWebEnginePage
        store = os.path.join(data_dir, "browser")
        os.makedirs(store, exist_ok=True)
        self.profile = QWebEngineProfile("pownlauncher", self)
        self.profile.setPersistentStoragePath(store)
        self.profile.setCachePath(os.path.join(store, "cache"))
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        self.profile.downloadRequested.connect(self._on_download)

        self.back_btn.clicked.connect(self._back)
        self.fwd_btn.clicked.connect(self._forward)
        self.reload_btn.clicked.connect(self._reload)
        self.home_btn.clicked.connect(lambda: self.navigate(DEFAULT_HOME))
        self.new_tab("about:blank")

    def showEvent(self, event):
        super().showEvent(event)
        if not self._home_loaded:
            # Домашнюю страницу грузим при первом показе, а не в фоне.
            self._home_loaded = True
            view = self.current_view()
            if view is not None and view.url().toString() in ("", "about:blank"):
                view.setUrl(QUrl(DEFAULT_HOME))

    # ---------- вкладки ----------

    def new_tab(self, url: str = DEFAULT_HOME):
        if self._view_cls is None:
            return None
        view = self._view_cls()
        view.setPage(self._page_cls(self.profile, view))
        view.setUrl(QUrl(url))
        idx = self.tabs.addTab(view, "Новая вкладка")
        self.tabs.setCurrentIndex(idx)
        view.urlChanged.connect(lambda u, v=view: self._on_url(u, v))
        view.titleChanged.connect(lambda t, v=view: self._on_title(t, v))
        return view

    def close_tab(self, index: int):
        if self.tabs.count() <= 1:
            return
        w = self.tabs.widget(index)
        self.tabs.removeTab(index)
        if w is not None:
            w.deleteLater()

    def current_view(self):
        return self.tabs.currentWidget() if self._view_cls else None

    def _on_tab_change(self, index: int):
        view = self.tabs.currentWidget()
        if view is not None and hasattr(view, "url"):
            self.addr.setText(view.url().toString())

    def _on_url(self, url: QUrl, view):
        if view is self.current_view():
            self.addr.setText(url.toString())

    def _on_title(self, title: str, view):
        idx = self.tabs.indexOf(view)
        if idx >= 0:
            self.tabs.setTabText(idx, (title or "Без названия")[:24])

    # ---------- навигация ----------

    def navigate(self, text: str | None = None):
        view = self.current_view()
        if view is None:
            return
        url = text if isinstance(text, str) and text else self.addr.text()
        view.setUrl(QUrl(normalize_url(url)))

    def _back(self):
        view = self.current_view()
        if view is not None:
            view.back()

    def _forward(self):
        view = self.current_view()
        if view is not None:
            view.forward()

    def _reload(self):
        view = self.current_view()
        if view is not None:
            view.reload()

    # ---------- скачивание ----------

    def _on_download(self, item):
        try:
            folder = os.path.join(os.path.expanduser("~"), "Downloads")
            os.makedirs(folder, exist_ok=True)
            item.setDownloadDirectory(folder)
            item.accept()
            self.downloads.setText(f"⬇ {item.downloadFileName()} → {folder}")
        except Exception as e:
            self.downloads.setText(f"Ошибка загрузки: {e}")
