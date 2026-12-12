"""Step C helper: show where a phrase (regex, case-insensitive) appears in a saved document, with its page.

Run:  .venv/Scripts/python defaults/scripts/grep_doc.py NAME "regex" [chars of context, default 300]
"""
import re
import sys

from get_10ks import DOCS


def main():
    name, pat = sys.argv[1], re.compile(sys.argv[2], re.I)
    ctx = int(sys.argv[3]) if len(sys.argv) > 3 else 300
    text = (DOCS / f"{name}.txt").read_text(encoding="utf-8")
    for chunk in text.split("=== PAGE ")[1:]:
        num, body = chunk.split(" ===\n", 1)
        flat = re.sub(r"\s+", " ", body)
        for m in pat.finditer(flat):
            print(f"[p{num}] ...{flat[max(0, m.start() - ctx):m.end() + ctx]}...\n")


if __name__ == "__main__":
    main()
