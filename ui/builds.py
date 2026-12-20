"""The Revenue build, Cost build, guidance and Projection building tabs.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


def guidance_readings(ups: list, sample: bool) -> tuple:
    """([(document, guidance items)], pending, docs) for the guidance documents read so far (uploaded PDFs and
    pasted texts)."""
    lists, pending, docs = [], [], []
    if ups:
        with st.spinner("Reading the documents..."):
            docs = [read_any(u) for u in ups]
        for d in docs:
            saved = guide_engine.load_reading(SEG_CACHE, d.fingerprint)
            if saved and saved.get("prompt_version") == guide_engine.PROMPT_VERSION:
                lists.append((d, guide_engine.check_reading(saved["answer"], d)))
            else:
                pending.append(d)
    elif sample:
        lists = [(d, guide_engine.check_reading(a, d)) for d, a in sample_guidance()]
    return lists, pending, docs


def tenk_result(data: bytes, name: str, ups: list, sample: bool):
    """(history, comparison, readings) as the 10-K section works them out, without showing anything; or None."""
    readings, _, _ = tenk_readings(ups, sample)
    if not readings:
        return None
    h = segs.combine(readings)
    key = tuple(sorted((rd.document, len(rd.items)) for rd in readings))
    res = compare_model(data, name, key, h)
    return (h, res, readings) if not res.problems else None


def _num(v) -> str:
    return "–" if not v else (f"({abs(v):,.0f})" if v < 0 else f"{v:,.0f}")


def _model_cell(text: str) -> str:
    """'Its own row ✓ ('Financial model input' row 18, Revenue)' -> the verdict, with the row in small type."""
    m = re.match(r"(.*?) \(('[^']*' row \d+.*)\)$", text or "")
    return f"{esc(m.group(1))}<span class='small'>{esc(m.group(2))}</span>" if m else esc(text or "")


def _named(name: str, role: str) -> str:
    """A line's name, underlined with dots; hovering explains what the line is."""
    return tip(f"<span class='g'>{esc(name)}</span>", line_help.explain(name, role))


def layout_table(groups: list, years: list) -> None:
    """The statement as the model should have it: kept lines in green, the lines to add into them indented below,
    lines to leave out in grey. Every 10-K number has its page and quote on hover."""
    head = ("<th>Line in the model</th>" + "".join(f"<th>{y}</th>" for y in years) +
            "<th class='left'>Why</th><th class='left'>Your model now</th>")
    arrow = "<span class='arw'>▸</span>"
    rows = []

    def cells(ln):
        out = []
        for y in years:
            if y not in ln.values:
                out.append("<td class='num'></td>")
                continue
            doc, page, quote = ln.sources[y]
            out.append(f"<td class='num'>{tip(esc(_num(ln.values[y])), f'{doc}, p.{page}: ' + chr(34) + quote + chr(34), right=True)}</td>")
        return "".join(out)

    for g in groups:
        why = esc(g.why[0].upper() + g.why[1:]) + "."
        if g.kind == stmts.COMBINED:
            total = g.values()
            nums = "".join(f"<td class='num'>{_num(total.get(y))}</td>" for y in years)
            rows.append(f"<tr class='keep'><td>{_named(g.name, g.role)}</td>{nums}<td class='why'>{why}</td>"
                        f"<td class='mdl'>{_model_cell(g.model)}</td></tr>")
            for ln, c in g.members:
                label = ln.item + (" (as reported)" if ln is g.members[0][0] and not g.new_name else "")
                small = "" if (ln is g.members[0][0] and not g.new_name) else esc(c.size)
                named = _named(ln.item, ln.role) + (esc(label[len(ln.item):]) if label != ln.item else "")
                rows.append(f"<tr class='into'><td>{named}{tip(arrow, 'From ' + c.source)}</td>{cells(ln)}"
                            f"<td class='why'>{small}</td><td class='mdl'>{_model_cell(g.notes.get(ln.item, ''))}</td></tr>")
        else:
            ln, c = g.members[0]
            cls = "keep" if g.kind == stmts.KEEP else "gone"
            rows.append(f"<tr class='{cls}'><td>{_named(ln.item, ln.role)}{tip(arrow, 'From ' + c.source)}</td>"
                        f"{cells(ln)}"
                        f"<td class='why'>{why}</td><td class='mdl'>{_model_cell(g.model)}</td></tr>")
    st.markdown(f"<table class='ct layout'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                unsafe_allow_html=True)


def _way_cell(way: str, recommended: bool, why: str) -> str:
    name, words = stmts.W.WAY[way]
    inner = f"<b>{esc(name)}</b>" + ("<span class='recb'>RECOMMENDED</span>" if recommended else "")
    if recommended:
        inner = tip(f"<span class='g'>{inner}</span>", "Why: " + why, right=True)
    return f"<td class='way{' rec' if recommended else ''}'>{inner}<span class='wd'>{tab_links(esc(words))}</span></td>"


BUILD_TABS = ("Revenue Build", "Cost Build")


PB_TAB = "Projection Building"


EXPORT_TAB = "Full Model Export"


MODEL_TABS = ("Home", "Model Check and Consolidations", "Projections", *BUILD_TABS, PB_TAB, EXPORT_TAB)


def tab_links(html_: str) -> str:
    """'the Revenue build tab' becomes a link that opens that tab (MODEL_TAB_SCRIPT), with no reload."""
    for t in MODEL_TABS:
        html_ = re.sub(rf"the {re.escape(t)} tab", f"<a class='tablink' href='#tab-{t.replace(' ', '-')}' "
                                                   f"target='_self'>the {t} tab ↗</a>", html_, flags=re.I)
    return html_


def _your_model(g) -> str:
    if g.kind == stmts.LEAVE:
        return "<td class='mdl'>–</td>"
    if g.read is None or not g.read.text:
        return "<td class='mdl'><span class='small'>No projected years found for this row</span></td>"
    m = re.match(r"(.*?) \(('[^']*' row \d+.*)\)$", g.read.text)
    text = (f"{esc(m.group(1))}<span class='small'>{esc(m.group(2))}</span>" if m else esc(g.read.text))
    mark = ("<span class='ok'> ✓</span>" if g.fit == "best" else
            "<span class='small'>the other way: fine, the recommended one is better</span>" if g.fit == "other" and
            g.ways.recommended == "accurate" else
            "<span class='small'>the more detailed way: fine</span>" if g.fit == "other" else "")
    return f"<td class='mdl'>{text}{mark}</td>"


def howto_table(groups: list) -> None:
    """Each line's simple and more accurate way to project it (from CREDIT's models), the recommended one
    highlighted with the reason on hover, and what the team's model does now."""
    rows = []
    for g in groups:
        w = g.ways
        if w is None:
            continue
        simple = _way_cell(w.simple, w.recommended == "simple", w.why)
        accurate = (_way_cell(w.accurate, w.recommended == "accurate", w.why) if w.accurate else
                    "<td class='one'>One way only</td>")
        rows.append(f"<tr><td class='lab'>{_named(g.name, g.role)}</td>{simple}{accurate}{_your_model(g)}</tr>")
    st.markdown("<table class='ct howto'><thead><tr><th>Line in the model</th><th>Simple</th>"
                "<th>More accurate</th><th>Your model now</th></tr></thead>"
                f"<tbody>{''.join(rows)}</tbody></table>", unsafe_allow_html=True)


def show_statement_section(data: bytes, name: str, got, part: str = "layout") -> None:
    """part "layout": which lines to keep separate or combine (Model Check and Consolidations tab); "howto": how to
    project each line (Projections tab)."""
    howto = part == "howto"
    st.subheader("How to project each line" if howto else
                 "Income statement and balance sheet: keep separate or combine")
    if got is None:
        st.info(("This needs the 10-K readings in the Model Check and Consolidations tab first" if howto else
                 "This needs the 10-K readings above first") + ": the income statement and balance sheet are read "
                "from the same 10-K files.")
        return
    readings = got[2]
    if not any(it.kind in segs.STATEMENT_KINDS and it.checked for rd in readings for it in rd.items):
        st.info("The 10-K readings have no income statement or balance sheet lines. Press **Read again** next to a "
                "10-K above and read it with the new file: it now includes those pages.")
        return
    key = tuple(sorted((rd.document, len(rd.items)) for rd in readings))
    with st.spinner("Comparing the statements with the model..."):
        st_, groups = statement_layout(data, name, key, readings)
    if howto:
        st.caption("The ways CREDIT's models use (XPO, SM Energy and the 2026 template). Hover over RECOMMENDED for "
                   "why. Your model now: what its formula does in its first projected year.")
        for title, statement in (("Income statement", stmts.IS), ("Balance sheet", stmts.BS)):
            gs = [g for g in groups if g.statement == statement]
            if gs:
                with st.container(border=True):
                    judged = [g for g in gs if g.ways and g.read and g.read.text]
                    best = sum(g.fit == "best" for g in judged)
                    st.markdown(f"**{title}**")
                    st.caption(f"Your model already projects {best} of {len(judged)} lines the recommended way.")
                    howto_table(gs)
        return
    for p in st_.problems:
        st.warning(md(p))
    todo = [g for g in groups if not g.agrees]
    note(f"{len(groups) - len(todo)} of {len(groups)} lines already set up the suggested way"
         + (f"; {len(todo)} to look at: " + ", ".join(g.name for g in todo) + "." if todo else ".")
         + " " + " ".join(st_.checks))
    with st.expander("How the calls are made"):
        st.markdown(md(STATEMENT_NOTE))
    st.markdown(LEGEND, unsafe_allow_html=True)
    st.caption(f"Numbers in {st_.units}. Hover over a line's name for what it is, and over a ▸ or a number for "
               "the 10-K's page and quote. A line is in your model when a row has its numbers, alone or added up.")
    for title, statement in (("Income statement", stmts.IS), ("Balance sheet", stmts.BS)):
        gs = [g for g in groups if g.statement == statement]
        if not gs:
            continue
        lines = st_.of(statement)
        years = [y for y in st_.years if any(y in x.values for x in lines)][-3:]
        n = sum(not g.agrees for g in gs)
        with st.expander(f"{title} ({len(gs)} lines in the model" + (f", {n} to look at)" if n else ")"),
                         expanded=False):
            layout_table(gs, years)
    st.caption(tab_links("How to project each line is in the Projections tab."), unsafe_allow_html=True)


SAMPLE_GUIDANCE = ROOT / "fixtures" / "guidance"


GUIDE_STEPS = """Each document is read once through your AI chat (free), then saved. **All the files go in one chat:**

1. **Download each document's file** below (only the pages where management talks about the future, with
   instructions for the AI).
2. **Start one new conversation** with your AI (Claude preferred), **attach all the files**, and send the message below.
3. The AI answers **one file at a time**, each in a box with its own **copy button**. Copy the answer into that
   document's box below and press **Check the reply**. Then type **next** in the chat for the next file.

Every number is looked up in its quote and every quote on its page. If you paste a reply that holds several
answers, the app picks the one for that document."""


def sample_guidance() -> list:
    out = []
    for p in sorted((SAMPLE_GUIDANCE / "docs").glob("*.json")):
        d = docs_engine.load(SAMPLE_GUIDANCE / "docs", p.stem)
        reply = SAMPLE_GUIDANCE / f"{Path(d.name).stem}.json" if d else None
        if d and reply.exists():
            out.append((d, json.loads(reply.read_text(encoding="utf-8"))))
    return out


def check_guide_reply(d) -> None:
    tag = d.fingerprint[:12]
    try:
        answer = guide_engine.parse_reply(ss.get(f"gd_paste_{tag}", ""), d.name)
    except segs.ReplyError as e:
        ss[f"gd_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"gd_err_{tag}", None)
    guide_engine.save_reading(SEG_CACHE, d.fingerprint, answer, ss.get("seg_ai", ""))


def show_guide_paste(pending: list) -> None:
    st.markdown(md(GUIDE_STEPS))
    st.markdown("**The message to send once, with all the files attached**")
    st.code(guide_engine.PASTE_MESSAGE, language=None, wrap_lines=True)
    st.caption("Then, for each next file, just type: next")
    for d in pending:
        tag = d.fingerprint[:12]
        with st.container(border=True):
            st.markdown(f"**{esc(d.name)}** ({esc(d.type_label)})")
            if docs_engine.picture_only(d):
                st.warning(docs_engine.picture_only(d))
                if len(d.empty_pages) == d.page_count:
                    continue
            c1, c2 = st.columns([1, 2])
            text = guide_engine.reading_file(d)
            ai_task(one_file.Task(f"gd:{tag}", f"{d.name} ({d.type_label})", "Guidance", text),
                    lambda got, tag=tag, d=d: (ss.__setitem__(f"gd_paste_{tag}", got[f"gd:{tag}"]),
                                               check_guide_reply(d)))
            c1.download_button("(1) Download this document's file", text, key=f"gd_dl_{tag}", mime="text/plain",
                               file_name=f"{Path(d.name).stem}_guidance_for_ai.txt")
            c1.caption(f"{len(guide_engine.relevant_pages(d))} pages, about {len(text) // 4:,} tokens. (2) Attach it, "
                       "with the other files, in one new conversation.")
            c2.text_area("(3) Paste the AI's answer for this document here", key=f"gd_paste_{tag}", height=110,
                         placeholder='The reply starts with {"company": ...')
            c2.button("Check the reply", key=f"gd_check_{tag}", on_click=check_guide_reply, args=(d,))
            if ss.get(f"gd_err_{tag}"):
                problems, fix = ss[f"gd_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in problems)))
                c2.caption("Send this in the same chat, then paste the new answer:")
                c2.code(fix, language=None, wrap_lines=True)


@st.cache_data(show_spinner=False)
def check_assumptions(data: bytes, name: str, key: tuple, _guides, _history, _comparison, _findings):
    """key: the readings used (so a new reading gives new verdicts)."""
    return assume.check(data, _guides, _history, _comparison, _findings)


def verdict_table(vs: list) -> None:
    head = "".join(f"<th>{h}</th>" for h in ("Projection", "Model", "Guidance", "What the check found",
                                              "Suggested change"))
    arrow = "<span class='arw'>▸</span>"
    rows = []
    for v in vs:
        hover = (("From " + v.source) if v.source else "No guidance from management on this.") + (
            f" In your model: {v.sheet}." if v.sheet else "") + (f" How the model's number is worked out: {v.how}"
                                                                 if getattr(v, "how", "") else "")
        rows.append(f"<tr><td class='lab'>{esc(v.projection)}{tip(arrow, hover)}</td><td>{esc(v.model)}</td>"
                    f"<td class='wrap'>{esc(v.guidance)}</td><td class='wrap'>{esc(v.what)}</td>"
                    f"<td class='wrap'>{esc(v.fix)}</td></tr>")
    st.markdown(f"<table class='ct findings verdicts'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}"
                "</tbody></table>", unsafe_allow_html=True)


def show_guidance_section(data: bytes, name: str, got, review_res, ups: list, sample: bool) -> None:
    st.header("Checks Against Management's Guidance")
    st.caption("Every projection gets one verdict: in line with what management has said, more optimistic or more "
               "cautious than management, or no guidance (then it is compared with the company's own past years).")
    if got is None:
        st.info("This needs the 10-K comparison in the Model Check and Consolidations tab first: it tells the app "
                "which row of your model is which "
                "line (revenue, costs, segment profit), so each projection is checked against the right guidance.")
        return
    h, comp = got[:2]
    lists, pending, docs = guidance_readings(ups, sample)
    if not ups and not sample:
        st.info("Upload the latest earnings call transcript, investor presentation and 10-Q on the left to check "
                "your projections against management's guidance. Until then, the projections are only compared "
                "with the company's past years:")
        sec_pull_here("guide_cmp", "the latest 10-Q and earnings release (the call transcript isn't filed with SEC, "
                                   "so upload or paste it).")
    for d, items in lists:
        bad = [g for g in items if not g.checked]
        if not bad and not ups:
            continue                          # all checked: nothing to say
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        with c1:
            if bad:
                note(f"{d.name}: {len(bad)} pieces of guidance left out because their quote or number could not be "
                     "found.", small=True)
            else:
                st.caption(d.name)
        if ups:
            c2.button("Read again", key=f"gd_again_{d.fingerprint[:12]}", on_click=guide_engine.forget_reading,
                      args=(SEG_CACHE, d.fingerprint),
                      help="Forget the saved reading of this document and read it again through your AI chat.")
    if pending:
        show_guide_paste(pending)
        if lists:
            note("The verdicts below use only the documents read so far.", small=True)
    guides = guide_engine.combine([items for _, items in lists])
    left_out = [g for g in guides if not g.checked]
    if left_out:
        with st.expander(f"Left out: {len(left_out)} pieces of guidance whose quote or number was not found"):
            st.markdown(md("\n".join(f"- {g.about or g.name} ({g.sources[0]['document'] if g.sources else ''}): "
                                       f"{g.problem}" for g in left_out)))
    key = tuple(sorted((d.name, len(items)) for d, items in lists)) + (len(h.lines),)
    with st.spinner("Checking the projections..."):
        vs = check_assumptions(data, name, key, guides, h, comp, review_res.findings)
    if not vs:
        st.success("Nothing to check yet.")
        return
    st.caption("Hover over the ▸ next to a projection for management's page and quote. Where the model has no row "
               "for a number (e.g. a segment's operating ratio), the app works it out from the rows the 10-K "
               "comparison matched, and says how.")
    for g, desc in assume.GROUPS:
        group = [v for v in vs if v.group == g]
        if not group:
            continue
        with st.expander(f"{g} ({len(group)})", expanded=False):
            st.caption(desc)
            verdict_table(group)


SEG_INTRO = """Each segment's revenue is **volume × price** where the 10-Ks give both (the app finds the pair that
matches reported revenue every year), otherwise the growth of each piece the 10-Ks report (e.g. by country).
**Light blue rows are inputs**, started from history and management's guidance: change them under each segment.
Hover over a line's name for what it is and how it is projected."""


NO_GUIDANCE = ("No guidance read yet, so the starting projections follow history only. Add management's "
               "documents under 3. on the left to aim them at its guidance.")


SIMPLE_REV = ("Simple version: still volume × price, with fewer inputs: one volume per segment (e.g. pounds per day "
              "instead of shipments per day × weight per shipment); a segment built from pieces with no volumes (e.g. "
              "countries) grows at one rate.")


SIMPLE_COST = ("Simple version: the big costs as in the detailed version; the lines under 3% of revenue in every year "
               "are added into one \"Other costs (smaller items)\" line, and corporate is one line.")


@st.cache_data(show_spinner=False)
def _segment_raw(key: tuple, _history, _guides, simple: bool = False, case: str = "base"):
    """key: the readings used. The app's starting projections (a fresh copy every time)."""
    a = sbuild.build(_history, _guides, simple=simple)
    return sbuild.downside(a) if case == "downside" else a


def segment_analysis(key: tuple, _history, _guides, simple: bool = False, case: str = "base"):
    """The Revenue build's starting projections: the app's own, with the Projection building answers on top (the
    downside made from the answered base case)."""
    pb = pb_context(key, _history, _guides)
    if pb is None:
        return _segment_raw(key, _history, _guides, simple, case)
    qs, ans, eff = pb
    a = _segment_raw(key, _history, _guides, simple, "base")
    quest.apply_revenue(a, qs, ans)
    if eff is not None:
        events_engine.apply_builds(a, None, eff)
    if case != "downside":
        return a
    d = sbuild.downside(a)
    quest.downside_revenue(d, a, qs, ans)
    return d


def cost_analysis(key: tuple, _history, _guides, rsimple: bool = False, csimple: bool = False, case: str = "base"):
    """The Cost build's starting projections, on the Revenue build of the same case (answers included)."""
    pb = pb_context(key, _history, _guides)
    if pb is None:
        return _cost_raw(key, _history, _guides, rsimple, csimple, case)
    qs, ans, eff = pb
    a = segment_analysis(key, _history, _guides, rsimple, "base")
    c = cbuild.build(_history, a, _guides, simple=csimple)
    quest.apply_costs(c, qs, ans)
    if eff is not None:
        events_engine.apply_builds(a, c, eff)
    cbuild.compute(c, a)
    if case != "downside":
        return c
    da = segment_analysis(key, _history, _guides, rsimple, "downside")
    dc = cbuild.downside(c, da)
    quest.downside_costs(dc, c, qs, ans)
    cbuild.compute(dc, da)
    return dc


@st.cache_data(show_spinner=False)
def _cost_raw(key: tuple, _history, _guides, rsimple: bool = False, csimple: bool = False, case: str = "base"):
    """key: the readings used. The app's starting cost build, on the starting revenue build of the same case."""
    a = sbuild.build(_history, _guides, simple=rsimple)
    c = cbuild.build(_history, a, _guides, simple=csimple)
    return cbuild.downside(c, sbuild.downside(a)) if case == "downside" else c


def _sync_case(src: str) -> None:
    """One downside switch for both build tabs: turning it on in one turns it on in the other."""
    ss["downside"] = ss[src]
    for k in ("down_rev", "down_cost"):
        ss[k] = ss[src]


def build_switches(which: str) -> tuple:
    """(case, simple) for a build tab, from its two switches."""
    ss.setdefault(f"down_{which}", bool(ss.get("downside")))
    c1, c2 = st.columns(2)
    c1.toggle("Downside case", key=f"down_{which}", on_change=_sync_case, args=(f"down_{which}",),
              help="A recession like the one in CREDIT's XPO model: the first year as in the base case, a three-year "
                   "downturn sized from the company's worst year in the 10-Ks (harsher at the trough), then back to "
                   "the base case. Turns on in both build tabs.")
    c2.toggle("Simple version", key=f"simple_{which}",
              help=SIMPLE_REV if which == "rev" else SIMPLE_COST)
    return ("downside" if ss.get(f"down_{which}") else "base"), bool(ss.get(f"simple_{which}"))


def why_numbers(s, edits: dict, case: str) -> None:
    """Every input of a segment, year by year: why the app chose each number (years with the same reason together)."""
    with st.expander("Why these numbers" + (" (downside case)" if case == "downside" else "")):
        parts = []
        for i in s.inputs:
            items = "".join(f"<li><b>{esc(ys)}</b> ({esc(v)}): {esc(t)}</li>"
                            for ys, v, t in sbuild.explain(i, edits.get(i.key)))
            parts.append(f"<p class='wyh'>{esc(i.name)}</p><ul class='wy'>{items}</ul>")
        st.markdown("".join(parts), unsafe_allow_html=True)


_fmt = sbuild.cell_text


def segment_about(h, name: str) -> None:
    """One sentence on what the segment does, as read from the 10-K (its quote was found on its page)."""
    text = next((t for k, t in (getattr(h, "descriptions", None) or {}).items() if segs._key(k) == segs._key(name)),
                "")
    if text:
        st.markdown(f"<div class='note small'><b>What it does:</b> {esc(text)}</div>", unsafe_allow_html=True)


def build_table(a, s, edits: dict) -> None:
    """One segment's build: actual years, then projected years (shaded); inputs light blue; changed inputs marked."""
    head = "<th>Line</th>" + "".join(f"<th>{y}</th>" for y in a.actual) + "".join(
        f"<th class='proj'>{y}E</th>" for y in a.projected)
    by = {i.key: i for i in s.inputs}
    rows = []
    for r in s.rows:
        i = by.get(r.input_key)
        seg = "" if s.name == "All" else s.name
        hover = line_help.explain_build(r.name, seg, r.unit) + (f" How it is projected: {i.why}" if i and i.why
                                                                 else "")
        name = tip(f"<span class='g'>{esc(r.name)}</span>", hover) if hover.strip() else esc(r.name)
        unit = esc(sbuild.unit_label(r, a.units))
        note_ = f"<span class='nt'>{esc(r.note)}</span>" if r.note else ""
        cells = "".join(f"<td>{_fmt(r.values.get(y), r.unit, r.kind, a.units)}</td>" for y in a.actual)
        for y in a.projected:
            chg = " chg" if i and y in edits.get(i.key, {}) else ""
            cells += f"<td class='proj{chg}'>{_fmt(r.values.get(y), r.unit, r.kind, a.units)}</td>"
        rows.append(f"<tr class='{r.kind}'><td class='lab'>{name}<span class='small'>{unit}</span>{note_}</td>"
                    f"{cells}</tr>")
    st.markdown(f"<table class='ct build'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                unsafe_allow_html=True)


def _show(i, v: float) -> float:
    """An input as typed in the table: growth and shares in %, levels as they are."""
    return round(v * 100, 2) if (i.mode == sbuild.GROWTH or i.pct) else round(v, 2)


def _seg_tag(name: str) -> str:
    return f"{zlib.crc32(name.encode('utf-8')):08x}"


def reset_segment(tag: str) -> None:
    ss[f"sb_ver_{tag}"] = ss.get(f"sb_ver_{tag}", 0) + 1


def segment_editor(a, s, prefix: str = "") -> dict:
    """The inputs of one segment, projected years only, as an editable table. Returns {input key: {year: value}} for
    the cells the user changed."""
    tag = prefix + _seg_tag(s.name)
    rows = {i.label(): {str(y): _show(i, i.values[y]) for y in a.projected} for i in s.inputs}
    df = pd.DataFrame.from_dict(rows, orient="index")
    cfg = {str(y): st.column_config.NumberColumn(f"{y}E", format="%.2f", step=0.1) for y in a.projected}
    got = st.data_editor(df, key=f"sb_ed_{tag}_{ss.get(f'sb_ver_{tag}', 0)}", column_config=cfg,
                         use_container_width=True)
    edits = {}
    for i in s.inputs:
        for y in a.projected:
            try:
                typed = float(got.loc[i.label(), str(y)])
            except (TypeError, ValueError, KeyError):
                continue
            if math.isnan(typed) or abs(typed - _show(i, i.values[y])) < 1e-9:
                continue
            edits.setdefault(i.key, {})[y] = typed / 100 if (i.mode == sbuild.GROWTH or i.pct) else typed
    return edits


def revenue_chart(a) -> None:
    rows = []
    for s in a.segments:
        for y in a.years:
            if s.revenue.get(y) is not None:
                rows.append({"Year": f"{y}{'E' if y in a.projected else ''}", "Segment": s.name,
                             "Revenue": s.revenue[y], "Kind": "Projected" if y in a.projected else "Actual"})
    if not rows:
        return
    df = pd.DataFrame(rows)
    chart = alt.Chart(df).mark_bar(size=26, cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        x=alt.X("Year:N", sort=None, title=None),
        y=alt.Y("sum(Revenue):Q", title=f"Revenue ({a.units})"),
        color=alt.Color("Segment:N", legend=alt.Legend(orient="top", title=None)),
        opacity=alt.condition(alt.datum.Kind == "Projected", alt.value(0.6), alt.value(1.0)),
        tooltip=["Segment", "Year", alt.Tooltip("Revenue:Q", format=",.0f")])
    st.altair_chart(chart.properties(height=260), use_container_width=True)


def build_inputs(tenks: list, sample: bool, guide_ups: list, gd_sample: bool, what: str):
    """(history, guides, guidance documents, key) for the revenue and cost builds, or None (with a message)."""
    readings, pending, _ = tenk_readings(tenks, sample)
    if not readings:
        st.info(f"Upload the company's 10-Ks on the left (or tick the XPO sample) and read them in the first tab: the "
                f"{what} is built from them." if not pending else
                f"Read the 10-Ks through your AI chat in the first tab first: the {what} is built from them.")
        if not pending:
            sec_pull_here(f"build_{re.sub(r'[^a-z]', '', what.lower())}", f"the 10-Ks the {what} is built from.")
        return None
    h = segs.combine(readings)
    if not [x for x in h.segments if segs._key(x) not in ("total", "corporate")]:
        st.info("The 10-Ks give no segment numbers to build from.")
        return None
    lists, _, _ = guidance_readings(guide_ups, gd_sample)
    guides = [g for g in guide_engine.combine([items for _, items in lists]) if g.checked]
    key = tuple(sorted((rd.document, len(rd.items)) for rd in readings)) + tuple(
        sorted((d.name, len(items)) for d, items in lists))
    return h, guides, lists, key


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def fred_series(ids: tuple, day: str) -> dict:
    """FRED series, refreshed at most every few hours (the saved copy if FRED cannot be reached)."""
    return fred.load(list(ids), today=dt.date.fromisoformat(day))


def fred_bp(pct_value: float) -> str:
    return f"{pct_value * 100:,.0f}bp"            # FRED gives spreads in percent


def _growth(d: dict) -> dict:
    return {y: d[y] / d[y - 1] - 1 for y in d if y - 1 in d and d[y - 1] and d[y] is not None}


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def eia_series(day: str) -> tuple:
    return eia.load(today=dt.date.fromisoformat(day))


def eia_outlook(a) -> None:
    """EIA's forecasts for oil and gas prices and US production, next to the build's revenue growth."""
    o, msg = eia_series(dt.date.today().isoformat())
    st.markdown("**EIA's forecast (Short-Term Energy Outlook)**")
    if o is None:
        note(msg, small=True)
        return
    today = dt.date.today()
    years = [today.year - 1] + o.forecast_years(today)
    short = {"dollars per barrel": "$ a barrel", "dollars per million Btu": "$ per million BTU",
             "million barrels per day": "million barrels a day", "billion cubic feet per day": "bn cubic feet a day"}
    head = "| | " + " | ".join(f"{y}{'' if y < today.year else 'E'}" for y in years) + " |"
    lines = [head, "|---|" + "---:|" * len(years)]
    for sid, name in eia.SERIES.items():
        v = o.values.get(sid, {})
        unit = short.get(o.units.get(sid, ""), o.units.get(sid, ""))
        lines.append(f"| {name} ({unit}) | " + " | ".join(f"{v[y]:,.2f}" if y in v else "n.a." for y in years)
                     + " |")
    st.markdown("\n".join(lines))
    rev = _growth(a.total)
    wti = o.values.get("WTIPUUS", {})
    nxt = [y for y in o.forecast_years(today) if y > today.year]
    if nxt and wti.get(nxt[0]) and wti.get(nxt[0] - 1):
        y = nxt[0]
        g = wti[y] / wti[y - 1] - 1
        st.markdown(md(f"EIA expects the oil price to change by **{g * 100:+.1f}%** in {y}"
                       + (f"; the build's revenue growth for {y}E is **{rev[y] * 100:+.1f}%**." if y in rev else ".")
                       + " Compare the model's price deck with EIA's prices."))
    st.caption(md((msg + " " if msg else "") + "This year's figure is partly actual, partly forecast. Source: "
                  + o.source()))


def industry_demand(company: str, a, down) -> None:
    """The industry's demand on FRED next to the revenue build: growth year by year, and how far it fell in 2009
    and 2020 against the downside case's weakest year."""
    st.markdown("#### Industry demand check (FRED)")
    found = dh.lookup_sic(company)
    sic_industry = dh.industry_of_sic(found["sic"]) if found else None
    options = list(fred.DEMAND)
    start = options.index(sic_industry) if sic_industry in options else 0
    industry = st.selectbox(
        "Industry", options, index=start, key="demand_industry",
        help=(f"From the company's SIC code on SEC EDGAR: {found['sic']} ({found['sic_name']})"
              + ("" if sic_industry in options else f", in {sic_industry}, which has no single demand series on "
                 "FRED") + ". Change it if another fits better.") if found else
             "The company's SIC code could not be found on SEC EDGAR, so pick its industry.")
    sid, what = fred.DEMAND[industry]
    prices = fred.PRICES.get(industry, [])
    got = fred_series((sid,) + tuple(p for p, _ in prices), dt.date.today().isoformat())
    s = got.get(sid)
    if not s or not s.obs:
        note("The industry series could not be fetched from FRED and there is no saved copy.", small=True)
        return
    prices = [(got[p], name) for p, name in prices if got.get(p) and got[p].obs]
    ind, rev = s.growth(), _growth(a.total)
    last = s.last12_growth()
    st.caption(md(f"**{what}** against the company's total revenue growth in the build above. Calendar years "
                  "for the industry, fiscal years for the company."
                  + (f" Latest 12 months (to {last[0][:7]}): **{last[1] * 100:+.1f}%** on the 12 before."
                     if last and last[1] is not None else "")))
    rows = [sbuild.Row(f"Industry: {what}", "%", {y: g for y, g in ind.items() if y in a.years}, "growth")]
    rows += [sbuild.Row(f"{name.split(' (')[0]}", "%", {y: g for y, g in ps.growth().items() if y in a.years},
                        "growth") for ps, name in prices]
    rows.append(sbuild.Row(f"{company} revenue growth", "%", rev, "growth"))
    build_table(a, sbuild.Segment("Industry", "", "", [], rows=rows), {})
    for ps, name in prices:
        day, v = ps.latest()
        avg = ps.annual()
        yr = max(avg) if avg else None
        st.caption(md(f"**{name}**: {v:,.2f} on {day}" + (f"; {yr} average {avg[yr]:,.2f}" if yr else "")
                      + ". Revenue follows prices more than volumes here, so check the model's price "
                      "assumptions against these. " + ", ".join(
                          f"{y}: {g * 100:+.0f}%" for y, g in fred.downturn_falls(ps, industry).items())
                      + " in past downturns (yearly average)."))
    if industry == "Oil and gas":
        eia_outlook(a)
    falls = fred.downturn_falls(s, industry)
    dg = {y: g for y, g in _growth(down.total).items() if y in down.projected}
    worst = min(dg.items(), key=lambda kv: kv[1]) if dg else None
    parts = [f"{y}: {g * 100:+.1f}%" for y, g in falls.items()]
    text = (f"In past downturns the industry's demand changed by {', '.join(parts)} (yearly average)." if parts
            else "The series does not go back to 2009 or 2020.")
    if worst:
        # revenue = volume x price: where prices lead, the deepest fall is volume and price together
        lows = [(g, "the industry's worst downturn year") for g in falls.values()]
        if prices:
            pf = fred.downturn_falls(prices[0][0], industry)
            lows += [((1 + falls.get(y, 0.0)) * (1 + g) - 1,
                      f"{y}, when {what} and the {prices[0][1].split(' (')[0]} together moved revenue by "
                      f"about {((1 + falls.get(y, 0.0)) * (1 + g) - 1) * 100:+.0f}%") for y, g in pf.items()]
        deepest = min(lows, key=lambda x: x[0]) if lows else None
        text += (f" The downside case's weakest year is {worst[0]}E at **{worst[1] * 100:+.1f}%** revenue growth"
                 + ("" if deepest is None else
                    (f", a milder drop than {deepest[1]}." if worst[1] > deepest[0] else
                     f", at least as deep as {deepest[1]}.")))
    st.markdown(md(text))
    st.caption(md("Revenue can fall more or less than its industry (pricing, market share, mix). Source: "
                  + "; ".join(x.source() for x in [s] + [ps for ps, _ in prices])))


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
far out. Your answers set the starting numbers in the **Revenue build**, **Cost build** and **Full model export**
tabs (its Weak case comes from your Downside answers), and every answer and its reason goes on the export's
Projection Explanations tab. Changes you make by hand in the build tabs still win."""


PB_BEFORE = """**Before you start**, research the company and its industry: the questions are hard on purpose, and an
answer you can't defend is worse than letting Credit Wizard decide. Read at least the latest 10-K's MD&A and segment
note, the last two earnings calls, the investor presentation and the 10-Qs since the 10-K; know what the industry's
demand data says (the Revenue build tab's Industry demand check) and what peers are guiding."""


def pb_slug(company: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (company or "company").lower()).strip("_")[:40] or "company"


def pb_answers(company: str) -> dict:
    """This company's answers (kept in the session, and on disk so they come back)."""
    store = ss.setdefault("pb_ans", {})
    k = pb_slug(company)
    if k not in store:
        try:
            store[k] = json.loads((SEG_CACHE / f"answers_{k}.json").read_text("utf-8"))
        except (OSError, ValueError):
            store[k] = {}
    return store[k]


def pb_save(company: str) -> None:
    k = pb_slug(company)
    data = json.dumps(pb_answers(company), indent=1, default=str)
    try:
        SEG_CACHE.mkdir(parents=True, exist_ok=True)
        (SEG_CACHE / f"answers_{k}.json").write_text(data, encoding="utf-8")
    except OSError:
        pass
    c = ss.get("saved_company")
    if c and c != NONE_SAVED:                           # saved with the company, like its readings
        try:
            saved_store().save(c, [(saved_docs.READINGS, f"seg__answers_{k}.json", data.encode("utf-8"))])
            ss["saved_version"] = ss.get("saved_version", 0) + 1
        except Exception:                               # noqa: BLE001  (see saved_store)
            pass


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
            st.caption("The company isn't found on SEC by its name, so the model export's questions can't be added.")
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
            st.caption("In the 10-Ks: " + ", ".join(f"{y}: {quest.show(q.kind, v, q.unit)}"
                                                   for y, v in sorted(q.history.items()) if v is not None))
        st.caption(md(f"What to research: {q.research}"))
        if q.note:
            st.caption(q.note)
        ids = [o.id for o in q.options] + [quest.OTHER]
        labels = {o.id: o.label for o in q.options}
        labels[quest.OTHER] = "Other: write your own view"
        st.radio("Your answer", ids, index=ids.index(cur["pick"]) if cur.get("pick") in ids else None,
                 format_func=lambda i: labels.get(i, i), key=f"pbr_{q.id}", label_visibility="collapsed",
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
    rows = quest.explanations(allq, ans)
    if rows:
        st.markdown("**Your answers** (they go on the export's Projection Explanations tab)")
        st.dataframe(pd.DataFrame([{"Part": a, "Question": b_, "Answer": c_, "Reason": d_} for a, b_, c_, d_ in rows]),
                     hide_index=True, width="stretch")
        st.caption(tab_links("The Revenue build, Cost build and Full model export tabs now start from these answers."),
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
    st.altair_chart(line.properties(height=260), use_container_width=True)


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
                ("slide_gd_upload", "guidance")]


@st.cache_resource(show_spinner=False)
def _store_for(key: str, engine_version: str):
    return saved_docs.store(SAVED_DIR)
