"""Credit Wizard screens: Build and Improve the Model (projections, analysts' forecasts).

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# ------------------------------------------------------------------------------------------- Projection building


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


def pb_core(key: tuple, h, guides: list, lists: list = None, full: bool = False) -> tuple:
    """(questions, events) for the Revenue and Cost builds and the deals in the documents, made from the app's own
    builds (so "Let Credit Wizard decide" shows the app's numbers). full: as in cost_analysis."""
    built = None if full else built_schedules(h.company)
    cache = ss.setdefault("pb_core", {})
    got = cache.get((key, built))
    if got and (lists is None or got[2]):
        return got[0], got[1]
    a = _segment_raw(key, h, guides, False, "base")
    da = _segment_raw(key, h, guides, False, "downside")
    c = _cost_raw(key, h, guides, False, "base", built)
    dc = _cost_raw(key, h, guides, False, "downside", built)
    evs = []
    if lists:
        evs = events_engine.attach_questions(events_engine.find([d for d, _ in lists], [x.name for x in a.segments]), a)
    elif got:
        evs = got[1]
    qs = quest.questions(a, c, guides, da, dc, events=evs)
    cache[key, built] = (qs, evs, lists is not None or bool(got and got[2]))
    return qs, evs


def pb_context(key: tuple, h, guides: list, full: bool = False):
    """(questions, answers, deal effects) when this company has answers that change something, else None (the
    app's own projections, exactly as before)."""
    ans = pb_answers(h.company)
    if not any((v or {}).get("pick") not in (None, quest.DECIDE) for v in ans.values()):
        return None
    qs, evs = pb_core(key, h, guides, None, full)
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
    story.revenue(b, qs, ans)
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
        if not dc.segments:                          # its costs are for the whole company: no downside of their own here
            out.update(quest.weak_case(b, qs, ans))
            return out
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
        st.markdown(md(f"**The model export's questions** (capex, dividends, buybacks, cash, debt and the balance "
                       f"sheet lines that matter most) need {esc(name)}'s filings from SEC."))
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


def _pb_rest(company: str, qids: list) -> None:
    """Runs before the page is drawn: a question's choice can't be changed once it is on the screen."""
    ans = pb_answers(company)
    for qid in qids:
        if not (ans.get(qid) or {}).get("pick"):
            ans[qid] = {"pick": quest.DECIDE}
            ss[f"pbr_{qid}"] = quest.DECIDE


def pb_question(q, company: str) -> None:
    ans = pb_answers(company)
    cur = ans.get(q.id) or {}
    with st.container(border=True):
        st.markdown(md(f"**{esc(q.text)}**"))
        if q.history:
            st.caption(md("In the 10-Ks: " + ", ".join(f"{y}: {quest.show(q.kind, v, q.unit)}"
                                                      for y, v in sorted(q.history.items()) if v is not None)))
        if getattr(q, "matters", ""):
            st.caption(md(f"**Why it matters:** {q.matters}"))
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
    left = quest.unfinished(qs, pb_answers(company))
    if not left:
        st.success(f"You are finished: all {len(qs)} questions are answered. Press Save and close.")
    elif i == len(secs) - 1:
        parts = dict.fromkeys(f"{'Base case' if q.case == quest.BASE else 'Downside'}: {q.section}" for q in left)
        st.info(md(f"This is the last part. {len(left)} question{'s are' if len(left) != 1 else ' is'} still to answer in {', '.join(parts)}."))
    st.markdown(f"### {'Base case' if case == quest.BASE else 'Downside case'}: {sec}")
    for q in these:
        pb_question(q, company)
    c1, c2, c3, c4 = st.columns(4)
    c1.button("← Back", key="pb_back", disabled=i == 0, on_click=_pb_go, args=(-1, len(secs)))
    c2.button("Next →", key="pb_next", disabled=i >= len(secs) - 1, on_click=_pb_go, args=(1, len(secs)),
              type="primary")
    c3.button("Let Credit Wizard decide the rest of this part", key="pb_rest", on_click=_pb_rest, args=(company, [q.id for q in these]))
    if c4.button("Save and close", key="pb_close", type="secondary" if left else "primary"):
        pb_save(company)
        st.rerun()


READ_LIST = ["The latest 10-K", "The latest 10-Q", "The latest investor presentation", "The latest earnings call transcript",
             "An industry report (VT library, for example IBISWorld)"]


def show_pb_tab(tenks: list, sample: bool, guide_ups: list, gd_sample: bool) -> None:
    st.subheader(PB_TAB)
    got = build_inputs(tenks, sample, guide_ups, gd_sample, "questionnaire")
    if got is None:
        return
    h, guides, lists, key = got
    ss["pb_active"] = (key, h, guides)
    st.caption(tab_links("Your answers set the numbers in the Revenue Build tab, the Cost Build tab and the Full Model Export tab."),
               unsafe_allow_html=True)
    qs, evs = pb_core(key, h, guides, lists)
    a0, c0 = _segment_raw(key, h, guides, False, "base"), _cost_raw(key, h, guides, False, "base", built_schedules(h.company))
    with st.container(border=True):
        with st.expander("The reading list"):
            st.markdown(md("\n".join(f"- {x}" for x in READ_LIST)))
        worth = question_pick.events_worth(evs, a0)
        if worth:
            st.markdown("**Deals and plans found in the documents** (each gets its own questions):")
            for e in worth:
                st.markdown(md(f"- **{esc(e.title)}**: {esc(e.source())}"))
    mq = pb_model_questions(h, guides)
    ans = pb_answers(h.company)
    got_model = ss.get("pb_model") if mq else None
    allq = question_pick.pick(qs + mq, a0, c0, got_model[1] if got_model else None, got_model[2] if got_model else None,
                              evs, ans)
    ss["pb_dialog_qs"] = allq
    n = quest.counts(allq)
    done = quest.answered(allq, ans)
    st.markdown(md(f"#### {len(allq)} questions for {esc(h.company)}: {n[quest.BASE]} Base case, "
                   f"{n[quest.DOWN]} Downside"))
    st.dataframe(pd.DataFrame([{"Part": sec, "Base case": v[quest.BASE], "Downside": v[quest.DOWN]}
                               for sec, v in n["sections"].items()]), hide_index=True, width="stretch")
    st.progress(done["answered"] / max(1, len(allq)),
                text=f"{done['answered']} answered ({done['decide']} left to Credit Wizard), {done['left']} to go")
    left = quest.unfinished(allq, ans)
    if allq and not left:
        st.success(f"You are finished: all {len(allq)} questions are answered. The builds and the model use your answers.")
    c1, c2, c3 = st.columns([3, 5, 3])
    if c1.button("Start the questions" if not done["answered"] else "Continue the questions" if left else "Change an answer", key="pb_open",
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
            st.caption("Your answers last while this page is open. To keep them, save the company under Saved Companies on the left.")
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
    ltm = ltm_columns(h, tenks, guide_ups, simple)
    ltm_notes(ltm)
    a = segment_analysis(key, h, guides, simple, case)
    readings, _, docs = tenk_readings(tenks, sample)
    second_check(build_check.REVENUE, [] if h.whole or not docs else build_check.revenue_findings(
        h, segment_analysis(key, h, guides, False, "base"), docs, ltm), segs.combine(readings) if readings else None, tenks,
        segment_analysis(key, h, guides, False, "base"))
    web_step(h, segment_analysis(key, h, guides, False, "base"), docs)
    st.caption(BLUE_INPUTS)
    if simple:
        st.caption(SIMPLE_REV)
    if case == "downside":
        st.info(" ".join(a.notes))
    elif guides:
        st.caption(f"Management's guidance used: {len(lists)} document{'s' if len(lists) != 1 else ''} read in the "
                   "first tab. " + " ".join(a.notes))
    else:
        st.caption(NO_GUIDANCE + " " + " ".join(a.notes))
    past_slot = st.empty()
    prefix = f"rev{case[0]}{int(simple)}"
    edits = {}
    for s in a.segments:
        with st.container(border=True):
            segment_title(a, s.name)
            segment_about(h, s.name)
            st.caption(s.how if s.plan.get("own") else f"Built from {'volume × price' if s.method == 'volume x price' else 'growth'}: {s.how}")
            if deep_build.badge(a, s.name):
                st.caption(md(f"**{deep_build.badge(a, s.name)}**"))
            slot = st.empty()
            with st.expander("Change the projections"):
                st.caption("Growth and shares in %; days as days.")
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
                build_table(a, s, edits, ltm)
            why_numbers(s, e, case)
    sbuild.compute(a, edits)
    if case == "base":
        show_history_check(past_slot, history_check.revenue(a, edits, ltm))
    ss[f"rev_edits_{case}_{int(simple)}"] = edits      # the Cost build tab works from the revenue as changed here
    if case == "base":
        ss.pop("export_cost_build", None)              # set again by the Cost build tab, from this same revenue
        ss["export_rev_build"] = a                     # the Full model export's Segment analysis tab uses it
    st.markdown("#### All segments")
    tot = [sbuild.Row(s.name + " revenue", a.units, s.revenue, "calc", math=("ref", next(
        (r for r in reversed(s.rows) if r.name == s.name + " revenue"), None))) for s in a.segments]
    total = sbuild.Row("Total revenue", a.units, a.total, "total", math=("sum", list(tot)))
    if any(abs(v or 0) > 1e-9 for v in a.other.values()):
        tot.append(sbuild.Row("Other (the reported total less the segments)", a.units, a.other, "calc",
                              math=("rest_of_total", list(tot), total, a.other_share)))
        total.math = ("sum", list(tot))
    tot.append(total)
    tot.append(sbuild.Row("Growth", "%", {y: a.total[y] / a.total[y - 1] - 1 for y in a.total
                                         if y - 1 in a.total and a.total[y - 1]}, "growth", math=("growth", total)))
    if case == "downside":
        base = segment_analysis(key, h, guides, simple, "base")
        sbuild.compute(base, ss.get(f"rev_edits_base_{int(simple)}", {}))
        tot.append(sbuild.Row("Base case total revenue", a.units, base.total, "calc", note="for comparison"))
    build_table(a, sbuild.Segment("All", "", "", [], rows=tot), {}, ltm)
    revenue_chart(a)
    excel_download(a, None, h.company, "revenue_build", "rev_xlsx", ltm)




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
    st.caption(md(f"Source: {s.source()}"))


def whole_costs(h, revenue, simple: bool, case: str) -> tuple:
    """(revenue, costs) of the whole company, its revenue moving as the segments' total does in the Revenue build."""
    w = sbuild.build(h)
    grow = next(i for i in w.segments[0].inputs if i.mode == sbuild.GROWTH)
    for y in w.projected:
        if revenue.total.get(y) and revenue.total.get(y - 1):
            grow.values[y] = revenue.total[y] / revenue.total[y - 1] - 1
    grow.why = "The Revenue build's total revenue."
    grow.reasons = {y: grow.why for y in w.projected}
    volumes = cbuild.company_volumes(revenue)
    if volumes:
        w.segments[0].plan["volumes"] = volumes
    sbuild.compute(w)
    c = cbuild.build(h, w, None, simple=simple, built=None if simple else built_schedules(h.company))
    if case == "downside":
        w.case = "downside"
        c = cbuild.downside(c, w)
        cbuild.compute(c, w)
    return w, c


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
    c = cost_analysis(key, h, guides, rsimple, False, case, full=csimple)
    if csimple:                                       # on the revenue as changed in its tab
        c = cbuild.simplify(cbuild.compute(c, a), a)
    ltm = ltm_columns(h, tenks, guide_ups, rsimple, csimple)
    readings, _, docs = tenk_readings(tenks, sample)
    base = segment_analysis(key, h, guides, False, "base")
    second_check(build_check.COST, [] if h.whole or not docs else build_check.cost_findings(
        h, base, cost_analysis(key, h, guides, False, False, "base"), readings, ltm), segs.combine(readings) if readings else None, tenks,
        cost_analysis(key, h, guides, False, False, "base"))
    by_company = False                                 # revenue by segment, costs for the whole company
    if not c.segments:
        got = whole_history(tenk_readings(tenks, sample)[2], tenk_readings(tenks, sample)[0], one_line=True)
        if got is None or not any(x.kind == "cost" for x in got[0].lines):
            st.info("No running costs were found in the 10-Ks, SEC's statements or your model. Pull the company from SEC to "
                    "build them:")
            sec_pull_here("build_costs")
            return
        by_company = True
        h_segments, (h, source) = h, got
        ltm = ltm_columns(h, tenks, guide_ups, rsimple, csimple)
        note(f"These 10-Ks give no costs by segment, so this is the whole company's costs, from {source}, on the Revenue "
             "Build's total revenue.")
        a_segments = a
        a, c = whole_costs(h, a, csimple, case)
        guides = []
    st.caption(BLUE_INPUTS)
    if csimple:
        st.caption(SIMPLE_COST)
    if case == "downside":
        st.info(" ".join(c.notes))
    else:
        st.caption((f"Management's guidance used: {len(lists)} document{'s' if len(lists) != 1 else ''} read in the "
                    "first tab. " + " ".join(c.notes)) if guides else
                   NO_GUIDANCE)
    ltm_notes(ltm, costs=True)
    past_slot = st.empty()
    prefix = f"cost{case[0]}{int(rsimple)}{int(csimple)}"
    edits = {}
    for s in c.segments:
        with st.container(border=True):
            segment_title(a, s.name)
            segment_about(h, s.name)
            st.caption(s.how)
            slot = st.empty()
            with st.expander("Change the projections"):
                st.caption(f"Shares and rates in %; amounts in {esc(c.units)}.")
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
                build_table(c, s, edits, ltm, a)
            why_numbers(s, e, case)
            if not csimple:
                schedule_list(h, c, a, s)
    cbuild.compute(c, a, edits)
    if case == "base":
        show_history_check(past_slot, history_check.costs(c, a, edits, ltm, rev_edits))
    ss[f"cost_edits_{case}_{int(rsimple)}{int(csimple)}"] = edits
    if case == "base":                                 # the Full model export projects with both builds
        if by_company:                                 # its revenue by segment, its costs once for all of them
            sbuild.join(a_segments, c.segments[0].name).plan["volumes"] = cbuild.company_volumes(a_segments)
            ss["export_rev_build"], ss["export_cost_build"] = a_segments, cbuild.compute(copy.deepcopy(c), a_segments, edits)
        else:
            ss["export_rev_build"], ss["export_cost_build"] = a, c
    wage_check(h.company, c)
    st.markdown("#### All segments")
    items = list(dict.fromkeys(k for s in c.segments for k in s.costs))
    seg_rows = lambda word, get: ("sum", [sbuild.Row(f"{s.name}{word}", c.units, get(s), "calc") for s in c.segments if get(s)])
    rev = sbuild.Row("Total revenue", c.units, a.total, "calc", note="from the Revenue build tab", math=("sum", [
        sbuild.Row(f"{s.name} revenue", c.units, s.revenue, "calc") for s in a.segments] + [sbuild.Row("Other", c.units, a.other, "calc")]))
    tot = [rev]
    for item in items:                                 # each cost, then its % of revenue
        vals, share = cbuild.shown_sign(item, c.total(item), a.total)
        line = sbuild.Row(item, c.units, vals, "calc", source=c.source(item), math=seg_rows(
            f": {item}", lambda s: {y: -v for y, v in s.costs.get(item, {}).items() if v is not None}))
        pct = sbuild.share_row(item, share, a.total)
        pct.math = ("div" if share is vals else "share", line, rev)
        tot += [pct, line]
    ebitda = c.total("Adjusted EBITDA")
    tot.append(sbuild.Row("Adjusted EBITDA", c.units, ebitda, "total", source=c.source("Adjusted EBITDA"),
                          math=seg_rows(" Adjusted EBITDA", lambda s: s.ebitda)))
    tot.append(sbuild.Row("Adjusted EBITDA margin", "%", {y: ebitda[y] / a.total[y] for y in ebitda
                                                          if a.total.get(y)}, "calc", math=("div", tot[-1], rev)))
    if case == "downside":
        base_a = segment_analysis(key, h_segments if by_company else h, guides, rsimple, "base")
        sbuild.compute(base_a, ss.get(f"rev_edits_base_{int(rsimple)}", {}))
        if by_company:
            base_a, base_c = whole_costs(h, base_a, csimple, "base")
        else:
            base_c = cost_analysis(key, h, guides, rsimple, csimple, "base")
        cbuild.compute(base_c, base_a, ss.get(f"cost_edits_base_{int(rsimple)}{int(csimple)}", {}))
        tot.append(sbuild.Row("Base case adjusted EBITDA", c.units, base_c.total("Adjusted EBITDA"), "calc",
                              note="for comparison"))
    build_table(c, sbuild.Segment("All", "", "", [], rows=tot), {}, ltm, a)
    guidance_checks(cbuild.check(c, guides))
    ebitda_chart(c)
    excel_download(a, c, h.company, "revenue_and_cost_build", "cost_xlsx", ltm)


def ltm_notes(ltm, costs: bool = False) -> None:
    for x in (ltm.notes + (ltm.cost_notes if costs else [])) if ltm else []:
        note(x, small=True)


def excel_download(a, c, company: str, what: str, key: str, ltm=None) -> None:
    """The build as an Excel file with live formulas: the case, version and changes shown on this tab."""
    case = "downside" if a.case == "downside" else "base"
    simple = a.simple or (c is not None and c.simple)
    what_ = "revenue and cost builds" if c is not None else "revenue build"
    download(
        f"Download the {what_} (Excel)", build_excel.workbook(a, c, company or "", ltm), key=key, what=what_,
        content=(a, c, ltm),
        file_name=f"{file_start(company or '')}_{what}_{case}{'_simple' if simple else ''}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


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
    const all = [...doc.querySelectorAll('.st-key-model_tabs [role="tab"]')];
    const tab = want === 'first' ? all[0] : all.find(b => b.innerText.trim() === want);
    if (!tab) return;
    tab.click();
    const box = doc.querySelector('.st-key-model_tabs');
    if (box) box.scrollIntoView({block: 'start'});
  }, true);
}
""" + TAB_DRAG + """</script>
"""


EXTRACT_CACHE = Path(os.environ.get("CREDIT_EXTRACT_CACHE") or ROOT / "extraction_cache")
SAVED_DIR = ROOT / "saved_companies"
NONE_SAVED = "None: upload above"
# each upload box and the kind of document it holds (what gets saved, and what a saved company fills)
UPLOAD_KINDS = [("review_upload", "model"), ("model_uploads", "bond_models"), ("doc_uploads", "bond_documents"),
                ("seg_upload", "tenks"), ("slide_seg_upload", "tenks"), ("gd_upload", "guidance"),
                ("slide_gd_upload", "guidance"), ("pf_guides", "guidance"), ("pu_deck", "pitch_deck"),
                ("pu_report", "pitch_report"), ("adj_10q", "guidance"), ("adj_deck", "guidance")]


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
        if folder is None or Path(file).name != file:
            continue
        if (folder / file).exists():        # here already: after "Read again" deletes it, the saved copy must not come back
            ss.setdefault("readings_back", set()).add((company, name))
            continue
        if file.startswith("answers_"):     # answers are read per person from the store (pb_answers), never shared
            continue
        back = ss.setdefault("readings_back", set())
        if (company, name) in back:         # put back once: after "Read again" the old reading must not return
            continue
        try:
            data = _saved_file(company, saved_docs.READINGS, name, ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR))
        except Exception:                     # noqa: BLE001  (see saved_store): tried again on the next run
            return
        back.add((company, name))
        cache_files.write(folder / file, data)


# the AI's replies that are only kept in their boxes (the other readings are files named after their document)
REPLY_BOXES = re.compile(r"(mr|slide)_lb_reply_\d+|slide_wish_reply|deck_reply|report_reply|pu_reply|sum_reply_.+")
REPLIES_FILE = "reply__boxes.json"


def _box_replies() -> dict:
    return {k: v for k, v in ss.items() if isinstance(k, str) and REPLY_BOXES.fullmatch(k) and isinstance(v, str) and v.strip()}


def _restore_replies(company, kinds: dict) -> None:
    """The picked company's pasted AI replies go back into their boxes, also after a box was off the screen. Another
    company's are taken out."""
    kept = ss.get("kept_replies") or {}
    if not kept or kept["company"] != company:
        for k, v in (kept.get("data") or {}).items():
            if ss.get(k) == v:
                ss[k] = ""
        data = {}
        if company and REPLIES_FILE in kinds.get(saved_docs.READINGS, []):
            try:
                raw = _saved_file(company, saved_docs.READINGS, REPLIES_FILE, ss.get("saved_version", 0),
                                  saved_docs.store_key(SAVED_DIR))
                got = json.loads(raw.decode("utf-8"))
                data = {k: v for k, v in got.items() if REPLY_BOXES.fullmatch(k) and isinstance(v, str)}
            except Exception:                 # noqa: BLE001  (see saved_store, or a file that can't be read)
                data = {}
        # replies already in the boxes may be another company's: only what is pasted from now on joins this one
        kept = ss["kept_replies"] = {"company": company, "data": data, "before": _box_replies()}
    for k, v in kept["data"].items():
        if not (ss.get(k) or "").strip():
            ss[k] = v


def _new_replies(company: str) -> list:
    """The replies file to save, when a reply was pasted or changed since this company was picked; else []."""
    kept = ss.get("kept_replies") or {}
    if kept.get("company") != company:
        return []
    now = {k: v for k, v in _box_replies().items() if kept["before"].get(k) != v and kept["data"].get(k) != v}
    if not now:
        return []
    return [(saved_docs.READINGS, REPLIES_FILE, json.dumps({**kept["data"], **now}, indent=1).encode("utf-8"))]


def _core_is(company: str) -> bool:
    """Whether the filings pulled from SEC are this saved company's: loaded with it, or the same ticker or name."""
    core = ss.get("sec_core") or {}
    if not core.get("cik"):
        return False
    return core.get("from_saved") == company or company.strip().upper() == (core.get("ticker") or "-").upper() \
        or ai.same_company(core.get("name") or "", company)


def _sync_readings(company: str, kinds: dict) -> None:
    """What the AI has read since the company was saved is saved with it: its documents' readings (also when one is read
    again), those of the filings pulled from SEC for it, its competitors' KPIs, and the replies kept in their boxes."""
    datas = [f.data for k in saved_docs.KINDS for f in saved(k) if k in kinds and k != saved_docs.PASTED_KIND]
    got = sec_debt_state()
    mine = got.get("from_saved") == company or got.get("followed") == company
    fps = tuple(d.fingerprint for d in got.get("docs", [])) if mine else ()
    fps += tuple(d.fingerprint for d in saved_pasted())
    new, pulled = [], None
    if mine and got.get("docs") and saved_docs.SEC_FILE not in kinds.get(saved_docs.SEC_KIND, []):
        item, _ = _sec_pull_item()
        new += [item] if item else []
    if _core_is(company):
        fps += _core_prints()
        prints = set(_core_prints())
        held = ss.setdefault("core_held", {})
        if saved_docs.CORE_FILE in kinds.get(saved_docs.SEC_KIND, []) and ss["sec_core"].get("from_saved") == company:
            held.setdefault(company, prints)
        grown = company in held and prints > held[company]                     # e.g. the 8-Ks of the look back
        if grown or saved_docs.CORE_FILE not in kinds.get(saved_docs.SEC_KIND, []):
            core = core_file()
            if core is not None:
                new.append((saved_docs.SEC_KIND, saved_docs.CORE_FILE, core))
                pulled = prints
    fps += _kpi_prints(company)
    have, seen = set(kinds.get(saved_docs.READINGS, [])), ss.setdefault("reading_crc", {})
    for n, d in _reading_files(datas, fps):
        crc = zlib.crc32(d)
        ss.setdefault("readings_back", set()).add((company, n))     # made in this session: "Read again" must not bring it back either
        if n not in have or seen.get((company, n), crc) != crc:         # new, or read again since
            new.append((saved_docs.READINGS, n, d))
        seen[(company, n)] = crc
    replies = _new_replies(company)
    new += replies
    if not new:
        return
    try:
        saved_store().save(company, new)
        ss["saved_version"] = ss.get("saved_version", 0) + 1
        if pulled:
            ss["core_held"][company] = pulled
        if replies:
            ss["kept_replies"]["data"] = json.loads(replies[0][2])
    except Exception:                     # noqa: BLE001  (see saved_store)
        for _, n, _d in new:                 # tried again on the next run
            seen[(company, n)] = None


def _kpi_prints(company: str) -> tuple:
    """The competitors' filings whose KPIs were read with this company's bond (ui/competitors.py keeps the list)."""
    who, fps = ss.get("kpi_prints") or ("", ())
    return tuple(fps) if who and (ai.same_company(who, company) or ss.get("saved_company") == who) else ()


def read_through() -> list:
    """[(document's name, read by the AI?)] of the picked company's documents that an AI reads."""
    docs = [(f.name, docs_engine.fingerprint(f.data)) for k in ("tenks", "guidance", "bond_documents") for f in saved(k)]
    docs += [(d.name, d.fingerprint) for d in saved_pasted()]
    if _core_is(ss.get("saved_company") or ""):
        docs += [(d.name, d.fingerprint) for k in ("tenks", "guides") for d in (ss.get("sec_core") or {}).get(k) or []]
    docs += [(d.name, d.fingerprint) for d in sec_debt_state().get("docs") or []
             if sec_debt_state().get("from_saved") == ss.get("saved_company")]
    names = "|".join(n for n, _ in _reading_files([], tuple(fp for _, fp in docs)))
    return list({fp: (n, fp[:16] in names or bool(saved_docs.readings_for([], [EXTRACT_CACHE], (fp,)))) for n, fp in docs}.values())


def company_analyzed_key() -> str:
    """The company of the bond on screen, as its uploaded indentures are kept."""
    return (ss.get("boxes_of_company") or ("",))[0]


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
    mine = company_analyzed_key()
    for owner, (name, data) in (ss.get("bond_files") or {}).items():        # one bond's indenture, from under the picker
        if owner[0] == mine and ("bond_documents", name) not in seen:
            seen.add(("bond_documents", name))
            items.append(("bond_documents", name, data))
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
    items += [(saved_docs.READINGS, name, d) for name, d in _reading_files(datas, fps + _kpi_prints(company))]
    replies = _box_replies()
    if replies:
        items.append((saved_docs.READINGS, REPLIES_FILE, json.dumps(replies, indent=1).encode("utf-8")))
    ss["kept_replies"] = {"company": company, "data": replies, "before": {}}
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


def _saved_cik(company: str, kinds: dict) -> int:
    """The SEC number of the filings saved with this company, or 0."""
    names = kinds.get(saved_docs.SEC_KIND, [])
    for name, read in ((saved_docs.SEC_FILE, sec_filings.read_record), (saved_docs.CORE_FILE, read_core_file)):
        if name in names:
            try:
                got = read(_saved_file(company, saved_docs.SEC_KIND, name, ss.get("saved_version", 0),
                                       saved_docs.store_key(SAVED_DIR))) or {}
                if got.get("cik"):
                    return int(got["cik"])
            except Exception:                 # noqa: BLE001  (see saved_store)
                continue
    return 0


def _saved_match(got: dict, listing: dict) -> str:
    """The saved company these filings pulled from SEC belong to, or "": the ticker or name must fit, and the SEC number too
    when filings were saved with it."""
    ticker, name = (got.get("ticker") or "").upper(), got.get("name") or ""
    near = [c for c in listing if c.strip().upper() == ticker or ai.same_company(name, c)]
    ciks = {c: _saved_cik(c, listing[c]) for c in near}
    sure = [c for c in near if ciks[c] == int(got["cik"])]
    maybe = [c for c in near if not ciks[c]]
    return sure[0] if sure else maybe[0] if len(maybe) == 1 else ""


def follow_pulled() -> None:
    """Filings just pulled from SEC for a company that is saved already: the company is picked, so what the AI read before comes
    back. One that is not saved yet is saved by itself at its first AI reading (only the filings and their readings, never an
    uploaded model). Once per pull: another pick made afterwards stays."""
    for got, keys in ((ss.get("sec_core") or {}, ("tenks", "guides", "eightks")), (sec_debt_state(), ("docs",))):
        docs = [d for k in keys for d in got.get(k) or []]
        if not got.get("cik") or not docs or got.get("from_saved") or got.get("followed"):
            continue
        company = _saved_match(got, saved_listing())
        if not company:
            readings = _reading_files([], tuple(d.fingerprint for d in docs))
            if not readings or got.get("save_tried") == len(readings):
                continue
            got["save_tried"] = len(readings)
            company = saved_docs.folder_name(nice_company(got.get("name") or got.get("ticker") or "", got.get("ticker") or ""))
            if not company or company in saved_listing():                 # the name is taken by another company
                company = saved_docs.folder_name(f"{company} ({got.get('ticker') or got['cik']})".strip())
            core = core_file() if got is ss.get("sec_core") else None
            item = (saved_docs.SEC_KIND, saved_docs.CORE_FILE, core) if core else _sec_pull_item()[0]
            try:
                saved_store().save(company, [x for x in [item] if x] + [(saved_docs.READINGS, n, d) for n, d in readings])
            except Exception:                 # noqa: BLE001  (see saved_store): the box says why; tried again at the next reading
                continue
            ss["saved_version"] = ss.get("saved_version", 0) + 1
        got["followed"] = ss["saved_company"] = company


def prepare_saved() -> None:
    """Start of every run (before the upload boxes read them): the picked company's saved readings are put back,
    and readings made since it was saved are added to it."""
    follow_pulled()
    c = ss.get("saved_company")
    if not c or c == NONE_SAVED:
        restore_core(None)
        _restore_replies(None, {})
        return
    kinds = saved_listing().get(c)
    if kinds is None:
        return
    restore_core(c)
    _restore_readings(c, kinds)
    _restore_replies(c, kinds)
    _sync_readings(c, kinds)


def saved_companies_box() -> None:
    """End of the sidebar in both functions: pick a company to fill every upload box with its saved documents
    (the boxes above read the pick from the session, so they fill in the same run)."""
    st.header("Saved Companies")
    store_status()
    with st.expander("Check the GitHub connection"):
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
        said = read_through()
        if said:
            done, left = ([n for n, r in said if r is x] for x in (True, False))
            st.caption(md((f"**AI read-throughs saved:** {', '.join(done)}" if done else "**AI read-throughs saved:** none yet")
                          + (f"  \n**Not read by your AI yet:** {', '.join(left)}" if left else "")))
        if not ss.get("save_as"):
            ss["save_as"] = c
    with st.expander("Save my uploads for next time"):
        st.text_input("Company name", key="save_as", placeholder="e.g. XPO")
        st.button("Save", on_click=save_uploads, type="primary", key="save_uploads")
        st.caption(f"Saved {saved_store().where}. Anyone using the app can load it.")
    msg = ss.pop("save_msg", None)
    if msg:
        (st.success if msg[0] == "success" else st.error)(msg[1])



SCHEDULES_ON = ("**PP&E:** today's property and each year's capex wear out over their own lives. **Debt:** every bond and loan "
                "until it is due, and what replaces it. **Intangibles:** the 10-K's own amortization to come. **Dividends:** "
                "per share, on the shares there are as each year starts. **Operating leases:** new leases less what is paid down.")
SCHEDULES_OFF = ("CREDIT's usual schedules: depreciation as a share of capex, debt as shares of the balance, dividends as a "
                 "share of net income.")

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


@st.cache_data(ttl=86400, show_spinner="Looking for an older ticker...", max_entries=200)
def _old_ticker(q: str, _rows: list) -> list:
    return predecessor.old_ticker(q, _rows, sec_filings.reader(sec_filings.CACHE))


def sec_find(q: str, rows: list) -> list:
    """Companies matching a ticker or name; an older ticker gives the same company under its ticker today."""
    hits = sec_facts.find(q, rows)
    return hits if hits or not rows or os.environ.get("CREDIT_OFFLINE_RESEARCH") else _old_ticker(q.strip().upper(), rows)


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
    return dict(rate=d["refi"], secured=d.get("refi_sec") if any(b.secured for b in d.get("refi_bonds") or []) else None,
                words=model_fit._refi_words(d), bbb=d.get("refi_bbb"), guess=d.get("refi_guess"),
                bonds=d.get("refi_bonds"), newest=d.get("refi_newest"))


def refi_given_for(company: str):
    """What the Refinancing section knows of this company ({"rating", "typed", "calls"}; ui/run.py keeps it), or None."""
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


def with_builds(b, before, got, fit, a_, pb, groups_, stack, extra_):
    """(b, fitted model) with the Revenue and Cost Builds it is missing, made from the income statement and the model's own projections.
    The model as it was when they can't be made. before: b as it was before it was fitted."""
    try:
        new = before
        mine = copy.deepcopy(b.rev_build)
        if not auto_builds.into(new, got, fit, mine):
            return b, fit
        fit2 = model_fit.build(new, got, groups_, new.rev_build, new.cost_build, stack=stack, extra=extra_)
        if pb is not None:
            fqs = quest.fitted_questions(fit2, [new.last_year + n for n in range(1, 6)])
            quest.apply_fitted(fit2, fqs, pb[1])
            new.answers_explained = getattr(b, "answers_explained", None)
        story.into(new, fit2, *(pb[:2] if pb else (None, None)), first=fit)
        return (new, fit2) if all(ok for ok, _ in fit2.checks) else (b, fit)
    except Exception:                                     # noqa: BLE001  (the model without them is still right)
        return b, fit


def build_company_model(cik, ticker: str, answers: bool = True, workbook: bool = True, to_year=None,
                        schedules: bool = False):
    """The company's model from its filings (and the Revenue and Cost builds, if made): (b, xlsx bytes, fitted
    model or None, why it couldn't be fitted), or a message saying why nothing could be built. answers: the
    Projection building answers for this company go in (False: the app's own numbers, for the questions).
    to_year: the last year to project; None: until the company's last bond or loan matures (12 projected years at most).
    schedules: Credit Wizard's schedules drive the model instead of the typical format's."""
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
    given = refi_given_for(b.company) or {}
    try:
        b.refi_look = refi_market_for(b.company, given.get("rating", ""), given.get("typed"), given.get("calls"))
    except Exception:                                     # noqa: BLE001  (no market data: the filings' own rates)
        b.refi_look = None
    own = ss.get("mr_adjust")                             # the company's own EBITDA adjustments, read in the first tab
    if own and (str(own[0]).lstrip("0") == str(cik).lstrip("0") or ai.same_company(own[1].company, b.company)):
        b.adjust = own[1]
    pb = pb_for_model(b) if answers else None
    if pb is not None:
        pb_into_model(b, *pb)
    fit, why_not, data, stack, got = None, "", None, None, None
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
            groups_ = stmts.layout(got.statements, None)
            mine = ss.get("mr_statements")               # the 10-Ks as read for the Model Check and Consolidations tab:
            if mine and str(mine[0]).lstrip("0") == str(cik).lstrip("0"):       # the model takes that tab's consolidations
                groups_ = stmts.follow(groups_, got.statements, mine[1])
            before = copy.deepcopy(b)
            fit = model_fit.build(b, got, groups_, a_, c_, stack=stack, extra=extra_)
            if pb is not None:
                fqs = quest.fitted_questions(fit, [b.last_year + n for n in range(1, 6)])
                quest.apply_fitted(fit, fqs, pb[1])
                b.answers_explained = list(getattr(b, "answers_explained", None) or []) + \
                    quest.explanations(fqs, pb[1])
            story.into(b, fit, *(pb[:2] if pb else ()))
            if not all(ok for ok, _ in fit.checks):
                why_not = " ".join(t for ok, t in fit.checks if not ok)
                fit = None
            elif workbook and (b.rev_build is None or b.cost_build is None):
                b, fit = with_builds(b, before, got, fit, a_, pb, groups_, stack, extra_)
        else:
            why_not = "the 10-K statement pages could not be read."
        b.to_year = to_year or model_stretch.last_due(stack, b.last_year)
        data = model_fit.workbook(fit, b.to_year, schedules) if fit is not None and workbook else None
    except Exception as e:                       # the fitted model failed: the template model instead
        fit, why_not = None, f"({type(e).__name__}: {e})"
    if fit is None and workbook:
        b.to_year = to_year or model_stretch.last_due(stack, b.last_year)
        if b.rev_build is None or b.cost_build is None:
            try:
                auto_builds.into(b, got, None, copy.deepcopy(b.rev_build))
            except Exception:                             # noqa: BLE001  (no builds: the whole company on one line)
                pass
        story.into(b, None, *(pb[:2] if pb else ()))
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
    found = sec_find(q, rows)
    if not found:
        st.warning(md(f"No US-listed company matches '{q}'. Try its ticker, or its full name as SEC lists it."))
        return None
    pick = found[0]
    if len(found) > 1:
        pick = st.selectbox("Which company?", found, key=f"{key}_pick", format_func=lambda r: f"{r[1]} ({r[0]})")
    sec_remember(pick)
    return pick


def known_company():
    """(ticker, name, SEC number) of the company the model on screen is for, or None."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):
        return None
    try:
        if FUNCTION == MODEL_FUNCTION:
            return _company_in(ss["mr_model_data"]) if ss.get("mr_model_data") else None
        who = company_analyzed()
        return (who[1], who[0], who[2]) if who and who[2] else None
    except Exception:                                    # noqa: BLE001  (not known: the person types it)
        return None


def sec_pull_here(key: str) -> None:
    """Where the app asks for the company's 10-Ks or guidance: get them from SEC right here. The pull is the same
    one as the sidebar's and the Slides tab's, so it serves the whole app."""
    got = edgar_state("mr")
    with st.container(border=True):
        if got.get("cik"):
            st.caption(md(f"Already pulled for {got.get('ticker') or got.get('name')}: "
                          + ", ".join(d.name for d in got.get("tenks", []) + got.get("guides", [])) + "."))
        pick = known_company() or company_picker(f"{key}_sec", ss.get("bond_company_hint", ""), label="Ticker or company name")
        if pick and st.button(f"Get {nice_company(pick[1], pick[0])}'s 10-Ks and guidance from SEC", key=f"{key}_sec_go",
                              type="primary"):
            with st.spinner("Reading the filings from SEC EDGAR: about 20 seconds the first time..."):
                edgar_pull("mr", pick)
            st.rerun()
        if got.get("error"):
            st.error(got["error"])
        for n in sec_missing("mr", got):
            st.warning(md(n))


def industry_reading(cik) -> None:
    """The company's industry and the FRED demand series for it."""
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


def use_built_model(cik, ticker: str, to_year=None, schedules: bool = False) -> str:
    """Build the company's model and make it the Base case. A message when it can't be, else ""."""
    with st.spinner(BUILD_SPINNER):
        built = build_company_model(cik, ticker, to_year=to_year, schedules=schedules)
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
    ss["bond_built_from"], ss["bond_built_refi"] = (cik, ticker, to_year, schedules), refi_facts(fit)
    try:
        built_m = load_team_model(io.BytesIO(values), "check")
        ss["bond_built_check"] = " ".join(x for x in (
            mbuild.first_year_warning(b, built_m.lines["adj_ebitda"].get(f"{b.last_year + 1}P")),
            mbuild.first_year_cash_warning(b, built_m.lines.get("free_cash_flow", {}).get(f"{b.last_year + 1}P")))
            if x)
    except Exception:                                    # noqa: BLE001  (only a check; loading reports its own errors)
        ss["bond_built_check"] = ""
    return ""


def _use_built() -> None:
    """The tick box: on, the model built in the Full Model Export tab becomes the Base case; off, it is put away."""
    ss.pop("bond_built_problem", None)
    if ss.get("bm_use"):
        ss["bond_built_problem"] = use_built_model(*ss["mx_built_as"][:4])
    else:
        for k in ("bond_built", "bond_built_from", "bond_built_refi", "refi_tried"):
            ss.pop(k, None)


def bond_build_box(have_uploads: bool) -> None:
    """Bond function, step 1: the model built in the Full Model Export tab can be the Base case."""
    made = ss.get("mx_built_as")
    if have_uploads:
        return
    if not made:
        st.caption("No model? Build one in Build and Improve the Model.")
        return
    if ss.get("bond_built_from") and tuple(ss["bond_built_from"]) != tuple(made[:4]):     # another model was built since
        for k in ("bond_built", "bond_built_from", "bond_built_refi", "refi_tried"):
            ss.pop(k, None)
        ss["bm_use"] = False
    ss.setdefault("bm_use", bool(ss.get("bond_built")))
    st.checkbox(md(f"Use the model you built for {made[4]}"), key="bm_use", on_change=_use_built,
                help="The model from the Full Model Export tab, as your Base case. It takes about a minute.")
    if ss.get("bond_built_problem"):
        st.warning(ss["bond_built_problem"])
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


@st.cache_data(show_spinner="Reading the company's bonds and loans from its filings...", ttl=86400, max_entries=30)
def _company_debt(cik) -> list:
    """[(name, due year or None, $mm)] of the company's bonds and loans, the ones due first at the top."""
    stack = debt_stack.read(cik)
    got = [(i.name, i.due, i.amount / 1000.0) for i in (stack.instruments if stack is not None else [])]
    return sorted(got, key=lambda x: (x[1] is None, x[1] or 0, x[0]))


ANOTHER_BOND, WHOLE_DEBT = "another", "all"


def which_bond(cik, name: str) -> tuple:
    """Asks which bond is being analyzed: the model runs to its maturity. (last year to project or None: until the last
    bond or loan is due; the bond's name; whether the question is answered)."""
    try:
        debt = {n: (due, amt) for n, due, amt in _company_debt(cik)}
    except Exception:                                    # noqa: BLE001  (SEC unreachable, or debt it doesn't tag)
        debt = {}
    year = dt.date.today().year

    def words(x):
        if x == ANOTHER_BOND:
            return "Another bond: type its maturity year"
        if x == WHOLE_DEBT:
            return "Not sure yet: project until its last bond or loan matures"
        due, amt = debt[x]
        return f"{x}" + (f", due {due}" if due and str(due) not in x else "") + (f" (${amt:,.0f}mm)" if amt else "")

    pick = st.selectbox(f"Which {name} bond are you analyzing?", [*debt, ANOTHER_BOND, WHOLE_DEBT], index=None, key=f"mx_bond_{cik}",
                        format_func=words, placeholder="Choose the bond",
                        help="The model projects to this bond's maturity: at least five years, and twelve at most. Years after the "
                             "fifth keep the fifth year's assumptions, and debt that comes due is refinanced. The list is from "
                             "the company's latest filing.")
    if pick is None:
        return None, "", False
    if pick == WHOLE_DEBT:
        return None, "", True
    due, bond = (debt[pick][0], pick) if pick in debt else (None, "")
    if due is None:
        due = st.number_input("The year it matures", min_value=year, max_value=year + 40, value=None, step=1,
                              key=f"mx_due_{cik}_{zlib.crc32(pick.encode())}", placeholder="e.g. 2032")
        if due is None:
            return None, bond, False
        due, bond = int(due), bond or f"bond due {int(due)}"
    if due > year + 11:
        st.caption(f"It matures in {due}: the model stops at its twelfth projected year.")
    elif due < year + 4:
        st.caption(f"It matures in {due}: the model still has five projected years, the least the template takes.")
    return due, bond, True


def model_inputs(company: str, to_year, bond: str, schedules: bool) -> str:
    """What the person chose for this company's model, to tell whether the one built still matches: the bond, the
    schedules, their changes to the Revenue and Cost builds, the guidance read, their answers and refinancing rate."""
    ctx = ss.get("pb_active")
    mine = ctx is not None and ai.same_company(company, ctx[1].company)
    edits = {k: v for k, v in sorted(ss.items(), key=lambda x: str(x[0]))
             if str(k).startswith(("rev_edits_", "cost_edits_")) and v} if mine else {}
    answers = {k: v for k, v in pb_answers(ctx[1].company).items() if v} if mine else {}
    if mine:                                         # what the builds give now: any change there makes the file old
        builds = [ss.get("export_rev_build"), ss.get("export_cost_build")]
        edits["builds"] = [sorted((y, round(v, 1)) for y, v in x.items() if v is not None) for x in (
            builds[0].total if builds[0] is not None else {}, builds[1].total("Adjusted EBITDA") if builds[1] is not None else {})]
    return redownload.signature((to_year, bond, schedules, edits, ctx[2] if mine else [], answers,
                                 refi_given_for(company), (ss.get("mr_adjust") or (None, None, ""))[2]))


def show_export_tab(hint: str = "") -> None:
    st.subheader(EXPORT_TAB)
    st.markdown("**Recommended: build the model yourself.** Use this one as a starting point and a check.")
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
    to_, bond, chosen = which_bond(cik, name)
    own_ = st.checkbox("Use Credit Wizard's schedules instead of the typical format's", key="mx_schedules",
                       help="Builds the schedules recommended on the Projections tab inside the Financial model input tab, "
                            "each under the section it belongs to. Unticked, the model keeps CREDIT's usual schedules.")
    st.caption(SCHEDULES_ON if own_ else SCHEDULES_OFF)
    if not chosen:
        st.caption("Choose the bond above to build the model.")
    if st.button(f"Build the model for {name}", key="mx_build", type="primary", disabled=not chosen):
        with st.spinner(BUILD_SPINNER):
            built = build_company_model(cik, ticker, to_year=to_, schedules=own_)
            if not isinstance(built, str):
                built = (built[0], with_numbers(built[1]), *built[2:])
                try:
                    built[0].off = model_values.unbalanced(built[1])
                except Exception:                        # noqa: BLE001  (only a check)
                    built[0].off = {}
                try:
                    built[0].odd = line_check.odd(built[1])
                except Exception:                        # noqa: BLE001  (only a check)
                    built[0].odd = []
                built[0].checked = build_checklist.run(built[1], built[0], built[2], own_, built[0].odd)
        if isinstance(built, str):
            st.warning(built)
            return
        built[0].our_bond = bond
        ss.mx_result = (cik, *built)
        ss["mx_inputs"] = None                           # taken below, once the other tabs have opened on this model
        ss["mx_built_as"] = (cik, ticker, to_, own_, built[0].company)     # the bond function can use it as its Base case
        st.rerun()                                       # the check and projection tabs use it from now on
    if not have:
        return
    _, b, data, fit, why_not = have
    st.success(md(f"**{b.company}**: fiscal years {b.years[0][:4]}-{b.last_year} from its 10-Ks, "
                  + (f"the last twelve months to {b.ltm_end} " if fit is None or fit.ltm_ok else "") + f"and projections for {b.last_year + 1}-{b.last_year + getattr(b, 'projected', 5)}"
                  + (f", for the {b.our_bond}" if getattr(b, "our_bond", "") else "") + "."))
    if getattr(b, "off", None):
        st.warning(md("**The balance sheet doesn't balance** in " + ", ".join(
            f"{y} (off by ${abs(x) / 1000:,.0f}mm)" for y, x in b.off.items()) + ". A line of that year's 10-K was probably "
            "missed: compare the model's balance sheet with the 10-K before you rely on it."))
    ticks = getattr(b, "checked", None) or []
    if ticks:
        missed = [t for t in ticks if t.ok is False]
        met = sum(t.ok is True for t in ticks)
        if missed:
            st.warning(md("**The model misses part of its checklist:** " + "; ".join(f"{t.rule} ({t.found})" if t.found else t.rule for t in missed) + "."))
        with st.expander(f"Model checklist: {met} of {met + len(missed)} met"):
            st.dataframe(pd.DataFrame(build_checklist.rows(ticks)), hide_index=True, width="stretch")
    odd_ = getattr(b, "odd", None) or []
    if odd_:
        bare = sum(not o.why for o in odd_)
        with st.expander(f"Lines outside their last five years ({len(odd_)}" + (f", {bare} with no reason)" if bare else ")")):
            st.dataframe(pd.DataFrame(line_check.rows(odd_)), hide_index=True, width="stretch")
    if getattr(b, "auto_builds", ""):
        if b.left_out:
            st.warning(md(f"**Your Revenue Build is not in this model:** {b.left_out}. The model has one made from the income statement instead."))
        else:
            what = "Revenue and Cost Builds" if b.auto_builds == "both" else "Cost Build"
            st.info(f"The {what} in this model {'come' if b.auto_builds == 'both' else 'comes'} from the company's income statement. For builds by "
                    "segment, pull its 10-Ks on the left, open the Revenue Build and Cost Build tabs, then press the button again.")
    elif not mbuild.has_segments(b):
        if b.left_out:
            st.warning(md(f"**Your Revenue Build is not in this model:** {b.left_out}. The model projects revenue for the company as a whole instead."))
        else:
            st.info("This model projects revenue for the company as a whole: there is no Revenue Build for it yet. Pull its 10-Ks on the "
                    "left, check the Revenue Build tab, then press the button again.")
    if not b.price:
        st.warning("No share price could be found, so the market value of equity is 0. Type the price in cell F8 of the "
                   "Financial model input tab and the Output tab fills in.")
    st.caption("This model is now used in the Model Check and Consolidations and Projections tabs, unless you upload your own.")
    made, kept = getattr(fit, "schedules", None) or ([], [])
    if made:
        st.info(md("**Credit Wizard's schedules** (in the Financial model input tab) drive this model: " + ", ".join(made) + "." + (
            " Kept in the typical format: " + " ".join(kept) if kept else "") + " Change a blue cell there and the model follows."))
    elif own_:
        st.caption("This model has the typical format's schedules. Press the button again to build it with Credit Wizard's."
                   if fit is not None else "Credit Wizard's schedules need the company's own 10-K lines, so this file has the "
                                           "typical format's.")
    if made and not own_:
        st.caption("Press the button again to go back to the typical format's schedules.")
    if getattr(b, "auto_builds", "") == "both":
        pass                                             # said above
    elif b.cost_build is not None and not getattr(b, "auto_builds", ""):
        st.info("Your Revenue Build and Cost Build are in the model. Changed one since? Press the button again.")
    elif b.rev_build is not None:
        st.info("Your Revenue Build is in the model. Open the Cost Build tab and press the button again to add the costs.")
    chosen_now = model_inputs(b.company, to_, bond, own_)
    if chosen and ss.get("mx_inputs") is None:           # the model itself opens the build tabs: not a change of yours
        ss["mx_inputs"] = chosen_now
    if chosen and ss.get("mx_inputs") and ss["mx_inputs"] != chosen_now:
        download_again("model", chosen_now, first=f"Press \"Build the model for {name}\" again")
    st.download_button("Download the model (.xlsx)", data, key="mx_download", type="primary",
                       file_name=f"{b.ticker or 'Company'}_CREDIT_Underwriting_Model.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if getattr(b, "adjust", None) is not None:
        st.info("The Adjusted EBITDA tab has the company's own adjustments, from the documents you had read.")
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
