"""Pull the defaulted bonds of the transportation Includes out of the Bloomberg SRCH export
(defaults/bloomberg/bb_defaults_values.xlsx, values pasted on the terminal) into defaults/transport_bb_bonds.csv.

Note: Bloomberg's "Bond Recovery Rate" is 0.40 for almost every bond (a standard assumption, not what holders got;
Hertz bondholders were paid in full) and "Bloomberg Recovery Rate" is a model estimate. Neither is used as the
recovery; real recoveries come from the bankruptcy documents in Step C. Both are kept here for reference only.
"""
import csv
from pathlib import Path

import openpyxl

HERE = Path(__file__).resolve().parents[1]
# default in transport_review -> Bloomberg (issuer name starts with, default date or None for all)
MATCH = {
    "AMR 2011": [("American Airlines Group", None), ("American Airlines Inc", None)],
    "General Maritime 2011": [("Gener8 Maritime", None)],
    "Trailer Bridge 2011": [("Trailer Bridge", None)],
    "Global Aviation 2012": [("Global Aviation", None)],
    "Overseas Shipholding 2012": [("Overseas Shipholding", None)],
    "Hertz 2020": [("Hertz Corp", None)],
    "Spirit 2024": [("Spirit Airlines", "11/18/2024"), ("Spirit Loyalty", "11/18/2024")],
    "Spirit 2025": [("Spirit Loyalty", "8/29/2025")],
    "ModivCare 2025": [("ModivCare", None)],
}


def main():
    ws = openpyxl.load_workbook(HERE / "bloomberg" / "bb_defaults_values.xlsx", data_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    head = [str(h) for h in rows[0]]
    out = []
    for default, rules in MATCH.items():
        for r in rows[1:]:
            rec = dict(zip(head, r))
            name = str(rec["Issuer Name"] or "")
            if any(name.startswith(n) and (d is None or str(rec["Default Date"]) == d) for n, d in rules):
                out.append({"default": default, **{k: ("" if str(v).startswith("#N/A") else v) for k, v in rec.items()}})
    with (HERE / "transport_bb_bonds.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["default"] + head)
        w.writeheader()
        w.writerows(out)
    from collections import Counter
    print(Counter(r["default"] for r in out))


if __name__ == "__main__":
    main()
