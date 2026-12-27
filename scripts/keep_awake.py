"""Visits the live app so it stays awake (.github/workflows/keep-awake.yml). Streamlit puts an app to sleep after 12 hours without
a visitor, and only a real browser counts as one. If the app is asleep already, this presses its wake-up button.

    python scripts/keep_awake.py [address]       needs playwright and Google Chrome (both are on GitHub's machines)"""
from __future__ import annotations

import re
import sys
import time

URL = "https://credit-wizard.streamlit.app/"
WAKE = re.compile(r"get this app back up", re.I)
READY = "Interpret the Results"             # words only the running app shows
WAIT = 240                                  # seconds: waking up can take a few minutes


def visit(page, url: str = URL, wait: float = WAIT, pause: float = 3) -> str:
    """"awake" or "woken" once the app itself is on screen; "" when it never came."""
    page.goto(url, wait_until="domcontentloaded", timeout=90_000)
    woken, end = False, time.monotonic() + wait
    while time.monotonic() < end:
        for frame in page.frames:
            try:
                if frame.get_by_text(READY).count():
                    return "woken" if woken else "awake"
                button = frame.get_by_role("button", name=WAKE)
                if not woken and button.count():
                    button.first.click()
                    woken = True
            except Exception:                                # noqa: BLE001  (the page was changing: look again)
                continue
        time.sleep(pause)
    return ""


def main() -> int:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        try:
            got = visit(browser.new_page(), sys.argv[1] if len(sys.argv) > 1 else URL)
        finally:
            browser.close()
    print({"awake": "The app was awake.", "woken": "The app was asleep and is awake again."}.get(got, "The app did not open."))
    return 0 if got else 1


if __name__ == "__main__":
    sys.exit(main())
