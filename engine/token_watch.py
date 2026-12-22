"""An early check of the GitHub connection that keeps the team's saved companies: made when the app opens, so a token
that has expired, been deleted or lost its access is noticed before anyone does work that can't be saved.

    early(repo, token, make_store, today) -> [(level, message)]     level "error" or "warning"; [] when all is well

It uses the store's own check (engine/saved_docs.py) and changes nothing there. It never shows the token, and it never
holds the app up: past WAIT seconds it says nothing, as a slow connection is not a token problem."""
from __future__ import annotations

import datetime as dt
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TookTooLong
from typing import Callable, Optional

WAIT = 6                       # seconds the app waits for GitHub when it opens
SOON_DAYS = 14                 # a token that expires within this many days is flagged
EXPIRES = "github-authentication-token-expiration"       # GitHub's header, e.g. "2027-01-15 05:00:00 UTC"


def expiry(token: str) -> Optional[dt.date]:
    """The day the token expires, as GitHub says with every answer; None when it has no end date or can't be read."""
    req = urllib.request.Request("https://api.github.com/rate_limit", headers={   # costs none of the hourly limit
        "Authorization": f"Bearer {token}", "User-Agent": "CreditWizard", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=WAIT) as r:
            m = re.match(r"\d{4}-\d\d-\d\d", (getattr(r, "headers", None) or {}).get(EXPIRES) or "")
        return dt.date.fromisoformat(m.group(0)) if m else None
    except Exception:                                    # noqa: BLE001  (the store's own check says what is wrong)
        return None


def early(repo: str, token: str, make_store: Callable, today: Optional[dt.date] = None, wait: float = WAIT) -> list:
    if not repo and not token:
        return []                                        # not set up: the Saved Companies box says so
    if not (repo and token):
        missing = "SAVED_DOCS_REPO" if token else "SAVED_DOCS_TOKEN"
        return [("error", f"Saved companies are not connected to GitHub: {missing} is missing from the app's settings "
                          "(in Streamlit: Settings, Secrets). Until it is added, work saved here can be lost when the "
                          "app restarts.")]
    pool = ThreadPoolExecutor(max_workers=2)
    checked, ends = pool.submit(lambda: make_store().check()), pool.submit(expiry, token)
    pool.shutdown(wait=False)
    out = []
    try:
        public = checked.result(timeout=wait)
        if public:
            out.append(("warning", public))
    except TookTooLong:
        return []
    except Exception as e:                               # noqa: BLE001  (SaveError, whichever engine made it)
        return [("error", "Saving to the team's GitHub folder does not work right now, so fix this before you start: "
                          f"{e}")]
    try:
        day = ends.result(timeout=1)
    except Exception:                                    # noqa: BLE001
        day = None
    left = (day - (today or dt.date.today())).days if day else None
    if left is not None and left <= SOON_DAYS:
        when = "today" if left <= 0 else "tomorrow" if left == 1 else f"in {left} days"
        out.append(("warning", f"The GitHub token that keeps the team's saved companies expires {when} "
                               f"({day.isoformat()}). Make a new one before then: on GitHub, Settings, Developer "
                               "settings, Personal access tokens, Fine-grained tokens, pick the token and Regenerate; "
                               "then put it in SAVED_DOCS_TOKEN in Streamlit (Settings, Secrets)."))
    return out
