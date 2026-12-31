"""Saves the yearly averages of the market volumes in engine/playbooks.py to defaults/market_volume.json (needs the FRED key)."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import fred, playbooks, price_index  # noqa: E402

out, today = playbooks._saved(), dt.date.today()
for sid in playbooks.VOLUME:
    try:
        got = {y: round(v, 3) for y, v in price_index.annual(fred._fetch(sid, "2014-01-01", 20).obs).items()}
    except Exception as e:                                # noqa: BLE001
        print(f"{sid}: not saved ({type(e).__name__})")
        continue
    out[sid] = {str(y): v for y, v in sorted(got.items())}
    print(sid, min(got), max(got), got[max(got)])
playbooks.SAVED.write_text(json.dumps(out, indent=0), encoding="utf-8")
