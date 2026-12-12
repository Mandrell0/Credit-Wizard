"""Print the key lines of the income statement, balance sheet and cash flow statement in a saved 10-K text,
with the page each is on. Usage: python find_statements.py <file.txt>"""
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding="utf-8")
pages = re.split(r"=== PAGE (\d+) ===\n", text)[1:]
pages = list(zip(pages[0::2], pages[1::2]))
HEAD = {"IS": r"statements? of (consolidated )?(operations|income|comprehensive)",
        "BS": r"balance sheets?", "CF": r"statements? of (consolidated )?cash flows?"}
KEY = re.compile(r"(total (operating )?revenues?|^\s*(total )?revenues?\b|operating (income|loss|revenues)|"
                 r"(income|loss) \(?(loss)?\)? ?from operations|depreciation|amortization|interest expense|"
                 r"capital expenditures|purchases? of (property|flight)|additions to|expenditures for|"
                 r"cash and cash equivalents|long-term debt|current (maturities|portion)|impairment|"
                 r"before income tax|total debt|notes payable)", re.I)
for kind, pat in HEAD.items():
    best = [(n, p) for n, p in pages if re.search(pat, p[:1200], re.I) and len(re.findall(r"\d{1,3},\d{3}", p)) > 15
            and not re.search(r"(?i)parent company|condensed|guarantor|notes to", p[:600])]
    for n, p in best[:1]:
        print(f"--- {kind} page {n}: {p[:150].splitlines()[0]}")
        for ln in p.splitlines():
            if KEY.search(ln) and re.search(r"\d", ln):
                print("   ", ln[:170])
