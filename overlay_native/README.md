# Pownlauncher Native Overlay

Внутриигровой оверлей для Linux: работает **внутри процесса Minecraft** через
`LD_PRELOAD`, поэтому не отбирает фокус у игры и не сворачивает её.

```
libpownoverlay.so  ← LD_PRELOAD в Java-процесс
  ├─ glXSwapBuffers  (хук) → рисует ImGui поверх кадра игры
  └─ XNextEvent      (хук) → ввод уходит в оверлей, игра продолжает работать
```

## Возможности

- Верхняя плашка-вкладки: браузер, калькулятор, todo, таймер, заметки, часы,
  будильник.
- Открытие/закрытие: **Ctrl+Shift+O**, закрытие — ещё и **Esc**.
- Пока оверлей открыт, ввод игры не доходит (ходьба/камера не дёргаются),
  но игра продолжает работать.
- Сохранение todo/заметок/таймера/будильника:
  `~/.local/share/pownlauncher/overlay_native.txt`.

## Сборка

Нужны g++ и заголовки X11/OpenGL. Если пакетов разработки нет:

```bash
apt-get download libx11-dev libgl-dev libglx-dev
mkdir -p /tmp/sysroot
for f in *.deb; do dpkg-deb -x "$f" /tmp/sysroot; done
make SYSROOT=/tmp/sysroot
```

Обычная сборка: `make`.

## Запуск

```bash
LD_PRELOAD=$PWD/libpownoverlay.so java -jar ...   # или через лаунчер
```

Проверка без Minecraft (обычное GLX-окно):

```bash
POWN_OVERLAY_START_OPEN=1 LD_PRELOAD=$PWD/libpownoverlay.so ./glx_test
```

## Переменные окружения

| Переменная | Значение |
|---|---|
| `POWN_OVERLAY_START_OPEN` | открыть оверлей сразу |
| `POWN_OVERLAY_OPACITY` | затемнение фона, 0..1 (по умолчанию 0.5) |
| `POWN_OVERLAY_STATE` | путь к файлу состояния виджетов |
| `POWN_OVERLAY_FONT_SCALE` | масштаб шрифта (по умолчанию от высоты окна) |
| `POWN_CEF_DIR` | дистрибутив CEF для вкладки-браузера |
| `POWN_OVERLAY_DEBUG` | печать отладочных кадров в stderr |

## Ограничения

- Linux/X11 (XWayland тоже подходит); Windows-версия с инъекцией DLL — отдельно.
- Браузер: вкладка «Браузер» показывает настоящий Chromium через CEF,
  если библиотека собрана с `WITH_CEF=1` (см. ниже), иначе заглушку.

## Браузер (CEF, экспериментально)

CEF не входит в репозиторий (`libcef.so` ~1.4 ГБ). Скачайте дистрибутив
с https://cef-builds.spotifycdn.com/index.html и соберите:

```bash
make SYSROOT=... WITH_CEF=1 CEF_DIR=/path/to/cef_binary_..._linux64_minimal
```

Запуск: `POWN_CEF_DIR=/path/to/cef_binary_... LD_PRELOAD=.../libpownoverlay.so ...`
В `$CEF_DIR` нужны `powncef_helper`, а рядом с `libcef.so` — `icudtl.dat` и `.pak`.

Статус: CEF инициализируется и рендерит кадры страницы, но интеграция в
оверлее ещё нестабильна (в работе). Сборка без `WITH_CEF` полностью рабочая.
