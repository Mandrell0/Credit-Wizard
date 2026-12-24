"""Credit Wizard screen: the "Score Past Pitches" tab of the portfolio function (engine/pitch_score.py).

Run by app.py in its own namespace (see ui/__init__.py). It only defines things: show_pitch_scores() is called by
ui/portfolio.py. Pitches live in the same holdings file as the Quarterly Review, never in the public GitHub store."""
from __future__ import annotations

from engine import pitch_score as pscore

SCORE_TAB = "Score Past Pitches"
SCORE_INTRO = ("What the team projected in each pitch, against what the company went on to report. Pitches come from "
               "your holdings file: **Save as a holding** on the bond function's Home tab now keeps the model's "
               "yearly projections too. For an older pitch, add its model below.")
SCORE_COLOUR = {pscore.HIGH: "red", pscore.LOW: "yellow", pscore.RIGHT: "green"}
SCORE_HOW = ("Both sides are measured as the change since the pitch's last actual year, because the team and SEC don't "
             "define EBITDA the same way. About right: revenue within 3%, EBITDA within 7.5%, free cash flow within 2% of "
             "revenue and net leverage within 0.5x in the first year, half as much again after that.")


@st.cache_data(show_spinner=False, ttl=6 * 3600)
def _pitch_actuals(cik: str, base_year: int):
    """(what the company reported since, a problem in plain English)."""
    facts, msg = positions.load_facts(cik, fetch=True)
    if facts is None:
        return None, msg
    try:
        return pscore.actuals(facts, base_year), ""
    except Exception as e:                           # noqa: BLE001  (numbers the reader can't follow: say so)
        return None, f"The company's numbers could not be read from SEC: {plain_reason(e)}."


def _old_pitch_box() -> None:
    """An older pitch: its model, and the call."""
    with st.expander("Add an older pitch from its model"):
        ups = st.file_uploader("The pitch's model files (.xlsx): Base, and Downside if there was one", type=["xlsx"],
                               accept_multiple_files=True, key="score_models",
                               help="Save them in Excel once first, so the numbers are in the file.")
        c1, c2, c3 = st.columns(3)
        c1.text_input("Ticker", key="score_ticker")
        c2.text_input("Bond", key="score_bond", placeholder="7.125% Senior Notes due 2031")
        c3.text_input("CUSIP (optional)", key="score_cusip")
        c4, c5, c6 = st.columns(3)
        c4.date_input("Pitch date", key="score_date", value=None)
        c5.number_input("Price at the pitch (optional)", min_value=0.0, max_value=300.0, value=None, step=0.25,
                        format="%.2f", key="score_price")
        c6.selectbox("The call", positions.CALLS, key="score_call")
        if not st.button("Add this pitch", key="score_add", type="primary"):
            return
        ticker = (ss.get("score_ticker") or "").strip().upper()
        if not ups or not ticker or not ss.get("score_date"):
            st.warning("Add the model, the ticker and the pitch date first.")
            return
        try:
            plan = pscore.plan_from_models([load_team_model(io.BytesIO(u.getvalue()), u.name) for u in ups])
        except (ModelFormatError, ValueError, KeyError) as e:
            st.error(md(f"The model could not be read: {plain_reason(e)}"))
            return
        if not plan:
            st.error("No projected years were found in the model.")
            return
        found = next((r for r in sec_company_list() if r[0].upper() == ticker), None)
        if found is None:
            st.error(md(f"{ticker} isn't on SEC's list of companies. Check the ticker."))
            return
        day = ss["score_date"].isoformat()
        new = positions.Holding(company=found[1], ticker=ticker, cik=str(found[2]),
                                cusip=(ss.get("score_cusip") or "").strip().upper(),
                                bond=(ss.get("score_bond") or "").strip(), call=ss.get("score_call") or "",
                                purchase_date=day, purchase_price=ss.get("score_price"), last_checked=day, plan=plan)
        old = next((h for h in ss.get(HOLDINGS) or [] if h.file_name == new.file_name), None)
        if old is not None:                          # already on the list: only its projections are added
            old.plan = plan
        else:
            _add_holdings([new])
        st.success(md(f"Added {found[1]}. Download the updated file below to keep it."))


def _score_table(s) -> None:
    rows = []
    for x in s.lines + s.early:
        early = x in s.early
        what = f"{x.year}, so far (to {s.early_to})" if early else str(x.year)
        kind = x.figure.kind
        verdict = x.verdict[:1].upper() + x.verdict[1:] if x.verdict else "n.a."
        rows.append(R(f"{what}: {x.figure.name}",
                      [C(pscore.show(x.projected, kind)), C(pscore.show(x.actual, kind)),
                       C(verdict + (", worse than the downside case" if x.below_downside else ""),
                         "" if early or not x.verdict else SCORE_COLOUR[x.verdict])],
                      hover=x.why_not or ("Not counted yet: the year isn't over." if early else "")))
    table(["Projected", "Actual", "The pitch was"], rows, first="Change since the pitch")


def show_pitch_scores(points: list) -> None:
    """The tab. points: the price file's points (the sidebar's)."""
    st.markdown(md(SCORE_INTRO))
    _old_pitch_box()
    held = ss.get(HOLDINGS) or []
    if not held:
        st.info(f"No pitches yet. Upload your holdings file on the {QUARTERLY_TAB} tab, or add an older pitch above.")
        return
    index = pf_fred([perf.BENCHMARKS["US High Yield (ICE BofA)"]])
    hy = next(iter(index.values()), None)
    latest, scores = pf_latest(points), []
    today = dt.date.today()
    with st.spinner("Reading what each company has reported since its pitch..."):
        for h in held:
            got, msg = (None, "No SEC company number (CIK) is saved for this pitch.") if not h.cik else \
                _pitch_actuals(h.cik, int(h.plan["base_year"])) if h.plan else (pscore.Actual(), "")
            s = pscore.score(h, got or pscore.Actual())
            s.problem = msg or s.problem
            price = ss.get(f"hold_px_{h.file_name}") or latest.get((h.cusip or "").upper()[:8] or "-")
            s.call_line, s.call_right = pscore.call_score(h, price, hy.obs if hy is not None else {}, today)
            scores.append(s)
    st.markdown("#### The Team's Record")
    habits = pscore.summary(scores)
    table(["Middle miss", "The habit"],
          [R(x.figure.name, [C(pscore.show(x.middle, x.figure.kind)), C(x.text())],
             hover="Below zero: the company did worse than the pitch said.") for x in habits], first="First year after the pitch")
    right, n = pscore.calls(scores)
    st.caption(md((f"Calls that beat the high-yield index test: {right} of {n}. " if n else
                   "No call can be scored yet: it takes a price at the pitch and one from today (the price file, or typed "
                   f"on the {QUARTERLY_TAB} tab). ") + SCORE_HOW))
    st.markdown("#### Each Pitch")
    for h, s in zip(held, scores):
        head = f"{s.company} ({s.ticker}), {s.call or 'no call'}, {s.date or 'no date'}"
        got = s.verdict()
        with st.expander(head + (f": {got}" if got else "")):
            if s.problem:
                st.info(md(s.problem))
            if s.lines or s.early:
                _score_table(s)
            st.markdown(md(s.call_line))
            if h.reasons:
                st.caption(md("The reasons given: " + "; ".join(r.text for r in h.reasons) + f". The {QUARTERLY_TAB} tab "
                              "checks whether each still holds."))
    st.download_button("Download updated holdings", data=positions.to_bytes(held), file_name="credit_holdings.json",
                       mime="application/json", key="score_download",
                       help="Keep this file: the app forgets it when it restarts.")
