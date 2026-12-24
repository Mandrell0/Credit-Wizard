"""Credit Wizard screens: Build and Improve the Model (projections, analysts' forecasts).

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# ------------------------------------------------------------------------------------------- Projection building
PB_INTRO = """**Projection building** asks about every number the app projects, so the projections are the team's own
calls, researched and defended, not the history carried forward. Each projected line gets at least one question for
the **Base case** (each segment's volume and price, down to weight per shipment or working days; every cost line;
wage inflation and productivity; capex, D&A, dividends, buybacks, working capital, cash and debt; every line of the
model export), and the lines a downturn moves get **Downside** questions too: how deep, how long, how fast the
recovery, and what each line does in it. Deals and plans found in the documents (sales, acquisitions, cost programs,
new capacity, buyback plans) get their own questions.

Each question offers **management's guidance** when the documents give it, **ranges** around guidance and history,
**the history** itself, **Let Credit Wizard decide** (the app's own rule: guidance first, then history) and
**Other**, where you write your view in your own words ("buybacks $200mm a year above guidance", "price slows to
inflation after 2027") and Credit Wizard turns it into numbers, with a realistic alternative when the number looks
far out. Your answers set the starting numbers in the **Revenue Build**, **Cost Build** and **Full Model Export**
tabs (its Weak case comes from your Downside answers), and every answer and its reason goes on the export's
Projection Explanations tab. Changes you make by hand in the build tabs still win."""
PB_BEFORE = """**Before you start**, research the company and its industry: the questions are hard on purpose, and an
answer you can't defend is worse than letting Credit Wizard decide. Read at least the latest 10-K's MD&A and segment
note, the last two earnings calls, the investor presentation and the 10-Qs since the 10-K; know what the industry's
demand data says (the Revenue build tab's Industry demand check) and what peers are guiding."""


def pb_slug(company: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (company or "company").lower()).strip("_")[:40] or "company"


def pb_answers(company: str) -> dict:
    """This person's answers for the company, kept in their own session, so two people working on the same company
    never share or overwrite each other's answers. They start from the answers saved with the company, when a saved
    company is loaded and someone saved its answers."""
    store = ss.setdefault("pb_ans", {})
    k = pb_slug(company)
    c = ss.get("saved_company")
    c = c if c and c != NONE_SAVED else ""
    key = f"{k}@{c}" if c else k
    if key not in store:
        got = {}
        if c:
            try:
                got = json.loads(_saved_file(c, saved_docs.READINGS, f"seg__answers_{k}.json",
                                             ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR)))
            except Exception:                           # noqa: BLE001  (none saved yet, or the store is down)
                got = {}
        store[key] = got or dict(store.get(k, {}))      # nothing saved with it: keep what this person answered
    return store[key]


def pb_save(company: str) -> None:
    """Answers stay in this person's session: nothing is written where others would read it (see pb_share)."""
    pb_answers(company)


def pb_share(company: str) -> str:
    """Save this person's answers with the loaded saved company, so whoever loads it next starts from them.
    Returns what happened, in a line for the screen."""
    c = ss.get("saved_company")
    if not c or c == NONE_SAVED:
        return ""
    k = pb_slug(company)
    data = json.dumps(pb_answers(company), indent=1, default=str)
    try:
        saved_store().save(c, [(saved_docs.READINGS, f"seg__answers_{k}.json", data.encode("utf-8"))])
        ss["saved_version"] = ss.get("saved_version", 0) + 1
    except Exception as e:                              # noqa: BLE001  (see saved_store)
        return f"Could not save the answers with {c}: {e}"
    return f"Saved with {c}: whoever loads it next starts from these answers."


def pb_core(key: tuple, h, guides: list, lists: list = None) -> tuple:
    """(questions, events) for the Revenue and Cost builds and the deals in the documents, made from the app's own
    builds (so "Let Credit Wizard decide" shows the app's numbers)."""
    cache = ss.setdefault("pb_core", {})
    got = cache.get(key)
    if got and (lists is None or got[2]):
        return got[0], got[1]
    a = _segment_raw(key, h, guides, False, "base")
    da = _segment_raw(key, h, guides, False, "downside")
    c = _cost_raw(key, h, guides, False, False, "base")
    dc = _cost_raw(key, h, guides, False, False, "downside")
    evs = []
    if lists:
        evs = events_engine.attach_questions(events_engine.find([d for d, _ in lists], [x.name for x in a.segments]), a)
    elif got:
        evs = got[1]
    qs = quest.questions(a, c, guides, da, dc, events=evs)
    cache[key] = (qs, evs, lists is not None or bool(got and got[2]))
    return qs, evs


def pb_context(key: tuple, h, guides: list):
    """(questions, answers, deal effects) when this company has answers that change something, else None (the
    app's own projections, exactly as before)."""
    ans = pb_answers(h.company)
    if not any((v or {}).get("pick") not in (None, quest.DECIDE) for v in ans.values()):
        return None
    qs, evs = pb_core(key, h, guides)
    eff = events_engine.effects(evs, ans, _segment_raw(key, h, guides, False, "base")) if evs else None
    return qs, ans, eff


def pb_for_model(b):
    """(questions, answers, effects, context) for the company being exported, when Projection building has answers
    for it."""
    ctx = ss.get("pb_active")
    if not ctx:
        return None
    key, h, guides = ctx
    if not (ai.same_company(b.company, h.company) or (b.ticker and b.ticker.lower() in h.company.lower())):
        return None
    pb = pb_context(key, h, guides)
    if pb is None:
        return None
    return pb[0], pb[1], pb[2], ctx


def pb_into_model(b, qs, ans, eff, ctx) -> None:
    """The answers onto the export: its own assumptions, the deals' cash, the Weak case and the explanations."""
    key, h, guides = ctx
    mq = quest.model_questions(b, guides, None)
    quest.apply_model(b, mq, ans)
    if eff is not None:
        b.notes += events_engine.apply_model(b, eff, h.units)
    try:
        b.weak = pb_weak(key, h, guides, b, qs + mq, ans)
    except Exception:                                   # noqa: BLE001  (the Weak case keeps the template's steps)
        b.weak = quest.weak_case(b, mq, ans)
    b.answers_explained = quest.explanations(qs + mq, ans)


def pb_weak(key, h, guides, b, qs, ans) -> dict:
    """The export's Weak case from the Downside answers: revenue growth and the EBITDA margin against the Base case,
    year by year, and the capex and buyback cuts."""
    ys = [b.last_year + n for n in range(1, 6)]
    base_a = ss.get("export_rev_build") or segment_analysis(key, h, guides, False, "base")
    da = segment_analysis(key, h, guides, False, "downside")
    sbuild.compute(da, ss.get("rev_edits_downside_0", {}))

    def g(d, y):
        return d[y] / d[y - 1] - 1 if d.get(y - 1) and d.get(y) is not None else 0.0
    out = {"rev": [g(da.total, y) - g(base_a.total, y) for y in ys]}
    base_c = ss.get("export_cost_build")
    if base_c is not None:
        dc = cost_analysis(key, h, guides, False, False, "downside")
        cbuild.compute(dc, da, ss.get("cost_edits_downside_00", {}))

        def m(c, a, y):
            e, r = c.total("Adjusted EBITDA").get(y), a.total.get(y)
            return e / r if e is not None and r else 0.0
        out["margin"] = [m(base_c, base_a, y) - m(dc, da, y) for y in ys]
    out.update(quest.weak_case(b, qs, ans))          # the total revenue answer, when the export has no Revenue build
    return out


def pb_model_questions(h, guides: list) -> list:
    """The Full model export's questions (cash, balance sheet, capital and every fitted line), once the company's
    filings are read from SEC."""
    got = ss.get("pb_model")
    if not got or not ai.same_company(got[0], h.company):
        rows = sec_company_list()
        hits = sec_facts.find(h.company, rows) or sec_facts.find(re.sub(r",? (inc|corp|corporation|co|ltd|plc)\.?$",
                                                                      "", h.company, flags=re.I), rows)
        if not hits:
            st.caption(sec_miss(rows, "The company isn't found on SEC by its name, so the model export's questions "
                                      "can't be added."))
            return []
        ticker, name, cik = hits[0]
        st.markdown(md(f"**The model export's questions** (capex, D&A, dividends, buybacks, cash, debt and every "
                       f"balance sheet line) need {esc(name)}'s filings from SEC."))
        if not st.button(f"Add the model export's questions for {name}", key="pb_model_go"):
            return []
        with st.spinner(BUILD_SPINNER):
            built = build_company_model(cik, ticker, answers=False, workbook=False)
        if isinstance(built, str):
            st.warning(built)
            return []
        b, _, fit, _ = built
        ss["pb_model"] = got = (h.company, b, fit)
    _, b, fit = got
    return quest.model_questions(b, guides, fit)


def _pb_sections(qs: list) -> list:
    out = []
    for case in (quest.BASE, quest.DOWN):
        for q in qs:
            if q.case == case and (case, q.section) not in out:
                out.append((case, q.section))
    return out


def _pb_pick(company: str, qid: str) -> None:
    ans = pb_answers(company)
    pick = ss.get(f"pbr_{qid}")
    cur = ans.setdefault(qid, {})
    cur["pick"] = pick
    if pick != quest.OTHER:
        cur.pop("values", None)


def _pb_use(company: str, qid: str, values: dict, text: str, how: str) -> None:
    ans = pb_answers(company)
    ans[qid] = {"pick": quest.OTHER, "text": text, "values": {str(y): v for y, v in values.items()}, "why": how}


def _pb_go(step: int, n: int) -> None:
    ss["pb_idx"] = max(0, min(n - 1, ss.get("pb_idx", 0) + step))


def pb_question(q, company: str) -> None:
    ans = pb_answers(company)
    cur = ans.get(q.id) or {}
    with st.container(border=True):
        st.markdown(md(f"**{esc(q.text)}**"))
        if q.history:
            st.caption(md("In the 10-Ks: " + ", ".join(f"{y}: {quest.show(q.kind, v, q.unit)}"
                                                      for y, v in sorted(q.history.items()) if v is not None)))
        st.caption(md(f"What to research: {q.research}"))
        if q.note:
            st.caption(md(q.note))
        shown = q.options + [o for o in q.retired if o.id == cur.get("pick")]   # an older answer stays visible
        ids = [o.id for o in shown] + [quest.OTHER]
        labels = {o.id: o.label for o in shown}
        labels[quest.OTHER] = "Other: write your own view"
        st.radio("Your answer", ids, index=ids.index(cur["pick"]) if cur.get("pick") in ids else None,
                 format_func=lambda i: md(labels.get(i, i)), key=f"pbr_{q.id}", label_visibility="collapsed",
                 on_change=_pb_pick, args=(company, q.id))
        pick = ss.get(f"pbr_{q.id}", cur.get("pick"))
        o = q.option(pick) if pick else None
        if o is not None and o.source:
            st.caption(md(f"Source: {esc(o.source)}"))
        if pick != quest.OTHER:
            return
        text = st.text_area("Your view, in your own words", value=cur.get("text", ""), key=f"pbt_{q.id}",
                            placeholder="e.g. \"a little more than guidance\", \"4% a year, then 3% from 2028\", "
                                        "\"$200mm more than last year\"", height=70)
        if cur.get("values") and cur.get("text") == text:
            st.success(md(f"Saved: {esc(quest.show_values(q, {int(y): v for y, v in cur['values'].items()}))}. "
                          f"{esc(cur.get('why', ''))}"))
        if not text.strip() or (cur.get("values") and cur.get("text") == text):
            return
        r = stance.read(text, q)
        if not r.ok:
            st.warning(r.how)
            return
        shown = quest.show_values(q, r.values) if q.kind != quest.CHOICE else r.how
        st.info(md(f"**How Credit Wizard read this:** {esc(r.how)} → **{esc(shown)}**"))
        for w in r.warnings:
            st.warning(w)
        c1, c2 = st.columns(2)
        c1.button("Use this", key=f"pbu_{q.id}", type="primary", on_click=_pb_use,
                  args=(company, q.id, r.values, text, r.how))
        if r.suggestion:
            c2.button(f"Use the realistic number ({quest.show_values(q, r.suggestion)})", key=f"pbs_{q.id}",
                      on_click=_pb_use, args=(company, q.id, r.suggestion, text, r.how + " " + r.suggestion_how))


@st.dialog("Projection building", width="large")
def pb_dialog(company: str) -> None:
    qs = ss.get("pb_dialog_qs") or []
    secs = _pb_sections(qs)
    if not secs:
        st.write("No questions.")
        return
    i = min(ss.get("pb_idx", 0), len(secs) - 1)
    case, sec = secs[i]
    these = [q for q in qs if q.case == case and q.section == sec]
    done = quest.answered(qs, pb_answers(company))
    st.progress(done["answered"] / max(1, len(qs)),
                text=f"{done['answered']} of {len(qs)} answered · part {i + 1} of {len(secs)}")
    st.markdown(f"### {'Base case' if case == quest.BASE else 'Downside case'}: {sec}")
    if i == 0 or secs[i - 1][0] != case:
        st.caption("Base case: what you expect." if case == quest.BASE else
                   "Downside case: a downturn before the bond matures. The economy questions set its shape; each "
                   "line's questions set how hard it is hit.")
    for q in these:
        pb_question(q, company)
    c1, c2, c3, c4 = st.columns(4)
    c1.button("← Back", key="pb_back", disabled=i == 0, on_click=_pb_go, args=(-1, len(secs)))
    c2.button("Next →", key="pb_next", disabled=i >= len(secs) - 1, on_click=_pb_go, args=(1, len(secs)),
              type="primary")
    if c3.button("Let Credit Wizard decide the rest of this part", key="pb_rest"):
        ans = pb_answers(company)
        for q in these:
            if not (ans.get(q.id) or {}).get("pick"):
                ans[q.id] = {"pick": quest.DECIDE}
                ss[f"pbr_{q.id}"] = quest.DECIDE
        st.rerun(scope="fragment")
    if c4.button("Save and close", key="pb_close"):
        pb_save(company)
        st.rerun()


def show_pb_tab(tenks: list, sample: bool, guide_ups: list, gd_sample: bool) -> None:
    st.subheader(PB_TAB)
    st.markdown(md(PB_INTRO))
    got = build_inputs(tenks, sample, guide_ups, gd_sample, "questionnaire")
    if got is None:
        return
    h, guides, lists, key = got
    ss["pb_active"] = (key, h, guides)
    qs, evs = pb_core(key, h, guides, lists)
    with st.container(border=True):
        st.markdown(md(PB_BEFORE))
        with st.expander("The reading list"):
            st.markdown(md("\n".join(f"- {x}" for x in READ_LIST)))
        if evs:
            st.markdown("**Deals and plans found in the documents** (each gets its own questions):")
            for e in evs:
                st.markdown(md(f"- **{esc(e.title)}**: {esc(e.source())}"))
        elif not lists:
            st.caption("Upload management's guidance documents (earnings call, presentation, 10-Q) on the left to add "
                       "management's guidance to the options and questions about deals and plans they mention.")
    mq = pb_model_questions(h, guides)
    allq = qs + mq
    ss["pb_dialog_qs"] = allq
    ans = pb_answers(h.company)
    n = quest.counts(allq)
    done = quest.answered(allq, ans)
    st.markdown(md(f"#### {len(allq)} questions for {esc(h.company)}: {n[quest.BASE]} Base case, "
                   f"{n[quest.DOWN]} Downside"))
    st.dataframe(pd.DataFrame([{"Part": sec, "Base case": v[quest.BASE], "Downside": v[quest.DOWN]}
                               for sec, v in n["sections"].items()]), hide_index=True, width="stretch")
    st.progress(done["answered"] / max(1, len(allq)),
                text=f"{done['answered']} answered ({done['decide']} left to Credit Wizard), {done['left']} to go")
    c1, c2, c3 = st.columns(3)
    if c1.button("Start the questions" if not done["answered"] else "Continue the questions", key="pb_open",
                 type="primary"):
        pb_dialog(h.company)
    if c2.button("Let Credit Wizard decide everything left", key="pb_all", disabled=not done["left"]):
        for q in allq:
            if not (ans.get(q.id) or {}).get("pick"):
                ans[q.id] = {"pick": quest.DECIDE}
        pb_save(h.company)
        st.rerun()
    if c3.button("Clear every answer", key="pb_clear", disabled=not done["answered"]):
        ans.clear()
        for k in [k for k in ss.keys() if str(k).startswith(("pbr_", "pbt_"))]:
            del ss[k]
        pb_save(h.company)
        st.rerun()
    c = ss.get("saved_company")
    if done["answered"]:
        if c and c != NONE_SAVED:
            if st.button(f"Save these answers with {c}", key="pb_share",
                         help="Your answers are yours alone until you press this: then everyone who loads "
                              f"{c} from Saved Companies starts from them."):
                ss["pb_share_msg"] = pb_share(h.company)
            if ss.get("pb_share_msg"):
                st.caption(ss["pb_share_msg"])
        else:
            st.caption("Your answers are yours alone and last while this page is open. To keep them or share them "
                       "with the team, save the company under Saved Companies on the left, then save the answers "
                       "with it here.")
    rows = quest.explanations(allq, ans)
    if rows:
        st.markdown("**Your answers** (they go on the export's Projection Explanations tab)")
        st.dataframe(pd.DataFrame([{"Part": a, "Question": b_, "Answer": c_, "Reason": d_} for a, b_, c_, d_ in rows]),
                     hide_index=True, width="stretch")
        st.caption(tab_links("The Revenue Build, Cost Build and Full Model Export tabs now start from these answers."),
                   unsafe_allow_html=True)


def show_segment_tab(tenks: list, sample: bool, guide_ups: list, gd_sample: bool) -> None:
    st.subheader(BUILD_TABS[0])
    got = build_inputs(tenks, sample, guide_ups, gd_sample, "revenue build")
    if got is None:
        return
    h, guides, lists, key = got
    case, simple = build_switches("rev")
    a = segment_analysis(key, h, guides, simple, case)
    st.markdown(md(SEG_INTRO))
    if simple:
        st.caption(SIMPLE_REV)
    if case == "downside":
        st.info(" ".join(a.notes))
    elif guides:
        st.caption(f"Management's guidance used: {len(lists)} document{'s' if len(lists) != 1 else ''} read in the "
                   "first tab. " + " ".join(a.notes))
    else:
        st.caption(NO_GUIDANCE + " " + " ".join(a.notes))
    prefix = f"rev{case[0]}{int(simple)}"
    edits = {}
    for s in a.segments:
        with st.container(border=True):
            st.markdown(f"#### {esc(s.name)}")
            segment_about(h, s.name)
            st.caption(f"Built from {'volume × price' if s.method == 'volume x price' else 'growth'}: {s.how}")
            slot = st.empty()
            st.markdown("**Change the projections** (growth and shares in %; days as days)")
            e = segment_editor(a, s, prefix)
            tag = prefix + _seg_tag(s.name)
            c1, c2 = st.columns([1, 3], vertical_alignment="center")
            c1.button("Reset to the app's projections", key=f"sb_reset_{tag}", on_click=reset_segment, args=(tag,),
                      disabled=not e)
            if e:
                n = sum(len(v) for v in e.values())
                c2.caption(f"{n} input{'s' if n != 1 else ''} changed (marked in the table above).")
            edits.update(e)
            sbuild.compute(a, edits)
            with slot.container():
                build_table(a, s, edits)
            why_numbers(s, e, case)
    sbuild.compute(a, edits)
    ss[f"rev_edits_{case}_{int(simple)}"] = edits      # the Cost build tab works from the revenue as changed here
    if case == "base":
        ss["export_rev_build"] = a                     # the Full model export's Segment analysis tab uses it
        ss.pop("export_cost_build", None)              # set again by the Cost build tab, from this same revenue
    st.markdown("#### All segments")
    tot = [sbuild.Row(s.name + " revenue", a.units, s.revenue, "calc") for s in a.segments]
    if any(abs(v or 0) > 1e-9 for v in a.other.values()):
        tot.append(sbuild.Row("Other (the reported total less the segments)", a.units, a.other, "calc"))
    tot.append(sbuild.Row("Total revenue", a.units, a.total, "total"))
    tot.append(sbuild.Row("Growth", "%", {y: a.total[y] / a.total[y - 1] - 1 for y in a.total
                                         if y - 1 in a.total and a.total[y - 1]}, "growth"))
    if case == "downside":
        base = segment_analysis(key, h, guides, simple, "base")
        sbuild.compute(base, ss.get(f"rev_edits_base_{int(simple)}", {}))
        tot.append(sbuild.Row("Base case total revenue", a.units, base.total, "calc", note="for comparison"))
    build_table(a, sbuild.Segment("All", "", "", [], rows=tot), {})
    revenue_chart(a)
    if case == "downside":
        down = a
    else:
        down = segment_analysis(key, h, guides, simple, "downside")
        sbuild.compute(down, ss.get(f"rev_edits_downside_{int(simple)}", {}))
    industry_demand(h.company, a, down)
    excel_download(a, None, h.company, "revenue_build", "rev_xlsx")
    st.caption(tab_links("Costs and adjusted EBITDA are in the Cost build tab; its Excel download has both builds."),
               unsafe_allow_html=True)


COST_INTRO = """Each segment's costs, **line by line as the 10-K reports them**, projected as in CREDIT's XPO model:
**salaries** from wage inflation × volume growth less a productivity gain (set from management's margin guidance);
**other costs as a share of revenue**; lines that swing (gains on sales, pension) at their average; corporate held
flat. The result is each segment's **adjusted EBITDA** and **operating ratio**. **Light blue rows are inputs**: change
them under each segment. Hover over a line's name for what it is and how it is projected."""


def ebitda_chart(c) -> None:
    rows = []
    for s in c.segments:
        for y in c.years:
            if s.margin.get(y) is not None:
                rows.append({"Year": f"{y}{'E' if y in c.projected else ''}", "Segment": s.name,
                             "Margin": s.margin[y], "Kind": "Projected" if y in c.projected else "Actual"})
    if not rows:
        return
    df = pd.DataFrame(rows)
    base = alt.Chart(df).encode(
        x=alt.X("Year:N", sort=None, title=None),
        y=alt.Y("Margin:Q", title="Adjusted EBITDA margin", axis=alt.Axis(format=".0%")),
        color=alt.Color("Segment:N", legend=alt.Legend(orient="top", title=None)),
        tooltip=["Segment", "Year", alt.Tooltip("Margin:Q", format=".1%")])
    line = base.mark_line(strokeWidth=2) + base.mark_point(filled=True, size=60).encode(
        opacity=alt.condition(alt.datum.Kind == "Projected", alt.value(0.55), alt.value(1.0)))
    cw_chart(line.properties(height=260), width="stretch")


def guidance_checks(checks: list) -> None:
    """Management's guidance for margins and the operating ratio, against the build as it stands."""
    if not checks:
        return
    items = []
    for what, v, unit, met, src in checks:
        mark = "<span class='ok'>✓ meets it</span>" if met else "<span class='bad'>✗ misses it</span>"
        name = tip(f"<span class='g'>{esc(what)}</span>", src)
        items.append(f"<li>{name}: the build gives "
                     f"<b>{v:,.1f}{esc(unit)}</b> {mark}</li>")
    st.markdown("**Management's guidance**<ul class='gchk'>" + "".join(items) + "</ul>", unsafe_allow_html=True)


def wage_check(company: str, c) -> None:
    """The industry's wage growth on FRED next to the cost build's wage inflation, where a segment projects
    salaries from wage inflation."""
    wage_rows = [(s.name, r) for s in c.segments for r in s.rows if r.name == "Wage inflation"]
    if not wage_rows:
        return
    found = dh.lookup_sic(company)
    industry = dh.industry_of_sic(found["sic"]) if found else None
    sid = fred.wage_series(industry)
    s = fred_series((sid,), dt.date.today().isoformat()).get(sid)
    if not s or not s.obs:
        return
    who = s.title.replace("Average Hourly Earnings of All Employees, ", "").replace("Total Private",
                                                                                     "all private-sector jobs")
    st.markdown("#### Wage inflation check (FRED)")
    g, last = s.growth(), s.last12_growth()
    st.caption(md(f"Average hourly pay for US workers in **{who}**"
                  + (f" (the company's industry: {industry})" if industry else "")
                  + " against the wage inflation in the build above. Calendar years for the industry."
                  + (f" Latest 12 months (to {last[0][:7]}): **{last[1] * 100:+.1f}%** on the 12 before."
                     if last and last[1] is not None else "")))
    rows = [sbuild.Row(f"Industry: hourly pay, {who}", "%", {y: v for y, v in g.items() if y in c.years}, "growth")]
    rows += [sbuild.Row(f"{name}: wage inflation", "%", r.values, "growth") for name, r in wage_rows]
    build_table(c, sbuild.Segment("Wages", "", "", [], rows=rows), {})
    st.caption(md("Company pay can grow faster or slower than the industry's (union contracts, mix of jobs, "
                  f"location). Source: {s.source()}"))


def show_cost_tab(tenks: list, sample: bool, guide_ups: list, gd_sample: bool) -> None:
    st.subheader(BUILD_TABS[1])
    got = build_inputs(tenks, sample, guide_ups, gd_sample, "cost build")
    if got is None:
        return
    h, guides, lists, key = got
    case, csimple = build_switches("cost")
    rsimple = bool(ss.get("simple_rev"))
    a = segment_analysis(key, h, guides, rsimple, case)
    rev_edits = ss.get(f"rev_edits_{case}_{int(rsimple)}", {})
    sbuild.compute(a, rev_edits)
    c = cost_analysis(key, h, guides, rsimple, csimple, case)
    if not c.segments:
        st.info("The 10-Ks give no costs by segment, so there is nothing to build from: project costs as a share of "
                "revenue (see How to project each line in the Projections tab).")
        return
    st.markdown(md(COST_INTRO))
    if csimple:
        st.caption(SIMPLE_COST)
    if case == "downside":
        st.info(" ".join(c.notes))
    else:
        st.caption((f"Management's guidance used: {len(lists)} document{'s' if len(lists) != 1 else ''} read in the "
                    "first tab. " + " ".join(c.notes)) if guides else
                   NO_GUIDANCE)
    st.caption(tab_links(f"Revenue: the {'simple' if rsimple else 'detailed'} {case} case from the Revenue build tab"
                         + (", as you changed it." if rev_edits else ".")), unsafe_allow_html=True)
    prefix = f"cost{case[0]}{int(rsimple)}{int(csimple)}"
    edits = {}
    for s in c.segments:
        with st.container(border=True):
            st.markdown(f"#### {esc(s.name)}")
            segment_about(h, s.name)
            st.caption(s.how)
            slot = st.empty()
            st.markdown(f"**Change the projections** (shares and rates in %; amounts in {esc(c.units)})")
            e = segment_editor(c, s, prefix=prefix)
            tag = prefix + _seg_tag(s.name)
            c1, c2 = st.columns([1, 3], vertical_alignment="center")
            c1.button("Reset to the app's projections", key=f"cb_reset_{tag}", on_click=reset_segment, args=(tag,),
                      disabled=not e)
            if e:
                n = sum(len(v) for v in e.values())
                c2.caption(f"{n} input{'s' if n != 1 else ''} changed (marked in the table above).")
            edits.update(e)
            cbuild.compute(c, a, edits)
            with slot.container():
                build_table(c, s, edits)
            why_numbers(s, e, case)
    cbuild.compute(c, a, edits)
    ss[f"cost_edits_{case}_{int(rsimple)}{int(csimple)}"] = edits
    if case == "base":                                 # the Full model export: both builds replace Segment analysis
        ss["export_rev_build"], ss["export_cost_build"] = a, c
    wage_check(h.company, c)
    st.markdown("#### All segments")
    st.caption("The cost lines for the whole company, the lines of the income statement they feed: "
               + ("the 10-K's totals for actual years, the segments added up for projected years." if not csimple else
                  "the segments added up."))
    items = list(dict.fromkeys(k for s in c.segments for k in s.costs))
    tot = [sbuild.Row("Total revenue", c.units, a.total, "calc", note="from the Revenue build tab")]
    tot += [sbuild.Row(item, c.units, c.total(item), "calc", source=c.source(item)) for item in items]
    ebitda = c.total("Adjusted EBITDA")
    tot.append(sbuild.Row("Adjusted EBITDA", c.units, ebitda, "total", source=c.source("Adjusted EBITDA")))
    tot.append(sbuild.Row("Adjusted EBITDA margin", "%", {y: ebitda[y] / a.total[y] for y in ebitda
                                                          if a.total.get(y)}, "calc"))
    if case == "downside":
        base_a = segment_analysis(key, h, guides, rsimple, "base")
        sbuild.compute(base_a, ss.get(f"rev_edits_base_{int(rsimple)}", {}))
        base_c = cost_analysis(key, h, guides, rsimple, csimple, "base")
        cbuild.compute(base_c, base_a, ss.get(f"cost_edits_base_{int(rsimple)}{int(csimple)}", {}))
        tot.append(sbuild.Row("Base case adjusted EBITDA", c.units, base_c.total("Adjusted EBITDA"), "calc",
                              note="for comparison"))
    build_table(c, sbuild.Segment("All", "", "", [], rows=tot), {})
    if case == "downside" and guides:
        st.caption("The downside is not meant to meet management's guidance: the list shows how far below it falls.")
    guidance_checks(cbuild.check(c, guides))
    ebitda_chart(c)
    excel_download(a, c, h.company, "revenue_and_cost_build", "cost_xlsx")


def excel_download(a, c, company: str, what: str, key: str) -> None:
    """The build as an Excel file with live formulas: the case, version and changes shown on this tab."""
    case = "downside" if a.case == "downside" else "base"
    simple = a.simple or (c is not None and c.simple)
    st.download_button(
        f"Download the {'revenue and cost builds' if c is not None else 'revenue build'} (Excel)",
        data=build_excel.workbook(a, c, company or ""), key=key,
        file_name=f"{slug(company or 'company')}_{what}_{case}{'_simple' if simple else ''}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.caption(f"The {case} case{', simple version,' if simple else ''} with your changes. One sheet per segment "
               "and a summary; the projected years are formulas, so changing a light-blue input in Excel "
               "recalculates everything below it.")


MODEL_TAB_SCRIPT = """
<script>
// A link like <a class='tablink' href='#tab-Revenue-build'> opens that tab of the modeling function and scrolls to
// its top. It clicks the tab itself, so nothing reloads and nothing typed is lost.
const doc = window.parent.document;
if (!doc.body.dataset.cwTabLinks) {
  doc.body.dataset.cwTabLinks = '1';
  doc.addEventListener('click', (e) => {
    const a = e.target.closest('a.tablink');
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    const want = decodeURIComponent(a.getAttribute('href').replace('#tab-', '')).replace(/-/g, ' ');
    const tab = [...doc.querySelectorAll('.st-key-model_tabs [role="tab"]')].find(b => b.innerText.trim() === want);
    if (!tab) return;
    tab.click();
    const box = doc.querySelector('.st-key-model_tabs');
    if (box) box.scrollIntoView({block: 'start'});
  }, true);
}
</script>
"""


EXTRACT_CACHE = Path(os.environ.get("CREDIT_EXTRACT_CACHE") or ROOT / "extraction_cache")
SAVED_DIR = ROOT / "saved_companies"
NONE_SAVED = "None: upload above"
# each upload box and the kind of document it holds (what gets saved, and what a saved company fills)
UPLOAD_KINDS = [("review_upload", "model"), ("model_uploads", "bond_models"), ("doc_uploads", "bond_documents"),
                ("seg_upload", "tenks"), ("slide_seg_upload", "tenks"), ("gd_upload", "guidance"),
                ("slide_gd_upload", "guidance"), ("pf_guides", "guidance"), ("pu_deck", "pitch_deck"),
                ("pu_report", "pitch_report")]


@st.cache_resource(show_spinner=False)
def _store_for(key: str, engine_version: str):
    return saved_docs.store(SAVED_DIR)


# Saved companies live outside the app (GitHub), so any failure there shows a message and never stops the app.
# Catching saved_docs.SaveError alone wasn't enough: after an update, a store made before it raises the OLD
# SaveError class, which the new `except saved_docs.SaveError` doesn't recognise.


def saved_store():
    """Read the settings on every run, so secrets added while the app runs are used straight away. A new engine
    (after a push) gets a new store: an old one would raise errors of the old engine's classes, which the
    `except saved_docs.SaveError` lines would not catch."""
    return _store_for(saved_docs.store_key(SAVED_DIR), ENGINE_VERSION)


@st.cache_data(ttl=600, show_spinner=False)
def _store_check(key: str, engine: str) -> tuple:
    """(True/False/None, message) for where saved documents go: checked once every 10 minutes per store."""
    s = saved_store()
    if not hasattr(s, "check"):
        return None, ("Not connected to GitHub: saved documents and readings stay in the app's own folder. On the "
                      "live app that folder is cleared whenever the app restarts or is updated, so documents "
                      "would have to be read through the AI again.")
    try:
        return True, s.check()
    except Exception as e:                # noqa: BLE001  (see saved_store)
        return False, f"Saving to the team's GitHub folder does not work: {e}"


@st.cache_data(ttl=600, show_spinner=False)
def _early_token_check(key: str, engine: str, has_repo: bool, has_token: bool) -> list:
    """The early check's messages, asked for once every 10 minutes per store (a new token is checked at once)."""
    s = saved_store()
    return token_watch.early(saved_docs._setting("SAVED_DOCS_REPO"), saved_docs._setting("SAVED_DOCS_TOKEN"),
                             lambda: s)


def early_token_warning() -> None:
    """Top of every function: a problem with the team's GitHub token, said before anyone starts work that could not
    be saved. Nothing shows when all is well or when saving to GitHub isn't set up."""
    if os.environ.get("CREDIT_SAVED_DIR"):               # a folder is used instead of GitHub (tests)
        return
    repo, token = (bool(saved_docs._setting(x)) for x in ("SAVED_DOCS_REPO", "SAVED_DOCS_TOKEN"))
    for level, msg in _early_token_check(saved_docs.store_key(SAVED_DIR), ENGINE_VERSION, repo, token):
        (st.error if level == "error" else st.warning)(md(msg))


def store_status() -> None:
    ok, msg = _store_check(saved_docs.store_key(SAVED_DIR), ENGINE_VERSION)
    if ok is None:
        st.caption(msg)
    elif ok is False:
        st.error(msg)
    else:
        st.caption("✓ Connected to the team's private GitHub folder: saved documents and what the AI has read "
                   "from them last through restarts and updates.")
        if msg:
            st.warning(msg)


@st.cache_data(ttl=60, show_spinner=False)          # companies others save show within a minute
def _saved_listing(version: int, key: str) -> dict:
    return saved_store().listing()


@st.cache_data(show_spinner=False, max_entries=80)
def _saved_file(company: str, kind: str, name: str, version: int, key: str) -> bytes:
    return saved_store().read(company, kind, name)


def saved_listing() -> dict:
    try:
        return _saved_listing(ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR))
    except Exception as e:                # noqa: BLE001  (see saved_store)
        st.warning(f"Saved companies are not available right now: {e}")
        return {}


def saved(kind: str) -> list:
    """The picked company's saved documents of this kind, as uploads. The two model kinds stand in for each
    other, so a model saved in one function is there in the other."""
    c = ss.get("saved_company")
    if not c or c == NONE_SAVED:
        return []
    kinds = saved_listing().get(c, {})
    names = kinds.get(kind) or []
    other = {"model": "bond_models", "bond_models": "model"}.get(kind)
    if not names and other and kinds.get(other):
        kind, names = other, kinds[other]
    try:
        return [saved_docs.SavedFile(n, _saved_file(c, kind, n, ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR))) for n in names]
    except Exception as e:                # noqa: BLE001  (see saved_store)
        st.warning(f"Could not load the saved documents: {e}")
        return []


def using_saved(files: list) -> None:
    if files:
        st.caption(md("Using the saved " + ", ".join(f.name for f in files) + "."))


def _reading_files(datas: list, fps: tuple = ()) -> list:
    """The app's readings of these documents (files' bytes, or fingerprints of documents pulled from SEC), named so
    they go back to the right folder."""
    out = [(f"extract__{n}", d) for n, d in saved_docs.readings_for(datas, [EXTRACT_CACHE], fps)]
    out += [(f"seg__{n}", d) for n, d in saved_docs.readings_for(datas, [SEG_CACHE], fps)]
    return out


def _sec_pull_item() -> tuple:
    """(saved-company item for the documents pulled from SEC or None, their fingerprints): only the company's SEC
    number and which files were pulled are saved, not the files."""
    got = sec_debt_state()
    if not got.get("refs") or not got.get("cik"):
        return None, ()
    rec = sec_filings.pull_record(got["cik"], got.get("ticker", ""), got.get("name", ""), got["refs"])
    return (saved_docs.SEC_KIND, saved_docs.SEC_FILE, rec), tuple(d.fingerprint for d in got.get("docs", []))


def _core_prints() -> tuple:
    got = ss.get("sec_core") or {}
    return tuple(d.fingerprint for k in ("tenks", "guides", "eightks") for d in got.get(k) or [])


def _restore_readings(company: str, kinds: dict) -> None:
    """Copy the company's saved readings into the app's reading folders, so its documents count as read."""
    for name in kinds.get(saved_docs.READINGS, []):
        prefix, _, file = name.partition("__")
        folder = {"extract": EXTRACT_CACHE, "seg": SEG_CACHE}.get(prefix)
        if folder is None or Path(file).name != file or (folder / file).exists():
            continue
        if file.startswith("answers_"):     # answers are read per person from the store (pb_answers), never shared
            continue
        try:
            data = _saved_file(company, saved_docs.READINGS, name, ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR))
        except Exception:                     # noqa: BLE001  (see saved_store)
            return
        cache_files.write(folder / file, data)


def _sync_readings(company: str, kinds: dict) -> None:
    """Readings made since the company was saved (e.g. its 10-Ks read through the AI chat) are saved with it."""
    datas = [f.data for k in saved_docs.KINDS for f in saved(k) if k in kinds and k != saved_docs.PASTED_KIND]
    got = sec_debt_state()
    fps = tuple(d.fingerprint for d in got.get("docs", [])) if got.get("from_saved") == company else ()
    fps += tuple(d.fingerprint for d in saved_pasted())
    core = ss.get("sec_core") or {}
    if core.get("from_saved") == company:
        fps += _core_prints()
    have = set(kinds.get(saved_docs.READINGS, []))
    new = [(saved_docs.READINGS, n, d) for n, d in _reading_files(datas, fps) if n not in have]
    if not new:
        return
    try:
        saved_store().save(company, new)
        ss["saved_version"] = ss.get("saved_version", 0) + 1
    except Exception:                     # noqa: BLE001  (see saved_store)
        pass                                 # tried again on the next run


def save_uploads() -> None:
    """'Save' button: every file in the upload boxes, every pasted text, and the app's readings of them, under the
    company's name."""
    company = saved_docs.folder_name(ss.get("save_as", ""))
    if not company:
        ss["save_msg"] = ("error", "Type the company's name first.")
        return
    items, seen = [], set()
    for key, kind in UPLOAD_KINDS:
        v = ss.get(key)
        for f in (v if isinstance(v, list) else [v] if v else []):
            if (kind, f.name) not in seen:
                seen.add((kind, f.name))
                items.append((kind, f.name, f.getvalue()))
    files, pasted = len(items), {}
    for prefix in PASTE_UPLOADS:
        if len((ss.get(f"{prefix}_ptext") or "").strip()) >= 200:       # pasted, but "Add the pasted text" not pressed
            add_pasted(prefix)
        for d in ss.get(f"{prefix}_pasted") or []:
            pasted.setdefault(d.fingerprint, d)
    for d in pasted.values():
        name = base = saved_docs.pasted_name(d.name)
        i = 2
        while (saved_docs.PASTED_KIND, name) in seen:                    # the same name pasted in two boxes
            name, i = f"{base[:-5]} {i}.json", i + 1
        seen.add((saved_docs.PASTED_KIND, name))
        items.append((saved_docs.PASTED_KIND, name, docs_engine.to_json(d).encode("utf-8")))
    sec_item, fps = _sec_pull_item()
    fps = tuple(fps) + tuple(pasted)
    core = core_file()
    if not items and sec_item is None and core is None:
        ss["save_msg"] = ("error", "Upload the company's documents in the boxes above (or paste their text, or "
                                   "pull them from SEC) first, then save them.")
        return
    n = len(items) + len(sec_debt_state().get("refs") or []) * (sec_item is not None)
    datas = [d for _, _, d in items[:files]]
    if core is not None:
        n += len(_core_prints())
        fps += _core_prints()
        items.append((saved_docs.SEC_KIND, saved_docs.CORE_FILE, core))
    if sec_item is not None:
        items.append(sec_item)
    items += [(saved_docs.READINGS, name, d) for name, d in _reading_files(datas, fps)]
    try:
        with st.spinner("Saving..."):
            saved_store().save(company, items)
    except Exception as e:                # noqa: BLE001  (see saved_store)
        ss["save_msg"] = ("error", f"Not saved: {e}")
        return
    ss["saved_version"] = ss.get("saved_version", 0) + 1
    ss["saved_company"] = company
    if sec_item is not None:
        sec_debt_state()["from_saved"] = company
    ss["core_for"] = company
    if core is not None:
        ss["sec_core"]["from_saved"] = company
    ss["save_msg"] = ("success", f"Saved {n} document{'s' if n != 1 else ''} for {company} "
                                 f"{saved_store().where}.")


def prepare_saved() -> None:
    """Start of every run (before the upload boxes read them): the picked company's saved readings are put back,
    and readings made since it was saved are added to it."""
    c = ss.get("saved_company")
    if not c or c == NONE_SAVED:
        restore_core(None)
        return
    kinds = saved_listing().get(c)
    if kinds is None:
        return
    restore_core(c)
    _restore_readings(c, kinds)
    _sync_readings(c, kinds)


def saved_companies_box() -> None:
    """End of the sidebar in both functions: pick a company to fill every upload box with its saved documents
    (the boxes above read the pick from the session, so they fill in the same run)."""
    st.header("Saved Companies")
    store_status()
    with st.expander("Check the GitHub connection"):
        st.caption("Shows whether the app found SAVED_DOCS_REPO and SAVED_DOCS_TOKEN, where, and what GitHub answers. "
                   "The token itself is never shown.")
        if st.button("Run the check", key="saved_diag"):
            with st.spinner("Asking GitHub..."):
                ss["saved_diag_lines"] = saved_docs.diagnose()
            _early_token_check.clear()
            _store_check.clear()                     # the next run checks the connection again, not from the cache
        for line in ss.get("saved_diag_lines") or []:
            st.markdown(md(f"- {line}"))
    listing = saved_listing()
    names = list(listing)
    if ss.get("saved_company") not in [NONE_SAVED] + names:
        ss["saved_company"] = NONE_SAVED
    st.selectbox("Load a company's saved documents", [NONE_SAVED] + names, key="saved_company",
                 help="Documents uploaded earlier for this company fill every upload box above, in all three "
                      "functions, "
                      "with what the app has already read from them. A file you upload yourself is used instead "
                      "of the saved one.")
    c = ss.get("saved_company")
    if c and c != NONE_SAVED:
        kinds = listing.get(c, {})
        shown = lambda k: (saved_sec_summary() if k == saved_docs.SEC_KIND else  # noqa: E731
                           ", ".join(n.removesuffix(".json") for n in kinds[k]) if k == saved_docs.PASTED_KIND else
                           ", ".join(kinds[k]))
        st.caption(md("  \n".join(f"**{label}:** {shown(k)}" for k, label in saved_docs.KINDS.items()
                                    if kinds.get(k))))
        if not ss.get("save_as"):
            ss["save_as"] = c
    with st.expander("Save my uploads for next time"):
        st.text_input("Company name", key="save_as", placeholder="e.g. XPO")
        st.button("Save", on_click=save_uploads, type="primary", key="save_uploads")
        st.caption(f"Saves every file in the upload boxes above, any text you pasted (an earnings call, for "
                   f"example) and what you pulled from SEC, {saved_store().where}, with what the app has read "
                   "from them. Anyone using the app can then load them from the list above.")
    msg = ss.pop("save_msg", None)
    if msg:
        (st.success if msg[0] == "success" else st.error)(msg[1])


EXPORT_INTRO = """Builds CREDIT's underwriting model (the December 2026 template) for any US-listed company: five
years of 10-K numbers, the last twelve months from the latest 10-Q, and projections until the bond matures. The reason for every
projection is on the Projection Explanations tab, and a cell note explains any line or schedule the template
doesn't usually have."""

EXPORT_LEFT = ("**Worth checking against the documents you've read:** the 1st and 2nd lien leverage lines "
               "(Output: they follow the debt documents' liens), finance leases the debt lines may leave out (Output, "
               "Capital Leases), and add-backs from the investor presentation that the 10-K doesn't tag.")

EXPORT_LINES = [("Revenue", "revenue", 1), ("Cost of sales", "cogs", 1), ("SG&A and other operating costs", "sga", 1),
                ("Operating profit (EBIT)", "ebit", 1), ("D&A", "dna", 1), ("Interest expense", "int_expense", 1),
                ("Pre-tax profit", "pretax", 1), ("Taxes", "tax", 1), ("Cash", "cash", 1),
                ("Total assets", "assets", 1), ("Long-term debt", "lt_debt", 1), ("Total equity", "equity", 1),
                ("Operating cash flow", "cfo", 1), ("Capex", "capex", 1)]


def sec_company_list() -> list:
    """Every company SEC lists (saved to a file for a week by sec_facts)."""
    return sec_facts.companies()


SEC_DOWN = "SEC EDGAR's company list could not be reached just now, so the company can't be looked up. Try again in a minute."


def sec_miss(rows: list, normal: str = "No SEC filer by that ticker or name.") -> str:
    """Why a lookup found nothing: SEC didn't answer (no list at all), or the name really isn't there."""
    return normal if rows else SEC_DOWN


def _mm(x) -> str:
    return "n.a." if x is None else f"{x / 1000:,.0f}"


BUILT_TAG = "built by Credit Wizard"
BUILD_SPINNER = ("Getting the 10-K and 10-Q numbers, statements and debt from SEC EDGAR, and SOFR, the Fed's "
                 "projections and market yields from FRED (the first time for a company this can take a minute)...")


def refi_facts(fit) -> dict:
    """What the built model refinances debt at, and what its filings say, for the Refinancing section ({}: the model
    keeps last year's rate, with no refinancing yield)."""
    d = fit.debt if fit is not None else {}
    if not d.get("used") or not d.get("refi"):
        return {}
    own, out = d.get("refi_own"), dict(rate=d["refi"], words=model_fit._refi_words(d), bbb=d.get("refi_bbb"))
    if own is not None and own.coupon:
        out["bond"] = dict(name=own.name, rate=own.coupon, recent=bool(d.get("refi_recent")),
                           sold=dt.date.fromisoformat(own.sold) if own.sold else None)
    if d.get("refi_market"):
        out["guess"] = (d["refi_market"], d.get("band", "BB"), d.get("refi_date", ""))
    return out


def refi_given_for(company: str):
    """The rate chosen in the Refinancing section for this company (ui/run.py keeps it), or None."""
    return (ss.get("refi_given") or {}).get(ai.company_key(company or ""))


def with_numbers(raw: bytes) -> bytes:
    """The built model with its numbers beside the formulas (as Excel saves it); the formulas alone if that fails."""
    try:
        return model_values.with_values(raw)
    except Exception:                                    # noqa: BLE001  (Excel works them out when it opens the file)
        return raw


def share_price(cik):
    """The company's share price and count, for the market value of equity: the saved ones, or a new price (one of the
    day's Alpha Vantage requests) when there is none or it is over a week old."""
    mv, _ = market.load(str(cik).zfill(10), fetch=False)
    try:
        old = mv is None or (dt.date.today() - dt.date.fromisoformat(str(mv.price_date)[:10])).days > 7
        if old and not os.environ.get("CREDIT_OFFLINE_RATES"):
            mv = market.load(str(cik).zfill(10), fetch=True)[0] or mv
    except Exception:                                    # noqa: BLE001  (no price: cell F8 is left for you)
        pass
    return mv


def build_company_model(cik, ticker: str, answers: bool = True, workbook: bool = True, to_year=None):
    """The company's model from its filings (and the Revenue and Cost builds, if made): (b, xlsx bytes, fitted
    model or None, why it couldn't be fitted), or a message saying why nothing could be built. answers: the
    Projection building answers for this company go in (False: the app's own numbers, for the questions).
    to_year: the last year to project; None: until the company's last bond or loan matures (12 projected years at most)."""
    facts, msg = sec_facts.load(cik, fetch=True, keep=mbuild.KEEP_TAGS)
    if facts is None:
        return msg
    mv = share_price(cik) if workbook else market.load(str(cik).zfill(10), fetch=False)[0]
    a_, c_ = ss.get("export_rev_build"), ss.get("export_cost_build")
    try:
        try:
            outlook = rate_outlook.load()
        except Exception:                                 # noqa: BLE001  (FRED down: the template's step)
            outlook = None
        b = mbuild.gather(facts, ticker, segments=a_, sofr=mbuild.sofr_history(), market=mv, costs=c_,
                          outlook=outlook)
    except ValueError as e:
        return str(e)
    b.refi_given = refi_given_for(b.company)
    pb = pb_for_model(b) if answers else None
    if pb is not None:
        pb_into_model(b, *pb)
    fit, why_not, data, stack = None, "", None, None
    try:
        got = secst.annual(cik, b.years)
        if got is not None and got.statements.of(stmts.IS) and got.statements.of(stmts.BS):
            try:
                stack = debt_stack.read(cik)
            except Exception:                             # noqa: BLE001  (the debt data can't be read)
                stack = None
            try:
                extra_ = filing_items.read(cik, b.years)
            except Exception:                             # noqa: BLE001  (not in the data: the model says nothing of it)
                extra_ = None
            fit = model_fit.build(b, got, stmts.layout(got.statements, None), a_, c_, stack=stack, extra=extra_)
            if pb is not None:
                fqs = quest.fitted_questions(fit, [b.last_year + n for n in range(1, 6)])
                quest.apply_fitted(fit, fqs, pb[1])
                b.answers_explained = list(getattr(b, "answers_explained", None) or []) + \
                    quest.explanations(fqs, pb[1])
            if not all(ok for ok, _ in fit.checks):
                why_not = " ".join(t for ok, t in fit.checks if not ok)
                fit = None
        else:
            why_not = "the 10-K statement pages could not be read."
        b.to_year = to_year or model_stretch.last_due(stack, b.last_year)
        data = model_fit.workbook(fit, b.to_year) if fit is not None and workbook else None
    except Exception as e:                       # the fitted model failed: the template model instead
        fit, why_not = None, f"({type(e).__name__}: {e})"
    if fit is None and workbook:
        b.to_year = to_year or model_stretch.last_due(stack, b.last_year)
        data = mbuild.workbook(b, b.to_year)
    b.projected = 5 + model_stretch.years_needed(b.last_year, getattr(b, "to_year", None))
    return b, data, fit, why_not


def company_picker(key: str, hint: str = "", label: str = "Company name or ticker"):
    """(ticker, name, cik) of the company typed in, or None (with a message when nothing matches)."""
    sec_hint(f"{key}_query", hint)
    q = st.text_input(label, key=f"{key}_query", placeholder="e.g. XPO or United Rentals")
    if not q.strip():
        return None
    rows = sec_company_list()
    if not rows:
        st.warning(SEC_DOWN)
        return None
    found = sec_facts.find(q, rows)
    if not found:
        st.warning(md(f"No US-listed company matches '{q}'. Try its ticker, or its full name as SEC lists it."))
        return None
    pick = found[0]
    if len(found) > 1:
        pick = st.selectbox("Which company?", found, key=f"{key}_pick", format_func=lambda r: f"{r[1]} ({r[0]})")
    sec_remember(pick)
    return pick


def sec_pull_here(key: str, why: str) -> None:
    """Where the app asks for the company's 10-Ks or guidance: get them from SEC right here. The pull is the same
    one as the sidebar's and the Slides tab's, so it serves the whole app."""
    got = edgar_state("mr")
    with st.container(border=True):
        st.markdown(md(f"**Get them from SEC here** (no download needed): {why}"))
        if got.get("cik"):
            st.caption(md(f"Already pulled for {got.get('ticker') or got.get('name')}: "
                          + ", ".join(d.name for d in got.get("tenks", []) + got.get("guides", [])) + "."))
        pick = company_picker(f"{key}_sec", ss.get("bond_company_hint", ""), label="Ticker or company name")
        if pick and st.button("Pull the 10-Ks, the latest 10-Q and earnings release", key=f"{key}_sec_go"):
            with st.spinner("Reading the filings from SEC EDGAR: about 20 seconds the first time..."):
                edgar_pull("mr", pick)
            st.rerun()
        if got.get("error"):
            st.error(got["error"])


READ_LIST = [
    "**The latest 10-K:** Business (what it sells, to whom, through which segments), Risk Factors, MD&A (what "
    "drove revenue and margins), the segment note, the debt note, and Liquidity and Capital Resources.",
    "**The latest 10-Q:** the newest quarter and any change in the outlook.",
    "**The latest investor presentation:** management's targets and what drives each segment.",
    "**The latest earnings call transcript:** management's guidance, and what analysts keep asking about.",
    "**An industry report:** the VT library's business databases (for example IBISWorld) cover market size, "
    "growth, the main costs and the biggest players.",
]

EXPORT_ADVICE = """**Recommended: build the model yourself.** This export is a strong starting point and a
check on your work, but the credit call is only as good as your understanding of the company. Before you build:
- **Learn every part of the Credit Wizard model function:** the Model Check and Consolidations, Projections, Revenue
  Build and Cost Build tabs, and what each check means for the model.
- **Read the five documents below**, so you can build the projections properly, defend each one and know the
  industry the company competes in. Tick each one off as you go."""


def reading_lists() -> None:
    with st.container(border=True):
        st.markdown(md(EXPORT_ADVICE))
        done = sum(bool(ss.get(f"rd_{i}")) for i in range(len(READ_LIST)))
        st.markdown(f"**What to read** ({done} of {len(READ_LIST)} read)")
        for i, t in enumerate(READ_LIST):
            st.checkbox(md(t), key=f"rd_{i}")


def industry_reading(cik) -> None:
    """The company's industry and the FRED demand series for it, under the reading list."""
    try:
        ind = deck_premake.industry_of(cik)
    except Exception:                                # noqa: BLE001  (SEC unreachable)
        ind = None
    if ind and ind in fred.DEMAND:
        sid, what = fred.DEMAND[ind]
        st.caption(md(f"Industry: **{ind}**. Its demand data on FRED: {what} (series {sid}, "
                      f"fred.stlouisfed.org/series/{sid})."))
    elif ind:
        st.caption(md(f"Industry: **{ind}**."))


def use_built_model(cik, ticker: str) -> str:
    """Build the company's model and make it the Base case. A message when it can't be, else ""."""
    with st.spinner(BUILD_SPINNER):
        built = build_company_model(cik, ticker)
    if isinstance(built, str):
        return built
    b, data, fit, _ = built
    with st.spinner("Working out the model's numbers, as Excel would (about 20 seconds)..."):
        try:
            values = model_values.calculate(data)
        except Exception as e:                           # noqa: BLE001
            return (f"The model was built but its numbers couldn't be worked out here ({e}). Download it from "
                    "the Full Model Export tab, open and save it in Excel, and upload it above.")
    ss["bond_unbalanced"] = model_values.unbalanced(values)
    ss["bond_built"] = (f"{b.ticker or 'Company'} Base case ({BUILT_TAG}).xlsx", values,
                        model_values.with_values(data, values), b.company)
    ss["bond_built_from"], ss["bond_built_refi"] = (cik, ticker), refi_facts(fit)
    try:
        built_m = load_team_model(io.BytesIO(values), "check")
        ss["bond_built_check"] = " ".join(x for x in (
            mbuild.first_year_warning(b, built_m.lines["adj_ebitda"].get(f"{b.last_year + 1}P")),
            mbuild.first_year_cash_warning(b, built_m.lines.get("free_cash_flow", {}).get(f"{b.last_year + 1}P")))
            if x)
    except Exception:                                    # noqa: BLE001  (only a check; loading reports its own errors)
        ss["bond_built_check"] = ""
    return ""


def bond_build_box(have_uploads: bool) -> None:
    """Bond function, step 1: build the company's model from its filings and use it as the Base case."""
    if have_uploads:
        st.caption("Your uploaded models are used. Remove them to use a built model instead.")
        return
    st.caption("Builds a full Base case model from the company's 10-Ks and 10-Qs (and your Revenue and Cost builds, "
               "if you made them in the model function), the same model as the Full Model Export tab makes, and uses it "
               "here as your model. It's recommended to build your own: see the Full Model Export tab.")
    pick = company_picker("bm")
    if pick is None:
        return
    ticker, name, cik = pick
    if st.button(f"Build and use the model for {name}", key="bm_build", type="primary"):
        problem = use_built_model(cik, ticker)
        if problem:
            st.warning(problem)
            return
        st.rerun()                                       # the page again, now with the built model loaded
    got = ss.get("bond_built")
    if got:
        st.success(md(f"Using the model built for **{got[3]}** as your Base case."))
        off = ss.get("bond_unbalanced")
        if off:
            y, x = next(iter(off.items()))
            st.warning(md(f"This model's balance sheet doesn't balance: it is off by ${abs(x) / 1000:,.0f}mm in {y}"
                          + (f" and in {len(off) - 1} other column(s)" if len(off) > 1 else "") + ". A line of the 10-K was "
                          "probably read as the wrong kind of item. Check the balance sheet rows before you rely on its "
                          "cash and debt."))
        if ss.get("bond_built_check"):
            st.warning(md(ss["bond_built_check"]))
        st.download_button("Download it (.xlsx)", got[2], key="bm_download", file_name=got[0],
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if st.button("Stop using it", key="bm_clear"):
            for k in ("bond_built", "bond_built_from", "bond_built_refi", "refi_tried"):
                ss.pop(k, None)
            st.rerun()


def show_export_tab(hint: str = "") -> None:
    st.subheader(EXPORT_TAB)
    reading_lists()
    st.markdown(md(EXPORT_INTRO))
    pick = company_picker("mx", hint)
    if pick is None:
        return
    ticker, name, cik = pick
    industry_reading(cik)
    have = ss.get("mx_result")
    if have and (have[0] != cik or len(have) != 5):
        have = None
    plans = ss.setdefault("mx_ltm_plans", {})
    if cik not in plans:
        try:
            plans[cik] = secst.ltm_check(cik)
        except Exception:                            # noqa: BLE001  (SEC unreachable: the build says so later)
            plans[cik] = None
    plan = plans[cik]
    if plan is not None:
        if plan.missing:
            st.warning(md("**LTM column:** an accurate last twelve months needs " + ", ".join(plan.missing) +
                          ", and SEC doesn't have it yet. The model will be built with the LTM column left blank."))
        else:
            st.info(md(f"**LTM column:** {plan.note} The LTM is built only if the 10-Q lines add up to its own net "
                       "income and totals; if not (or after a merger), the column is left blank and the app says why."))
    year = dt.date.today().year
    to_ = st.selectbox("Project until", [None, *range(year + 4, year + 12)], key="mx_to",
                       format_func=lambda y: "the company's last bond or loan matures" if y is None else f"{y}",
                       help="Pick the year your bond matures. There are always at least five projected years, and twelve at "
                            "most. Years after the fifth keep the fifth year's assumptions, and debt that comes due is "
                            "refinanced.")
    if st.button(f"Build the model for {name}", key="mx_build", type="primary"):
        with st.spinner(BUILD_SPINNER):
            built = build_company_model(cik, ticker, to_year=to_)
            if not isinstance(built, str):
                built = (built[0], with_numbers(built[1]), *built[2:])
                try:
                    built[0].off = model_values.unbalanced(built[1])
                except Exception:                        # noqa: BLE001  (only a check)
                    built[0].off = {}
        if isinstance(built, str):
            st.warning(built)
            return
        ss.mx_result = (cik, *built)
        st.rerun()                                       # the check and projection tabs use it from now on
    if not have:
        st.caption("Press the button: it can take up to a minute the first time, and it can be done for as many "
                   "companies as you like.")
        return
    _, b, data, fit, why_not = have
    st.success(md(f"**{b.company}**: fiscal years {b.years[0][:4]}-{b.last_year} from its 10-Ks, the last twelve "
                  f"months to {b.ltm_end} and projections for {b.last_year + 1}-{b.last_year + getattr(b, 'projected', 5)}."))
    if getattr(b, "off", None):
        st.warning(md("**The balance sheet doesn't balance** in " + ", ".join(
            f"{y} (off by ${abs(x) / 1000:,.0f}mm)" for y, x in b.off.items()) + ". A line of that year's 10-K was probably "
            "missed: compare the model's balance sheet with the 10-K before you rely on it."))
    if not mbuild.has_segments(b):
        st.info(mbuild.NO_SEGMENTS + " To add it, make the Revenue Build and press the button again.")
    if not b.price:
        st.warning("No share price could be found, so the market value of equity is 0. Type the price in cell F8 of the "
                   "Financial model input tab and the Output tab fills in.")
    st.caption("This model is now used in the Model Check and Consolidations and Projections tabs, unless you upload your own.")
    if b.cost_build is not None:
        st.info("Segment analysis tab: your Revenue build and Cost build, with live formulas. The model's revenue "
                "growth and costs are linked to them, so its Adj. EBITDA equals the builds' adjusted EBITDA every "
                "projected year. Changed a build since? Press the button again.")
    elif b.rev_build is not None:
        st.info("Segment analysis tab: your Revenue build, with live formulas, linked to the model's revenue growth. "
                "Open the Cost build tab and press the button again to bring in the costs too.")
    st.download_button("Download the model (.xlsx)", data, key="mx_download", type="primary",
                       file_name=f"{b.ticker or 'Company'}_CREDIT_Underwriting_Model.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.caption("Interest on the revolver and on cash uses the balance at the start of the year, so nothing in the file is "
               "circular (cell F7 brings back the template's averages). Inputs are blue, as in the template; change any of them and everything below follows.")
    if fit is None:
        st.warning(md("The model couldn't be fitted to this company's own 10-K lines, so this file is the template "
                      f"layout (every 10-K line added into the template's rows). Why: {why_not}"))
    st.markdown("**Checks against the 10-Ks**")
    checks = list(b.checks)
    if fit is not None:                              # the template's row checks don't apply to the fitted model
        checks = fit.checks + [(ok, t) for ok, t in checks if not re.search(r"\brows? \d|interest expense is", t)]
    st.markdown(md("\n".join(f"- {'✓' if ok else '⚠'} {t}" for ok, t in checks) or "- Nothing to flag."))
    for n in (fit.notes if fit is not None else []) + list(b.notes):
        st.caption(n)
    if fit is not None and fit.judgment:
        with st.container(border=True):
            st.markdown("**Where this model needed the most judgment: check these first**")
            st.markdown(md("\n".join(f"{k}. **{t}.** {x}" for k, (t, x) in enumerate(fit.judgment, 1))))
    if fit is not None:
        with st.expander("How the model fits this company: each line and how it is projected"):
            st.markdown(md(_fit_lines(fit)))
        st.markdown(md(EXPORT_LEFT))
        return
    st.markdown("**The projections and why**")
    A = b.assumptions
    lines = [f"- **Revenue growth:** {b.segment_why}."]
    for k in ("gross_margin", "sga", "rnd", "tax", "capex", "dso", "dpo", "dio", "payout", "buybacks", "min_cash",
              "debt_rate", "current_portion", "issuance", "cash_spread"):
        a = A[k]
        lines.append(f"- **{a.label}:** {a.why}.")
    lines.append(f"- **SOFR:** {b.sofr_why}.")
    st.markdown(md("\n".join(lines)))
    st.markdown(md(EXPORT_LEFT))
    with st.expander("The actual years, and where each number came from ($ millions)"):
        cols = mbuild._cols(b.years) + [mbuild.LTM]
        heads = [y[:4] for y in b.years] + [f"LTM {b.ltm_end}"]
        out = ["| | " + " | ".join(heads) + " |", "|---" * (len(heads) + 1) + "|"]
        for label, key, _ in EXPORT_LINES:
            vals = b.hist.get(key, {})
            out.append(f"| {label} | " + " | ".join(_mm(vals.get(c)) for c in cols) + " |")
        st.markdown(md("\n".join(out)))
        src = []
        for label, key, _ in EXPORT_LINES:
            got = b.sources.get(key, {})
            if got:
                last = got.get(cols[-2]) or next(iter(got.values()))
                src.append(f"- **{label}:** {last}")
        st.markdown(md("\n".join(src)))
        st.caption("Lines the template has no row for are added into the 'other' line of their section, so every "
                   "total ties to the 10-K. One-offs (restructuring, impairments, deal costs) stay in operating "
                   "costs and are added back on the Adjusted EBITDA tab.")


def _fit_lines(f) -> str:
    """The fitted model's lines, in order, with how each is projected (plain English, for the export tab)."""
    out = ["**Income statement**"]
    for i in f.is_items:
        out.append(f"- **{i.name}:** {i.why or _FIT_WAY.get(i.way, i.way.replace('_', ' '))}.")
    out.append("\n**Balance sheet**")
    for i in f.bs_items:
        out.append(f"- **{i.name}:** {i.why or _FIT_WAY.get(i.way, i.way.replace('_', ' '))}.")
    out.append("\n**Cash flow statement:** worked out from the lines above: net income, non-cash costs, the change "
               "in each working-capital and other balance sheet line, capex and disposals from the PP&E schedule, "
               "and the debt, buybacks and dividends from their schedules. The actual years add up to the 10-K's own "
               "section totals.")
    return "\n".join(out)


_FIT_WAY = {"revenue_build": "from your Revenue build (Segment analysis tab)", "growth": "grows with revenue growth",
            "cost_build": "from your Cost build", "ppe_schedule": "from the PP&E schedule",
            "debt_schedule": "from the debt and interest schedules", "cash_flow": "last year's cash + the year's cash flow",
            "zero": "zero: a one-off", "flat": "held at last year's amount", "re_roll": "last year + net income − dividends",
            "equity_roll": "last year + stock pay − buybacks", "tax_avg": "the average tax rate of recent years"}
