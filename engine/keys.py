"""Free API keys: read from the environment, then the Streamlit secrets (the live app), then the project's .env.
A key is never shown, logged or saved anywhere else."""
from __future__ import annotations

import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

FRED = "FRED_API_KEY"
ALPHA_VANTAGE = "ALPHAVANTAGE_API_KEY"
EIA = "EIA_API_KEY"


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
