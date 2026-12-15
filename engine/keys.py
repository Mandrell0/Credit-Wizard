"""Free API keys: read from the environment, then the Streamlit secrets (the live app), then the project's .env.
A key is never shown, logged or saved anywhere else."""
from __future__ import annotations

import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

FRED = "FRED_API_KEY"
ALPHA_VANTAGE = "ALPHAVANTAGE_API_KEY"
EIA = "EIA_API_KEY"
SEC_USER_AGENT = "SEC_USER_AGENT"        # "name email": SEC asks automated tools to say who they are (not a key)
SEC_FALLBACK = "CreditWizard research script admin@example.com"


def secret(name: str) -> str:
    key = os.environ.get(name, "").strip()
    if key:
        return key
    try:
        import streamlit as st
        key = str(st.secrets.get(name, "")).strip()
        if key:
            return key
    except Exception:
        pass
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            n, _, value = line.partition("=")
            if n.strip() == name:
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def agent(url: str) -> dict:
    """The User-Agent header for a request. SEC (sec.gov) gets the name and email in the SEC_USER_AGENT setting, as
    its fair-access rules ask; every other site gets only the app's name, so the email goes to SEC alone."""
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    if host == "sec.gov" or host.endswith(".sec.gov"):
        return {"User-Agent": secret(SEC_USER_AGENT) or SEC_FALLBACK}
    return {"User-Agent": "CreditWizard research script"}
