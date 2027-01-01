"""Credit Wizard screens: the two functions' names, 10-K and SEC EDGAR documents.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# ============================================================ which function (Milestone 9)
BOND_FUNCTION, MODEL_FUNCTION = "Interpret the Results", "Build and Improve the Model"
SAMPLE_MODEL = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"











@st.cache_data(show_spinner=False)
def review_model(data: bytes, name: str):
    return mreview.review(data, name)


def show_findings(res) -> None:
    """The suggestions, grouped, each row with hover text on what the check means and how the tab was read."""
    years = {s.name: s for s in res.sheets}

    def how_read(sheet_names: str) -> str:
        out = []
        for nm in [x.strip() for x in sheet_names.split(",")]:
            s = years.get(nm)
            if not s:
                continue
            labs = [lab for _, lab in s.years]
            proj = next((lab for c, lab in s.years if c == s.first_projected), None)
            out.append(f"On '{nm}', the years run {labs[0]} to {labs[-1]}"
                       + (f"; projections start in {proj} ({s.how_split})." if proj else
                          "; no projected years were found, so only the error check ran there."))
        return " ".join(out)

    total = len(res.findings)
    st.subheader(f"Suggestions for {res.name}")
    for p in res.problems:
        st.error(md(p))
    if res.problems:
        return
    if not total:
        st.success("No problems found by these checks.")
        return
    groups = [(g, d, fs) for g, d, fs in res.by_group() if fs and g != mreview.LINE[0]]
    total = sum(len(fs) for _, _, fs in groups)
    if not total:
        st.success("No problems found by these checks.")
    else:
        one = {"Errors": "error", "Projections that stop or fall to zero": "projection that stops or falls to zero",
               "Rows that do not link up": "row that does not link up",
               "Things to label or make consistent": "thing to label or make consistent"}
        counts = [f"{len(fs)} " + (one[g] if len(fs) == 1 and g in one else g[0].lower() + g[1:])
                  for g, _, fs in groups]
        note(f"{total} suggestion{'s' if total != 1 else ''}: " + "; ".join(counts) + ".")
    for g, desc, fs in groups:
        with st.expander(f"{g} ({len(fs)})", expanded=False):
            st.caption(desc)
            findings_table(fs, lambda f, d=desc: d + " " + how_read(f.sheet))


def findings_table(fs: list, hover, first: str = "Row in your model", wrong: str = "What looks wrong") -> None:
    """One table of suggestions; hover(f) is the text behind the ▸ next to each row's name."""
    head = "".join(f"<th>{h}</th>" for h in (first, "Tab", "Cells", wrong, "Suggested change"))
    arrow = "<span class='arw'>▸</span>"
    body = "".join(
        f"<tr><td class='lab'>{esc(f.row)}{tip(arrow, hover(f))}</td>"
        f"<td>{esc(f.sheet)}</td><td>{esc(f.cells)}</td><td class='wrap'>{esc(f.what)}</td>"
        f"<td class='wrap'>{esc(f.fix)}</td></tr>" for f in fs)
    st.markdown(f"<table class='ct findings'><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>",
                unsafe_allow_html=True)


SEG_CACHE = Path(os.environ.get("CREDIT_SEGMENT_CACHE") or ROOT / "segment_cache")
TENK_CACHE = ROOT / "document_cache"
SAMPLE_SEGMENTS = ROOT / "fixtures" / "segments"


@st.cache_data(show_spinner=False)
def read_tenk(data: bytes, name: str):
    return docs_engine.load_or_read(data, name, TENK_CACHE)


@st.cache_data(show_spinner=False)
def compare_model(data: bytes, name: str, key: tuple, _history):
    """key: the readings used (so a new reading gives a new comparison)."""
    return mcompare.compare(data, _history, name)


def sample_tenks() -> list:
    """The XPO sample: the two 10-Ks as read by the app, and a checked reading of each."""
    out = []
    for p in sorted((SAMPLE_SEGMENTS / "docs").glob("*.json")):
        d = docs_engine.load(SAMPLE_SEGMENTS / "docs", p.stem)
        reply = SAMPLE_SEGMENTS / f"{Path(d.name).stem}.json" if d else None
        if d and reply.exists():
            out.append((d, json.loads(reply.read_text(encoding="utf-8"))))
    return out


def check_tenk_reply(d) -> None:
    tag = d.fingerprint[:12]
    try:
        answer = segs.parse_reply(ss.get(f"seg_paste_{tag}", ""), d.name)
        names = segs.no_segment_revenue(segs.check_reading(answer, d))
        if names and not ss.get(f"seg_retry_{tag}"):       # said now, with what to tell the AI, not after it is saved; asked once
            ss[f"seg_retry_{tag}"] = True
            raise segs.ReplyError(["No revenue by segment could be found in the 10-K from this reply. Paste the message below to the AI, "
                                   "then its new reply here."],
                                  f"Please answer that file again. I need each segment's revenue ({', '.join(names)}) as kind \"revenue\", with "
                                  "the table row copied word for word from the page it is on, with its numbers. Send the whole JSON object "
                                  "again, in one ```json code block, with no other text.")
    except segs.ReplyError as e:
        ss[f"seg_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"seg_err_{tag}", None)
    segs.save_reading(SEG_CACHE, d.fingerprint, answer, ai_used())


def forget_tenk_reading(fp: str) -> None:
    ss.pop(f"seg_retry_{fp[:12]}", None)
    (SEG_CACHE / f"{fp}.json").unlink(missing_ok=True)


def nice_company(name: str, ticker: str = "") -> str:
    """'NRG ENERGY, INC.' as SEC lists it -> 'NRG Energy, Inc.'"""
    if not name.isupper():
        return name
    return " ".join(w if w.strip(",.") == ticker or (k == 0 and re.fullmatch(r"[A-Z]{2}", w)) else w.title()
                    for k, w in enumerate(name.split()))                  # ("KB HOME" -> "KB Home")


def ai_message(message: str, files: int = 1) -> None:
    """The one line of directions, and the message to copy."""
    st.markdown(AI_LINE)
    st.code(message, language=None, wrap_lines=True)
    if files > 1:
        st.caption("Attach all the files in one chat, then type \"next\" after each answer.")


def _reading_paste(d, title: str, text: str, what: str, dl: str, paste: str, check: str, err: str, on_check) -> None:
    """One document: its file for the AI (what: a word or two for its file name), and the box for the reply."""
    with st.container(border=True):
        st.markdown(title)
        if docs_engine.picture_only(d):
            st.warning(docs_engine.picture_only(d))
            if len(d.empty_pages) == d.page_count:
                return
        c1, c2 = st.columns([1, 2])
        c1.download_button("Download the file", text, key=dl, mime="text/plain", file_name=ai_file_name(d, what))
        c2.text_area("Paste the AI's reply here, then press Ctrl + Enter", key=paste, height=110,
                     placeholder='The reply starts with {"company": ...')
        c2.button("Check the reply", key=check, on_click=on_check, args=(d,))
        if ss.get(err):
            problems, fix = ss[err]
            c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in problems)))
            c2.caption("Send this in the same chat, then paste the new answer:")
            c2.code(fix, language=None, wrap_lines=True)


def show_tenk_paste(pending: list, message: bool = True) -> None:
    if message:
        ai_message(segs.PASTE_MESSAGE, len(pending))
    for d in pending:
        tag = d.fingerprint[:12]
        saved = segs.load_reading(SEG_CACHE, d.fingerprint)
        again = " (read again: the file now looks for volumes, prices and acquisitions)" if saved and segs.thin(saved, d) else ""
        _reading_paste(d, f"**{esc(d.name)}: the numbers**{again}", segs.reading_file(d), "numbers", f"seg_dl_{tag}", f"seg_paste_{tag}",
                       f"seg_check_{tag}", f"seg_err_{tag}", check_tenk_reply)


LTM_NO = "No"


def ltm_documents(tenks: list, guides: list) -> tuple:
    """(newest 10-K, the newest 10-Q after it or None)."""
    if not tenks:
        return None, None
    return ltm_engine.quarter_for([read_any(u) for u in tenks], [read_any(u) for u in guides or []])


def ltm_reading(q) -> dict:
    """The AI's saved LTM reading of this 10-Q, or None."""
    return segs.load_reading(SEG_CACHE, q.fingerprint + ltm_engine.TAG) if q is not None else None


def ltm_wanted(q) -> bool:
    """The dropdown's answer; until it is used, yes when this 10-Q was already read for it."""
    if q is None:
        return False
    return ss.get("ltm_choice", LTM_NO if ltm_reading(q) is None else "Yes") != LTM_NO


def ltm_to_read(tenks: list, guides: list) -> int:
    q = ltm_documents(tenks, guides)[1]
    return int(ltm_wanted(q) and ltm_reading(q) is None)


def check_ltm_reply(q, months: int, h) -> None:
    tag = q.fingerprint[:12]
    try:
        answer = segs.parse_reply(ss.get(f"ltm_paste_{tag}", ""), q.name)
        wrong = ltm_engine.problem(segs.check_reading(answer, q), h, months, int(q.date[:4]))
        if wrong:
            raise segs.ReplyError([wrong], f"Please read the file again. {wrong} Use only the {ltm_engine.WORDS[months]} months "
                                           "columns, and reply with the JSON object only, in one ```json code block.")
    except segs.ReplyError as e:
        ss[f"ltm_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"ltm_err_{tag}", None)
    segs.save_reading(SEG_CACHE, q.fingerprint + ltm_engine.TAG, answer, ai_used())


def forget_ltm_reading(fp: str) -> None:
    ss["ltm_choice"] = "Yes"
    (SEG_CACHE / f"{fp}{ltm_engine.TAG}.json").unlink(missing_ok=True)


def ltm_box(tenks: list, guides: list) -> None:
    """The last twelve months in a dropdown of its own, open while its 10-Q waits to be read and gone once it is."""
    k, q = ltm_documents(tenks, guides)
    if k is None or ltm_wanted(q) and ltm_reading(q) is not None:
        return
    with st.expander("Optional last twelve months (LTM)", expanded=bool(ltm_to_read(tenks, guides))):
        ltm_question(tenks, guides)


def ltm_question(tenks: list, guides: list) -> None:
    """The choice that adds the last twelve months to the builds, and the 10-Q's file for the AI."""
    k, q = ltm_documents(tenks, guides)
    # the choice is kept apart from the box, which Streamlit forgets while another function is open
    ss["ltm_pick"] = "Yes" if (ltm_wanted(q) if q is not None else ss.get("ltm_choice", LTM_NO) != LTM_NO) else LTM_NO
    st.selectbox("Build out the last twelve months (LTM)?", [LTM_NO, "Yes"], key="ltm_pick",
                 on_change=lambda: ss.update(ltm_choice=ss["ltm_pick"]))
    if ss["ltm_pick"] == LTM_NO:
        return
    if q is None:
        st.info(f"The last twelve months are the 10-K's own year (to {ltm_engine.long_date(k.date)}) until a newer 10-Q is out. If there is one, "
                "pull the company from SEC or upload the 10-Q on the left.")
        return
    months = ltm_engine.months_between(k.date, q.date)
    st.caption(f"LTM to {ltm_engine.long_date(q.date)}: the 10-K's year + this 10-Q's {ltm_engine.WORDS[months]} months − the same months last year.")
    ai_message(segs.PASTE_MESSAGE)
    show_ltm_paste(tenks, guides)


def show_ltm_paste(tenks: list, guides: list) -> None:
    """The 10-Q's file for the AI, for the last twelve months."""
    k, q = ltm_documents(tenks, guides)
    months = ltm_engine.months_between(k.date, q.date)
    readings = tenk_readings(tenks, False)[0]
    h = segs.combine(readings) if any(r.document == k.name for r in readings) else None
    tag = q.fingerprint[:12]
    _reading_paste(q, f"**{esc(q.name)}: the last twelve months**", ltm_engine.quarter_file(q, months, h), "last 12 months", f"ltm_dl_{tag}",
                   f"ltm_paste_{tag}", f"ltm_check_{tag}", f"ltm_err_{tag}", lambda d: check_ltm_reply(d, months, h))


LOOKS_RIGHT, CHECK_AGAIN = "Yes", "No, check it again"
NOT_RIGHT = {"revenue": "a segment or product", "cost": "a cost or segment"}      # what each build can be missing


def looks_right_question(kind: str) -> str:
    return (f"Does this {kind} build look right? (It may not if it isn't detailed enough, has wrong numbers, is missing "
            f"{NOT_RIGHT[kind]}, or doesn't add up to the total)")


def check_second_reply(d, kind: str) -> None:
    """The AI's second reading of a 10-K: what it adds or corrects joins the first one."""
    tag = f"{kind}_{d.fingerprint[:12]}"
    try:
        more = build_check.parse(ss.get(f"bc_paste_{tag}", ""), d.name)
        saved = segs.load_reading(SEG_CACHE, d.fingerprint) or {}
        answer, added, fixed, failed = build_check.merge(saved.get("answer") or {"items": []}, more, d)
        if failed and not added and not fixed:
            raise segs.ReplyError([f"{x}: its quote or number was not found in the 10-K" for x in failed[:8]],
                                  "Please send your answer again. Copy each quote word for word from the page it cites, with its numbers. "
                                  "Reply with the JSON object only, in one ```json code block.")
    except segs.ReplyError as e:
        ss[f"bc_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"bc_err_{tag}", None)
    seconds = (saved.get("seconds") or []) + ([{"kind": kind, "reply": more}] if added or fixed else [])
    segs.save_reading(SEG_CACHE, d.fingerprint, answer, ai_used(), sorted({*(saved.get("checked") or []), kind}),
                      saved.get("first") or saved.get("answer") or {"items": []}, seconds)
    ss.pop(f"bc_undone_{kind}", None)
    ss.setdefault(f"bc_told_{kind}", {})[d.name] = [(word, names) for word, names in (
        ("added", added), ("corrected", fixed), ("left out (not found in the 10-K)", failed)) if names]
    ss.setdefault(f"bc_before_{kind}", ss.get(f"bc_now_{kind}"))


def undo_second_check(kind: str, docs: list, choice: str) -> None:
    """The build as it was before its second check. The 10-Ks still count as checked, so the box doesn't open again by itself."""
    for d in docs:
        saved = segs.load_reading(SEG_CACHE, d.fingerprint) or {}
        if any(s["kind"] == kind for s in saved.get("seconds") or []):
            answer, rest = build_check.undo(saved, kind, d)
            segs.save_reading(SEG_CACHE, d.fingerprint, answer, saved.get("reader", ""), saved.get("checked"), saved["first"], rest)
    ss.pop(f"bc_told_{kind}", None)
    ss.pop(f"bc_before_{kind}", None)
    ss[choice], ss[f"bc_undone_{kind}"] = LOOKS_RIGHT, tuple(d.fingerprint for d in docs)


BUILD_USES = {"revenue": "The build uses a segment's revenue, pieces that add up to it, and volumes or prices for the latest two years. "
                         "Capacity, utilization and sales by country don't change it.",
              "cost": "The build uses each segment's costs, profit and D&A."}


def build_numbers(build) -> list:
    """A build's rows, to tell whether a second check changed any of them."""
    return [(s.name, r.name, sorted((y, round(v, 4)) for y, v in r.values.items() if v is not None)) for s in build.segments for r in s.rows]


def second_check(kind: str, findings: list, h, tenks: list, build=None) -> None:
    """What the app's own checks found in this build, and the dropdown that sends the 10-Ks through the AI a second time. It opens
    by itself when a check failed and the 10-K was not read again yet."""
    if findings:
        st.warning(md("**Check this build:**\n\n" + "\n".join(f"- {f.text}" for f in findings)))
    docs = [read_any(u) for u in tenks or []]
    saved = {d.fingerprint: segs.load_reading(SEG_CACHE, d.fingerprint) for d in docs}
    docs = [d for d in docs if saved[d.fingerprint]]
    if not docs:
        return
    left = [d for d in docs if kind not in (saved[d.fingerprint].get("checked") or [])]
    # one answer per company and reading state: after the last reply is in, the box goes back to Yes by itself
    state = zlib.crc32(repr((kind, sorted(d.fingerprint for d in docs), len(left) == 0)).encode())
    opened = bool(left) and any(f.reread for f in findings)
    kept = ss.get(f"bc_choice_{state}", CHECK_AGAIN if opened else LOOKS_RIGHT)
    pick = f"bc_pick_{kind}_{state}"
    ss[pick] = kept
    st.selectbox(looks_right_question(kind), [LOOKS_RIGHT, CHECK_AGAIN], key=pick,
                 on_change=lambda: ss.update({f"bc_choice_{state}": ss[pick]}))
    told = {n: t for n, t in (ss.get(f"bc_told_{kind}") or {}).items() if n in {d.name for d in docs}}
    whose, now = sorted(d.fingerprint for d in docs), build_numbers(build) if build is not None else None
    ss[f"bc_now_{kind}"] = (whose, now)
    for n, t in told.items():
        st.success(md(f"**{n}**, read again: " + (", ".join(f"{len(names)} {word}" for word, names in t) or "nothing more was found") + "."))
    before = ss.get(f"bc_before_{kind}")
    if any(told.values()):
        if before and before[0] == whose and now is not None:
            if before[1] == now:
                st.info(f"The {kind} build did not change. {BUILD_USES[kind]}")
            else:
                st.success(f"The {kind} build was updated with what was found.")
        with st.expander("What the second check found"):
            st.markdown(md("\n".join(f"- **{word.capitalize()}:** {', '.join(names)}" for t in told.values() for word, names in t)))
    changed = [d for d in docs if any(s["kind"] == kind for s in saved[d.fingerprint].get("seconds") or [])]
    if changed:
        st.button("Go back to the original build", key=f"bc_undo_{kind}", on_click=undo_second_check, args=(kind, docs, f"bc_choice_{state}"),
                  help=f"Takes out what the second check changed in the {kind} build.")
    elif ss.get(f"bc_undone_{kind}") == tuple(d.fingerprint for d in docs):
        st.success(f"The original {kind} build is back.")
    if ss[pick] == LOOKS_RIGHT:
        return
    todo = left or docs                       # all read again already: the user may ask once more
    ai_message(segs.PASTE_MESSAGE, len(todo))
    for d in todo:
        tag = f"{kind}_{d.fingerprint[:12]}"
        _reading_paste(d, f"**{esc(d.name)}: second check of the {kind} build**", build_check.check_file(d, kind, h, findings),
                       f"{kind} check", f"bc_dl_{tag}", f"bc_paste_{tag}", f"bc_check_{tag}", f"bc_err_{tag}",
                       lambda x: check_second_reply(x, kind))


def web_reading(docs: list) -> tuple:
    """(the newest 10-K, the AI's saved answer from the web for it or None)."""
    k = max(docs, key=lambda d: d.date or "", default=None)
    return k, (segs.load_reading(SEG_CACHE, k.fingerprint + web_drivers.TAG) if k is not None else None)


@st.cache_data(ttl=86400, show_spinner=False)
def _releases(company: str) -> tuple:
    hits = _sec_hits(company)
    if not hits:
        raise ValueError("The company is not on SEC's list.")           # (an error isn't kept: the next run tries again)
    return research.releases(hits[0][2], company)


def research_documents(company: str) -> list:
    """The company's last four year-end earnings releases, from SEC; none when SEC cannot be reached (the AI then finds them itself)."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):
        return []
    try:
        with st.spinner("Getting the company's earnings releases from SEC..."):
            return _releases(company)[0]
    except Exception:                                 # noqa: BLE001
        return []


@st.cache_data(show_spinner=False, max_entries=20)
def _research_file(tag: str, _h, _want: list, _docs: list, _tenks: list, before: str) -> str:
    return research.research_file(_h, _want, _docs, _tenks, before)


def check_web_reply(d) -> None:
    tag = d.fingerprint[:12]
    company, tenks = ss.get(f"web_who_{tag}") or ("", [d])
    try:
        answer = web_drivers.parse(ss.get(f"web_paste_{tag}", ""))
    except segs.ReplyError as e:
        ss[f"web_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"web_err_{tag}", None)
    answer = research.verify(answer, research_documents(company) + list(tenks))      # every quote from a filing, looked up on its page
    old = segs.load_reading(SEG_CACHE, d.fingerprint + web_drivers.TAG)
    segs.save_reading(SEG_CACHE, d.fingerprint + web_drivers.TAG, research.merge((old or {}).get("answer"), answer))
    ss[f"web_paste_{tag}"] = ""


def forget_web_reading(d, before: list) -> None:
    ss[f"web_before_{d.fingerprint[:12]}"] = before[:20]           # the next search is told what this one did not give
    forget_tenk_reading(d.fingerprint + web_drivers.TAG)


def _slots_missing(want: list) -> str:
    return "; ".join(f"{w.piece or w.segment}: {', '.join(research.WORDS[s] for s in w.missing)}" for w in want)


def web_step(h, a, docs: list) -> None:
    """The research behind the large lines: one file for the AI (the earnings releases are already in it), one box for its reply, and a
    second file that asks only for what is still missing."""
    k, saved = web_reading(docs)
    if k is None:
        return
    want, tag = research.wanted(h, a), k.fingerprint[:12]
    left, rounds, said = [], 0, []
    if saved is not None:
        rounds = int(saved["answer"].get("rounds") or 1)
        said = [str(x) for x in saved["answer"].get("not_found") or []]
        left = research.attach(saved["answer"], copy.copy(h))[1] + research.unused(h, a)
        n = research.in_use(a)
        c1, c2 = st.columns([4, 1], vertical_alignment="center")
        c1.caption(f"Research in use: {n} number{'s' if n != 1 else ''}. Hover a line for its page or link; the app checked the filings, not "
                   "the web pages." if n else "The search found nothing that fits the reported revenue, so market estimates stay.")
        c2.button("Start over", key=f"web_again_{tag}", on_click=forget_web_reading, args=(k, left + said))
        if left or said:
            with st.expander(f"Not used from the search: {len(left) + len(said)}"):
                st.markdown(md("\n".join(f"- {x}" for x in left + [f"Not found: {x}" for x in said])))
    if not want or rounds >= research.ROUNDS:
        return
    names = ", ".join(dict.fromkeys(w.segment for w in want))
    title = f"Look again for what is still missing: {names}" if rounds else f"Research this build: {names}"
    with st.expander(title, expanded=not rounds or bool(ss.get(f"web_err_{tag}"))):
        if rounds:
            st.caption(md("Still missing: " + _slots_missing(want) + "."))
        found = research_documents(h.company)
        ss[f"web_who_{tag}"] = (h.company, docs)
        before = "\n".join(f"- {x}" for x in (left + said if rounds else ss.get(f"web_before_{tag}") or [])[:30])
        text = _research_file(repr((h.company, h.years, want, [d.name for d in found], [d.fingerprint for d in docs], before)), h, want, found,
                              sorted(docs, key=lambda d: d.date or "", reverse=True), before)
        ai_message(research.MESSAGE)
        if found:
            st.caption(f"The file already holds pages of {len(found)} earnings releases from SEC. The search can take your AI 5 to 10 minutes.")
        _reading_paste(k, f"**{esc(names)}: what makes the volume and the price**", text, "research", f"web_dl_{tag}_{rounds}", f"web_paste_{tag}",
                       f"web_check_{tag}", f"web_err_{tag}", check_web_reply)


def ltm_columns(h, tenks: list, guides: list, rsimple: bool, csimple: bool = False):
    """The builds' LTM column, or None."""
    k, q = ltm_documents(tenks, guides)
    if not ltm_wanted(q) or not h.whole and not any(x.sources.get(h.years[-1], ("",))[0] == k.name for x in h.lines):
        return None
    saved = ltm_reading(q)
    if saved is None:
        return None
    got = ltm_engine.columns(h, segs.check_reading(saved["answer"], q), q.date, ltm_engine.months_between(k.date, q.date),
                             rsimple, csimple, quarter_depreciation(k, q, h) if h.whole else None)
    if got is None:
        note("The 10-Q's reading does not have every line of this build, so there is no LTM here. Press Read LTM again next to Last "
             "twelve months in the first tab.", small=True)
    return got


@st.cache_data(show_spinner=False, ttl=86400, max_entries=20)
def _quarter_depreciation(cik, year_end: str, quarter_end: str) -> dict:
    return whole_company.quarter_depreciation(cik, year_end, quarter_end)


def quarter_depreciation(k, q, h) -> dict:
    """{year: D&A} of the 10-Q's months, this year and last, in h's units; {} when SEC can't be reached."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):
        return {}
    try:
        who = filings_company([k])
        got = _quarter_depreciation(who[2], k.date, q.date) if who else {}
    except Exception:                                    # noqa: BLE001  (no data)
        return {}
    unit = ltm_engine._dollars(h.units)
    return {y: v / unit for y, v in got.items()}


def history_table(h) -> None:
    """The 10-K numbers by segment, five years, each number with its page and quote on hover."""
    head = "<th>Segment</th><th class='left'>Line</th>" + "".join(f"<th>{y}</th>" for y in h.years)
    rows = []
    for ln in h.lines:
        cells = []
        for y in h.years:
            if y not in ln.values:
                cells.append("<td></td>")
                continue
            v = ln.values[y]
            txt = f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"
            doc, page, quote = ln.sources[y]
            where = f"{doc}, p.{page}: " + '"' + quote + '"'
            cells.append(f"<td>{tip(esc(txt), where, right=True)}</td>")
        rows.append(f"<tr><td class='lab'>{esc(ln.segment)}</td><td class='left'>{esc(ln.item)}"
                    f"<span class='small'> ({esc(ln.unit)})</span></td>{''.join(cells)}</tr>")
    st.markdown(f"<table class='ct'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                unsafe_allow_html=True)


def tenk_readings(ups: list, sample: bool) -> tuple:
    """(readings, pending, docs): the checked readings of the 10-Ks read so far, and those still to read."""
    readings, pending, docs = [], [], []
    if ups:
        with st.spinner("Reading the 10-Ks..."):
            docs = [read_any(u) for u in ups]
        for d in docs:
            saved = segs.load_reading(SEG_CACHE, d.fingerprint)
            if saved and saved.get("prompt_version") == segs.PROMPT_VERSION:
                readings.append(segs.check_reading(saved["answer"], d))
                if segs.thin(saved, d):              # read before the page with sales by product was included
                    pending.append(d)
            else:
                pending.append(d)
    elif sample:
        readings = [segs.check_reading(a, d) for d, a in sample_tenks()]
    return readings, pending, docs


def read_any(u):
    """An uploaded PDF, read (and saved); a pasted text is already a document."""
    return read_tenk(u.getvalue(), u.name) if hasattr(u, "getvalue") else u


PASTE_TYPES = {"earnings": "Earnings call transcript", "presentation": "Investor presentation", "10q": "10-Q",
               "other": "Other"}


def add_pasted(prefix: str) -> None:
    text, kind = (ss.get(f"{prefix}_ptext") or "").strip(), ss.get(f"{prefix}_ptype", "earnings")
    if len(text) < 200:
        ss[f"{prefix}_perr"] = "Paste the document's whole text first (this is too short to be a transcript)."
        return
    have = ss.setdefault(f"{prefix}_pasted", [])
    name = (ss.get(f"{prefix}_pname") or "").strip() or f"{PASTE_TYPES[kind]} (pasted)"
    if any(d.name == name for d in have):
        name = f"{name} {len(have) + 1}"
    doc = docs_engine.from_text(text, name, kind)
    if any(d.fingerprint == doc.fingerprint for d in have):
        ss[f"{prefix}_perr"] = "This text is already added."
        return
    have.append(doc)
    ss.pop(f"{prefix}_perr", None)
    ss[f"{prefix}_ptext"], ss[f"{prefix}_pname"] = "", ""


def remove_pasted(prefix: str, i: int) -> None:
    have = ss.get(f"{prefix}_pasted") or []
    if 0 <= i < len(have):
        have.pop(i)


PASTE_UPLOADS = {"gd": "gd_upload", "pf": "pf_guides", "slide_gd": "slide_gd_upload"}   # each paste box's upload box


def saved_pasted() -> list:
    """The picked company's saved pasted texts, as documents."""
    docs = [docs_engine.from_json(f.data.decode("utf-8", "replace")) for f in saved(saved_docs.PASTED_KIND)]
    return [d for d in docs if d is not None]


def pasted_docs(prefix: str) -> list:
    """The texts pasted in this box, then the picked company's saved ones. As with the upload boxes, your own come
    first: a file uploaded here replaces all the saved ones, a pasted text the saved ones of its type."""
    have = list(ss.get(f"{prefix}_pasted") or [])
    if ss.get(PASTE_UPLOADS[prefix]):
        return have
    own = {d.doc_type for d in have}
    return have + [d for d in saved_pasted() if d.doc_type not in own]


def paste_box(prefix: str, where) -> list:
    """'Paste the text instead': for a transcript or presentation that cannot be downloaded as a PDF."""
    have = ss.setdefault(f"{prefix}_pasted", [])
    shown = where.checkbox("Or paste the text instead (no PDF needed)", key=f"{prefix}_pshow")
    every = pasted_docs(prefix)
    if every[len(have):]:
        where.caption(md("Using the saved pasted text: " + ", ".join(d.name for d in every[len(have):]) + "."))
    if not shown and not have:
        return every
    with where.container(border=True):
        st.selectbox("What is it?", list(PASTE_TYPES), format_func=PASTE_TYPES.get, key=f"{prefix}_ptype")
        st.text_input("Name (optional)", key=f"{prefix}_pname", placeholder="e.g. XPO Q3 2026 earnings call")
        st.text_area("Paste the text here, then press Ctrl + Enter", key=f"{prefix}_ptext", height=140)
        st.button("Add the pasted text", key=f"{prefix}_padd", on_click=add_pasted, args=(prefix,))
        if ss.get(f"{prefix}_perr"):
            st.error(ss[f"{prefix}_perr"])
        for i, d in enumerate(have):
            c1, c2 = st.columns([3, 1], vertical_alignment="center")
            c1.markdown(md(f"✓ **{d.name}** ({PASTE_TYPES.get(d.doc_type, d.doc_type)}, {d.page_count} parts)"))
            c2.button("Remove", key=f"{prefix}_prm_{d.fingerprint[:10]}", on_click=remove_pasted, args=(prefix, i))
    return every


# ----------------------------------------------------------------------------------------------- SEC EDGAR


EDGAR_PREFIXES = ("mr", "slide", "pf")     # the SEC boxes for the core filings: they all share one pull


def edgar_state(prefix: str) -> dict:
    """The core filings pulled from SEC (10-Ks, latest 10-Q, earnings release, 8-Ks). One pull serves the whole app:
    every box shows it and every tab that reads the company's filings uses it."""
    core = ss.setdefault("sec_core", {})
    ss[f"{prefix}_edgar"] = core
    return core


def _set_core(got: dict) -> None:
    ss["sec_core"] = got
    for p in EDGAR_PREFIXES:
        ss[f"{p}_edgar"] = got


def sec_remember(pick) -> None:
    """The company picked in any SEC box: every other SEC box and company search starts with it."""
    if pick:
        ss["sec_ticker"] = pick[0] or pick[1]


def sec_hint(key: str, hint: str = "") -> None:
    """Fill an empty company box with the company already picked elsewhere in the app (or the hint given)."""
    if not (ss.get(key) or "").strip() and (ss.get("sec_ticker") or hint):
        ss[key] = ss.get("sec_ticker") or hint


def core_file():
    """The core filings pulled from SEC as one small file for the saved company, or None when nothing is pulled."""
    got = ss.get("sec_core") or {}
    if not got.get("cik") or not got.get("tenks"):
        return None
    docs = {k: [docs_engine.to_json(d) for d in got.get(k) or []] for k in ("tenks", "guides", "eightks")}
    rec = {"version": 1, **{k: got.get(k, "") for k in ("cik", "ticker", "name", "since")}, **docs,
           "guide_notes": got.get("guide_notes") or [], "missing": got.get("missing") or [],
           "eight_list": [dataclasses.asdict(f) for f in got.get("eight_list") or []]}
    return gzip.compress(json.dumps(rec).encode("utf-8"), mtime=0)


def read_core_file(data: bytes) -> dict:
    """What core_file wrote; {} when it can't be read. "stale" is set when a document is from another version of the
    app (its text is then read from SEC again)."""
    try:
        rec = json.loads(gzip.decompress(data).decode("utf-8"))
        out = {k: rec.get(k, "") for k in ("cik", "ticker", "name", "since")}
        for k in ("tenks", "guides", "eightks"):
            docs = [docs_engine.from_json(t) for t in rec.get(k) or []]
            out[k] = [d for d in docs if d is not None]
            out["stale"] = out.get("stale", False) or len(out[k]) < len(docs)
        out["guide_notes"] = rec.get("guide_notes") or []
        out["missing"] = [tuple(x) for x in rec.get("missing") or []]
        out["eight_list"] = [sec_filings.Filing(**f) for f in rec.get("eight_list") or []]
        return out if out["cik"] else {}
    except (OSError, EOFError, ValueError, TypeError, AttributeError, KeyError):
        return {}


def restore_core(company) -> None:
    """Once per pick of a saved company: the 10-Ks, 10-Q and earnings release saved with it come back without pulling
    them again. Your own pull for the same company is kept; leaving the company takes its filings away."""
    if ss.get("core_for") == company:
        return
    ss["core_for"] = company
    mine = ss.get("sec_core") or {}
    files = [f for f in saved(saved_docs.SEC_KIND) if f.name == saved_docs.CORE_FILE] if company else []
    got = read_core_file(files[0].data) if files else {}
    if not got:
        if mine.get("from_saved"):
            _set_core({})
        return
    if mine.get("cik") == got["cik"] and not mine.get("from_saved"):
        return
    pick = (got["ticker"], got["name"], got["cik"])
    if got.pop("stale", False):
        with st.spinner("Reading the saved company's filings from SEC again..."):
            edgar_pull("mr", pick)
            got = ss["sec_core"]
    got["from_saved"] = company
    _set_core(got)
    sec_remember(pick)


def edgar_pull(prefix: str, pick: tuple) -> None:
    """The core filings of the company picked, read from SEC EDGAR into the app."""
    ticker, name, cik = pick
    since = sec_filings.years_back(5)
    try:
        fs = sec_filings.filings(cik, since=since)
    except sec_filings.SecError as e:
        _set_core({"error": f"{e} You can also upload the documents below."})
        return
    filed, docs, unread = sec_filings.core(fs), [], []
    for f in filed:                                          # one that can't be read never loses the others
        try:
            docs.append(sec_filings.fetch_document(cik, f, ticker or name))
        except (sec_filings.SecError, docs_engine.DocumentError) as e:
            unread.append(str(e))
    if not docs:
        _set_core({"error": " ".join(dict.fromkeys(unread)) + " Upload the documents below." if unread else
                   f"SEC lists no 10-K for {name} in the last five years. Upload its 10-Ks below."})
        return
    sec_remember(pick)
    try:            # the latest earnings release and investor presentation (8-K exhibits 99.x) join the 10-Q
        extra, notes = sec_filings.guidance_documents(cik, fs, ticker or name)
    except (sec_filings.SecError, docs_engine.DocumentError, ValueError) as e:
        extra, notes = [], [f"The earnings release could not be pulled ({e})."]
    notes = [n for n in notes if not n.startswith("SEC lists no results 8-K")]          # said by what is missing
    old = sec_filings.older_names(filed)
    if old:
        notes.insert(0, f"Its older 10-Ks were filed as {' and '.join(old)}, the same company.")
    deck = any(d.doc_type == "presentation" for d in extra)
    _set_core({"cik": int(cik), "ticker": ticker, "name": name, "since": since,
                             "tenks": [d for d in docs if d.doc_type == "10k"],
                             "guides": [d for d in docs if d.doc_type == "10q"] + extra, "eightks": [],
                             "missing": sec_filings.missing(ticker or name, filed, docs + extra),
                             "guide_notes": notes + [("" if deck else "No investor presentation was found on SEC. ") +
                                                     "Earnings call transcripts are not filed with SEC. Upload or paste them."],
                             "eight_list": [f for f in fs if f.form.startswith("8-K")]})


# where each SEC box's missing documents are uploaded: {kind: the upload box's key}
MISSING_UPLOADS = {"mr": {"10k": "seg_upload", "guide": "gd_upload"}, "slide": {"10k": "slide_seg_upload", "guide": "slide_gd_upload"},
                   "pf": {"guide": "pf_guides"}}


def sec_missing(prefix: str, got: dict) -> list:
    """What SEC did not have, to upload in the boxes below; said until something is uploaded there."""
    boxes = MISSING_UPLOADS.get(prefix, {})
    return [text for kind, text in got.get("missing") or [] if kind in boxes and not ss.get(boxes[kind])]


def edgar_box(prefix: str, where, look_back: bool = True, title: str = "Pull them from SEC EDGAR") -> dict:
    """Pull from SEC EDGAR, and the five-year look back (look_back). Returns what was pulled: {"tenks", "guides" (the
    10-Q), "eightks", "lookback"}."""
    got = edgar_state(prefix)
    with where.container(border=True):
        st.markdown(f"**{title}** (no download needed)")
        sec_hint(f"{prefix}_edgar_q")
        q = st.text_input("Ticker or company name", key=f"{prefix}_edgar_q", placeholder="e.g. XPO")
        if q.strip():
            rows = sec_company_list()
            hits = sec_find(q, rows)
            if not hits:
                st.caption(sec_miss(rows))
            else:
                pick = st.selectbox("Company", hits, format_func=lambda r: f"{r[0]}: {r[1]}",
                                    key=f"{prefix}_edgar_pick")
                if st.button("Pull the 10-Ks, the latest 10-Q and earnings release", key=f"{prefix}_edgar_go"):
                    with st.spinner("Reading the filings from SEC EDGAR: about 20 seconds the first time..."):
                        edgar_pull(prefix, pick)
                    if edgar_state(prefix).get("cik"):
                        st.rerun()                    # the company's saved AI replies are put back at the start of a run
                    got = edgar_state(prefix)
        if got.get("error"):
            st.error(got["error"])
        if got.get("cik"):
            st.caption(md((f"Loaded with the saved company {got['from_saved']}" if got.get("from_saved") else
                           f"Pulled for {got.get('ticker') or got.get('name')}")
                          + (" To get newer filings, pull them again and press Save." if got.get("from_saved") else "")))
        for d in got.get("tenks", []) + got.get("guides", []) + got.get("eightks", []):
            st.markdown(md(f"✓ **{d.name}** ({d.page_count} pages)"))
        for n in sec_missing(prefix, got):
            st.warning(md(n))
        for n in got.get("guide_notes", []):
            st.caption(md(n))
        if got.get("cik") and look_back:
            lookback_box(prefix, got)
    return got


def lookback_box(prefix: str, got: dict) -> None:
    """The five-year look back: the AI lists deals, refinancings, rating changes and plans with a source each, and
    picks the 8-Ks that hold the evidence; the app pulls them from SEC EDGAR."""
    eight = got.get("eight_list") or []
    with st.expander("Five-year look back: deals, refinancings, rating changes and plans", expanded=False):
        st.markdown("Paste the message below to AI (Claude preferred), with web search on.")
        st.code(lookback.build_prompt(got["name"], got["ticker"], got["since"], eight), language=None,
                wrap_lines=True, height=160)
        reply = st.text_area("Paste the AI's reply here, then press Ctrl + Enter", key=f"{prefix}_lb_reply_{got['cik']}",
                             height=100)
        lb = None
        if (reply or "").strip():
            try:
                lb = lookback.read_reply(reply, eight, got["since"])
            except lookback.ReplyError as e:
                st.error(str(e))
        got["lookback"] = lb
        if lb is not None:
            if lb.events:
                st.dataframe(pd.DataFrame([{"Date": e.date, "What": e.what, "Kind": e.kind, "Source": e.source,
                                            "Check": e.problem or "ok"} for e in lb.events]),
                             hide_index=True, width="stretch")
            for p_ in lb.problems:
                st.caption(p_)
        by_acc = {f.accession: f for f in eight}
        default = [a for a, _ in lb.picks] if lb and lb.picks else \
            [f.accession for f in sec_filings.credit_8ks(eight)[:6]]
        chosen = st.multiselect("The 8-Ks to pull", list(by_acc), default=[a for a in default if a in by_acc],
                                format_func=lambda a: by_acc[a].label(), max_selections=lookback.MAX_PICKS,
                                key=f"{prefix}_lb_pick_{zlib.crc32((reply or '').encode())}")
        if chosen and st.button(f"Pull the {len(chosen)} 8-K{'s' if len(chosen) != 1 else ''}",
                                key=f"{prefix}_lb_go"):
            out = []
            with st.spinner("Reading the 8-Ks from SEC EDGAR..."):
                for a in chosen:
                    try:
                        out.append(sec_filings.fetch_document(got["cik"], by_acc[a], got["ticker"] or got["name"]))
                    except (sec_filings.SecError, docs_engine.DocumentError) as e:
                        st.error(f"{by_acc[a].label()}: {e}")
            got["eightks"] = out
            st.rerun()


# ---------------------------------------------------------------- the bond function's documents from SEC
SEC_DEBT_HELP = "Every indenture and credit agreement still in force, from the latest 10-K and the 10-Qs since."


def sec_debt_state() -> dict:
    return ss.setdefault("bd_sec", {})


def sec_debt_find(pick: tuple) -> None:
    """The latest 10-K's (and later 10-Qs') debt exhibits and the latest 10-Q of the company picked."""
    ticker, name, cik = pick
    try:
        found = sec_filings.debt_documents(cik)
    except (sec_filings.SecError, ValueError) as e:
        ss["bd_sec"] = {"error": f"{e} You can also upload the documents below."}
        return
    if found.tenk is None:
        ss["bd_sec"] = {"error": f"SEC lists no 10-K for {name}, so its agreements can't be listed. Upload them below."}
        return
    ss["bd_sec"] = {"cik": int(cik), "ticker": ticker, "name": name, "list": found, "docs": [], "refs": []}
    sec_remember(pick)


def _tick_key(ex) -> str:
    return f"bd_sec_tick_{zlib.crc32(f'{ex.source}|{ex.number}|{ex.acc}|{ex.file}'.encode())}"


def sec_debt_pull(refs: list, got: dict) -> None:
    """Read each referenced filing or exhibit (saved on disk after the first time) into a document."""
    docs, notes, kept = [], [], []
    who = got.get("ticker") or got.get("name") or ""
    for ref in refs:
        try:
            docs.append(sec_filings.fetch_ref(ref, who))
            kept.append(ref)
        except (sec_filings.SecError, docs_engine.DocumentError, ValueError) as e:
            notes.append(f"Ex. {ref.get('number', ref.get('form', '?'))}: {e} Upload it below.")
    got.update(docs=docs, refs=kept, notes=notes)


def restore_saved_sec(got: dict) -> dict:
    """A saved company keeps which SEC documents were pulled (not the files): picking it pulls them again (from the
    copies on disk when there) and its readings come back with it. Picking another company drops them."""
    c = ss.get("saved_company")
    c = None if not c or c == NONE_SAVED else c
    if got.get("from_saved") and got["from_saved"] != c:
        got = ss["bd_sec"] = {}
    if not c or got.get("from_saved") == c or got.get("docs"):
        return got
    files = [f for f in saved(saved_docs.SEC_KIND) if f.name == saved_docs.SEC_FILE]
    rec = sec_filings.read_record(files[0].data) if files else {}
    if not rec:
        return got
    got = ss["bd_sec"] = {"cik": rec.get("cik"), "ticker": rec.get("ticker", ""), "name": rec.get("name", ""),
                          "from_saved": c}
    with st.spinner("Pulling the saved company's documents from SEC (from the copies on disk when there)..."):
        sec_debt_pull(rec["documents"], got)
    return got


def sec_debt_box() -> None:
    """Bond function, sidebar 2: the indentures, credit agreements and latest 10-Q straight from SEC EDGAR."""
    got = restore_saved_sec(sec_debt_state())
    with st.container(border=True):
        st.markdown("**Get them from SEC** (no download needed)")
        sec_hint("bd_sec_q", ss.get("bond_company_hint", ""))
        q = st.text_input("Ticker or company name", key="bd_sec_q", placeholder="e.g. XPO")
        if q.strip():
            rows = sec_company_list()
            hits = sec_find(q, rows)
            if not hits:
                st.caption(sec_miss(rows))
            else:
                pick = st.selectbox("Company", hits, format_func=lambda r: f"{r[0]}: {r[1]}", key="bd_sec_pick")
                if st.button("Find the indentures and credit agreements", key="bd_sec_find"):
                    with st.spinner("Reading the 10-K's exhibit index from SEC EDGAR..."):
                        sec_debt_find(pick)
                    got = sec_debt_state()
        if got.get("error"):
            st.error(got["error"])
        found = got.get("list")
        if found:
            refs = []
            if found.tenq is not None and st.checkbox(f"Latest 10-Q: {found.tenq.label()}", value=True,
                                                      key=f"bd_sec_tick_q_{found.tenq.acc}"):
                refs.append(sec_filings.ref_filing(found.tenq, got["cik"]))
            debt = [e for e in found.exhibits if e.debt]
            other = [e for e in found.exhibits if not e.debt]
            lost = [what for what, there in (("indenture", any(e.kind == "indenture" and e.linked for e in found.exhibits)),
                                             ("credit agreement", any(e.kind == "credit" and e.linked for e in found.exhibits)),
                                             ("10-Q", found.tenq is not None)) if not there]
            if lost and not ss.get("doc_uploads"):
                st.warning(f"No {' or '.join(lost)} was found on SEC. If the company has one, upload it below.")
            show_other = bool(other) and st.toggle(f"Also list the other {len(other)} exhibits 4.x and 10.x",
                                                   key="bd_sec_other")
            listed = debt + (other if show_other else [])
            with st.expander(f"The {len(listed)} agreements", expanded=show_other) if len(listed) > 5 else st.container():
                for e in listed:
                    where = "" if e.source.startswith("10-K") else f" [{e.source}]"
                    label = e.label() + where + ("" if e.linked else " (no link: upload it below)")
                    if st.checkbox(md(label), value=e.debt and e.linked, key=_tick_key(e), disabled=not e.linked,
                                   help=e.description):
                        refs.append(sec_filings.ref_exhibit(e))
            if st.button(f"Pull the {len(refs)} ticked document{'s' if len(refs) != 1 else ''}", key="bd_sec_go",
                         disabled=not refs, type="primary"):
                with st.spinner("Reading the documents from SEC EDGAR (big agreements take a few seconds each "
                                "the first time)..."):
                    sec_debt_pull(refs, got)
                got.pop("from_saved", None)
                got.pop("followed", None)
                st.rerun()                            # the company's saved AI replies are put back at the start of a run
        docs = got.get("docs", [])
        with st.expander(f"✓ {len(docs)} documents pulled") if len(docs) > 3 else st.container():
            for d in docs:
                unit = "parts" if sec_filings.PARTS_NOTE in d.name else "pages"
                st.markdown(md(f"✓ **{d.name}** ({d.type_label}, {d.page_count} {unit})"))
        if got.get("from_saved") and got.get("docs"):
            st.caption(md(f"Pulled again for the saved company {got['from_saved']}."))
        for n in got.get("notes", []):
            st.warning(md(n))


def saved_sec_summary() -> str:
    """What the picked saved company pulled from SEC, in a few words."""
    files = [f for f in saved(saved_docs.SEC_KIND) if f.name == saved_docs.SEC_FILE]
    rec = sec_filings.read_record(files[0].data) if files else {}
    n = len(rec.get("documents", []))
    core = [f for f in saved(saved_docs.SEC_KIND) if f.name == saved_docs.CORE_FILE]
    parts = ["10-Ks, latest 10-Q and earnings release"] if core else []
    if rec:
        parts.append(f"{n} debt document{'s' if n != 1 else ''} of "
                     f"{rec.get('ticker') or rec.get('name') or 'the company'}")
    return "; ".join(parts) or "none"


def sec_debt_documents() -> list:
    """The documents pulled from SEC in the bond function's sidebar (they join the uploaded ones)."""
    return list(sec_debt_state().get("docs") or [])


def with_outlook(guides: list, tenks: list, sample: bool = False) -> list:
    """The newest 10-K joins the guidance documents, so the forward-looking checks also read management's outlook in
    its MD&A (only the MD&A pages are read; earnings calls stay where they are)."""
    if not tenks or (sample and not guides):
        return guides
    docs = [read_any(u) for u in tenks]
    newest = max(docs, key=lambda d: d.date or "")
    if any(getattr(g, "fingerprint", None) == newest.fingerprint for g in guides):
        return guides
    return list(guides) + [newest]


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


def show_tenk_section(data: bytes, name: str, ups: list, sample: bool):
    """The comparison with the 10-Ks. Returns (history, comparison, readings) for the later sections, or None."""
    if data is not None:
        st.subheader("Against the 10-Ks")
    readings, pending, docs = tenk_readings(ups, sample)
    if not ups and not sample:
        got = sec_numbers(data) if data is not None else None
        if got is None:
            st.info("This compares your model with the company's 10-Ks." if data is not None else
                    "The recommendations come from the company's 10-Ks.")
            sec_pull_here("tenk_cmp")
            return None
        who, st_ = got
        st.caption(md(f"Compared with **{who}**'s statements as SEC publishes them."))
        return _tenk_results(data, name, ("SEC", who, tuple(st_.years), len(st_.lines)), sec_history.history(st_, who), st_)
    again = []
    for rd in readings:
        bad = rd.unverified
        n_st = sum(it.kind in segs.STATEMENT_KINDS for it in rd.items)
        what = f"{len(rd.items) - n_st} segment lines and {n_st} income statement and balance sheet lines read"
        line = (f"{rd.document}: {what}, every number found in its quote and every quote on its page." if not bad
                else f"{rd.document}: {what}; {len(bad)} left out because their quote or number could not be found "
                     "in the 10-K.")
        if not bad and not ups:
            continue                          # all checked: nothing to say
        if bad:
            note(line, small=True)
        why = reading_gaps.tenk(rd) if ups else ""
        if why:
            fp = next(d.fingerprint for d in docs if d.name == rd.document)
            again.append((rd.document, why, f"seg_again_{fp[:12]}", forget_tenk_reading, (fp,)))
    read_again_list(again)
    if pending and readings:
        note("This uses only the 10-Ks read so far.", small=True)
    h = segs.combine(readings) if readings else None
    if h is None or not _has_statements(readings):       # not read yet, or nothing usable: SEC's own numbers meanwhile
        got = published_statements(docs, readings)
        if got is None and not (h is not None and h.lines):
            st.info(("The comparison appears" if data is not None else "The numbers appear") +
                    " here once a 10-K is read in the first tab.")
            sec_pull_here("tenk_cmp")
            return None
        if got is not None:
            who, st_ = got
            note(("Until the 10-Ks are read, this" if h is None else
                  "No income statement or balance sheet line could be used from the AI's reply, so this")
                 + (f" compares your model with {who[1]}'s" if data is not None else f" uses {who[1]}'s")
                 + " income statement and balance sheet as SEC publishes them.")
            if h is not None and h.unverified:
                with st.expander(f"Left out: {len(h.unverified)} lines whose quote or number was not found"):
                    st.markdown(md("\n".join(f"- {x}" for x in h.unverified)))
            return _tenk_results(data, name, ("SEC", who[1], tuple(st_.years), len(st_.lines)),
                                 sec_history.history(st_, who[1]), st_)
    if h.unverified:
        with st.expander(f"Left out: {len(h.unverified)} lines whose quote or number was not found"):
            st.markdown(md("\n".join(f"- {x}" for x in h.unverified)))
    return _tenk_results(data, name, tuple(sorted((rd.document, len(rd.items)) for rd in readings)), h, readings)


@st.cache_data(show_spinner="Reading the company's statements from SEC...", ttl=86400, max_entries=20)
def _sec_statements(cik):
    return sec_history.read(cik)


@st.cache_data(show_spinner=False, max_entries=20)
def _company_in(data: bytes):
    return sec_history.company_of(data, sec_company_list())


def sec_numbers(data: bytes):
    """(company, its statements as SEC publishes them) for the company a model is for, or None."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):        # the tests: nothing from SEC
        return None
    try:
        who = _company_in(data)
        got = _sec_statements(who[2]) if who else None
    except Exception:                                    # noqa: BLE001  (SEC can't be reached, or an odd file)
        return None
    return (who[1], got) if got is not None else None


_REGISTRANT = re.compile(r"([^\n]{2,90})\n?\s*\(exact name of (?:the )?registrant", re.I)


def filings_company(docs: list, readings: list = ()):
    """(ticker, name, cik) of the company these filings are from, or None: the one pulled from SEC, else the name on the
    10-K's cover or in the AI's reply, when SEC's list has exactly one such company."""
    core = ss.get("sec_core") or {}
    if core.get("cik") and (not docs or {d.fingerprint for d in docs} & {d.fingerprint for d in core.get("tenks") or []}):
        return core.get("ticker", ""), core.get("name", ""), core["cik"]
    names = []
    for d in docs:
        m = _REGISTRANT.search("\n".join(p.text for p in d.pages[:3]))
        names += [m.group(1).strip(" _|")] if m else []
    names += [r.company for r in readings if r.company]
    for n in dict.fromkeys(names):
        hit = sec_facts.match("", n, sec_company_list())
        if hit:
            return hit
    return None


def published_statements(docs: list = (), readings: list = ()):
    """((ticker, name, cik), the income statement and balance sheet SEC publishes) for the company the 10-Ks are from,
    else the one the model is for, or None."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):        # the tests: nothing from SEC
        return None
    try:
        who = filings_company(list(docs), readings)
        if who is None and ss.get("mr_model_data") is not None:
            who = _company_in(ss["mr_model_data"])
        got = _sec_statements(who[2]) if who else None
    except Exception:                                    # noqa: BLE001  (SEC can't be reached, or an odd file)
        return None
    return (who, got) if got is not None else None


def keep_statements(tenks: list, sample: bool) -> None:
    """The statement lines of the 10-Ks read so far, for the Full Model Export: it combines the lines the way the Model
    Check and Consolidations tab recommends from them."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):
        return
    readings, _, docs = tenk_readings(tenks, sample)
    sig = tuple(sorted((rd.document, len(rd.items)) for rd in readings))
    if (ss.get("mr_statements") or (None, None, None))[2] == sig:
        return
    who = None
    if readings and _both_statements(readings):
        try:
            who = filings_company(docs, readings)
        except Exception:                                # noqa: BLE001  (SEC can't be reached: the export uses its own reading)
            who = None
    ss["mr_statements"] = (who[2], stmts.collect(readings), sig) if who else None


def _both_statements(readings) -> bool:
    """The readings have the income statement and the balance sheet (an AI's file made before 2026-12-27 left out an income
    statement that goes on to comprehensive income)."""
    if isinstance(readings, stmts.Statements):
        return bool(readings.of(stmts.IS) and readings.of(stmts.BS))
    return all(sum(it.kind == kind and it.checked for rd in readings for it in rd.items) >= 3 for kind in (stmts.IS, stmts.BS))


def _has_statements(readings) -> bool:
    return isinstance(readings, stmts.Statements) or any(
        it.kind in segs.STATEMENT_KINDS and it.checked for rd in readings for it in rd.items)


@st.cache_data(show_spinner=False, ttl=86400, max_entries=20)
def _hidden_depreciation(cik, units: str, shown: tuple, _statements):
    """units, shown: the statements' own (their D&A lines' last amounts), so a reading in millions is never given SEC's dollars."""
    try:
        return whole_company.embedded_depreciation(cik, _statements)
    except Exception:                                    # noqa: BLE001  (no data: the costs keep their D&A)
        return {}


@st.cache_data(show_spinner=False, max_entries=10)
def _model_statements(data: bytes):
    try:
        return whole_company.from_model(data)
    except Exception:                                    # noqa: BLE001  (a file the reader can't take)
        return None


def _hidden_in(cik, st_) -> dict:
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):
        return {}
    shown = tuple((x.item, x.values.get(max(x.values))) for x in st_.of(stmts.IS) if x.role == "d_and_a" and x.values)
    return _hidden_depreciation(cik, st_.units, shown, st_)


def whole_history(docs: list, readings: list, one_line: bool = False):
    """(history of the company as one segment, where its numbers are from), or None. The 10-Ks' own statement lines
    first, then the statements SEC publishes, then the model's past years."""
    said = next((r.company for r in readings if r.company), "")
    if _has_statements(readings):
        mine = stmts.collect(readings)
        try:
            who = None if os.environ.get("CREDIT_OFFLINE_RESEARCH") else filings_company(list(docs), readings)
        except Exception:                                # noqa: BLE001  (SEC can't be reached: the costs keep their D&A)
            who = None
        h = whole_company.history(mine, said, _hidden_in(who[2], mine) if who else None, one_line)
        if h is not None and any(x.kind == "cost" for x in h.lines):
            return h, "the income statement lines read from your 10-Ks"
    got = published_statements(docs, readings)
    if got is not None:
        who, st_ = got
        h = whole_company.history(st_, who[1], _hidden_in(who[2], st_), one_line)
        if h is not None:
            return h, f"{who[1]}'s income statement as SEC publishes it"
    if ss.get("mr_model_data") is not None:
        h = whole_company.history(_model_statements(ss["mr_model_data"]), said or "Company", one_line=one_line)
        if h is not None:
            return h, "your model's own past years"
    return None


READ_AGAIN = "Important information is missing: read a document again"


def read_again_list(rows: list) -> None:
    """One closed dropdown for the documents whose reading lost enough to make the model less accurate (engine/reading_gaps.py).
    rows: [(name, what is missing, button key, what the button does, its arguments)]."""
    if not rows:
        return
    with st.expander(READ_AGAIN):
        for name, why, key, do, args in rows:
            c1, c2 = st.columns([4, 1], vertical_alignment="center")
            c1.caption(md(f"{name}: {why}."))
            c2.button("Read again", key=key, on_click=do, args=args, help="Forgets the AI's saved reply, so you can paste a new one.")


def _tenk_results(data: bytes, name: str, key: tuple, h, readings):
    """The comparison itself. readings: the 10-Ks read, or the Statements from SEC. No model: nothing to compare."""
    if data is None:
        return h, None, readings
    with st.spinner("Comparing the model with the 10-Ks..."):
        res = compare_model(data, name, key, h)
    for p in res.problems:
        st.warning(md(p))
    # only what needs a change or a decision: errors (actual years that differ) and questions (10-K lines the
    # model does not use). Matches, rows that add up correctly and rounding are counted, not listed.
    def fine(f) -> bool:
        return f.fix.startswith(("Nothing to change", "Small, and only rounding"))

    keep = [(g, d, [f for f in fs if not fine(f)]) for g, d, fs in res.by_group()]
    keep = [(g, d, fs) for g, d, fs in keep if fs]
    ok = [f for f in res.findings if fine(f)]
    n_match = sum(f.group == mcompare.MATCHES[0] for f in res.findings)
    n_built = sum(f.group == mcompare.BUILT[0] for f in res.findings)
    n_round = sum(f.fix.startswith("Small, and only rounding") for f in res.findings)
    units = {u for u in res.units.values()}
    if not keep:
        st.success("Nothing to change: every actual year matches the 10-K.")
    else:
        n_err = sum(len(fs) for g, _, fs in keep if g != mcompare.MISSING[0])
        n_q = sum(len(fs) for g, _, fs in keep if g == mcompare.MISSING[0])
        note("; ".join(x for x in (f"{n_err} to fix" if n_err else "", f"{n_q} question{'s' if n_q != 1 else ''}"
                                   if n_q else "") if x) + ".")
    if ok:
        st.caption(f"Fine and not listed: {n_match} rows match the 10-K, {n_built} add up several 10-K lines "
                   f"correctly" + (f", {n_round} differ only by rounding" if n_round else "") +
                   ". Rows are matched by their numbers, not their names"
                   + (f" ({'; '.join(sorted(units))})" if units else "") + ". Hover over a ▸ or a number for the "
                   "10-K's page and quote.")
    for g, desc, fs in keep:
        title = {mcompare.DIFFERS[0]: "To fix: " + g[0].lower() + g[1:],
                 mcompare.MISSING[0]: "Questions: " + g[0].lower() + g[1:]}.get(g, g)
        with st.expander(f"{title} ({len(fs)})", expanded=False):
            st.caption(desc)
            first = "10-K line" if g == mcompare.MISSING[0] else "Row in your model"
            findings_table(fs, lambda f, d=desc: d + (" From " + f.source if f.source else ""), first,
                           "What the check found")
    if isinstance(readings, stmts.Statements):
        if name.endswith("(built by the app)"):
            st.caption("In a model the app built, two rows can differ from the 10-K on purpose: EBIT has every one-off in it "
                       "(gains on sales the 10-K shows lower down), and total equity includes the other owners' share.")
        return h, res, readings
    tenk_table(h)
    return h, res, readings


def tenk_table(h) -> None:
    title = "The 10-K numbers by segment"
    with st.expander(f"{title} ({h.years[0]}-{h.years[-1]}, {h.units})" if h.years else title):
        st.caption("Where two 10-Ks give the same year, the newer one is used.")
        history_table(h)



LEGEND = ("<span class='chip keep'>Keep as its own line</span><span class='chip into'>+ Add into the line above"
          "</span><span class='chip gone'>Leave out of the projections</span>")


@st.cache_data(show_spinner=False)
def statement_layout(data: bytes, name: str, key: tuple, _readings):
    """key: the readings used. Returns (statements, groups)."""
    st_ = _readings if isinstance(_readings, stmts.Statements) else stmts.collect(_readings)
    return st_, stmts.layout(st_, data)


def _num(v) -> str:
    return "–" if not v else (f"({abs(v):,.0f})" if v < 0 else f"{v:,.0f}")


def _model_cell(text: str) -> str:
    """'Its own row ✓ ('Financial model input' row 18, Revenue)' -> the verdict, with the row in small type."""
    m = re.match(r"(.*?) \(('[^']*' row \d+.*)\)$", text or "")
    return f"{esc(m.group(1))}<span class='small'>{esc(m.group(2))}</span>" if m else esc(text or "")


def _named(name: str, role: str) -> str:
    """A line's name, underlined with dots; hovering explains what the line is."""
    return tip(f"<span class='g'>{esc(name)}</span>", line_help.explain(name, role))


def layout_table(groups: list, years: list, model: bool = True) -> None:
    """The statement as the model should have it: kept lines in green, the lines to add into them indented below,
    lines to leave out in grey. Every 10-K number has its page and quote on hover."""
    head = ("<th>Line in the model</th>" + "".join(f"<th>{y}</th>" for y in years) +
            "<th class='left'>Why</th>" + ("<th class='left'>Your model now</th>" if model else ""))

    def now(text) -> str:
        return f"<td class='mdl'>{_model_cell(text)}</td>" if model else ""
    arrow = "<span class='arw'>▸</span>"
    rows = []

    def cells(ln):
        out = []
        for y in years:
            if y not in ln.values:
                out.append("<td class='num'></td>")
                continue
            doc, page, quote = ln.sources[y]
            out.append(f"<td class='num'>{tip(esc(_num(ln.values[y])), doc + (f', p.{page}: ' if page else ': ') + chr(34) + quote + chr(34), right=True)}</td>")
        return "".join(out)

    for g in groups:
        why = esc(g.why[0].upper() + g.why[1:]) + "."
        if g.kind == stmts.COMBINED:
            total = g.values()
            nums = "".join(f"<td class='num'>{_num(total.get(y))}</td>" for y in years)
            rows.append(f"<tr class='keep'><td>{_named(g.name, g.role)}</td>{nums}<td class='why'>{why}</td>"
                        f"{now(g.model)}</tr>")
            for ln, c in g.members:
                label = ln.item + (" (as reported)" if ln is g.members[0][0] and not g.new_name else "")
                small = "" if (ln is g.members[0][0] and not g.new_name) else esc(c.size)
                named = _named(ln.item, ln.role) + (esc(label[len(ln.item):]) if label != ln.item else "")
                rows.append(f"<tr class='into'><td>{named}{tip(arrow, 'From ' + c.source)}</td>{cells(ln)}"
                            f"<td class='why'>{small}</td>{now(g.notes.get(ln.item, ''))}</tr>")
        else:
            ln, c = g.members[0]
            cls = "keep" if g.kind == stmts.KEEP else "gone"
            rows.append(f"<tr class='{cls}'><td>{_named(ln.item, ln.role)}{tip(arrow, 'From ' + c.source)}</td>"
                        f"{cells(ln)}"
                        f"<td class='why'>{why}</td>{now(g.model)}</tr>")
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
FIRST_TAB = "Read your documents first"
MODEL_TABS = (FIRST_TAB, "Model Check and Consolidations", "Projections", PB_TAB, *BUILD_TABS, EXPORT_TAB)


TAB_DRAG = """
// A row of tabs wider than the screen: drag it with the mouse, or turn the wheel over it. A press that doesn't move opens the tab.
// Streamlit opens a tab as soon as the mouse goes down, so that press is held back until we know it is not a drag.
function dragTabs(doc) {
  const win = doc.defaultView;
  for (const [type, fn] of doc.cwDrag || []) doc.removeEventListener(type, fn, true);
  let bar = null, tab = null, x0 = 0, from = 0, moved = false, swallow = false;
  const wide = (e) => {
    const b = e.target.closest && e.target.closest('[role="tablist"]');
    return b && b.scrollWidth > b.clientWidth + 2 ? b : null;
  };
  const hold = (e) => { e.preventDefault(); e.stopImmediatePropagation(); };
  const on = {
    pointerdown(e) {
      swallow = false;
      const b = e.pointerType === 'mouse' && e.button === 0 ? wide(e) : null;
      const box = b && b.getBoundingClientRect();
      if (!b || e.clientY > box.top + b.clientTop + b.clientHeight) return;      // (its scrollbar works by itself)
      bar = b; tab = e.target.closest('[role="tab"]'); x0 = e.clientX; from = b.scrollLeft; moved = false;
      hold(e);
    },
    mousedown(e) { if (bar) hold(e); },
    pointermove(e) {
      if (!bar) return;
      if (!(e.buttons & 1)) { bar = null; return; }
      if (Math.abs(e.clientX - x0) > 5) moved = true;
      if (moved) bar.scrollLeft = from - (e.clientX - x0);
      hold(e);
    },
    pointerup(e) {
      if (!bar) return;
      const pick = moved ? null : tab;
      bar = null; swallow = true;
      hold(e);
      win.setTimeout(() => { swallow = false; }, 50);
      if (pick) { pick.click(); pick.scrollIntoView({block: 'nearest', inline: 'nearest'}); }
    },
    click(e) { if (swallow && e.isTrusted) { swallow = false; hold(e); } },
    wheel(e) {
      const b = wide(e);
      if (!b || e.ctrlKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      const was = b.scrollLeft;
      b.scrollLeft += e.deltaY;
      if (b.scrollLeft !== was) e.preventDefault();                              // at the end, the page scrolls again
    },
  };
  doc.cwDrag = Object.entries(on);
  for (const [type, fn] of doc.cwDrag) doc.addEventListener(type, fn, {capture: true, passive: false});
}
dragTabs(window.parent.document);
"""

TAB_SCRIPT = """
<script>
// Keeps the main tab bar pinned with the page's own background colour, and jumps to the top of a tab when it
// is picked while the page is scrolled down.
const doc = window.parent.document;
function setup() {
  const bar = doc.querySelector('.st-key-main_tabs [role="tablist"]');
  if (!bar) return;
  const app = doc.querySelector('.stApp');
  if (app) bar.style.backgroundColor = getComputedStyle(app).backgroundColor;
  if (bar.dataset.cwTop) return;
  bar.dataset.cwTop = '1';
  bar.addEventListener('click', (e) => {
    if (!e.target.closest('[role="tab"]')) return;
    const box = doc.querySelector('.st-key-main_tabs');
    const header = doc.querySelector('[data-testid="stHeader"]');
    const off = header ? header.getBoundingClientRect().height : 60;
    if (box && box.getBoundingClientRect().top < off) box.scrollIntoView({block: 'start'});
  });
}
// The reminder's link opens the yellow first tab. Streamlit can replace this frame on a rerun, which stops the old
// frame's handler, so each new copy takes the old handler off and puts its own on.
function readFirst() {
  if (doc.cwReadFirst) doc.removeEventListener('click', doc.cwReadFirst, true);
  doc.cwReadFirst = (e) => {
    const a = e.target.closest && e.target.closest('a[href="#read-first"]');
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    const tab = doc.querySelector('.st-key-main_tabs [role="tab"]');
    if (tab) { tab.click(); doc.querySelector('.st-key-main_tabs').scrollIntoView({block: 'start'}); }
  };
  doc.addEventListener('click', doc.cwReadFirst, true);
}
setup();
readFirst();
setInterval(setup, 1000);
""" + TAB_DRAG + """</script>
"""


def yellow_first_tab(key: str) -> None:
    """The first tab in yellow while documents wait to be read."""
    st.markdown(f"<style>.st-key-{key} [role='tab']:first-of-type {{background:#FFE08A !important; color:#000 !important; "
                "border-radius:6px 6px 0 0; padding:0 .8rem; font-weight:700}"
                f".stApp .st-key-{key} [role='tab']:first-of-type p {{font-weight:700; color:#000 !important}}</style>",
                unsafe_allow_html=True)


def read_first_label(n: int) -> str:
    return FIRST_TAB + (f" ({n})" if n else "")


def read_first_note(n: int, link: str) -> None:
    """The reminder at the top of the other tabs."""
    st.markdown(f"<div class='todo'>{n} document{'s' if n != 1 else ''} still to read in the yellow {link} tab. Until then, "
                "what they say is left out.</div>", unsafe_allow_html=True)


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
        return ("<td class='mdl'><span class='small'>"
                + ("This row has no projected years" if g.row else "Not a row of its own in your model") + "</span></td>")
    m = re.match(r"(.*?) \(('[^']*' row \d+.*)\)$", g.read.text)
    text = (f"{esc(m.group(1))}<span class='small'>{esc(m.group(2))}</span>" if m else esc(g.read.text))
    mark = ("<span class='ok'> ✓</span>" if g.fit == "best" else
            "<span class='small'>the other way: fine, the recommended one is better</span>" if g.fit == "other" and
            g.ways.recommended == "accurate" else
            "<span class='small'>the more detailed way: fine</span>" if g.fit == "other" else "")
    return f"<td class='mdl'>{text}{mark}</td>"


def howto_table(groups: list, model: bool = True) -> None:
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
        rows.append(f"<tr><td class='lab'>{_named(g.name, g.role)}</td>{simple}{accurate}{_your_model(g) if model else ''}</tr>")
    st.markdown("<table class='ct howto'><thead><tr><th>Line in the model</th><th>Simple</th>"
                f"<th>More accurate</th>{'<th>Your model now</th>' if model else ''}</tr></thead>"
                f"<tbody>{''.join(rows)}</tbody></table>", unsafe_allow_html=True)


def show_statement_section(data: bytes, name: str, got, part: str = "layout") -> None:
    """part "layout": which lines to keep separate or combine (Model Check and Consolidations tab); "howto": how to
    project each line (Projections tab)."""
    howto = part == "howto"
    st.subheader("How to project each line" if howto else
                 "Income statement and balance sheet: keep separate or combine")
    if got is None or not _both_statements(got[2]):      # read without one of them: the ones SEC publishes
        pub = published_statements((), got[2] if got and not isinstance(got[2], stmts.Statements) else ())
        got = (None, None, pub[1]) if pub else got if got and _has_statements(got[2]) else None
        if pub:
            st.caption(md(f"From {pub[0][1]}'s income statement and balance sheet as SEC publishes them."))
    if got is None:
        st.info(("This needs the 10-K numbers in the Model Check and Consolidations tab first" if howto else
                 "This needs the 10-K numbers below first") + ": the income statement and balance sheet come from the "
                "same place.")
        return
    readings = got[2]
    sec = isinstance(readings, stmts.Statements)
    key = ("SEC", name, tuple(readings.years), len(readings.lines)) if sec else \
        tuple(sorted((rd.document, len(rd.items)) for rd in readings))
    model = data is not None
    with st.spinner("Comparing the statements with the model..." if model else "Reading the statements..."):
        st_, groups = statement_layout(data, name, key, readings)
    if howto:
        named = [g for g in groups if g.named]
        if named:
            note(f"{len(named)} lines were matched to your model by name: their past years are not the 10-K's numbers "
                 "(usual for a combined or pro forma company). The Model Check and Consolidations tab lists both.")
        for title, statement in (("Income statement", stmts.IS), ("Balance sheet", stmts.BS)):
            gs = [g for g in groups if g.statement == statement]
            if gs:
                with st.container(border=True):
                    judged = [g for g in gs if g.ways and g.read and g.read.text]
                    best = sum(g.fit == "best" for g in judged)
                    st.markdown(f"**{title}**")
                    if model:
                        st.caption(f"Your model already projects {best} of {len(judged)} lines the recommended way.")
                    howto_table(gs, model)
        return
    for p in st_.problems:
        st.warning(md(p))
    todo = [g for g in groups if not g.agrees] if model else []
    note(f"{len(st_.lines)} lines of the 10-K become {sum(g.kind != stmts.LEAVE for g in groups)} in the model. " + " ".join(st_.checks)
         if not model else f"{len(groups) - len(todo)} of {len(groups)} lines already set up the suggested way"
         + (f"; {len(todo)} to look at: " + ", ".join(g.name for g in todo) + "." if todo else ".")
         + " " + " ".join(st_.checks))
    st.markdown(LEGEND, unsafe_allow_html=True)
    st.caption(f"Numbers in {st_.units}.")
    for title, statement in (("Income statement", stmts.IS), ("Balance sheet", stmts.BS)):
        gs = [g for g in groups if g.statement == statement]
        if not gs:
            continue
        lines = st_.of(statement)
        years = [y for y in st_.years if any(y in x.values for x in lines)][-3:]
        n = sum(not g.agrees for g in gs)
        with st.expander(f"{title} ({len(gs)} lines in the model" + (f", {n} to look at)" if n else ")"),
                         expanded=False):
            layout_table(gs, years, model)
    st.caption(tab_links("How to project each line is in the Projections tab."), unsafe_allow_html=True)


SAMPLE_GUIDANCE = ROOT / "fixtures" / "guidance"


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
    guide_engine.save_reading(SEG_CACHE, d.fingerprint, answer, ai_used())


def show_guide_paste(pending: list, message: bool = True) -> None:
    if message:
        ai_message(guide_engine.PASTE_MESSAGE, len(pending))
    for d in pending:
        tag = d.fingerprint[:12]
        # the newest 10-K is read twice: its numbers (Recommended) and, here, only its outlook pages
        title = (f"**{esc(d.name)}: management's outlook only** (a second, shorter file from the same 10-K)" if d.doc_type == "10k"
                 else f"**{esc(d.name)}** ({esc(d.type_label)})")
        _reading_paste(d, title, guide_engine.reading_file(d), "outlook",
                       f"gd_dl_{tag}", f"gd_paste_{tag}", f"gd_check_{tag}", f"gd_err_{tag}", check_guide_reply)


def adjust_reading(k, docs: list):
    """(the AI's saved answer, the documents it was read from) for these documents, or (None, []). A reading of fewer
    documents still counts when it already has both fiscal years."""
    if k is None or not docs:
        return None, []
    saved = segs.load_reading(SEG_CACHE, ebitda_adjust.fingerprint(k, docs))
    if saved is not None:
        return saved["answer"], docs
    by = {d.fingerprint: d for d in docs}
    for f in sorted(SEG_CACHE.glob(f"{k.fingerprint}{ebitda_adjust.TAG}_*.json")):
        saved = segs.load_reading(SEG_CACHE, f.stem)
        used = ((saved or {}).get("answer") or {}).get("_docs") or []
        if used and all(x in by for x in used):
            mine = [by[x] for x in used]
            if len(ebitda_adjust.read(saved["answer"], mine).years) >= 2:
                return saved["answer"], mine
    return None, []


def check_adjust_reply(k, docs: list) -> None:
    tag = k.fingerprint[:12]
    try:
        answer = segs.parse_reply(ss.get(f"adj_paste_{tag}", ""))
        wrong = ebitda_adjust.problem(ebitda_adjust.read(answer, docs))
        if wrong:
            raise segs.ReplyError([wrong], f"Please read the file again. {wrong} Copy each table row word for word, and reply with "
                                           "the JSON object only, in one ```json code block.")
    except segs.ReplyError as e:
        ss[f"adj_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"adj_err_{tag}", None)
    answer["_docs"] = [d.fingerprint for d in docs]
    segs.save_reading(SEG_CACHE, ebitda_adjust.fingerprint(k, docs), answer, ai_used())


def forget_adjust_reading(k) -> None:
    for f in SEG_CACHE.glob(f"{k.fingerprint}{ebitda_adjust.TAG}_*.json"):
        f.unlink(missing_ok=True)


def adjust_table(adj) -> None:
    """The adjustments read, each with its page and quote on hover ($mm)."""
    cols = [(y, f"FY{y}") for y in adj.years[:2]]
    ltm = adj.ltm_ok()
    head = "".join(f"<th>{w}</th>" for _, w in cols) + ("<th>LTM</th>" if ltm else "")
    rows = []
    for x in adj.of("adjustment") + adj.of("adjusted_ebitda"):
        vals = [x.values.get(y) for y, _ in cols] + ([adj.ltm({y: x.values.get(y, 0.0) for y in adj.periods})] if ltm else [])
        cells = "".join(f"<td>{esc('–' if not v else f'({abs(v) / 1000:,.1f})' if v < 0 else f'{v / 1000:,.1f}')}</td>" for v in vals)
        total = " class='total'" if x.kind == "adjusted_ebitda" else ""
        rows.append(f"<tr{total}><td class='lab'>{esc(x.name)}{tip(chr(9656), 'From ' + x.source)}</td>{cells}</tr>")
    st.markdown(f"<table class='ct fit'><thead><tr><th>Adjustment ($mm)</th>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                unsafe_allow_html=True)


@st.cache_data(show_spinner=False, ttl=86400, max_entries=20)
def _year_end_release(cik: int, day: str, who: str):
    """The earnings release of the quarter that ended the 10-K's year (day), or None."""
    fs = sec_filings.filings(cik, since=day)
    k = next((f for f in fs if f.form in ("10-K", "10-KT") and abs((dt.date.fromisoformat(f.period or f.filed)
                                                                   - dt.date.fromisoformat(day)).days) <= 10), None)
    release = pupdate.results_8k(fs, k) if k else None
    return pupdate.release_document(cik, release, who) if release else None


def year_end_release(k):
    """The fourth quarter's earnings release from SEC when the 10-K has no table of EBITDA adjustments, or None."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH") or not k.date or ebitda_adjust.pages(k):
        return None
    try:
        who = filings_company([k])
        return _year_end_release(int(who[2]), k.date[:10], who[0] or who[1]) if who else None
    except Exception:                                    # noqa: BLE001  (SEC can't be reached: the other documents only)
        return None


def keep_adjust_file(tag: str, key: str) -> None:
    """The 10-Q or presentation uploaded for the adjustments, kept apart from its box, which goes away once it is read."""
    ss.setdefault("adj_files", {})[(tag, key)] = ss.get(key)


def show_optional_readings(tenks: list, guides: list) -> None:
    """What was read from the first tab's optional dropdowns, which are gone by then: to look at or read again."""
    got, (_, q) = ss.get("mr_adjust"), ltm_documents(tenks, guides)
    ltm = ltm_wanted(q) and ltm_reading(q) is not None
    if not tenks or not got and not ltm:
        return
    with st.container(border=True):
        if got:
            k = max((read_any(u) for u in tenks), key=lambda d: d.date or "")
            c1, c2 = st.columns([3, 1], vertical_alignment="center")
            c1.markdown("**EBITDA adjustments**")
            c2.button("Read adjustments again", key=f"adj_again_{k.fingerprint[:12]}", on_click=forget_adjust_reading, args=(k,),
                      help="Deletes the AI's saved answer for the EBITDA adjustments, so you can paste a new one in the first tab.")
            adjust_table(got[1])
            if got[1].problems:
                st.caption(md("Left out, their quote or number wasn't found: " + ", ".join(got[1].problems) + "."))
        if ltm:
            c1, c2 = st.columns([3, 1], vertical_alignment="center")
            c1.markdown(f"**Last twelve months** to {ltm_engine.long_date(q.date)}, from {md(q.name)}")
            c2.button("Read LTM again", key=f"ltm_again_{q.fingerprint[:12]}", on_click=forget_ltm_reading, args=(q.fingerprint,),
                      help="Deletes the AI's saved answer for the last twelve months, so you can paste a new one in the first tab.")


def adjust_box(tenks: list, guides: list) -> None:
    """The company's own EBITDA adjustments for the Adjusted EBITDA tab: from the 10-Q (and the 10-K), else the investor
    presentation. The dropdown is gone once two fiscal years are read."""
    if not tenks:
        return
    tenk_docs = [read_any(u) for u in tenks]
    k = max(tenk_docs, key=lambda d: d.date or "")
    others = [d for d in (read_any(u) for u in guides or []) if d.doc_type != "10k"]
    tag = k.fingerprint[:12]
    kept = {key: ss.get("adj_files", {}).get((tag, key)) for key in ("adj_10q", "adj_deck")}
    ups = [u for u in kept.values() if u is not None]
    with st.spinner("Looking for the EBITDA adjustments..."):
        mine = [read_any(u) for u in ups]
        docs = ebitda_adjust.candidates([k], others + mine, year_end_release(k))
    answer, used = adjust_reading(k, docs)
    adj = ebitda_adjust.read(answer, used) if answer is not None else None
    who = None
    if adj is not None:
        try:
            who = None if os.environ.get("CREDIT_OFFLINE_RESEARCH") else filings_company(tenk_docs)
        except Exception:                                # noqa: BLE001  (SEC can't be reached: matched by name)
            who = None
        ss["mr_adjust"] = (who[2] if who else "", adj, f"{len(adj.lines)}:{sum(adj.total().values()):.0f}:{len(used)}")
    else:
        ss.pop("mr_adjust", None)
    quarter = [d for d in others + mine if d.doc_type == "10q"]
    if adj is not None and len(adj.years) >= 2:
        return
    open_ = bool(ss.get(f"adj_err_{tag}")) or bool(ups) and adj is None
    with st.expander("Optional EBITDA adjustments", expanded=open_):
        if not quarter or kept["adj_10q"] is not None:
            st.file_uploader("The latest 10-Q (.pdf)", type=["pdf"], key="adj_10q", on_change=keep_adjust_file, args=(tag, "adj_10q"))
        empty = [d for d in quarter if not ebitda_adjust.pages(d)]
        short = adj is not None and len(adj.years) < 2
        if empty or short or kept["adj_deck"] is not None:
            if short:
                st.info("Only " + (f"FY{adj.years[0]}" if adj.years else "the year to date") + " was found, and the model needs two "
                        "fiscal years. Add the investor presentation.")
            elif empty:
                st.info(md(f"{empty[0].name} has no table of EBITDA adjustments." + (
                    f" {', '.join(d.name for d in docs)} has one." if docs else " Add the investor presentation.")))
            st.file_uploader("The investor presentation (.pdf)", type=["pdf"], key="adj_deck", on_change=keep_adjust_file,
                             args=(tag, "adj_deck"))
        if (adj is None or short and len(docs) > len(used)) and docs:
            ai_message(segs.PASTE_MESSAGE)
            _reading_paste(k, f"**EBITDA adjustments** ({esc(', '.join(d.name for d in docs))})", ebitda_adjust.reading_file(docs),
                           "EBITDA adjustments", f"adj_dl_{tag}", f"adj_paste_{tag}", f"adj_check_{tag}", f"adj_err_{tag}",
                           lambda d: check_adjust_reply(d, docs))


def model_reading(tenks: list, guides: list, sampled: bool = False) -> None:
    """The yellow first tab of Build and Improve the Model: the documents the whole function uses. Recommended: the
    10-Ks. For a deeper analysis: management's guidance. Last, the optional
    EBITDA adjustments and last twelve months."""
    pending = tenk_readings(tenks, False)[1] if tenks else []
    more = guidance_readings(guides, False)[1] if guides else []
    if not tenks and not sampled:
        st.markdown("**Recommended:** the latest 10-K and the one from two years before.")
        sec_pull_here("first")
        if not more:
            return
    quarter = ltm_to_read(tenks, guides)
    if tenks or more:
        ai_choice("docs")
    if pending or more:
        ai_message(segs.PASTE_MESSAGE, len(pending) + len(more))
    elif not quarter:
        st.success("Your documents are read. The other tabs use them.")
    if pending:
        st.markdown("#### Recommended")
        show_tenk_paste(pending, message=False)
    if more:
        with st.expander(f"For a deeper analysis: management's guidance ({len(more)})", expanded=not pending and not quarter):
            show_guide_paste(more, message=False)
    adjust_box(tenks, guides)                                 # the optional ones last, below management's guidance
    ltm_box(tenks, guides)


@st.cache_data(show_spinner=False)
def check_assumptions(data: bytes, name: str, key: tuple, _guides, _history, _comparison, _findings):
    """key: the readings used (so a new reading gives new verdicts)."""
    return assume.check(data, _guides, _history, _comparison, _findings)


def verdict_table(vs: list) -> None:
    """Every topic once, with a line for each segment and period it was checked for. Advice that is the same for every line is
    said once, above; a finding that only repeats the two numbers beside it is left out."""
    fixes = {v.fix for v in vs}
    if len(fixes) == 1 and vs[0].group in (assume.NO_GUIDANCE[0], assume.CANT[0]):          # the other groups' own line says it
        st.caption(md(vs[0].fix))
    found = {id(v): "" if v.what.startswith(("Outside management's", "In line with management's")) else v.what for v in vs}
    more = [h for h, on in (("What the check found", any(found.values())), ("Suggested change", len(fixes) > 1)) if on]
    head = "".join(f"<th>{h}</th>" for h in ("Projection", "For", "Model", "Guidance", *more))
    arrow = "<span class='arw'>▸</span>"
    rows = []
    for topic, group in assume.by_topic(vs):
        for i, v in enumerate(group):
            hover = " ".join(([] if v.source else ["No guidance from management on this."]) + (
                [f"In your model: {v.sheet}."] if v.sheet else []) + (
                [f"How the model's number is worked out: {v.how}"] if getattr(v, "how", "") else []))
            first = f"<td class='lab' rowspan='{len(group)}'>{esc(topic)}</td>" if i == 0 else ""
            rows.append(f"<tr>{first}<td class='left' style='min-width:150px'>{esc(v.scope or v.projection)}{tip(arrow, hover) if hover else ''}</td><td>{esc(v.model)}</td>"
                        f"<td class='wrap'>{tip(esc(v.guidance), 'From ' + v.source if v.source else '')}</td>"
                        + "".join(f"<td class='wrap'>{esc(x)}</td>" for x, on in (
                            (found[id(v)], any(found.values())), (v.fix, len(fixes) > 1)) if on) + "</tr>")
    st.markdown(f"<table class='ct findings verdicts'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}"
                "</tbody></table>", unsafe_allow_html=True)


def upload_first() -> None:
    """In place of anything that compares with the team's model, while there is none."""
    st.info("Upload your model first.")


def guidance_box(guides: list) -> None:
    """What management said, before there is a model to check it against: one line, and a closed box with every topic once."""
    if not guides:
        return
    n = len(guides)
    st.markdown(f"{n} piece{'s' if n != 1 else ''} of guidance read and used where {'they fit' if n != 1 else 'it fits'}.")
    rows = []
    for topic, lines in guide_engine.by_topic(guides):
        for i, (where, texts) in enumerate(lines):
            says = "; ".join(tip(esc(t), "From " + " | ".join(dict.fromkeys(
                f"{s['document']}, p.{s['page']}: \"{s['quote']}\"" for s in sources)), right=True) for t, sources in texts)
            first = f"<td class='lab' rowspan='{len(lines)}'>{esc(topic)}</td>" if i == 0 else ""
            rows.append(f"<tr>{first}<td class='left' style='min-width:150px'>{esc(where)}</td><td class='wrap'>{says}</td></tr>")
    with st.expander("What management said"):
        st.markdown("<table class='ct findings verdicts'><thead><tr><th>Topic</th><th class='left'>For</th><th>Management says</th>"
                    f"</tr></thead><tbody>{''.join(rows)}</tbody></table>", unsafe_allow_html=True)


def show_guidance_section(data: bytes, name: str, got, review_res, ups: list, sample: bool) -> None:
    st.header("Checks Against Management's Guidance")
    if got is None and data is not None:
        st.info("This needs the 10-K comparison in the Model Check and Consolidations tab first.")
        return
    lists, pending, docs = guidance_readings(ups, sample)
    if not ups and not sample:
        if data is not None:
            st.info("No guidance yet: the projections are only compared with the company's past years.")
        sec_pull_here("guide_cmp")
    again = []
    for d, items in lists:
        bad = [g for g in items if not g.checked]
        if not bad and not ups:
            continue                          # all checked: nothing to say
        if bad:
            note(f"{d.name}: {len(bad)} pieces of guidance left out because their quote or number could not be found.", small=True)
        why = reading_gaps.guidance(items) if ups else ""
        if why:
            again.append((d.name, why, f"gd_again_{d.fingerprint[:12]}", guide_engine.forget_reading, (SEG_CACHE, d.fingerprint)))
    read_again_list(again)
    if pending and lists and data is not None:
        note("The verdicts below use only the documents read so far.", small=True)
    guides = guide_engine.combine([items for _, items in lists])
    left_out = [g for g in guides if not g.checked]
    if left_out:
        with st.expander(f"Left out: {len(left_out)} pieces of guidance whose quote or number was not found"):
            st.markdown(md("\n".join(f"- {g.about or g.name} ({g.sources[0]['document'] if g.sources else ''}): "
                                       f"{g.problem}" for g in left_out)))
    if data is None:                                      # nothing to check yet: what management says stays in a closed box
        guidance_box([g for g in guides if g.checked])
        upload_first()
        return
    h, comp = got[:2]
    key = tuple(sorted((d.name, len(items)) for d, items in lists)) + (len(h.lines),)
    with st.spinner("Checking the projections..."):
        vs = check_assumptions(data, name, key, guides, h, comp, review_res.findings)
    if not vs:
        st.success("Nothing to check yet.")
        return
    for g, desc in assume.GROUPS:
        group = [v for v in vs if v.group == g]
        if not group and g == assume.IN_LINE[0] and guides:
            with st.expander(f"{g} (0)", expanded=False):
                st.caption("None of the guidance read so far matches a line of the model.")
        if not group:
            continue
        with st.expander(f"{g} ({len(group)})", expanded=False):
            st.caption(desc)
            verdict_table(group)




BLUE_INPUTS = "Light blue rows are inputs: open Change the projections under each segment. Hover over a line to see how it is built."
NO_GUIDANCE = "No guidance read yet, so the starting projections follow history only."
SIMPLE_REV = ("Simple version: still volume × price, with fewer inputs: one volume per segment (e.g. pounds per day "
              "instead of shipments per day × weight per shipment); a segment built from pieces with no volumes (e.g. "
              "countries) has one price and a volume for each of its two to six main lines.")
SIMPLE_COST = ("Simple version: lines of a kind are combined (payroll, operating costs, overhead, gains) and projected with "
               "one number each. The totals and EBITDA are the same as in the detailed version.")


@st.cache_data(show_spinner="Reading the last twelve months from SEC...", ttl=86400)
def _app_builds(cik: str, ticker: str, day: str):
    """The Revenue and Cost Builds of the model as the export makes it before anyone changes anything (nothing of the person's)."""
    facts, msg = sec_facts.load(cik, fetch=True, keep=mbuild.KEEP_TAGS)
    if facts is None:
        raise ValueError(msg)                         # (an error isn't kept: the next run tries again)
    soft = []
    for read in (rate_outlook.load, lambda: debt_stack.read(cik)):
        try:
            soft.append(read())
        except Exception:                             # noqa: BLE001  (as in the export: built without it)
            soft.append(None)
    b = mbuild.gather(facts, ticker)
    try:
        extra = filing_items.read(cik, b.years)
    except Exception:                                 # noqa: BLE001
        extra = None
    return auto_builds.app_model(facts, ticker, secst.annual(cik, b.years), soft[1], extra, mbuild.sofr_history(), soft[0])


def app_builds(h):
    """The export's own builds for a whole-company history, so its tabs start from the same numbers; None when there are none."""
    if not getattr(h, "whole", False) or os.environ.get("CREDIT_OFFLINE_RESEARCH"):
        return None
    try:
        hits = _sec_hits(h.company)
        return _app_builds(hits[0][2], hits[0][0], dt.date.today().isoformat()) if hits else None
    except Exception:                                 # noqa: BLE001  (SEC down: the build's own trends)
        return None


def _sec_hits(company: str) -> list:
    rows = sec_company_list()
    return sec_facts.find(company, rows) or sec_facts.find(re.sub(r",? (inc|corp|corporation|co|ltd|plc)\.?$", "", company, flags=re.I), rows)


def _segment_raw(key: tuple, _history, _guides, simple: bool = False, case: str = "base"):
    """key: the readings used. The app's starting projections (a fresh copy every time)."""
    app = app_builds(_history)
    return _segment_raw_kept(key, _history, _guides, app, _app_tag(app), simple, case)


def _app_tag(app) -> int:
    return 0 if app is None else zlib.crc32(repr((sorted(app[0].total.items()), [sorted(s.costs.items()) for s in app[1].segments])).encode())


@st.cache_data(show_spinner=False)
def _segment_raw_kept(key: tuple, _history, _guides, _app, tag: int, simple: bool, case: str):
    a = sbuild.build(_history, _guides, simple=simple)
    auto_builds.follow_revenue(a, _app, _guides)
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


@st.cache_data(show_spinner=False, ttl=86400)
def _long_history(company: str) -> dict:
    hits = _sec_hits(company)
    facts, msg = sec_facts.load(hits[0][2], fetch=True, keep=mbuild.KEEP_TAGS)
    if facts is None:
        raise ValueError(msg)                         # (an error isn't kept: the next run tries again)
    return mbuild._own_history(facts)


def long_history(company: str):
    """{fiscal year: (revenue growth, Adj. EBITDA margin)} for every year SEC has, as the export uses, or None."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):
        return None
    try:
        return _long_history(company) or None
    except Exception:                                 # noqa: BLE001  (not found or SEC down: the 10-Ks read serve)
        return None


def built_schedules(company: str) -> tuple:
    """The cost lines ("segment|line") this person built a schedule for, besides the cost of sales."""
    return tuple(sorted(ss.get("cost_schedules", {}).get(pb_slug(company), ())))


def cost_analysis(key: tuple, _history, _guides, rsimple: bool = False, csimple: bool = False, case: str = "base", full: bool = False):
    """The Cost build's starting projections, on the Revenue build of the same case (answers included). full: a schedule for every cost
    line (what the simple version adds up), not only the ones built."""
    if csimple:                                       # made from the detailed build, with its answers
        return cbuild.simplify(cost_analysis(key, _history, _guides, rsimple, False, case, True),
                               segment_analysis(key, _history, _guides, rsimple, case))
    pb = pb_context(key, _history, _guides, full)
    built = None if full else built_schedules(_history.company)
    if pb is None:
        return _cost_raw(key, _history, _guides, rsimple, case, built)
    qs, ans, eff = pb
    a = segment_analysis(key, _history, _guides, rsimple, "base")
    c = cbuild.build(_history, a, _guides, built=built)
    auto_builds.move_costs(c, _cost_moves(key, _history, _guides, rsimple, built))
    quest.apply_costs(c, qs, ans)
    if eff is not None:
        events_engine.apply_builds(a, c, eff)
    if story.slowdown(qs, ans):                       # what its slow years cost it, from every year SEC has
        story.slow_costs(c, a, qs, ans, long_history(_history.company))
    cbuild.compute(c, a)
    if case != "downside":
        return c
    da = segment_analysis(key, _history, _guides, rsimple, "downside")
    dc = cbuild.downside(c, da)
    quest.downside_costs(dc, c, qs, ans)
    cbuild.compute(dc, da)
    return dc


def _cost_moves(key: tuple, _history, _guides, rsimple: bool = False, built=None) -> dict:
    """What brings the starting costs to the export's own (engine/auto_builds.py)."""
    app = app_builds(_history)
    return _cost_moves_kept(key, _history, _guides, app, _app_tag(app), rsimple, built) if app is not None else {}


@st.cache_data(show_spinner=False)
def _cost_moves_kept(key: tuple, _history, _guides, _app, tag: int, rsimple: bool, built) -> dict:
    a = sbuild.build(_history, _guides, simple=rsimple)
    if not auto_builds.follow_revenue(a, _app, _guides):
        return {}
    return auto_builds.cost_moves(a, cbuild.build(_history, a, _guides, built=built), _app)


def _cost_raw(key: tuple, _history, _guides, rsimple: bool = False, case: str = "base", built=None):
    """key: the readings used. built: see cost_build._plan. The app's starting cost build, on the starting revenue build of the same case."""
    a = _segment_raw(key, _history, _guides, rsimple, "base")
    return _cost_raw_kept(key, _history, _guides, a, _cost_moves(key, _history, _guides, rsimple, built), _app_tag(app_builds(_history)), rsimple, case,
                          built)


@st.cache_data(show_spinner=False)
def _cost_raw_kept(key: tuple, _history, _guides, _a, _moves, tag: int, rsimple: bool, case: str, built):
    a = _a
    c = cbuild.build(_history, a, _guides, built=built)
    auto_builds.move_costs(c, _moves)
    cbuild.compute(c, a)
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


def segment_title(a, name: str) -> None:
    """The segment's name, and beside it its share of revenue in the last 10-K."""
    got = sbuild.revenue_share(a, name)
    share = f" <span style='font-size:0.95rem;font-weight:400;opacity:0.75'>{got[1] * 100:.0f}% of {got[0]} revenue</span>" if got else ""
    st.markdown(f"#### {esc(name)}{share}", unsafe_allow_html=bool(share))


def segment_about(h, name: str) -> None:
    """One sentence on what the segment does, as read from the 10-K (its quote was found on its page)."""
    text = next((t for k, t in (getattr(h, "descriptions", None) or {}).items() if segs._key(k) == segs._key(name)),
                "")
    if text:
        st.markdown(f"<div class='note small'><b>What it does:</b> {esc(text)}</div>", unsafe_allow_html=True)


def math_tip(txt: str, table, row, y: int) -> str:
    """A number of a build table; hovering shows the numbers it was made from, in bold, one to a line."""
    got = table.explain(row, y) if txt else None
    if got is None:
        return txt
    words = lambda ws: "".join(f"<b>{esc(t)}</b>" if bold else esc(t) for t, bold in ws)
    lines = [f"{esc(row.name)}, {y}{'E' if y in table.a.projected else ''}"]
    if got.steps:
        lines += [f"{s.op} {words(s.words)} {esc(s.name)}".strip() for s in got.steps] + [f"= <b>{txt}</b>"]
    if got.says:
        lines.append(esc(got.says))
    lines += [words(n) for n in got.notes]
    return tip(txt, "", right=True, html="".join(f"<span class='tp'>{x}</span>" for x in lines))


def build_table(a, s, edits: dict, ltm=None, revenue=None) -> None:
    """One segment's build: actual years, the last twelve months when built, then projected years (shaded); inputs light
    blue; changed inputs marked. Hovering a number shows how it was made."""
    table = cell_math.Table(a, s, edits, revenue)
    head = "<th>Line</th>" + "".join(f"<th>{y}</th>" for y in a.actual) + (
        f"<th>{tip(esc(ltm.label), ltm.how)}</th>" if ltm else "") + "".join(
        f"<th class='proj'>{y}E</th>" for y in a.projected)
    by = {i.key: i for i in s.inputs}
    own = {pc["name"] for pc in s.plan.get("pieces") or [] if pc["type"] == "growth" and not pc["name"].endswith(sbuild.EVENTS)}
    rows = []
    for r in sbuild.shown(s.rows):
        i = by.get(r.input_key)
        seg = "" if s.name == "All" else s.name
        made = " · ".join(x[0].upper() + x[1:] for x in (r.note, r.basis) if x)       # volume × price, estimated: in the hover only
        name = tip(f"<span class='g'>{esc(r.name)}</span>", "", parts=[
            (made, ""), ("What it is:", f"Part of {seg or 'the company'}'s revenue, as the company reports it." if r.name in own else line_help.explain_build(r.name, seg, r.unit)), ("Source:" if r.basis and r.source else "", r.source if r.basis else ""),
            ("How it is projected:" if i and i.why else "", i.why if i else "")])
        unit = esc(sbuild.unit_label(r, a.units))
        cells = "".join(f"<td>{math_tip(_fmt(r.values.get(y), r.unit, r.kind, a.units), table, r, y)}</td>" for y in a.actual)
        if ltm:
            v = ltm.get(s.name, r.name)
            txt, src = ("" if v is None else _fmt(v, r.unit, r.kind, a.units)), ltm.sources.get((s.name, r.name))
            cells += f"<td>{tip(txt, src, right=True) if src and txt else txt}</td>"
        for y in a.projected:
            chg = " chg" if i and y in edits.get(i.key, {}) else ""
            cells += f"<td class='proj{chg}'>{math_tip(_fmt(r.values.get(y), r.unit, r.kind, a.units), table, r, y)}</td>"
        rows.append(f"<tr class='{r.kind}{' drv' if sbuild.is_driver(r) or r.name.startswith('of which ') else ''}'><td class='lab'>{name}<span class='small'>{unit}</span></td>"
                    f"{cells}</tr>")
    st.markdown(f"<table class='ct build'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                unsafe_allow_html=True)


def show_history_check(slot, breaks: list) -> None:
    """The build against the company's own past, above it: what no reason explains is a warning."""
    odd, fine = history_check.summary(breaks)
    with slot.container():
        if odd:
            st.warning(md("**Far from its past years, with no reason found:**\n\n" + "\n".join(f"- {x}" for x in odd)))
        else:
            st.success("Checked against its past years: the projections follow the trend" + (", or there is a reason not to." if fine else "."))
        if fine:
            st.caption(md("Different for a reason: " + " ".join(fine)))


def _show(i, v: float) -> float:
    """An input as typed in the table: growth and shares in %, levels as they are (a cost is negative)."""
    if sbuild.cost_amount(i):
        return round(-v, 2) if v else 0.0
    return round(v * 100, 2) if (i.mode == sbuild.GROWTH or i.pct) else round(v, 2)


def _seg_tag(name: str) -> str:
    return f"{zlib.crc32(name.encode('utf-8')):08x}"


def reset_segment(tag: str) -> None:
    ss[f"sb_ver_{tag}"] = ss.get(f"sb_ver_{tag}", 0) + 1
    ss.pop(f"sb_kept_{tag}", None)


def set_schedule(company: str, seg: str, item: str, build: bool) -> None:
    """Builds or removes one cost line's schedule. The segment's table gets other rows, so it starts over with what was typed in it."""
    got = ss.setdefault("cost_schedules", {}).setdefault(pb_slug(company), set())
    (got.add if build else got.discard)(f"{seg}|{item}")
    for case in ("base", "downside"):
        for r in (0, 1):
            tag = f"cost{case[0]}{r}0{_seg_tag(seg)}"
            kept = ss.get(f"sb_kept_{tag}", {})
            if f"sb_ed_{tag}_{ss.get(f'sb_ver_{tag}', 0)}" in ss:
                kept = {k: v for k, v in ss.get(f"cost_edits_{case}_{r}0", {}).items() if k.startswith(f"cost|{seg}|")}
            reset_segment(tag)
            if kept:
                ss[f"sb_kept_{tag}"] = kept


_PILL = "border-radius:9px;padding:0 .5rem;font-weight:700;font-size:.78rem;white-space:nowrap;"
PILLS = {"High": _PILL + "background:#FBE3E0;color:#A12A1A", "Medium": _PILL + "background:#FFF1D6;color:#7A4B00",
         "Low": _PILL + "background:#E7F3E8;color:#1E5B2A"}


def schedule_list(h, c, a, s) -> None:
    """Under a segment's costs: its other cost lines worth a schedule, rated, each with a button to build it."""
    built = built_schedules(h.company)
    rows = [x for x in cbuild.recommended(c, a) if x[0] == s.name]
    if not rows:
        return
    with st.expander("View other recommended schedules"):
        always = [ln.item for ln, m in s.lines if m not in ("ended", "average") and ln.item not in s.plan["optional"]]
        st.caption(md(f"Always built: {esc(', '.join(always))}. Until you build one of these, it is held at its share of revenue."))
        for seg, item, level, why, can in rows:
            on = f"{seg}|{item}" in built
            c1, c2 = st.columns([2, 1], vertical_alignment="center")
            c1.markdown(f"**{esc(item)}** <span style='{PILLS[level]}'>{level} importance</span>"
                        f"<ul style='margin:.1rem 0 0 1.1rem;padding:0'><li>{esc(why)}</li></ul>", unsafe_allow_html=True)
            if not can:
                c2.caption("No volume in the 10-K to build it on.")
                continue
            c2.button("Remove schedule" if on else "Build schedule", key=f"sched_{_seg_tag(f'{seg}|{item}')}", on_click=set_schedule,
                      args=(h.company, seg, item, not on), width="stretch")


def segment_editor(a, s, prefix: str = "") -> dict:
    """The inputs of one segment, projected years only, as an editable table. Returns {input key: {year: value}} for
    the cells the user changed."""
    tag = prefix + _seg_tag(s.name)
    kept = ss.get(f"sb_kept_{tag}", {})                # typed before a schedule was built or removed
    rows = {i.label(): {str(y): _show(i, kept.get(i.key, {}).get(y, i.values[y])) for y in a.projected} for i in s.inputs}
    df = pd.DataFrame.from_dict(rows, orient="index")
    cfg = {str(y): st.column_config.NumberColumn(f"{y}E", format="%.2f", step=0.01) for y in a.projected}
    got = st.data_editor(df, key=f"sb_ed_{tag}_{ss.get(f'sb_ver_{tag}', 0)}", column_config=cfg,
                         width="stretch")
    edits = {}
    for i in s.inputs:
        for y in a.projected:
            try:
                typed = float(got.loc[i.label(), str(y)])
            except (TypeError, ValueError, KeyError):
                continue
            if math.isnan(typed) or abs(typed - _show(i, i.values[y])) < 1e-9:
                continue
            edits.setdefault(i.key, {})[y] = typed / 100 if (i.mode == sbuild.GROWTH or i.pct) else -typed if sbuild.cost_amount(i) else typed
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
    cw_chart(chart.properties(height=260), width="stretch")


def build_inputs(tenks: list, sample: bool, guide_ups: list, gd_sample: bool, what: str):
    """(history, guides, guidance documents, key) for the revenue and cost builds, or None (with a message)."""
    readings, pending, docs = tenk_readings(tenks, sample)
    h = segs.combine(readings) if readings else None
    whole = ()
    got = whole_history(docs, readings) if h is None or not sbuild.buildable(h) or whole_company.one_segment(h) else None
    if h is None or not sbuild.buildable(h) or got is not None and whole_company.more_detail(got[0], h):
        left = h.unverified if h is not None else []     # no segment revenue, or one segment: the company's own lines instead
        if got is None:
            st.info(f"The {what} needs the company's 10-Ks.")
            sec_pull_here(f"build_{re.sub(r'[^a-z]', '', what.lower())}")
            return None
        left_h, (h, source) = h, got
        one = whole_company.one_segment(left_h) and not pending
        whole_company.add_reading(h, left_h)
        better = ("Read the 10-Ks in the first tab to build it segment by segment." if pending or not readings else
                  "To build it segment by segment, read each 10-K again (the dropdown in the Model Check and Consolidations "
                  "tab) and paste a new reply." if any(map(reading_gaps.tenk, readings)) and not any(ss.get(f"seg_retry_{d.fingerprint[:12]}") for d in docs) else
                  "The 10-Ks give no revenue by segment.")
        if one:                                         # nothing to read again: the company itself reports one segment
            note(f"{nice_company(h.company) or 'The company'} reports one segment, so this {what} uses its own lines of "
                 f"{'cost' if 'cost' in what else 'revenue'}, from {source}.")
        else:
            note(f"A simpler {what}: the whole company as one segment, from {source}. {better}")
        if left and not one:
            with st.expander(f"Left out of the AI's reply: {len(left)} lines"):
                st.markdown(md("\n".join(f"- {x}" for x in left)))
        whole = ("whole", source, h.company, tuple(h.years), len(h.lines), round(sum(h.lines[0].values.values())))
    lists, _, _ = guidance_readings(guide_ups, gd_sample)
    guides = [g for g in guide_engine.combine([items for _, items in lists]) if g.checked]
    web = web_reading(docs)[1]
    if web is not None:
        h.lines += research.attach(web["answer"], h)[0]
    found = dh.lookup_sic(h.company)
    h.deep, h.sic = True, found["sic"] if found else None             # two volume and two price lines for the large segments
    industry = dh.industry_of_sic(found["sic"]) if found else None
    if found and str(found["sic"]) in ("7371", "7372", "7373"):       # software: not the price of electrical equipment
        industry = "Software"
    late = price_index.missing(h, industry)
    price_index.attach(h, industry, fred_series(late, dt.date.today().isoformat()) if late else None)
    fuel = fuel_price.which(h)
    fuel_price.attach(h, fred_series((fuel,), dt.date.today().isoformat()) if fuel else None)
    whole += (zlib.crc32(repr((sorted((k, x.sid, sorted(x.values.items())) for k, x in h.price_index.items()),
                               [(x.segment, x.item, x.of, x.values) for x in h.lines if x.basis or x.kind == "driver"],
                               sorted((getattr(h, "playbooks", None) or {}).items()), h.fuel_price)).encode()),)
    key = whole + tuple(sorted((rd.document, len(rd.items), zlib.crc32(repr([(i.segment, i.item, i.values) for i in rd.items]).encode()))
                               for rd in readings)) + tuple(
        sorted((d.name, len(items)) for d, items in lists))
    return h, guides, lists, key


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def fred_series(ids: tuple, day: str) -> dict:
    """FRED series, refreshed at most every few hours (the saved copy if FRED cannot be reached)."""
    return fred.load(list(ids), today=dt.date.fromisoformat(day))


def fred_bp(pct_value: float) -> str:
    return f"{pct_value * 100:,.0f}bp"            # FRED gives spreads in percent
