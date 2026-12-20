"""Credit Wizard screens: the portfolio function ("Monitor a Position"): the holdings sheet, then four tabs:
Manage the Portfolio, Where Can We Improve, Schedule of Quarterly Releases, and the Quarterly Review (check every
holding against its pitch, ui/positions.py, then build one bond's report, ui/pitch_update.py). The math is in engine/portfolio.py and engine/portfolio_perf.py.

Run by app.py in its own namespace, in order (see ui/__init__.py). This file only defines things: nothing is drawn
until show_portfolio_function() is called. The table helpers (table, R, C) from display.py exist by then."""
from __future__ import annotations

from engine import bond_math
from engine import finra
from engine import fred
from engine import portfolio as pf
from engine import portfolio_example as pf_ex
from engine import portfolio_perf as perf

QUARTERLY_TAB = "Quarterly Review: Check Holdings and Build the Report"
PORTFOLIO_TABS = ["Manage the Portfolio", "Where Can We Improve", "Schedule of Quarterly Releases", QUARTERLY_TAB]
PF_MAROON, PF_ORANGE, PF_GREY = "#861F41", "#E5751F", "#75787B"
PF_COLOURS = [PF_MAROON, PF_ORANGE, PF_GREY, "#3D0E21", "#F7B37D", "#A7A9AC"]

PORTFOLIO_INTRO = (
    "The whole portfolio in one place. Everything goes in the column on the left: the **holdings sheet** (one row per "
    "bond: company, ticker, CUSIP, coupon, maturity, par held, purchase price and date, and optionally today's price, "
    "rating, industry, analyst, call schedule and the company's announced earnings date), a **price file** with dates "
    "(Bloomberg, TRACE through WRDS, or a broker sheet) to see returns over time, and for the quarterly report your "
    "**pitch deck and report** and the **new quarter's documents**.")

PF_QUARTER_HELP = ("The earnings call transcript, the investor presentation and the 10-Q (or the 10-K when the quarter "
                   "ends the fiscal year). Used by the Quarterly Review tab's report: the transcript "
                   "goes to the AI, an uploaded 10-Q or 10-K stands in when it isn't pulled from SEC EDGAR, and the "
                   "presentation is read with them.")

PF_EXAMPLE_HELP = ("To try the function. Four real public 144A bonds rated B to BBB in each of Industrials, Energy, "
                   "Healthcare, Consumer and TMT, with their CUSIPs and S&P ratings as publicly shown in late 2026. "
                   "Bought on different dates through 2026. Prices come from FINRA's trades where the app can get "
                   "them; the rest follow made-up example prices. Ignored when you upload your own sheet.")
PF_EXAMPLE_NOTE = ("Example: real bonds, coupons, maturities, CUSIPs and ratings; made-up positions ($100,000 each, "
                   "bought on different dates through 2026). Ratings change: check them before relying on one.")
MADE_UP_MARK = "†"
MADE_UP_NOTE = (f"{MADE_UP_MARK} Example price, made up (not a real trade): FINRA had no trades for this bond here. "
                "Only the example portfolio ever gets made-up prices; your own holdings never do.")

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
    up = st.file_uploader("Upload the holdings sheet (.csv or .xlsx)", type=["csv", "xlsx"], key="pf_sheet",
                          help="One row per bond. Download the template to see the columns; headers with similar "
                               "words (Issuer, Face amount, Cost...) work too.")
    st.download_button("Download the template", pf.template_csv(), file_name="credit_holdings_template.csv",
                       mime="text/csv", key="pf_template", width="stretch")
    given = up is not None or bool(ss.get("pf_sheet_given"))
    st.checkbox("Use the example high yield portfolio (20 public 144A bonds)", key="pf_example", disabled=given,
                help=PF_EXAMPLE_HELP)
    ss["pf_using_example"] = False
    if up is not None:
        data = up.getvalue()
        if ss.get("pf_sheet_seen") != (up.name, len(data)):
            ss["pf_sheet_seen"] = (up.name, len(data))
            ss["pf_positions"], ss["pf_problems"] = pf.read_sheet(data, up.name)
    elif ss.get("pf_sheet_given"):                       # tests: (bytes, name)
        data, name = ss["pf_sheet_given"]
        ss["pf_positions"], ss["pf_problems"] = pf.read_sheet(data, name)
    elif ss.get("pf_example"):
        ss["pf_positions"], ss["pf_problems"] = pf.read_sheet(pf.example_sheet(), pf.EXAMPLE_SHEET.name)
        ss["pf_sheet_seen"] = None
        ss["pf_using_example"] = True
        st.caption(PF_EXAMPLE_NOTE)
        st.download_button("Download the example sheet", pf.example_sheet(),
                           file_name="credit_example_holdings.csv", mime="text/csv", key="pf_example_dl",
                           width="stretch")
    elif ss.get("pf_sheet_seen") is None:                # the example was ticked off: clear its bonds
        ss["pf_positions"], ss["pf_problems"] = [], []
    for p in ss.get("pf_problems") or []:
        st.caption(md(f"⚠ {p}"))
    return ss.get("pf_positions") or []


def pf_price_points(positions: list) -> list:
    """Prices from the price file (every CUSIP and date in it) and, when FINRA keys are set, FINRA trades."""
    up = st.file_uploader("Upload a price file with dates (.csv or .xlsx: CUSIP, date, price; optional)",
                          type=["csv", "xlsx", "xls"], key="pf_prices",
                          help="The latest price of each CUSIP is used where the sheet has no price now; all the "
                               "dates draw the returns over time.")
    pts = []
    if up is not None:
        try:
            pts = bond_math.read_price_file(up.getvalue(), up.name)
        except bond_math.PriceFileProblem as e:
            st.warning(md(f"Could not read the price file: {e}"))
    elif ss.get("pf_prices_given"):
        pts = bond_math.read_price_file(*ss["pf_prices_given"])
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
    """The example portfolio only: (positions, points, {CUSIP: source}). Real prices first (a price file, then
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
    other = [pt for pt in points if not pt.cusip or pt.cusip.upper()[:8] not in e.sources]
    n_real, n_made = len(e.real), len(e.made_up)
    st.caption(md(f"Example prices: **{n_real}** bond{'s' if n_real != 1 else ''} from real trades (FINRA or your "
                  f"price file), **{n_made}** on a made-up example path ({MADE_UP_MARK} in the table)."
                  + ("" if finra.enabled() else " FINRA keys aren't set here, so every price is made up.")))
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
    """3. Your Pitch: the team's pitch deck (.pptx) and pitch report (.pdf), read. A saved company's pitch fills in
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
    st.caption("For the quarterly report. Save them under the company's name (Saved Companies, below) to load them "
               "next quarter.")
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
    """4. The New Quarter: transcript, presentation and 10-Q/10-K, uploaded or pasted (the other functions' guidance
    box, saved as the same kind)."""
    ups = st.file_uploader("Upload the earnings call transcript, investor presentation and 10-Q or 10-K (.pdf)",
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
    st.caption("The most recent quarter: the report compares it with your pitch.")
    return got


def pf_sidebar() -> tuple:
    """The left column, laid out as in the other two functions: numbered uploads, then Saved Companies.
    Returns (positions, price points, pitch documents, the new quarter's documents)."""
    prepare_saved()
    with st.sidebar:
        st.header("1. Your Holdings")
        positions = pf_holdings()
        st.header("2. Bond Prices")
        points = pf_price_points(positions)
        ss["pf_sources"] = {}
        if ss.get("pf_using_example") and positions:
            positions, points, ss["pf_sources"] = pf_example_prices(positions, points)
        st.header("3. Your Pitch")
        pitch = pf_pitch_uploads()
        st.header("4. The New Quarter")
        quarter = pf_quarter_uploads()
        saved_companies_box()
    return positions, points, pitch, quarter


# ----------------------------------------------------------------------------------------------- charts
# What each chart shows and how to read it: (a short caption, the longer explanation in "What this chart shows")
CHART_HELP = {
    "returns": (
        "The whole portfolio's value over time, with 100 = what the bonds cost on the first purchase date. Above "
        "100 the fund is ahead; a benchmark, if picked, starts at 100 on the same day.",
        "**What it shows:** every week, the value of the bonds held that week (price plus accrued interest plus the "
        "coupons already received) against what they cost, as an index that starts at 100.\n\n"
        "**How to read it:** 104 means the bonds held are worth 4% more than they cost, coupons included. A bond "
        "joins the line on its purchase date, so jumps can come from new purchases as well as price moves.\n\n"
        "**The benchmark:** an ICE BofA total return index from FRED (for example US High Yield), also started at "
        "100 on the portfolio's first day. If the portfolio's line sits above it, the fund's picks beat simply "
        "owning the market; below it, the market did better."),
    "by_industry": (
        "The same return, split by industry: each line is only our bonds in that industry, in % since their cost.",
        "**What it shows:** for each industry the fund holds, the cumulative total return (price, accrued interest "
        "and coupons) of our bonds in it, in %.\n\n"
        "**How to read it:** 0% is break-even. A line below 0 means that industry's bonds are worth less than they "
        "cost, even after coupons. A line that rises steadily at about the coupon rate means the prices held and "
        "the fund is earning its carry. Compare the lines to see which sector is dragging the portfolio."),
    "stock": ("The industry's stock market fund (a sector ETF), weekly, started at 100. It shows how equity "
              "investors see the industry, which often moves before its bonds do.", ""),
    "activity": ("A FRED series of the industry's real activity (output, sales or volumes). Rising means business "
                 "is growing, which supports the companies' earnings and their bonds.", ""),
    "bonds": (
        "Our own bonds in this industry: each line is the bond's price change in % since its first price in the "
        "last year, with the average of our bonds when there are two or more.",
        "**What it shows:** the bond market's view of the industry, built from the bonds the fund holds in it. Each "
        "line is one bond's clean price, as a % change from its first price in the window (from your price file, "
        "FINRA's trades or, for the example portfolio only, made-up example prices).\n\n"
        "**How to read it:** a line falling below 0 means buyers now pay less for that bond: its yield has risen, "
        "because rates rose, spreads widened or the market worries about the company. When one bond falls and "
        "the others hold, the problem is that company; when they all fall together, it's the industry or the "
        "market.\n\n"
        "**Why not a wider index:** there's no free, public bond index for each high yield industry. FINRA's free "
        "data covers single bonds' trades (by CUSIP) and market-wide statistics, not industries, so this view uses "
        "the bonds you hold. Add more of the industry's bonds to the price file to widen it."),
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

def pf_line(lines: dict, y_title: str, fmt: str = ".1f", height: int = 260) -> None:
    """Lines over time: {name: [(date, value)]}."""
    rows = [{"Date": d, "Series": name, "Value": v} for name, pts in lines.items() for d, v in pts if v is not None]
    if not rows:
        return
    df = pd.DataFrame(rows)
    names = list(lines)
    ch = alt.Chart(df).mark_line(strokeWidth=2).encode(
        x=alt.X("Date:T", title=None),
        y=alt.Y("Value:Q", title=y_title, scale=alt.Scale(zero=False)),
        color=alt.Color("Series:N", scale=alt.Scale(domain=names, range=PF_COLOURS[:len(names)]),
                        legend=alt.Legend(orient="top", title=None)),
        tooltip=["Series", alt.Tooltip("Date:T"), alt.Tooltip("Value:Q", format=fmt)])
    st.altair_chart(ch.properties(height=height), use_container_width=True)


def pf_bars(values: dict, title: str, fmt: str = ".0%", height: int = 200) -> None:
    if not values:
        return
    df = pd.DataFrame([{"Name": str(k), "Value": v} for k, v in values.items()])
    ch = alt.Chart(df).mark_bar(color=PF_MAROON, cornerRadiusEnd=3).encode(
        x=alt.X("Value:Q", title=None, axis=alt.Axis(format=fmt)), y=alt.Y("Name:N", sort="-x", title=None),
        tooltip=["Name", alt.Tooltip("Value:Q", format=fmt)])
    st.markdown(f"**{title}**")
    st.altair_chart(ch.properties(height=max(height, 28 * len(values))), use_container_width=True)


# ----------------------------------------------------------------------------------------------- Manage the Portfolio
def _pct(v, signed: bool = True) -> str:
    return "n.a." if v is None else (f"{v:+.1f}%" if signed else f"{v:.2f}%")


def _money(v) -> str:
    return "n.a." if v is None else f"${v:,.0f}" if v >= 0 else f"-${-v:,.0f}"


def pf_bond_table(valued: list, perfs: list) -> None:
    """The main table: each bond, its CUSIP, coupon, yield, prices and the change since purchase."""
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
            C(_money(v.market_value)), C(f"{v.weight:.1%}" if v.weight is not None else "n.a."),
            C(p.rating or "n.a."), C(p.industry or "n.a.")]))
    table(["CUSIP", "Bond", "Coupon", "Yield", "Purchase price", "Price now", "Price change", "Total return",
           "Market value", "Weight", "Rating", "Industry"], rows, first="Company",
          col_cls=["", "left wrap", "", "", "", "", "", "", "", "", "", "left"], slide=False)
    if any(v.price_source.startswith("purchase") for v in valued):
        st.caption("* No price now (sheet or price file): shown at the purchase price, so its change reads 0.")
    if any(v.price_source == pf_ex.MADE_UP for v in valued):
        st.caption(md(MADE_UP_NOTE))


def pf_headline(s, perfs: list, div) -> None:
    total, yearly = perf.portfolio_total(perfs)
    c = st.columns(5)
    c[0].metric("Market value", _money(s.market_value), help="Clean price plus accrued interest, times par held.")
    c[1].metric("Total return since purchase", _pct(total),
                help="Weighted by what each bond cost: price change, coupons received and accrued interest.")
    c[2].metric("Average yield to worst", _pct(s.ytw, False), help="Weighted by market value.")
    c[3].metric("Average duration", f"{s.duration:.2f}" if s.duration is not None else "n.a.",
                help="How much the value moves, in %, for a 1% move in yields.")
    c[4].metric("Equal-size issuers", f"{div.issuer_effective:.1f}" if div else "n.a.",
                help="Diversification: as spread out as this many issuers of the same size (1 / HHI).")


def pf_performance(valued: list, perfs: list, positions: list, points: list) -> None:
    best, worst = perf.best_worst(perfs)
    total, yearly = perf.portfolio_total(perfs)
    c1, c2, c3 = st.columns(3)
    if best is not None:
        val = best.total_return if best.total_return is not None else best.price_change
        c1.success(md(f"**Best performing:** {best.label}, {_pct(val)}"))
        val = worst.total_return if worst.total_return is not None else worst.price_change
        c2.error(md(f"**Worst performing:** {worst.label}, {_pct(val)}"))
    hist = perf.history(positions, points)
    years = perf.calendar_years(hist.get("Portfolio", []))
    if years:
        c3.info(md("**Growth by year:** " + ", ".join(f"{y} {_pct(r)}" for y, r in years.items())
                   + f" (average {_pct(sum(years.values()) / len(years))})"))
    else:
        c3.info(md(f"**Average yearly growth:** {_pct(yearly)} a year since purchase" if yearly is not None else
                   "**Yearly growth:** needs purchase dates and prices."))

    st.markdown("#### Portfolio Returns Over Time")
    if not hist:
        st.caption("Upload a price file with dates (CUSIP, date, price) to draw the returns over time. Until then, "
                   "the returns above run from each purchase to today.")
    else:
        bench_name = st.selectbox("Benchmark", ["None"] + list(perf.BENCHMARKS), key="pf_benchmark",
                                  help="ICE BofA total return indexes from FRED, started at 100 on the portfolio's "
                                       "first day, like the portfolio.")
        lines = {"Portfolio": perf.as_return(hist["Portfolio"])}
        if bench_name != "None":
            sid = perf.BENCHMARKS[bench_name]
            got = pf_fred([sid]).get(sid)
            if got and got.obs:
                lines[bench_name] = perf.rebased(got.obs, hist["Portfolio"][0][0])
                if lines[bench_name]:
                    gap = lines["Portfolio"][-1][1] - lines[bench_name][-1][1]
                    st.caption(md(f"Since {hist['Portfolio'][0][0]}: the portfolio is "
                                  f"{'ahead of' if gap >= 0 else 'behind'} the {bench_name} by {abs(gap):.1f} points."))
            else:
                pf_key_note("FRED_API_KEY")
        pf_line(lines, "Value (start = 100)")
        pf_explain("returns")
        inds = [k for k in hist if k != "Portfolio"]
        if inds:
            st.markdown("#### Returns by Industry (Our Bonds)")
            pf_line({k: hist[k] for k in inds}, "Cumulative return (%)")
            pf_explain("by_industry")


def pf_market(positions: list, points: list) -> None:
    """The market's lines, each picked from a dropdown: an industry, a rating tranche's spread, a benchmark."""
    st.markdown("#### Industry Performance")
    inds = sorted({p.industry for p in positions if p.industry}) or ["Not given"]
    ind = st.selectbox("Industry", inds, key="pf_industry")
    c1, c2 = st.columns(2)
    with c1:
        hit = perf.sector_for(ind)
        if hit:
            closes, msg = perf.sector_prices(hit[0])
            if closes:
                start = dt.date.fromisoformat(min(closes))
                st.markdown(md(f"**Stock market view:** {hit[1]} ({hit[0]}), weekly, start = 100"))
                pf_line({hit[0]: perf.rebased(closes, start)}, "Index (start = 100)", height=220)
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
                recent = {k: v for k, v in got.obs.items() if k >= (dt.date.today() - dt.timedelta(days=5 * 366))
                          .isoformat()}
                pf_line({act[1][:40]: [(dt.date.fromisoformat(k), v) for k, v in sorted(recent.items())]},
                        got.units or "Level", height=220)
                pf_explain("activity")
            else:
                pf_key_note("FRED_API_KEY")
        else:
            st.caption("No activity series matched to this industry.")
    st.markdown(md(f"**Bond market view:** our bonds in {ind}, % price change"))
    lines = perf.industry_bonds(positions, points, ind)
    if lines:
        pf_line(lines, "Price change (%)", height=240)
        last = {k: v[-1][1] for k, v in lines.items() if v}
        if "Average of our bonds" in last:
            worst = min((k for k in last if k != "Average of our bonds"), key=last.get)
            st.caption(md(f"Our {ind} bonds moved {last['Average of our bonds']:+.1f}% on average; weakest: {worst} "
                          f"({last[worst]:+.1f}%)."))
        pf_explain("bonds")
    else:
        st.caption("Needs prices with dates for at least one bond in this industry: a price file or FINRA's trades "
                   "(left column, 2. Bond Prices).")

    st.markdown("#### Spreads by Rating Tranche")
    tranche = st.selectbox("Tranche", list(perf.TRANCHE_SPREAD), key="pf_tranche",
                           help="ICE BofA option-adjusted spreads from FRED: what the market pays over Treasuries "
                                "for each rating.")
    sid = perf.TRANCHE_SPREAD[tranche]
    got = pf_fred([sid]).get(sid)
    if got and got.obs:
        pts = [(dt.date.fromisoformat(k), v * 100) for k, v in sorted(got.obs.items())]
        last = pts[-1]
        pct_rank = got.percentile(last[1] / 100, pts[0][0])
        st.caption(md(f"{tranche}: {last[1]:,.0f} bp on {last[0]}, tighter than "
                      f"{100 - pct_rank:.0f}% of the readings since {pts[0][0]}." if pct_rank is not None else ""))
        pf_line({f"{tranche} spread": pts}, "Spread (bp)", fmt=",.0f")
        pf_explain("spreads")
    else:
        pf_key_note("FRED_API_KEY")


def pf_mix(s, div) -> None:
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
    if s.shock_up:
        st.caption(md(f"Rate risk: if yields rose 1% across the board, the portfolio would lose about "
                      f"{_money(-s.shock_up)} ({-s.shock_up / s.market_value:.1%}), from its duration."))
    unpriced = [f for f in s.flags if f.endswith(NO_PRICE)]
    for f in s.flags:
        if f not in unpriced or len(unpriced) <= 3:
            st.warning(md(f))
    if len(unpriced) > 3:                                # one line, not a warning per bond
        st.warning(md(f"{len(unpriced)} bonds have no price now, so they are valued at their purchase price. Add a "
                      "price file or get FINRA's trades in the left column (Bond Prices)."))


def pf_what_if(positions: list, prices: dict) -> None:
    with st.expander("Try a trade on paper: what would it do to the whole portfolio?"):
        st.caption("Sell some of a holding and/or buy a new bond, and see the portfolio before and after. Nothing is "
                   "saved: it's a practice run for the next pitch.")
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
        sell = {sell_i: sell_amt} if sell_i is not None and sell_amt else {}
        if not sell and buy is None:
            return
        before, after = pf.what_if(positions, sell, buy, prices)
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
    perfs = perf.performance(valued)
    s = pf.summary(valued)
    div = perf.diversification(s)
    pf_headline(s, perfs, div)
    st.markdown("#### Every Bond")
    pf_bond_table(valued, perfs)
    for m in s.missing:
        st.caption(md(f"Left out of the averages: {m}."))
    pf_performance(valued, perfs, positions, points)
    pf_mix(s, div)
    pf_market(positions, points)
    pf_what_if(positions, prices)
    st.caption(md(f"To check each holding against its pitch, or write a bond's quarterly report, open the "
                  f"**{QUARTERLY_TAB}** tab."))


# ----------------------------------------------------------------------------------------------- Where Can We Improve
REC_MARK = {"act": ("🔴", "Act on it"), "watch": ("🟠", "Keep an eye on it"), "good": ("🟢", "Working well")}


def pf_gone_wrong(valued: list, perfs: list, tranche: dict, returns: dict) -> list:
    """Bonds That Went Wrong: the losers and the bonds earning less than they were bought to earn, most pressing
    first, each with why and what to do next time."""
    st.markdown("#### Bonds That Went Wrong")
    st.caption("Losing money since purchase (price, accrued interest and coupons all counted), or earning clearly "
               "less than expected: **expected** is what the bond's yield to worst at the purchase price would have "
               "earned over the same time, the return the pitch bought. Losers first, the biggest dollar loss first.")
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
    st.markdown("Where the portfolio is falling short, the most pressing first: the bonds losing money or earning "
                "less than we bought them to earn, then the rest of the book. Each says why. Suggestions only: the "
                "team decides.")
    prices = pf_latest(points)
    valued = pf.value(positions, prices, sources=ss.get("pf_sources"))
    perfs = perf.performance(valued)
    s = pf.summary(valued)
    yields = pf_fred(list(perf.TRANCHE_YIELD.values()) + list(perf.TRANCHE_RETURN.values()))
    tranche = {k: yields.get(sid) for k, sid in perf.TRANCHE_YIELD.items() if yields.get(sid)}
    returns = {k: yields.get(sid) for k, sid in perf.TRANCHE_RETURN.items() if yields.get(sid)}
    if not tranche:
        pf_key_note("FRED_API_KEY")
        st.caption("Without it, the app can't tell the market's part of a loss from the company's, and bonds "
                   "can't be compared with bonds of the same rating.")
    if not any(b.total_return is not None for b in perfs):
        st.info("No bond has a price now, so the app can't tell which are losing money. Add a price file or FINRA's "
                "trades in the left column (2. Bond Prices).")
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
@st.cache_data(ttl=6 * 3600, show_spinner=False, max_entries=64)
def pf_release(cik: int, company: str, ticker: str, today: str, confirmed: str) -> tuple:
    """(Release or None, problem) for one company, from SEC EDGAR."""
    try:
        since = (dt.date.fromisoformat(today) - dt.timedelta(days=760)).isoformat()
        fs = sec_filings.filings(cik, forms=("10-K", "10-KT", "10-Q", "8-K"), since=since)
        info = pf.company_info(cik)
    except sec_filings.SecError as e:
        return None, str(e)
    return pf.next_release(fs, info, company, ticker, dt.date.fromisoformat(today),
                           dt.date.fromisoformat(confirmed) if confirmed else None), ""


def pf_schedule(positions: list) -> None:
    st.markdown("When each holding's next earnings release (and call) and 10-Q or 10-K are due, so the team can "
                "prepare. **Filed**: SEC already has it. **Confirmed**: the date the company announced, typed in the "
                "sheet's *Confirmed earnings date* column. **Estimated**: 52 weeks after the same quarter last year "
                "(same weekday); companies often move by a few days, so check their investor relations page. "
                "**SEC deadline**: the latest the 10-Q or 10-K can legally be filed.")
    if not positions:
        return
    companies = {}
    for p in positions:
        companies.setdefault(p.ticker or p.company, p)
    clicked = st.button(f"Get the dates for {len(companies)} compan{'ies' if len(companies) != 1 else 'y'} from "
                        "SEC EDGAR", key="pf_schedule_go", type="primary")
    if clicked:
        rows, problems = [], []
        names = sec_company_list()
        with st.spinner("Reading each company's filing history from SEC EDGAR..."):
            for key, p in companies.items():
                hits = sec_facts.find(p.ticker or p.company, names) if names else []
                if not hits:
                    problems.append(f"{p.company}: not found on SEC EDGAR (check the ticker).")
                    continue
                r, prob = pf_release(int(hits[0][2]), p.company, hits[0][0], dt.date.today().isoformat(),
                                     p.confirmed.isoformat() if p.confirmed else "")
                if r is None:
                    problems.append(f"{p.company}: {prob}")
                else:
                    rows.append(r)
        ss["pf_schedule"] = (rows, problems)
    if not ss.get("pf_schedule"):
        return
    rows, problems = ss["pf_schedule"]
    for x in problems:
        st.warning(md(x))
    if not rows:
        return
    colour = {"filed": "green", "confirmed": "green", "estimated": "yellow", "unknown": "n.a."}
    rows = sorted(rows, key=lambda r: (r.earnings.day or dt.date.max))
    table(["Quarter", "Earnings release and call", "10-Q / 10-K", "SEC deadline", "How the date was found"],
          [R(f"{r.company} ({r.ticker})", [C(r.quarter), C(r.earnings.show(), colour.get(r.earnings.status, "")),
                                          C(f"{r.form}: {r.filing.show()}", colour.get(r.filing.status, "")),
                                          C(r.deadline.isoformat() if r.deadline else "n.a."),
                                          C(r.earnings.basis + (" " + " ".join(r.notes) if r.notes else ""))])
           for r in rows], first="Company", col_cls=["", "", "", "", "left wrap"], slide=False)
    st.download_button("Add the dates to your calendar (.ics)", pf.calendar_ics(rows), file_name="credit_releases.ics",
                       mime="text/calendar", key="pf_ics",
                       help="Opens in Outlook, Google Calendar or Apple Calendar. Estimated dates say so in their title.")


# ----------------------------------------------------------------------------------------------- Quarterly Review
QUARTERLY_INTRO = (
    "Each quarter, two questions in one place. **Part 1** answers *is every holding still on track?*: a quick check "
    "of all the bonds at once. **Part 2** answers *what changed for this bond, and does its pitch still hold?*: the "
    "written report for one bond after it reports. Run Part 1 across the book, then write Part 2 for the bonds it "
    "flags (and any the team owes a report on).")


def pf_quarterly(positions: list, pitch: list, quarter: dict) -> None:
    """The Quarterly Review tab: the check of every holding (ui/positions.py), then one bond's report
    (ui/pitch_update.py)."""
    st.markdown(md(QUARTERLY_INTRO))
    st.markdown("### Part 1. Check Every Holding Against Its Pitch")
    show_positions()
    st.divider()
    st.markdown("### Part 2. Build One Bond's Quarterly Report")
    show_pitch_update(positions, pitch, quarter)


# ----------------------------------------------------------------------------------------------- the function
def show_portfolio_function() -> None:
    positions, points, pitch, quarter = pf_sidebar()
    st.markdown(md(PORTFOLIO_INTRO))
    tabs = st.tabs(PORTFOLIO_TABS)
    with tabs[0]:
        if positions:
            pf_manage(positions, points)
        else:
            st.info("Upload the holdings sheet on the left to see the portfolio (download the template there for "
                    "the columns), or tick the example high yield portfolio to try it.")
    with tabs[1]:
        if positions:
            pf_improve(positions, points)
        else:
            st.info("Upload the holdings sheet on the left first, or tick the example portfolio.")
    with tabs[2]:
        if positions:
            pf_schedule(positions)
        else:
            st.info("Upload the holdings sheet on the left first, or tick the example portfolio.")
    with tabs[3]:
        pf_quarterly(positions, pitch, quarter)
