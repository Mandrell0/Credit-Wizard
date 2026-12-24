"""The "Build Quarterly Portfolio Management Report" tab of the portfolio function (engine/pitch_update.py and
engine/pitch_update_pdf.py, on the pitch report's page engine/report_pdf.py).

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations

from engine import bond_math
from engine import finra
from engine import pitch_update as pupdate
from engine import pitch_update_pdf as pupdf
from engine import report_docx


PITCH_UPDATE_PURPOSE = """**Quarterly Portfolio Management Report**

After the company reports a new quarter, see how your pitch's argument has changed. Upload your pitch deck and
pitch report on the left (3. Your Pitch), and the app gets the new quarter's 10-Q (or the 10-K when the quarter ends
the fiscal year), its earnings release and the 8-Ks filed since the pitch from SEC EDGAR. Add the earnings call
transcript on the left (4. The New Quarter: it is not filed with SEC), with the investor presentation or the 10-Q
itself if you have them.

- **Price, yield and call likelihood** since the pitch, worked out by the app from the prices you give it.
- **One file for your AI chat** (free): it compares the pitch with the new quarter and says which reasons got
  stronger or weaker, which risks grew or were mitigated, what new events mean for the bond, whether the thesis
  still holds and what changes your confidence. Every claim comes with a page and a quote, and the app looks each
  quote up.

The update downloads as a 2-page PDF in the pitch report's format (Virginia Tech colours, two columns, page
numbers), as the same report in Word (.docx) to edit, and as a plain-text memo. A suggestion only: the team decides."""

PU_SINCE_DAYS = 400               # how far before the pitch the SEC list reaches (to find the pitch's own filing)
PU_STATUS_COLOR = {"stronger": "green", "holds": "green", "weaker": "yellow", "broken": "red",
                   "new": "red", "worse": "red", "unchanged": "", "mitigated": "green", "resolved": "green",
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
    ss["pu_company_q"] = p.ticker or p.company
    ss["pu_bond"] = p.bond
    ss["pu_coupon"] = p.coupon
    ss["pu_maturity"] = p.maturity
    ss["pu_calls"] = p.calls
    ss["pu_cusip"] = p.cusip
    if p.purchase_date:
        ss["pu_pitch_date"] = p.purchase_date
        ss["pu_date_guess"] = "set"
    ss["pu_pitch_price"] = p.purchase_price
    now = p.price
    known = (ss.get("pf_now_prices") or {}).get((p.cusip or "")[:8]) if now is None else None
    if known:                                        # the price the portfolio tabs use (price file, FINRA, example)
        now = known[0]
    ss["pu_price_now"] = now
    ss["pu_price_from"] = (now, known[1]) if known else None


def pu_pitch_documents(holdings: list, pitch_docs: list) -> list:
    """Step 1: the team's own pitch deck and report, uploaded in the left column (3. Your Pitch)."""
    st.markdown("**Step 1. Your pitch**")
    if pitch_docs:
        st.markdown("\n".join(md(f"- ✓ **{d.name}** ({d.page_count} "
                                  f"{'slides' if d.doc_type == 'pitch_deck' else 'pages'})") for d in pitch_docs))
    else:
        st.info("Upload your pitch deck (.pptx) and pitch report (.pdf) on the left, under 3. Your Pitch.")
    if holdings:
        labels = {i: h.label for i, h in enumerate(holdings)}
        pick = st.selectbox("Fill in from the holdings sheet (optional)", [None] + list(labels), key="pu_holding",
                            format_func=lambda i: "Pick a bond" if i is None else labels[i])
        if pick is not None:
            st.button("Fill in", key="pu_fill", on_click=pu_fill_from_holding, args=(holdings[pick],),
                      help="Fills the company, bond terms, CUSIP and the purchase date and price (as the pitch's) "
                           "from the sheet.")
    return list(pitch_docs)


def pu_bond_inputs(guess: str | None) -> dict:
    """Step 2: the company and the bond's terms, the pitch's date and price, and today's price."""
    st.markdown("**Step 2. The company and the bond**")
    out = {"cik": 0, "ticker": "", "name": ""}
    sec_hint("pu_company_q")
    q = st.text_input("Ticker or company name (as SEC lists it)", key="pu_company_q", placeholder="e.g. a ticker")
    if q.strip():
        rows = sec_company_list()
        hits = sec_facts.find(q, rows)
        if hits:
            pick = st.selectbox("Company", hits, format_func=lambda r: f"{r[0]}: {r[1]}", key="pu_company_pick")
            out["ticker"], out["name"], out["cik"] = pick[0], pick[1], int(pick[2])
        else:
            st.caption(sec_miss(rows))
    c1, c2, c3 = st.columns(3)
    out["bond"] = c1.text_input("Bond", key="pu_bond", placeholder="e.g. 7.125% senior notes due 2031")
    out["coupon"] = c2.number_input("Coupon (%)", min_value=0.0, max_value=25.0, value=None, step=0.125,
                                    format="%.3f", key="pu_coupon")
    out["maturity"] = c3.date_input("Maturity", value=None, key="pu_maturity", min_value=dt.date(2000, 1, 1),
                                    max_value=dt.date(2075, 12, 31))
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
                                         step=0.125, format="%.3f", key="pu_pitch_price")
    out["price_now"], out["price_note"] = pu_price_now(ss.get("pu_cusip") or "")
    return out


def pu_price_now(cusip: str) -> tuple:
    """Today's price: typed in, from a price file, or from FINRA (TRACE) when its keys are set."""
    c1, c2 = st.columns(2)
    typed = c1.number_input("Clean price now", min_value=0.0, max_value=250.0, value=None, step=0.125,
                            format="%.3f", key="pu_price_now", help="Typed in, or from a price file or FINRA below.")
    if typed is not None:
        came = ss.get("pu_price_from")
        if came and came[0] == typed:
            c1.caption(md(f"From the holdings' prices ({came[1]}), as on Manage the Portfolio."))
            return typed, came[1]
        return typed, "typed in"
    up = c2.file_uploader("Or a price file (.csv or .xlsx with a date and a price column)", type=["csv", "xlsx"], key="pu_price_file")
    pts = []
    if up is not None:
        try:
            pts = bond_math.read_price_file(up.getvalue(), up.name, cusip)
        except bond_math.PriceFileProblem as e:
            st.warning(md(f"The price file could not be read: {e}."))
    if finra.enabled():
        cus = st.text_input("CUSIP (for FINRA)", key="pu_cusip")
        if st.button("Get recent trades from FINRA (TRACE)", key="pu_finra", disabled=not cus.strip()):
            got, msg = finra.fetch_trades(cus.strip(), days=30)
            ss["pu_finra_points"] = got
            if msg:
                st.caption(msg)
        pts = pts or ss.get("pu_finra_points") or []
    if not pts:
        return None, ""
    last, vwap = bond_math.latest(pts)
    price = vwap or last.price
    st.caption(md(f"Last trade {last.price:.2f} on {last.day} ({last.source or 'price file'})"
                  + (f"; size-weighted price of its last 5 days {vwap:.2f}" if vwap else "") + f": using {price:.2f}."))
    return price, f"last trade {last.day}"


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


def pu_market(b: dict):
    """The price, yield and call likelihood at the pitch and now. (Market, odds at the pitch, odds now) or None."""
    if not (b["coupon"] and b["maturity"] and b["pitch_date"] and b["pitch_price"]):
        st.caption("Enter the coupon, maturity, date and price of the pitch to see the price, yield and call "
                   "likelihood since then.")
        return None
    m = pupdate.market_change(b["coupon"], b["maturity"], b["calls"], b["pitch_date"], b["pitch_price"],
                              b["price_now"], treasuries_now=pu_treasuries())
    before = pupdate.call_odds(b["coupon"], b["maturity"], m.calls, m.pitch, m.pitch_date)
    after = pupdate.call_odds(b["coupon"], b["maturity"], m.calls, m.now, m.today) if m.now else before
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
            R("Call likelihood", [C(unpriced or before.level), C(unpriced or (after.level if m.now else "n.a.")),
                                  C("" if unpriced or not m.now or before.level == after.level else "changed",
                                    flags.YELLOW if not unpriced and m.now and before.level != after.level else "")],
              hover="An estimate: the bond's own yield stands in for what the company would pay on new debt.")]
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


def pu_sec(b: dict) -> dict:
    """Step 3: the new quarter's filing, its earnings release and the 8-Ks since the pitch, from SEC EDGAR."""
    got = pu_state()
    st.markdown("**Step 3. The new quarter from SEC EDGAR**")
    if not (b["cik"] and b["pitch_date"]):
        st.caption("Pick the company and the date of the pitch first.")
        return got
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
        st.warning("SEC lists no 10-Q or 10-K for this company.")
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
    if st.button("Pull them from SEC EDGAR", key="pu_pull", type="primary"):
        who = b["ticker"] or b["name"]
        with st.spinner("Reading the filings from SEC EDGAR: about 20 seconds the first time..."):
            got.update({"cik": b["cik"], "pitch_date": pitch_iso, "acc": acc, "problems": []})
            try:
                got["filing"] = sec_filings.fetch_document(b["cik"], f, who)
                got["filing_label"] = f.label()
            except (sec_filings.SecError, docs_engine.DocumentError) as e:
                got["problems"].append(f"{f.label()}: {e}")
            got["release"] = None
            if release is not None:
                try:
                    got["release"] = pupdate.release_document(b["cik"], release, who)
                    if got["release"] is None:
                        got["problems"].append(f"The results 8-K filed {release.filed} has no earnings release "
                                               "attached: add it on the left, under 4. The New Quarter.")
                except (sec_filings.SecError, docs_engine.DocumentError) as e:
                    got["problems"].append(f"The earnings release could not be read ({e}).")
            got["events"] = events
            got["event_docs"] = []
            for ev in pupdate.key_events(events):
                try:
                    got["event_docs"].append(sec_filings.fetch_document(b["cik"], ev, who))
                except (sec_filings.SecError, docs_engine.DocumentError) as e:
                    got["problems"].append(f"{ev.label()}: {e}")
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
        st.caption("Earnings calls are not filed with SEC. Upload the transcript as a PDF or paste its text on the "
                   "left, under 4. The New Quarter. Without one, the AI file asks your AI to find it on the web (turn "
                   "web search on).")
    if extra:
        st.caption(md("Also read with them: " + ", ".join(d.name for d in extra) + "."))
    return t, extra


def pu_filing(got: dict, quarter: dict):
    """(the new quarter's 10-Q or 10-K, its label): pulled from SEC EDGAR in Step 3, else the newest one uploaded on
    the left."""
    if got.get("filing") is not None:
        return got["filing"], got.get("filing_label", "")
    ups = list(quarter.get("filings") or [])
    if ups:
        f = ups[0]
        return f, f"{'10-K' if f.doc_type == '10k' else '10-Q'} {f.date or ''} (uploaded)".replace("  ", " ")
    return None, ""


def pu_ai(pitch_docs: list, b: dict, mk, got: dict, transcript, quarter: dict = None, extra: list = ()) -> None:
    """Step 5: the AI file, the reply box and the update."""
    st.markdown("**Step 5. Ask your AI what changed**")
    filing, filing_label = pu_filing(got, quarter or {})
    if filing is not None and got.get("filing") is None:
        st.caption(md(f"Using the {filing.name} uploaded on the left as the new quarter's filing (pull it from SEC "
                      "EDGAR in Step 3 to use SEC's copy and the 8-Ks since the pitch)."))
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
    st.download_button("Download the file for your AI (.txt)", text, file_name=f"{who}_pitch_update.txt",
                       mime="text/plain", key="pu_file_dl", type="primary")
    st.caption(f"About {len(text) // 4000:,}k tokens. Attach it in your AI chat (Claude preferred; web search on if "
               "there is no transcript) and send this message:")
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
    s = str(status or "").lower()
    word = s.split()[0] if s else ""
    return C(s.capitalize() or "?", PU_STATUS_COLOR.get(word, ""))


def _pu_src(item: dict, u) -> str:
    """The pages a row's quotes come from, each with the app's check."""
    out = []
    for s in item.get("sources") or []:
        if not isinstance(s, dict):
            continue
        match = next((x for x in u.sources if x.quote == str(s.get("quote") or "")), None)
        mark = "" if match is None else "✓" if match.check.startswith("found") else \
            "web" if match.check == "web" else "✗ not found"
        out.append(f"{s.get('file', '?')} p.{s.get('page') or '?'} {mark}".strip())
    return "; ".join(out)


def pu_show_update(u, m, before, after, b: dict, bond: str, filing_label: str) -> None:
    g = u.get
    for p_ in u.problems:
        st.warning(md(p_))
    changed = str(g("thesis_changed") or "?").lower()
    conf = g("confidence") if isinstance(g("confidence"), dict) else {}
    box = {"no": st.success, "partly": st.warning, "yes": st.error}.get(changed, st.info)
    box(md(f"**Thesis changed: {changed}.** Confidence: {conf.get('direction', '?')}. {g('headline') or ''}"))
    chk = g("call_check") if isinstance(g("call_check"), dict) else {}
    if chk:
        st.markdown(md(f"**Does the {g('pitch_call') or 'pitch'} call still fit?** "
                       f"{'Yes' if chk.get('still_fits') else 'No'}: suggested {chk.get('suggested', '?')}. "
                       f"{chk.get('why', '')}"))
    if u.items("thesis_points"):
        table(["Now", "What the new quarter shows", "Sources"],
              [R(t.get("point", ""), [_pu_cell(t.get("status")), C(t.get("evidence", "")), C(_pu_src(t, u))])
               for t in u.items("thesis_points")], first="Thesis point", col_cls=["", "left wrap", "left wrap"],
              slide=False)
    if u.items("metrics"):
        table(["At the pitch", "Now", "For us", "Sources"],
              [R(x.get("name", ""), [C(x.get("at_pitch", "")), C(x.get("now", "")), _pu_cell(x.get("reading")),
                                     C(_pu_src(x, u))]) for x in u.items("metrics")],
              first="Key number", col_cls=["", "", "left wrap", "left wrap"], slide=False)
    if u.items("risks"):
        table(["Status", "What changed", "What it means for repayment", "Sources"],
              [R(r.get("risk", ""), [_pu_cell(r.get("status")), C(r.get("what_changed", "")),
                                     C(r.get("credit_impact", "")), C(_pu_src(r, u))]) for r in u.items("risks")],
              first="Risk", col_cls=["", "left wrap", "left wrap", "left wrap"], slide=False)
    if u.items("events"):
        table(["Date", "For us", "Why", "Sources"],
              [R(e.get("event", ""), [C(e.get("date", "")), _pu_cell(e.get("impact")), C(e.get("why", "")),
                                      C(_pu_src(e, u))]) for e in u.items("events")],
              first="New event", col_cls=["", "", "left wrap", "left wrap"], slide=False)
    else:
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
    st.markdown("#### The 2-Page Report")
    logo = st.file_uploader("Company logo for the report (.png or .jpg, optional)", type=["png", "jpg", "jpeg"],
                            key="pu_logo", help="Without one, the report shows an empty box marked Missing info.")
    header, sections = pupdf.report(u, m, before, after, b["name"] or b["ticker"], bond, ss.get("pu_cusip") or "",
                                    filing_label, b["calls"], company_logo=logo.getvalue() if logo else None)
    made = pu_pdf(header, sections)
    who = re.sub(r"[^A-Za-z0-9]+", "_", b["ticker"] or b["name"] or "company").strip("_")
    c1, c2, c3 = st.columns(3)
    c1.download_button("Download the 2-page report (.pdf)", made.pdf, file_name=f"{who}_quarterly_update.pdf",
                       mime="application/pdf", key="pu_pdf_dl", type="primary", width="stretch")
    word = pu_word(header, made)
    if word is not None:
        c2.download_button("Download as Word (.docx)", word, file_name=f"{who}_quarterly_update.docx",
                           mime=report_docx.MIME, key="pu_docx_dl", width="stretch",
                           help="The same report as an editable Word document. Word does not squeeze it to two "
                                "pages, so it may run a little longer than the PDF.")
    memo = pupdate.memo(u, m, before, after, b["name"] or b["ticker"], bond, filing_label)
    c3.download_button("Download the memo (.txt)", memo, file_name=f"{who}_quarterly_update.txt",
                       mime="text/plain", key="pu_memo_dl", width="stretch")
    if not made.fits:
        st.caption(f"The report needed {made.pages} pages even at the smallest type; the last sections were cut.")


def pu_pdf(header, sections):
    """The PDF, made once per content (a rerun that changes nothing reuses it)."""
    key = repr((header, [(s.title, s.paragraphs) for s in sections]))
    got = ss.get("pu_pdf_made")
    if got and got[0] == key:
        return got[1]
    made = pupdf.render(header, sections)
    ss["pu_pdf_made"] = (key, made)
    return made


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
    """The tab. pitch_docs and quarter come from the left column (ui/portfolio.py: 3. Your Pitch, 4. The New
    Quarter)."""
    quarter = quarter or {}
    st.markdown(PITCH_UPDATE_PURPOSE)
    pitch_docs = pu_pitch_documents(list(holdings), list(pitch_docs or []))
    b = pu_bond_inputs(pupdate.pitch_date_guess(pitch_docs))
    mk = pu_market(b)
    got = pu_sec(b)
    transcript, extra = pu_transcript(quarter)
    pu_ai(pitch_docs, b, mk, got, transcript, quarter, extra)
