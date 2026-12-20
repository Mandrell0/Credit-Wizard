"""The Closest competitors section: the competitor table and the industry KPIs.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


# ----------------------------------------------------------------------------------------- closest competitors
PEER_TICKERS_HELP = ("Tickers of the competitors to compare, separated by commas. The app suggests listed companies "
                     "with the same SEC industry code and the closest revenue; SEC's codes are broad, so swap in the "
                     "real competitors (for example from Bloomberg's peer list). The list is remembered for this "
                     "company.")


KPI_STEPS = """The app reads each operating KPI (volumes, prices per unit, same-store sales...) from the words in each
company's latest **earnings release** and **10-Q**. The ones it can't find are read by your AI, from the same
pages. **All the files go in one chat:**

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
    """The industry's operating KPIs for each company: read by the app from the words in each company's latest
    earnings release and 10-Q (no AI), and only the ones not found there by the user's AI. Every number is checked
    against its quote on its page. short: the tickers for the table's column headings."""
    kpis = peers_engine.operating_kpis(industry)
    st.caption("KPIs looked for: " + "; ".join(label for _, label, _ in kpis) + ".")
    if not st.checkbox("Get each company's latest earnings release and 10-Q from SEC EDGAR", key="peer_kpi_on"):
        return
    found = []                                           # (label, doc, [Kpi found by the app], [KPIs left])
    for (t, name, cik), label in zip(companies, heads):
        with st.spinner(f"Getting {name}'s latest earnings release and 10-Q from SEC EDGAR..."):
            try:
                doc = competitor_filings(int(cik), label, industry or "")
            except Exception:                            # noqa: BLE001  (SEC unreachable: say so, carry on)
                doc = None
        if doc is None:
            found.append((label, None, [], kpis))
            continue
        auto = [k for k in peers_engine.check_reading(peers_engine.read_automatically(doc, kpis), doc, kpis) if k.ok]
        left = [k for k in kpis if k[0] not in {x.key for x in auto}]
        found.append((label, doc, auto, left))
    readings, problems = {}, []
    if any(doc is not None and left for _, doc, _, left in found):
        st.markdown("**Not found automatically: read the rest with your AI**")
        st.markdown(md(KPI_STEPS))
        st.markdown("**The message to send once, with all the files attached**")
        st.code(guide_engine.PASTE_MESSAGE, language=None, wrap_lines=True)
        st.caption("Then, for each next file, just type: next")
    for label, doc, auto, left in found:
        readings[label] = list(auto)
        with st.container(border=True):
            st.markdown(f"**{esc(label)}**")
            if doc is None:
                st.caption("No 10-Q, 10-K or earnings release could be found on SEC EDGAR for this company.")
                continue
            got_from = ", ".join(sorted(set(doc.sources.values())))
            st.caption(f"Found automatically: {len(auto)} of {len(kpis)} KPIs, each in its own line of the "
                       f"filings ({got_from}). Hover over a number for its quote.")
            if not left:
                continue
            tag = doc.fingerprint[:12]
            saved = peers_engine.load_reading(SEG_CACHE, doc.fingerprint)
            if saved is not None:
                got = peers_engine.check_reading(saved, doc, left)
                readings[label] += got
                ok = sum(1 for k in got if k.ok)
                c1, c2 = st.columns([3, 1])
                c1.caption(f"✓ Read by your AI: {ok} of the {len(left)} left checked against the filings.")
                c2.button("Read again", key=f"kpi_forget_{tag}", on_click=forget_kpi_reply, args=(doc, tag))
                problems += [f"{label}: {k.label} is not shown ({k.problem})." for k in got if not k.ok]
                continue
            st.caption("Not found automatically: " + "; ".join(lab for _, lab, _ in left) + ".")
            c1, c2 = st.columns([1, 2])
            text = peers_engine.reading_file(label, doc, left)
            ai_task(one_file.Task(f"kpi:{tag}", label, "Competitor KPIs", text),
                    lambda got, tag=tag, doc=doc, label=label: (ss.__setitem__(f"kpi_paste_{tag}", got[f"kpi:{tag}"]),
                                                               check_kpi_reply(doc, label, tag)))
            c1.download_button("(1) Download this company's file", text, key=f"kpi_dl_{tag}", mime="text/plain",
                               file_name=peers_engine.file_name(label))
            c1.caption(f"{len(doc.pages)} pages from {got_from}, about {len(text) // 4:,} tokens.")
            c2.text_area("(3) Paste the AI's answer for this company here", key=f"kpi_paste_{tag}", height=110,
                         placeholder='The reply starts with {"file": ...')
            c2.button("Check the reply", key=f"kpi_check_{tag}", on_click=check_kpi_reply, args=(doc, label, tag))
            if ss.get(f"kpi_err_{tag}"):
                errs, fix = ss[f"kpi_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in errs)))
                c2.caption("Send this in the same chat, then paste the new answer:")
                c2.code(fix, language=None, wrap_lines=True)
    if any(readings.values()):
        cols, rows = peers_engine.kpi_table(heads, readings, kpis)
        tips = peers_engine.kpi_tips(heads, readings, kpis)
        cols = [dict(zip(heads, short or heads)).get(c, c) for c in cols]
        table(cols, [R(label, [C(v, hover=h) for v, h in zip(cells, hs)])
                     for (label, cells), hs in zip(rows, tips)], first="Operating KPI (latest period)")
        st.caption("n/d: not found in the pages read, not read yet, or the number could not be found in its quote. "
                   "Each number is for the period in brackets, in the company's own units.")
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


@st.cache_data(ttl=86400, show_spinner=False, max_entries=32)
def competitor_costs(cik: int, years: tuple, ltm: bool, industry: str) -> dict:
    """The industry's cost lines ($ millions) for the same period as the company's other numbers, from SEC's tagged
    numbers in their own saved copies (peers.COST_CACHE), so the model's saved numbers are not fetched again."""
    if not cik or not peers_engine.cost_lines(industry or None):
        return {}
    try:
        facts, _ = sec_facts.load(cik, cache=peers_engine.COST_CACHE, keep=peers_engine.COST_KEEP)
    except Exception:                                    # noqa: BLE001  (SEC unreachable: the lines show n/m)
        facts = None
    return peers_engine.cost_values(facts, list(years), ltm, industry or None)


@st.cache_data(ttl=7 * 86400, show_spinner=False, max_entries=32)
def company_business(cik: int) -> str:
    """2-3 sentences on what the company does, from the start of Item 1 of its latest 10-K (no AI)."""
    if not cik:
        return ""
    try:
        return peers_engine.business_summary(peers_engine.latest_10k_pages(cik))
    except Exception:                                    # noqa: BLE001  (SEC unreachable: no hover)
        return ""


def company_tip(cik: int, name: str) -> str:
    about = company_business(cik)
    return f"{name}. {about}" if about else name


def _net_debt_tip(f) -> str:
    d, c = f.values.get("debt"), f.values.get("cash")
    if d is None:
        return ""
    return f"Total debt ${d:,.0f}mm − cash ${c or 0:,.0f}mm (leases left out)"


def show_competitors(terms) -> None:
    section("Closest competitors", [],
            intro="The company next to its closest competitors over the last 12 months, worked out the same way "
                  "for every company from its own SEC filings, with where the company ranks. Hover over a line "
                  "for what it measures and which way is better, and over a company for what it does. The "
                  "industry's operating KPIs are read from each company's filings below. Bond yields, spreads and "
                  "ratings stay with Bloomberg.")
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
    every = [own] + list(builds)
    figs = [peers_engine.figures(b, competitor_costs(int(b.cik or 0), tuple(b.years), peers_engine.is_ltm(b),
                                                     industry or ""))
            for b in every]
    lines = peers_engine.lines(figs, industry)
    with st.expander("Add ratings (typed in from Bloomberg)"):
        rcols = st.columns(len(figs))
        ratings = [c.text_input(f.ticker or f.company, key=f"peer_rating_{f.ticker or f.company}",
                                placeholder="e.g. Ba1/BB+") for c, f in zip(rcols, figs)]
    rows_ = []
    for x in lines:
        cells = [C(v, hover=_net_debt_tip(f) if x.key == "net_debt" else "") for v, f in zip(x.cells, figs)]
        rows_.append(R(x.label, cells + [C(x.rank)], hover=x.hover, cls="indent" if x.indent else ""))
    if any(r.strip() for r in ratings):
        rows_.insert(1, R("Ratings (Moody's / S&P), typed in", [r.strip() or "n.a." for r in ratings] + [""],
                          hover="Typed in from Bloomberg: SEC EDGAR has no ratings. Higher is better for a "
                                "bondholder."))
    short = [f.ticker or f.company for f in figs]            # tickers as headings, so the table fits its box
    heads = [f"{f.company} ({f.ticker})" if f.ticker else f.company for f in figs]
    tips = [company_tip(int(b.cik or 0), peer_name(f.company)) for b, f in zip(every, figs)]
    table(short + [f"Where {figs[0].ticker or 'it'} ranks"], rows_, first="", col_tips=tips + [""])
    warns = [f"{f.ticker or f.company}: {n}" for f in figs for n in peers_engine.warnings(f)]
    if warns:
        st.markdown("**Check before using**\n\n" + "\n".join(f"- {md(w)}" for w in warns))
    lev = next((x.rank for x in lines if x.key == "net_lev"), "")
    comment(([f"{figs[0].company} is {lev} on net leverage among the {len(figs)} companies compared."] if lev
             else []) + [peers_engine.SAME_WAY])
    by_pick = {c[0]: c for c in chosen}
    companies = [(ticker, name, cik)] + [by_pick[b.ticker] for b in builds if b.ticker in by_pick]
    heads = [heads[0]] + [h for h, b in zip(heads[1:], builds) if b.ticker in by_pick]
    with st.expander(f"Industry KPIs ({industry or 'general'}): read from each company's latest filings"):
        competitor_kpis(companies, heads, industry, short)
