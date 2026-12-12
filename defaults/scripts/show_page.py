"""Print pages of a saved 10-K text with number-only lines joined onto their label. Usage: show_page.py file p1 p2..."""
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding="utf-8")
parts = re.split(r"=== PAGE (\d+) ===\n", text)[1:]
pages = dict(zip(parts[0::2], parts[1::2]))
key = re.compile(sys.argv[-1], re.I) if sys.argv[-1].startswith("re:") is False and len(sys.argv) > 3 and not sys.argv[-1].isdigit() else None
for n in [a for a in sys.argv[2:] if a.isdigit()]:
    out = []
    for ln in pages[n].splitlines():
        if out and not re.search(r"[A-Za-z]{2}", ln):
            out[-1] += " " + ln
        else:
            out.append(ln)
    print(f"--- page {n}")
    for ln in out:
        if (key is None or key.search(ln)) and re.search(r"\d", ln):
            print("  ", re.sub(r"\s+", " ", ln)[:150])
