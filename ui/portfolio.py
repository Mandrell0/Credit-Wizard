"""Credit Wizard screens: the portfolio function ("Monitor a Position"): the holdings sheet, then six tabs:
Manage the Portfolio, Portfolio Allocation (ui/allocation.py), Where Can We Improve, Schedule of Quarterly Releases, the Quarterly Review (one bond's
report, ui/pitch_update.py) and New 8-Ks (ui/eightk.py). The math is in engine/portfolio.py and engine/portfolio_perf.py.

Run by app.py in its own namespace, in order (see ui/__init__.py). This file only defines things: nothing is drawn
until show_portfolio_function() is called. The table helpers (table, R, C) from display.py exist by then."""
from __future__ import annotations

from engine import bond_math
from engine import earnings_calendar
from engine import finra
from engine import fred
from engine import flags as pf_flags
from engine import portfolio as pf
from engine import portfolio_credit as pf_credit
from engine import portfolio_example as pf_ex
from engine import portfolio_perf as perf
from engine import rate_scenario as pf_rs
from engine import timeframe as pf_tf

POSITION_FUNCTION = "Monitor a Position"
POSITION_CAPTION = "Track the portfolio's returns, spreads and news."
QUARTERLY_TAB = "Quarterly Review"
PORTFOLIO_TABS = ["Manage the Portfolio", "Portfolio Allocation", "Where Can We Improve", "Schedule of Quarterly Releases", QUARTERLY_TAB,
                  "New 8-Ks"]
# Chart colours: a colourblind-safe set, checked for contrast and for telling neighbours apart in both the light and
# the dark theme (each theme gets its own shade of the same eight hues). Used in this order, never cycled; a line
# beyond the eighth isn't drawn in a new colour (the charts here have at most eight).
PF_SERIES = {
    "light": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
    "dark": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
}
PF_DASHED = ("Average of our bonds",)      # lines drawn dashed, so they never depend on colour alone


PF_QUARTER_HELP = ("The earnings call transcript, the investor presentation and the 10-Q (or the 10-K when the quarter "
                   "ends the fiscal year). Used by the Quarterly Review tab's report: the transcript "
                   "goes to the AI, an uploaded 10-Q or 10-K stands in when it isn't pulled from SEC EDGAR, and the "
                   "presentation is read with them.")

PF_EXAMPLE_HELP = ("To try the function. Four real public 144A bonds rated B to BBB in each of Industrials, Energy, "
                   "Healthcare, Consumer and TMT, with their CUSIPs and S&P ratings as publicly shown in late 2026. "
                   "Bought on different dates through 2026. Prices come from FINRA's trades where the app can get "
                   "them; the rest follow made-up example prices. The position sizes ($100,000 each), expected loss, FCCR and "
                   "leverage are made up. Ignored when you upload your own sheet.")
MADE_UP_MARK = "†"
MADE_UP_NOTE = (f"{MADE_UP_MARK} Example price, made up (not a real trade): FINRA had no trades for this bond here. "
                "Only the example portfolio ever gets made-up prices; your own holdings never do.")

PF_CREDIT_COLUMNS = ("Add them to the holdings sheet as **Expected loss (% of par)** (1.2, 1.2% or 120 bp; a "
                     "decimal like 0.012 only if the header says decimal or the Excel cell is a percent), **FCCR (x)** "
                     "and **Leverage (x)** (2.8 or 2.8x, as the team defines them).")
PF_SHEET_HELP = ("One row per bond.\n\n**Needed:** Company, CUSIP, Coupon, Maturity, Par held, Purchase price, Purchase date, Price now.\n\n"
                 "**Past prices:** one column per date, headed with the date (e.g. 2026-11-30).\n\n**Good to have:** Ticker, Bond, Rating, Industry, "
                 "Analyst, Call schedule, Confirmed earnings date, Expected loss, FCCR, Leverage.\n\n**Bonds already sold:** their own row, with "
                 "Sale date and Sale price.")
PF_NOT_GIVEN = "Not given"
PF_CREDIT_TOGGLE = "Show expected loss, FCCR and leverage ▸"
PF_CREDIT_TOGGLE_HELP = "Adds three columns to the right of the table, from the holdings sheet or each company's model or deck."
PF_CALLS_LABEL = "Calls: the call schedule for each bond"
PF_RATES_LABEL = "Rate Scenario Test: what a move in rates or spreads does to each bond"

ETF_NOTE = ("A stand-in: a fund that holds a sample of the index, so its line follows the index closely but not "
            "exactly, after the fund's fee. The index itself isn't free to use.")

NO_PRICE = "has no price now: valued at its purchase price."     # engine/portfolio.summary's flag ending

KEY_NOTES = {
    "FRED_API_KEY": "free at fred.stlouisfed.org (My Account, API Keys): spreads by rating, benchmarks, industry "
                    "activity",
    "ALPHAVANTAGE_API_KEY": "free at alphavantage.co (Get your free API key): the industry stock funds",
    "FINRA_CLIENT_ID / FINRA_CLIENT_SECRET": "free at developer.finra.org (a Public credential): bond trade prices",
}


# ----------------------------------------------------------------------------------------------- inputs
def pf_holdings() -> list:
    """The holdings sheet upload (kept in the session): [Position]. Drawn in the left column."""
    up = st.file_uploader("Upload the holdings sheet (.csv or .xlsx)", type=["csv", "xlsx"], key="pf_sheet", on_change=tr_unpick,
                          help=PF_SHEET_HELP)
    st.download_button("Download the template", pf.template_csv(), file_name="credit_holdings_template.csv",
                       mime="text/csv", key="pf_template", width="stretch")
    st.download_button("Download the example sheet", pf.example_sheet(), file_name="credit_example_holdings.csv",
                       mime="text/csv", key="pf_example_dl", width="stretch")
    given = up is not None or bool(ss.get("pf_sheet_given"))
    st.checkbox("Use the example high yield portfolio (20 public 144A bonds)", key="pf_example", disabled=given, on_change=tr_unpick,
                help=PF_EXAMPLE_HELP)
    ss["pf_using_example"] = False
    ss["tr_saved"] = []
    loaded = tr_load()

    def read(data: bytes, name: str) -> None:
        ss["pf_positions"], problems = pf.read_sheet(data, name)
        ss["pf_points"], more = pf.sheet_prices(data, name)
        ss["pf_problems"] = problems + more

    if loaded is not None:                               # a saved portfolio picked on the left
        ss["pf_positions"], ss["pf_points"], ss["pf_problems"] = loaded.positions, loaded.points, []
        ss["pf_sheet_seen"], ss["pf_using_example"], ss["tr_saved"] = ("saved",), loaded.example, loaded.trades
    elif up is not None:
        data = up.getvalue()
        seen = (up.name, docs_engine.fingerprint(data))    # its contents: an edited sheet can keep its name and size
        if ss.get("pf_sheet_seen") != seen:
            ss["pf_sheet_seen"] = seen
            read(data, up.name)
        ss["pf_base_id"] = ("sheet", seen)
    elif ss.get("pf_sheet_given"):                       # tests: (bytes, name)
        read(*ss["pf_sheet_given"])
        ss["pf_base_id"] = ("sheet", docs_engine.fingerprint(ss["pf_sheet_given"][0]))
    elif ss.get("pf_example"):
        read(pf.example_sheet(), pf.EXAMPLE_SHEET.name)
        ss["pf_sheet_seen"] = None
        ss["pf_using_example"], ss["pf_base_id"] = True, ("example",)
    elif ss.get("pf_sheet_seen") in (None, ("saved",)):  # the example was ticked off, or no saved portfolio any more: clear its bonds
        ss["pf_base_id"] = ss["pf_sheet_seen"] = None
        ss["pf_positions"], ss["pf_problems"], ss["pf_points"] = [], [], []
    for p in ss.get("pf_problems") or []:
        st.caption(md(f"⚠ {p}"))
    return ss.get("pf_positions") or []


def pf_price_points(positions: list) -> list:
    """The holdings sheet's prices with dates (its Price now is today's) and, when FINRA keys are set, FINRA trades."""
    pts, today = list(ss.get("pf_points") or []), dt.date.today().isoformat()
    newest = {}
    for pt in pts:
        newest[pt.cusip[:8]] = max(pt.day, newest.get(pt.cusip[:8], ""))
    pts += [bond_math.PricePoint(today, p.price, p.cusip, None, pf.SHEET) for p in positions
            if p.price is not None and not p.sold_date and newest.get(p.cusip[:8], today) < today]
    if finra.enabled() and positions and not ss.get("pf_using_example"):     # the example asks FINRA by itself
        if st.button("Get a year of trades from FINRA for every CUSIP", key="pf_finra"):
            got, notes = [], []
            with st.spinner("Asking FINRA for each bond's trades..."):
                for p in positions:
                    if p.cusip:
                        rows, msg = finra.fetch_trades(p.cusip, days=365)
                        got += [replace(r, cusip=r.cusip or p.cusip) for r in rows]
                        if msg:
                            notes.append(f"{p.company}: {msg}")
            ss["pf_finra_points"] = got
            for n in notes[:5]:
                st.caption(md(n))
        pts = pts + list(ss.get("pf_finra_points") or [])
    return pts


@st.cache_data(show_spinner=False, max_entries=64)
def pf_credit_read(data: bytes, name: str):
    """One model or deck's credit figures (engine/portfolio_credit.read_file), read once per file."""
    return pf_credit.read_file(data, name)


def pf_credit_fill(positions: list) -> list:
    """Each holding's expected loss, FCCR and leverage: the sheet's, then the pitch deck's and report's
    (Quarterly Review tab, which also shows the notes)."""
    ss["pf_credit_notes"] = []
    if ss.get("pf_using_example"):
        positions = pf_credit.mark_example(positions)
    files = [u for u in (ss.get("pu_deck"), ss.get("pu_report")) if u is not None]
    files += list(ss.get("pf_credit_given") or [])                 # tests: [(bytes, name)]
    if not files or not positions:
        return positions
    reads = []
    for f in files:
        data, name = (f if isinstance(f, tuple) else (f.getvalue(), f.name))
        reads.append(pf_credit_read(data, name))
    positions, ss["pf_credit_notes"] = pf_credit.fill(positions, reads)
    return positions


@st.cache_data(ttl=12 * 3600, show_spinner=False, max_entries=8)
def pf_example_finra(cusips: tuple, today: str) -> dict:
    """{CUSIP: [PricePoint]} of the example's bonds from FINRA (a year and a bit of trades), asked once a day."""
    out = {}
    for c in cusips:
        rows, _ = finra.fetch_trades(c, days=400, today=dt.date.fromisoformat(today))
        if rows:
            out[c] = [replace(r, cusip=r.cusip or c) for r in rows]
    return out


def pf_example_prices(positions: list, points: list) -> tuple:
    """The example portfolio only: (positions, points, {CUSIP: source}). Real prices first (the sheet's, then
    FINRA's trades, asked automatically when the FINRA keys are set); a bond with neither follows its made-up
    example path, marked as made up."""
    real = {}
    for pt in points:
        if pt.cusip:
            real.setdefault(pt.cusip.upper()[:8], []).append(pt)
    if finra.enabled():
        with st.spinner("Asking FINRA for the example bonds' trades..."):
            got = pf_example_finra(tuple(p.cusip for p in positions if p.cusip), dt.date.today().isoformat())
        for c, rows in got.items():
            real.setdefault(c.upper()[:8], rows)
    e = pf_ex.build(positions, real)
    n_real, n_made = len(e.real), len(e.made_up)
    ss["pf_example_note"] = (f"Example: real bonds, made-up position sizes and credit figures. Prices: **{n_real}** bond{'s' if n_real != 1 else ''} from real "
                             f"trades (FINRA), **{n_made}** on a made-up example path ({MADE_UP_MARK}).")
    other = [pt for pt in points if not pt.cusip or pt.cusip.upper()[:8] not in e.sources]
    return e.positions, other + e.points, e.sources


def pf_latest(points: list) -> dict:
    """{first 8 characters of the CUSIP: latest price}."""
    by = {}
    for pt in sorted(points, key=lambda x: x.day):
        if pt.cusip:
            by[pt.cusip.upper()[:8]] = pt.price
    return by


def pf_fred(ids) -> dict:
    """FRED series (the saved copy when FRED can't be reached or no key is set)."""
    try:
        return fred_series(tuple(ids), dt.date.today().isoformat())
    except Exception:                                    # noqa: BLE001
        return {}


def pf_key_note(name: str) -> None:
    st.caption(md(f"Add **{name}** to the app's secrets to switch this on: {KEY_NOTES.get(name, '')}."))


def pf_pitch_uploads() -> list:
    """Your Pitch, in the Quarterly Review tab: the team's pitch deck (.pptx) and pitch report (.pdf), read. A saved company's pitch fills in
    when nothing is uploaded."""
    deck_up = st.file_uploader("Upload your pitch deck (.pptx)", type=["pptx"], key="pu_deck")
    rep_up = st.file_uploader("Upload your pitch report (.pdf)", type=["pdf"], key="pu_report")
    if deck_up is None and saved("pitch_deck"):
        deck_up = saved("pitch_deck")[0]
        using_saved([deck_up])
    if rep_up is None and saved("pitch_report"):
        rep_up = saved("pitch_report")[0]
        using_saved([rep_up])
    out = []
    for up, read in ((deck_up, lambda u: pu_read_deck(u.getvalue(), u.name)),
                     (rep_up, lambda u: pu_read_pdf(u.getvalue(), u.name, "pitch_report"))):
        if up is None:
            continue
        try:
            d = read(up)
        except docs_engine.DocumentError as e:
            st.error(md(str(e)))
            continue
        out.append(d)
        st.caption(md(f"✓ {d.name} ({d.page_count} {'slides' if d.doc_type == 'pitch_deck' else 'pages'})"))
        if d.empty_pages and len(d.empty_pages) == d.page_count:
            st.warning("No text could be read from it (a scanned file or slides saved as pictures): the AI will not "
                       "see it.")
    return out


PF_FILING_TYPES = ("10q", "10k")


def pf_sort_quarter(docs: list) -> dict:
    """The new quarter's documents sorted for the quarterly report: {"filings": 10-Qs and 10-Ks, newest first,
    "transcript": the earnings call or None, "extra": the rest (presentation, earnings release), "docs": all}."""
    filings = sorted([d for d in docs if d.doc_type in PF_FILING_TYPES], key=lambda d: d.date or "", reverse=True)
    rest = [d for d in docs if d.doc_type not in PF_FILING_TYPES]

    def call_like(d) -> bool:
        head = " ".join(p.text for p in d.pages[:2])[:6000].lower()
        return "transcript" in d.name.lower() or "operator" in head or "conference call" in head
    calls = [d for d in rest if d.doc_type == "earnings" and d.reader == docs_engine.PASTED] or \
        [d for d in rest if d.doc_type in ("earnings", "other") and call_like(d)]
    transcript = calls[0] if calls else None
    return {"filings": filings, "transcript": transcript, "extra": [d for d in rest if d is not transcript],
            "docs": list(docs)}


def pf_quarter_uploads() -> dict:
    """The new quarter's documents, in the Quarterly Review tab: pulled from SEC EDGAR (the other functions' box and pull), and the transcript, presentation
    and 10-Q/10-K uploaded or pasted (their guidance box, saved as the same kind). "sec": what was pulled."""
    pulled = edgar_box("pf", st, look_back=False, title="Pull the new quarter from SEC EDGAR")
    ups = st.file_uploader("Or upload the earnings call transcript, investor presentation and 10-Q or 10-K (.pdf)",
                           type=["pdf"], accept_multiple_files=True, key="pf_guides", help=PF_QUARTER_HELP)
    if not ups:
        ups = saved("guidance")
        using_saved(ups)
    docs = []
    for u in ups or []:
        try:
            docs.append(read_any(u))
        except docs_engine.DocumentError as e:
            st.error(md(f"{u.name}: {e}"))
    docs += paste_box("pf", st)
    got = pf_sort_quarter(docs)
    names = {"10q": "10-Q", "10k": "10-K", "earnings": "earnings", "presentation": "presentation"}
    for d in docs:
        what = "transcript" if d is got["transcript"] else names.get(d.doc_type, "other")
        st.caption(md(f"✓ {d.name} ({what}, {d.page_count} pages)"))
    got["sec"] = pulled if pulled.get("cik") else {}
    return got


def pf_sidebar() -> tuple:
    """The left column: the holdings, then what was saved. Returns (positions, price points), after the changes made in the app (ui/trades.py)."""
    prepare_saved()
    with st.sidebar:
        st.header("Your Holdings")
        positions = pf_holdings()
        points = pf_price_points(positions)
        ss["pf_sources"], raw = {}, positions
        if ss.get("pf_using_example") and positions:
            positions, points, ss["pf_sources"] = pf_example_prices(positions, points)
        example = bool(ss.get("pf_using_example"))
        ss["pf_base"] = {"positions": raw, "points": list(ss.get("pf_points") or []) if example else points, "example": example} if raw else None
        gone = [p for p in positions if p.sold_date]
        positions = pf_credit_fill([p for p in positions if not p.sold_date]) + gone
        if raw and not example:
            ss["pf_base"]["positions"] = positions               # with the figures read from the models and decks
        positions, points = tr_apply(positions, points)
        tr_saved_box()
        saved_companies_box()
    return positions, points


# ----------------------------------------------------------------------------------------------- charts
# What each chart shows and how to read it: (a short caption, the longer explanation in "What this chart shows")
CHART_HELP = {
    "returns": (
        "What $100 in the portfolio grew to, beside the same $100 in the benchmark and in Treasury bills.",
        "**What it shows:** the time-weighted return, the standard way to measure a fund. Each day's return is the change "
        "in the bonds held that day (price plus accrued interest plus coupons received), and the days are chained. A bond counts "
        "from the day it was bought to the day it was sold, so a time frame only includes what was held during it.\n\n"
        "**How to read it:** 104 means the portfolio grew 4%, coupons included. Buying a new bond does not move the "
        "line.\n\n**Treasury bills:** the risk-free return: 3-month bills (FRED's DGS3MO yield), bought again as they "
        "mature. The gap above that line is what the fund earned for taking credit risk.\n\n"
        "**The benchmark:** an ICE BofA total return index from FRED (for example US High Yield; FRED shows about "
        "the last 3 years), or a fund that stands in for an index that isn't free: BKLN for leveraged loans (it "
        "follows the Morningstar LSTA US Leveraged Loan 100) and HYG for high yield bonds with a longer history. "
        "The funds' lines include their monthly payouts. Every line starts at 100 on the first day of the time "
        "frame that all of them cover. If the portfolio's line sits above the benchmark, the fund's picks beat "
        "simply owning the market; below it, the market did better.\n\n"
        "**The time frame:** pick 3M to 5Y, YTD, Max or your own dates. The lines restart at 100 on the first day "
        "shown, so the chart compares returns over just that stretch."),
    "by_industry": (
        "The same return, split by industry: each line is only our bonds in that industry, in %.",
        "**What it shows:** for each industry the fund holds, the cumulative total return (price, accrued interest "
        "and coupons) of our bonds in it, in %, restarted at 0% on the first day of the time frame.\n\n"
        "**How to read it:** 0% is break-even. A line below 0 means that industry's bonds lost money over the "
        "time frame, even after coupons. A line that rises steadily at about the coupon rate means the prices held and "
        "the fund is earning its carry. Compare the lines to see which sector is dragging the portfolio."),
    "stock": ("The industry's stock market fund (a sector ETF), weekly, started at 100. It shows how equity "
              "investors see the industry, which often moves before its bonds do.", ""),
    "activity": ("A FRED series of the industry's real activity (output, sales or volumes). Rising means business "
                 "is growing, which supports the companies' earnings and their bonds.", ""),
    "bonds": (
        "Our own bonds in this industry: each line is the bond's price change in % since its first price in the "
        "time frame, with the average of our bonds (dashed) when there are two or more.",
        "**What it shows:** the bond market's view of the industry, built from the bonds the fund holds in it. Each "
        "line is one bond's clean price, as a % change from its first price in the window (from your holdings sheet, "
        "FINRA's trades or, for the example portfolio only, made-up example prices).\n\n"
        "**How to read it:** a line falling below 0 means buyers now pay less for that bond: its yield has risen, "
        "because rates rose, spreads widened or the market worries about the company. When one bond falls and "
        "the others hold, the problem is that company; when they all fall together, it's the industry or the "
        "market.\n\n"
        "**Why not a wider index:** there's no free, public bond index for each high yield industry. FINRA's free "
        "data covers single bonds' trades (by CUSIP) and market-wide statistics, not industries, so this view uses "
        "the bonds you hold. Add more of the industry's bonds to the holdings sheet to widen it."),
    "spreads": (
        "The extra yield the market asks over Treasuries for bonds of this rating, in basis points (100 bp = 1%). "
        "Wider spreads mean lower bond prices.",
        "**What it shows:** the ICE BofA option-adjusted spread for the rating tranche, daily, from FRED.\n\n"
        "**How to read it:** when the line rises (spreads widen), investors want more pay for the risk and bond "
        "prices fall; when it falls (spreads tighten), prices rise. The caption says how today's level compares "
        "with every reading in the window: near the lows, bonds are expensive and have little room to gain; near "
        "the highs, they're cheap but the market is nervous."),
    "industry_mix": ("Each industry's share of the portfolio's market value. One bar far longer than the rest means "
                     "one sector's bad year hits the whole fund.", ""),
    "rating_mix": ("Each rating bucket's share of the market value. More B and below means more yield but more "
                   "default risk.", ""),
    "ladder": ("How much of the value matures in each year. A tall bar is a year when the fund must reinvest a "
               "lot at once, at whatever yields are then.", ""),
}


def pf_explain(key: str) -> None:
    """The chart's caption, and its longer explanation in a closed dropdown when it has one."""
    short, long = CHART_HELP[key]
    st.caption(md(short))
    if long:
        with st.expander("What this chart shows"):
            st.markdown(md(long))

def pf_palette() -> list:
    """The chart colours for the mode the viewer has on (the dark mode switch at the top)."""
    return PF_SERIES["dark" if is_dark() else "light"]


def pf_timeframe(key: str, default: str = pf_tf.MAX) -> tuple:
    """The time frame picker above a chart: (choice, start or None, end). Custom shows two date boxes."""
    choice = st.radio("Time frame", pf_tf.OPTIONS, index=pf_tf.OPTIONS.index(default), horizontal=True,
                      key=f"{key}_tf", help="Pick how far back the chart goes, or Custom to type your own dates.")
    custom = None
    if choice == pf_tf.CUSTOM:
        today = dt.date.today()
        c1, c2 = st.columns(2)
        a = c1.date_input("From", value=today - dt.timedelta(days=365), max_value=today, key=f"{key}_from")
        b = c2.date_input("To", value=today, max_value=today, key=f"{key}_to")
        custom = (a, b)
    start, end = pf_tf.bounds(choice, custom=custom)
    return choice, start, end


def pf_line(lines: dict, y_title: str, fmt: str = ".1f", height: int = 260, bold: str = "") -> None:
    """Lines over time: {name: [(date, value)]}. bold: one series drawn thicker (the portfolio); the series in
    PF_DASHED are dashed."""
    rows = [{"Date": d, "Series": name, "Value": v} for name, pts in lines.items() for d, v in pts if v is not None]
    if not rows:
        return
    df = pd.DataFrame(rows)
    names = list(lines)[:len(PF_SERIES["light"])]
    df = df[df["Series"].isin(names)]
    ch = alt.Chart(df).mark_line(interpolate="linear").encode(
        x=alt.X("Date:T", title=None),
        y=alt.Y("Value:Q", title=y_title, scale=alt.Scale(zero=False)),
        color=alt.Color("Series:N", scale=alt.Scale(domain=names, range=pf_palette()[:len(names)]),
                        legend=alt.Legend(orient="top", title=None, labelLimit=320)),
        strokeDash=alt.StrokeDash("Series:N", scale=alt.Scale(
            domain=names, range=[[6, 4] if n in PF_DASHED else [1, 0] for n in names]), legend=None),
        strokeWidth=alt.StrokeWidth("Series:N", scale=alt.Scale(
            domain=names, range=[3.5 if n == bold else 2 for n in names]), legend=None),
        tooltip=["Series", alt.Tooltip("Date:T"), alt.Tooltip("Value:Q", format=fmt)])
    cw_chart(ch.properties(height=height), width="stretch")


def pf_bars(values: dict, title: str, fmt: str = ".0%", height: int = 200) -> None:
    if not values:
        return
    df = pd.DataFrame([{"Name": str(k), "Value": v} for k, v in values.items()])
    ch = alt.Chart(df).mark_bar(color=pf_palette()[0], cornerRadiusEnd=3).encode(
        x=alt.X("Value:Q", title=None, axis=alt.Axis(format=fmt)), y=alt.Y("Name:N", sort="-x", title=None),
        tooltip=["Name", alt.Tooltip("Value:Q", format=fmt)])
    st.markdown(f"**{title}**")
    cw_chart(ch.properties(height=max(height, 28 * len(values))), width="stretch")


# ----------------------------------------------------------------------------------------------- Manage the Portfolio
def _pct(v, signed: bool = True) -> str:
    return "n.a." if v is None else (f"{v:+.1f}%" if signed else f"{v:.2f}%")


def _money(v) -> str:
    return "n.a." if v is None else f"${v:,.0f}" if v >= 0 else f"-${-v:,.0f}"


def _annual_cell(b) -> dict:
    """A bond's total return annualized, flagged when held under SHORT_DAYS and blank under MIN_DAYS."""
    if b.total_return is None:
        return C("n.a.")
    if b.yearly is None:
        return C("n.a.", hover=f"Held {b.days or 0} days: under {perf.MIN_DAYS}, too short to annualize")
    short = (b.days or 0) < perf.SHORT_DAYS
    return C(_pct(b.yearly) + (" ‡" if short else ""), "green" if b.yearly > 0 else "red" if b.yearly < 0 else "",
             hover=f"Over {b.days} days, compounded to a year: (1 + {b.total_return:.2f}%) ^ (365 / {b.days}) - 1"
                   + (". Short holding: this can exaggerate" if short else ""))


def pf_calls(valued: list) -> None:
    """Calls: for each bond, callable now (since when, at what price) or its first call date and price."""
    today = dt.date.today()
    rows, missing = [], 0
    for v in valued:
        p = v.p
        cs = pf.call_status(p, today)
        if not cs.given:
            missing += 1
            rows.append(R(p.company, [C(p.bond or "n.a."), C("Not given", "n.a."), C("n.a."), C("n.a."), C("n.a."),
                                      C(cs.text)]))
            continue
        price = v.price
        above = price is not None and cs.price is not None and price >= cs.price
        if cs.callable_now:
            status = C("Callable now", "yellow" if above else "")
            when = C(cs.since.isoformat(), under="callable since")
            px = C(f"{cs.price:.3f}", under="today") if cs.price is not None else C("Not given")
            nxt = C(f"{cs.next_date.isoformat()} at {cs.next_price:.3f}" if cs.next_date else "No further step")
        else:
            status = C("Not yet", "")
            when = C(cs.next_date.isoformat(), under="first call")
            px = C(f"{cs.price:.3f}", under="at first call") if cs.price is not None else C("Not given")
            nxt = C("n.a.")
        note = ("Trading at or above the call price: likely to be called" if above and cs.callable_now else
                "Trading above its first call price" if above else "")
        rows.append(R(p.company, [C(p.bond or "n.a."), status, when, px, nxt, C(note or cs.text)]))
    table(["Bond", "Callable now?", "Since / first call", "Call price", "Next price step", "What it means"], rows,
          first="Company", col_cls=["left wrap", "", "", "", "", "left wrap"], slide=False)
    if missing:
        st.caption(md(f"{missing} bond{'s have' if missing != 1 else ' has'} no call schedule in the sheet, so "
                      "nothing is guessed. Add each from its indenture, like `2028-06-01 103.563%; 2029-06-01 "
                      "101.781%; 2030-06-01 100%`."))


def pf_bond_table(valued: list, perfs: list) -> None:
    """The main table: each bond, its CUSIP, coupon, yield, prices and the change since purchase. A toggle above it
    extends it to the right with each bond's expected loss, FCCR and leverage (read, never calculated)."""
    more = st.toggle(PF_CREDIT_TOGGLE, key="pf_credit_cols", value=False, help=PF_CREDIT_TOGGLE_HELP)
    rows = []
    for v, b in zip(valued, perfs):
        p = v.p
        chg = b.price_change
        tr = b.total_return
        price_txt = "n.a." if v.price is None else f"{v.price:.2f}" + (
            " *" if v.price_source.startswith("purchase") else f" {MADE_UP_MARK}" if v.price_source == pf_ex.MADE_UP
            else "")
        rows.append(R(p.company, [
            C(p.cusip or "n.a."), C(p.bond or "n.a."), C(f"{p.coupon:.3f}%" if p.coupon is not None else "n.a."),
            C(_pct(v.ytw, False), hover=f"Yield to worst ({v.worst})" if v.worst else ""),
            C(f"{p.purchase_price:.2f}" if p.purchase_price is not None else "n.a.",
              under=p.purchase_date.isoformat() if p.purchase_date else ""),
            C(price_txt, hover=f"Source: {v.price_source}" if v.price_source else ""),
            C(_pct(chg), "green" if (chg or 0) > 0 else "red" if (chg or 0) < 0 else ""),
            C(_pct(tr), "green" if (tr or 0) > 0 else "red" if (tr or 0) < 0 else "",
              hover="Price change plus the coupons received and the change in accrued interest"),
            _annual_cell(b),
            C(_money(v.market_value)), C(f"{v.weight:.1%}" if v.weight is not None else "n.a."),
            C(p.rating or "n.a."), C(p.industry or "n.a.")]
            + ([_credit_cell(p, f) for f in pf_credit.FIELDS] if more else [])))
    cols = ["CUSIP", "Bond", "Coupon", "Yield", "Purchase price", "Price now", "Price change", "Total return",
            "Annualized", "Market value", "Weight", "Rating", "Industry"]
    col_cls = ["", "left wrap", "", "", "", "", "", "", "", "", "", "", "left"]
    tips = [""] * len(cols)
    if more:
        cols += ["Expected loss", "FCCR", "Leverage"]
        col_cls += ["", "", ""]
        tips += ["Expected loss in % of par, as the team estimated it (chance of default × loss if it defaults).",
                 "Fixed charge coverage: (EBITDA - capex) / fixed charges, as the team defines it.",
                 "Debt / EBITDA (a pitch deck's figure is net debt / EBITDA)."]
    table(cols, rows, first="Company", col_cls=col_cls, col_tips=tips, slide=False)
    if any(v.price_source.startswith("purchase") for v in valued):
        st.caption("* No price in the sheet: shown at the purchase price, so its change reads 0.")
    early = [v.p.label for v in valued if v.worst.startswith(bond_math.CALL_TODAY)]
    if early:
        st.caption(md(f"**Priced to a call today:** {', '.join(early)}. The price is above what the company could pay "
                      f"to call the bond now, so the yield (often negative) assumes it does, paid "
                      f"{bond_math.NOTICE_DAYS} days out. It also pulls down the average yield and duration."))
    unpriced = pf.calls_unpriced(valued)
    if unpriced:
        st.caption(md(f"**Yield to maturity only:** {', '.join(unpriced)}. The sheet gives the first call date but "
                      "not the call prices, and the bond trades above par, so its yield to worst may be lower than "
                      "shown. Add the prices from the indenture to the *Call schedule* column."))
    st.caption(md(f"**Annualized:** {perf.ANNUALIZE_NOTE} ‡ marks bonds held under {perf.SHORT_DAYS} days."))
    if ss.get("pf_using_example") and ss.get("pf_example_note"):         # said by the table, not in the left column
        st.caption(md(ss["pf_example_note"]))
    if any(v.price_source == pf_ex.MADE_UP for v in valued):
        st.caption(md(MADE_UP_NOTE))
    if more:
        st.caption(md(f"FCCR is shaded under {pf_flags.FCCR_BANDS['base'][1]:.2f}x and red under CREDIT's "
                      f"{pf_flags.FCCR_BANDS['base'][0]:.2f}x floor."))
        if any(f.made_up for v in valued for f in v.p.credit.values()):
            st.caption(md(f"{MADE_UP_MARK} Example figure, made up for the example portfolio: not the company's real "
                          "number. Your own holdings never get made-up figures."))
        if any(len(v.p.credit) < len(pf_credit.FIELDS) for v in valued):
            st.caption(md(f"**{PF_NOT_GIVEN}:** the sheet and the files leave it empty. {PF_CREDIT_COLUMNS}"))


def _credit_cell(p, fld: str) -> dict:
    """One credit figure: the value († when made up), coloured for FCCR, with where it came from on hover."""
    f = p.credit.get(fld)
    if f is None:
        return C(PF_NOT_GIVEN, "n.a.")
    text = f"{f.value:.2f}%" if fld == "expected_loss" else f"{f.value:.2f}x"
    if f.made_up:
        text += f" {MADE_UP_MARK}"
    colour = ""
    if fld == "fccr":
        red, yellow = pf_flags.FCCR_BANDS["base"]
        colour = "red" if f.value < red else "yellow" if f.value < yellow else ""
    return C(text, colour, hover=f"Source: {f.source}")


def pf_headline(s, perfs: list, div, valued: list = ()) -> None:
    total, yearly = perf.portfolio_total(perfs)
    life = pf.life_ytw(list(valued)) if valued else None
    c = st.columns(5)
    c[0].metric("Market value", _money(s.market_value), help="Clean price plus accrued interest, times par held.")
    c[1].metric("Total return since purchase", _pct(total),
                help="The bonds held now, weighted by what each cost: price change, coupons received and accrued interest.")
    c[2].metric("Average yield to worst", _pct(s.ytw, False),
                help="Weighted by market value." + (
                    f" {_pct(life, False)} with each bond priced to a call today counted to its next call or maturity "
                    "instead (a call today's yield holds for a month)." if life is not None else ""))
    if life is not None:
        c[2].caption(md(f"{_pct(life, False)} leaving out calls today"))
    c[3].metric("Average duration", f"{s.duration:.2f}" if s.duration is not None else "n.a.",
                help="How much the value moves, in %, for a 1% move in yields.")
    c[4].metric("Equal-size issuers", f"{div.issuer_effective:.1f}" if div else "n.a.",
                help="Diversification: as spread out as this many issuers of the same size (1 / HHI).")


def pf_benchmark_series(name: str):
    """The chosen benchmark as a series of index values (or fund prices with payouts put back), or None, saying why."""
    if name in perf.BENCHMARKS:
        got = pf_fred([perf.BENCHMARKS[name]]).get(perf.BENCHMARKS[name])
        if got and got.obs:
            return got
        pf_key_note("FRED_API_KEY")
    elif name in perf.ETF_BENCHMARKS:
        closes, msg = perf.etf_benchmark(name)
        if msg or not closes:
            st.caption(md(msg or "No prices for this fund yet."))
        if not closes and "ALPHAVANTAGE" in (msg or ""):
            pf_key_note("ALPHAVANTAGE_API_KEY")
        st.caption(md(ETF_NOTE))
        return fred.Series(name, name, obs=dict(closes)) if closes else None
    return None


def pf_bills():
    """Money kept in 3-month Treasury bills, as an index, or None when FRED has not answered yet."""
    return perf.risk_free_index(pf_fred([perf.RISK_FREE]).get(perf.RISK_FREE))


def _gap(v) -> dict:
    return C("n.a.") if v is None else C(f"{v:+.1f}\u00a0pts", "green" if v > 0 else "red" if v < 0 else "")


def pf_growth_table(growth: list, bench_name: str, bench, bills) -> None:
    """The portfolio's growth over each period beside the benchmark's and Treasury bills' over the same days."""
    rows = []
    for g in growth:
        b, r = perf.index_return(bench, g.start, g.end), perf.index_return(bills, g.start, g.end)
        rows.append(R(g.name, [
            C(_pct(g.ret), "green" if g.ret > 0 else "red" if g.ret < 0 else ""),
            *([C(_pct(b), hover="" if b is not None else "This benchmark's free history starts later than this period"),
               _gap(None if b is None else g.ret - b)] if bench is not None else []),
            *([C(_pct(r)), _gap(None if r is None else g.ret - r)] if bills is not None else []),
            C("n.a." if g.annualized is None else _pct(g.annualized) + (" ‡" if g.short else ""),
              hover=f"(1 + {g.ret:.2f}%) ^ (365 / {g.days}) - 1" if g.annualized is not None else
              f"Under {perf.MIN_DAYS} days: too short to annualize")], formula=f"{g.start} to {g.end}"))
    cols = ["Ours"] + (["Benchmark", "vs. benchmark"] if bench is not None else []) + (
        ["Treasury bills", "vs. bills"] if bills is not None else []) + ["Ours, annualized"]
    table(cols, rows, first="Period", look="fit", slide=False)
    st.caption(md((f"**Benchmark:** {bench_name}. " if bench is not None else "")
                  + ("**Treasury bills:** the risk-free return, 3-month bills bought again as they mature. " if bills is not None
                     else "") + f"{perf.ANNUALIZE_NOTE} ‡ under {perf.SHORT_DAYS} days: read with care."))


def pf_against_rating(valued: list, perfs: list, bills) -> None:
    """Each bond since its purchase, beside the index of its own rating and Treasury bills over the same days."""
    got = pf_fred(list(perf.TRANCHE_RETURN.values()))
    rows = perf.against_rating(valued, perfs, {k: got.get(sid) for k, sid in perf.TRANCHE_RETURN.items()}, bills)
    if not any(x.index_ret is not None or x.bills_ret is not None for x in rows):
        return
    known = [x for x in rows if x.gap is not None]
    with st.expander("Each Bond Against Its Rating"):
        if known:
            st.markdown(md(f"**{sum(x.gap > 0 for x in known)} of {len(known)} bonds beat the index of their own rating** "
                           "since the day we bought them."))
        table(["Ours", "Its rating's index", "vs. index", "Treasury bills", "vs. bills"],
              [R(x.label, [
                  C(_pct(x.ret), "green" if x.ret > 0 else "red" if x.ret < 0 else ""),
                  C(f"{x.index}: {_pct(x.index_ret)}" if x.index_ret is not None else "n.a.",
                    hover="" if x.index_ret is not None else "No index for this rating" if not x.index else
                    "The index's free history starts after we bought this bond"),
                  _gap(x.gap), C(_pct(x.bills_ret)), _gap(x.over_bills)], formula=f"bought {x.start}") for x in rows],
              first="Bond", look="fit", slide=False)
        st.caption("Total returns since purchase, not annualized. Each bond's index is the one for its rating today.")


def pf_overall(since, o) -> None:
    """Since the very first buy: the return and the dollars, on what is held and what was sold."""
    if since is not None:
        st.markdown(md(f"**Overall, since the first buy on {since.start}:** {_pct(since.ret)}, {_money(o.made)} made with coupons"
                       + (f" ({_money(o.held)} on bonds held, {_money(o.sold)} on bonds sold)." if o.sales else ".")))
    if o.sales:
        with st.expander(f"Bonds Sold ({len(o.sales)})"):
            rows = []
            for p, b in zip([p for p in ss.get("pf_sold") or [] if p.sold_date], o.sales):
                rows.append(R(p.label, [
                    C(_money(p.par)), C(f"{p.purchase_price:.2f}" if p.purchase_price is not None else "n.a.", under=str(p.purchase_date or "")),
                    C(f"{p.sold_price:.2f}" if p.sold_price is not None else "n.a.", under=str(p.sold_date)),
                    C(_pct(b.total_return), "green" if (b.total_return or 0) > 0 else "red" if (b.total_return or 0) < 0 else ""),
                    C(_money(b.total_return * b.cost / 100 if b.total_return is not None and b.cost else None))]))
            table(["Face value", "Bought at", "Sold at", "Total return", "Made or lost"], rows, first="Bond", look="fit", slide=False)


def pf_performance(valued: list, perfs: list, positions: list, points: list) -> None:
    best, worst = perf.best_worst(perfs)
    total, yearly = perf.portfolio_total(perfs)
    c1, c2, c3 = st.columns(3)
    if best is not None:
        val = best.total_return if best.total_return is not None else best.price_change
        c1.success(md(f"**Best performing:** {best.label}, {_pct(val)}"))
        val = worst.total_return if worst.total_return is not None else worst.price_change
        (c2.error if (val or 0) < 0 else c2.warning)(md(f"**Worst performing:** {worst.label}, {_pct(val)}"))
    sold = list(ss.get("pf_sold") or [])
    ever = positions + sold
    hist = perf.growth_lines(ever, points)
    growth = perf.periods(hist.get("Portfolio") or [])
    since = next((g for g in growth if g.name == "Since the first purchase"), None)
    if since is not None and since.annualized is not None:
        c3.info(md(f"**Annualized growth:** {_pct(since.annualized)} a year since {since.start} "
                   f"({_pct(since.ret)} over {since.days} days, compounded to a year)"))
    else:
        c3.info(md(f"**Annualized growth:** {_pct(yearly)} a year (each bond's since purchase, weighted by cost)"
                   if yearly is not None else "**Annualized growth:** needs purchase dates and prices."))
    st.markdown("#### Against the Market")
    names = ["None"] + list(perf.BENCHMARKS) + list(perf.ETF_BENCHMARKS)
    bench_name = st.selectbox("Benchmark", names, index=1, key="pf_benchmark",
                              help="ICE BofA total return indexes from FRED (about the last 3 years), or bond funds that "
                                   "stand in for indexes that aren't free (Alpha Vantage, adjusted for their payouts).")
    bench, bills = pf_benchmark_series(bench_name), pf_bills()
    if growth:
        pf_growth_table(growth, bench_name, bench, bills)
    pf_against_rating(valued, perfs, bills)

    st.markdown("#### Portfolio Returns Over Time")
    if not hist.get("Portfolio"):
        st.caption("Add past prices to the holdings sheet (one column per date) to draw the returns over time. Until then, "
                   "the returns above run from each purchase to today.")
    else:
        pf_overall(since, perf.overall(perfs, sold))
        choice, start, end = pf_timeframe("pf_returns")
        first = hist["Portfolio"][0][0]
        full = {"Portfolio": perf.as_return(hist["Portfolio"])}
        for name, series in ((bench_name, bench), (perf.RISK_FREE_NAME, bills)):
            line = perf.rebased(series.obs, first) if series is not None else []
            if line:
                full[name] = line
        lines = {k: pf_tf.reindex(v) for k, v in pf_tf.window(full, start, end).items()}     # all from 100 on the same day
        others = [k for k in lines if k != "Portfolio"]
        if "Portfolio" in lines:
            mine = lines["Portfolio"]
            n, gone = perf.held_during(ever, mine[0][0], mine[-1][0])
            st.caption(md(f"**{_pct(mine[-1][1] - 100)}** from {mine[0][0]} to {mine[-1][0]}, on the {n} bond{'s' if n != 1 else ''} held in that time"
                          + (f" ({gone} sold since)." if gone else ".")))
        if others and "Portfolio" in lines:
            said = [f"{'ahead of' if (gap := mine[-1][1] - lines[k][-1][1]) >= 0 else 'behind'} "
                    f"{'the ' if k == bench_name else ''}{k} by {abs(gap):.1f} points" for k in others]
            st.caption(md(f"The portfolio is {' and '.join(said)}."))
        if lines:
            pf_line(lines, "Value (start = 100)", bold="Portfolio")
        else:
            st.caption("No data in this time frame: pick a longer one.")
        missing = perf.left_out(ever, points)
        if missing:
            st.caption(md(f"Not in the returns over time, for lack of a CUSIP, a price or the purchase: {', '.join(missing)}."))
        have = {pt.cusip.upper()[:8] for pt in points if pt.cusip}
        jump = list(dict.fromkeys(p.label for p in sold if p.sold_price and (p.cusip or "").upper()[:8] not in have))
        if jump:
            st.caption(md(f"No prices between buying and selling, so the price change counts on the day of the sale: {', '.join(jump)}."))
        pf_explain("returns")
        inds = [k for k in hist if k != "Portfolio"]
        if inds:
            st.markdown("#### Returns by Industry (Our Bonds)")
            choice, start, end = pf_timeframe("pf_by_industry")
            full = {k: hist[k] for k in inds}
            lines = {k: pf_tf.rezero(v) for k, v in ((k, pf_tf.window({k: x}, start, end).get(k)) for k, x in full.items()) if v}
            if lines:
                pf_line(lines, "Cumulative return in the time frame (%)")
            else:
                st.caption("No data in this time frame: pick a longer one.")
            pf_explain("by_industry")


def pf_market(positions: list, points: list) -> None:
    """The market's lines, each picked from a dropdown: an industry, a rating tranche's spread, a benchmark."""
    with st.expander("Industry Performance"):
        pf_industry(positions, points)
    with st.expander("Spreads by Rating Tranche"):
        pf_spreads()


def pf_industry(positions: list, points: list) -> None:
    inds = sorted({p.industry for p in positions if p.industry}) or ["Not given"]
    ind = st.selectbox("Industry", inds, key="pf_industry")
    c1, c2 = st.columns(2)
    with c1:
        hit = perf.sector_for(ind)
        if hit:
            closes, msg = perf.sector_prices(hit[0])
            if closes:
                st.markdown(md(f"**Stock market view:** {hit[1]} ({hit[0]}), weekly, start = 100"))
                choice, start, end = pf_timeframe("pf_stock", "5Y")
                full = {hit[0]: perf.rebased(closes, dt.date.fromisoformat(min(closes)))}
                line = pf_tf.reindex(pf_tf.clip(full[hit[0]], start, end))
                if line:
                    pf_line({hit[0]: line}, "Index (start = 100)", height=220)
                else:
                    st.caption("No data in this time frame: pick a longer one.")
                pf_explain("stock")
            else:
                st.caption(md(msg or "No prices yet."))
                if "ALPHAVANTAGE" in (msg or ""):
                    pf_key_note("ALPHAVANTAGE_API_KEY")
        else:
            st.caption("No stock market fund matched to this industry.")
    with c2:
        act = perf.activity_for(ind)
        if act:
            got = pf_fred([act[0]]).get(act[0])
            if got and got.obs:
                st.markdown(md(f"**Business activity:** {act[1]} (FRED {act[0]})"))
                choice, start, end = pf_timeframe("pf_activity", "5Y")
                full = {act[1][:40]: [(dt.date.fromisoformat(k), v) for k, v in sorted(got.obs.items())]}
                lines = pf_tf.clip_lines(full, start, end)
                if lines:
                    pf_line(lines, got.units or "Level", height=220)
                else:
                    st.caption("No data in this time frame: pick a longer one.")
                pf_explain("activity")
            else:
                pf_key_note("FRED_API_KEY")
        else:
            st.caption("No activity series matched to this industry.")
    st.markdown(md(f"**Bond market view:** our bonds in {ind}, % price change"))
    choice, start, end = pf_timeframe("pf_bond_view", "1Y")
    lines = perf.industry_bonds(positions, points, ind, today=end, days=36500, start=start)
    if lines:
        pf_line(lines, "Price change (%)", height=240)
        last = {k: v[-1][1] for k, v in lines.items() if v}
        if "Average of our bonds" in last:
            worst = min((k for k in last if k != "Average of our bonds"), key=last.get)
            st.caption(md(f"Our {ind} bonds moved {last['Average of our bonds']:+.1f}% on average; weakest: {worst} "
                          f"({last[worst]:+.1f}%)."))
        pf_explain("bonds")
    else:
        st.caption("Needs prices with dates for at least one bond in this industry: a column per date in the "
                   "holdings sheet.")


def pf_spreads() -> None:
    tranche = st.selectbox("Tranche", list(perf.TRANCHE_SPREAD), key="pf_tranche",
                           help="ICE BofA option-adjusted spreads from FRED: what the market pays over Treasuries "
                                "for each rating.")
    sid = perf.TRANCHE_SPREAD[tranche]
    got = pf_fred([sid]).get(sid)
    if got and got.obs:
        choice, start, end = pf_timeframe("pf_spreads")
        full = {f"{tranche} spread": [(dt.date.fromisoformat(k), v * 100) for k, v in sorted(got.obs.items())]}
        pts = pf_tf.clip(full[f"{tranche} spread"], start, end)
        if not pts:
            st.caption("No data in this time frame: pick a longer one.")
            return
        last = pts[-1]
        wider = sum(1 for _, v in pts if v > last[1]) / len(pts) * 100
        tighter = sum(1 for _, v in pts if v < last[1]) / len(pts) * 100
        where = f"tighter than {wider:.0f}%" if wider >= tighter else f"wider than {tighter:.0f}%"
        st.caption(md(f"{tranche}: {last[1]:,.0f} bp on {last[0]}, {where} of the readings from "
                      f"{pts[0][0]} to {last[0]}."))
        pf_line({f"{tranche} spread": pts}, "Spread (bp)", fmt=",.0f")
        pf_explain("spreads")
    else:
        pf_key_note("FRED_API_KEY")


def pf_mix(s, div, valued: list = ()) -> None:
    st.markdown("#### Diversification")
    if div:
        st.markdown(md(f"**{div.verdict}** The money is as spread out as **{div.issuer_effective:.1f} equal-size "
                       f"issuers** and **{div.industry_effective:.1f} equal-size industries** (1 / HHI). Largest: "
                       f"{div.largest_issuer[0]} ({div.largest_issuer[1]:.0%}) and {div.largest_industry[0]} "
                       f"({div.largest_industry[1]:.0%})."))
    c1, c2, c3 = st.columns(3)
    with c1:
        pf_bars(s.by_industry, "Allocation by industry")
        pf_explain("industry_mix")
    with c2:
        pf_bars(s.by_rating, "Allocation by rating")
        pf_explain("rating_mix")
    with c3:
        total = sum(s.ladder.values()) or 1
        pf_bars({str(y): v / total for y, v in s.ladder.items()}, "Maturity ladder (share of value)")
        pf_explain("ladder")
    st.caption("These three show the holdings as they are today, so they have no time frame.")
    exact = pf_rs.run(list(valued), 100) if valued else None
    if exact is not None and exact.moves and s.market_value:
        st.caption(md(f"Rate risk: if yields rose 1% across the board, the portfolio would lose about "
                      f"{_money(-exact.change)} ({-exact.change / s.market_value:.1%}), repricing each bond to worst "
                      f"(its duration alone says {_money(-s.shock_up)}). Try other moves in the Rate Scenario Test "
                      "below."))
    elif s.shock_up:
        st.caption(md(f"Rate risk: if yields rose 1% across the board, the portfolio would lose about "
                      f"{_money(-s.shock_up)} ({-s.shock_up / s.market_value:.1%}), from its duration. Try other "
                      "moves in the Rate Scenario Test below."))
    unpriced = [f for f in s.flags if f.endswith(NO_PRICE)]
    for f in s.flags:
        if f not in unpriced or len(unpriced) <= 3:
            st.warning(md(f))
    if len(unpriced) > 3:                                # one line, not a warning per bond
        st.warning(md(f"{len(unpriced)} bonds have no price now, so they are valued at their purchase price. Fill "
                      "in Price now in the holdings sheet."))


RATE_METHOD = (
    "**How it's worked out:** a bond's yield is the Treasury rate plus its spread, so a rate move and a spread move "
    "add up to one move in its yield. Each bond is then repriced exactly at its new yield: to maturity and to each "
    "call date still ahead (from the call schedule in your sheet), each at the yield today's price gives to that "
    "date plus the move. The lowest of those prices counts (the price to worst), the way the market prices a "
    "callable bond. So when yields fall, a bond already priced to an early call gains little, because the issuer "
    "would call it.\n\n"
    "**Duration and convexity:** the table shows each bond's modified duration (the % price change for a 1% move in "
    "yield) and convexity (how much that changes as yields move), to today's worst date. Together they give the "
    "textbook estimate: % change = -duration x move + convexity x move squared / 2. It matches the exact repricing "
    "for small moves and drifts for big ones, and for callable bonds whose worst date changes; the line under the "
    "table compares the two.\n\n"
    "**Limits:** the whole Treasury curve moves by the same amount (no steepening or flattening); every bond's "
    "spread moves by the same amount; nothing changes in a company's own credit; accrued interest stays the same. "
    "High yield bonds usually move less than one for one with Treasuries: in a scare, rates fall while spreads "
    "widen, and in a strong economy rates rise while spreads tighten. Use the spread box to test that (for "
    "example rates -50 bp with spreads +150 bp). Prices come from the sheet or FINRA, or the "
    "purchase price where there's no price now.")


def pf_rates(valued: list) -> None:
    """The rate scenario test: pick a move in rates (and spreads), see each bond's and the portfolio's change, with
    the market's odds of the next Fed move one click away."""
    c1, c2 = st.columns([3, 2])
    with c1:
        options = [f"{p:+d} bp" for p in pf_rs.PRESETS] + ["Custom"]
        pick = st.radio("Rate change", options, index=options.index("+50 bp"), horizontal=True, key="pf_rate_pick",
                        help="A move in Treasury yields, in basis points (100 bp = 1%). Applied to every bond.")
        if pick == "Custom":
            rate = st.number_input("Custom rate change (bp)", min_value=-500, max_value=500, value=75, step=5,
                                   key="pf_rate_custom")
        else:
            rate = int(pick.split()[0])
        spread = st.number_input("High yield spread change (bp, optional)", min_value=-500, max_value=1500, value=0,
                                 step=25, key="pf_spread_shock",
                                 help="Leave at 0 to move rates only. Positive = spreads widen (bond prices fall).")
    with c2:
        st.markdown("**Will the Fed move at its next meeting?**")
        st.link_button("CME FedWatch: odds of a rate change (outside site)", pf_rs.FEDWATCH_URL)
        st.caption(f"[Meeting dates]({pf_rs.FOMC_CALENDAR_URL}) (Federal Reserve)")
    sc = pf_rs.run(valued, rate, spread)
    if not sc.moves:
        st.info("No bond has a price, coupon, maturity and par held, so nothing can be repriced yet.")
        return
    words = pf_rs.shift_words(rate, spread)
    m = st.columns(3)
    m[0].metric("Portfolio value now", _money(sc.value_now))
    m[1].metric(f"Change if {words}", _money(sc.change), delta=f"{sc.change_pct:+.2f}%")
    m[2].metric("Value after", _money(sc.value_after))
    rows = []
    for mv in sorted(sc.moves, key=lambda x: x.change):
        tone = "green" if mv.change > 0.5 else "red" if mv.change < -0.5 else ""
        rows.append(R(mv.label, [
            C(f"{mv.price:.2f}"), C(f"{mv.new_price:.2f}"),
            C(f"{mv.change_pct:+.2f}%", tone), C(_money(mv.change), tone),
            C(f"{mv.duration:.2f}"), C(f"{mv.convexity:.1f}"),
            C(mv.worst_after.split(" at ")[0], hover=f"Now priced to {mv.worst_now}; after the move, to "
                                                     f"{mv.worst_after}" + (f". {mv.note}" if mv.note else ""))]))
    table(["Price now", "Price after", "Change (%)", "Change ($)", "Duration", "Convexity", "Priced to"], rows,
          first="Bond", col_cls=["", "", "", "", "", "", "left"], slide=False)
    lad = pf_rs.ladder(valued, spread_bp=spread)
    table([f"{k:+d} bp" for k in lad], [R("Portfolio change", [
        C(_money(v), "green" if v > 0.5 else "red" if v < -0.5 else "") for v in lad.values()])],
          first="Rate change" + (f" (spreads {spread:+d} bp)" if spread else ""), slide=False)
    for x in sc.left_out:
        st.caption(md(f"Left out: {x}."))
    if any(mv.note for mv in sc.moves):
        st.caption("Bonds with no price now are repriced from their purchase price.")
    with st.expander("How this is worked out, and its limits"):
        st.markdown(md(RATE_METHOD))


def pf_what_if(positions: list, prices: dict) -> None:
    with st.expander("Try a trade on paper: what would it do to the whole portfolio?"):
        labels = {i: p.label for i, p in enumerate(positions)}
        c1, c2 = st.columns(2)
        sell_i = c1.selectbox("Sell from", [None] + list(labels), format_func=lambda i: "Nothing" if i is None else
                              labels[i], key="pf_sell")
        sell_amt = c2.number_input("Face value sold ($)", min_value=0.0, step=25000.0, key="pf_sell_amt")
        st.markdown("**Buy**")
        b = st.columns(4)
        name = b[0].text_input("Company", key="pf_buy_name")
        cpn = b[1].number_input("Coupon (%)", min_value=0.0, max_value=25.0, value=None, step=0.125, key="pf_buy_cpn")
        mat = b[2].date_input("Maturity", value=None, key="pf_buy_mat", min_value=dt.date.today())
        px = b[3].number_input("Price", min_value=1.0, max_value=200.0, value=None, step=0.25, key="pf_buy_px")
        b2 = st.columns(3)
        par = b2[0].number_input("Face value bought ($)", min_value=0.0, step=25000.0, key="pf_buy_par")
        rating = b2[1].text_input("Rating", key="pf_buy_rating", placeholder="e.g. BB")
        ind = b2[2].text_input("Industry", key="pf_buy_ind")
        buy = None
        if name and cpn is not None and mat and px and par:
            buy = pf.Position(name, bond=f"{cpn:.3f}% notes due {mat.year}", coupon=cpn, maturity=mat, par=par,
                              price=px, purchase_price=px, purchase_date=dt.date.today(), rating=rating.upper(),
                              industry=ind)
        elif any((name, cpn is not None, mat, px, par)):
            need = [w for w, has in (("company", name), ("coupon", cpn is not None), ("maturity", mat), ("price", px),
                                     ("face value", par)) if not has]
            st.caption(f"The buy is not counted yet. Still to fill in: {', '.join(need)}.")
        held = positions[sell_i].par if sell_i is not None else None
        if held is not None and sell_amt > held:
            st.warning(md(f"You hold {_money(held)} of {labels[sell_i]}, so no more than that is sold here."))
        sell = {sell_i: sell_amt} if sell_i is not None and sell_amt else {}
        if not sell and buy is None:
            return
        before, after = pf.what_if(positions, sell, buy, prices, other=pa_other())
        db, da = perf.diversification(before), perf.diversification(after)

        def row(label, a, b, fmt):
            return R(label, [C(fmt(a)), C(fmt(b))])
        rows = [row("Market value", before.market_value, after.market_value, _money),
                row("Average yield to worst", before.ytw, after.ytw, lambda x: _pct(x, False)),
                row("Average duration", before.duration, after.duration, lambda x: "n.a." if x is None else f"{x:.2f}"),
                row("Loss if yields rise 1%", -before.shock_up, -after.shock_up, _money),
                row("Equal-size issuers", db.issuer_effective if db else None, da.issuer_effective if da else None,
                    lambda x: "n.a." if x is None else f"{x:.1f}"),
                row("Rated B or lower", sum(w for k, w in before.by_rating.items() if k in ("B", "CCC and below")),
                    sum(w for k, w in after.by_rating.items() if k in ("B", "CCC and below")), lambda x: f"{x:.0%}")]
        table(["Now", "After the trade"], rows, first="", slide=False)
        new_flags = [f for f in after.flags if f not in before.flags]
        for f in new_flags:
            st.warning(md(f"After the trade: {f}"))


def pf_manage(positions: list, points: list) -> None:
    prices = pf_latest(points)
    valued = pf.value(positions, prices, sources=ss.get("pf_sources"))
    tr_bar(valued)
    ss["pf_now_prices"] = {v.p.cusip[:8]: (v.price, v.price_source) for v in valued     # for the Quarterly Review
                           if v.p.cusip and v.price is not None and not v.price_source.startswith("purchase")}
    perfs = perf.performance(valued)
    s = pf.summary(valued, pa_other())
    div = perf.diversification(s)
    pf_headline(s, perfs, div, valued)
    st.markdown("#### Every Bond")
    pf_bond_table(valued, perfs)
    for m in s.missing:
        st.caption(md(f"Left out of the averages: {m}."))
    with st.expander(PF_CALLS_LABEL, expanded=False):
        pf_calls(valued)
    pf_performance(valued, perfs, positions, points)
    pf_mix(s, div, valued)
    with st.expander(PF_RATES_LABEL, expanded=False):
        pf_rates(valued)
    pf_market(positions, points)
    pf_what_if(positions, prices)


# ----------------------------------------------------------------------------------------------- Where Can We Improve
REC_MARK = {"act": ("🔴", "Act on it"), "watch": ("🟠", "Keep an eye on it"), "good": ("🟢", "Working well")}


def pf_gone_wrong(valued: list, perfs: list, tranche: dict, returns: dict) -> list:
    """Bonds That Went Wrong: the losers and the bonds earning less than they were bought to earn, most pressing
    first, each with why and what to do next time."""
    st.markdown("#### Bonds That Went Wrong")
    wrong = perf.gone_wrong(valued, perfs, tranche, returns)
    if not wrong:
        st.success("No bond is losing money or earning clearly less than its purchase yield promised.")
        return []
    rows = []
    for g in wrong:
        rows.append(R(g.company, [
            C(g.kind, "red" if g.kind == "Losing money" else "yellow"),
            C(_pct(g.total_return), "red" if g.total_return < 0 else ""),
            C(_pct(g.expected), hover="What the purchase yield promised over the same time"),
            C(_money(g.made), "red" if (g.made or 0) < 0 else ""),
            C(_money(g.dollars), hover="Dollars behind what the purchase yield promised"),
            C(g.industry)]))
    table(["What went wrong", "Return since purchase", "Expected by now", "Made or lost", "Short of plan",
           "Industry"], rows, first="Bond", col_cls=["left", "", "", "", "", "left"], slide=False)
    for g in wrong:
        icon = REC_MARK["act" if g.level == "act" else "watch"][0]
        peers = f" Bonds rated like it returned {_pct(g.peers)}." if g.peers is not None and "rated" not in g.why \
            else ""
        st.markdown(md(f"{icon} **{g.label}** ({g.kind.lower()}, {_pct(g.total_return)} since purchase): {g.why}"
                       f"{peers}  \n*Next time:* {g.next_time}"))
    return wrong


def pf_improve(positions: list, points: list) -> None:
    prices = pf_latest(points)
    valued = pf.value(positions, prices, sources=ss.get("pf_sources"))
    perfs = perf.performance(valued)
    s = pf.summary(valued, pa_other())
    yields = pf_fred(list(perf.TRANCHE_YIELD.values()) + list(perf.TRANCHE_RETURN.values()))
    tranche = {k: yields.get(sid) for k, sid in perf.TRANCHE_YIELD.items() if yields.get(sid)}
    returns = {k: yields.get(sid) for k, sid in perf.TRANCHE_RETURN.items() if yields.get(sid)}
    if not tranche:
        pf_key_note("FRED_API_KEY")
    if not any(b.total_return is not None for b in perfs):
        st.info("No bond has a price now, so the app can't tell which are losing money. Fill in Price now "
                "in the holdings sheet.")
        wrong = []
    else:
        wrong = pf_gone_wrong(valued, perfs, tranche, returns)
    recs = perf.recommendations(valued, s, perfs, tranche, perf.diversification(s), look_backs=False)
    st.markdown("#### The Rest of the Portfolio")
    if not recs:
        st.success("Nothing else stands out: the portfolio is spread out and inside its mandate.")
    for level in ("act", "watch", "good"):
        group = [r for r in recs if r.level == level]
        if not group:
            continue
        icon, words = REC_MARK[level]
        st.markdown(f"##### {icon} {words}")
        st.markdown("\n".join(f"- **{md(r.area)}:** {md(r.text)}" for r in group))
    les = list(dict.fromkeys([g.next_time for g in wrong] + perf.lessons(recs)))
    if les:
        st.markdown("#### What to Do Next Time")
        st.markdown("\n".join(f"- {md(x)}" for x in les))


# ----------------------------------------------------------------------------------------------- the schedule
SCHEDULE_COLOUR = {"filed": "green", "confirmed": "green", "announced": "Available", "expected": "grey",
                   "estimated": "yellow", "unknown": "n.a."}
SCHEDULE_WORDS = {"filed": "filed", "confirmed": "confirmed (typed in)", "announced": "confirmed by the company (SEC)",
                  "expected": "Alpha Vantage's expected date", "estimated": "estimated", "unknown": "unknown"}


def pf_release(cik: int, company: str, ticker: str, today: str, confirmed: str, expected_rows: tuple = ()) -> tuple:
    """(Release or None, problem, investor relations link) for one company, from SEC EDGAR: its filings, its fiscal
    calendar, any announcement of the earnings date in its recent 8-Ks, and Alpha Vantage's expected date for that
    quarter (expected_rows: its rows of the day's calendar). Kept for the day (a filing read once is saved for
    good), so SEC is asked at most once a day per company."""
    day = dt.date.fromisoformat(today)
    try:
        # six years: enough past year ends to tell how a 52/53-week company's year ends
        since = (day - dt.timedelta(days=6 * 366)).isoformat()
        fs = sec_filings.filings(cik, forms=("10-K", "10-KT", "10-Q", "8-K"), since=since)
        info = pf.company_info(cik)
    except sec_filings.SecError as e:
        return None, str(e), ""
    conf = dt.date.fromisoformat(confirmed) if confirmed else None
    first = pf.next_release(fs, info, company, ticker, day, conf)
    exp = earnings_calendar.expected_for({ticker.upper(): [list(r) for r in expected_rows]}, ticker,
                                         first.period_end)
    ann = None
    if first.period_end and first.earnings.status not in ("filed", "confirmed"):
        try:
            ann = pf.announced_date(cik, fs, first.period_end, first.deadline or day, day)
        except Exception:                                    # noqa: BLE001
            ann = None
    if exp or ann:
        first = pf.next_release(fs, info, company, ticker, day, conf, announced=ann, expected=exp)
    return first, "", info.website


pf_release = st.cache_data(ttl=24 * 3600, show_spinner=False, max_entries=128)(pf_release)


def pf_schedule_auto() -> bool:
    """The schedule fills itself in when the tab opens (once a day; the tests switch it off)."""
    return os.environ.get("CREDIT_OFFLINE_SCHEDULE", "") != "1"


def pf_schedule_fetch(companies: dict) -> None:
    rows, problems, links = [], [], {}
    today = dt.date.today()
    av_rows, av_msg = earnings_calendar.expected_dates(today, fetch=pf_schedule_auto())   # tests: the saved copy
    ss["pf_schedule_av"] = av_msg if not av_rows else ""
    try:
        names = sec_company_list()
    except Exception:                                        # noqa: BLE001  (SEC can't be reached)
        names = []
    if not names:                                            # no list at all: SEC didn't answer, the tickers are fine
        ss["pf_schedule"] = ([], ["SEC EDGAR's list of companies could not be read just now (SEC did not answer), "
                                  "so no dates could be looked up. Press the button to try again in a few minutes."])
        ss["pf_schedule_links"] = {}
        ss["pf_schedule_at"] = (dt.datetime.now(dt.timezone.utc), tuple(sorted(companies)))
        return
    unknown = []
    with st.spinner("Reading each company's filings and announcements from SEC EDGAR..."):
        for key, p in companies.items():
            hit = sec_facts.match(p.ticker, p.company, names or [])
            if hit is None:
                unknown.append(f"{p.company} ({p.ticker})" if p.ticker else p.company)
                continue
            ticker = hit[0]
            av = tuple(tuple(x) for x in (av_rows.get(ticker.upper()) or av_rows.get(ticker.upper().replace(".", "-"))
                                          or []))
            r, prob, site = pf_release(int(hit[2]), p.company, ticker, today.isoformat(),
                                       p.confirmed.isoformat() if p.confirmed else "", av)
            if r is None:
                problems.append(f"{p.company}: {prob}")
                continue
            rows.append(r)
            links[r.ticker or r.company] = site
    if unknown:
        problems.insert(0, f"Not found on SEC EDGAR, so no dates: {', '.join(unknown)}. Check each ticker in the "
                           "holdings sheet (SEC lists the parent company's ticker for a subsidiary's bonds).")
    ss["pf_schedule"] = (rows, problems)
    ss["pf_schedule_links"] = links
    ss["pf_schedule_at"] = (dt.datetime.now(dt.timezone.utc), tuple(sorted(companies)))


def pf_schedule(positions: list) -> list:
    """The table of dates and its calendar file; returns the rows shown."""
    if not positions:
        return []
    companies = {}
    for p in positions:
        companies.setdefault(p.ticker or p.company, p)
    at = ss.get("pf_schedule_at")
    stale = (at is None or at[1] != tuple(sorted(companies))
             or at[0].astimezone(dt.timezone.utc).date() != dt.datetime.now(dt.timezone.utc).date())
    clicked = st.button(f"Get the dates for {len(companies)} compan{'ies' if len(companies) != 1 else 'y'} from "
                        "SEC EDGAR now", key="pf_schedule_go", type="primary" if stale else "secondary",
                        help="The schedule fills itself in once a day when this page opens; this checks again now.")
    if clicked:
        pf_release.clear()
        pf_schedule_fetch(companies)
    elif stale and pf_schedule_auto():
        pf_schedule_fetch(companies)
    if not ss.get("pf_schedule"):
        return []
    rows, problems = ss["pf_schedule"]
    at = ss.get("pf_schedule_at")
    if at:
        try:
            from zoneinfo import ZoneInfo
            when = at[0].astimezone(ZoneInfo("America/New_York")).strftime("%b %d, %Y at %I:%M %p ET")
        except Exception:                                    # noqa: BLE001
            when = at[0].strftime("%b %d, %Y at %H:%M UTC")
        st.caption(md(f"Dates last refreshed: {when}. They refresh by themselves once a day when this page opens."))
    for x in problems:
        st.warning(md(x))
    if ss.get("pf_schedule_av"):
        st.caption(md(f"No Alpha Vantage expected dates this time: {ss['pf_schedule_av']}"))
    if not rows:
        return []
    rows = sorted(rows, key=lambda r: (r.earnings.day or dt.date.max))

    def shown(d):
        return "Unknown" if d.day is None else f"{d.day.isoformat()} ({SCHEDULE_WORDS.get(d.status, d.status)})"

    for r in rows:                                           # a late filing or a missed date is a warning sign
        for n in r.notes:
            if not n.startswith("SEC lists no filer category"):
                st.warning(md(f"**{r.company}:** {n}"))
    table(["Quarter", "Earnings release and call", "10-Q / 10-K", "SEC deadline"],
          [R(f"{r.company} ({r.ticker})", [C(r.quarter, hover=f"Quarter end: {r.period_basis}" if r.period_basis
                                             else ""),
                                          C(shown(r.earnings), SCHEDULE_COLOUR.get(r.earnings.status, "")),
                                          C(f"{r.form}: {r.filing.show()}", SCHEDULE_COLOUR.get(r.filing.status, "")),
                                          C(r.deadline.isoformat() if r.deadline else "n.a.")])
           for r in rows], first="Company", col_cls=["", "", "", ""], slide=False,
          col_tips=["The company's own fiscal quarter and the day it ends",
                    "The day results come out. The earnings call is almost always the same day.",
                    "The day the full report is filed with the SEC, often the same day as the earnings release or a few days later. "
                    "The release is a summary; the 10-Q (each quarter) or 10-K (each year) has the complete financials and debt notes.", ""])
    download("Add the dates to your calendar (.ics)", pf.calendar_ics(rows), file_name="credit_releases.ics",
             mime="text/calendar", key="pf_ics",
             help="Opens in Outlook, Google Calendar or Apple Calendar. Estimated and expected dates say so "
                  "in their title.",
             what="calendar", content=rows)
    return rows


def pf_schedule_sources(rows: list) -> None:
    links = ss.get("pf_schedule_links") or {}
    lines = []
    for r in rows:
        bits = []
        if r.earnings.status == "announced" and r.earnings.link.startswith("https://www.sec.gov/"):
            bits.append(f"[the company's announcement on SEC]({r.earnings.link})")
        site = links.get(r.ticker or r.company, "")
        if site.startswith("https://"):
            bits.append(f"[investor relations / company site]({site})")
        if bits:
            lines.append(f"- **{md(r.company)}:** " + ", ".join(bits))
    if lines:
        st.markdown("**Sources**  \n" + "\n".join(lines))
        st.caption("Company sites are the address in each company's own SEC record.")


# ----------------------------------------------------------------------------------------------- Quarterly Review


def pf_quarterly(positions: list) -> None:
    """The Quarterly Review tab: one bond's report (ui/pitch_update.py)."""
    st.markdown("### Build One Bond's Quarterly Review")
    with st.expander("Your Pitch: upload the deck and report", expanded=True):
        pitch = pf_pitch_uploads()
        for n in ss.get("pf_credit_notes") or []:
            st.caption(md(n))
    with st.expander("The New Quarter: pull it from SEC EDGAR or upload it"):
        quarter = pf_quarter_uploads()
    show_pitch_update(positions, pitch, quarter)


# ----------------------------------------------------------------------------------------------- the function
def show_portfolio_function() -> None:
    positions, points = pf_sidebar()
    if not positions:                                       # the holdings sheet comes first
        ss.pop("pf_now_prices", None)
        yellow_first_tab("main_tabs")
    with st.container(key="main_tabs"):
        tabs = st.tabs(([] if positions else [read_first_label(1)]) + PORTFOLIO_TABS)
    first, tabs = (None, tabs) if positions else (tabs[0], tabs[1:])
    with st.container(key="tab_script"):
        st.iframe(TAB_SCRIPT, height=1)
    if first is not None:
        first.info("Upload the holdings sheet on the left, tick the example portfolio or open a saved one.")
    with tabs[0]:
        if positions:
            pf_manage(positions, points)
        elif ss.get("pf_sold"):
            tr_bar([])
            st.info("Every bond is sold.")
            pf_performance([], [], [], points)
        else:
            st.info("Upload the holdings sheet on the left, tick the example portfolio or open a saved one.")
    with tabs[1]:
        pa_tab(positions, points)
    with tabs[2]:
        if positions:
            pf_improve(positions, points)
        else:
            st.info("Upload the holdings sheet on the left first, or tick the example portfolio.")
    with tabs[3]:
        rows = pf_schedule(positions)
        if not positions:
            st.info("Upload the holdings sheet on the left first, or tick the example portfolio.")
        pf_alerts(positions)
        pf_schedule_sources(rows)
    with tabs[4]:
        pf_quarterly(positions)
    with tabs[5]:
        pf_8ks(positions)
