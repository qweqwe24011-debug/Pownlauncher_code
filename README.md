# Pownlauncher

Лёгкий и простой лаунчер Minecraft. Офлайн (без Microsoft-авторизации):
введи ник и играй. Ванилла + Forge / Fabric / NeoForge / Quilt,
готовые сборки, авто-скачивание Java, сохранение миров,
**загрузка модов с Modrinth** в `mods/`.

## Запуск из исходников

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
.venv/bin/python mymain.py                  # Windows: .venv\Scripts\python mymain.py
```

Python ≥ 3.10. Зависимости: `customtkinter`, `pillow`,
`minecraft-launcher-lib>=8.0`, `requests` (см. `requirements.txt`).
**Никакого автоматического `pip install` при запуске** — приложение только
проверяет зависимости. Приложение не ходит в сеть на старте: список версий и
манифест сборок тянутся по требованию, поверх локального кэша.

## Структура

```
mymain.py        UI (customtkinter, тёмная тема Minecraft)
clodmain.py      ядро: LauncherEngine + EventBus (без знания про UI)
  EventBus       download_progress / task_finished / log_message
  ConfigManager / FileSystemManager / DownloadManager / JavaManager
  InstallationManager / UpdateManager
Pownlauncher.spec  сборка PyInstaller
make_release.py  генерация launcher.json для автообновления
wb/wb2.html      лендинг (не часть рантайма)
```

**Один способ связи UI↔ядро.** `mymain` подписывается на `EventBus` через
`UITaskManager`; задачи запускаются `clodmain.install_custom(..., task_id=...)`
/ `download_build(..., task_id=...)` / `update_build(..., task_id=...)`.
Прогресс — события `download_progress` `(task_id, current, total, status_text)`;
**одна полоса + слово этапа**; завершение — `task_finished`
`(task_id, success, message)`. `callback=` к `minecraft-launcher-lib`
(`mll_cb`) — это API библиотеки, отдельный от EventBus.

## Моды (Modrinth)

В строке версии (модлоадер: Forge/Fabric/NeoForge/Quilt) кнопка **🧩 Моды**.
Поиск модов на **Modrinth** (`https://api.modrinth.com/v2`, без ключа,
обязательный `User-Agent`), автофильтр по **версии Minecraft + лоадеру**
экземпляра, выбор версии мода, скачивание `.jar` в `custom/<инстанс>/mods/`.
Гарантии: только **HTTPS**, только `.jar`, без распаковки, **без выполнения**
скачанного кода, **санитизация имени** (нет `..`/`/`/`.hidden`/коллизий-перезаписи),
**атомарная** загрузка `.tmp`→`rename`, сверка **`sha512`/`sha1`** когда источник
даёт хеш, проверка что файл реально **JAR/ZIP**, **одна полоса прогресса** через
EventBus (`download_progress`/`task_finished`), метаданные в `mods/.mods_meta.json`.
Ядро: `ModManager`, shim `clodmain.download_modrinth(...)` / `download_mod_jar(...)`
/ `search_mods_modrinth(...)` / `modrinth_versions(...)` / `list_mods(...)` /
`remove_mod(...)` / `open_mods_folder(...)`. **Vanilla не грузит моды.**
Хеш/HTTPS ≠ гарантия безопасности самого мода; ответственность за сторонние моды —
на пользователе. CurseForge/прямая-ссылка — отдельно (не в этом MVP).

**UI «🧩 Моды»:** широкое окно до 1280×980, высота подстраивается под экран;
поиск — в шапке. Слева — версия/лоадер и **«Мои моды»**
(установленные, `✕`, «📁 Папка модов»; клик по моду открывает его карточку справа).
Справа — **большой популярный мод**
(картинка 400×225 слева; справа название, `⬇ Скачать`, «Открыть на Modrinth» и
**полное описание с прокруткой**) и два списка: **«Моды»** (обновлённые, после
поиска — результаты) и **«Популярные»** (сортировка по скачиваниям,
`index="downloads"`). Оба списка подгружаются бесконечно при прокрутке (по 20).
Популярные и обновлённые грузятся параллельно; если один
запрос не ответил, витрина берёт второй. Клик по строке показывает мод в витрине.
Картинки грузятся асинхронно (`CTkImage` + Pillow, PNG/WEBP/JPEG, `https`):
обычный баннер заполняет блок (`ImageOps.fit`), а слишком широкие/высокие
изображения (например, GIF с F3-статистикой) показываются целиком на ровном
тёмном фоне — без кривой обрезки. Для большого просмотра берётся оригинал
(`raw_url`), а не превью 350 px; миниатюры внизу — лёгкие `url`. Клик по картинке
или **«🖼 Все картинки (N)»**
открывает галерею: стрелки, счётчик, подписи и миниатюры; маленькие изображения
растягиваются с повышением резкости, большие вписываются целиком.
Иконки без скриншотов увеличиваются не более чем в 2 раза
и вписываются в тот же блок 400×225, поэтому при выборе мода витрина не прыгает.
Markdown/HTML описания очищается `_strip_md`. Кнопка **«🌐 Перевести»** переводит
описание на русский и переключает обратно на оригинал; перевод кэшируется в памяти.
Порядок переводчиков: Google (без ключа) → MyMemory (без ключа) → Yandex Cloud
(если заданы `YANDEX_TRANSLATE_API_KEY` и `YANDEX_FOLDER_ID`) → локальный
Argos Translate, если он установлен.

## Главный экран

Минимум: список версий, **▶ ИГРАТЬ**, **+ Установить версию**, **Профиль**.
Всё вторичное — в **⚙ Дополнительно**: готовые сборки, проверка обновления,
открыть логи.

## Данные (в корне, не в git)

`custom/` версии, `backups/worlds/` бэкапы миров, `java/` JRE,
`profile.json`, `playtime.json`, `pownlauncher.log`, кэш `versions_cache.json`
(в git не коммитятся). `builds_manifest.json` — сид-кэш манифеста сборок
(в репозитории, приложение перезаписывает его при обновлении из сети).

## Сборка релиза

```bash
pip install pyinstaller
pyinstaller Pownlauncher.spec
python make_release.py 1.1.0 --win dist/Pownlauncher.exe --linux dist/Pownlauncher --notes "..."
```
