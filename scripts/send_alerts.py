"""The scheduled check for new filings (.github/workflows/filing-alerts.yml): emails the people who asked in the app's Email
Alerts tab. This repository's logs are public, so it prints counts only, never an address or a company.

    python scripts/send_alerts.py"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import filing_alerts, saved_docs  # noqa: E402


def main() -> int:
    if not (filing_alerts.can_send() and saved_docs._setting("SAVED_DOCS_REPO") and saved_docs._setting("SAVED_DOCS_TOKEN")):
        print("Email alerts are not set up yet: the four secrets are missing.")
        return 0
    try:
        out = filing_alerts.run(saved_docs.store(Path("saved_companies")))
    except Exception as e:                                   # noqa: BLE001  (its words could name something private)
        print(f"The check failed: {type(e).__name__}.")
        return 1
    print(", ".join(f"{k}: {v}" for k, v in out.items()))
    return 1 if (out["failed"] and not out["emails"]) or (out["companies"] and out["not read"] == out["companies"]) else 0


if __name__ == "__main__":
    sys.exit(main())
