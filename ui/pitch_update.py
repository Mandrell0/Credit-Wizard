"""The "Build Quarterly Portfolio Management Report" tab of the portfolio function (engine/pitch_update.py and
engine/pitch_update_pdf.py, on the pitch report's page engine/report_pdf.py).

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations

from engine import bond_math
from engine import call_chance
from engine import finra
from engine import fund_prices
from engine import pitch_update as pupdate
from engine import pitch_update_pdf as pupdf
from engine import report_docx



PU_SINCE_DAYS = 400               # how far before the pitch the SEC list reaches (to find the pitch's own filing)
PU_STATUS_COLOR = {"stronger": "green", "holds": "green", "weaker": "yellow", "broken": "red",
                   "new": "blue", "worse": "red", "unchanged": "", "mitigated": "green", "resolved": "green",
                   "positive": "green", "negative": "red", "neutral": "", "better": "green", "same": ""}


def pu_state() -> dict:
    return ss.setdefault("pu", {})


@st.cache_data(show_spinner=False, max_entries=8)
def pu_read_deck(data: bytes, name: str):
    return pupdate.read_deck(data, name)


@st.cache_data(show_spinner=False, max_entries=8)
def pu_read_pdf(data: bytes, name: str, kind: str):
    if kind == "pitch_report":
        return pupdate.read_report(data, name)
    doc = docs_engine.read_pdf(data, name)
    doc.doc_type = kind
    return doc


@st.cache_data(ttl=3600, show_spinner=False, max_entries=16)
def pu_filings(cik: int, since: str) -> list:
    return sec_filings.filings(cik, forms=("10-K", "10-KT", "10-Q", "8-K", "8-K/A"), since=since)


def pu_fill_from_holding(p) -> None:
    """Fill the boxes from a holding in the sheet: company, bond, coupon, maturity, calls, CUSIP, and the purchase
    date and price as the pitch's (change them if the pitch came earlier)."""
    ss["pu_company_q"] = ss["pf_edgar_q"] = p.ticker or p.company      # the SEC box on the left too
    ss["pu_security"] = pupdate.security_of(p.bond)
    ss["pu_coupon"] = p.coupon
    ss["pu_year"] = p.maturity.year if p.maturity else None
    ss["pu_sheet_maturity"] = p.maturity             # the exact date, used while the year matches
    ss["pu_calls"] = p.calls
    ss["pu_cusip"] = p.cusip
    if p.purchase_date:
        ss["pu_pitch_date"] = p.purchase_date
        ss["pu_date_guess"] = "set"
    ss["pu_pitch_price"] = p.purchase_price
    now = p.price
    known = (ss.get("pf_now_prices") or {}).get((p.cusip or "")[:8]) if now is None else None
    if known:                                        # the price the portfolio tabs use (sheet, FINRA, example)
        now = known[0]
    ss["pu_price_now"] = now
    ss["pu_price_from"] = (now, known[1]) if known else None


def pu_pitch_documents(holdings: list, pitch_docs: list) -> list:
    """Step 1: the team's own pitch deck and report, uploaded in the left column (2. Your Pitch)."""
    st.markdown("**Step 1. Your pitch**")
    if pitch_docs:
        st.markdown("\n".join(md(f"- ✓ **{d.name}** ({d.page_count} "
                                  f"{'slides' if d.doc_type == 'pitch_deck' else 'pages'})") for d in pitch_docs))
    else:
        st.info("Upload your pitch deck (.pptx) and pitch report (.pdf) on the left, under 2. Your Pitch.")
    if holdings:
        labels = {i: h.label for i, h in enumerate(holdings)}
        pick = st.selectbox("Fill in from the holdings sheet (optional)", [None] + list(labels), key="pu_holding",
                            format_func=lambda i: "Pick a bond" if i is None else labels[i])
        if pick is not None:
            st.button("Fill in", key="pu_fill", on_click=pu_fill_from_holding, args=(holdings[pick],),
                      help="Fills the company, bond terms, CUSIP and the purchase date and price (as the pitch's) "
                           "from the sheet.")
    return list(pitch_docs)


@st.cache_data(show_spinner=False, ttl=86400, max_entries=200)
def _fund_price(company: str, coupon: float, year: int, day: str, cusip: str, today: str) -> tuple:
    return fund_prices.find(company, coupon, year, dt.date.fromisoformat(day) if day else None, cusip)


def fund_price(company: str, coupon, year, day=None, cusip: str = "") -> tuple:
    """(fund_prices.Found or None, message): the clean price the funds that own the bond reported to SEC."""
    if os.environ.get("CREDIT_OFFLINE_FUNDS") or not (company and coupon and year):
        return None, ""
    with st.spinner("Looking for the bond's price in funds' reports to SEC..."):
        return _fund_price(company, float(coupon), int(year), day.isoformat() if day else "", cusip or "",
                           dt.date.today().isoformat())


def pu_bond_inputs(guess: str | None, pitch_docs: list = ()) -> dict:
    """Step 2: the company and the bond's terms, the pitch's date and price, and today's price."""
    st.markdown("**Step 2. The company and the bond**")
    out = {"cik": 0, "ticker": "", "name": ""}
    sec_hint("pu_company_q")
    q = st.text_input("Ticker or company name (as SEC lists it)", key="pu_company_q", placeholder="e.g. a ticker")
    if q.strip():
        rows = sec_company_list()
        hits = sec_find(q, rows)
        if hits:
            pick = st.selectbox("Company", hits, format_func=lambda r: f"{r[0]}: {r[1]}", key="pu_company_pick")
            out["ticker"], out["name"], out["cik"] = pick[0], pick[1], int(pick[2])
        else:
            st.caption(sec_miss(rows))
    c1, c2, c3 = st.columns(3)
    security = c1.text_input("Security", key="pu_security", placeholder="e.g. Senior Notes")
    out["coupon"] = c2.number_input("Coupon (%)", min_value=0.0, max_value=25.0, value=None, step=0.125,
                                    format="%.3f", key="pu_coupon")
    year = c3.number_input("Maturity year", min_value=2000, max_value=2100, value=None, step=1, format="%d", key="pu_year",
                           placeholder="e.g. 2031")
    out["bond"] = pupdate.bond_name(out["coupon"], security, year) if out["coupon"] and year else security
    out["calls"] = st.text_area("Call schedule (as the indenture or your pitch gives it; optional)", key="pu_calls",
                                height=68, placeholder="e.g. 2027 103.563%; 2028 101.781%; 2029 and after 100%",
                                help="Each line a year and a price, or a sentence such as \"No call until June 1, "
                                     "2026; then 103.563%, 101.781% from June 2027, and par from June 2028\". Used "
                                     "for the yield to worst and the call likelihood.")
    if guess and ss.get("pu_date_guess") != guess and ss.get("pu_pitch_date") is None:
        ss["pu_pitch_date"] = dt.date.fromisoformat(guess)       # once per new guess: a date typed in stays
        ss["pu_date_guess"] = guess
    c1, c2 = st.columns(2)
    out["pitch_date"] = c1.date_input("Date of the pitch", value=None, key="pu_pitch_date",
                                      help="Read from your pitch report when it prints a date; change it if needed. "
                                           "The app looks for filings made after this day.")
    out["pitch_price"] = c2.number_input("Clean price at the pitch", min_value=0.0, max_value=250.0, value=None,
                                         step=0.125, format="%.3f", key="pu_pitch_price", placeholder="Leave blank to look it up")
    cusip, then = ss.get("pu_cusip") or "", None
    if out["pitch_price"] is None and out["pitch_date"]:
        printed, where = pupdate.deck_price(pitch_docs)
        if printed is not None:
            out["pitch_price"] = printed
            c2.caption(md(f"{printed:.2f}, from {where}."))
        else:
            then, why = fund_price(out["name"], out["coupon"], year, out["pitch_date"], cusip)
            out["pitch_price"] = then.price if then else None
            if then or why:
                c2.caption(md(f"{then.line}." if then else why))
    out["price_now"], out["price_note"], now = pu_price_now(out, year, cusip or (then.cusip if then else ""))
    out["price_day"] = now.day if now else None      # the price's own date, when it isn't today's
    out["maturity"] = pupdate.due_date(int(year), (ss.get("pu_sheet_maturity"), *(f.maturity for f in (then, now) if f))) \
        if year else None
    return out


def pu_price_now(b: dict, year, cusip: str) -> tuple:
    """(today's price, where it came from, the funds' Found or None): typed in, filled in from the holdings sheet,
    from FINRA (TRACE) when its keys are set, or the latest the funds that own the bond reported to SEC."""
    c1, _ = st.columns(2)
    typed = c1.number_input("Clean price now", min_value=0.0, max_value=250.0, value=None, step=0.125,
                            format="%.3f", key="pu_price_now", placeholder="Leave blank to look it up")
    if typed is not None:
        came = ss.get("pu_price_from")
        if came and came[0] == typed:
            c1.caption(md(f"From the holdings' prices ({came[1]}), as on Manage the Portfolio."))
            return typed, came[1], None
        return typed, "typed in", None
    pts = []
    if finra.enabled():
        cus = st.text_input("CUSIP (for FINRA)", key="pu_cusip")
        if st.button("Get recent trades from FINRA (TRACE)", key="pu_finra", disabled=not cus.strip()):
            got, msg = finra.fetch_trades(cus.strip(), days=30)
            ss["pu_finra_points"] = got
            if msg:
                st.caption(msg)
        pts = pts or ss.get("pu_finra_points") or []
    if not pts:
        got, why = fund_price(b["name"], b["coupon"], year, None, cusip)
        if got and b["pitch_date"] and got.day <= b["pitch_date"]:
            c1.caption(md(f"The latest fund reports to SEC ({got.day}) are from before the pitch. Type in today's price."))
            return None, "", None
        if got or why:
            c1.caption(md(f"{got.line}. Type in a newer price if you have one." if got else why))
        return (got.price, f"fund reports to SEC, {got.day}", got) if got else (None, "", None)
    last, vwap = bond_math.latest(pts)
    price = vwap or last.price
    st.caption(md(f"Last trade {last.price:.2f} on {last.day} ({last.source or 'FINRA'})"
                  + (f"; size-weighted price of its last 5 days {vwap:.2f}" if vwap else "") + f": using {price:.2f}."))
    return price, f"last trade {last.day}", None


def pu_treasuries() -> dict:
    """{years: Treasury yield %} today, from FRED (empty without the key or a saved copy)."""
    try:
        got = fred_series(tuple(fred.TREASURY.values()), dt.date.today().isoformat())
    except Exception:                                    # noqa: BLE001
        return {}
    out = {}
    for years, sid in fred.TREASURY.items():
        x = got[sid].on_or_before(dt.date.today()) if sid in got else None
        if x and x[1] is not None:
            out[years] = x[1]
    return out


def pu_hy_yield(day):
    """The high yield market's yield (%) on a day, from FRED, or None."""
    try:
        x = fred_series((call_chance.HY_YIELD,), dt.date.today().isoformat())[call_chance.HY_YIELD].on_or_before(day)
        return x[1] if x and (day - dt.date.fromisoformat(str(x[0])[:10])).days < 30 else None
    except Exception:                                    # noqa: BLE001  (not known: the estimate's own table)
        return None


def pu_market(b: dict, docs: list = ()):
    """The price, yield and call likelihood at the pitch and now. (Market, odds at the pitch, odds now) or None."""
    if not (b["coupon"] and b["maturity"] and b["pitch_date"] and b["pitch_price"]):
        st.caption("Enter the coupon, maturity year, date and price of the pitch to see the price, yield and call "
                   "likelihood since then.")
        return None
    m = pupdate.market_change(b["coupon"], b["maturity"], b["calls"], b["pitch_date"], b["pitch_price"],
                              b["price_now"], today=b["price_day"],
                              treasuries_now={} if b["price_day"] else pu_treasuries())
    before = pupdate.call_odds(b["coupon"], b["maturity"], m.calls, m.pitch, m.pitch_date, pu_hy_yield(m.pitch_date))
    after = pupdate.call_odds(b["coupon"], b["maturity"], m.calls, m.now, m.today, pu_hy_yield(m.today)) if m.now else before
    after = pupdate.announced(after, b["coupon"], b["maturity"], docs)
    if after.notice:
        st.warning(md(f"This bond is being redeemed, or part of it was. {after.reasons[0]}"))
    st.markdown("**Price, yield and call likelihood**")
    from engine import portfolio as _pf
    unpriced = "Not judged" if not m.calls and _pf.FIRST_CALL.search(b["calls"] or "") else ""

    def yl(y, attr):
        return "n.a." if y is None else f"{getattr(y, attr) * 100:.2f}%"
    rows = [R("Clean price", [C(f"{m.pitch.clean:.2f}" if m.pitch else "n.a."),
                              C(f"{m.now.clean:.2f}" if m.now else "enter it above"),
                              C(f"{m.price_change:+.2f} pts" if m.price_change is not None else "",
                                flags.GREEN if (m.price_change or 0) > 0 else flags.RED if (m.price_change or 0) < 0
                                else "")]),
            R("Yield to maturity", [C(yl(m.pitch, "ytm")), C(yl(m.now, "ytm")),
                                    C(f"{m.ytm_change_bp:+.0f} bp" if m.ytm_change_bp is not None else "")]),
            R("Yield to worst", [C(yl(m.pitch, "ytw") + (f" ({m.pitch.worst})" if m.pitch else "")),
                                 C(yl(m.now, "ytw") + (f" ({m.now.worst})" if m.now else "")),
                                 C(f"{m.ytw_change_bp:+.0f} bp" if m.ytw_change_bp is not None else "")],
              hover="The lowest yield the bond can give: to maturity or to the call date the company would pick."),
            R("Call likelihood", [C(unpriced or before.words), C(unpriced or (after.words if m.now else "n.a.")),
                                  C("" if unpriced or not m.now or None in (before.year1, after.year1) or after.notice else
                                    f"{round(100 * after.year1) - round(100 * before.year1):+d} pts",
                                    flags.YELLOW if not unpriced and m.now and before.level != after.level else "")],
              hover="The chance of a call within a year, from how often bonds like it were called in 2020-2026: about 2,500 "
                    "bonds in funds' reports to SEC. Under 15% is Low, 40% or more is High.")]
    table(["At the pitch", "Now", "Change"], rows, first="", slide=False)
    for r in m.readings():
        st.markdown(md(f"- {r}"))
    if m.now and not unpriced:
        st.markdown(md(f"- {pupdate.call_reading(before, after)} " + " ".join(after.reasons)))
    if unpriced:
        st.caption("The call schedule gives the first call date but not the call prices, so the yields are to "
                   "maturity only and the call likelihood is not judged. Add the prices from the indenture "
                   "(e.g. 2029-03-01 103.188%; 2030-03-01 101.594%; 2031-03-01 100%).")
    elif not m.calls:
        st.caption("No call schedule entered: yields are to maturity only.")
    return m, before, after


def pu_pull(got: dict, b: dict, f, release, events: list) -> None:
    """Read the quarter's filing f, its earnings release and the 8-Ks since the pitch from SEC into got."""
    who = b["ticker"] or b["name"]
    got.update({"cik": b["cik"], "pitch_date": b["pitch_date"].isoformat(), "acc": f.acc, "problems": []})
    try:
        got["filing"] = sec_filings.fetch_document(b["cik"], f, who)
        got["filing_label"] = f.label()
    except (sec_filings.SecError, docs_engine.DocumentError) as e:
        got["problems"].append(f"{f.label()}: {e} Upload it on the left, under 3. The New Quarter.")
    got["release"] = None
    if release is None:
        got["problems"].append("No earnings release was found on SEC for this quarter. Upload it on the left, under 3. The New Quarter.")
    else:
        try:
            got["release"] = pupdate.release_document(b["cik"], release, who)
            if got["release"] is None:
                got["problems"].append(f"The results 8-K filed {release.filed} has no earnings release "
                                       "attached: add it on the left, under 3. The New Quarter.")
        except (sec_filings.SecError, docs_engine.DocumentError) as e:
            got["problems"].append(f"The earnings release could not be read ({e}). Upload it on the left, under 3. The New Quarter.")
    got["events"] = events
    got["event_docs"] = []
    for ev in pupdate.key_events(events):
        try:
            got["event_docs"].append(sec_filings.fetch_document(b["cik"], ev, who))
        except (sec_filings.SecError, docs_engine.DocumentError) as e:
            got["problems"].append(f"{ev.label()}: {e}")


def pu_left(quarter: dict, b: dict) -> dict:
    """What the left column pulled from SEC, only when it is this bond's company ({} otherwise)."""
    left = quarter.get("sec") or {}
    return left if left and int(left["cik"]) == int(b["cik"] or 0) else {}


def pu_left_docs(left: dict, got: dict) -> tuple:
    """(the newest 10-Q or 10-K, the other documents) pulled on the left, to read with what Step 3 read (got): not
    the release Step 3 already has, and nothing from another quarter than the one picked there."""
    every = list(left.get("tenks") or []) + list(left.get("guides") or [])
    filings = sorted([d for d in every if d.doc_type in PF_FILING_TYPES], key=lambda d: d.date or "", reverse=True)
    rest = [d for d in every if d.doc_type not in PF_FILING_TYPES]
    release = got.get("release")
    if release is not None and release.date:
        day = dt.date.fromisoformat(release.date)
        near = (day.isoformat(), (day + dt.timedelta(days=1)).isoformat())      # a presentation can follow a day later
        rest = [d for d in rest if d.date in near and d.name != release.name]
    elif got.get("filing") is not None and not got.get("newest"):
        rest = []
    older = bool(got.get("acc")) and not got.get("newest")
    return (filings[0] if filings and not older else None), rest


def pu_sec(b: dict, quarter: dict = None) -> dict:
    """Step 3: the new quarter's filing, its earnings release and the 8-Ks since the pitch, from SEC EDGAR. Read
    without a click when the left column's pull is this company's."""
    got = pu_state()
    st.markdown("**Step 3. The new quarter from SEC EDGAR**")
    if not (b["cik"] and b["pitch_date"]):
        st.caption("Pick the company and the date of the pitch first.")
        return got
    left, pulled = pu_left(quarter or {}, b), (quarter or {}).get("sec") or {}
    if pulled and not left:
        st.warning(md(f"The filings pulled on the left are {pulled.get('name') or pulled.get('ticker')}'s, so they are "
                      "not used here."))
    if got.get("cik") != b["cik"] or got.get("pitch_date") != b["pitch_date"].isoformat():
        got.clear()
    since = (b["pitch_date"] - dt.timedelta(days=PU_SINCE_DAYS)).isoformat()
    try:
        fs = pu_filings(b["cik"], since)
    except sec_filings.SecError as e:
        st.error(md(str(e)))
        return got
    pitch_iso = b["pitch_date"].isoformat()
    opts = pupdate.quarter_options(fs, pitch_iso)
    if not opts:
        st.warning("SEC lists no 10-Q or 10-K for this company. Upload it on the left, under 3. The New Quarter.")
        return got
    best, why = pupdate.quarter_filing(fs, pitch_iso)
    st.caption(md(why))
    by_acc = {f.acc: f for f in opts}
    acc = st.selectbox("The quarter to compare with the pitch", list(by_acc), format_func=lambda a: by_acc[a].label(),
                       key=f"pu_quarter_{b['cik']}")
    f = by_acc[acc]
    release = pupdate.results_8k(fs, f)
    events = pupdate.events_since(fs, pitch_iso, release)
    st.caption(md(f"Earnings release: {release.label() if release else 'none found near that filing'}. "
                  f"8-Ks since the pitch: {len(events)}."))
    if got.get("acc") and got["acc"] != acc:
        got.clear()                                    # another quarter picked: pull again
    auto = bool(left) and not got.get("acc")
    if (not left or got.get("problems")) and st.button("Pull them from SEC EDGAR", key="pu_pull", type="primary"):
        auto = True
    if auto:
        with st.spinner("Reading the filings from SEC EDGAR: about 20 seconds the first time..."):
            pu_pull(got, b, f, release, events)
    got["newest"] = acc == opts[0].acc
    for p_ in got.get("problems", []):
        st.warning(md(p_))
    for d in [got.get("filing"), got.get("release")] + list(got.get("event_docs") or []):
        if d is not None:
            st.markdown(md(f"✓ **{d.name}** ({d.page_count} pages)"))
    return got


def pu_transcript(quarter: dict):
    """Step 4: the earnings call transcript and the quarter's other documents, from the left column (4. The New
    Quarter). Returns (transcript or None, other documents for the AI)."""
    st.markdown("**Step 4. The earnings call transcript**")
    t, extra = quarter.get("transcript"), list(quarter.get("extra") or [])
    if t is not None:
        st.markdown(md(f"✓ **{t.name}** ({t.page_count} {'parts' if t.reader == docs_engine.PASTED else 'pages'})"))
    else:
        st.caption("Add it on the left, or turn web search on in your AI.")
    if extra:
        st.caption(md("Also read with them: " + ", ".join(d.name for d in extra) + "."))
    return t, extra


def pu_filing(got: dict, quarter: dict):
    """(the new quarter's 10-Q or 10-K, its label): pulled from SEC EDGAR in Step 3, else the newest one uploaded on
    the left."""
    if got.get("filing") is not None:
        return got["filing"], got.get("filing_label", "")
    ups, sec = list(quarter.get("filings") or []), quarter.get("sec_filing")
    if ups or sec is not None:
        f = ups[0] if ups else sec
        return f, f"{'10-K' if f.doc_type == '10k' else '10-Q'} {f.date or ''} ({'uploaded' if ups else 'SEC EDGAR'})" \
            .replace("  ", " ")
    return None, ""


def pu_ai(pitch_docs: list, b: dict, mk, got: dict, transcript, quarter: dict = None, extra: list = ()) -> None:
    """Step 5: the update, with the file for the AI and the reply box."""
    st.markdown("**Step 5. What changed**")
    filing, filing_label = pu_filing(got, quarter or {})
    if filing is not None and got.get("filing") is None:
        st.caption(md(f"Using the {filing.name} {'uploaded' if quarter.get('filings') else 'pulled'} on the left as the new quarter's filing (Step 3 gets SEC's "
                      "copy and the 8-Ks since the pitch)."))
    missing = [w for w, ok in (("your pitch deck or report (on the left)", pitch_docs),
                               ("the price at the pitch and the bond's terms (Step 2)", mk),
                               ("the new quarter's filing (Step 3, or a 10-Q or 10-K on the left)", filing))
               if not ok]
    if missing:
        st.caption(md("Still needed: " + "; ".join(missing) + "."))
        return
    m, before, after = mk
    bond = b["bond"] or f"{b['coupon']:.3f}% notes due {b['maturity'].year}"
    numbers = pupdate.numbers_block(bond, m, before, after)
    text = pupdate.reading_file(pitch_docs, filing, got.get("release"), transcript, got.get("events") or [],
                                got.get("event_docs") or [], numbers, extra=list(extra))
    who = re.sub(r"[^A-Za-z0-9]+", "_", b["ticker"] or b["name"] or "company").strip("_")
    with st.container(border=True):
        st.markdown(AI_LINE)
        ai_choice("quarter")
        download("Download the file", text, file_name=f"{who}_pitch_update.txt",
                 mime="text/plain", key="pu_file_dl", type="primary",
                 what="pitch and filings file for your AI", ai=True)
        if transcript is None:
            st.caption("No transcript: turn web search on.")
        st.code(pupdate.PASTE_MESSAGE, language=None, wrap_lines=True)
        reply = st.text_area("Paste the AI's reply here, then press Ctrl + Enter", key="pu_reply", height=120)
    if not (reply or "").strip():
        return
    docs_given = pitch_docs + [d for d in [filing, got.get("release"), transcript] if d is not None] \
        + list(got.get("event_docs") or []) + list(extra)
    try:
        u = pupdate.read_reply(reply, docs_given)
    except pupdate.ReplyError as e:
        st.error(md(str(e)))
        return
    pu_show_update(u, m, before, after, b, bond, filing_label)


def _pu_cell(status) -> dict:
    s = str(status or "").strip().lower()
    word = s.split()[0].rstrip(".,:;") if s else ""
    return C(s.capitalize() or "?", PU_STATUS_COLOR.get(word, ""))


def _join(*parts) -> str:
    """Sentences one after another, each ending with a full stop."""
    said = [str(p).strip() for p in parts if p and str(p).strip()]
    return " ".join(p if p.endswith((".", "!", "?")) else p + "." for p in said)


def _pu_mitigant(r: dict) -> dict:
    """What the pitch relied on, with how it looks now on a small line under it."""
    kind = str(r.get("mitigant_status") or "").strip().lower()
    now = _join("" if kind == "none" else kind.capitalize(), r.get("mitigant_now"))
    return C(r.get("mitigant") or "None", under=f"Now: {now}" if now else "")


def _pu_src(item: dict, u) -> str:
    """The pages a row's quotes come from, each with the app's check."""
    out = {}                                          # one entry per file, with its pages
    for s in item.get("sources") or []:
        if not isinstance(s, dict):
            continue
        match = next((x for x in u.sources if x.quote == str(s.get("quote") or "")), None)
        mark = "" if match is None else "✓" if match.check.startswith("found") else \
            "web" if match.check == "web" else "✗ not found"
        name = str(s.get("file") or "?").replace(" (SEC EDGAR)", "")
        page = f"p.{s.get('page') or '?'} {mark}".strip()
        pages = out.setdefault(name, [])
        if page not in pages:
            pages.append(page)
    return "; ".join(f"{name} {', '.join(pages)}" for name, pages in out.items())


def pu_show_update(u, m, before, after, b: dict, bond: str, filing_label: str) -> None:
    g = u.get
    for p_ in u.problems:
        st.warning(md(p_))
    changed = str(g("thesis_changed") or "?").lower()
    conf = g("confidence") if isinstance(g("confidence"), dict) else {}
    box = {"no": st.success, "partly": st.warning, "yes": st.error}.get(changed, st.info)
    box(md(f"**Thesis changed: {changed}.** Confidence: {conf.get('direction', '?')}. {g('headline') or ''}"))
    action, why = pupdate.opinion(u)
    if action:                                       # on screen only: the review itself holds no opinion
        st.info(md(f"**Credit Wizard's opinion: {action}.** {why}"))
    pu_review(u, m, before, after, b, bond, filing_label)
    st.markdown("#### What the Review Is Built From")
    if u.items("thesis_points"):
        table(["Now", "What the new quarter shows", "Sources"],
              [R(t.get("point", ""), [_pu_cell(t.get("status")), C(t.get("evidence", "")), C(_pu_src(t, u))])
               for t in u.items("thesis_points")], first="Thesis point", col_cls=["", "left wrap", "src"],
              slide=False)
    numbers = pupdate.key_numbers(u)
    if numbers:
        table(["At the pitch", "Now", "Quarter a year ago", "This quarter", "For us", "Sources"],
              [R(x["name"], [C(x["at_pitch"] or "–"), C(x["now"] or "–"), C(x["year_ago"] or "–"), C(x["quarter"] or "–"),
                             _pu_cell(x["reading"]) if x["reading"] else C("–"), C(_pu_src(x, u))]) for x in numbers],
              first="Key number", col_cls=["", "", "", "", "left wrap", "src"], look="fit", slide=False)
    if u.items("risks"):
        table(["Status", "What changed", "Mitigant", "Sources"],
              [R(r.get("risk", ""), [
                  _pu_cell(r.get("status")), C(_join(r.get("what_changed"), r.get("credit_impact"))),
                  _pu_mitigant(r),
                  C(_pu_src(r, u))]) for r in pupdf.risks_of(u)],
              first="Risk", col_cls=["", "left wrap", "left wrap", "src"], slide=False)
    rated = pupdate.rating_change(u)
    if u.items("deep_dive") or u.items("events") or rated:
        table(["For us", "What it means", "Sources"],
              [R(d.get("topic", ""), [C("–"), C(d.get("finding", "")), C(_pu_src(d, u))]) for d in u.items("deep_dive")]
              + [R(f"{e.get('event', '')}" + (f" ({e['date']})" if e.get("date") else ""),
                   [_pu_cell(e.get("impact")), C(e.get("why", "")), C(_pu_src(e, u))]) for e in u.items("events")]
              + ([R("Ratings", [C("–"), C(rated), C(_pu_src(u.get("rating_change") if isinstance(
                  u.get("rating_change"), dict) else {}, u))])] if rated else []),
              first="What changed", col_cls=["", "left wrap", "src"], slide=False)
    if not u.items("events"):
        st.caption("No new events since the pitch, as the AI read the filings.")
    cc = g("call_comment") if isinstance(g("call_comment"), dict) else {}
    if cc.get("what_management_said"):
        st.markdown(md(f"**Call likelihood, from management's words:** {cc['what_management_said']} "
                       f"({cc.get('effect', '')})"))
    if conf.get("why"):
        st.markdown("**What changes our confidence**\n\n" + "\n".join(f"- {md(w)}" for w in conf["why"]))
    if g("watch_next"):
        st.markdown("**Watch next quarter**\n\n" + "\n".join(f"- {md(w)}" for w in g("watch_next")))
    if g("not_found"):
        st.caption(md("The AI could not find: " + "; ".join(map(str, g("not_found"))) + "."))
    found, total = u.checked
    st.caption(f"{found} of {total} quotes found on their pages by the app (web sources are not checked).")


def pu_review(u, m, before, after, b: dict, bond: str, filing_label: str) -> None:
    """The Quarterly Review to download: Word (1-2 pages), the same as a PDF, and a plain-text memo."""
    st.markdown("#### The Quarterly Review")
    logo = st.file_uploader("Company logo for the report (.png or .jpg, optional)", type=["png", "jpg", "jpeg"],
                            key="pu_logo", help="Without one, the report shows an empty box marked Missing info.")
    header, made = pu_pdf(u, m, before, after, nice_company(b["name"], b["ticker"]) or b["ticker"], bond, ss.get("pu_cusip") or "",
                          filing_label, b["calls"], company_logo=logo.getvalue() if logo else None)
    who = re.sub(r"[^A-Za-z0-9]+", "_", b["ticker"] or b["name"] or "company").strip("_")
    c1, c2, c3 = st.columns(3)
    said = (header, made.sections)
    word = pu_word(header, made)
    if word is not None:
        download("Download Word (.docx)", word, file_name=f"{who}_quarterly_review.docx",
                 mime=report_docx.MIME, key="pu_docx_dl", type="primary", width="stretch", what="Quarterly Review",
                 content=said, where=c1)
    download("Download PDF", made.pdf, file_name=f"{who}_quarterly_review.pdf", mime="application/pdf",
             key="pu_pdf_dl", width="stretch", what="Quarterly Review", content=said, where=c2)
    memo = pupdate.memo(u, m, before, after, nice_company(b["name"], b["ticker"]) or b["ticker"], bond, filing_label)
    download("Download memo", memo, file_name=f"{who}_quarterly_review.txt", mime="text/plain",
             key="pu_memo_dl", width="stretch", what="Quarterly Review memo", where=c3)
    if not made.fits:
        st.caption(f"The review needed {made.pages} pages even at its shortest.")


def pu_pdf(*args, **kw) -> tuple:
    """(Header, the PDF), made once per content (a rerun that changes nothing reuses it)."""
    key = redownload.signature((dt.date.today(), args, kw))
    got = ss.get("pu_pdf_made")
    if not got or got[0] != key:
        with st.spinner("Writing the Quarterly Review: about 5 seconds..."):
            got = ss["pu_pdf_made"] = (key, *pupdf.make(*args, **kw))
    return got[1], got[2]


def pu_word(header, made):
    """The same update as a Word file, made once per PDF (None if it fails, so the PDF download still works)."""
    got = ss.get("pu_docx_made")
    if got and got[0] is made:
        return got[1]
    try:
        data = pupdf.word(header, made)
    except Exception as e:                          # noqa: BLE001  (no Word file: the PDF still works)
        st.caption(f"No Word copy here ({plain_reason(e)}); the PDF has the report.")
        return None
    ss["pu_docx_made"] = (made, data)
    return data


def show_pitch_update(holdings: list = (), pitch_docs: list = (), quarter: dict = None) -> None:
    """The tab. pitch_docs and quarter come from the left column (ui/portfolio.py: 2. Your Pitch, 3. The New
    Quarter)."""
    quarter = quarter or {}
    pitch_docs = pu_pitch_documents(list(holdings), list(pitch_docs or []))
    b = pu_bond_inputs(pupdate.pitch_date_guess(pitch_docs), pitch_docs)
    spot = st.container()                            # above Step 3, which reads the filings it needs
    got = pu_sec(b, quarter)
    with spot:
        mk = pu_market(b, [d for d in [got.get("filing"), got.get("release"), *(got.get("event_docs") or [])] if d])
    sec_filing, sec_rest = pu_left_docs(pu_left(quarter, b), got)
    quarter = {**quarter, "sec_filing": sec_filing, "extra": list(quarter.get("extra") or []) + sec_rest}
    transcript, extra = pu_transcript(quarter)
    pu_ai(pitch_docs, b, mk, got, transcript, quarter, extra)
