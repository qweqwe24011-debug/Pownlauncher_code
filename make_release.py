#!/usr/bin/env python3
"""Генерирует launcher.json для автообновления Pownlauncher.

Порядок релиза:
  1. Поставь новую APP_VERSION в clodmain.py и собери бинарники (Windows и/или Linux).
  2. python make_release.py 1.1.0 --win dist/Pownlauncher.exe --linux dist/Pownlauncher --notes "Что нового"
  3. Создай на GitHub релиз с тегом v1.1.0 и приложи собранные файлы.
  4. Закоммить launcher.json в ту же ветку и папку, где лежит builds.json.
"""
import argparse
import hashlib
import json
import os

REPO = "qweqwe24011-debug/Pownlauncher"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("--win", help="путь к Pownlauncher.exe")
    ap.add_argument("--linux", help="путь к бинарнику Linux")
    ap.add_argument("--notes", default="")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--out", default="launcher.json")
    a = ap.parse_args()

    data = {"version": a.version, "notes": a.notes}
    for key, path in (("windows", a.win), ("linux", a.linux)):
        if not path:
            continue
        name = os.path.basename(path)
        data[key] = {
            "url": f"https://github.com/{a.repo}/releases/download/v{a.version}/{name}",
            "sha256": sha256(path),
        }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"Записан {a.out}")


if __name__ == "__main__":
    main()
