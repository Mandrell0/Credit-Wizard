"""The Defaults tab: default history and the closest past defaults.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


def research_closest(picks: list) -> list:
    """Looks up, on SEC EDGAR, why each of the closest defaults defaulted, if not done before (free: no AI).
    Returns plain-English notes for the ones that could not be looked up. Results are saved, so each default is
    only looked up once."""
    saved = dres.load_saved()           # hand-researched defaults have no SEC number and are never redone
    todo = [sm.default for sm in picks if sm.default.extra.get("cik")
            and not dres.is_current(saved.get(dres.key_of(sm.default)))]
    problems = []
    if not todo or dres.OFFLINE:
        return problems
    with st.status(f"Reading SEC filings for {len(todo)} of the closest defaults (first time only, about "
                   f"{10 * len(todo)} seconds)...", expanded=False) as box:
        for d in todo:
            box.write(f"{d.company}: bankruptcy 8-K, press release, last 10-K and 10-Q")
            try:
                dres.research(d)
            except Exception as e:              # noqa: BLE001  (no internet, SEC busy, odd filing)
                problems.append(f"{d.company}: could not be looked up ({e if isinstance(e, dres.ResearchError) else plain_reason(e)}).")
        box.update(label="SEC filings read", state="complete")
    return problems


def show_default_history(terms, sp, result=None) -> None:
    """Milestone 7: default rates by S&P grade (left), top reasons (right), the most recent defaults in the
    industry, and the defaults most like our bond, each with why it defaulted in the company's own words."""
    found = dh.lookup_sic(terms.company)
    sic_industry = dh.industry_of_sic(found["sic"]) if found else None
    cov = dh.sheet_coverage()
    if cov:
        left = cov["left_out"]
        groups = [(n, g) for g, n in left.items()]
        words = {"foreign issuer": "foreign issuers",
                 "trust, securitisation or other special-purpose vehicle":
                     "trusts, securitisations and other special-purpose vehicles",
                 "church, school or charity": "churches, schools and charities"}
        parts = [f"{n} {words.get(g, 'names that could not be identified as US operating companies')}"
                 for n, g in sorted(groups, reverse=True)]
        scope = (f" The Bloomberg defaulted-bond sheet has {cov['bonds']:,} bonds from {cov['issuers']:,} issuers "
                 f"(most issuers had several bonds). This section uses the {cov['kept']} US companies, public and "
                 f"private, and leaves out {', '.join(parts[:-1])} and {parts[-1]}.")
    else:
        scope = " US companies, public and private, from the Bloomberg defaulted-bond sheet."
    section("Why US companies in your industry defaulted", [],
            intro="History, not a forecast: how often US companies at each S&P rating have defaulted, and why US "
                  f"companies in this industry defaulted since {dh.START_YEAR}." + scope)
    options = dh.INDUSTRIES
    start = options.index(sic_industry) if sic_industry in options else options.index("Transportation")
    industry = st.selectbox(
        "Industry", options, index=start, key="default_industry",
        help=(f"From the company's SIC code on SEC EDGAR: {found['sic']} ({found['sic_name']}). Change it if the "
              "company fits another group better.") if found else
             "The company's SIC code could not be found on SEC EDGAR, so pick its industry.")
    rating = (sp.get("published") or {}).get("issuer_rating")
    business = dh.business_of_sic(found["sic"]) if found else None
    our_sic = found["sic"] if found else None
    k, lev, fccr, cov = _latest_ratios(result)
    years_left = max((terms.bond_maturity - dt.date.today()).days / 365.25, 0.0)
    same_label = f"Same stage as our bond: {years_left:.1f} years before the default"
    stage = st.radio(
        "Ratios of the defaulted companies", [same_label, "The last annual report before the default"],
        key="default_ratio_when", horizontal=True,
        help=f"Our bond matures in {years_left:.1f} years. 'Same stage' shows each defaulted company's ratios from "
             f"the annual report closest to {years_left:.1f} years before it defaulted, so you see how it looked at "
             "the point our bond is at today. The closest defaults are then picked on those figures too."
    ) == same_label

    def load():
        return _ratios_for_view(dres.apply_saved(dh.load_defaults()), stage, years_left)

    defaults = load()
    picks = dh.similar(defaults, industry, business, rating, lev, fccr, n=N_SIMILAR, sic=our_sic)
    for _ in range(3):              # newly found ratios can change which defaults are closest: look those up too
        before = [sm.default.company for sm in picks]
        lookup_problems = research_closest(picks)
        SECTION_PROBLEMS.extend(f"Default history: {x}" for x in lookup_problems)
        defaults = load()
        picks = dh.similar(defaults, industry, business, rating, lev, fccr, n=N_SIMILAR, sic=our_sic)
        if [sm.default.company for sm in picks] == before:
            break

    left, right = st.columns(2, gap="medium")
    grade = dh.grade_of(rating)
    notch = dh.notch_of(rating)
    table_sp = dh.sp_table()
    with left:
        st.markdown("**Share of US companies that defaulted, by S&P rating (1981–2024)**")
        by_grade = st.toggle("Group by letter grade", key="sp_by_grade", value=False,
                             help="Off: one row per notch (BB+, BB, BB-). On: one row per letter grade (BB), "
                                  "which averages its three notches.")
        rows = []
        for r, rates in (dh.rate_rows(table_sp) if by_grade else dh.modifier_rows(table_sp)):
            mine = (r == grade) if by_grade else (r == notch)
            rows.append(R(r + ("  ◀ your bond" if mine else ""), [
                C(f"{rates[y]:.2f}%", "yellow" if mine else "") for y in dh.HORIZONS],
                cls=("total slim" if mine else "slim")))
        table([f"{y}-year" for y in dh.HORIZONS], rows, first="Rating", slide=False)
        st.caption(md(
            "Company defaults from 1981 to 2024: the share of US companies with each rating that defaulted within "
            "1, 3, 5 and 10 years. Source: S&P Global Ratings, *2024 Annual U.S. Corporate Default and Rating "
            "Transition Study*, " + ("table 12." if by_grade else "table 13.") +
            ("" if grade else " No S&P rating is on file for this company, so no row is highlighted.")))
    mine = [d for d in defaults if d.industry == industry]
    if not mine:
        with right:
            st.markdown(f"**{industry}**")
            st.info(md(f"No defaults in this industry since {dh.START_YEAR} in the Bloomberg list (US public "
                       "companies only)."))
        show_default_lessons(defaults, industry, picks, lev, fccr, result)
        return
    with right:
        top, total = dh.top_reasons(defaults, industry)
        st.markdown(f"**Top reasons companies in {industry.lower()} defaulted**")
        st.caption(f"{len(mine)} defaults since {dh.START_YEAR}; reason found for {total} so far")
        if not total:
            st.info(md(f"{len(mine)} defaults in this industry since {dh.START_YEAR}, but why they defaulted "
                       "has not been found yet for any of them. It is looked up for the closest defaults to "
                       "each bond you analyze, so this fills in over time."))
        else:
            rows = [R(reason, [C(_pct_text(p, 0)), C(str(n))]) for reason, n, p in top]
            shown = sum(n for _, n, _ in top)
            if shown < total:
                rows.append(R("Other reasons", [C(_pct_text(100.0 * (total - shown) / total, 0)),
                                                C(str(total - shown))]))
            rows.append(R("Total", [C("100%"), C(str(total))], cls="total"))
            table(["% of defaults", "Defaults"], rows, first="Main reason", slide=False)
            small = f" Only {total} defaults, so treat the percentages as rough." if total < dh.SMALL_SAMPLE else ""
            st.caption(md(f"Each default counts once, under its main reason. Based on the {total} of {len(mine)} "
                          f"defaults in this industry whose reason has been found so far (it is looked up for the "
                          f"closest defaults to each bond analyzed).{small}"))
        _look_up_industry(mine, industry)
    _industry_chart(defaults, industry)
    n_all = len(mine)
    show_all = n_all > 10 and st.toggle(f"Show all {n_all} defaults in {industry.lower()}", key="default_show_all")
    recent = dh.recent(defaults, industry, n=n_all if show_all else 10)
    st.markdown(f"**The {len(recent)} most recent defaults in {industry.lower()}" +
                (f" (of {n_all})**" if len(recent) < n_all else "**"))
    rows = []
    for d in recent:
        rows.append(R(d.company, [
            C(d.date), C(d.default_type or "n.a."), C(d.rating_at_issue or "n.a.", "",
                                                      "Rating of the bond shown when it was issued. n.a.: not in "
                                                      "the Bloomberg list." if not d.rating_at_issue else
                                                      "Rating of the bond when it was issued (Bloomberg)."),
            C(_pct_text(d.recovery_pct), "", (d.recovery_basis or "Not known") +
              (f". Source: {d.recovery_source}." if d.recovery_source else ".")),
            C(_times_text(d.leverage), "", _ratio_hover("Debt ÷ EBITDA", d)),
            C(_times_text(d.extra.get("coverage_shown")), "", _ratio_hover("EBITDA ÷ interest", d)),
            C(_times_text(d.fccr), "", _ratio_hover("(EBITDA − capex) ÷ interest", d)),
            C(d.economy)], hover=_why_hover(d)))
    table(["Date", "Type", "Rating at issue", "Recovery", "Leverage", "Coverage", "FCCR", "Economy"], rows,
          first="Company", col_cls=["", "left wrap", "left wrap", "", "", "", "", "left wrap"], slide=False)
    st.caption(md("Recovery is what the bonds got back (hover to see the source); n.a. means not known. " +
                  _ratio_note(stage, years_left) + " Why a company defaulted is looked up when it is one of the "
                  "closest defaults to a bond you analyze."))
    show_similar_defaults(picks, defaults, industry, business, our_sic, rating, k, lev, fccr, cov, stage,
                          years_left)
    show_default_lessons(defaults, industry, picks, lev, fccr, result)


def show_default_lessons(defaults, industry, picks, lev, fccr, result=None) -> None:
    """Milestone 18: what the default history says about our bond, as Risk / Mitigant lessons. The same lines go on
    their own slide (part of the standard credit approach), to the AI that writes the risks, mitigants and thesis,
    into the credit story's inputs, the findings file and the app's own commentary (ss["default_lessons"])."""
    rec = None
    if result is not None and result.scenarios and result.scenarios[0].recovery:
        rec = result.scenarios[0].recovery[0].recovery_pct
    ls = default_lessons.build(defaults, industry, picks, lev, fccr, rec)
    ss["default_lessons"] = ls.lines()
    ss["default_lookalikes"] = [{"company": c, "year": y, "reason": why, "leverage": lv, "fccr": fc,
                                 "recovery": r} for c, y, why, lv, fc, r in ls.lookalikes]
    EXPORT["sheet"] = default_lessons.SHEET
    section(default_lessons.TITLE, [],
            intro="The default history above as arguments for or against our bond: each line is a Risk or a "
                  "Mitigant (or Context), with its numbers. They go on their own slide and to the AI that writes the "
                  "risks, mitigants and thesis. Counts, not default rates.")
    bullets = default_lessons.slide_bullets(ls, most=len(ls.lessons))
    if bullets:
        st.markdown("\n".join(f"- {md(b)}" for b in bullets))
    rows = [R(c, [C(y), C(why), C(lv), C(fc), C(rec_)])
            for c, y, why, lv, fc, rec_ in default_lessons.lookalike_rows(ls, lev, fccr)]
    if not rows:
        rows = [R("No close defaults found", ["", "", "", "", ""])]
    table(["Year", "Why it defaulted", "Their leverage vs ours", "Their FCCR vs ours", "Recovery"], rows,
          first="Defaults most like our bond", col_cls=["", "left wrap", "", "", ""])
    graph = default_lessons.chart(defaults, industry) if default_lessons.CHART_ON_SLIDE else None
    if graph:
        EXPORT["charts"][default_lessons.TITLE] = graph
    comment(default_lessons.slide_bullets(ls))


def _industry_chart(defaults: list, industry: str) -> None:
    """Bar chart: how many defaults each industry had since 2010 in the Bloomberg list, ours highlighted."""
    periods = [("2010-14", 2010, 2014), ("2015-19", 2015, 2019), (f"2020-{str(dt.date.today().year)[2:]}", 2020, 9999)]
    rows = {}
    for d in defaults:
        r = rows.setdefault(d.industry, {"Industry": d.industry, "Defaults": 0, **{p: 0 for p, _, _ in periods}})
        r["Defaults"] += 1
        y = int(d.date[:4])
        r[next(p for p, lo, hi in periods if lo <= y <= hi)] += 1
    total = sum(r["Defaults"] for r in rows.values())
    df = pd.DataFrame(sorted(rows.values(), key=lambda r: -r["Defaults"]))
    df["Share"] = (100 * df["Defaults"] / total).round(1).astype(str) + "% of all defaults"
    df["Yours"] = df["Industry"].eq(industry).map({True: "Your industry", False: "Other industries"})
    order = list(df["Industry"])
    st.markdown(f"**Which industries had the most US defaults since {dh.START_YEAR}**")
    y = alt.Y("Industry:N", sort=order, title=None, axis=alt.Axis(labelLimit=260, ticks=False, domain=False, labelOverlap=False,
                                                                  labelFontSize=11))
    bars = alt.Chart(df).mark_bar(cornerRadiusEnd=4, size=14).encode(
        x=alt.X("Defaults:Q", title="Number of defaults", axis=alt.Axis(grid=True, gridOpacity=0.35, tickMinStep=1)),
        y=y,
        color=alt.Color("Yours:N", scale=alt.Scale(domain=["Your industry", "Other industries"],
                                                   range=[GRAPH_COLOURS[0], "#b9bcc2"]), legend=None),
        tooltip=["Industry", "Defaults", "Share"] + [p for p, _, _ in periods])
    label = alt.Chart(df[df["Industry"] == industry]).mark_text(align="left", dx=6, fontWeight="bold").encode(
        x="Defaults:Q", y=y, text=alt.Text("Defaults:Q", format="d"))
    st.altair_chart((bars + label).properties(height=22 * len(df) + 30), width="stretch")
    mine = rows.get(industry, {}).get("Defaults", 0)
    rank = order.index(industry) + 1 if industry in order else None
    st.caption(md(
        f"Defaults by industry in the Bloomberg list since {dh.START_YEAR} ({total} in all; US companies only). "
        + (f"{industry} is highlighted: {mine} defaults, number {rank} of {len(order)}. " if rank else "") +
        "Hover a bar for the split by period (2015-19 was the oil and gas crash). These are counts, not default "
        "rates: the Bloomberg list only holds bonds that defaulted, not every bond outstanding, so a big industry "
        "can top this chart while its default rate is low."))


def _look_up_industry(mine: list, industry: str) -> None:
    """A button that looks up every default in the industry not looked up yet (free; a few seconds each)."""
    saved = dres.load_saved()
    todo = [d for d in mine if d.extra.get("cik") and not dres.is_current(saved.get(dres.key_of(d)))]
    private = sum(1 for d in mine if not d.extra.get("cik"))
    if private:
        st.caption(f"{private} of the {len(mine)} are private companies with no SEC filings, so their reason "
                   "cannot be looked up.")
    if not todo or dres.OFFLINE:
        return
    minutes = max(1, round(len(todo) * 10 / 60))
    if not st.button(f"Look up the other {len(todo)} now (free, about {minutes} minute{'s' if minutes > 1 else ''})",
                     key="lookup_industry"):
        return
    bar = st.progress(0.0, text="Reading SEC filings...")
    failed = 0
    for i, d in enumerate(todo, 1):
        bar.progress(i / len(todo), text=f"{i} of {len(todo)}: {d.company}")
        try:
            dres.research(d)
        except dres.NetworkError:
            st.warning("SEC EDGAR stopped answering; the ones done so far are saved. Try again later.")
            break
        except Exception:                       # noqa: BLE001  (no filings found: noted on the default)
            failed += 1
    st.rerun()


def _ratios_for_view(defaults: list, stage: bool, years: float) -> list:
    """Puts the ratios to show (and to match on) into each default: from the last annual report before the
    default, or from the one closest to `years` before it (the same stage as our bond)."""
    saved = dres.load_saved()
    for d in defaults:
        r = saved.get(dres.key_of(d)) or {}
        cov = d.extra.get("interest_coverage") or str((r.get("figures") or {}).get("interest_coverage", "") or "")
        if not stage:
            d.extra["coverage_shown"] = cov
            continue
        s = dres.stage_ratios(d, years, saved)
        d.leverage, d.fccr = (str(s.get(x, "")) for x in ("leverage", "fccr"))
        d.extra["coverage_shown"] = str(s.get("interest_coverage", ""))
        d.extra["ratios_fiscal_year"] = s.get("fiscal_year", "")
        d.extra["ratios_source"] = (f"the company's numbers reported to the SEC, {s['years_before']} years before "
                                    "the default") if s else ""
    return defaults


def _ratio_note(stage: bool, years: float) -> str:
    if stage:
        return (f"Leverage, coverage and FCCR are from each company's annual report closest to {years:.1f} years "
                "before it defaulted (within 9 months): the same stage our bond is at today. n.a.: no figures for "
                "that year (SEC's machine-readable figures start in 2009-2011, so older years are often missing).")
    return "Leverage, coverage and FCCR use reported EBITDA from the last annual report before the default."


def _ratio_hover(formula: str, d) -> str:
    fy = d.extra.get("ratios_fiscal_year", "")
    src = d.extra.get("ratios_source") or "the last 10-K before the default"
    return f"{formula}, {fy + ', ' if fy else ''}from {src}." if fy else f"{formula}: not reported."


def _why_hover(d) -> str:
    if not d.paragraph and not d.main_reason:
        r = d.extra.get("research")
        if r and r.get("error"):
            return f"Could not be looked up: {r['error']}."
        if r:
            return "The filings read did not state a clear reason."
        return "Why it defaulted has not been looked up yet."
    out = (d.paragraph + " " if d.paragraph else "") + (f"Main reason: {d.main_reason}" if d.main_reason else
                                                       "Main reason: unclear from the filings")
    if d.secondary_reasons:
        out += f". Also: {d.secondary_reasons}"
    if d.reason_source:
        out += f". Source: {d.reason_source}: “{d.reason_quote}”"
    return out


def _latest_ratios(result) -> tuple:
    """(period, leverage, FCCR) on reported EBITDA, the same way the default dataset measures them."""
    if result is None or not result.scenarios:
        return None, None, None, None
    s = result.scenarios[0]
    k = "LTM" if "LTM" in s.periods else next((x for x in reversed(s.periods) if not x.endswith("P")), None)
    q = s.pdata.get(k) if k else None
    if q is None:
        return None, None, None, None
    e = q.ebitda.get("reported") or q.ebitda.get(s.bases.get(k))
    lev = q.total_debt / e if e and q.total_debt is not None else None
    fccr = (e - q.capex) / q.interest if e and q.interest and q.capex is not None else None
    cov = e / q.interest if e and q.interest else None
    return k, lev, fccr, cov


def show_similar_defaults(picks, defaults, industry, business, our_sic, rating, k, lev, fccr, cov=None,
                          stage=False, years_left=0.0) -> None:
    if not picks:
        return
    st.markdown(f"**The {len(picks)} defaults most like your bond**")
    ours = [f"business: {business.lower() if business else ('SEC code ' + our_sic if our_sic else 'unknown')}",
            f"rating: {rating or 'none'}"]
    if lev is not None:
        ours.append(f"leverage {lev:.1f}x")
    if cov is not None:
        ours.append(f"coverage {cov:.1f}x")
    if fccr is not None:
        ours.append(f"FCCR {fccr:.1f}x")
    rows = []
    for sm in picks:
        d = sm.default
        rows.append(R(d.company, [
            C(d.main_reason or ("unclear" if d.extra.get("research") else "not looked up")),
            C(d.rating_at_issue or "n.a."), C(_times_text(d.leverage), "", _ratio_hover("Debt ÷ EBITDA", d)),
            C(_times_text(d.extra.get("coverage_shown")), "", _ratio_hover("EBITDA ÷ interest", d)),
            C(_times_text(d.fccr), "", _ratio_hover("(EBITDA − capex) ÷ interest", d)), C(f"{sm.points}"),
            C("; ".join(sm.matches) or "Nothing close", "", "Not like ours: " + ("; ".join(sm.differences) or
                                                                                  "nothing"))], hover=_why_hover(d)))
    table(["Main reason", "Rating at issue", "Leverage", "Coverage", "FCCR", "Points", "Why similar"], rows,
          first="Company", col_cls=["left wrap", "", "", "", "", "", "left wrap"], slide=False)
    same = [d for d in defaults if d.industry == industry and dh.same_business(d, business, our_sic)]
    st.caption(md(
        f"Your bond ({k + ' ' if k else ''}{', '.join(ours)}; reported EBITDA, as for the defaults). Points out of "
        "100: same business 40, same S&P grade 25 (one grade apart 12), leverage within 1x 20 (2.5x: 10), FCCR "
        "within 1x 15 (2x: 7). Our rating is today's; theirs is at issue. " +
        (f"Their ratios are from about {years_left:.1f} years before they defaulted, the stage our bond is at "
         "today." if stage else "Their ratios are from the last annual report before they defaulted.") +
        ("" if same or not (business or our_sic) else
         f" No company in the same business defaulted since {dh.START_YEAR} in the list, so these are the "
         f"closest from elsewhere in {industry.lower()}.")))
    with st.expander("Why each of these defaulted, in the company's own words", expanded=False):
        for sm in picks:
            d = sm.default
            r = d.extra.get("research")
            st.markdown(f"**{esc(d.company)}** ({d.date}" + (f", {esc(d.default_type)}" if d.default_type else "") + ")")
            if not r and not d.paragraph:
                st.caption("Not looked up: " + ("this is a private company with no SEC filings, so there is "
                                                "nothing public to read."
                                                if not d.extra.get("cik") else "it will be the next time the page runs "
                                                                               "with an internet connection."))
                continue
            if not r:                                   # hand-researched (transportation)
                st.markdown(md(d.paragraph))
                st.caption(md(f"Main reason: {d.main_reason}. Source: {d.reason_source}: “{d.reason_quote}”"))
                continue
            if r.get("summary"):                        # written by an AI chat, quotes checked by the app
                s = r["summary"]
                st.markdown(md(s["summary"]))
                st.markdown(md(f"Main reason: **{s['main_reason'] or 'unclear'}**" +
                               (f"; also {', '.join(s['secondary_reasons'])}" if s["secondary_reasons"] else "") + "."))
                for q in s["quotes"]:
                    st.markdown(md(f"> “{q['quote']}”  \n> [{q['document']}, page {q['page']}]({q['url']})"))
                st.caption(f"Written by {s.get('written_by', 'Claude')} ({s['written_on']}) from the filing pages; every quote "
                           "was checked word for word against the filing by the app.")
                continue
            if r.get("error"):
                st.caption(f"Could not be looked up: {r['error']}.")
                continue
            reasons = (f"Main reason: **{r['main_reason']}**" if r["main_reason"] else
                       "Main reason: **unclear**: the filings do not say it plainly")
            if r["secondary_reasons"]:
                reasons += f"; also {', '.join(r['secondary_reasons'])}"
            st.markdown(md(reasons + "."))
            if not r["quotes"]:
                st.caption("No sentence in the filings read explains the default.")
            for q in r["quotes"]:
                st.markdown(md(f"> “{q['quote']}”  \n> [{q['document']}, page {q['page']}]({q['url']})"))
        st.caption("Sentences are copied word for word from SEC filings found by the app: the bankruptcy or default "
                   "8-K and its press release, and the last 10-K and 10-Q before the default. The main reason is "
                   "picked by matching key words in them (no AI). Page numbers count the filing's own page breaks.")
    show_summary_route(picks)


def show_summary_route(picks: list) -> None:
    """Free written summary: the app gathers the filing pages into a file, the user asks an AI chat, pastes the
    answer back, and the app checks every quote against the pages before keeping it."""
    can = [sm.default for sm in picks if sm.default.extra.get("cik") and not (
        (sm.default.extra.get("research") or {}).get("error"))]
    if not can:
        return
    with st.expander("Get a written summary of a default from your AI chat (free)", expanded=False):
        st.caption("The sentences above are picked by key words. For a written paragraph instead: pick a default, "
                   "(1) prepare and download its file, (2) attach it in a NEW conversation with your AI of choice "
                   "(Claude preferred) and send the message below, (3) paste the AI's response here. The app checks every quote against the filing "
                   "before keeping the summary, and saves only the summary (never the filings).")
        names = {f"{d.company} ({d.date})": d for d in can}
        label = st.selectbox("Default", list(names), key="sum_pick")
        d = names[label]
        key = dres.key_of(d)
        done = (d.extra.get("research") or {}).get("summary")
        if done:
            st.success(f"Already summarized on {done['written_on']}: it is shown above. You can write it again "
                       "below.")
        docs_all = ss.setdefault("sum_docs", {})
        if st.button("(1) Prepare the file (reads the filings again, about 10 seconds)", key="sum_prep"):
            with st.spinner("Reading the SEC filings..."):
                try:
                    docs_all[key] = dres.find_documents(d)
                except dres.ResearchError as e:
                    st.error(f"The filings could not be read: {e}.")
        docs = docs_all.get(key)
        if not docs:
            return
        st.download_button("Download the file for your AI", dres.summary_file(d, docs),
                           file_name=f"{slug(d.company)}_default_for_ai.txt", mime="text/plain", key="sum_dl")
        st.markdown("**(2) The message to send with the file**")
        st.code(dres.SUMMARY_MESSAGE, language=None, wrap_lines=True)
        sum_ai = ai_picker("sum_ai")
        reply = st.text_area("(3) Paste the AI's response here", key=f"sum_reply_{key}", height=120,
                             placeholder='The response starts with {"summary": ...')
        if st.button("Check and save the summary", key="sum_check", type="primary"):
            result, problems = dres.check_summary(reply, docs, sum_ai) if reply.strip() else (
                None, ["The reply box is empty: paste the AI's whole response, starting with {."])
            if problems:
                st.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in problems[:8])))
                st.caption("Send this in the same conversation, then paste its new reply:")
                st.code(dres.fix_message(problems), language=None, wrap_lines=True)
            else:
                dres.save_summary(d, result)
                docs_all.pop(key, None)
                st.rerun()


CAT_TABLES = {"debt": ["fccr"], "liens": ["permissions liens"], "rp": ["permissions rp"],
              "bank_tests": ["covenant tests"]}


HANDBOOK_URL = "https://www.stblaw.com/docs/default-source/Publications/leveraged-finance-101---a-covenant-handbook"
