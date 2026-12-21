"""Credit Wizard screens: "Monitor a Position" (Milestone 19 part B), and the "Save as a holding" box on Home.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are available here,
and the table helpers (table, R, C, colour_css) from display.py exist by the time these functions are called. This
file only defines things: nothing is drawn until show_positions() or holding_box() is called.

Holdings are kept in a download/upload file (several holdings per file), because Streamlit Cloud forgets saved files
when it restarts. All the checking lives in engine/positions.py; prices from a file in engine/bond_math.py."""
from __future__ import annotations

from engine import bond_math
from engine import positions

POSITION_FUNCTION = "Monitor a Position"
POSITION_CAPTION = ("The whole portfolio: every bond's return, diversification, the market's spreads and benchmarks, "
                    "where to improve, the quarterly release dates and the quarterly update report.")
HOLDINGS = "holdings"                 # session: the holdings on screen (a list of positions.Holding)
HOLDING_CHECKS = "holding_checks"     # session: file name -> (Check, problems, price line)

POSITION_INTRO = (
    "Keep an eye on a bond after the fund buys it. Upload your holdings file (made with **Save as a holding** on "
    "the bond function's Home tab), then check each one: the new 10-Q, 10-K and 8-K filings on SEC EDGAR since the "
    "last check, the latest quarter's numbers against the pitch, red alerts, and whether each reason for the call "
    "still holds. Download the updated file at the end: it remembers the date of the check, so next time only newer "
    "filings are shown.")

# what each verdict looks like in the tables
VERDICT_COLOUR = {"better": "green", "worse": "red", "same": "", "not checked": "n.a."}
THESIS_COLOUR = {"still holds": "green", "weaker": "yellow", "broken": "red", "not checked": "n.a."}
ACTION_COLOUR = {"no change": "green", "keep": "green", "review": "yellow", "consider selling": "red"}
ACTION_WORDS = {"no change": "No change", "keep": "Keep", "review": "Review", "consider selling": "Consider selling"}

# what a reason for the call can be tied to (the figure the check reads it against)
REASON_FIGURES = {"": "Not tied to a figure (checked by hand)"} | {k: name for k, name, *_ in positions.FIGURES} | \
    {"rating": "S&P rating", "price": "Bond price"}


# ----------------------------------------------------------------------------------------------- the screen
def _add_holdings(new: list) -> int:
    """Put uploaded holdings on the list; one already there (same ticker and CUSIP) is replaced. Returns how many."""
    have = ss.setdefault(HOLDINGS, [])
    for h in new:
        have[:] = [x for x in have if x.file_name != h.file_name] + [h]
        ss.setdefault(HOLDING_CHECKS, {}).pop(h.file_name, None)
    return len(new)


def _holdings_upload() -> None:
    up = st.file_uploader("Upload your holdings file (.json)", type=["json"], key="holdings_upload",
                          help="The file from \"Save as a holding\" or from \"Download updated holdings\". It can "
                               "hold several bonds. No file yet? Save one from the bond function's Home tab.")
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


def _price_file() -> list:
    """The price points in the uploaded price file (every bond in it), or [] (a problem is shown)."""
    up = st.file_uploader("Optional: a bond price file (.csv or .xlsx: CUSIP, date, price)",
                          type=["csv", "xlsx"], key="holdings_prices",
                          help="From Bloomberg, TRACE through WRDS, or a broker sheet. The latest price for each "
                               "bond's CUSIP is compared with the price paid. A price typed below wins.")
    if up is None:
        return []
    try:
        return bond_math.read_price_file(up.getvalue(), up.name)
    except bond_math.PriceFileProblem as e:
        st.warning(md(f"Could not read the price file: {e}"))
        return []


def _price_for(h, typed, points: list) -> tuple:
    """(today's price or None, a line saying where it came from)."""
    if typed is not None:
        return float(typed), f"Price {typed:.2f}, typed in."
    in_file = {p.cusip.upper() for p in points if p.cusip}
    if h.cusip and in_file:
        mine = [p for p in points if (p.cusip or "").upper() == h.cusip.upper()]
    else:                                  # no CUSIP to match on: only a file about one bond can be this one's
        mine = list(points) if len(in_file) <= 1 else []
    if not mine:
        return None, ""
    last, vwap = bond_math.latest(mine)
    extra = f" (5-day size-weighted {vwap:.2f})" if vwap is not None else ""
    return last.price, f"Price {last.price:.2f} on {last.day}, from the price file{extra}."


def check_holding(h, price) -> tuple:
    """Run one check: (positions.Check, problems in plain English). The holding's last check date moves to today
    when SEC's list of filings could be read."""
    problems, now, filings = [], positions.Snapshot(), []
    if not h.cik:
        problems.append("No SEC company number (CIK) is saved for this holding, so its filings and numbers can't "
                        "be looked up. Save it again with the CIK filled in.")
    else:
        try:
            facts, msg = positions.load_facts(h.cik, fetch=True)
            if facts is None:
                problems.append(msg)
            else:
                now = positions.snapshot_from_sec(facts, h.ticker)
        except Exception as e:                       # noqa: BLE001  (a filing the reader can't follow: say so)
            problems.append(f"The latest numbers could not be read from SEC: {plain_reason(e)}.")
        try:
            filings = positions.new_filings(h.cik, h.last_checked or h.purchase_date)
            h.last_checked = dt.date.today().isoformat()
        except sec_filings.SecError as e:
            problems.append(f"New filings could not be checked: {e}")
    rating = (ss.get(f"hold_rating_{h.file_name}") or "").strip()
    if rating:
        now = replace(now, rating=rating)
    return positions.compare(h, now, filings, price), problems


def show_check(check, problems: list, price_line: str, pitch_notes: list) -> None:
    """One holding's result: alerts first, the suggested action, new filings, pitch vs now, the thesis check."""
    for p in problems:
        st.warning(md(p))
    if check.alerts:
        st.error(md("**Alerts**\n" + "\n".join(f"- {a.text}" for a in check.alerts)))
    else:
        st.success("No alerts.")
    colour = ACTION_COLOUR.get(check.action, "")
    st.markdown(f"<div class='note' style='{colour_css(colour)};padding:.5rem .8rem;border-radius:6px'>"
                f"<b>Suggested action: {esc(ACTION_WORDS.get(check.action, check.action))}.</b> "
                f"{esc(check.action_why)}</div>", unsafe_allow_html=True)

    st.markdown("**New filings since the last check**")
    if check.filings:
        lines = []
        for f in check.filings:
            flag = "".join(f" ⚠️ **Item {i}:** {md(meaning)}." for i, meaning in f.flags)
            lines.append(f"- [{md(f.label)}]({f.link}) (filed {f.filed}){flag}")
        st.markdown("\n".join(lines))
    else:
        st.caption("None.")

    st.markdown("**What changed: the pitch against now**" +
                (f" (latest quarter: {check.period_end})" if check.period_end else ""))
    if price_line:
        st.caption(md(price_line))
    if check.rows:
        table(["At the pitch", "Now", "What it means"],
              [R(r.figure, [C(r.pitch), C(r.now, VERDICT_COLOUR.get(r.verdict, "")), C(r.reading)])
               for r in check.rows], first="Figure", slide=False)
    else:
        st.caption("No figures to compare.")

    st.markdown(f"**Thesis check** (the call: {esc(check.call or 'not saved')})")
    if check.thesis:
        table(["Now", "Why"], [R(t.reason, [C(t.status, THESIS_COLOUR.get(t.status, "")), C(t.why)])
                               for t in check.thesis], first="Reason for the call", slide=False)
    else:
        st.caption("No reasons were saved with this holding.")
    for n in list(pitch_notes) + list(check.notes):
        st.caption(md(n))


def _holding_box(i: int, h, points: list, check_all: bool) -> None:
    with st.container(border=True):
        st.markdown(f"#### {esc(h.company)}: {esc(h.bond)}", unsafe_allow_html=True)
        bought = (f"bought {h.purchase_date}" if h.purchase_date else "") + \
            (f" at {h.purchase_price:.2f}" if h.purchase_price is not None else "")
        st.caption(md(" · ".join(x for x in (f"CUSIP {h.cusip}" if h.cusip else "", f"Call: {h.call}" if h.call
                                                                                       else "", bought,
                                             f"last checked {h.last_checked}" if h.last_checked else
                                             "not checked yet") if x)))
        c1, c2, c3 = st.columns([2, 2, 1.4], vertical_alignment="bottom")
        typed = c1.number_input("Today's price (clean, optional)", min_value=0.0, max_value=300.0, value=None,
                                step=0.25, format="%.2f", key=f"hold_px_{h.file_name}",
                                help="Typed prices win over the price file.")
        c2.text_input("Today's S&P rating (optional)", key=f"hold_rating_{h.file_name}",
                      placeholder=h.pitch.rating or "e.g. BB+",
                      help="Compared with the rating at the pitch: a cut raises an alert.")
        pressed = c3.button("Check for changes", key=f"hold_check_{i}", width="stretch")
        price, price_line = _price_for(h, typed, points)
        if pressed or check_all:
            with st.spinner(f"Checking {h.company} on SEC EDGAR..."):
                check, problems = check_holding(h, price)
            ss.setdefault(HOLDING_CHECKS, {})[h.file_name] = (check, problems, price_line)
        got = ss.get(HOLDING_CHECKS, {}).get(h.file_name)
        if got:
            show_check(*got, h.pitch.notes)


def show_positions() -> None:
    """The "Monitor a Position" function."""
    st.markdown(md(POSITION_INTRO))
    _holdings_upload()
    points = _price_file()
    holdings = ss.get(HOLDINGS) or []
    if not holdings:
        st.info("No holdings yet. Upload a holdings file above, or save one from the bond function: Home tab, "
                "\"Save as a holding\".")
        return
    top_l, top_r = st.columns([3, 1], vertical_alignment="center")
    top_l.markdown(f"**{len(holdings)} holding{'s' if len(holdings) != 1 else ''}**")
    check_all = top_r.button("Check all", key="hold_check_all", width="stretch", type="primary")
    st.caption("The suggested action is only a suggestion from the figures: the team decides.")
    for i, h in enumerate(holdings):
        _holding_box(i, h, points, check_all)
    st.download_button("Download updated holdings", data=positions.to_bytes(holdings),
                       file_name="credit_holdings.json", mime="application/json", key="holdings_download",
                       type="primary",
                       help="Keep this file (the app forgets it when it restarts) and upload it next time. It "
                            "remembers each holding's last check date.")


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
    reasons = [positions.Reason(t.strip(), ss.get(f"hold_new_fig_{n}") or "")
               for n in range(3) if (t := ss.get(f"hold_new_reason_{n}") or "").strip()]
    bought = ss.get("hold_new_date") or dt.date.today()
    return positions.Holding(
        company=company, ticker=(ss.get("hold_new_ticker") or "").strip().upper(), cik=cik,
        cusip=(ss.get("hold_new_cusip") or "").strip().upper(),
        bond=bond_title(base_terms).split(": ", 1)[-1], call=deck_call() or ss.get("hold_new_call") or "",
        reasons=reasons, purchase_date=bought.isoformat(), purchase_price=ss.get("hold_new_price"),
        ytw=ss.get("our_ytw"), fair_value=facts.get("fair_clean"), pitch=pitch,
        last_checked=bought.isoformat())


def holding_box(result, base_terms: dict, edited_cap: dict) -> None:
    """Home tab: save this bond as a holding, as a file to download (and upload in "Monitor a Position")."""
    with st.expander("Save as a holding (to monitor the bond after the fund buys it)"):
        st.caption("Keeps the call, its top reasons, the price paid and this run's figures (covenant headroom, FCCR, "
                   "leverage, debt room, liquidity, recovery, secured debt, rating). Upload the file in \"Monitor a "
                   "position\" to see what changed. Add it to a holdings file you already have by uploading both "
                   "there and downloading the updated file.")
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
        st.markdown("**Top 3 reasons for the call**, each tied to the figure that would show it breaking")
        for n in range(3):
            r1, r2 = st.columns([3, 2])
            r1.text_input(f"Reason {n + 1}", key=f"hold_new_reason_{n}", label_visibility="collapsed",
                          placeholder=f"Reason {n + 1}, e.g. \"Leverage is low for the rating\"")
            r2.selectbox(f"Figure {n + 1}", list(REASON_FIGURES), format_func=REASON_FIGURES.get,
                         key=f"hold_new_fig_{n}", label_visibility="collapsed")
        h = make_holding(result, base_terms, edited_cap)
        if not h.cusip:
            st.caption("Add the CUSIP so a price file can find the bond.")
        ss["hold_new_bytes"] = data = positions.to_bytes(h)
        st.download_button("Save as a holding (download)", data=data, file_name=h.file_name,
                           mime="application/json", key="hold_new_download",
                           help="The holding file: keep it, and upload it in \"Monitor a Position\".")
