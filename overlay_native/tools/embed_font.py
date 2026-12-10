#!/usr/bin/env python3
"""Встраивает TTF в C++-заголовок (чтобы .so не зависел от внешних файлов)."""
import sys

src = sys.argv[1]
data = open(src, "rb").read()
name = sys.argv[2] if len(sys.argv) > 2 else "kFontData"
print("// Сгенерировано tools/embed_font.py из", src, "- не править вручную")
print(f"static const unsigned char {name}[] = {{")
for i in range(0, len(data), 24):
    print("    " + ",".join(str(b) for b in data[i:i + 24]) + ",")
print("};")
print(f"static const unsigned int {name}Len = {len(data)};")
