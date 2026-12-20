"""The Build and Improve the Model function: its 10-K readings, pasted text, model checks, the analysts' forecasts and
the Full Model Export tab.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


# ============================================================ which function (Milestone 9)
BOND_FUNCTION, MODEL_FUNCTION = "Interpret the Results", "Build and Improve the Model"


SAMPLE_MODEL = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"


MODEL_PURPOSE = """**Function's Purpose:**

A credit call is only as good as the model behind it. This function puts your team's model next to the
company's own filings and management's guidance, and lists what to fix, what to combine and how to project each
line, so every actual year matches what the company reported and every projection can be defended. Each
suggestion names the tab and cells, what looks wrong and a suggested fix.
It never changes your model. **No model yet?** The Full model export tab builds a full one from the
company's filings, and the bond function can use it in place of yours.

**What it checks, tab by tab**

*Model Check and Consolidations*
- **Suggestions for your model:** Excel errors, projections that stop part-way or fall to zero, totals that do
  not link to the tabs they add up, ratios averaged over different years, and adjustments that need a label.
- **Against the 10-Ks:** five years of segment, income statement and balance sheet numbers, read from the 10-Ks
  through your AI chat with a page and quote for each, compared with your model's actual years: numbers that
  differ, rows that add up several reported lines, and reported lines the model leaves out.
- **Income statement and balance sheet, keep separate or combine:** which lines to keep on their own and which
  to fold together, following CREDIT's standard.

*Projections*
- **How to project each line:** the recommended way to project every income statement and balance sheet line
  (for example as a share of revenue, by days receivable, or from the debt schedule), and whether your model
  already does it that way.
- **Checks against management's guidance:** every projection compared with what management said on the
  earnings call, in the investor presentation and in the 10-Q: more optimistic, more cautious, no guidance,
  could not check, or in line. Hover for management's page and quote; projections with no guidance are compared
  with the company's own past years.

*Revenue build*
- Each segment's revenue built from **volume × price** where the 10-Ks give both (otherwise from the growth of
  each piece they report), started from history and management's guidance, with a sentence on what each segment
  does. Change any input, switch to the downside case or a simpler version, and hover over a line for what it
  is and how it is projected.

*Cost build*
- Each segment's costs line by line as the 10-K reports them (salaries from wage inflation and volume, other
  costs as a share of revenue), adding up to each segment's adjusted EBITDA, margin and operating ratio.
- Download the revenue and cost builds as an Excel file to bring into your model, or let the Full model export
  build them into a full model.

*Full model export*
- A full model in CREDIT's underwriting template, fitted to any US-listed company: its own 10-K lines, five years
  from its 10-Ks, the last twelve months from its latest 10-Q, a cash flow statement built from them, and five
  projected years with the reason for each (SOFR from the Fed's projections, the debt's own rates from the 10-K).
  Needs nothing uploaded: type the company's name or ticker. The bond function can use it in place of your model.
  It's still recommended to build the model yourself: the tab lists what to read first."""


DOCS_BOND = """**Interpret the Results**

Needed:
- **Your model** (.xlsx), one file per scenario, e.g. Base and Downside. No model yet? Choose **Build the model
  from the company's filings** on the left: the app builds a full Base case model for you.
- **The bond's indenture**: our bond's covenants, baskets and definitions.
- **The revolving credit agreement**: the banks' covenants and the revolver's size.
- **The term loan credit agreement**, if the company has a term loan.
- **The latest 10-Q**: today's debt, cash and latest quarter.

Only for the full slide presentation (optional):
- **The 10-Ks**: the latest and the one from two years before.
- **Management's guidance**: the latest earnings call transcript, investor presentation and 10-Q."""


DOCS_MODEL = """**Build and Improve the Model**

Needed:
- **Your model** (.xlsx), for the Model Check and Projections tabs. No model yet? The Revenue build, Cost build and
  Full model export tabs work without one: the export builds the full model from the company's filings.

To compare the model with the company's numbers (optional, but most of the checks need them):
- **The 10-Ks**: the latest and the one from two years before, for five years of numbers.
- **The latest earnings call transcript**: management's guidance.
- **The latest investor presentation**: management's targets.
- **The latest 10-Q**: the newest quarter and any updated outlook."""


MODEL_STEPS = """**Follow the steps on the left-hand side:**

Saved this company before? Go straight to step 5.

1. **Your model:** upload your model file (.xlsx). No model yet? Skip it: the Revenue build, Cost build and
   Full model export tabs work from the documents alone, and the export builds the full model.
2. **The company's 10-Ks:** upload the latest 10-K and the one from two years before (.pdf), for five years of
   numbers.
3. **Management's guidance:** upload the latest earnings call transcript, investor presentation and 10-Q (.pdf).
   If one is only on a website, tick **Or paste the text instead** and paste its text.
4. **Read them with your AI chat (free):** the steps appear in the tab that needs them (the 10-Ks in **Model Check
   and Consolidations**, the guidance in **Projections**). Download each document's file, attach all of them in
   one new conversation with your AI of choice (Claude preferred) and send the message shown. The AI answers one
   file at a time, each with a copy button: paste each answer into its document's box and press **Check the
   reply**, then type "next" in the chat. Each document is read once and saved.
5. **Saved companies** (at the bottom of the left side):
   - **To load a company saved before:** pick it under **Load a company's saved documents**. Every upload box
     above fills itself with its documents, already read, in both functions, so you can skip steps 1 to 4.
     A file you upload yourself is used instead of the saved one.
   - **To save a new company:** once its documents are uploaded, open **Save my uploads for next time**, type
     the company's name and press **Save**. What your AI chat reads later is added to it on its own. Everyone
     using the app can then load it from the list.

To try the app first, tick **Use the XPO sample model**, **Use the XPO sample 10-Ks** and **Use the XPO sample
(Q3 2026 call, presentation and 10-Q)**."""


def documents_needed() -> None:
    """Both functions' documents, side by side, on the start page."""
    st.markdown("**The documents each function needs**")
    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown(DOCS_MODEL)
    with right.container(border=True):
        st.markdown(DOCS_BOND)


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
    st.caption("The model is only read, never changed. Hover over the ▸ next to a row's name for what the check "
               "means and how that tab was read.")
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


TENK_STEPS = """Each 10-K is read once through your AI chat (free), then saved. **All the files go in one chat:**

1. **Download each 10-K's file** below (only its segment and statement pages, with instructions for the AI).
2. **Start one new conversation** with your AI (Claude preferred), **attach all the files**, and send the message below.
3. The AI answers **one file at a time**, each in a box with its own **copy button**. Copy the answer into that 10-K's
   box below and press **Check the reply**. Then type **next** in the chat for the next file.

Every number is looked up in its quote and every quote on its page, so nothing is used that the 10-K does not say.
If you paste a reply that holds several answers, the app picks the one for that 10-K."""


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
    except segs.ReplyError as e:
        ss[f"seg_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"seg_err_{tag}", None)
    segs.save_reading(SEG_CACHE, d.fingerprint, answer, ss.get("seg_ai", ""))


def forget_tenk_reading(fp: str) -> None:
    (SEG_CACHE / f"{fp}.json").unlink(missing_ok=True)


def show_tenk_paste(pending: list) -> None:
    st.markdown(md(TENK_STEPS))
    st.markdown("**The message to send once, with all the files attached**")
    st.code(segs.PASTE_MESSAGE, language=None, wrap_lines=True)
    st.caption("Then, for each next file, just type: next")
    for d in pending:
        tag = d.fingerprint[:12]
        with st.container(border=True):
            st.markdown(f"**{esc(d.name)}**")
            if docs_engine.picture_only(d):
                st.warning(docs_engine.picture_only(d))
                if len(d.empty_pages) == d.page_count:
                    continue
            c1, c2 = st.columns([1, 2])
            text = segs.reading_file(d)
            ai_task(one_file.Task(f"seg:{tag}", d.name, "10-K segments", text),
                    lambda got, tag=tag, d=d: (ss.__setitem__(f"seg_paste_{tag}", got[f"seg:{tag}"]),
                                               check_tenk_reply(d)))
            c1.download_button("(1) Download this 10-K's file", text, key=f"seg_dl_{tag}", mime="text/plain",
                               file_name=f"{Path(d.name).stem}_segments_for_ai.txt")
            c1.caption(f"{len(segs.relevant_pages(d))} pages, about {len(text) // 4:,} tokens. (2) Attach it, with "
                       "the other files, in one new conversation.")
            c2.text_area("(3) Paste the AI's answer for this 10-K here", key=f"seg_paste_{tag}", height=110,
                         placeholder='The reply starts with {"company": ...')
            c2.button("Check the reply", key=f"seg_check_{tag}", on_click=check_tenk_reply, args=(d,))
            if ss.get(f"seg_err_{tag}"):
                problems, fix = ss[f"seg_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in problems)))
                c2.caption("Send this in the same chat, then paste the new answer:")
                c2.code(fix, language=None, wrap_lines=True)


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
            else:
                pending.append(d)
    elif sample:
        readings = [segs.check_reading(a, d) for d, a in sample_tenks()]
    return readings, pending, docs


def read_any(u):
    """An uploaded PDF, read (and saved); a pasted text is already a document."""
    return u if isinstance(u, docs_engine.Document) else read_tenk(u.getvalue(), u.name)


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


def paste_box(prefix: str, where) -> list:
    """'Paste the text instead': for a transcript or presentation that cannot be downloaded as a PDF."""
    have = ss.setdefault(f"{prefix}_pasted", [])
    if not where.checkbox("Or paste the text instead (no PDF needed)", key=f"{prefix}_pshow") and not have:
        return []
    with where.container(border=True):
        st.caption("For an earnings call transcript or investor presentation you can only read online: select all "
                   "its text on the web page (Ctrl+A), copy it and paste it here. It is split into numbered parts "
                   "that work like pages, and every quote is checked against its part.")
        st.selectbox("What is it?", list(PASTE_TYPES), format_func=PASTE_TYPES.get, key=f"{prefix}_ptype")
        st.text_input("Name (optional)", key=f"{prefix}_pname", placeholder="e.g. XPO Q3 2026 earnings call")
        st.text_area("The text", key=f"{prefix}_ptext", height=140)
        st.button("Add the pasted text", key=f"{prefix}_padd", on_click=add_pasted, args=(prefix,))
        if ss.get(f"{prefix}_perr"):
            st.error(ss[f"{prefix}_perr"])
        for i, d in enumerate(have):
            c1, c2 = st.columns([3, 1], vertical_alignment="center")
            c1.markdown(md(f"✓ **{d.name}** ({PASTE_TYPES.get(d.doc_type, d.doc_type)}, {d.page_count} parts)"))
            c2.button("Remove", key=f"{prefix}_prm_{d.fingerprint[:10]}", on_click=remove_pasted, args=(prefix, i))
    return list(have)


def show_tenk_section(data: bytes, name: str, ups: list, sample: bool):
    """The comparison with the 10-Ks. Returns (history, comparison, readings) for the later sections, or None."""
    st.subheader("Against the 10-Ks")
    readings, pending, docs = tenk_readings(ups, sample)
    if not ups and not sample:
        st.info("Upload the company's 10-Ks on the left (the latest and the one from two years earlier give five "
                "years) to compare your model's actual years with them.")
        sec_pull_here("tenk_cmp", "the latest 10-K and the one from two years earlier, for the comparison.")
        return None
    for rd in readings:
        bad = rd.unverified
        n_st = sum(it.kind in segs.STATEMENT_KINDS for it in rd.items)
        what = f"{len(rd.items) - n_st} segment lines and {n_st} income statement and balance sheet lines read"
        line = (f"{rd.document}: {what}, every number found in its quote and every quote on its page." if not bad
                else f"{rd.document}: {what}; {len(bad)} left out because their quote or number could not be found "
                     "in the 10-K.")
        if not bad and not ups:
            continue                          # all checked: nothing to say
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        with c1:
            if bad:
                note(line, small=True)
            else:
                st.caption(rd.document)
        if ups:
            fp = next(d.fingerprint for d in docs if d.name == rd.document)
            c2.button("Read again", key=f"seg_again_{fp[:12]}", on_click=forget_tenk_reading, args=(fp,),
                      help="Forget the saved reading of this 10-K and read it again through your AI chat.")
    if pending:
        show_tenk_paste(pending)
        if not readings:
            return None
        note("The comparison below uses only the 10-Ks read so far.", small=True)
    h = segs.combine(readings)
    if h.unverified:
        with st.expander(f"Left out: {len(h.unverified)} lines whose quote or number was not found"):
            st.markdown(md("\n".join(f"- {x}" for x in h.unverified)))
    key = tuple(sorted((rd.document, len(rd.items)) for rd in readings))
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
    with st.expander(f"The 10-K numbers by segment ({h.years[0]}-{h.years[-1]}, {h.units})" if h.years else
                     "The 10-K numbers by segment"):
        st.caption("Where two 10-Ks give the same year, the newer one is used.")
        history_table(h)
    return (h, res, readings) if not res.problems else None


STATEMENT_NOTE = """**How the calls are made.** Keep a line separate if it is big (about 5% of revenue, or of total
assets, or more), if its share of revenue moves from year to year, or if a lender needs it on its own: revenue, D&A,
interest, tax, cash, every kind of debt, leases, and the working-capital lines (receivables, payables, inventory).
Add the rest into a related line: small costs that follow revenue, the one-offs (restructuring, transaction costs,
impairments, legal matters) into one special-items line, goodwill with intangibles, and the equity lines. A lean
model is easier to check and to explain."""


LEGEND = ("<span class='chip keep'>Keep as its own line</span><span class='chip into'>+ Add into the line above"
          "</span><span class='chip gone'>Leave out of the projections</span>")


@st.cache_data(show_spinner=False)
def statement_layout(data: bytes, name: str, key: tuple, _readings):
    """key: the readings used. Returns (statements, groups)."""
    st_ = stmts.collect(_readings)
    return st_, stmts.layout(st_, data)


def sec_company_list() -> list:
    """Every company SEC lists (saved to a file for a week by sec_facts)."""
    return sec_facts.companies()


def _mm(x) -> str:
    return "n.a." if x is None else f"{x / 1000:,.0f}"


BUILT_TAG = "built by Credit Wizard"


BUILD_SPINNER = ("Getting the 10-K and 10-Q numbers, statements and debt from SEC EDGAR, and SOFR, the Fed's "
                 "projections and market yields from FRED (the first time for a company this can take a minute)...")


def build_company_model(cik, ticker: str, answers: bool = True, workbook: bool = True):
    """The company's model from its filings (and the Revenue and Cost builds, if made): (b, xlsx bytes, fitted
    model or None, why it couldn't be fitted), or a message saying why nothing could be built. answers: the
    Projection building answers for this company go in (False: the app's own numbers, for the questions)."""
    facts, msg = sec_facts.load(cik, fetch=True, keep=mbuild.KEEP_TAGS)
    if facts is None:
        return msg
    mv, _ = market.load(str(cik).zfill(10), fetch=False)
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
    pb = pb_for_model(b) if answers else None
    if pb is not None:
        pb_into_model(b, *pb)
    fit, why_not, data = None, "", None
    try:
        got = secst.annual(cik, b.years)
        if got is not None and got.statements.of(stmts.IS) and got.statements.of(stmts.BS):
            try:
                stack = debt_stack.read(cik)
            except Exception:                             # noqa: BLE001  (the debt data can't be read)
                stack = None
            fit = model_fit.build(b, got, stmts.layout(got.statements, None), a_, c_, stack=stack)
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
        data = model_fit.workbook(fit) if fit is not None and workbook else None
    except Exception as e:                       # the fitted model failed: the template model instead
        fit, why_not = None, f"({type(e).__name__}: {e})"
    if fit is None and workbook:
        data = mbuild.workbook(b)
    return b, data, fit, why_not


def company_picker(key: str, hint: str = "", label: str = "Company name or ticker"):
    """(ticker, name, cik) of the company typed in, or None (with a message when nothing matches)."""
    sec_hint(f"{key}_query", hint)
    q = st.text_input(label, key=f"{key}_query", placeholder="e.g. XPO or United Rentals")
    if not q.strip():
        return None
    rows = sec_company_list()
    if not rows:
        st.warning("SEC EDGAR's company list could not be reached. Try again in a minute.")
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


def bond_build_box(have_uploads: bool) -> None:
    """Bond function, step 1: build the company's model from its filings and use it as the Base case."""
    if have_uploads:
        st.caption("Your uploaded models are used. Remove them to use a built model instead.")
        return
    st.caption("Builds a full Base case model from the company's 10-Ks and 10-Qs (and your Revenue and Cost builds, "
               "if you made them in the model function), the same model as the Full model export, and uses it "
               "here as your model. It's recommended to build your own: see the Full model export tab.")
    pick = company_picker("bm")
    if pick is None:
        return
    ticker, name, cik = pick
    if st.button(f"Build and use the model for {name}", key="bm_build", type="primary"):
        with st.spinner(BUILD_SPINNER):
            built = build_company_model(cik, ticker)
        if isinstance(built, str):
            st.warning(built)
            return
        b, data, fit, why_not = built
        with st.spinner("Working out the model's numbers, as Excel would (about 20 seconds)..."):
            try:
                values = model_values.calculate(data)
            except Exception as e:                       # noqa: BLE001
                st.warning(f"The model was built but its numbers couldn't be worked out here ({e}). Download it from "
                           "the Full model export tab, open and save it in Excel, and upload it above.")
                return
        ss["bond_built"] = (f"{b.ticker or 'Company'} Base case ({BUILT_TAG}).xlsx", values, data,
                            b.company)
        st.rerun()                                       # the page again, now with the built model loaded
    got = ss.get("bond_built")
    if got:
        st.success(md(f"Using the model built for **{got[3]}** as your Base case."))
        st.download_button("Download it (.xlsx)", got[2], key="bm_download", file_name=got[0],
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if st.button("Stop using it", key="bm_clear"):
            ss.pop("bond_built", None)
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
    if st.button(f"Build the model for {name}", key="mx_build", type="primary"):
        with st.spinner(BUILD_SPINNER):
            built = build_company_model(cik, ticker)
        if isinstance(built, str):
            st.warning(built)
            return
        ss.mx_result = have = (cik, *built)
    if not have:
        st.caption("Press the button: it can take up to a minute the first time, and it can be done for as many "
                   "companies as you like.")
        return
    _, b, data, fit, why_not = have
    st.success(md(f"**{b.company}**: fiscal years {b.years[0][:4]}-{b.last_year} from its 10-Ks, the last twelve "
                  f"months to {b.ltm_end} and projections for {b.last_year + 1}-{b.last_year + 5}."))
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
    st.caption("Excel works out the projections when the file opens (it calculates the interest loop itself). "
               "Inputs are blue, as in the template; change any of them and everything below follows.")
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
               "and the debt, buybacks and dividends from their schedules. As in the template, the actual years are "
               "left blank.")
    return "\n".join(out)


_FIT_WAY = {"revenue_build": "from your Revenue build (Segment analysis tab)", "growth": "grows with revenue growth",
            "cost_build": "from your Cost build", "ppe_schedule": "from the PP&E schedule",
            "debt_schedule": "from the debt and interest schedules", "cash_flow": "last year's cash + the year's cash flow",
            "zero": "zero: a one-off", "flat": "held at last year's amount", "re_roll": "last year + net income − dividends",
            "equity_roll": "last year + stock pay − buybacks", "tax_avg": "the average tax rate of recent years"}


def wrds_upload(key: str, label: str, how: str):
    """An upload box with where-to-get-it directions; the parsed file, or None (with the reason shown)."""
    up = st.file_uploader(label, type=WRDS_TYPES, key=key, help=how)
    st.caption(md(how))
    data, name = (up.getvalue(), up.name) if up is not None else (ss.get(key + "_given") or (None, None))
    if data is None:                                    # *_given: a (bytes, name) pair set by the tests
        return None
    try:
        return wf.read_table(data, name), name
    except wf.FileProblem as e:
        st.warning(md(f"{name}: {e}"))
        return None


IBES_HOW = ("**Where:** WRDS → IBES → IBES Academic → Summary History → Summary Statistics (Non-EPS, "
            "statsum_xepsus). Company: the ticker. Measures: **SAL** (revenue), **EBT** (EBITDA), **EBI** (EBIT). "
            "Fiscal period: annual. Output: .csv or Excel. All amounts are in $ millions.")


# IBES and Markit come from WRDS, which students can't use: their upload boxes stay hidden unless the secret
# WRDS_UPLOADS is set (e.g. WRDS_UPLOADS = "on" once someone with WRDS access can download the files).
WRDS_UPLOADS = bool(keys.secret("WRDS_UPLOADS"))


FORECASTS_FRESH_DAYS = 7          # analysts' forecasts change slowly: a saved copy this recent needs no new request


def forecast_button(cik: str, fetched: str) -> None:
    """Uses one of the day's requests on the shared Alpha Vantage key, only when pressed."""
    left = market.uses_left()
    try:
        age = (dt.date.today() - dt.date.fromisoformat(fetched)).days if fetched else None
    except ValueError:
        age = None
    fresh = age is not None and age < FORECASTS_FRESH_DAYS
    a, b = st.columns([1.4, 3], vertical_alignment="center")
    pressed = a.button("Get analysts' forecasts", key="get_forecasts", disabled=not cik or left == 0 or fresh,
                       help="Uses one of the day's requests on the shared Alpha Vantage key.")
    b.markdown(md(f"**{left} of {market.DAILY_LIMIT} uses left today.** Limited use per day for all users, so be "
                  "careful using it too much." + (f" The saved forecasts are under {FORECASTS_FRESH_DAYS} days old: "
                                                  "no need to use one." if fresh else "")))
    if pressed:
        with st.spinner("Getting the analysts' forecasts..."):
            _, _, _, msg = market.load_estimates(cik, fetch=True)
        ss.forecast_msg = msg
        st.rerun()


ANALYSTS_INTRO = ("What Wall Street's analysts expect, next to your projections: revenue and earnings per share "
                  "(EPS) for each year and the coming quarters, where the estimates are heading, how much analysts "
                  "disagree, and the net income their EPS implies. Projections well above the consensus need a "
                  "reason; well below it may be too cautious.")


def model_lines(m) -> tuple:
    """({year: revenue $mm}, {year: net income $mm}) of a team model's projected years."""
    rev, ni = {}, {}
    for pp in (m.projected if m else []):
        for key, out in (("revenue", rev), ("net_income", ni)):
            v = m.value(key, pp.key) if m.lines.get(key) else None
            if v is not None:
                out[pp.year] = v / 1000.0
    return rev, ni


def build_lines() -> dict:
    """{year: revenue $mm} from the Revenue build when it has been made this visit (no model needed)."""
    a = ss.get("export_rev_build")
    if a is None:
        return {}
    k = 1 / 1000.0 if "thousand" in str(a.units).lower() or "000" in str(a.units) else 1.0
    return {y: a.total[y] * k for y in a.projected if a.total.get(y) is not None}


def analysts_company() -> tuple:
    """(cik, name) of the company the forecasts are for: the one pulled from SEC, else the model's own company."""
    core = ss.get("sec_core") or {}
    if core.get("cik"):
        return str(core["cik"]), core.get("ticker") or core.get("name", "")
    for name in (ss.get("sec_ticker"), ss.get("analysts_company_name"),
                 "XPO" if ss.get("review_sample") or ss.get("seg_sample") else ""):
        if name:
            found = dh.lookup_sic(name, online=False) or dh.lookup_sic(name)
            if found:
                return str(found["cik"]), name
    return "", ""


def show_analysts(ours_rev: dict, ours_ni: dict, ours_label: str, models_for_ibes=None) -> None:
    """The analysts' forecasts against the projections: every figure the free source gives."""
    st.markdown("#### Analysts' forecasts")
    st.caption(ANALYSTS_INTRO)
    cik, name = analysts_company()
    if not cik:
        note("Pick the company in an SEC box on the left (or upload its model) to see the analysts' forecasts.",
             small=True)
        return
    fc, ticker, fetched, msg = market.load_estimates(cik)
    if keys.secret(keys.ALPHA_VANTAGE):
        forecast_button(cik, fetched)
    if ss.get("forecast_msg"):
        st.warning(md(ss.pop("forecast_msg")))
    hit = market.saved_estimates(cik)
    ests = analysts.parse(hit.get("raw"))
    ys = [e for e in analysts.years(ests) if e.revenue or e.eps is not None]
    if not ys:
        note(msg or "No forecasts for this company.", small=True)
        return
    cols = [e.label for e in ys]

    def money_(v):
        return C(f"${v:,.0f}mm" if v else "n.a.")

    def diff(ours, cons):
        if ours is None or not cons:
            return C("n.a.")
        d = ours / cons - 1
        return C(f"{d * 100:+.1f}%", flags.RED if abs(d) > 0.10 else "")
    # 1. revenue and EPS
    rows = [R("Revenue: consensus (average)", [money_(e.revenue) for e in ys]),
            R("Range (lowest to highest analyst)",
              [C(f"${e.revenue_low:,.0f}-{e.revenue_high:,.0f}mm" if e.revenue_low and e.revenue_high else "n.a.")
               for e in ys]),
            R("Analysts", [C(str(e.revenue_analysts or "n.a.")) for e in ys])]
    if ours_rev:
        rows += [R(f"Revenue: {ours_label}", [money_(ours_rev.get(e.year)) for e in ys]),
                 R("Difference", [diff(ours_rev.get(e.year), e.revenue) for e in ys], cls="total")]
    g = analysts.growth(ests)
    ours_g = {y: ours_rev[y] / ours_rev[y - 1] - 1 for y in ours_rev if y - 1 in ours_rev and ours_rev[y - 1]}
    if g:
        rows.append(R("Revenue growth: consensus", [C(f"{g[e.year]:+.1%}" if e.year in g else "n.a.") for e in ys]))
        if ours_g:
            rows.append(R(f"Revenue growth: {ours_label}",
                          [C(f"{ours_g[e.year]:+.1%}" if e.year in ours_g else "n.a.") for e in ys]))
    rows += [R("EPS: consensus (average)", [C(f"${e.eps:.2f}" if e.eps is not None else "n.a.") for e in ys]),
             R("EPS range", [C(f"${e.eps_low:.2f}-{e.eps_high:.2f}" if e.eps_low is not None and e.eps_high
                               is not None else "n.a.") for e in ys]),
             R("EPS analysts", [C(str(e.eps_analysts or "n.a.")) for e in ys]),
             R("How much analysts disagree (range ÷ average)",
               [C("revenue " + (f"{e.spread('revenue'):.0%}" if e.spread("revenue") is not None else "n.a.")
                  + ", EPS " + (f"{e.spread('eps'):.0%}" if e.spread("eps") is not None else "n.a."),
                  flags.RED if max(e.spread("revenue") or 0, e.spread("eps") or 0) > analysts.WIDE else "")
                for e in ys])]
    shares = (hit.get("shares") or 0) / 1e6
    if shares:
        ni = {e.year: analysts.implied_net_income(e, shares) for e in ys}
        rows.append(R("Net income the EPS implies (worked out)", [money_(ni[e.year]) for e in ys],
                      hover=f"EPS × {shares:,.1f}mm shares outstanding ({hit.get('shares_form', 'filing')} cover, "
                            f"{hit.get('shares_date', '')}), as the app works it out."))
        rows.append(R("Net margin the consensus implies", [C(f"{ni[e.year] / e.revenue:.1%}" if ni[e.year] and
                                                            e.revenue else "n.a.") for e in ys]))
        if ours_ni:
            rows += [R(f"Net income: {ours_label}", [money_(ours_ni.get(e.year)) for e in ys]),
                     R("Difference ", [diff(ours_ni.get(e.year), ni[e.year]) for e in ys], cls="total")]
    table(cols, rows, first="Fiscal year")
    red = any(e.year in ours_rev and e.revenue and abs(ours_rev[e.year] / e.revenue - 1) > 0.10 for e in ys)
    lines = [("Red: more than 10% away from the consensus. Check the assumptions behind those years."
              if red else "Your revenue is within 10% of the consensus in every year both cover.") if ours_rev
             else "Upload your model (or make the Revenue build) to compare your projections.",
             analysts.growth_reading(g, ours_g), analysts.spread_reading(ests)]
    bullets([x for x in lines if x])
    # 2. where the estimates are heading
    trend = [e for e in ys if any(e.eps_ago.get(d) is not None for d in analysts.AGO)]
    if trend:
        st.markdown("**Where the estimates are heading (EPS)**")
        rows = [R(f"Change on {d} days ago", [C(f"{e.change(d):+.1%}" if e.change(d) is not None else "n.a.",
                                                 flags.RED if (e.change(d) or 0) < -0.02 else "") for e in trend])
                for d in analysts.AGO]
        rows += [R("Analysts raising / cutting, last 7 days", [C(f"{e.up[7]} / {e.down[7]}") for e in trend]),
                 R("Analysts raising / cutting, last 30 days", [C(f"{e.up[30]} / {e.down[30]}") for e in trend])]
        table([e.label for e in trend], rows, first="Fiscal year")
        t = analysts.trend_reading(ests)
        if t:
            bullets([t])
    # 3. the coming quarters
    qs = analysts.quarters(ests, dt.date.today().isoformat())[:4]
    if qs:
        st.markdown("**The coming quarters**")
        table([q.label for q in qs],
              [R("Revenue: consensus", [money_(q.revenue) for q in qs]),
               R("EPS: consensus", [C(f"${q.eps:.2f}" if q.eps is not None else "n.a.") for q in qs]),
               R("Analysts (revenue / EPS)", [C(f"{q.revenue_analysts or '?'} / {q.eps_analysts or '?'}")
                                              for q in qs])], first="Quarter")
        note("The next earnings release is the first check on these: a miss on the coming quarter usually moves "
             "the yearly estimates too.", small=True)
    note("The free source gives revenue and earnings-per-share forecasts, not EBITDA, capex or cash flow.",
         small=True)
    st.caption(md(f"Source: analysts' estimates from Alpha Vantage ({ticker or name}), saved {fetched or 'n.a.'}."))
    if WRDS_UPLOADS and models_for_ibes:
        show_ibes(models_for_ibes)


def show_consensus(models, terms) -> None:
    """The bond function points to the Projections tab, where the forecasts now sit."""
    note("Analysts' forecasts: see the Projections tab of *Build and Improve the Model*, next to the "
         "projections they check.", small=True)


def show_ibes(models) -> None:
    st.markdown("**IBES consensus (from WRDS), with EBITDA**")
    got = wrds_upload("ibes_file", "Upload the IBES consensus file", IBES_HOW)
    if got is None:
        return
    df, name = got
    try:
        f = wf.read_ibes(df)
    except wf.FileProblem as e:
        st.warning(md(f"{name}: {e}"))
        return
    m = models[0] if models else None
    proj = [pp for pp in m.projected] if m else []
    years = sorted({y for v in f.values.values() for y in v})
    rows = []
    for measure, keys_ in (("Revenue", ("revenue",)), ("EBITDA", ("adj_ebitda", "ebitda")), ("EBIT", ())):
        cons = f.values.get(measure)
        if not cons:
            continue
        key = next((k for k in keys_ if m and m.lines.get(k)), None)
        ours = {pp.year: m.value(key, pp.key) / 1000.0 for pp in proj if key and m.value(key, pp.key) is not None}
        n = max((c.analysts or 0) for c in cons.values())
        rows.append(R(f"{measure}: consensus (median)", [C(f"${cons[y].median:,.0f}mm" if y in cons else "n.a.",
                                                            hover=(f"{cons[y].analysts or '?'} analysts, as of "
                                                                   f"{cons[y].as_of}; range ${cons[y].low or 0:,.0f}"
                                                                   f"-{cons[y].high or 0:,.0f}mm") if y in cons
                                                            else "") for y in years],
                      hover=f"Up to {n} analysts."))
        if ours:
            label = {"adj_ebitda": "Adjusted EBITDA", "ebitda": "EBITDA", "revenue": "Revenue"}[key]
            rows.append(R(f"{measure}: your base case ({label})",
                          [C(f"${ours[y]:,.0f}mm" if y in ours else "n.a.") for y in years]))
            rows.append(R("Difference", [C("n.a." if y not in ours or y not in cons or not cons[y].median else
                                           f"{(ours[y] / cons[y].median - 1) * 100:+.1f}%",
                                           flags.RED if y in ours and y in cons and cons[y].median and
                                           abs(ours[y] / cons[y].median - 1) > 0.10 else "") for y in years],
                          cls="total"))
    if not rows:
        st.warning("The file has no revenue or EBITDA forecasts for these years.")
        return
    table([str(y) for y in years], rows, first="Fiscal year")
    big = [r for r in rows if r["label"] == "Difference" and any(c.get("color") for c in r["cells"])]
    note(("Red: more than 10% away from the consensus. Check the assumptions behind those years." if big else
          "Your base case is within 10% of the consensus in every year shown.") +
         " IBES EBITDA follows each analyst's own definition, closer to reported than adjusted EBITDA.", small=True)
    st.caption(f"Source: IBES Summary History via WRDS ({name}){', ' + f.company if f.company else ''}.")


def show_modeling_function() -> None:
    """The second function: checks on the team's model. Suggestions only; the model is never changed."""
    prepare_saved()
    with st.sidebar:
        st.header("1. Your Model")
        up = st.file_uploader("Upload your model (.xlsx)", type=["xlsx"], key="review_upload")
        if up is None and saved("model"):
            up = saved("model")[0]
            using_saved([up])
        st.checkbox("Use the XPO sample model", key="review_sample", disabled=up is not None,
                    help="To try the checks. Ignored when you upload your own file.")
        st.header("2. The Company's 10-Ks")
        tenks = st.file_uploader("Upload the 10-Ks (.pdf)", type=["pdf"], accept_multiple_files=True,
                                 key="seg_upload")
        pulled = edgar_box("mr", st)
        if not tenks and pulled.get("tenks"):
            tenks = pulled["tenks"]
        elif not tenks:
            tenks = saved("tenks")
            using_saved(tenks)
        st.checkbox("Use the XPO sample 10-Ks (2025 and 2023)", key="seg_sample", disabled=bool(tenks),
                    help="Readings of XPO's 2025 and 2023 10-Ks, already checked, to try the comparison.")
        st.caption("The latest 10-K and the one from two years earlier give five years.")
        st.header("3. Management's Guidance")
        guides = st.file_uploader("Upload the earnings call transcript, investor presentation and 10-Q (.pdf)",
                                  type=["pdf"], accept_multiple_files=True, key="gd_upload")
        if not guides:
            guides = saved("guidance")
            using_saved(guides)
        guides = (guides or []) + paste_box("gd", st) + (pulled.get("guides") or [])
        st.checkbox("Use the XPO sample (Q3 2026 call, presentation and 10-Q)", key="gd_sample",
                    disabled=bool(guides), help="Readings of XPO's Q3 2026 documents, already checked.")
        guides = with_outlook(guides, tenks or [], bool(ss.get("gd_sample")))
        st.caption("The most recent ones: guidance changes every quarter.")
        one_file_box()                   # Milestone 19 A: the 10-Ks' and guidance files in one
        saved_companies_box()
    if up is not None:
        data, name = up.getvalue(), up.name
    elif ss.get("review_sample") and SAMPLE_MODEL.exists():
        data, name = SAMPLE_MODEL.read_bytes(), SAMPLE_MODEL.name
    else:
        data, name = None, None
    with st.container(key="model_tabs"):
        home_tab, check_tab, proj_tab, rev_tab, cost_tab, pb_tab, export_tab = st.tabs(list(MODEL_TABS))
    with st.container(key="model_tab_script"):
        st.iframe(MODEL_TAB_SCRIPT, height=1)
    with home_tab:                           # what the function does and how to start: there with or without uploads
        st.markdown(MODEL_PURPOSE)
        documents_needed()
        st.divider()
        st.markdown(MODEL_STEPS)
    if data is None and not tenks and not ss.get("seg_sample"):
        with check_tab:
            st.info("Upload your model on the left to see the suggestions, or the company's 10-Ks for the segment "
                    "analysis. No model yet? The Full model export tab builds a full one from the company's filings. "
                    "The Home tab explains each tab and the steps.")
        for tab, k in ((proj_tab, "nomodel_proj"), (rev_tab, "nomodel_rev"), (cost_tab, "nomodel_cost")):
            with tab:
                st.info("Upload your model or the company's 10-Ks on the left first.")
                sec_pull_here(k, "the company's 10-Ks, latest 10-Q and earnings release.")
        with proj_tab:
            with st.container(border=True):
                show_analysts({}, {}, "")
        with pb_tab:
            st.markdown(md(PB_INTRO))
            st.info("Upload the company's 10-Ks on the left (or tick the XPO sample) and read them in the first tab: "
                    "the questions are made from them.")
            sec_pull_here("nomodel_pb", "the 10-Ks the questions are made from.")
        with export_tab:
            show_export_tab()
        return
    with pb_tab:
        show_pb_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with rev_tab:
        show_segment_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with cost_tab:
        show_cost_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with export_tab:
        show_export_tab("XPO" if ss.get("review_sample") or ss.get("seg_sample") else "")
    if data is None:
        with proj_tab:
            with st.container(border=True):
                show_analysts(build_lines(), {}, "your Revenue build")
        for tab in (check_tab, proj_tab):
            with tab:
                st.info("This tab checks your own model against the filings, so it needs your model (upload it on "
                        "the left). No model yet? The Revenue build and Cost build tabs need only the 10-Ks, and the "
                        "Full model export tab builds the full model from the company's filings (the bond function can "
                        "use it too).")
        return
    with st.spinner("Checking the model..."):
        res = review_model(data, name)
    with check_tab:
        with st.container(border=True):
            show_findings(res)                # errors in the model first
        with st.container(border=True):
            got = show_tenk_section(data, name, tenks or [], bool(ss.get("seg_sample")))
        with st.container(border=True):
            show_statement_section(data, name, got, "layout")
    with proj_tab:
        with st.container(border=True):
            show_statement_section(data, name, got, "howto")
        with st.container(border=True):
            show_guidance_section(data, name, got, res, guides or [], bool(ss.get("gd_sample")))
        with st.container(border=True):
            try:
                m = load_model_bytes(name, data)
            except Exception as e:                  # noqa: BLE001  (a model the loader can't read: no comparison)
                ss["analysts_model_problem"] = f"{type(e).__name__}: {e}"
                m = None
            rev_, ni_ = model_lines(m)
            show_analysts(rev_, ni_, "your model", [m] if m else None)


INTRO = ROOT / "assets" / "intro.html"
