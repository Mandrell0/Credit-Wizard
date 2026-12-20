"""Credit Wizard screens: closest competitors and their KPIs.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# ----------------------------------------------------------------------------------------- closest competitors
PEER_TICKERS_HELP = ("Tickers of the competitors to compare, separated by commas. The app suggests listed companies "
                     "with the same SEC industry code and the closest revenue; SEC's codes are broad, so swap in the "
                     "real competitors (for example from Bloomberg's peer list). The list is remembered for this "
                     "company.")
KPI_STEPS = """Operating KPIs (volumes, prices per unit, same-store sales...) are not in SEC's tagged numbers, so your
AI reads them from each company's latest **earnings release** and **10-Q** (taken from SEC EDGAR here). **All the
files go in one chat:**

1. **Download each company's file** below (the pages most likely to report the KPIs, with instructions for the AI).
2. **Start one new conversation** with your AI (Claude preferred), **attach all the files**, and send the message below.
3. The AI answers **one file at a time**. Copy each answer into that company's box and press **Check the reply**.
   Then type **next** in the chat for the next file.

Every number must be in its quote and every quote on its page; anything that can't be checked shows as **n/d**,
never a guess. Each company keeps its own units (e.g. pounds per day vs. tons per workday)."""


@st.cache_data(ttl=86400, show_spinner=False, max_entries=24)
def competitor_filings(cik: int, label: str, industry: str):
    """The pages of the company's latest earnings release and 10-Q (or 10-K) for the AI, or None."""
    return peers_engine.document(label, peers_engine.latest_filings(cik),
                                 peers_engine.operating_kpis(industry or None))


def check_kpi_reply(doc, label: str, tag: str) -> None:
    try:
        answer = peers_engine.parse_reply(ss.get(f"kpi_paste_{tag}", ""), peers_engine.file_name(label))
    except segs.ReplyError as e:
        ss[f"kpi_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"kpi_err_{tag}", None)
    peers_engine.save_reading(SEG_CACHE, doc.fingerprint, answer)


def forget_kpi_reply(doc, tag: str) -> None:
    peers_engine.forget_reading(SEG_CACHE, doc.fingerprint)
    ss.pop(f"kpi_paste_{tag}", None)


def competitor_kpis(companies: list, heads: list, industry, short: list = None) -> None:
    """The industry's operating KPIs for each company, read by the user's AI and checked against the filings.
    short: the tickers for the table's column headings (full names stay in the AI's files)."""
    kpis = peers_engine.operating_kpis(industry)
    st.markdown(md(KPI_STEPS))
    st.caption("KPIs looked for: " + "; ".join(label for _, label, _ in kpis) + ".")
    if not st.checkbox("Get each company's latest earnings release and 10-Q from SEC EDGAR", key="peer_kpi_on"):
        return
    st.markdown("**The message to send once, with all the files attached**")
    st.code(guide_engine.PASTE_MESSAGE, language=None, wrap_lines=True)
    st.caption("Then, for each next file, just type: next")
    readings, problems = {}, []
    for (t, name, cik), label in zip(companies, heads):
        with st.spinner(f"Getting {name}'s latest earnings release and 10-Q from SEC EDGAR..."):
            try:
                doc = competitor_filings(int(cik), label, industry or "")
            except Exception:                            # noqa: BLE001  (SEC unreachable: say so, carry on)
                doc = None
        with st.container(border=True):
            st.markdown(f"**{esc(label)}**")
            if doc is None:
                st.caption("No 10-Q, 10-K or earnings release could be found on SEC EDGAR for this company.")
                continue
            tag = doc.fingerprint[:12]
            saved = peers_engine.load_reading(SEG_CACHE, doc.fingerprint)
            if saved is not None:
                got = peers_engine.check_reading(saved, doc, kpis)
                readings[label] = got
                ok = sum(1 for k in got if k.ok)
                c1, c2 = st.columns([3, 1])
                c1.caption(f"✓ Read: {ok} of {len(kpis)} KPIs checked against the filings "
                           f"({', '.join(sorted(set(doc.sources.values())))}).")
                c2.button("Read again", key=f"kpi_forget_{tag}", on_click=forget_kpi_reply, args=(doc, tag))
                problems += [f"{label}: {k.label} is not shown ({k.problem})." for k in got if not k.ok]
                continue
            c1, c2 = st.columns([1, 2])
            text = peers_engine.reading_file(label, doc, kpis)
            c1.download_button("(1) Download this company's file", text, key=f"kpi_dl_{tag}", mime="text/plain",
                               file_name=peers_engine.file_name(label))
            c1.caption(f"{len(doc.pages)} pages from {', '.join(sorted(set(doc.sources.values())))}, about "
                       f"{len(text) // 4:,} tokens.")
            c2.text_area("(3) Paste the AI's answer for this company here", key=f"kpi_paste_{tag}", height=110,
                         placeholder='The reply starts with {"file": ...')
            c2.button("Check the reply", key=f"kpi_check_{tag}", on_click=check_kpi_reply, args=(doc, label, tag))
            if ss.get(f"kpi_err_{tag}"):
                errs, fix = ss[f"kpi_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in errs)))
                c2.caption("Send this in the same chat, then paste the new answer:")
                c2.code(fix, language=None, wrap_lines=True)
    if readings:
        cols, rows = peers_engine.kpi_table(heads, readings, kpis)
        cols = [dict(zip(heads, short or heads)).get(c, c) for c in cols]
        table(cols, [R(label, cells) for label, cells in rows], first="Operating KPI (latest period)")
        st.caption("n/d: not reported in the pages read, not read yet, or the AI's number could not be found in "
                   "its quote. Each number is for the period in brackets, in the company's own units.")
        for p in problems:
            st.caption(p)


@st.cache_data(ttl=86400, show_spinner=False, max_entries=16)
def competitor_suggestions(cik: int, ticker: str) -> list:
    """[(ticker, name, cik)]: listed companies in the same SEC industry with the closest revenue (a transport
    company filed under the vague 'transportation services' code is matched with the trucking companies)."""
    b, _, _ = premake_company(cik, ticker)
    if b is None:
        return []
    rev = (b.hist["revenue"].get(mbuild._cols(b.years)[-1]) or 0.0) * 1000.0
    revs = deck_premake.revenues(deck_premake.frame_year(b.years[-1]))
    return deck_premake.peer_candidates(cik, rev, sec_company_list(), revs, most=8,
                                        sic=peers_engine.peer_sic(deck_premake.sic_of(cik)))


def peer_name(name: str) -> str:
    """A company's name as SEC lists it, with ALL-CAPS names put in normal capitals ('LANDSTAR SYSTEM, INC.'
    becomes 'Landstar System, Inc.')."""
    return name.title() if name.isupper() else name


def show_competitors(terms) -> None:
    section("Closest competitors", [],
            intro="The company next to its closest competitors over the last 12 months, worked out the same way "
                  "for every company from its own SEC filings, with where the company ranks. The industry's "
                  "operating KPIs are read by your AI below. Bond yields, spreads and ratings stay with Bloomberg.")
    rows = sec_company_list()
    found = sec_facts.find(terms.company, rows) if rows and terms.company else []
    if not found:
        note(f"'{terms.company}' was not found on SEC EDGAR (only US-listed companies file there), so its "
             "competitors can't be compared here.", small=True)
        return
    ticker, name, cik = found[0]
    if not st.checkbox("Compare it with its closest competitors", key="peer_on"):
        st.caption("Tick to get the last 12 months for the company and its closest competitors from SEC EDGAR "
                   "(the first time takes about a minute).")
        return
    with st.spinner("Getting the company's 10-K and 10-Q numbers from SEC EDGAR..."):
        own, msg, suggested = premake_company(int(cik), ticker)
    if own is None:
        st.warning(md(msg))
        return
    suggested = competitor_suggestions(int(cik), ticker) or suggested
    key = f"peer_tickers_{cik}"
    default = ", ".join(t for t, *_ in suggested[:peers_engine.PEERS])
    if key not in ss:
        ss[key] = ", ".join(peers_engine.saved_list(cik) or []) or default
    typed = st.text_input("Competitors (tickers, separated by commas)", key=key, help=PEER_TICKERS_HELP)
    by_ticker = {str(r[0]).upper(): r for r in rows}
    chosen, unknown = [], []
    for t in dict.fromkeys(x.upper() for x in re.split(r"[,;\s]+", typed) if x):
        if t == str(ticker).upper():
            continue
        (chosen.append(tuple(by_ticker[t])) if t in by_ticker else unknown.append(t))
    if unknown:
        st.warning(md("Not on SEC's list of US-listed companies: " + ", ".join(unknown) + ". Check the tickers."))
    if chosen and typed != default and [c[0] for c in chosen] != (peers_engine.saved_list(cik) or []):
        peers_engine.save_list(cik, [c[0] for c in chosen])        # only a list the user changed is remembered
    if suggested:
        st.caption("Suggested by SEC industry code and revenue: " +
                   ", ".join(f"{n} ({t})" for t, n, _ in suggested[:8]) + ".")
    if not chosen:
        note("Type at least one competitor's ticker.", small=True)
        return
    with st.spinner("Getting the competitors' 10-K and 10-Q numbers from SEC EDGAR..."):
        builds, problems = premake_peers(int(cik), ticker, tuple(chosen))
    for p in problems:
        st.warning(md(p))
    industry = peers_engine.industry_of(deck_premake.sic_of(cik))
    figs = [peers_engine.figures(own)] + [peers_engine.figures(b) for b in builds]
    heads, out = peers_engine.table(figs, industry)
    with st.expander("Add ratings (typed in from Bloomberg)"):
        rcols = st.columns(len(figs))
        ratings = [c.text_input(f.ticker or f.company, key=f"peer_rating_{f.ticker or f.company}",
                                placeholder="e.g. Ba1/BB+") for c, f in zip(rcols, figs)]
    lines = [R(label, cells + [C(rank)]) for label, cells, rank in out]
    if any(r.strip() for r in ratings):
        lines.insert(1, R("Ratings (Moody's / S&P), typed in", [r.strip() or "n.a." for r in ratings] + [""]))
    short = [f.ticker or f.company for f in figs]            # tickers as headings, so the table fits its box
    table(short + [f"Where {figs[0].ticker or 'it'} ranks"], lines, first="")
    names = "; ".join(f"{t}: {peer_name(f.company)}" for t, f in zip(short, figs) if t != f.company)
    if names:
        st.caption(names if names.endswith(".") else names + ".")
    for f in figs:
        for n in f.notes:
            st.caption(f"{f.company}: {n}")
    st.caption(" ".join(peers_engine.NOTES))
    lev = next((rank for label, _, rank in out if label.startswith("Net debt")), "")
    comment(([f"{figs[0].company} is {lev} on net leverage among the {len(figs)} companies compared."] if lev
             else []) + [peers_engine.NOTES[0]])
    companies = [(ticker, name, cik)] + [c for c in chosen if any(b.ticker == c[0] for b in builds)]
    with st.expander(f"Industry KPIs ({industry or 'general'}): read by your AI from each company's latest filings"):
        competitor_kpis(companies, heads, industry, short)


SP_RECOVERY, HIST_RECOVERY, SP_PUBLISHED = "sp", "historical", "sp_published"


def published_recovery(sp: dict) -> tuple | None:
    """(recovery %, where it comes from) for S&P's published recovery on our bond: the % typed in, else the middle
    of the grade's band; None when neither is entered."""
    pub = (sp or {}).get("published", {})
    p, grade = pub.get("unsecured_recovery_pct"), pub.get("unsecured_recovery_grade")
    if p is not None:
        return float(p), f"S&P's published recovery for our bond ({float(p):.0f}%, grade '{grade}')"
    mid = rec.grade_mid(grade) if grade not in (None, "", "n.a.") else None
    if mid is None:
        return None
    return mid, (f"the middle of S&P's '{grade}' recovery grade ({grade_range(grade)}): only the grade was "
                 "entered, so type S&P's % above for its exact number")


def show_expected_loss(result, terms, sp=None) -> None:
    s = result.scenarios[0]
    section("Expected loss and market-implied default", [], estimate=True,
            intro="Expected loss: the chance of default × the share we would lose. Market-implied default: the "
                  "chance of default the bond's spread is paying us for. If the market's number is higher than "
                  "Bloomberg's, the market may be overpricing the risk, which supports a buy.")
    a1, a2, a3 = st.columns([2, 2, 3])
    a1.number_input("Input default rate from Bloomberg DRSK (%)", value=None, min_value=0.0, max_value=100.0,
                    step=0.1, format="%.2f", key="drsk", placeholder="e.g. 1.50",
                    help="Where: Bloomberg DRSK <GO>, 1-year default probability.")
    a2.number_input("Our bond's yield to worst (%)", value=None, min_value=0.0, max_value=50.0, step=0.05,
                    format="%.3f", key="our_ytw", placeholder="e.g. 8.40",
                    help="Where: Bloomberg YAS on our bond → Yield to worst. Leave empty to use the coupon.")
    a2.markdown("<div class='note small'>Bloomberg YAS (yield to worst). Empty: the coupon is used.</div>",
                unsafe_allow_html=True)
    with a3:
        st.markdown("<div class='note small'><b>Optional:</b> different time frame from Bloomberg? (e.g. DRSK "
                    "5-year). Used for the chance of default until maturity instead of the 1-year rate.</div>",
                    unsafe_allow_html=True)
        b1, b2 = st.columns(2)
        b1.number_input("Default probability (%)", value=None, min_value=0.0, max_value=100.0, step=0.1,
                        format="%.2f", key="drsk_other", placeholder="e.g. 6.00",
                        help="Where: Bloomberg DRSK <GO>, the default probability for a longer time frame.")
        b2.number_input("Over how many years", value=None, min_value=0.5, max_value=30.0, step=1.0,
                        format="%.1f", key="drsk_other_years", placeholder="e.g. 5",
                        help="The time frame that default probability covers.")
    sp_pct = s.recovery[0].recovery_pct if s.recovery else None
    published = published_recovery(sp)
    options = [SP_RECOVERY, SP_PUBLISHED, HIST_RECOVERY] if published else [SP_RECOVERY, HIST_RECOVERY]
    if ss.get("el_recovery") not in options:        # S&P's numbers were cleared: back to the app's estimate
        ss["el_recovery"] = SP_RECOVERY
    labels = {SP_RECOVERY: f"S&P method ({sp_pct:.1f}%)" if sp_pct is not None else "S&P method",
              SP_PUBLISHED: f"S&P published ({published[0]:.0f}%)" if published else "S&P published",
              HIST_RECOVERY: f"Historical average ({dh.HIST_RECOVERY_PCT:.0f}%)"}
    pick = st.radio(
        "Recovery to use", options, key="el_recovery", horizontal=True, format_func=labels.get,
        help="How much of the bond we get back if the company defaults. S&P method: the app's own estimate, "
             "today's recovery from the section above (S&P's stressed default, with all secured debt and priority "
             "claims paid first). S&P published: the recovery S&P itself gives our bond, as typed in the Recovery "
             "section (shown once entered). "
             f"Historical average: about {dh.HIST_RECOVERY_PCT:.0f}%, what senior unsecured bonds have recovered "
             "on average.")
    el = s.expected_loss
    use = {HIST_RECOVERY: dh.HIST_RECOVERY_PCT, SP_PUBLISHED: published[0] if published else None}.get(pick)
    if el is not None and use is not None:
        el = rec.expected_loss(el.default_prob, use, el.bond_yield, el.position, el.yield_label)
    rec_note = ("today's S&P-method recovery above" if pick == SP_RECOVERY else published[1] if pick == SP_PUBLISHED
                else f"the historical average recovery for senior unsecured bonds ({dh.HIST_RECOVERY_PCT:.0f}%)")
    if el is None:
        note(f"Enter the DRSK default rate above to see the expected loss and expected yield on a "
             f"${Options().position:,.0f} position.", small=True)
        return
    coupon = terms.our_bond.get("coupon") or 0.0
    years_left = max(0.0, (terms.bond_maturity - dt.date.today()).days / 365.25)
    comment(cm.expected_loss(el, None, years_left))
    cards(card("Chance of default (1 year)", f"{el.default_prob * 100:.2f}%", "Bloomberg DRSK", "plain",
               "Bloomberg's model of the chance the company defaults in the next 12 months."),
          card("Loss if it defaults", f"{el.loss_given_default * 100:.1f}%",
               f"100% − {el.recovery_pct:.1f}% recovery", "plain", f"Uses {rec_note}."),
          card("Expected loss a year", f"{el.expected_loss_rate * 100:.2f}%",
               f"${el.expected_loss_dollars:,.0f} on ${el.position:,.0f}", "plain",
               f"{el.default_prob * 100:.2f}% × {el.loss_given_default * 100:.1f}%"),
          card("Expected yield", f"{el.expected_yield * 100:.2f}%",
               f"${el.expected_income_dollars:,.0f} a year on ${el.position:,.0f}", "main",
               (f"Yield to worst {el.bond_yield * 100:.3f}% − expected loss {el.expected_loss_rate * 100:.2f}%."
                if el.yield_label == "yield to worst" else
                f"Coupon {coupon * 100:.3f}% − expected loss {el.expected_loss_rate * 100:.2f}%. Enter the yield to "
                "worst above to use the market yield instead.")))
    other, other_years = ss.get("drsk_other"), ss.get("drsk_other_years")
    if (other is None) != (other_years is None):
        note("Enter both the default probability and its number of years to use a different time frame; until "
             "then the 1-year DRSK is used.", small=True)
    used_other = other is not None and other_years is not None
    life = rec.loss_to_maturity(years_left, el.recovery_pct, el.position, el.default_prob,
                                other / 100 if used_other else None, other_years if used_other else None)
    if life:
        st.markdown(f"**Until maturity ({terms.bond_maturity:%b %Y}, {life.years:.1f} years left)**")
        why = " ".join(life.steps)
        cards(card("Chance of default by maturity", f"{life.cumulative_prob * 100:.2f}%",
                   f"{life.annual_prob * 100:.2f}% a year, compounded", "plain", why),
              card("Loss if it defaults", f"{life.loss_given_default * 100:.1f}%",
                   f"100% − {el.recovery_pct:.1f}% recovery", "plain"),
              card("Expected loss by maturity", f"{life.expected_loss_rate * 100:.2f}%",
                   f"${life.expected_loss_dollars:,.0f} on ${el.position:,.0f}", "main", why),
              card("Yearly chance from", f"DRSK {other_years:g}-year" if used_other else "DRSK 1-year",
                   life.source, "plain"),
              card("Expected yield until maturity", f"{(el.bond_yield - life.yearly_loss_rate) * 100:.2f}%",
                   f"${el.position * (el.bond_yield - life.yearly_loss_rate):,.0f} a year on ${el.position:,.0f}",
                   "main",
                   f"{'Yield to worst' if el.yield_label == 'yield to worst' else 'Coupon'} "
                   f"{el.bond_yield * 100:.3f}% − yearly expected loss {life.yearly_loss_rate * 100:.2f}% "
                   f"({life.annual_prob * 100:.2f}% a year × {life.loss_given_default * 100:.1f}% loss if it "
                   "defaults)."))
        if not used_other:
            note("Expected yield until maturity matches the 1-year figure because the same yearly chance is assumed "
                 "every year. Enter Bloomberg's longer time frame above to see how the risk over the bond's life "
                 "changes it.", small=True)
        note("Not 1-year chance × years: a company can only default once, so the chances compound "
             "(1 − (1 − yearly)^years). Multiplying overstates it, more so for big chances.", small=True)
    oas = ss.get("px_oas")
    if oas is None:
        note("Enter the current spread / OAS in the fair price section below to compare with the market.",
             small=True)
        return
    m = pricing.market_implied_pd(oas, el.recovery_pct, el.default_prob)
    comment(cm.expected_loss(el, m, years_left, history=ss.get("default_history_medians")))
    higher = m.implied_pd is not None and m.implied_pd > el.default_prob
    cards(card("Market-implied default", "n.a." if m.implied_pd is None else f"{m.implied_pd * 100:.2f}%",
               "OAS ÷ (1 − recovery)", "main",
               f"OAS {oas:.0f}bp ÷ (1 − {el.recovery_pct:.1f}%). Rough rule: the whole spread is treated as pay for "
               "default risk."),
          card("Bloomberg default (DRSK)", f"{el.default_prob * 100:.2f}%", "1 year", "plain"),
          card("Signal", "Supports a buy" if higher else "Does not support a buy",
               "Market PD higher than Bloomberg" if higher else "Market PD at or below Bloomberg", "plain",
               m.verdict))


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def market_rates(years: tuple, grades: tuple, day: str):
    """Treasury yields and rating-index yields, refreshed at most every few hours (saved copy if offline)."""
    return rates_engine.load(list(years), list(grades), today=dt.date.fromisoformat(day))


def refi_options(cap, ytw, saved_rating: str = "") -> list:
    """saved_rating: the S&P issuer rating saved with the recovery inputs, used until the S&P box is drawn
    (the box starts from the same value, but is drawn after this runs)."""
    today = dt.date.today()
    years = tuple(sorted({today.year} | {i.issue_date.year for i in cap.instruments if i.issue_date}))
    key = f"sp_rating_{ss.bundle_version}"
    rating = (ss.get(key) if key in ss else saved_rating) or ""
    grade = rates_engine.grade_of(rating)
    r = market_rates(years, (grade,) if grade else (), today.isoformat())
    return refi_engine.rate_options(cap, r, today, bloomberg_ytw=ytw,
                                    rating="" if rating == SP_NOT_RATED else rating)


def show_refinancing(result) -> None:
    r = result.refinancing
    section("Refinancing the next large maturity", [r.explanation] if r else [], estimate=True)
    options = ss.get("refi_options") or []
    used = r.used_source if r else ""
    if options:
        st.markdown("**The new rate**: your Bloomberg yield to worst if typed in, otherwise the newest loan rate "
                    "plus a fixed-rate premium (or your own rate). The checks are for comparison.")
        table(["Rate", "How it is built", "Source"],
              [R(("✓ " if o.label == used else "") + o.label,
                 [C("n.a." if o.rate is None else f"{o.rate * 100:.2f}%"), C(o.short or o.how), C(o.source)],
                 hover=o.how, cls="total" if o.label == used else "") for o in options], first="Way")
    a1, a2, _ = st.columns([2, 2, 3])
    a1.number_input("Optional: Bloomberg yield to worst (%)", value=None, min_value=0.0, max_value=50.0, step=0.05,
                    format="%.3f", key="ytw", placeholder="e.g. 5.80",
                    help="Where: Bloomberg YAS on the maturing bond (or a similar recent new issue) → Yield to "
                         "worst. The most exact rate; it is used first.")
    a2.number_input("Optional: your own rate (%)", value=None, min_value=0.0, max_value=50.0, step=0.05,
                    format="%.3f", key="refi_own", placeholder="e.g. 6.50",
                    help="Any rate you prefer; it replaces all of the above and every number follows.")
    if not r:
        nxt = next_large_maturity(edited_cap)
        if nxt is not None and nxt.rate is None:
            note(f"The next large maturity is {nxt.name}, but its interest rate was not found in the documents, so "
                 "the cost of refinancing it cannot be worked out. Enter its coupon in the Rate % column of the debt table above to "
                 "see the estimate.")
        else:
            note("No large maturity found in the debt table.")
        return
    i = r.instrument
    when = f"{i.maturity_date:%b %Y}" if i.maturity_date else "n.a."
    is_bbg = "Bloomberg" in r.used_source
    cards(card("Next large maturity", money(i.principal), f"{i.name} · due {when} · {pct(i.rate, 3)} today", "plain",
               "The first maturity that is at least 10% of total debt."),
          card("New rate", f"{r.used_rate * 100:.2f}%", r.used_source, "main",
               "The Bloomberg yield to worst you entered." if is_bbg else
               "The rate the maturing debt would be refinanced at (the ✓ row in the table above)."),
          card("Interest change a year", ("+" if r.change > 0 else "") + money(r.change, 1),
               f"{money(r.current_interest, 1)} → {money(r.new_interest, 1)}", "plain",
               f"{money(i.principal)} × {r.used_rate * 100:.2f}% − {money(i.principal)} × {pct(i.rate, 3)}"))
    comment(cm.refinancing(result))
    note(f"If the {money(i.principal)} is refinanced at {r.used_rate * 100:.2f}% instead of today's "
         f"{pct(i.rate, 3)}, interest expense on the same amount of debt would {'rise' if r.change > 0 else 'fall'} "
         f"by {money(abs(r.change), 1)} a year (from {money(r.current_interest, 1)} to {money(r.new_interest, 1)}).")
