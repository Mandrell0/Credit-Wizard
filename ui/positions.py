"""Milestone 19 part B: the "Monitor a Position" function, and the "Save as a holding" box of the bond function.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


POSITION_FUNCTION = "Monitor a Position"
POSITION_PURPOSE = """**Function's Purpose**

Watches a bond after the fund buys it. Save the position from *Interpret the Results* (Slides and Downloads tab,
**Save as a holding**), then come back here and press **Check for changes**: the app gets the new 10-Q, 10-K and
8-K filings from SEC EDGAR since the last check, works the numbers out again from the latest quarter, and compares
them with the pitch.

- **What changed**: each figure at the pitch and now, with a plain reading (better or worse for us).
- **Alerts** at the top: covenant headroom under 25%, FCCR down more than 0.5x or under 2.0x, leverage up more than
  0.5x, new secured debt (the priming risk), liquidity below the next 2 years of maturities, the price down more
  than 5 points, a rating cut.
- **Thesis check**: each reason for the call marked still holds, weaker or broken, and a suggested action (keep,
  review or consider selling). A suggestion only: the team decides.

Holdings are saved in the app's folder and can be downloaded as a file, to pass around or load on the live app."""


@st.cache_data(ttl=86400, show_spinner=False, max_entries=16)
def position_build(cik: int, ticker: str) -> tuple:
    """(Build or None, message): the company's numbers from SEC EDGAR (the model's saved copies)."""
    facts, msg = sec_facts.load(cik, fetch=True, keep=mbuild.KEEP_TAGS)
    if facts is None:
        return None, msg
    try:
        return mbuild.gather(facts, ticker), ""
    except Exception as e:                                   # noqa: BLE001
        return None, f"Not enough tagged 10-K numbers on SEC EDGAR ({e})."


@st.cache_data(ttl=86400, show_spinner=False, max_entries=16)
def position_secured(cik: int, period_end: str) -> float | None:
    """Secured debt ($mm) on the balance sheet day, where the company tags it (its own saved copy)."""
    try:
        facts, _ = sec_facts.load(cik, cache=positions.FOLDER.parent / "sec_secured", keep=positions.SECURED_TAGS)
    except Exception:                                        # noqa: BLE001
        return None
    got = facts.instant(sorted(positions.SECURED_TAGS), period_end) if facts is not None else None
    return got.value / 1e6 if got is not None else None


@st.cache_data(ttl=3600, show_spinner=False, max_entries=16)
def position_filings(cik: int, since: str) -> list:
    return sec_filings.filings(cik, forms=("10-K", "10-Q", "8-K", "10-K/A", "10-Q/A", "8-K/A"), since=since)


def _tightest(result) -> tuple:
    """(the tightest covenant test as {"family", "direction", "limit", "name"}, its headroom shown) at the latest
    period, from the bond function's results."""
    k, *_ = _latest_ratios(result)
    s = result.scenarios[0] if result and result.scenarios else None
    best = None
    for t in (s.covenant_tests.get(k) or []) if s and k else []:
        m = t.cushions.get(s.bases.get(k)) or next(iter(t.cushions.values()), None)
        if m is not None and m.value is not None and (best is None or m.value < best[1].value):
            best = (t, m)
    if best is None:
        return {}, None
    c = best[0].covenant
    return {"family": c.family, "direction": c.direction, "limit": c.limit, "name": c.name}, best[1].display


def holding_from_results(result, terms, cap, sp) -> positions.Holding:
    """A holding with the pitch's numbers: the team model's, shown for reference, and SEC's for the same period,
    which a later check compares like for like."""
    s = result.scenarios[0]
    k, lev, fccr, cov = _latest_ratios(result)
    covenant, room_txt = _tightest(result)
    cap_ = cap
    secured = sum(i.principal for i in cap_.instruments if i.secured) / 1000.0
    revolver = sum(i.commitment for i in cap_.instruments if i.is_revolver) / 1000.0
    by_year = {}
    for i in cap_.instruments:
        if i.maturity_date and not i.is_revolver:
            by_year[str(i.maturity_date.year)] = by_year.get(str(i.maturity_date.year), 0.0) + i.principal / 1000.0
    model = {"headroom": room_txt, "fccr": s.fccr.get(k, {}).get("credit").display if s.fccr.get(k, {}).get("credit")
             else None, "leverage": times(lev), "liquidity": money(s.liquidity[0].liquidity) if s.liquidity else None,
             "debt_room": s.capacity[k].display if s.capacity.get(k) else None,
             "recovery": f"{s.recovery[0].recovery_pct:.1f}%" if s.recovery else None, "secured": f"${secured:,.0f}mm",
             "rating": ((sp or {}).get("published") or {}).get("issuer_rating") or ""}
    rows = sec_company_list()
    found = sec_facts.find(terms.company, rows) if rows and terms.company else []
    ticker, _, cik = found[0] if found else ("", "", 0)
    pitch_sec = {}
    if cik:
        b, _ = position_build(int(cik), ticker)
        if b is not None:
            pitch_sec = positions.sec_figures(b, covenant, revolver, position_secured(int(cik), b.ltm_end))
            pitch_sec["recovery"] = s.recovery[0].recovery_pct if s.recovery else None
    px = ss.get("px_clean")
    fair = deck_facts({}, {}, None).get("fair_clean")
    return positions.Holding(terms.company, terms.bond_short_name, int(cik or 0), ticker, str(terms.our_bond.get("cusip") or ""),
                             deck_call(), [], fair, ss.get("our_ytw"), px, dt.date.today().isoformat(),
                             {k_: v for k_, v in model.items() if v}, pitch_sec, covenant, revolver, by_year,
                             dt.date.today().isoformat(), dt.date.today().isoformat())


def show_save_holding(result, terms, cap, sp) -> None:
    """The bond function's "Save as a holding" box (Slides and Downloads tab)."""
    st.subheader("Save as a Holding")
    st.caption("After the fund buys the bond: keeps the call, its reasons and the numbers at the pitch, so "
               f"*{POSITION_FUNCTION}* can check them against each new filing.")
    if result is None or not result.scenarios:
        note("The results are needed first (a model and the documents).", small=True)
        return
    story = ss.get("credit_story_obj")
    default = "\n".join(cstory.storylines(story, deck_call())[:3]) if story and deck_call() else ""
    reasons = st.text_area("The call's top 3 reasons (one a line)", value=default, key="holding_reasons", height=90,
                           help="From the credit story when there is one. Each reason is checked against the "
                                "numbers it rests on (leverage, FCCR, liquidity, covenants, secured debt, recovery, "
                                "price).")
    if not deck_call():
        st.caption("No call made yet: pick Buy, Hold or Sell on this tab first.")
    if st.button("Save as a holding", key="holding_save", disabled=not deck_call()):
        with st.spinner("Getting the same numbers from SEC EDGAR, for comparing later..."):
            h = holding_from_results(result, terms, cap, sp)
        h.reasons = [r.strip() for r in reasons.splitlines() if r.strip()][:3]
        positions.save(h)
        ss["holding_saved"] = h.to_json()
        st.success(md(f"Saved: {h.company}, {h.bond} ({h.call}). Check it in *{POSITION_FUNCTION}*."))
    if ss.get("holding_saved"):
        st.download_button("Download the holding (.json)", ss["holding_saved"], file_name="holding.json",
                           mime="application/json", key="holding_dl")


def check_holding(h: positions.Holding) -> dict:
    """Everything a check shows (kept in the session until the next check)."""
    out = {"problems": []}
    b, msg = position_build(h.cik, h.ticker) if h.cik else (None, "No SEC EDGAR company for this holding.")
    if b is None:
        out["problems"].append(msg)
        now = {}
    else:
        now = positions.sec_figures(b, h.covenant, h.revolver, position_secured(h.cik, b.ltm_end))
        now["recovery"] = h.pitch_sec.get("recovery")          # needs the bond function's documents: unchanged
    price_now = ss.get(f"holding_price_{h.key}")
    rating_now = (ss.get(f"holding_rating_{h.key}") or "").strip()
    if price_now:
        now["price"] = price_now
    try:
        fs = positions.filings_since(position_filings(h.cik, h.last_check or h.saved_on), h.last_check or h.saved_on)
    except Exception as e:                                     # noqa: BLE001
        fs = []
        out["problems"].append(f"SEC EDGAR's filing list could not be read ({plain_reason(e)}).")
    pitch = dict(h.pitch_sec, price=h.price)
    out["changes"] = positions.compare(pitch, now)
    out["alerts"] = positions.alerts(h, now, fs, price_now=price_now, rating_now=rating_now)
    out["thesis"], out["action"] = positions.thesis_check(h.reasons, out["changes"], out["alerts"])
    out["filings"] = fs
    out["now"] = now
    return out


def show_holding(h: positions.Holding) -> None:
    with st.container(border=True):
        st.markdown(f"**{esc(h.company)}: {esc(h.bond)}** ({esc(h.call or 'no call')}, saved {esc(h.saved_on)}; "
                    f"last checked {esc(h.last_check or 'never')})")
        c1, c2, c3 = st.columns(3)
        c1.number_input("Price now (clean, optional)", min_value=0.0, max_value=250.0, value=None, step=0.25,
                        key=f"holding_price_{h.key}", help="Typed in, from a price file or Bloomberg. Compared with "
                                                           f"the price at purchase ({h.price or 'not saved'}).")
        c2.text_input("Rating now (optional)", key=f"holding_rating_{h.key}", placeholder=h.pitch_model.get("rating")
                      or "e.g. BB+")
        if c3.button("Check for changes", key=f"holding_check_{h.key}", type="primary"):
            with st.spinner("Getting the new filings and numbers from SEC EDGAR..."):
                ss[f"holding_result_{h.key}"] = check_holding(h)
            h.last_check = dt.date.today().isoformat()
            positions.save(h)
        got = ss.get(f"holding_result_{h.key}")
        if not got:
            return
        for p in got["problems"]:
            st.warning(md(p))
        for a in got["alerts"]:
            st.error(md(f"**Alert:** {a.text}"))
        if not got["alerts"]:
            st.success("No alerts.")
        st.markdown(f"**Suggested action: {got['action']}** (a suggestion only: the team decides)")
        rows = []
        for c in got["changes"]:
            kind = positions.FIGURES[c.key][1]
            rows.append(R(c.label, [C(h.pitch_model.get(c.key, "n.a.")), C(positions.show(c.pitch, kind)),
                                    C(positions.show(c.now, kind), flags.RED if c.worse else
                                      flags.GREEN if c.worse is False else ""), C(c.reading)]))
        if rows:
            table(["At the pitch (your model)", "At the pitch (SEC)", f"Now (SEC, {got['now'].get('period', '')})",
                   "Reading"], rows, first="What changed", col_cls=["", "", "", "left wrap"], slide=False)
        if not any(c.worse is not None for c in got["changes"]):
            st.caption("No change since the pitch.")
        if got["thesis"]:
            st.markdown("**Thesis check**\n\n" + "\n".join(f"- **{s}:** {md(r)} ({w})" for r, s, w in got["thesis"]))
        if got["filings"]:
            st.markdown("**New filings since the last check**\n\n" + "\n".join(
                f"- {f.form} filed {f.filed}" + (f": **{'; '.join(why)}**" if why else "") +
                f" ([open](https://www.sec.gov/Archives/edgar/data/{h.cik}/{f.acc}/{f.primary}))" for f, why in
                got["filings"]))
        else:
            st.caption("No new 10-Q, 10-K or 8-K since the last check.")


def show_positions_function() -> None:
    """The "Monitor a Position" function: the saved holdings, each with its check."""
    st.markdown(POSITION_PURPOSE)
    up = st.file_uploader("Load a saved holding (.json)", type=["json"], key="holding_upload")
    if up is not None:
        try:
            positions.save(positions.Holding.from_json(up.getvalue().decode("utf-8")))
        except (ValueError, TypeError) as e:
            st.error(md(f"That file could not be loaded: {e}."))
    held = positions.load_all()
    if not held:
        note("No holdings saved yet. Save one from *Interpret the Results* (Slides and Downloads tab).", small=True)
        return
    for h in held:
        show_holding(h)
