"""Credit Wizard screens: closest competitors and their KPIs.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

from engine import company_profile, peer_kpis

# ----------------------------------------------------------------------------------------- closest competitors
PEER_TICKERS_HELP = ("Tickers of the competitors to compare, separated by commas. The app suggests listed companies "
                     "with the same SEC industry code and the closest revenue; SEC's codes are broad, so swap in the "
                     "real competitors (for example from Bloomberg's peer list). The list is remembered for this "
                     "company.")


@st.cache_data(ttl=86400, show_spinner=False, max_entries=24)
def competitor_filings(cik: int, label: str, industry: str):
    """(the AI's file for the KPIs not found automatically, or None when all were found; [Kpi] found
    automatically; [(key, label, words)] not found), or None when SEC has no filings for the company."""
    filings = peers_engine.latest_filings(cik)
    if not filings:
        return None
    found, rest = peer_kpis.auto_readings(filings, industry or None)
    return (peers_engine.document(label, filings, rest) if rest else None), found, rest


@st.cache_data(ttl=86400, show_spinner=False, max_entries=32)
def competitor_profile(cik: int) -> str:
    """2-3 sentences on what the company does, from its latest 10-K ("" if SEC can't be reached)."""
    try:
        return company_profile.describe(int(cik))
    except Exception:                                    # noqa: BLE001  (a hover is a nicety: never stop the page)
        return ""


@st.cache_data(ttl=86400, show_spinner=False, max_entries=32)
def competitor_costs(cik: int):
    """The company's SEC numbers for the industry cost lines (None if SEC can't be reached: the lines show n/m)."""
    try:
        return peer_kpis.load_facts(int(cik))[0]
    except Exception:                                    # noqa: BLE001
        return None


def competitor_kpis(companies: list, heads: list, industry, short: list = None) -> None:
    """The industry's operating KPIs for each company, read by the app itself from its latest earnings release and 10-Q; a
    number read by an AI chat before still fills a gap. short: the tickers for the table's column headings."""
    kpis = peers_engine.operating_kpis(industry)
    got = {}                                             # label -> (AI's file or None, [Kpi] found, [KPIs left])
    for (t, name, cik), label in zip(companies, heads):
        with st.spinner(f"Reading {name}'s latest earnings release and 10-Q from SEC EDGAR..."):
            try:
                got[label] = competitor_filings(int(cik), label, industry or "")
            except Exception:                            # noqa: BLE001  (SEC unreachable: say so, carry on)
                got[label] = None
    ss["kpi_prints"] = (ss.get("bond_company_hint") or "", tuple(g[0].fingerprint for g in got.values() if g is not None and g[0] is not None))
    readings, problems = {}, []
    for label, g in got.items():
        if g is None:
            continue
        doc, found, rest = g
        readings[label] = list(found)
        saved = peers_engine.load_reading(SEG_CACHE, doc.fingerprint) if doc is not None else None
        if saved is not None:
            ai = peers_engine.check_reading(saved, doc, rest)
            have = {k.key for k in found}                # a KPI found automatically is kept over the AI's
            readings[label] += [k for k in ai if k.ok and k.key not in have]
            problems += [f"{label}: {k.label} is not shown ({k.problem})." for k in ai if not k.ok]
    if any(readings.values()):
        cols, rows = peers_engine.kpi_table(heads, readings, kpis)

        def hover(label: str, key: str) -> str:
            k = next((x for x in readings.get(label, []) if x.key == key and x.ok), None)
            if k is None or not k.sources:
                return ""
            s = k.sources[0]
            how = ("found automatically" if s.get("check") == "found automatically"
                   else "read by your AI and checked on its page")
            return f"\u201c{s.get('quote', '')}\u201d ({s.get('from') or 'filing'}, page {s.get('page')}; {how})"

        cols = [dict(zip(heads, short or heads)).get(c, c) for c in cols]
        table(cols, [R(label, [C(v, hover=hover(h, key)) for v, h in zip(cells, heads)])
                     for (key, _, _), (label, cells) in zip(kpis, rows)], first="Operating KPI (latest period)")
        for p in problems:
            st.caption(p)
    none = [label for label, g in got.items() if g is None]
    if none:
        st.caption(md("No recent filing on SEC EDGAR: " + ", ".join(none) + "."))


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
    section("Closest competitors", [])
    rows = sec_company_list()
    if not rows:
        note("SEC EDGAR's list of companies could not be read just now (SEC did not answer), so the competitors "
             "can't be compared yet. Reload the page in a few minutes.", small=True)
        return
    found = sec_facts.find(terms.company, rows) if terms.company else []
    if not found:
        note(f"'{terms.company}' was not found on SEC EDGAR (only US-listed companies file there), so its "
             "competitors can't be compared here.", small=True)
        return
    ticker, name, cik = found[0]
    if not st.checkbox("Get the closest competitors with specific KPIs for your industry", key="peer_on"):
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
    cik_of = {str(c[0]).upper(): c[2] for c in chosen}
    ciks = [int(cik)] + [int(cik_of.get(str(b.ticker).upper()) or b.cik) for b in builds]
    figs = [peers_engine.figures(own)] + [peers_engine.figures(b) for b in builds]
    with st.spinner("Getting each company's cost lines and business description from SEC EDGAR..."):
        for f, b, c in zip(figs, [own] + list(builds), ciks):
            peer_kpis.add_costs(f, b, competitor_costs(c), industry)
        profiles = [competitor_profile(c) for c in ciks]
    out = peers_engine.table_rows(figs, industry)
    with st.expander("Add ratings (typed in from Bloomberg)"):
        rcols = st.columns(len(figs))
        ratings = [c.text_input(f.ticker or f.company, key=f"peer_rating_{f.ticker or f.company}",
                                placeholder="e.g. Ba1/BB+") for c, f in zip(rcols, figs)]
    lines = [R(r["label"], [C(v, hover=d) for v, d in zip(r["cells"], r["details"])] + [C(r["rank"])],
               hover=r["hover"], cls="indent" if r["parent"] else "") for r in out]
    if any(r.strip() for r in ratings):
        lines.insert(1, R("Ratings (Moody's / S&P), typed in", [r.strip() or "n.a." for r in ratings] + [""]))
    short = [f.ticker or f.company for f in figs]            # tickers as headings, so the table fits its box
    heads = [f"{f.company} ({f.ticker})" if f.ticker else f.company for f in figs]   # names in the AI's files
    tips = [(f"{peer_name(f.company)}" + (f" ({f.ticker})." if f.ticker else ".") + f" {p}").strip()
            for f, p in zip(figs, profiles)] + [""]           # the full name and what the company does
    table(short + [f"Where {figs[0].ticker or 'it'} ranks"], lines, first="", col_tips=tips)
    warns = [f"{f.ticker or f.company}: {w}" for f in figs for w in peers_engine.warnings(f)]
    if warns:
        st.caption(md("**Warnings:** " + " ".join(w if w.endswith(".") else w + "." for w in warns)))
    lev = next((r["rank"] for r in out if r["key"] == "net_lev"), "")
    comment([f"{figs[0].company} is {lev} on net leverage among the {len(figs)} companies compared."] if lev
            else [])
    chosen_by = {str(c[0]).upper(): c for c in chosen}
    companies = [(ticker, name, cik)] + [chosen_by.get(str(b.ticker).upper(), (b.ticker, b.company, c))
                                         for b, c in zip(builds, ciks[1:])]          # in the table's order
    with st.expander(f"{industry or 'Industry'} KPIs", expanded=True):
        competitor_kpis(companies, heads, industry, short)


SP_RECOVERY, HIST_RECOVERY, SP_PUBLISHED = "sp", "historical", "sp_published"


def published_recovery(sp: dict) -> tuple | None:
    """(recovery %, where it comes from) for S&P's published recovery on our bond: the % typed in, else the middle
    of the grade's band; None when neither is entered."""
    pub = (sp or {}).get("published", {})
    grade, p = rec.published_for(pub, bool((base_terms.get("our_bond") or {}).get("secured")))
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
            intro="A market-implied default above Bloomberg's supports a buy: the spread pays for more risk than there is.")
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


def guessed_yield(day: dt.date):
    """(yield, rating, date): today's market yield for the rating the model's leverage points to, or None."""
    try:
        m = models[0]
        k = "LTM" if m.total_debt("LTM") is not None else [p.key for p in m.periods if p.kind == "A"][-1]
        band = rate_outlook.band_for(m.total_debt(k) / (m.value("adj_ebitda", k) or m.value("ebitda", k)))
        got = market_rates((day.year,), tuple(sorted({band, "BBB"})), day.isoformat()).index_yield(band, day)
        return (got[0], band, got[1]) if got else None
    except Exception:                                    # noqa: BLE001  (no debt or EBITDA in the model)
        return None


def refi_typed(company: str):
    """The bond yield typed in the Refinancing section for this company ({"yield", "worst", "secured"}), or None. Kept in this session only."""
    got = (ss.get("refi_yields") or {}).get(rating_key(company))
    key = rating_key(company)
    if f"refi_y_{key}" in ss:                            # the boxes are on the page: what they say now
        got = dict(got or {}, **{"yield": ss[f"refi_y_{key}"], "worst": ss.get(f"refi_d_{key}")})
    if not got or not got.get("yield"):
        return None
    return {"yield": round(got["yield"] / 100.0, 6), "worst": got["worst"].isoformat() if got.get("worst") else "",
            "secured": bool(got.get("secured"))}


def refi_market_for(company: str, rating: str = "", typed=None, calls=None):
    """Everything known about what the company would pay today (refi_market.Market): Treasury yields, index spreads by rating, what
    funds say its bonds are worth, and the yield typed."""
    today = dt.date.today()
    grade = rates_engine.grade_of(rating)
    r = market_rates((today.year - 2, today.year - 1, today.year), tuple(sorted({grade or "BBB", "BBB"})), today.isoformat())
    return refi_market.Market(today, r, index_spreads(today.isoformat()), lambda coupon, year: fund_price(
        company, round(coupon * 100, 4), year)[0], rating or "", typed, calls or {})


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def index_spreads(day: str) -> dict:
    """{"BB": fred.Series of its spread over Treasuries}, for each rating band and all of high yield."""
    got = fred.load(list(fred.OAS.values()), today=dt.date.fromisoformat(day))
    return {band: got[sid] for band, sid in fred.OAS.items() if sid in got}


def our_bond_calls(cap, base: dict) -> dict:
    """{(coupon, year due): call dates and prices} of the bond being analyzed, when its indenture was read."""
    text = next((t.get("text") or "" for t in base.get("other_terms") or [] if t.get("id") == "call_schedule"), "")
    return {(round(i.rate, 5), i.maturity_date.year): text for i in cap.instruments
            if text and i.is_our_bond and i.rate and i.maturity_date}


def refi_options(cap, saved_rating: str = "", company: str = "", calls=None) -> tuple:
    """(every reference for the next large maturity, the rates the built model should use: {"unsecured", "secured"}, what to build it
    again with)."""
    today = dt.date.today()
    rating, target = saved_rating or "", refi_engine.next_large_maturity(cap)
    typed = refi_typed(company)
    if typed:
        typed["secured"] = bool(target and target.secured)
    m = refi_market_for(company, rating, typed, calls)
    known = dict(built_refi())
    if not rates_engine.grade_of(rating) and not known.get("guess"):
        known["guess"] = guessed_yield(today)
    options = refi_engine.rate_options(cap, m.rates, today, rating=rating, model=known, market=m)
    ranks = {name: refi_engine.choose(refi_engine.rate_options(cap, m.rates, today, rating=rating, model=known, market=m, secured=sec))[0]
             for name, sec in (("unsecured", False), ("secured", True))} if known.get("rate") else {}
    return options, ranks, dict(rating=rating, typed=typed, calls=calls or {})


def built_refi() -> dict:
    """What the model the app built refinances debt at (ui/model_function.refi_facts); {} when your own is used."""
    return (ss.get("bond_built_refi") or {}) if built_model else {}


def refi_differs(now: dict, ranks: dict) -> bool:
    """Does the built model use another rate than this section? (A market yield moves a little every day.)"""
    return any(now.get(k) and ranks.get(r) and abs(now[k] - ranks[r]) > 0.0005
               for k, r in (("rate", "unsecured"), ("secured", "secured")))


def one_refi_rate(company: str, ranks: dict, given: dict) -> None:
    """The rates used here also go into the model the app built: when they differ, the model is built again with them."""
    keep, key = ss.setdefault("refi_given", {}), ai.company_key(company or "")
    if any(given.values()):
        keep[key] = given
    else:
        keep.pop(key, None)
    now = built_refi()
    if not now or not ss.get("bond_built_from") or not refi_differs(now, ranks):
        return
    want = (ss["bond_built_from"], tuple(round(v or 0, 5) for v in ranks.values()))
    if ss.get("refi_tried") == want:                                    # tried already: the section says they differ
        return
    ss["refi_tried"] = want
    st.toast(f"Building the model again at the new refinancing rate, {(ranks.get('unsecured') or 0) * 100:.2f}%.")
    if not use_built_model(*ss["bond_built_from"]):
        st.rerun()


def rate_text(rate: float) -> str:
    """6.625% as it is written on the bond, 6.21% for an index yield."""
    t = f"{rate * 100:.3f}"
    return (t[:-1] if t.endswith("0") else t) + "%"


def refi_boxes() -> None:
    """The yield to worst of one of the company's bonds and the date it runs to, typed from Bloomberg or FINRA."""
    key = rating_key(base_terms.get("company") or "")
    kept = ss.setdefault("refi_yields", {}).setdefault(key, {})
    ss.setdefault(f"refi_y_{key}", kept.get("yield"))
    ss.setdefault(f"refi_d_{key}", kept.get("worst"))
    a, b, _ = st.columns([1, 1, 1])
    kept["yield"] = a.number_input("A better yield on its bond (%)", min_value=0.0, max_value=50.0, step=0.05, format="%.3f",
                                   key=f"refi_y_{key}", help="Yield to worst today, from Bloomberg YAS or FINRA's bond pages: a bond that "
                                   "ranks like the debt coming due, with three or more years left. Empty: the best reference in the table.")
    kept["worst"] = b.date_input("The date that yield runs to", key=f"refi_d_{key}", min_value=dt.date.today(),
                                 max_value=dt.date.today() + dt.timedelta(days=40 * 366),
                                 help="The worst date: the call or maturity date the yield is figured to. Its spread is over the Treasury "
                                      "of that length.")


def show_refinancing(result) -> None:
    r = result.refinancing
    section("Refinancing the next large maturity", [r.explanation] if r else [], estimate=True)
    options = ss.get("refi_options") or []
    used = r.used_source if r else ""
    shown = lambda rate, label: rate_text(rate if label == "The company's newest bond" else round(rate, 4))     # a worked-out rate: two decimals
    if options:
        table(["Rate", "Source"],
              [R(("✓ " if o.label == used else "") + o.label,
                 [C("n.a." if o.rate is None else shown(o.rate, o.label)), C(o.short or o.how)],
                 hover=o.how, cls="total" if o.label == used else "") for o in options], first="New rate",
              col_cls=["", "left wrap"])
    wide = refi_market.far_apart(options)
    if wide:
        note(wide)
    refi_boxes()
    if not r:
        now = capital_structure_from_dict(edited_cap, problems=[])
        nxt = next_large_maturity(now)
        note(none_large(now) if nxt is None or nxt.rate is not None else
             f"The next large maturity is {nxt.name}, but its interest rate is not in the filings.")
        return
    i = r.instrument
    when = "n.a." if not i.maturity_date else \
        f"{i.maturity_date:%Y}" if getattr(i, "maturity_year_only", False) else f"{i.maturity_date:%b %Y}"
    cards(card("Next large maturity", money(i.principal), f"{i.name} · due {when} · {pct(i.rate, 3)} today", "plain",
               "The first maturity that is at least 10% of total debt."),
          card("New rate", shown(r.used_rate, used), r.used_source, "main",
               "The rate the maturing debt would be refinanced at (the ✓ row in the table above)."),
          card("Interest change a year", ("+" if r.change > 0 else "") + money(r.change, 1),
               f"{money(r.current_interest, 1)} → {money(r.new_interest, 1)}", "plain",
               f"{money(i.principal)} × {shown(r.used_rate, used)} − {money(i.principal)} × {pct(i.rate, 3)}"))
    now = built_refi()
    if now and refi_differs(now, ss.get("refi_ranks") or {}):
        note(f"The built model still uses {now['rate'] * 100:.2f}%: it could not be built again with this rate.", small=True)
    comment(cm.refinancing(result))
