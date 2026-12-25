"""Credit Wizard screens: the holdings file (used by Score Past Pitches), and the "Save as a holding" box in the first tab.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are available here,
and the table helpers (table, R, C, colour_css) from display.py exist by the time these functions are called. This
file only defines things: nothing is drawn until _holdings_upload() or holding_box() is called.

Holdings are kept in a download/upload file (several holdings per file), because Streamlit Cloud forgets saved files
when it restarts."""
from __future__ import annotations

from engine import positions

POSITION_FUNCTION = "Monitor a Position"
POSITION_CAPTION = "Track the portfolio's returns, spreads and news."
HOLDINGS = "holdings"                 # session: the holdings on screen (a list of positions.Holding)


# ----------------------------------------------------------------------------------------------- the screen
def _add_holdings(new: list) -> int:
    """Put uploaded holdings on the list; one already there (same ticker and CUSIP) is replaced. Returns how many."""
    have = ss.setdefault(HOLDINGS, [])
    for h in new:
        have[:] = [x for x in have if x.file_name != h.file_name] + [h]
    return len(new)


def _holdings_upload() -> None:
    up = st.file_uploader("Upload your holdings file (.json)", type=["json"], key="holdings_upload",
                          help="The file from \"Save as a holding\" (the bond function's first tab) or from "
                               "\"Save these pitches\". It can hold several bonds.")
    if up is None:
        return
    seen = (up.name, docs_engine.fingerprint(up.getvalue()))      # its contents: an edited file can keep its size
    if ss.get("holdings_upload_seen") == seen:          # the same file on a rerun: already on the list
        return
    ss["holdings_upload_seen"] = seen
    try:
        n = _add_holdings(positions.from_bytes(up.getvalue()))
    except ValueError as e:
        st.error(md(f"Could not read {up.name}: {e}"))
        return
    st.toast(f"{n} holding{'s' if n != 1 else ''} loaded from {up.name}")


# ----------------------------------------------------------------------------------------------- saving a holding
def _k_mm(v):
    """$ thousands (the team models) to $ millions (holdings)."""
    return None if v is None else v / 1000.0


def pitch_from_result(result) -> positions.Snapshot:
    """The pitch figures from this run (the first scenario, last twelve months): covenant headroom (the lowest
    EBITDA cushion), FCCR on your EBITDA, net leverage, debt room, liquidity, debt due in 2 years, recovery today,
    secured and total debt, interest coverage, and the S&P rating."""
    s = result.scenarios[0]
    k = "LTM" if "LTM" in s.periods else s.periods[0]
    basis = s.bases.get(k, CREDIT)
    p = s.pdata.get(k)
    ebitda = (p.ebitda or {}).get(basis) if p else None
    cushions = [t.cushions[basis].value for t in s.covenant_tests.get(k, [])
                if t.cushions.get(basis) is not None and t.cushions[basis].value is not None]
    fccr = (s.fccr.get(k) or {}).get("credit")
    cap_k = s.capacity.get(k)
    lev = cov = None
    if p and ebitda:
        if p.total_debt is not None:
            lev = (p.total_debt - (p.cash or 0.0)) / ebitda
        if p.interest:
            cov = ebitda / p.interest
    years = s.liquidity[:2]
    return positions.Snapshot(
        headroom_pct=min(cushions) * 100 if cushions else None,
        fccr=fccr.value if fccr else None, leverage=lev, interest_coverage=cov,
        debt_room=_k_mm(cap_k.value) if cap_k else None,
        liquidity=_k_mm(years[0].liquidity) if years else None,
        maturities_2y=_k_mm(sum(y.maturing or 0.0 for y in years)) if years else None,
        recovery_pct=s.recovery[0].recovery_pct if s.recovery else None,
        secured_debt=_k_mm(p.secured_debt) if p else None, total_debt=_k_mm(p.total_debt) if p else None,
        rating=ss.get("saved_issuer_rating") or "", period_end=k,
        notes=[f"Pitch figures are from the team model ({s.name}, {k}); the check reads SEC's tagged numbers, so "
               "a small move in FCCR or leverage can be a difference in method, not in the company."])


@st.cache_data(show_spinner=False, ttl=3600)
def _sec_pitch(cik: str, ticker: str):
    """The same figures from SEC's numbers already saved on this computer (no new request), or None."""
    facts, _ = sec_facts.load(cik, fetch=False)
    if facts is None:
        return None
    try:
        return positions.snapshot_from_sec(facts, ticker)
    except Exception:                                # noqa: BLE001  (not enough saved numbers: use the model's)
        return None


@st.cache_data(show_spinner=False, ttl=3600)
def _sec_company(name: str) -> tuple:
    """(ticker, CIK) of the company from SEC's saved company list (no new request), or ("", "")."""
    try:
        found = sec_facts.match("", name, sec_facts.companies(fetch=False) or []) if name else None
    except Exception:                                # noqa: BLE001
        found = None
    return (found[0], str(found[2])) if found else ("", "")


def make_holding(result, base_terms: dict, edited_cap: dict) -> positions.Holding:
    """The holding from this run and the boxes in "Save as a holding"."""
    company = base_terms.get("company") or ""
    pitch = pitch_from_result(result)
    cik = (ss.get("hold_new_cik") or "").strip()
    sec = _sec_pitch(cik, ss.get("hold_new_ticker") or "") if cik else None
    if sec is not None:          # the SEC basis, so the first check compares like with like
        pitch = replace(pitch, fccr=sec.fccr, leverage=sec.leverage, interest_coverage=sec.interest_coverage,
                        liquidity=sec.liquidity, maturities_2y=sec.maturities_2y, total_debt=sec.total_debt,
                        secured_debt=sec.secured_debt, last_filing=sec.last_filing, period_end=sec.period_end,
                        notes=["FCCR, leverage, liquidity and debt at the pitch are from SEC's tagged numbers "
                               f"(to {sec.period_end}), the same way the check reads them. Headroom, debt room "
                               "and recovery are from the app's covenant and recovery calculations."] + sec.notes)
    facts = deck_facts(base_terms, edited_cap, ss.get("our_ytw"))
    reasons = [positions.Reason(t.strip())
               for n in range(3) if (t := ss.get(f"hold_new_reason_{n}") or "").strip()]
    bought = ss.get("hold_new_date") or dt.date.today()
    return positions.Holding(
        company=company, ticker=(ss.get("hold_new_ticker") or "").strip().upper(), cik=cik,
        cusip=(ss.get("hold_new_cusip") or "").strip().upper(),
        bond=bond_title(base_terms).split(": ", 1)[-1], call=deck_call() or ss.get("hold_new_call") or "",
        reasons=reasons, purchase_date=bought.isoformat(), purchase_price=ss.get("hold_new_price"),
        ytw=ss.get("our_ytw"), fair_value=facts.get("fair_clean"), pitch=pitch,
        last_checked=bought.isoformat(), plan=pscore.plan_from_models(models))


def holding_box(result, base_terms: dict, edited_cap: dict) -> None:
    """First tab: save this bond as a holding, as a file to download (and upload in "Monitor a Position")."""
    with st.expander("Save as a holding (to monitor the bond after the fund buys it)"):
        st.caption("Upload the file in Monitor a Position.")
        company = base_terms.get("company") or ""
        if ss.get("hold_new_for") != company or "hold_new_ticker" not in ss:
            # another company now: its own ticker and SEC number
            ss["hold_new_for"] = company
            ss["hold_new_ticker"], ss["hold_new_cik"] = _sec_company(company)
        facts = deck_facts(base_terms, edited_cap, ss.get("our_ytw"))
        if facts.get("clean_price") is not None and ss.get("hold_new_price") is None:
            ss["hold_new_price"] = float(facts["clean_price"])
        if ss.get("hold_new_date") is None:
            ss["hold_new_date"] = dt.date.today()
        c1, c2, c3 = st.columns(3)
        c1.text_input("CUSIP", key="hold_new_cusip", help="The bond's CUSIP (Bloomberg, or the offering memo).")
        c2.text_input("Ticker", key="hold_new_ticker")
        c3.text_input("SEC company number (CIK)", key="hold_new_cik",
                      help="Needed to look up new filings. Found from the company name when SEC's list is saved.")
        c4, c5, c6 = st.columns(3)
        c4.date_input("Purchase date", key="hold_new_date")
        c5.number_input("Purchase price (clean)", min_value=0.0, max_value=300.0, step=0.25, format="%.2f",
                        key="hold_new_price", value=None)
        if deck_call():
            c6.text_input("The call", value=deck_call(), disabled=True, key="hold_new_call_shown",
                          help="From the Slides or Credit story tab.")
        else:
            c6.selectbox("The call", positions.CALLS, key="hold_new_call",
                         help="Pick it on the Slides or Credit story tab to have it filled in here.")
        st.markdown("**Top 3 reasons for the call**")
        for n in range(3):
            st.text_input(f"Reason {n + 1}", key=f"hold_new_reason_{n}", label_visibility="collapsed",
                          placeholder=f"Reason {n + 1}, e.g. \"Leverage is low for the rating\"")
        h = make_holding(result, base_terms, edited_cap)
        if not h.cusip:
            st.caption("Add the CUSIP so the holdings sheet's price is found.")
        ss["hold_new_bytes"] = data = positions.to_bytes(h)
        download("Save as a holding (download)", data, file_name=h.file_name,
                 mime="application/json", key="hold_new_download",
                 help="The holding file: keep it, and upload it in \"Monitor a Position\".",
                 what="holding", same=h.company)
