"""Credit Wizard screen: the "Score Past Pitches" tab of the portfolio function (engine/pitch_score.py).

Run by app.py in its own namespace (see ui/__init__.py). It only defines things: show_pitch_scores() is called by
ui/portfolio.py. Pitches live in the user's own holdings file (ui/positions.py), never in the public GitHub store."""
from __future__ import annotations

from engine import pitch_score as pscore

SCORE_TAB = "Score Past Pitches"
SCORE_COLOUR = {pscore.HIGH: "red", pscore.LOW: "yellow", pscore.RIGHT: "green"}
SCORE_TIPS = {"coverage": "Adj. EBITDA / interest expense", "fccr": "CREDIT's own FCCR for the pitch and the company alike: "
              "(Adj. EBITDA - capex) / interest expense", "leverage": "(Total debt - cash) / Adj. EBITDA",
              "fcf": "Operating cash flow - capex"}
SCORE_HOW = ("**Score out of 10:** how close the pitch's model came to what the company reported. 10 is spot on, 5 is a typical miss. "
             "Lines in bold count double. Each line is judged on its change since the pitch's last actual year (in brackets), because the "
             "model and SEC can define a figure differently.")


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
        c1, c2, c3, c4 = st.columns(4)
        c1.text_input("Ticker", key="score_ticker")
        c2.text_input("Security", key="score_security", placeholder="e.g. Senior Notes")
        c3.number_input("Coupon (%)", min_value=0.0, max_value=25.0, value=None, step=0.125, format="%.3f", key="score_coupon")
        c4.number_input("Maturity year", min_value=2000, max_value=2100, value=None, step=1, format="%d", key="score_year",
                        placeholder="e.g. 2031")
        c4, c5, c6 = st.columns(3)
        c4.date_input("Pitch date", key="score_date", value=None)
        c5.number_input("Clean price at the pitch", min_value=0.0, max_value=300.0, value=None, step=0.25,
                        format="%.2f", key="score_price", placeholder="Optional",
                        help="Left blank, it is looked up in funds' reports to SEC.")
        c6.selectbox("The call", positions.CALLS, key="score_call")
        if not st.button("Add this pitch", key="score_add", type="primary"):
            return
        ticker = (ss.get("score_ticker") or "").strip().upper()
        if not ups or not ticker or not ss.get("score_date"):
            st.warning("Add the model, the ticker and the pitch date first.")
            return
        try:
            plan = pscore.plan_from_models([load_model_bytes(u.name, u.getvalue()) for u in ups])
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
        coupon, year, price = ss.get("score_coupon"), ss.get("score_year"), ss.get("score_price")
        then, why = fund_price(found[1], coupon, year, ss["score_date"]) if price is None else (None, "")
        new = positions.Holding(company=found[1], ticker=ticker, cik=str(found[2]),
                                cusip=then.cusip if then else "",
                                bond=pupdate.bond_name(coupon, ss.get("score_security"), year), call=ss.get("score_call") or "",
                                purchase_date=day, purchase_price=then.price if then else price, last_checked=day, plan=plan)
        old = next((h for h in ss.get(HOLDINGS) or [] if h.file_name == new.file_name
                    or h.ticker == ticker and h.bond == new.bond), None)
        if old is not None:                          # already on the list: only its projections are added
            old.plan = plan
        else:
            _add_holdings([new])
        ss["score_unsaved"] = True
        st.success(md(f"Added {found[1]}." + (f" Clean price at the pitch: {then.line}." if then else f" {why}" if why else "")))


def _points_colour(p: float) -> str:
    return "#1e7b4a" if p >= 6.5 else "#a86b00" if p >= 3.5 else "#b42318"


def _score_tables(s) -> None:
    """One table per closed year, then the year under way (shown, not counted)."""
    for year in sorted({x.year for x in s.lines}) + ([s.early[0].year] if s.early else []):
        early = bool(s.early) and year == s.early[0].year
        st.markdown(f"**{year}, so far (to {s.early_to}), not counted yet**" if early else f"**{year}**")
        rows = []
        for x in s.early if early else [x for x in s.lines if x.year == year]:
            fig, plain = x.figure, early or not x.verdict
            verdict = x.verdict[:1].upper() + x.verdict[1:] if x.verdict else "n.a."
            rows.append(R(fig.name, [C(pscore.cell(x.said, x.projected, fig)), C(pscore.cell(x.came, x.actual, fig)),
                                     C(verdict + (", worse than the downside case" if x.below_downside else ""),
                                       "" if plain else SCORE_COLOUR[x.verdict]),
                                     *([] if early else [C("n.a." if x.points is None else f"{x.points:.1f}")])],
                          hover=x.why_not, cls="main" if fig.main else "", name_tip=SCORE_TIPS.get(fig.key, "")))
        table(["Projected", "Actual", "The pitch was"] + ([] if early else ["Points"]), rows, first="Since the pitch")


def show_pitch_scores(points: list) -> None:
    """The tab. points: the holdings sheet's and FINRA's prices."""
    _holdings_upload()
    _old_pitch_box()
    held = ss.get(HOLDINGS) or []
    if not held:
        st.info("No pitches yet. Upload your holdings file or add an older pitch above.")
        return
    if ss.get("score_unsaved"):                      # pitches added here are lost when the app restarts
        download("Save these pitches", positions.to_bytes(held), file_name="credit_holdings.json",
                 mime="application/json", key="score_save", help="Upload the file here next time.",
                 what="saved pitches")
    index = pf_fred([perf.BENCHMARKS["US High Yield (ICE BofA)"]])
    hy = next(iter(index.values()), None)
    latest, scores = {**pf_latest(points), **{c: x[0] for c, x in (ss.get("pf_now_prices") or {}).items()}}, []
    today = dt.date.today()
    with st.spinner("Reading what each company has reported since its pitch..."):
        for h in held:
            got, msg = (None, "No SEC company number (CIK) is saved for this pitch.") if not h.cik else \
                _pitch_actuals(h.cik, int(h.plan["base_year"])) if h.plan else (pscore.Actual(), "")
            s = pscore.score(h, got or pscore.Actual())
            s.problem = msg or s.problem
            price = latest.get((h.cusip or "").upper()[:8] or "-")
            now = None
            if price is None and h.purchase_price:
                due = re.search(r"\b(20\d\d)\b", h.bond or "")
                now, _ = fund_price(h.company, pscore.coupon_of(h.bond), due and int(due.group(1)), None, h.cusip)
                price = now.price if now else None
            s.call_line, s.call_right = pscore.call_score(h, price, hy.obs if hy is not None else {},
                                                         now.day if now else today)       # to the price's own date
            if now and s.call_right is not None:
                s.call_line += f" Clean price now: {now.line}."
            scores.append(s)
    st.caption(SCORE_HOW)
    for h, s in zip(held, scores):
        head = f"{s.company} ({s.ticker}), {s.call or 'no call'}, {s.date or 'no date'}"
        got, points = s.verdict(), s.points()
        with st.expander(head + (f": {points:.1f} / 10" if points is not None else "") + (f", {got}" if got else "")):
            if points is not None:
                st.markdown(f"<span style='background:{_points_colour(points)};color:#fff;border-radius:6px;padding:2px 10px;"
                            f"font-weight:700'>{points:.1f} / 10</span>", unsafe_allow_html=True)
            if s.problem:
                st.info(md(s.problem))
            if s.lines or s.early:
                _score_tables(s)
            st.markdown(md(s.call_line))
            if h.reasons:
                st.caption(md("The reasons given: " + "; ".join(r.text for r in h.reasons) + "."))
