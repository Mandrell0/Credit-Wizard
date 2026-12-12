"""Print pages of a saved document.  Run:  .venv/Scripts/python defaults/scripts/page.py NAME FIRST [LAST]"""
import sys

from get_10ks import DOCS

name, a = sys.argv[1], int(sys.argv[2])
b = int(sys.argv[3]) if len(sys.argv) > 3 else a
for chunk in (DOCS / f"{name}.txt").read_text(encoding="utf-8").split("=== PAGE ")[1:]:
    num, body = chunk.split(" ===\n", 1)
    if a <= int(num) <= b:
        print(f"=== PAGE {num} ===\n{body}")
