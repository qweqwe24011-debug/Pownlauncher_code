"""
Pownlauncher core — vanilla/Forge/Fabric/NeoForge/Quilt installer + prebuilt builds.
Fully offline (no Microsoft auth).

Этап 2 рефакторинга: шина событий (Event Bus). Ядро полностью развязано от UI.
mymain.py не трогается — внизу shim-слой с адаптерами callback → EventBus.
"""

import atexit
import ctypes
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
import zipfile
from logging.handlers import RotatingFileHandler

import minecraft_launcher_lib as mll

# Версия лаунчера. Повышай перед каждой сборкой релиза.
APP_VERSION = "1.0.0"


# ============================================================
#  EventBus
# ============================================================

class EventBus:
    """Легковесная потокобезопасная шина событий."""

    def __init__(self):
        self._subs: dict[str, list[callable]] = {}
        self._lock = threading.Lock()

    def subscribe(self, event_name: str, callback: callable) -> None:
        with self._lock:
            self._subs.setdefault(event_name, []).append(callback)

    def unsubscribe(self, event_name: str, callback: callable) -> None:
        with self._lock:
            lst = self._subs.get(event_name, [])
            if callback in lst:
                lst.remove(callback)

    def emit(self, event_name: str, **kwargs) -> None:
        with self._lock:
            handlers = list(self._subs.get(event_name, []))
        for handler in handlers:
            try:
                handler(**kwargs)
            except Exception:
                logging.error(f"Error in event handler for '{event_name}'", exc_info=True)


# ============================================================
#  ConfigManager
# ============================================================

class ConfigManager:
    """Все пути, константы, TTL, настройки профиля."""

    def __init__(self, fs=None):
        self.fs = fs
        self.base_dir = self._resolve_base_dir()
        self.manifest_url = (
            "https://raw.githubusercontent.com/qweqwe24011-debug/"
            "Pownlauncher/refs/heads/main/builds.json"
        )
        self.manifest_cache_ttl = 3600
        self.versions_cache_ttl = 24 * 3600
        self.preserve_on_update = [
            "saves", "screenshots", "resourcepacks",
            "shaderpacks", "options.txt", "servers.dat",
        ]
        self.legacy_re = re.compile(r"^1\.(\d+)(?:\.\d+)*$")
        self.valid_nick_re = re.compile(r"^[a-zA-Z0-9_]{3,16}$")
        self._settings_lock = threading.Lock()
        # launcher.json лежит рядом с builds.json в том же репозитории
        self.update_manifest_url = self.manifest_url.rsplit("/", 1)[0] + "/launcher.json"

    def _resolve_base_dir(self) -> str:
        """Папка данных: рядом с exe (портативно) или в домашней папке.

        При установке из .deb exe лежит в /opt, куда обычный пользователь
        писать не может, поэтому данные уходят в ~/.local/share/pownlauncher
        (Windows: %LOCALAPPDATA%\\Pownlauncher).
        """
        if getattr(sys, "frozen", False):
            exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        else:
            exe_dir = os.path.dirname(os.path.abspath(__file__))
        try:
            probe = os.path.join(exe_dir, ".write_test")
            with open(probe, "w") as f:
                f.write("x")
            os.remove(probe)
            return exe_dir
        except OSError:
            pass
        if platform.system() == "Windows":
            d = os.path.join(os.environ.get("LOCALAPPDATA",
                                            os.path.expanduser("~")), "Pownlauncher")
        else:
            d = os.path.join(os.path.expanduser("~"), ".local", "share", "pownlauncher")
        os.makedirs(d, exist_ok=True)
        return d

    def resource_path(self, filename: str) -> str:
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            return os.path.join(sys._MEIPASS, filename)
        return os.path.join(self.base_dir, filename)

    @property
    def manifest_cache_path(self) -> str:
        return os.path.join(self.base_dir, "builds_manifest.json")

    @property
    def versions_cache_file(self) -> str:
        return os.path.join(self.base_dir, "versions_cache.json")

    @property
    def settings_path(self) -> str:
        return os.path.join(self.base_dir, "profile.json")

    @property
    def playtime_path(self) -> str:
        return os.path.join(self.base_dir, "playtime.json")

    def custom_dir(self, name: str) -> str:
        return os.path.join(self.base_dir, "custom", name)

    def java_dir(self) -> str:
        return os.path.join(self.base_dir, "java")

    def log_path(self) -> str:
        cached = getattr(self, "_log_path_cached", None)
        if cached:
            return cached
        self._log_path_cached = self._compute_log_path()
        return self._log_path_cached

    def _compute_log_path(self) -> str:
        p = os.path.join(self.base_dir, "pownlauncher.log")
        try:
            with open(p + ".tmp", "w") as f:
                f.write("test")
            os.remove(p + ".tmp")
            return p
        except OSError:
            pass
        if platform.system() == "Windows":
            appdata = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
            d = os.path.join(appdata, "Pownlauncher")
        else:
            d = os.path.expanduser("~/.local/share/pownlauncher")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "pownlauncher.log")

    def load_settings(self) -> dict:
        if self.fs is not None:
            return self.fs.json_read(self.settings_path) or {}
        try:
            with open(self.settings_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_settings(self, data: dict) -> None:
        with self._settings_lock:
            cur = self.load_settings()
            cur.update(data)
            if self.fs is not None:
                self.fs.json_write(self.settings_path, cur)
            else:
                os.makedirs(os.path.dirname(self.settings_path) or ".", exist_ok=True)
                with open(self.settings_path, "w", encoding="utf-8") as f:
                    json.dump(cur, f, ensure_ascii=False, indent=2)


# ============================================================
#  LoggerManager
# ============================================================

class LoggerManager:
    """Инкапсуляция логгера с оптимизированным flush."""

    def __init__(self, config: ConfigManager):
        self.config = config
        self.event_bus: EventBus | None = None
        self._local = threading.local()
        self._logger = logging.getLogger("pownlauncher")
        self._logger.setLevel(logging.DEBUG)
        self._file_handler = RotatingFileHandler(
            config.log_path(), maxBytes=5 * 1024 * 1024,
            backupCount=3, encoding="utf-8",
        )
        self._file_handler.setLevel(logging.DEBUG)
        self._file_handler.setFormatter(logging.Formatter(
            "[%(asctime)s] [%(levelname)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        ))
        self._console_handler = logging.StreamHandler(sys.stdout)
        self._console_handler.setLevel(logging.INFO)
        self._console_handler.setFormatter(logging.Formatter(
            "[%(levelname)s] %(message)s"
        ))
        self._logger.addHandler(self._file_handler)
        self._logger.addHandler(self._console_handler)
        self._file_handler.flush()
        atexit.register(self._file_handler.flush)
        self.info(f"Pownlauncher started. Log path: {config.log_path()}")

    def set_event_bus(self, event_bus: EventBus) -> None:
        self.event_bus = event_bus

    def _emit_log(self, level: str, msg: str) -> None:
        if self.event_bus is None:
            return
        if getattr(self._local, "_is_emitting", False):
            return
        self._local._is_emitting = True
        try:
            self.event_bus.emit("log_message", level=level, message=msg)
        finally:
            self._local._is_emitting = False

    def info(self, msg: str) -> None:
        self._logger.info(msg)
        self._emit_log("info", msg)

    def debug(self, msg: str) -> None:
        self._logger.debug(msg)
        self._emit_log("debug", msg)

    def warning(self, msg: str) -> None:
        self._logger.warning(msg)
        self._file_handler.flush()
        self._emit_log("warning", msg)

    def error(self, msg: str) -> None:
        self._logger.error(msg)
        self._file_handler.flush()
        self._emit_log("error", msg)

    def exception(self, msg: str) -> None:
        self._logger.exception(msg)
        self._file_handler.flush()
        self._emit_log("error", msg)

    @property
    def log_path(self) -> str:
        return self.config.log_path()


# ============================================================
#  FileSystemManager
# ============================================================

class FileSystemManager:
    """Операции с диском: JSON, свободное место, безопасное удаление, zip."""

    def __init__(self, logger: LoggerManager, config: ConfigManager):
        self.logger = logger
        self.config = config
        self._write_lock = threading.RLock()

    def json_read(self, path: str) -> dict | None:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            self.logger.debug(f"Failed to read JSON {path}: {e}")
            return None

    def json_write(self, path: str, data: dict) -> None:
        with self._write_lock:
            self._json_write_impl(path, data)

    def _json_write_impl(self, path: str, data: dict) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        temp_path = path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        # Retry logic for WinError 32 (file in use)
        for attempt in range(3):
            try:
                with self._write_lock:
                    os.replace(temp_path, path)
                return
            except (PermissionError, OSError) as e:
                self.logger.warning(f"json_write attempt {attempt + 1} failed for {path}: {e}")
                if attempt < 2:
                    time.sleep(0.1)
                else:
                    self.logger.error(f"json_write FAILED after 3 attempts: {path}")
                    # Clean up temp file to avoid leaving garbage
                    try:
                        os.remove(temp_path)
                    except Exception:
                        pass

    def get_free_space_gb(self, path: str) -> float:
        try:
            if hasattr(shutil, "disk_usage"):
                return shutil.disk_usage(path).free / (1024 ** 3)
        except Exception as e:
            self.logger.debug(f"disk_usage failed: {e}")
        return -1.0

    def check_free_space(self, path: str, needed_gb: float, label: str = "") -> bool:
        free = self.get_free_space_gb(path)
        if free < 0:
            self.logger.warning(f"Cannot check free space for {label}")
            return True
        self.logger.debug(
            f"Free space at {path or '.'}: {free:.1f} GB, needed: {needed_gb:.1f} GB"
        )
        if free < needed_gb:
            self.logger.warning(
                f"Not enough space for {label}: {free:.1f} < {needed_gb:.1f} GB"
            )
            return False
        return True

    def safe_rmtree(self, path: str, max_retries: int = 3, delay: float = 0.5) -> bool:
        if not os.path.isdir(path):
            return True
        for attempt in range(1, max_retries + 1):
            try:
                shutil.rmtree(path)
                self.logger.debug(f"safe_rmtree succeeded: {path}")
                return True
            except Exception as e:
                self.logger.warning(f"safe_rmtree attempt {attempt} failed for {path}: {e}")
                if attempt < max_retries:
                    time.sleep(delay)
        self.logger.error(f"safe_rmtree FAILED after {max_retries} attempts: {path}")
        return False

    def safe_remove(self, path: str, max_retries: int = 3, delay: float = 0.5) -> bool:
        if not os.path.isfile(path):
            return True
        for attempt in range(1, max_retries + 1):
            try:
                os.remove(path)
                self.logger.debug(f"safe_remove succeeded: {path}")
                return True
            except Exception as e:
                self.logger.warning(f"safe_remove attempt {attempt} failed for {path}: {e}")
                if attempt < max_retries:
                    time.sleep(delay)
        self.logger.error(f"safe_remove FAILED after {max_retries} attempts: {path}")
        return False

    def copy_dir(self, src: str, dst: str) -> None:
        if os.path.isdir(dst):
            self.safe_rmtree(dst)
        shutil.copytree(src, dst)

    def copy_file(self, src: str, dst: str) -> None:
        shutil.copy2(src, dst)

    def extract_flat(self, zip_path: str, dest: str, skip: str) -> None:
        self.logger.info(f"Extracting {zip_path} -> {dest}")
        with zipfile.ZipFile(zip_path, "r") as z:
            for member in z.namelist():
                member_path = os.path.join(dest, member)
                if os.path.commonpath(
                    [os.path.abspath(dest), os.path.abspath(member_path)]
                ) != os.path.abspath(dest):
                    raise RuntimeError(f"Zip slip detected: {member}")
            z.extractall(dest)
        self.safe_remove(zip_path)
        entries = [e for e in os.listdir(dest) if e != os.path.basename(skip)]
        target_dir = None
        for e in entries:
            p = os.path.join(dest, e)
            if os.path.isdir(p):
                if os.path.isdir(os.path.join(p, "versions")) or os.path.isdir(os.path.join(p, "mods")):
                    target_dir = p
                    break
        if target_dir is not None:
            for item in os.listdir(target_dir):
                shutil.move(os.path.join(target_dir, item), os.path.join(dest, item))
            os.rmdir(target_dir)
        self.logger.info(f"Extraction complete: {dest}")

    def write_meta(self, d: str, name: str, version: str,
                   loader: str = "build", mc_version: str = "") -> None:
        self.json_write(
            os.path.join(d, ".build_meta.json"),
            {"display_name": name, "version": version,
             "loader": loader, "mc_version": mc_version}
        )


# ============================================================
#  DownloadManager
# ============================================================

class DownloadCancelled(RuntimeError):
    """Загрузка отменена пользователем; `.tmp` остаётся для докачки."""


class DownloadManager:
    """Сетевые запросы, кэш манифестов и версий с потокобезопасностью."""

    def __init__(self, logger: LoggerManager, config: ConfigManager,
                 fs: FileSystemManager, event_bus: EventBus):
        self.logger = logger
        self.config = config
        self.fs = fs
        self.event_bus = event_bus
        self._manifest_mem = None
        self._manifest_mem_time = 0
        self._versions_cache: dict[bool, list[str]] = {}
        self._manifest_lock = threading.Lock()
        self._versions_lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._cancel_lock = threading.Lock()

    # ---------- отмена / докачка ----------

    def cancel(self, task_id: str | None) -> bool:
        """Попросить загрузку остановиться; недокачанный `.tmp` сохранится."""
        if not task_id:
            return False
        with self._cancel_lock:
            ev = self._cancel_events.get(task_id)
        if ev is None:
            return False
        ev.set()
        return True

    def _cancel_event(self, task_id: str | None):
        if not task_id:
            return None
        with self._cancel_lock:
            ev = self._cancel_events.get(task_id)
            if ev is None:
                ev = threading.Event()
                self._cancel_events[task_id] = ev
            return ev

    def _cancel_done(self, task_id: str | None) -> None:
        if task_id:
            with self._cancel_lock:
                self._cancel_events.pop(task_id, None)

    def download(self, url: str, dest: str, task_id: str | None = None,
                 max_retries: int = 3,
                 status_text: str = "Downloading...",
                 emit_progress: bool = True) -> None:
        self.logger.info(f"Downloading {url} -> {dest}")
        cancel_ev = self._cancel_event(task_id)
        for attempt in range(1, max_retries + 1):
            try:
                # Докачка: если есть недокачанный файл, просим только хвост.
                have = os.path.getsize(dest) if os.path.isfile(dest) else 0
                headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Pownlauncher"}
                if have:
                    headers["Range"] = f"bytes={have}-"
                req = urllib.request.Request(url, headers=headers)
                last_update = 0
                with urllib.request.urlopen(req, timeout=120) as resp:
                    if have and getattr(resp, "status", 200) == 206:
                        mode, downloaded = "ab", have
                        total = have + int(resp.headers.get("Content-Length", 0))
                    else:
                        # Сервер не умеет Range — качаем заново.
                        mode, downloaded, have = "wb", 0, 0
                        total = int(resp.headers.get("Content-Length", 0))

                    def _emit(cur):
                        self.event_bus.emit(
                            "download_progress", task_id=task_id,
                            current=cur, total=total,
                            status_text=status_text
                        )
                    if task_id and emit_progress:
                        _emit(downloaded)
                    with open(dest, mode) as f:
                        while True:
                            if cancel_ev is not None and cancel_ev.is_set():
                                raise DownloadCancelled("Загрузка отменена")
                            chunk = resp.read(262144)
                            if not chunk:
                                break
                            f.write(chunk)
                            downloaded += len(chunk)
                            now = time.time()
                            if now - last_update > 0.2 and task_id and emit_progress:
                                _emit(downloaded)
                                last_update = now
                    if task_id and emit_progress:
                        _emit(downloaded)
                self._cancel_done(task_id)
                self.logger.info(f"Download complete: {dest} ({downloaded} bytes)")
                return
            except DownloadCancelled:
                self._cancel_done(task_id)
                self.logger.info(f"Download cancelled: {url}")
                raise
            except urllib.error.HTTPError as e:
                if e.code == 416 and os.path.isfile(dest):
                    # .tmp уже полный/битый — начинаем заново.
                    self.fs.safe_remove(dest)
                    continue
                if e.code in (404, 403, 410):
                    self.logger.error(f"Download failed (HTTP {e.code}): {url}")
                    raise RuntimeError(f"Файл не найден (HTTP {e.code}): {url}")
                if attempt < max_retries:
                    wait = 2 ** attempt
                    self.logger.warning(
                        f"Download attempt {attempt} failed (HTTP {e.code}). "
                        f"Retrying in {wait}s..."
                    )
                    time.sleep(wait)
                else:
                    self.logger.error(
                        f"Download failed after {max_retries} attempts (HTTP {e.code})"
                    )
                    raise
            except Exception as e:
                if attempt < max_retries:
                    wait = 2 ** attempt
                    self.logger.warning(
                        f"Download attempt {attempt} failed: {e}. "
                        f"Retrying in {wait}s..."
                    )
                    time.sleep(wait)
                else:
                    self.logger.error(
                        f"Download failed after {max_retries} attempts: {e}"
                    )
                    raise

    def fetch_manifest(self, force: bool = False) -> dict:
        now = time.time()
        if not force and self._manifest_mem is not None and \
           now - self._manifest_mem_time < self.config.manifest_cache_ttl:
            self.logger.debug("Using in-memory manifest cache")
            return self._manifest_mem

        cache_path = self.config.manifest_cache_path
        if not force and os.path.isfile(cache_path):
            try:
                mtime = os.path.getmtime(cache_path)
                if now - mtime < self.config.manifest_cache_ttl:
                    data = self.fs.json_read(cache_path)
                    if data is not None:
                        with self._manifest_lock:
                            self._manifest_mem = data
                            self._manifest_mem_time = now
                        self.logger.debug("Using disk manifest cache")
                        return data
            except OSError as e:
                self.logger.debug(f"Cache read error: {e}")

        data = None
        fetched_ok = False
        try:
            self.logger.info(f"Fetching manifest from {self.config.manifest_url}")
            req = urllib.request.Request(
                self.config.manifest_url,
                headers={"User-Agent": "Mozilla/5.0 Pownlauncher"}
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict):
                self.fs.json_write(cache_path, data)
                fetched_ok = True
        except Exception as e:
            self.logger.error(f"Failed to fetch manifest: {e}")

        if data is None:
            data = self.fs.json_read(cache_path)

        with self._manifest_lock:
            if not force and self._manifest_mem is not None and \
               now - self._manifest_mem_time < self.config.manifest_cache_ttl:
                self.logger.debug("Using in-memory manifest cache (post-fetch race)")
                return self._manifest_mem
            self._manifest_mem = data if data is not None else {}
            # при неудаче сети повторяем попытку через минуту, а не через час
            self._manifest_mem_time = now if fetched_ok else now - self.config.manifest_cache_ttl + 60
            if not self._manifest_mem:
                self.logger.warning("No manifest available (offline and no cache)")
            return self._manifest_mem

    def cached_manifest(self) -> dict:
        """Манифест без блокирующего запроса в сеть (для UI-потока).

        Чистое чтение: память, иначе диск. Никакой сети/фоновых обновлений —
        сетевое обновление делается явно через `fetch_manifest`."""
        if self._manifest_mem is not None:
            return self._manifest_mem
        return self.fs.json_read(self.config.manifest_cache_path) or {}

    def manifest_info(self) -> dict:
        builds = self.cached_manifest()
        cache_path = self.config.manifest_cache_path
        cached = os.path.isfile(cache_path)
        age = None
        if cached:
            try:
                age = time.time() - os.path.getmtime(cache_path)
            except OSError:
                pass
        return {
            "cached": cached,
            "age_seconds": age,
            "count": len(builds),
            "online": bool(cached and age is not None and age < self.config.manifest_cache_ttl),
        }

    def _load_versions_cache(self) -> list[str] | None:
        try:
            path = self.config.versions_cache_file
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list) and data:
                    return data
        except Exception as e:
            self.logger.debug(f"versions cache read failed: {e}")
        return None

    def _save_versions_cache(self, versions: list[str]) -> None:
        try:
            with open(self.config.versions_cache_file, "w", encoding="utf-8") as f:
                json.dump(versions, f)
        except Exception as e:
            self.logger.error(f"versions cache save failed: {e}")

    def get_available_versions(self, release_only: bool = True) -> list[str]:
        if release_only in self._versions_cache:
            return self._versions_cache[release_only]

        cached = self._load_versions_cache() if release_only else None
        if cached is not None:
            try:
                mtime = os.path.getmtime(self.config.versions_cache_file)
                age = time.time() - mtime
                if age < self.config.versions_cache_ttl:
                    with self._versions_lock:
                        self._versions_cache[release_only] = cached
                    self.logger.debug(f"versions cache hit (disk, age={int(age)}s)")
                    return cached
                self.logger.debug(f"versions cache stale (disk, age={int(age)}s), refreshing...")
            except OSError:
                pass

        result = None
        try:
            versions = mll.utils.get_version_list()
            if release_only:
                versions = [v for v in versions if v["type"] == "release"]
            ids = [v["id"] for v in versions]
            result = [
                vid for vid in ids
                if not (m := self.config.legacy_re.match(vid)) or int(m.group(1)) >= 6
            ]
            if release_only:
                self._save_versions_cache(result)
            self.logger.info(f"versions fetched from network, count={len(result)}")
        except Exception as e:
            self.logger.error(f"versions fetch failed: {e}")

        with self._versions_lock:
            if release_only in self._versions_cache:
                return self._versions_cache[release_only]
            if result is not None:
                self._versions_cache[release_only] = result
                return result
            if cached is not None:
                self.logger.info("versions fallback to stale disk cache")
                self._versions_cache[release_only] = cached
                return cached
            fallback = ["1.20.1", "1.19.4", "1.18.2", "1.16.5", "1.12.2"]
            self._versions_cache[release_only] = fallback
            return fallback


# ============================================================
#  JavaManager
# ============================================================

class JavaManager:
    """Поиск, проверка и автозагрузка JRE."""

    def __init__(self, logger: LoggerManager, config: ConfigManager,
                 fs: FileSystemManager, dl: DownloadManager):
        self.logger = logger
        self.config = config
        self.fs = fs
        self.dl = dl
        self._major_cache: dict[str, int] = {}

    def _java_major(self, exe: str) -> int | None:
        if exe in self._major_cache:
            return self._major_cache[exe]
        result = self._java_major_uncached(exe)
        if result is not None:
            self._major_cache[exe] = result
        return result

    def _java_major_uncached(self, exe: str) -> int | None:
        try:
            kw = {}
            if sys.platform == "win32":
                kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            r = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=10, **kw)
            out = r.stderr or r.stdout
            m = re.search(r'version "(\d+)(?:\.(\d+))?', out)
            if not m:
                return None
            major = int(m.group(1))
            return int(m.group(2)) if major == 1 and m.group(2) else major
        except Exception as e:
            self.logger.debug(f"Java check failed for {exe}: {e}")
            return None

    def _find_java(self, need: int) -> str | None:
        exe = "java.exe" if platform.system() == "Windows" else "java"
        candidates = []
        for p in os.environ.get("PATH", "").split(os.pathsep):
            c = os.path.join(p, exe)
            if os.path.isfile(c):
                candidates.append(c)
        jh = os.environ.get("JAVA_HOME", "")
        if jh:
            c = os.path.join(jh, "bin", exe)
            if os.path.isfile(c):
                candidates.append(c)
        jr = self.config.java_dir()
        if os.path.isdir(jr):
            # Сначала проверяем плоскую структуру (bin/ прямо в java_dir)
            flat_bin = os.path.join(jr, "bin", exe)
            if os.path.isfile(flat_bin):
                candidates.append(flat_bin)
            # Затем проверяем вложенную структуру (jdk*/bin/)
            for n in os.listdir(jr):
                c = os.path.join(jr, n, "bin", exe)
                if os.path.isfile(c):
                    candidates.append(c)
        for c in dict.fromkeys(candidates):
            if self._java_major(c) == need:
                self.logger.debug(f"Found Java {need} at {c}")
                return c
        self.logger.debug(f"Java {need} not found in candidates")
        return None

    def java_for_mc(self, mc: str) -> int:
        m = re.match(r"^1\.(\d+)(?:\.(\d+))?", mc)
        if not m:
            # новая схема версий (26.1, 26.1.2 ...): Minecraft 26.x требует Java 25
            y = re.match(r"^(\d{2,})\.", mc)
            if y and int(y.group(1)) >= 26:
                return 25
            return 17
        major = int(m.group(1))
        minor = int(m.group(2)) if m.group(2) else 0
        if major < 17:
            return 8
        if major == 20 and minor >= 5:
            return 21
        if major >= 21:
            return 21
        return 17

    def _adoptium_platform(self) -> str:
        system = platform.system().lower()
        machine = platform.machine().lower()
        arch_map = {
            "amd64": "x64", "x86_64": "x64",
            "i386": "x86", "i686": "x86",
            "arm64": "aarch64", "aarch64": "aarch64",
            "armv7l": "arm", "armv6l": "arm",
        }
        arch = arch_map.get(machine, "x64")
        if system == "windows":
            return f"windows/{arch}"
        elif system == "linux":
            return f"linux/{arch}"
        elif system == "darwin":
            return f"mac/{arch}"
        else:
            self.logger.warning(f"Unknown platform {system}/{machine}, falling back to windows/x64")
            return "windows/x64"

    def get_java(self, need: int = 17) -> str:
        found = self._find_java(need)
        if found:
            return found
        plat = self._adoptium_platform()
        url = f"https://api.adoptium.net/v3/binary/latest/{need}/ga/{plat}/jre/hotspot/normal/eclipse"
        self.logger.info(f"Downloading Java {need} for {plat} from {url}")
        jr = self.config.java_dir()
        os.makedirs(jr, exist_ok=True)
        zp = os.path.join(jr, f"jre{need}.zip")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                with open(zp, "wb") as f:
                    f.write(r.read())
            self.logger.info(f"Java {need} downloaded ({os.path.getsize(zp)} bytes)")
        except Exception as e:
            self.logger.error(f"Failed to download Java {need}: {e}")
            raise RuntimeError(f"Не удалось скачать Java {need}: {e}")
        if zipfile.is_zipfile(zp):
            with zipfile.ZipFile(zp, "r") as z:
                z.extractall(jr)
        else:
            import tarfile
            with tarfile.open(zp) as t:
                t.extractall(jr)
        os.remove(zp)
        found = self._find_java(need)
        if not found:
            self.logger.error("Java downloaded but not found after extraction")
            raise RuntimeError("Java скачана, но не найдена после распаковки")
        self.logger.info(f"Java {need} ready at {found}")
        return found


# ============================================================
#  InstallationManager
# ============================================================

class InstallationManager:
    """Установка vanilla/modloader, распаковка, защита от Zip Slip."""

    def __init__(self, logger: LoggerManager, config: ConfigManager,
                 fs: FileSystemManager, dl: DownloadManager,
                 java: JavaManager, event_bus: EventBus):
        self.logger = logger
        self.config = config
        self.fs = fs
        self.dl = dl
        self.java = java
        self.event_bus = event_bus
        self._active: set[str] = set()

    def _has_neoforge(self) -> bool:
        if not hasattr(mll, "mod_loader"):
            return False
        try:
            return "neoforge" in mll.mod_loader.list_mod_loader()
        except Exception as e:
            self.logger.debug(f"mod_loader.list_mod_loader() failed: {e}")
            return False

    def _has_quilt(self) -> bool:
        return hasattr(mll, "quilt")

    def _get_neoforge_loader(self):
        return mll.mod_loader.get_mod_loader("neoforge")

    def is_loader_supported(self, mc: str, loader: str) -> bool:
        if loader == "vanilla":
            return True
        if loader == "forge":
            return mll.forge.find_forge_version(mc) is not None
        m = self.config.legacy_re.match(mc)
        modern = m is None and re.match(r"^\d{2,}\.\d+", mc) is not None
        if m is None and not modern:
            return False
        v = int(m.group(1)) if m else 999
        if loader == "fabric":
            return v >= 14
        if loader == "neoforge":
            if not self._has_neoforge():
                return False
            try:
                return self._get_neoforge_loader().is_minecraft_version_supported(mc)
            except Exception as e:
                self.logger.debug(f"NeoForge version check failed for {mc}: {e}")
                return False
        if loader == "quilt":
            if not self._has_quilt():
                return False
            return v >= 18
        return False

    def cleanup_broken(self) -> None:
        root = self.config.custom_dir("")
        if not os.path.isdir(root):
            return
        for n in os.listdir(root):
            p = os.path.join(root, n)
            if p in self._active:
                continue
            if os.path.isdir(p) and os.path.isfile(os.path.join(p, ".installing")):
                self.logger.warning(f"Cleaning up broken install: {n}")
                self._rescue_worlds(p, n)
                self.fs.safe_rmtree(p)

    def is_custom_installed(self, name: str) -> bool:
        d = self.config.custom_dir(name)
        if not os.path.isdir(d) or os.path.isfile(os.path.join(d, ".installing")):
            return False
        if os.path.isfile(os.path.join(d, ".build_meta.json")):
            return True
        vd = os.path.join(d, "versions")
        return os.path.isdir(vd) and len(os.listdir(vd)) > 0

    def _mll_callback_adapter(self, task_id: str | None, plan: list | None = None):
        """Адаптер callback minecraft-launcher-lib -> EventBus.

        Все этапы и внутренние фазы складываются в одну монотонную полосу
        0..100 по весам `plan` (ключ, название[, вес]). Поэтому полоса больше
        не доходит до 100% на каждом этапе и не начинает заново.
        """
        if task_id is None:
            return {"setStatus": lambda t: None,
                    "setProgress": lambda v: None,
                    "setMax": lambda v: None,
                    "beginStage": lambda key, lock=False: None}

        plan = plan or []
        weights = {p[0]: float(p[2]) if len(p) > 2 else 1.0 for p in plan}
        names = {p[0]: p[1] for p in plan}
        total_w = sum(weights.values()) or 1.0

        st = {
            "key": None,        # текущая группа этапов (java/libs/assets/runtime/loader)
            "name": "Подготовка…",
            "floor": 0.0,       # доля (0..1), с которой начинается группа
            "weight": 0.0,      # доля группы в общей полосе
            "done": 0.0,        # сумма долей завершённых групп
            "sub_base": 0.0,    # достигнутая часть внутри группы (0..1)
            "cur": 0, "max": 0,
            "last": 0.0,        # последняя отданная доля — полоса только растёт
            "seen": set(),
        }

        def within():
            frac = min(max(st["cur"], 0) / st["max"], 1.0) if st["max"] > 0 else 0.0
            return st["sub_base"] + (1.0 - st["sub_base"]) * frac

        def emit():
            value = st["floor"] + st["weight"] * within()
            value = min(max(value, st["last"]), 0.999)
            st["last"] = value
            self.event_bus.emit(
                "download_progress", task_id=task_id,
                current=value * 100.0, total=100.0, status_text=st["name"])

        def open_group(key, name=None):
            if key == st["key"] or key is None:
                return
            if st["key"] is not None:
                st["done"] += st["weight"]
            if key in st["seen"]:
                weight = 0.0
            else:
                st["seen"].add(key)
                weight = weights.get(key, 0.0) / total_w
            st["key"] = key
            st["floor"] = st["done"]
            st["weight"] = weight
            st["sub_base"] = 0.0
            st["cur"], st["max"] = 0, 0
            st["name"] = name or names.get(key) or st["name"]

        def group_for(text):
            # После beginStage("loader") всё относится к установке лоадера.
            if st["key"] == "loader":
                return "loader"
            t = (text or "").lower()
            if "librar" in t:
                return "libs"
            if "asset" in t:
                return "assets"
            if "runtime" in t or "java" in t:
                return "runtime"
            return st["key"]

        def begin_stage(key, lock=False):
            open_group(key, names.get(key))
            emit()

        def set_status(text):
            key = group_for(text)
            if key is not None:
                open_group(key)
            emit()

        def set_progress(value):
            try:
                st["cur"] = int(value)
            except (TypeError, ValueError):
                st["cur"] = 0
            emit()

        def set_max(value):
            try:
                new_max = max(int(value), 0)
            except (TypeError, ValueError):
                new_max = 0
            if st["max"] > 0:
                # Новая подфаза внутри группы: фиксируем уже достигнутое.
                st["sub_base"] = within()
            st["max"] = new_max
            st["cur"] = 0
            emit()

        return {"setStatus": set_status, "setProgress": set_progress,
                "setMax": set_max, "beginStage": begin_stage}

    def _worlds_backup(self, name: str) -> str:
        return os.path.join(self.config.base_dir, "backups", "worlds", name, "saves")

    def _restore_worlds(self, d: str, name: str | None) -> bool:
        """Скопировать миры из резервной копии в установленную версию (копия остаётся)."""
        if not name:
            return False
        src = self._worlds_backup(name)
        if not os.path.isdir(src):
            return False
        try:
            shutil.copytree(src, os.path.join(d, "saves"), dirs_exist_ok=True)
        except Exception as e:
            self.logger.error(f"Failed to restore worlds for '{name}': {e}")
            return False
        self.logger.info(f"Worlds restored for '{name}' (backup kept)")
        return True

    def _rescue_worlds(self, d: str, name: str) -> None:
        """Перед удалением сломанной установки сохранить её миры в backups."""
        saves = os.path.join(d, "saves")
        try:
            if os.path.isdir(saves) and os.listdir(saves):
                dst = self._worlds_backup(name)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copytree(saves, dst, dirs_exist_ok=True)
                self.logger.info(f"Worlds of broken install '{name}' saved to {dst}")
        except Exception as e:
            self.logger.error(f"Failed to rescue worlds for '{name}': {e}")

    def _retry(self, fn, attempts: int = 3):
        """Повторить установку при сбое загрузки (пустой/битый файл, обрыв сети).

        minecraft-launcher-lib пропускает уже скачанные корректные файлы,
        поэтому повтор докачивает только недостающее."""
        import requests
        for i in range(attempts):
            try:
                return fn()
            except Exception as e:
                transient = (isinstance(e, (requests.exceptions.RequestException, OSError))
                             or "checksum" in str(e).lower())
                if not transient or i == attempts - 1:
                    raise
                self.logger.warning(f"Download failed ({e}); retry {i + 2}/{attempts}")
                time.sleep(2 * (i + 1))

    def _install_core(self, d: str, mc: str, loader: str,
                      task_id: str | None = None, name: str | None = None) -> str:
        self.logger.info(f"Starting install: {mc} / {loader} -> {d}")
        self._active.add(d)
        try:
            os.makedirs(d, exist_ok=True)
            flag = os.path.join(d, ".installing")
            open(flag, "w").close()
            if not self.fs.check_free_space(self.config.base_dir, 2.0, f"{mc}-{loader}"):
                raise RuntimeError("Недостаточно свободного места на диске (нужно минимум 2 ГБ)")
            if loader == "vanilla":
                plan = [("java", "Java", 5),
                        ("libs", "Библиотеки Minecraft", 40),
                        ("assets", "Ресурсы игры", 45),
                        ("runtime", "Среда Java для игры", 10)]
            else:
                plan = [("java", "Java", 5),
                        ("libs", "Библиотеки Minecraft", 25),
                        ("assets", "Ресурсы игры", 35),
                        ("runtime", "Среда Java для игры", 10),
                        ("loader", f"Установка {loader.capitalize()}", 25)]
            mll_cb = self._mll_callback_adapter(task_id, plan)
            mll_cb["beginStage"]("java")
            java_exe = self.java.get_java(self.java.java_for_mc(mc))
            self._retry(lambda: mll.install.install_minecraft_version(
                version=mc, minecraft_directory=d, callback=mll_cb
            ))
            os.makedirs(os.path.join(d, "mods"), exist_ok=True)
            self._restore_worlds(d, name)
            vd = os.path.join(d, "versions")
            if loader == "vanilla":
                if task_id:
                    self.event_bus.emit(
                        "download_progress", task_id=task_id,
                        current=100, total=100, status_text="Vanilla install complete"
                    )
                self.logger.info(f"Vanilla install complete: {mc}")
                if task_id:
                    self.event_bus.emit(
                        "task_finished", task_id=task_id,
                        success=True, message=f"Vanilla {mc} installed"
                    )
                return mc
            if loader == "forge":
                fv = mll.forge.find_forge_version(mc)
                if fv is None:
                    raise RuntimeError(f"No Forge for {mc}")
                mll_cb["beginStage"]("loader", lock=True)
                self.logger.info(f"Installing Forge {fv}")
                self._retry(lambda: mll.forge.install_forge_version(fv, d, callback=mll_cb, java=java_exe))
                cands = [n for n in os.listdir(vd) if n != mc and mc in n]
                result = cands[0] if cands else fv
                if task_id:
                    self.event_bus.emit(
                        "task_finished", task_id=task_id,
                        success=True, message=f"Forge {mc} installed"
                    )
                return result
            if loader == "fabric":
                mll_cb["beginStage"]("loader", lock=True)
                self.logger.info(f"Installing Fabric for {mc}")
                self._retry(lambda: mll.fabric.install_fabric(mc, d, callback=mll_cb))
                cands = [n for n in os.listdir(vd) if n.startswith("fabric-loader") and mc in n]
                result = cands[0] if cands else next((n for n in os.listdir(vd) if n != mc), f"fabric-loader-{mc}")
                if task_id:
                    self.event_bus.emit(
                        "task_finished", task_id=task_id,
                        success=True, message=f"Fabric {mc} installed"
                    )
                return result
            if loader == "neoforge":
                if not self._has_neoforge():
                    raise RuntimeError(
                        "NeoForge не поддерживается установленной версией minecraft-launcher-lib "
                        "(нужна версия >= 8.0, использующая mod_loader). "
                        "Обновите: pip install --upgrade minecraft-launcher-lib"
                    )
                mll_cb["beginStage"]("loader", lock=True)
                self.logger.info(f"Installing NeoForge for {mc}")
                nf_loader = self._get_neoforge_loader()
                installed_vid = self._retry(lambda: nf_loader.install(mc, d, callback=mll_cb, java=java_exe))
                self.logger.info(f"NeoForge installed: {installed_vid}")
                if task_id:
                    self.event_bus.emit(
                        "task_finished", task_id=task_id,
                        success=True, message=f"NeoForge {mc} installed"
                    )
                return installed_vid
            if loader == "quilt":
                if not self._has_quilt():
                    raise RuntimeError(
                        "Quilt не поддерживается установленной версией minecraft-launcher-lib. "
                        "Обновите: pip install --upgrade minecraft-launcher-lib"
                    )
                mll_cb["beginStage"]("loader", lock=True)
                self.logger.info(f"Installing Quilt for {mc}")
                self._retry(lambda: mll.quilt.install_quilt(mc, d, callback=mll_cb, java=java_exe))
                cands = [n for n in os.listdir(vd) if n.startswith("quilt-loader") and mc in n]
                result = cands[0] if cands else next((n for n in os.listdir(vd) if n != mc), f"quilt-loader-{mc}")
                if task_id:
                    self.event_bus.emit(
                        "task_finished", task_id=task_id,
                        success=True, message=f"Quilt {mc} installed"
                    )
                return result
            raise ValueError(f"Unknown loader: {loader}")
        except Exception as e:
            self.logger.exception(f"Install failed for {mc}/{loader}: {e}")
            self.fs.safe_rmtree(d)
            if task_id:
                self.event_bus.emit(
                    "task_finished", task_id=task_id,
                    success=False, message=str(e)
                )
            raise
        finally:
            self._active.discard(d)
            flag = os.path.join(d, ".installing")
            if os.path.isfile(flag):
                os.remove(flag)

    def install_custom(self, mc: str, loader: str, name: str,
                       task_id: str | None = None) -> str:
        return self._install_core(self.config.custom_dir(name), mc, loader, task_id, name)

    def installed_build_version(self, name: str) -> str | None:
        meta = self.fs.json_read(os.path.join(self.config.custom_dir(name), ".build_meta.json"))
        return meta.get("version") if meta else None

    def is_build_update_available(self, name: str, manifest: dict | None = None) -> bool:
        builds = manifest if manifest is not None else self.dl.fetch_manifest()
        info = builds.get(name)
        if not info or not os.path.isdir(self.config.custom_dir(name)):
            return False
        inst = self.installed_build_version(name)
        return inst is None or inst != info.get("version", "")

    def download_build(self, name: str, url: str | None = None,
                       task_id: str | None = None) -> None:
        builds = self.dl.fetch_manifest()
        info = builds.get(name)
        if info is None:
            raise ValueError(f"Build '{name}' not found")
        url = url or info.get("url")
        if not url:
            raise ValueError(f"No URL for '{name}'")
        d = self.config.custom_dir(name)
        if os.path.isdir(d):
            raise RuntimeError("Already installed")
        if not self.fs.check_free_space(self.config.base_dir, 3.0, f"build {name}"):
            raise RuntimeError("Недостаточно свободного места на диске (нужно минимум 3 ГБ)")
        os.makedirs(d, exist_ok=True)
        flag = os.path.join(d, ".installing")
        open(flag, "w").close()
        self.logger.info(f"Downloading build '{name}' from {url}")
        self._active.add(d)
        try:
            if task_id:
                self.event_bus.emit(
                    "download_progress", task_id=task_id,
                    current=0, total=100, status_text="Скачивание"
                )
            zp = os.path.join(d, "_dl.zip")
            self.dl.download(url, zp, task_id=task_id, status_text="Скачивание")
            if task_id:
                self.event_bus.emit(
                    "download_progress", task_id=task_id,
                    current=0, total=100, status_text="Распаковка"
                )
            self.fs.extract_flat(zp, d, flag)
            self.fs.write_meta(
                d, name, info.get("version", ""),
                info.get("loader", "build"), info.get("mc_version", "")
            )
            self._restore_worlds(d, name)
            self.logger.info(f"Build '{name}' installed successfully")
            if task_id:
                self.event_bus.emit(
                    "task_finished", task_id=task_id,
                    success=True, message=f"Build '{name}' installed"
                )
        except Exception as e:
            self.logger.exception(f"Build download failed: {e}")
            self.fs.safe_rmtree(d)
            if task_id:
                self.event_bus.emit(
                    "task_finished", task_id=task_id,
                    success=False, message=str(e)
                )
            raise
        finally:
            self._active.discard(d)
            if os.path.isfile(flag):
                os.remove(flag)

    def update_build(self, name: str, task_id: str | None = None) -> None:
        builds = self.dl.fetch_manifest()
        info = builds.get(name)
        if not info:
            raise ValueError(f"Unknown build: {name}")
        d = self.config.custom_dir(name)
        if not os.path.isdir(d):
            raise RuntimeError("Not installed")
        url = info.get("url")
        if not url:
            raise ValueError(f"No URL for '{name}'")
        if not self.fs.check_free_space(self.config.base_dir, 3.0, f"update {name}"):
            raise RuntimeError("Недостаточно свободного места для обновления (нужно минимум 3 ГБ)")
        bak = d + "_bak"
        if os.path.isdir(bak):
            self.fs.safe_rmtree(bak)
        os.makedirs(bak, exist_ok=True)
        flag = os.path.join(d, ".installing")
        open(flag, "w").close()
        self.logger.info(f"Updating build '{name}'")
        self._active.add(d)
        try:
            if task_id:
                self.event_bus.emit(
                    "download_progress", task_id=task_id,
                    current=0, total=0, status_text="Резервная копия"
                )
            for item in self.config.preserve_on_update:
                src = os.path.join(d, item)
                if not os.path.exists(src):
                    continue
                dst = os.path.join(bak, item)
                if os.path.isdir(src):
                    self.fs.copy_dir(src, dst)
                else:
                    self.fs.copy_file(src, dst)
            if task_id:
                self.event_bus.emit(
                    "download_progress", task_id=task_id,
                    current=0, total=100, status_text="Обновление"
                )
            for e in os.listdir(d):
                if e == os.path.basename(flag):
                    continue
                p = os.path.join(d, e)
                if os.path.isdir(p):
                    self.fs.safe_rmtree(p)
                else:
                    self.fs.safe_remove(p)
            if task_id:
                self.event_bus.emit(
                    "download_progress", task_id=task_id,
                    current=0, total=100, status_text="Скачивание"
                )
            zp = os.path.join(d, "_dl.zip")
            self.dl.download(url, zp, task_id=task_id, status_text="Скачивание")
            if task_id:
                self.event_bus.emit(
                    "download_progress", task_id=task_id,
                    current=0, total=100, status_text="Распаковка"
                )
            self.fs.extract_flat(zp, d, flag)
            if task_id:
                self.event_bus.emit(
                    "download_progress", task_id=task_id,
                    current=0, total=100, status_text="Восстановление данных"
                )
            for item in self.config.preserve_on_update:
                src = os.path.join(bak, item)
                if not os.path.exists(src):
                    continue
                dst = os.path.join(d, item)
                if os.path.isdir(src):
                    self.fs.copy_dir(src, dst)
                else:
                    self.fs.copy_file(src, dst)
            self.fs.write_meta(
                d, name, info.get("version", ""),
                info.get("loader", "build"), info.get("mc_version", "")
            )
            self.logger.info(f"Build '{name}' updated successfully")
            if task_id:
                self.event_bus.emit(
                    "task_finished", task_id=task_id,
                    success=True, message=f"Build '{name}' updated"
                )
        except Exception as e:
            self.logger.exception(f"Build update failed: {e}")
            if task_id:
                self.event_bus.emit(
                    "download_progress", task_id=task_id,
                    current=0, total=0, status_text="Error, restoring backup..."
                )
            for item in self.config.preserve_on_update:
                src = os.path.join(bak, item)
                if not os.path.exists(src):
                    continue
                dst = os.path.join(d, item)
                try:
                    if os.path.isdir(src):
                        self.fs.copy_dir(src, dst)
                    else:
                        self.fs.copy_file(src, dst)
                except Exception as restore_err:
                    self.logger.error(f"Failed to restore {item}: {restore_err}")
            if task_id:
                self.event_bus.emit(
                    "task_finished", task_id=task_id,
                    success=False, message=str(e)
                )
            raise
        finally:
            self._active.discard(d)
            self.fs.safe_rmtree(bak)
            if os.path.isfile(flag):
                os.remove(flag)


# ============================================================
#  ModManager — загрузка модов со сторонних сайтов (Modrinth)
# ============================================================

# Лоадеры, под которые качаются моды (совпадают с именами Modrinth)
MOD_LOADERS = ("fabric", "forge", "neoforge", "quilt")

MODRINTH_API = "https://api.modrinth.com/v2"
# Modrinth требует уникальный, идентифицирующий User-Agent
MODRINTH_UA = f"Pownlauncher/{APP_VERSION} (+https://github.com/qweqwe24011-debug/Pownlauncher)"

_MOD_FNAME_BAD = re.compile(r"[^A-Za-z0-9._+-]")


class ModManager:
    """Поиск и загрузка отдельных модов (`.jar`) в `custom/<инстанс>/mods/`.

    Источники: Modrinth (без ключа) + прямая HTTPS-ссылка на `.jar`.
    Ничего не выполняет; только скачивает файл. Прогресс — через EventBus
    (`download_progress`/`task_finished`, одна полоса + слово этапа).
    """

    def __init__(self, logger, config, fs, dl, event_bus):
        self.logger = logger
        self.config = config
        self.fs = fs
        self.dl = dl
        self.event_bus = event_bus

    # ---------- пути / инстанс ----------

    def _instance_dir(self, name: str) -> str:
        return self.config.custom_dir(name)

    def mods_dir(self, name: str) -> str:
        return os.path.join(self._instance_dir(name), "mods")

    def _meta_path(self, name: str) -> str:
        return os.path.join(self.mods_dir(name), ".mods_meta.json")

    def _instance_meta(self, name: str) -> dict:
        return self.fs.json_read(os.path.join(self._instance_dir(name), ".build_meta.json")) or {}

    def instance_loader(self, name: str) -> str:
        """Лоадер инстанса: `.build_meta.json` → суффикс папки → vanilla."""
        loader = (self._instance_meta(name).get("loader") or "").lower()
        if loader in MOD_LOADERS:
            return loader
        if loader == "build":
            # сборки обычно модовые; оставляем как есть, не угадываем
            return loader
        if "-" in name:
            tail = name.rsplit("-", 1)[1].lower()
            if tail in MOD_LOADERS:
                return tail
        return "vanilla"

    def instance_mc(self, name: str) -> str:
        meta = self._instance_meta(name)
        if meta.get("mc_version"):
            return meta["mc_version"]
        if "-" in name:
            head = name.rsplit("-", 1)[0]
            if re.match(r"^\d", head):
                return head
        return name

    def _require_mod_loader(self, loader: str) -> str:
        loader = (loader or "").lower()
        if loader not in MOD_LOADERS:
            raise RuntimeError(
                f"Моды качаются только для модлоадеров {', '.join(MOD_LOADERS)}; "
                f"этот экземпляр: {loader or 'vanilla'}. Поставьте Forge/Fabric/NeoForge/Quilt."
            )
        return loader

    # ---------- Modrinth API ----------

    def _fetch_json(self, url: str):
        if not url.lower().startswith("https://"):
            raise RuntimeError(f"Только HTTPS: {url}")
        req = urllib.request.Request(url, headers={"User-Agent": MODRINTH_UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def search_modrinth(self, query: str, loader: str | None = None, mc: str | None = None,
                        limit: int = 20, offset: int = 0, project_type: str = "mod",
                        index: str = "relevance", categories: list[str] | None = None,
                        open_source: bool = False) -> list[dict]:
        """`GET /v2/search`. Фасеты: тип, категории, версия MC, open-source.

        У Modrinth нет `project_type=datapack`: датапак — это мод с лоадером
        `datapack`, поэтому фильтруем по `categories:datapack`.
        """
        if project_type == "datapack":
            facets = [["categories:datapack"]]
        else:
            facets = [[f"project_type:{project_type}"]]
            if loader and loader != "vanilla":
                facets.append([f"categories:{loader}"])
        for cat in categories or []:
            if cat and cat != "datapack":
                facets.append([f"categories:{cat}"])
        if mc:
            facets.append([f"versions:{mc}"])
        if open_source:
            facets.append(["open_source:true"])
        params = {"query": query or "", "limit": int(limit), "offset": int(offset),
                  "index": index, "facets": json.dumps(facets)}
        url = MODRINTH_API + "/search?" + urllib.parse.urlencode(params)
        data = self._fetch_json(url)
        hits = data.get("hits", []) if isinstance(data, dict) else []
        return [{
            "project_id": h.get("project_id"),
            "slug": h.get("slug"),
            "title": h.get("title"),
            "description": h.get("description", ""),
            "categories": h.get("categories", []),
            "downloads": h.get("downloads", 0),
            "icon_url": h.get("icon_url"),
            "project_type": h.get("project_type"),
            "versions": h.get("versions", []),
            "latest_version": h.get("latest_version"),
        } for h in hits]

    def modrinth_versions(self, project: str, loader: str | None = None, mc: str | None = None) -> list[dict]:
        """`GET /v2/project/{id|slug}/version` с фильтрами `loaders`/`game_versions`."""
        params = {"include_changelog": "false"}
        if loader and loader != "vanilla":
            params["loaders"] = json.dumps([loader])
        if mc:
            params["game_versions"] = json.dumps([mc])
        pid = urllib.parse.quote(project, safe="")
        url = MODRINTH_API + f"/project/{pid}/version?" + urllib.parse.urlencode(params)
        data = self._fetch_json(url)
        return data if isinstance(data, list) else []

    def modrinth_project(self, project: str) -> dict:
        """Полная карточка проекта: `GET /v2/project/{id|slug}` (`title`,`description`,`body`,`icon_url`,`gallery`,...)."""
        pid = urllib.parse.quote(project, safe="")
        data = self._fetch_json(MODRINTH_API + f"/project/{pid}")
        return data if isinstance(data, dict) else {}

    # ---------- выбор файла ----------

    @staticmethod
    def _pick_jar(version: dict) -> dict | None:
        """Основной `.jar` (`primary`), без sources/javadoc; иначе первый `.jar`."""
        files = version.get("files", []) or []
        jars = [f for f in files
                if str(f.get("filename", "")).lower().endswith(".jar")
                and (f.get("file_type") in (None, "", "unknown"))]
        for f in jars:
            if f.get("primary"):
                return f
        return jars[0] if jars else None

    @staticmethod
    def _safe_mod_filename(name: str) -> str:
        name = os.path.basename((name or "").strip()).replace("\\", "/").split("/")[-1]
        name = _MOD_FNAME_BAD.sub("_", name)
        if not name or name in (".", "..") or name.startswith("."):
            raise RuntimeError(f"Недопустимое имя файла мода: {name!r}")
        if ".." in name:
            raise RuntimeError(f"Недопустимое имя файла мода: {name!r}")
        if not name.lower().endswith(".jar"):
            name += ".jar"
        return name

    # ---------- скачивание ----------

    def _verify_hashes(self, path: str, sha512: str | None, sha1: str | None) -> None:
        want512 = (sha512 or "").lower().strip()
        want1 = (sha1 or "").lower().strip()
        if not want512 and not want1:
            return
        h512 = hashlib.sha512(); h1 = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h512.update(chunk); h1.update(chunk)
        if want512 and h512.hexdigest().lower() != want512:
            raise RuntimeError("sha512 мода не совпал — файл удалён")
        if want1 and h1.hexdigest().lower() != want1:
            raise RuntimeError("sha1 мода не совпал — файл удалён")

    def _load_meta(self, name: str) -> dict:
        return self.fs.json_read(self._meta_path(name)) or {}

    def _save_meta(self, name: str, data: dict) -> None:
        self.fs.json_write(self._meta_path(name), data)

    def download_mod_jar(self, instance: str, url: str, filename: str | None = None,
                         sha512: str | None = None, sha1: str | None = None,
                         task_id: str | None = None, source_meta: dict | None = None) -> dict:
        """Скачать `.jar` в `mods/`. Атомарно (tmp→rename), сверка хеша, EventBus."""
        if not str(url).lower().startswith("https://"):
            raise RuntimeError(f"Только HTTPS-ссылки на моды: {url}")
        mods = self.mods_dir(instance)
        os.makedirs(mods, exist_ok=True)
        fname = self._safe_mod_filename(filename or url.split("?")[0].rstrip("/").split("/")[-1] or "mod.jar")
        dest = os.path.join(mods, fname)
        tmp = dest + ".tmp"
        self.logger.info(f"Downloading mod {url} -> {dest}")
        try:
            self.dl.download(url, tmp, task_id=task_id, status_text="Качаю мод")
            self._verify_hashes(tmp, sha512, sha1)
            if not zipfile.is_zipfile(tmp):
                raise RuntimeError("Скачанный файл не является `.jar`/ZIP — файл удалён")
            os.replace(tmp, dest)
        except DownloadCancelled:
            # .tmp оставляем: повторная загрузка продолжит с этого места.
            if task_id:
                self.event_bus.emit("task_finished", task_id=task_id,
                                    success=False, message="Загрузка отменена")
            raise
        except Exception as e:
            self.fs.safe_remove(tmp)
            self.logger.error(f"Mod download failed: {e}")
            if task_id:
                self.event_bus.emit("task_finished", task_id=task_id, success=False, message=str(e))
            raise
        # метаданные мода
        meta = self._load_meta(instance)
        entry = {"filename": fname, "size": os.path.getsize(dest), "source": "modrinth" if source_meta else "url"}
        if source_meta:
            entry.update({k: v for k, v in source_meta.items() if k != "hashes"})
            if source_meta.get("hashes"):
                entry["hashes"] = source_meta["hashes"]
        meta[fname] = entry
        self._drop_old_versions(mods, meta, entry.get("project_id"), fname)
        self._save_meta(instance, meta)
        if task_id:
            self.event_bus.emit("download_progress", task_id=task_id, current=1, total=1, status_text="Готово")
            self.event_bus.emit("task_finished", task_id=task_id, success=True, message=f"Мод '{fname}' установлен")
        self.logger.info(f"Mod installed: {dest}")
        return entry

    def modrinth_version(self, version_id: str) -> dict:
        """`GET /v2/version/{id}` — один конкретный файл/версия проекта."""
        vid = urllib.parse.quote(version_id, safe="")
        data = self._fetch_json(MODRINTH_API + f"/version/{vid}")
        return data if isinstance(data, dict) else {}

    def _installed_project(self, instance: str, kind: str, project_id) -> bool:
        """Уже стоит ли проект этого типа (по метаданным установленного)."""
        if not project_id:
            return False
        if kind == "mod":
            meta = self._load_meta(instance)
        else:
            meta = self.fs.json_read(
                os.path.join(self.content_dir(instance, kind), ".content_meta.json")) or {}
        return any((m or {}).get("project_id") == project_id for m in meta.values())

    def _drop_old_versions(self, folder: str, meta: dict, project_id, keep: str) -> None:
        """Убрать другие версии того же проекта, чтобы не было дублей модов."""
        if not project_id:
            return
        for fn in [f for f, m in meta.items()
                   if f != keep and (m or {}).get("project_id") == project_id]:
            meta.pop(fn, None)
            try:
                os.remove(os.path.join(folder, fn))
            except OSError:
                pass

    _MISSING_DEP_RE = re.compile(
        r"Mod ID:\s*'([^']+)',\s*Requested by:\s*'([^']+)',\s*Expected range:\s*'([^']*)'",
        re.I)
    _MISSING_DEP_FABRIC_RE = re.compile(
        r"Mod '([^']+)' \(([^)]+)\)[^\n]*requires[^\n]* of ([^,\n]+), which is missing!",
        re.I)

    def find_missing_dependencies(self, instance: str, since: float | None = None) -> list[dict]:
        """Недостающие обязательные зависимости из свежих логов/крашей версии.

        `since` — время запуска игры: старые краш-репорты не учитываются.
        """
        root = self._instance_dir(instance)
        paths = []
        for sub in ("crash-reports", "logs"):
            folder = os.path.join(root, sub)
            if not os.path.isdir(folder):
                continue
            for fn in os.listdir(folder):
                p = os.path.join(folder, fn)
                if not fn.endswith((".txt", ".log")) or not os.path.isfile(p):
                    continue
                try:
                    if since is not None and os.path.getmtime(p) < since - 5:
                        continue
                except OSError:
                    continue
                paths.append(p)
        paths.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        found = {}
        for p in paths[:6]:
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            for m in self._MISSING_DEP_RE.finditer(text):
                mod, by, rng = m.groups()
                found.setdefault(mod, {"mod_id": mod, "requested_by": by,
                                       "range": rng, "log": p})
            for m in self._MISSING_DEP_FABRIC_RE.finditer(text):
                _title, mod, by = m.groups()
                found.setdefault(mod, {"mod_id": mod, "requested_by": by.strip(),
                                       "range": "", "log": p})
        return list(found.values())

    def _install_required_deps(self, instance: str, version: dict, kind: str,
                               loader: str | None, mc: str | None,
                               seen: set, depth: int) -> None:
        """Поставить обязательные зависимости версии (рекурсивно, без циклов)."""
        if depth >= 6:
            return
        deps = [d for d in (version.get("dependencies") or [])
                if d.get("dependency_type") == "required"]
        for dep in deps:
            key = dep.get("version_id") or dep.get("project_id")
            if not key or key in seen:
                continue
            seen.add(key)
            try:
                if dep.get("version_id"):
                    dv = self.modrinth_version(dep["version_id"])
                    if self._installed_project(instance, kind, dv.get("project_id")):
                        continue
                    if kind == "mod":
                        f = self._pick_jar(dv)
                        if f:
                            hashes = f.get("hashes", {}) or {}
                            self.download_mod_jar(
                                instance, url=f["url"], filename=f.get("filename"),
                                sha512=hashes.get("sha512"), sha1=hashes.get("sha1"),
                                source_meta={"project_id": dv.get("project_id"),
                                             "version_id": dv.get("id"),
                                             "version_number": dv.get("version_number"),
                                             "name": dv.get("name")})
                    else:
                        f = self._pick_content_file(dv, prefer_zip=(kind == "datapack"))
                        if f:
                            hashes = f.get("hashes", {}) or {}
                            self.download_content(
                                instance, kind, url=f["url"], filename=f.get("filename"),
                                sha512=hashes.get("sha512"), sha1=hashes.get("sha1"),
                                source_meta={"project_id": dv.get("project_id"),
                                             "version_id": dv.get("id"),
                                             "version_number": dv.get("version_number"),
                                             "name": dv.get("name"), "kind": kind})
                elif dep.get("project_id"):
                    if self._installed_project(instance, kind, dep["project_id"]):
                        continue
                    if kind == "mod":
                        self.download_modrinth(instance, dep["project_id"], loader=loader,
                                               mc=mc, _seen=seen, _depth=depth + 1)
                    else:
                        self.download_modrinth_content(instance, dep["project_id"], kind,
                                                       mc=mc, _seen=seen, _depth=depth + 1)
            except Exception as e:
                self.logger.warning(f"Dependency {key} failed: {e}")

    def download_modrinth(self, instance: str, project: str, version_id: str | None = None,
                          loader: str | None = None, mc: str | None = None,
                          task_id: str | None = None,
                          _seen: set | None = None, _depth: int = 0) -> dict:
        """Найти подходящую версию мода на Modrinth и скачать `.jar` в `mods/`."""
        loader = self._require_mod_loader(loader or self.instance_loader(instance))
        mc = mc or self.instance_mc(instance)
        versions = self.modrinth_versions(project, loader=loader, mc=mc)
        if not versions:
            raise RuntimeError(
                f"На Modrinth нет версии '{project}' под {mc} / {loader}. "
                "Проверьте версию Minecraft и лоадер экземпляра."
            )
        chosen = None
        if version_id:
            for v in versions:
                if v.get("id") == version_id or v.get("version_number") == version_id:
                    chosen = v
                    break
            if chosen is None:
                raise RuntimeError(f"Версия '{version_id}' не найдена среди подходящих для {mc}/{loader}")
        else:
            chosen = versions[0]
        jar = self._pick_jar(chosen)
        if jar is None:
            raise RuntimeError(f"У версии '{chosen.get('version_number')}' нет `.jar` файла")
        hashes = jar.get("hashes", {}) or {}

        # Сначала обязательные зависимости (тихо, без сброса полосы).
        seen = _seen if _seen is not None else set()
        seen.add(project)
        deps = [d for d in (chosen.get("dependencies") or [])
                if d.get("dependency_type") == "required"]
        if deps and task_id:
            self.event_bus.emit("download_progress", task_id=task_id,
                                current=0, total=0,
                                status_text=f"Зависимости ({len(deps)})…")
        self._install_required_deps(instance, chosen, "mod", loader, mc, seen, _depth)

        source_meta = {
            "project_id": chosen.get("project_id"), "version_id": chosen.get("id"),
            "version_number": chosen.get("version_number"), "name": chosen.get("name"),
            "mc": mc, "loader": loader, "hashes": hashes, "url": jar.get("url"),
        }
        return self.download_mod_jar(
            instance, url=jar["url"], filename=jar.get("filename"),
            sha512=hashes.get("sha512"), sha1=hashes.get("sha1"),
            task_id=task_id, source_meta=source_meta,
        )

    # ---------- ресурспаки / шейдеры / датапаки ----------

    CONTENT_DIRS = {"resourcepack": "resourcepacks", "shader": "shaderpacks",
                    "datapack": "datapacks"}

    def content_dir(self, instance: str, kind: str) -> str:
        sub = self.CONTENT_DIRS.get(kind)
        if not sub:
            raise RuntimeError(f"Неизвестный тип контента: {kind}")
        return os.path.join(self._instance_dir(instance), sub)

    @staticmethod
    def _pick_content_file(version: dict, prefer_zip: bool = False) -> dict | None:
        """Основной файл версии: `.zip` (реже `.jar`), без sources."""
        files = version.get("files", []) or []
        files = [f for f in files
                 if f.get("file_type") in (None, "", "unknown")
                 and str(f.get("filename", "")).lower().endswith((".zip", ".jar"))]
        if prefer_zip:
            # Датапак обычно лежит отдельным `.zip` рядом с `.jar` мода.
            zips = [f for f in files
                    if str(f.get("filename", "")).lower().endswith(".zip")]
            if zips:
                for f in zips:
                    if f.get("primary"):
                        return f
                return zips[0]
        for f in files:
            if f.get("primary"):
                return f
        return files[0] if files else None

    @staticmethod
    def _safe_content_filename(name: str) -> str:
        name = os.path.basename((name or "").strip()).replace("\\", "/").split("/")[-1]
        name = _MOD_FNAME_BAD.sub("_", name)
        if not name or name in (".", "..") or name.startswith(".") or ".." in name:
            raise RuntimeError(f"Недопустимое имя файла: {name!r}")
        if not name.lower().endswith((".zip", ".jar")):
            name += ".zip"
        return name

    def download_content(self, instance: str, kind: str, url: str,
                         filename: str | None = None,
                         sha512: str | None = None, sha1: str | None = None,
                         task_id: str | None = None,
                         source_meta: dict | None = None) -> dict:
        if not str(url).lower().startswith("https://"):
            raise RuntimeError(f"Только HTTPS-ссылки: {url}")
        dest_dir = self.content_dir(instance, kind)
        os.makedirs(dest_dir, exist_ok=True)
        fname = self._safe_content_filename(
            filename or url.split("?")[0].rstrip("/").split("/")[-1] or "content.zip")
        dest = os.path.join(dest_dir, fname)
        tmp = dest + ".tmp"
        self.logger.info(f"Downloading {kind} {url} -> {dest}")
        try:
            self.dl.download(url, tmp, task_id=task_id, status_text="Качаю файл")
            self._verify_hashes(tmp, sha512, sha1)
            if not zipfile.is_zipfile(tmp):
                raise RuntimeError("Скачанный файл не является ZIP — файл удалён")
            os.replace(tmp, dest)
        except DownloadCancelled:
            # .tmp оставляем: повторная загрузка продолжит с этого места.
            if task_id:
                self.event_bus.emit("task_finished", task_id=task_id,
                                    success=False, message="Загрузка отменена")
            raise
        except Exception as e:
            self.fs.safe_remove(tmp)
            self.logger.error(f"{kind} download failed: {e}")
            if task_id:
                self.event_bus.emit("task_finished", task_id=task_id,
                                    success=False, message=str(e))
            raise
        meta_path = os.path.join(dest_dir, ".content_meta.json")
        meta = self.fs.json_read(meta_path) or {}
        entry = {"filename": fname, "size": os.path.getsize(dest),
                 "source": "modrinth" if source_meta else "url"}
        if source_meta:
            entry.update({k: v for k, v in source_meta.items() if k != "hashes"})
        meta[fname] = entry
        self._drop_old_versions(dest_dir, meta, entry.get("project_id"), fname)
        self.fs.json_write(meta_path, meta)
        if task_id:
            self.event_bus.emit("download_progress", task_id=task_id,
                                current=1, total=1, status_text="Готово")
            self.event_bus.emit("task_finished", task_id=task_id, success=True,
                                message=f"'{fname}' установлен")
        self.logger.info(f"{kind} installed: {dest}")
        return entry

    def download_modrinth_content(self, instance: str, project: str, kind: str,
                                  mc: str | None = None,
                                  version_id: str | None = None,
                                  task_id: str | None = None,
                                  _seen: set | None = None,
                                  _depth: int = 0) -> dict:
        """Скачать ресурспак/шейдер/датапак с Modrinth в нужную папку экземпляра."""
        versions = self.modrinth_versions(project, mc=mc)
        if not versions and mc:
            # многие паки не перечисляют точную версию — берём без фильтра
            versions = self.modrinth_versions(project, mc=None)
        if not versions:
            raise RuntimeError(f"У проекта '{project}' нет подходящих файлов.")
        chosen = versions[0]
        if version_id:
            for v in versions:
                if v.get("id") == version_id or v.get("version_number") == version_id:
                    chosen = v
                    break
        elif kind == "datapack":
            # У модовых проектов датапак лежит отдельным .zip среди версий.
            for v in versions:
                if any(str(f.get("filename", "")).lower().endswith(".zip")
                       for f in (v.get("files") or [])):
                    chosen = v
                    break
        f = self._pick_content_file(chosen, prefer_zip=(kind == "datapack"))
        if f is None:
            raise RuntimeError(f"У версии '{chosen.get('version_number')}' нет файла")
        if kind == "datapack" and not str(f.get("filename", "")).lower().endswith(".zip"):
            raise RuntimeError("У проекта нет датапак-файла (.zip) — это мод, а не датапак.")
        hashes = f.get("hashes", {}) or {}

        seen = _seen if _seen is not None else set()
        seen.add(project)
        deps = [d for d in (chosen.get("dependencies") or [])
                if d.get("dependency_type") == "required"]
        if deps and task_id:
            self.event_bus.emit("download_progress", task_id=task_id,
                                current=0, total=0,
                                status_text=f"Зависимости ({len(deps)})…")
        self._install_required_deps(instance, chosen, kind, None, mc, seen, _depth)

        source_meta = {
            "project_id": chosen.get("project_id"), "version_id": chosen.get("id"),
            "version_number": chosen.get("version_number"), "name": chosen.get("name"),
            "mc": mc, "kind": kind,
        }
        return self.download_content(
            instance, kind, url=f["url"], filename=f.get("filename"),
            sha512=hashes.get("sha512"), sha1=hashes.get("sha1"),
            task_id=task_id, source_meta=source_meta)

    # ---------- модринтовские сборки (.mrpack) ----------

    _MRPACK_LOADERS = (("forge", "forge"), ("fabric-loader", "fabric"),
                       ("quilt-loader", "quilt"), ("neoforge", "neoforge"))

    @staticmethod
    def _safe_instance_name(name: str) -> str:
        name = re.sub(r"[^\w .()+-]", "_", (name or "").strip(), flags=re.UNICODE)
        return (name or "modpack")[:64]

    def install_modpack(self, project: str, install, task_id: str | None = None) -> str:
        """Установить сборку Modrinth (.mrpack) как отдельный экземпляр.

        `install` — InstallationManager (он ставит Minecraft и лоадер).
        Прогресс: одна полоса; скачивание пака 0..100, дальше этапы в статусе.
        """
        versions = self.modrinth_versions(project)
        chosen = pack = None
        for v in versions:
            for f in v.get("files", []) or []:
                if str(f.get("filename", "")).lower().endswith(".mrpack"):
                    chosen, pack = v, f
                    break
            if pack:
                break
        if pack is None:
            raise RuntimeError("У проекта нет .mrpack файла для установки.")
        data = self.modrinth_project(project)
        base = self._safe_instance_name(data.get("title") or chosen.get("name") or project)
        name, n = base, 2
        while os.path.isdir(self._instance_dir(name)):
            name = f"{base} ({n})"
            n += 1
        d = self._instance_dir(name)
        os.makedirs(d, exist_ok=True)
        zp = os.path.join(d, "_pack.mrpack")
        try:
            self.dl.download(pack["url"], zp, task_id=task_id, status_text="Скачивание сборки")
            with zipfile.ZipFile(zp) as z:
                index = json.loads(z.read("modrinth.index.json").decode("utf-8"))
                # overrides кладём как есть, но не выпускаем за пределы папки.
                root = os.path.normpath(d)
                for member in z.namelist():
                    for prefix in ("overrides/", "client-overrides/"):
                        if not member.startswith(prefix) or member.endswith("/"):
                            continue
                        dest = os.path.normpath(os.path.join(d, member[len(prefix):]))
                        if not dest.startswith(root + os.sep):
                            continue
                        os.makedirs(os.path.dirname(dest), exist_ok=True)
                        with z.open(member) as src, open(dest, "wb") as out:
                            shutil.copyfileobj(src, out)
            deps = index.get("dependencies") or {}
            mc_ver = str(deps.get("minecraft") or "")
            loader_name = "vanilla"
            for key, val in self._MRPACK_LOADERS:
                if key in deps:
                    loader_name = val
                    break
            if task_id:
                self.event_bus.emit("download_progress", task_id=task_id,
                                    current=100, total=100,
                                    status_text="Установка версии Minecraft…")
            install.install_custom(mc_ver, loader_name, name, task_id=None)
            files = index.get("files") or []
            bad, mod_meta = [], {}
            for i, f in enumerate(files):
                rel = f.get("path") or ""
                dest = os.path.normpath(os.path.join(d, rel))
                if not rel or not dest.startswith(os.path.normpath(d) + os.sep):
                    continue
                if (f.get("env") or {}).get("client") == "unsupported":
                    continue
                url = (f.get("downloads") or [None])[0]
                if not url:
                    bad.append(rel)
                    continue
                if task_id:
                    self.event_bus.emit("download_progress", task_id=task_id,
                                        current=100, total=100,
                                        status_text=f"Файлы сборки {i + 1}/{len(files)}…")
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                try:
                    # task_id нужен для отмены, но прогресс рисует сам
                    # install_modpack (одна полоса), без скачков по файлам.
                    self.dl.download(url, dest + ".tmp", task_id=task_id,
                                     emit_progress=False)
                    os.replace(dest + ".tmp", dest)
                    m = re.search(r"/data/([^/]+)/versions/([^/]+)/", url)
                    if m and rel.startswith("mods/"):
                        fn = os.path.basename(dest)
                        mod_meta[fn] = {"filename": fn,
                                        "size": os.path.getsize(dest),
                                        "source": "modrinth",
                                        "project_id": m.group(1),
                                        "version_id": m.group(2)}
                except DownloadCancelled:
                    raise
                except Exception as e:
                    bad.append(rel)
                    self.logger.warning(f"Modpack file {rel} failed: {e}")
            if mod_meta:
                # Запоминаем установленное из пака, чтобы зависимости
                # не качались повторно и старые версии заменялись.
                meta = self._load_meta(name)
                meta.update(mod_meta)
                self._save_meta(name, meta)
            self.fs.write_meta(d, name, chosen.get("version_number", ""),
                               loader_name, mc_ver)
            if task_id:
                msg = f"Сборка '{name}' установлена"
                if bad:
                    msg += f"; не скачано файлов: {len(bad)}"
                    self.logger.warning(f"Modpack {name}: skipped {bad[:10]}")
                self.event_bus.emit("task_finished", task_id=task_id, success=True,
                                    message=msg)
            return name
        except Exception as e:
            self.fs.safe_rmtree(d)
            if task_id:
                self.event_bus.emit("task_finished", task_id=task_id,
                                    success=False, message=str(e))
            raise
        finally:
            if os.path.isfile(zp):
                try:
                    os.remove(zp)
                except OSError:
                    pass

    def list_content(self, instance: str, kind: str) -> list[dict]:
        d = self.content_dir(instance, kind)
        meta = self.fs.json_read(os.path.join(d, ".content_meta.json")) or {}
        out = []
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                if fn.startswith(".") or not fn.lower().endswith((".zip", ".jar")):
                    continue
                p = os.path.join(d, fn)
                if not os.path.isfile(p):
                    continue
                info = {"filename": fn, "size": os.path.getsize(p), "enabled": True}
                info.update(meta.get(fn, {}))
                out.append(info)
        return out

    def remove_content(self, instance: str, kind: str, filename: str) -> bool:
        safe = os.path.basename((filename or "").replace("\\", "/"))
        if not safe or safe.startswith(".") or ".." in safe:
            return False
        ok = self.fs.safe_remove(os.path.join(self.content_dir(instance, kind), safe))
        meta_path = os.path.join(self.content_dir(instance, kind), ".content_meta.json")
        meta = self.fs.json_read(meta_path) or {}
        if safe in meta:
            del meta[safe]
            self.fs.json_write(meta_path, meta)
        return ok

    def open_content_folder(self, instance: str, kind: str) -> None:
        d = self.content_dir(instance, kind)
        os.makedirs(d, exist_ok=True)
        if platform.system() == "Windows":
            os.startfile(d)  # type: ignore[attr-defined]
        elif platform.system() == "Darwin":
            subprocess.call(["open", d])
        else:
            subprocess.call(["xdg-open", d])

    # ---------- список / удаление ----------

    def list_mods(self, instance: str) -> list[dict]:
        mods = self.mods_dir(instance)
        meta = self._load_meta(instance)
        out = []
        if os.path.isdir(mods):
            for fn in sorted(os.listdir(mods)):
                if not fn.lower().endswith(".jar"):
                    continue
                p = os.path.join(mods, fn)
                info = {"filename": fn, "size": os.path.getsize(p), "enabled": True}
                info.update(meta.get(fn, {}))
                out.append(info)
        return out

    def remove_mod(self, instance: str, filename: str) -> bool:
        safe = self._safe_mod_filename(filename)
        ok = self.fs.safe_remove(os.path.join(self.mods_dir(instance), safe))
        meta = self._load_meta(instance)
        if safe in meta:
            del meta[safe]
            self._save_meta(instance, meta)
        return ok

    def open_mods_folder(self, instance: str) -> None:
        d = self.mods_dir(instance)
        os.makedirs(d, exist_ok=True)
        if platform.system() == "Windows":
            os.startfile(d)  # type: ignore[attr-defined]
        elif platform.system() == "Darwin":
            subprocess.call(["open", d])
        else:
            subprocess.call(["xdg-open", d])


# ============================================================
#  UpdateManager — самообновление лаунчера
# ============================================================

class UpdateManager:
    """Проверка launcher.json, скачивание и замена собственного бинарника."""

    def __init__(self, logger: LoggerManager, config: ConfigManager,
                 fs: FileSystemManager, dl: DownloadManager):
        self.logger = logger
        self.config = config
        self.fs = fs
        self.dl = dl

    @staticmethod
    def _ver(v: str) -> tuple:
        nums = [int(x) for x in re.findall(r"\d+", str(v))[:4]]
        return tuple(nums + [0] * (4 - len(nums)))

    @staticmethod
    def _platform_key() -> str:
        if sys.platform == "win32":
            return "windows"
        if sys.platform == "darwin":
            return "macos"
        return "linux"

    @staticmethod
    def _exe_path() -> str:
        return os.path.abspath(sys.executable)

    def can_self_update(self) -> bool:
        """Заменять можно только собранный бинарник (PyInstaller) в доступной для записи папке."""
        return (getattr(sys, "frozen", False)
                and os.access(os.path.dirname(self._exe_path()), os.W_OK))

    def check(self) -> dict | None:
        """Вернуть {version, notes, url, sha256}, если есть версия новее, иначе None."""
        try:
            req = urllib.request.Request(
                self.config.update_manifest_url, headers={"User-Agent": "Pownlauncher"}
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            self.logger.debug(f"Update check failed: {e}")
            return None
        version = str(data.get("version", ""))
        if not version or self._ver(version) <= self._ver(APP_VERSION):
            return None
        asset = data.get(self._platform_key()) or {}
        url = asset.get("url") if isinstance(asset, dict) else None
        if not url:
            self.logger.warning(f"Update {version} has no build for {self._platform_key()}")
            return None
        self.logger.info(f"Launcher update available: {APP_VERSION} -> {version}")
        return {"version": version, "notes": str(data.get("notes", "")),
                "url": url, "sha256": str(asset.get("sha256", "")).lower()}

    def download(self, info: dict, task_id: str | None = None) -> str:
        dest = self._exe_path() + ".new"
        self.dl.download(info["url"], dest, task_id=task_id,
                         status_text="Скачивание обновления")
        want = info.get("sha256")
        if want:
            import hashlib
            h = hashlib.sha256()
            with open(dest, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest().lower() != want:
                self.fs.safe_remove(dest)
                raise RuntimeError("Контрольная сумма обновления не совпала")
        return dest

    def apply(self, new_path: str) -> None:
        """Заменить запущенный бинарник новым (со откатом при ошибке)."""
        exe = self._exe_path()
        if sys.platform == "win32":
            # запущенный exe нельзя перезаписать, но можно переименовать
            old = exe + ".old"
            self.fs.safe_remove(old)
            os.replace(exe, old)
            try:
                os.replace(new_path, exe)
            except Exception:
                os.replace(old, exe)
                raise
        else:
            os.chmod(new_path, 0o755)
            os.replace(new_path, exe)
        self.logger.info(f"Launcher updated: {exe}")

    def restart(self) -> None:
        """Запустить новую копию лаунчера (старый процесс завершает вызывающий)."""
        exe = self._exe_path()
        env = dict(os.environ)
        # PyInstaller onefile: новый процесс не должен наследовать временную папку старого
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        kw = {"env": env, "close_fds": True, "cwd": os.path.dirname(exe)}
        if sys.platform == "win32":
            kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kw["start_new_session"] = True
        subprocess.Popen([exe], **kw)

    def cleanup_leftovers(self) -> None:
        if not getattr(sys, "frozen", False):
            return
        exe = self._exe_path()
        for suffix in (".old", ".new"):
            self.fs.safe_remove(exe + suffix)


# ============================================================
#  LauncherEngine
# ============================================================

class LauncherEngine:
    """Главный координатор (Facade). Создает и связывает все компоненты."""

    def __init__(self):
        self.event_bus = EventBus()
        self.config = ConfigManager()
        self.logger = LoggerManager(self.config)
        self.logger.set_event_bus(self.event_bus)
        self.fs = FileSystemManager(self.logger, self.config)
        self.config.fs = self.fs
        self.dl = DownloadManager(self.logger, self.config, self.fs, self.event_bus)
        self.java = JavaManager(self.logger, self.config, self.fs, self.dl)
        self.install = InstallationManager(
            self.logger, self.config, self.fs, self.dl, self.java, self.event_bus
        )
        self.updater = UpdateManager(self.logger, self.config, self.fs, self.dl)
        self.mods = ModManager(self.logger, self.config, self.fs, self.dl, self.event_bus)

    def ensure_dependencies(self) -> str:
        """Только проверка, без автоматического pip (идея 3: лёгкий старт).

        Зависимости фиксируются в requirements.txt / сборке PyInstaller.
        Обновлять minecraft-launcher-lib вручную:
        `pip install --upgrade minecraft-launcher-lib` (нужна версия >= 8.0).
        """
        if getattr(sys, "frozen", False):
            return ""
        has_neo = self.install._has_neoforge()
        has_quilt = self.install._has_quilt()
        if has_neo and has_quilt:
            return ""
        missing = []
        if not has_neo:
            missing.append("NeoForge")
        if not has_quilt:
            missing.append("Quilt")
        self.logger.error(f"ensure_dependencies: missing={missing}")
        msg = f"Внимание: {', '.join(missing)} не поддерживаются." + "\n"
        msg += "Обновите вручную: pip install --upgrade minecraft-launcher-lib (нужна версия >= 8.0)"
        return msg

    def get_total_ram_gb(self) -> float:
        # stdlib, без зависимости psutil
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_size > 0:
                return pages * page_size / (1024 ** 3)
        except (ValueError, OSError, AttributeError):
            pass
        if platform.system() == "Windows":
            try:
                class MEMORYSTATUSEX(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]
                s = MEMORYSTATUSEX()
                s.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
                ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
                return s.ullTotalPhys / (1024 ** 3)
            except Exception:
                pass
        try:
            with open("/proc/meminfo") as f:
                return int(f.readline().split()[1]) / (1024 ** 2)
        except Exception:
            pass
        return 8.0

    def get_recommended_ram(self, fraction: float = 0.75) -> int:
        return max(2, int(self.get_total_ram_gb() * fraction))

    def is_valid_username(self, u: str) -> bool:
        return bool(self.config.valid_nick_re.match(u))

    def _detect_vid(self, d: str, mc: str, loader: str) -> str:
        vd = os.path.join(d, "versions")
        if not os.path.isdir(vd):
            if loader == "build":
                meta = self.fs.json_read(os.path.join(d, ".build_meta.json"))
                if meta and meta.get("mc_version"):
                    return meta["mc_version"]
            raise RuntimeError("Not installed")
        cands = os.listdir(vd)
        if loader == "vanilla":
            return mc
        if loader == "build":
            plain = re.compile(r"^\d+(\.\d+)+$")
            modded = [c for c in cands if not plain.match(c)]
            return modded[0] if modded else cands[0]
        filters = {
            "forge": lambda n: n != mc and mc in n,
            "fabric": lambda n: n.startswith("fabric-loader") and mc in n,
            "neoforge": lambda n: "neoforge" in n.lower(),
            "quilt": lambda n: n.startswith("quilt-loader") and mc in n,
        }
        f = [n for n in cands if filters.get(loader, lambda _: False)(n)]
        if f:
            return f[0]
        if mc in cands:
            return mc
        raise RuntimeError("Not installed")

    @staticmethod
    def _offline_uuid(user: str) -> str:
        """Стабильный UUID игрока (как у офлайн-режима Minecraft), а не случайный."""
        import hashlib
        h = hashlib.md5(("OfflinePlayer:" + user).encode("utf-8")).digest()
        return str(uuid.UUID(bytes=h, version=3))

    def _ensure_os_libraries(self, d: str, vid: str) -> None:
        """Докачать библиотеки и natives для текущей ОС (один раз на ОС).

        Готовые сборки часто собраны на другой системе (например, на Windows),
        и в них нет lwjgl natives для Linux -> UnsatisfiedLinkError: liblwjgl.so.
        mll пропускает уже скачанные файлы и докачивает только недостающие."""
        marker = os.path.join(d, f".libs_ok_{sys.platform}")
        if os.path.isfile(marker):
            return
        vj = self.fs.json_read(os.path.join(d, "versions", vid, f"{vid}.json")) or {}
        base = vj.get("inheritsFrom") or vid
        self.logger.info(f"Checking libraries for {sys.platform} ({base})...")
        try:
            self._retry_install(lambda: mll.install.install_minecraft_version(
                version=base, minecraft_directory=d
            ))
        except Exception as e:
            self.logger.error(f"Library check failed: {e}")
            return
        try:
            open(marker, "w").close()
        except OSError:
            pass

    def _retry_install(self, fn):
        return self.install._retry(fn)

    def _launch(self, d: str, vid: str, mc: str, user: str, ram: int | None) -> subprocess.Popen:
        ram = ram if ram else self.get_recommended_ram()
        java = self.java.get_java(self.java.java_for_mc(mc))
        self._ensure_os_libraries(d, vid)
        opts = {
            "username": user, "uuid": self._offline_uuid(user), "token": "",
            "gameDirectory": d, "jvmArguments": [f"-Xmx{ram}G"],
        }
        self.logger.info(f"Launching {mc} ({vid}) as {user} with {ram}GB RAM")
        cmd = mll.command.get_minecraft_command(version=vid, minecraft_directory=d, options=opts)
        java_bin = os.path.basename(cmd[0]).lower()
        if java_bin in ("java", "java.exe", "javaw.exe"):
            cmd[0] = java
        BAD_FLAGS = {"--sun-misc-unsafe-memory-access=allow", "--add-modules=jdk.incubator.vector"}
        cmd = [arg for arg in cmd if arg not in BAD_FLAGS]
        self.logger.debug(f"Launch command: {' '.join(cmd[:6])}...")
        popen_kwargs = {"cwd": d}
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        return subprocess.Popen(cmd, **popen_kwargs)

    def launch_custom(self, name: str, mc: str, loader: str, user: str, ram: int | None = None) -> subprocess.Popen:
        d = self.config.custom_dir(name)
        if not self.is_valid_username(user):
            raise ValueError("Invalid username")
        return self._launch(d, self._detect_vid(d, mc, loader), mc, user, ram)

    def _load_playtime(self) -> dict:
        return self.fs.json_read(self.config.playtime_path) or {}

    def _save_playtime(self, data: dict) -> None:
        self.fs.json_write(self.config.playtime_path, data)

    def add_play_time(self, name: str, minutes: int) -> None:
        pt = self._load_playtime()
        pt[name] = pt.get(name, 0) + minutes
        self._save_playtime(pt)
        self.logger.info(f"Play time for {name}: +{minutes} min (total {pt[name]} min)")

    def _get_play_time(self, name: str) -> int:
        return self._load_playtime().get(name, 0)

    def list_installed(self) -> list[dict]:
        root = self.config.custom_dir("")
        if not os.path.isdir(root):
            return []
        self.install.cleanup_broken()
        manifest = self.dl.cached_manifest()
        play_times = self._load_playtime()
        result = []
        for n in os.listdir(root):
            p = os.path.join(root, n)
            if not os.path.isdir(p):
                continue
            meta = self.fs.json_read(os.path.join(p, ".build_meta.json"))
            if meta:
                dn = meta.get("display_name", n)
                mc = meta.get("mc_version") or dn
                result.append({
                    "folder_name": n, "mc_version": mc, "display_name": dn,
                    "loader": meta.get("loader", "build"),
                    "version": meta.get("version"),
                    "update_available": self.install.is_build_update_available(n, manifest),
                    "play_time_minutes": play_times.get(n, 0),
                })
                continue
            if "-" in n:
                mc, loader = n.rsplit("-", 1)
            else:
                mc, loader = n, "vanilla"
            result.append({
                "folder_name": n, "mc_version": mc, "loader": loader,
                "version": None, "update_available": False,
                "play_time_minutes": play_times.get(n, 0),
            })

        def sort_key(entry):
            mc = entry.get("mc_version", "")
            parts = mc.split(".")
            try:
                ver_tuple = tuple(int(p) for p in parts if p.isdigit())
            except ValueError:
                ver_tuple = (0,)
            has_update = 1 if entry.get("update_available") else 0
            return (-has_update, -ver_tuple[0] if ver_tuple else 0,
                    -ver_tuple[1] if len(ver_tuple) > 1 else 0,
                    -ver_tuple[2] if len(ver_tuple) > 2 else 0)

        result.sort(key=sort_key)
        self.logger.debug(f"Installed versions: {len(result)}")
        return result

    def delete_custom(self, name: str, keep_worlds: bool = False) -> None:
        d = self.config.custom_dir(name)
        if not os.path.isdir(d):
            return
        self.logger.info(f"Deleting {name} (keep_worlds={keep_worlds})")
        if keep_worlds:
            saves_src = os.path.join(d, "saves")
            if os.path.isdir(saves_src):
                backup_dir = os.path.join(self.config.base_dir, "backups", "worlds", name)
                os.makedirs(backup_dir, exist_ok=True)
                backup_saves = os.path.join(backup_dir, "saves")
                if os.path.isdir(backup_saves):
                    self.fs.safe_rmtree(backup_saves)
                self.fs.copy_dir(saves_src, backup_saves)
                self.logger.info(f"Worlds backed up to {backup_saves}")
        self.fs.safe_rmtree(d)

    def open_instance_folder_path(self, path: str) -> None:
        os.makedirs(path, exist_ok=True)
        if platform.system() == "Windows":
            os.startfile(path)
        elif platform.system() == "Darwin":
            subprocess.call(["open", path])
        else:
            subprocess.call(["xdg-open", path])


# ============================================================
#  SHIM LAYER — обратная совместимость с mymain.py
# ============================================================

_engine: LauncherEngine | None = None
_engine_lock = threading.Lock()


def _get_engine() -> LauncherEngine:
    global _engine
    if _engine is not None:
        return _engine
    with _engine_lock:
        if _engine is None:
            _engine = LauncherEngine()
    return _engine


LOG_PATH = _get_engine().logger.log_path


def log_error(msg: str) -> None:
    _get_engine().logger.error(msg)


def resource_path(filename: str) -> str:
    return _get_engine().config.resource_path(filename)


def ensure_dependencies() -> str:
    return _get_engine().ensure_dependencies()


def fetch_manifest(force: bool = False) -> dict:
    return _get_engine().dl.fetch_manifest(force)


def manifest_info() -> dict:
    return _get_engine().dl.manifest_info()


def get_java(need: int = 17) -> str:
    return _get_engine().java.get_java(need)


def get_free_space_gb(path: str) -> float:
    return _get_engine().fs.get_free_space_gb(path)


def check_free_space(path: str, needed_gb: float, label: str = "") -> bool:
    return _get_engine().fs.check_free_space(path, needed_gb, label)


def get_total_ram_gb() -> float:
    return _get_engine().get_total_ram_gb()


def get_recommended_ram(fraction: float = 0.75) -> int:
    return _get_engine().get_recommended_ram(fraction)


def load_settings() -> dict:
    return _get_engine().config.load_settings()


def save_settings(data: dict) -> None:
    _get_engine().config.save_settings(data)


def is_valid_username(u: str) -> bool:
    return _get_engine().is_valid_username(u)


def _has_neoforge() -> bool:
    return _get_engine().install._has_neoforge()


def _has_quilt() -> bool:
    return _get_engine().install._has_quilt()


def is_loader_supported(mc: str, loader: str) -> bool:
    return _get_engine().install.is_loader_supported(mc, loader)


def get_available_versions(release_only: bool = True) -> list[str]:
    return _get_engine().dl.get_available_versions(release_only)


def custom_dir(name: str) -> str:
    return _get_engine().config.custom_dir(name)


def cleanup_broken() -> None:
    _get_engine().install.cleanup_broken()


def is_custom_installed(name: str) -> bool:
    return _get_engine().install.is_custom_installed(name)


def install_custom(mc: str, loader: str, name: str, task_id=None) -> str:
    """Единый путь: события идут через EventBus, подписка — снаружи (UITaskManager)."""
    engine = _get_engine()
    if task_id is None:
        task_id = f"install:{name}:{uuid.uuid4().hex[:6]}"
    return engine.install.install_custom(mc, loader, name, task_id)


def launch_custom(name: str, mc: str, loader: str, user: str, ram: int | None = None) -> subprocess.Popen:
    return _get_engine().launch_custom(name, mc, loader, user, ram)


def installed_build_version(name: str) -> str | None:
    return _get_engine().install.installed_build_version(name)


def is_build_update_available(name: str, manifest: dict | None = None) -> bool:
    return _get_engine().install.is_build_update_available(name, manifest)


def download_build(name: str, url: str | None = None, task_id=None) -> None:
    """Единый путь через EventBus."""
    engine = _get_engine()
    if task_id is None:
        task_id = f"build:{name}:{uuid.uuid4().hex[:6]}"
    engine.install.download_build(name, url, task_id)


def update_build(name: str, task_id=None) -> None:
    """Единый путь через EventBus."""
    engine = _get_engine()
    if task_id is None:
        task_id = f"update:{name}:{uuid.uuid4().hex[:6]}"
    engine.install.update_build(name, task_id)


def list_installed() -> list[dict]:
    return _get_engine().list_installed()


def delete_custom(name: str, keep_worlds: bool = False) -> None:
    _get_engine().delete_custom(name, keep_worlds)


def open_instance_folder_path(path: str) -> None:
    _get_engine().open_instance_folder_path(path)


def add_play_time(name: str, minutes: int) -> None:
    _get_engine().add_play_time(name, minutes)


# ---------- моды (Modrinth + прямая HTTPS-ссылка) ----------

def search_mods_modrinth(query: str, loader: str | None = None, mc: str | None = None,
                         limit: int = 20, offset: int = 0, index: str = "relevance",
                         project_type: str = "mod", categories: list[str] | None = None,
                         open_source: bool = False) -> list[dict]:
    return _get_engine().mods.search_modrinth(query, loader=loader, mc=mc, limit=limit,
                                              offset=offset, index=index,
                                              project_type=project_type,
                                              categories=categories,
                                              open_source=open_source)


def modrinth_versions(project: str, loader: str | None = None, mc: str | None = None) -> list[dict]:
    return _get_engine().mods.modrinth_versions(project, loader=loader, mc=mc)

def modrinth_project(project: str) -> dict:
    """Полная карточка проекта Modrinth: `GET /v2/project/{id|slug}` (`title`, `description`, `body`, `icon_url`, `gallery`, ...)."""
    return _get_engine().mods.modrinth_project(project)


def download_modrinth(instance: str, project: str, version_id: str | None = None,
                      loader: str | None = None, mc: str | None = None, task_id: str | None = None) -> dict:
    """Скачать мод с Modrinth в `custom/<instance>/mods/`. Единый EventBus."""
    return _get_engine().mods.download_modrinth(instance, project, version_id=version_id,
                                                loader=loader, mc=mc, task_id=task_id)


def download_mod_jar(instance: str, url: str, filename: str | None = None,
                     sha512: str | None = None, sha1: str | None = None, task_id: str | None = None) -> dict:
    """Скачать `.jar` по прямой HTTPS-ссылке в `mods/`. Единый EventBus."""
    return _get_engine().mods.download_mod_jar(instance, url=url, filename=filename,
                                               sha512=sha512, sha1=sha1, task_id=task_id)


def list_mods(instance: str) -> list[dict]:
    return _get_engine().mods.list_mods(instance)


def remove_mod(instance: str, filename: str) -> bool:
    return _get_engine().mods.remove_mod(instance, filename)


def open_mods_folder(instance: str) -> None:
    _get_engine().mods.open_mods_folder(instance)


def download_modrinth_content(instance: str, project: str, kind: str,
                              mc: str | None = None, version_id: str | None = None,
                              task_id: str | None = None) -> dict:
    """Скачать ресурспак, шейдер или датапак (`kind`) с Modrinth."""
    return _get_engine().mods.download_modrinth_content(
        instance, project, kind, mc=mc, version_id=version_id, task_id=task_id)


def cancel_download(task_id: str | None) -> bool:
    """Отменить загрузку; недокачанный файл сохранится для докачки."""
    return _get_engine().dl.cancel(task_id)


def find_missing_dependencies(instance: str, since: float | None = None) -> list[dict]:
    """Недостающие обязательные зависимости из свежих логов/крашей версии."""
    return _get_engine().mods.find_missing_dependencies(instance, since)


def install_modpack_project(project: str, task_id: str | None = None) -> str:
    """Установить сборку Modrinth (.mrpack) как отдельный экземпляр."""
    eng = _get_engine()
    return eng.mods.install_modpack(project, eng.install, task_id=task_id)


def list_content(instance: str, kind: str) -> list[dict]:
    return _get_engine().mods.list_content(instance, kind)


def remove_content(instance: str, kind: str, filename: str) -> bool:
    return _get_engine().mods.remove_content(instance, kind, filename)


def open_content_folder(instance: str, kind: str) -> None:
    _get_engine().mods.open_content_folder(instance, kind)


def instance_loader(instance: str) -> str:
    return _get_engine().mods.instance_loader(instance)


def instance_mc(instance: str) -> str:
    return _get_engine().mods.instance_mc(instance)


def check_launcher_update() -> dict | None:
    return _get_engine().updater.check()


def can_self_update() -> bool:
    return _get_engine().updater.can_self_update()


def download_launcher_update(info: dict, task_id: str | None = None) -> str:
    return _get_engine().updater.download(info, task_id)


def apply_launcher_update(new_path: str) -> None:
    _get_engine().updater.apply(new_path)


def restart_launcher() -> None:
    _get_engine().updater.restart()


def cleanup_update_leftovers() -> None:
    _get_engine().updater.cleanup_leftovers()