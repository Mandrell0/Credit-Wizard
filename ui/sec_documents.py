"""Credit Wizard screens: the two functions' names, 10-K and SEC EDGAR documents.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# ============================================================ which function (Milestone 9)
BOND_FUNCTION, MODEL_FUNCTION = "Interpret the Results", "Build and Improve the Model"
SAMPLE_MODEL = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"

MODEL_PURPOSE = """**Function's Purpose:**

A credit call is only as good as the model behind it. This function puts your team's model next to the
company's own filings and management's guidance, and lists what to fix, what to combine and how to project each
line, so every actual year matches what the company reported and every projection can be defended. Each
suggestion names the tab and cells, what looks wrong and a suggested fix.
It never changes your model. **No model yet?** The Full Model Export tab builds a full one from the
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

*Revenue Build*
- Each segment's revenue built from **volume × price** where the 10-Ks give both (otherwise from the growth of
  each piece they report), started from history and management's guidance, with a sentence on what each segment
  does. Change any input, switch to the downside case or a simpler version, and hover over a line for what it
  is and how it is projected.

*Cost Build*
- Each segment's costs line by line as the 10-K reports them (salaries from wage inflation and volume, other
  costs as a share of revenue), adding up to each segment's adjusted EBITDA, margin and operating ratio.
- Download the revenue and cost builds as an Excel file to bring into your model, or let the Full Model Export
  build them into a full model.

*Full Model Export*
- A full model in CREDIT's underwriting template, fitted to any US-listed company: its own 10-K lines, five years
  from its 10-Ks, the last twelve months from its latest 10-Q, a cash flow statement built from them, and projections until
  the bond matures, with the reason for each (SOFR from the Fed's projections, the debt's own rates from the 10-K).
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
- **Your model** (.xlsx), for the Model Check and Projections tabs. No model yet? The Revenue Build, Cost Build and
  Full Model Export tabs work without one: the export builds the full model from the company's filings.

To compare the model with the company's numbers (optional, but most of the checks need them):
- **The 10-Ks**: the latest and the one from two years before, for five years of numbers.
- **The latest earnings call transcript**: management's guidance.
- **The latest investor presentation**: management's targets.
- **The latest 10-Q**: the newest quarter and any updated outlook."""

DOCS_POSITION = """**Monitor a Position**

Needed:
- **The holdings sheet** (.csv or .xlsx): one row per bond (download the template on the left). The example
  portfolio works without one.

Optional:
- **A price file** with dates (Bloomberg, TRACE through WRDS or a broker sheet), for returns over time.
- **Your pitch deck and pitch report**, and **the new quarter's** earnings call transcript, investor presentation
  and 10-Q or 10-K, for a bond's quarterly report.
- **Your holdings file** (.json, saved from the Home tab of Interpret the Results), to check each bond against
  its pitch."""


MODEL_STEPS = """**Follow the steps on the left-hand side:**

Saved this company before? Go straight to step 5.

1. **Your model:** upload your model file (.xlsx). No model yet? Skip it: the Revenue Build, Cost Build and
   Full Model Export tabs work from the documents alone, and the export builds the full model.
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
     above fills itself with its documents, already read, in all three functions, so you can skip steps 1 to 4.
     A file you upload yourself is used instead of the saved one.
   - **To save a new company:** once its documents are uploaded, open **Save my uploads for next time**, type
     the company's name and press **Save**. What your AI chat reads later is added to it on its own. Everyone
     using the app can then load it from the list.

To try the app first, tick **Use the XPO sample model**, **Use the XPO sample 10-Ks** and **Use the XPO sample
(Q3 2026 call, presentation and 10-Q)**."""


def documents_needed() -> None:
    """The three functions' documents, side by side, on the start page."""
    st.markdown("**The documents each function needs**")
    left, mid, right = st.columns(3)
    with left.container(border=True):
        st.markdown(DOCS_MODEL)
    with mid.container(border=True):
        st.markdown(DOCS_BOND)
    with right.container(border=True):
        st.markdown(DOCS_POSITION)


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
            c1.download_button("(1) Download this 10-K's file", text, key=f"seg_dl_{tag}", mime="text/plain",
                               file_name=f"{Path(d.name).stem}_segments_for_ai.txt")
            c1.caption(f"{len(segs.relevant_pages(d))} pages, about {len(text) // 4:,} tokens. (2) Attach it, with "
                       "the other files, in one new conversation.")
            c2.text_area("(3) Paste the AI's answer for this 10-K here, then press Ctrl + Enter", key=f"seg_paste_{tag}", height=110,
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
        st.caption("For an earnings call transcript or investor presentation you can only read online: select all "
                   "its text on the web page (Ctrl+A), copy it and paste it here. It is split into numbered parts "
                   "that work like pages, and every quote is checked against its part.")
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
        if have:
            st.caption("To keep it for next time: Saved Companies, Save my uploads (at the end of the left column).")
    return every


# ----------------------------------------------------------------------------------------------- SEC EDGAR
EDGAR_HELP = ("Public filers only (every CREDIT bond is a 144A of an SEC filer). The app takes the latest 10-K, the "
              "10-K from two years earlier (together five years of numbers), the latest 10-Q, and the latest "
              "earnings release and investor presentation (when the company files it) straight from SEC EDGAR, "
              "with their page numbers, so nothing has to be downloaded.")


EDGAR_PREFIXES = ("mr", "slide")     # the SEC boxes for the core filings: they all share one pull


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
           "guide_notes": got.get("guide_notes") or [],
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
        docs = [sec_filings.fetch_document(cik, f, ticker or name) for f in sec_filings.core(fs)]
    except (sec_filings.SecError, docs_engine.DocumentError) as e:
        _set_core({"error": str(e)})
        return
    if not docs:
        _set_core({"error": f"SEC lists no 10-K for {name} in the last five years."})
        return
    sec_remember(pick)
    try:            # the latest earnings release and investor presentation (8-K exhibits 99.x) join the 10-Q
        extra, notes = sec_filings.guidance_documents(cik, fs, ticker or name)
    except (sec_filings.SecError, docs_engine.DocumentError, ValueError) as e:
        extra, notes = [], [f"The earnings release could not be pulled ({e})."]
    _set_core({"cik": int(cik), "ticker": ticker, "name": name, "since": since,
                             "tenks": [d for d in docs if d.doc_type == "10k"],
                             "guides": [d for d in docs if d.doc_type == "10q"] + extra, "eightks": [],
                             "guide_notes": notes + ["Earnings call transcripts are not filed with SEC: upload or "
                                                     "paste them."],
                             "eight_list": [f for f in fs if f.form.startswith("8-K")]})


def edgar_box(prefix: str, where) -> dict:
    """Pull from SEC EDGAR, and the five-year look back. Returns what was pulled: {"tenks", "guides" (the 10-Q),
    "eightks", "lookback"}."""
    got = edgar_state(prefix)
    with where.container(border=True):
        st.markdown("**Or pull them from SEC EDGAR** (no download needed)")
        st.caption(EDGAR_HELP)
        sec_hint(f"{prefix}_edgar_q")
        q = st.text_input("Ticker or company name", key=f"{prefix}_edgar_q", placeholder="e.g. XPO")
        if q.strip():
            rows = sec_company_list()
            hits = sec_facts.find(q, rows)
            if not hits:
                st.caption(sec_miss(rows))
            else:
                pick = st.selectbox("Company", hits, format_func=lambda r: f"{r[0]}: {r[1]}",
                                    key=f"{prefix}_edgar_pick")
                if st.button("Pull the 10-Ks, the latest 10-Q and earnings release", key=f"{prefix}_edgar_go"):
                    with st.spinner("Reading the filings from SEC EDGAR: about 20 seconds the first time..."):
                        edgar_pull(prefix, pick)
                    got = edgar_state(prefix)
        if got.get("error"):
            st.error(got["error"])
        if got.get("cik"):
            st.caption(md((f"Loaded with the saved company {got['from_saved']}" if got.get("from_saved") else
                           f"Pulled for {got.get('ticker') or got.get('name')}")
                          + ": used everywhere in the app that reads the company's filings."
                          + (" To get newer filings, pull them again and press Save." if got.get("from_saved") else "")))
        for d in got.get("tenks", []) + got.get("guides", []) + got.get("eightks", []):
            st.markdown(md(f"✓ **{d.name}** ({d.page_count} pages)"))
        for n in got.get("guide_notes", []):
            st.caption(md(n))
        if got.get("cik"):
            lookback_box(prefix, got)
    return got


def lookback_box(prefix: str, got: dict) -> None:
    """The five-year look back: the AI lists deals, refinancings, rating changes and plans with a source each, and
    picks the 8-Ks that hold the evidence; the app pulls them from SEC EDGAR."""
    eight = got.get("eight_list") or []
    with st.expander("Five-year look back: deals, refinancings, rating changes and plans", expanded=False):
        st.caption("A fast pass in your AI chat with web search on: it lists what happened since "
                   f"{got['since']}, each with a source, and picks the 8-Ks that prove it. The app then pulls those "
                   "8-Ks from SEC and gives them to the slide writer like any other filing. The AI's list is a lead, "
                   "not a fact: the slides quote the filings.")
        st.markdown("**Step 1.** Copy this into your AI of choice with web search on (Claude preferred):")
        st.code(lookback.build_prompt(got["name"], got["ticker"], got["since"], eight), language=None,
                wrap_lines=True, height=160)
        reply = st.text_area("**Step 2.** Paste the AI's reply here, then press Ctrl + Enter", key=f"{prefix}_lb_reply_{got['cik']}",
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
        chosen = st.multiselect("**Step 3.** The 8-Ks to pull (the AI's picks, or the deal and new-debt 8-Ks "
                                "until it answers)", list(by_acc), default=[a for a in default if a in by_acc],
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
SEC_DEBT_HELP = ("The app reads the exhibit index of the company's latest 10-K (Item 15: every agreement still in "
                 "force, linked to where it was filed), and of the 10-Qs filed since, and lists each indenture and "
                 "credit agreement with its amendments. Tick the ones to read; they go through the same AI-chat "
                 "reading as uploaded files, with their printed page numbers.")


def sec_debt_state() -> dict:
    return ss.setdefault("bd_sec", {})


def sec_debt_find(pick: tuple) -> None:
    """The latest 10-K's (and later 10-Qs') debt exhibits and the latest 10-Q of the company picked."""
    ticker, name, cik = pick
    try:
        found = sec_filings.debt_documents(cik)
    except (sec_filings.SecError, ValueError) as e:
        ss["bd_sec"] = {"error": str(e)}
        return
    if found.tenk is None:
        ss["bd_sec"] = {"error": f"SEC lists no 10-K for {name}, so there is no exhibit index to read."}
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
            notes.append(f"Ex. {ref.get('number', ref.get('form', '?'))}: {e}")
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
        st.markdown("**Or get them from SEC** (no download needed)")
        st.caption(SEC_DEBT_HELP)
        sec_hint("bd_sec_q", ss.get("bond_company_hint", ""))
        q = st.text_input("Ticker or company name", key="bd_sec_q", placeholder="e.g. XPO")
        if q.strip():
            rows = sec_company_list()
            hits = sec_facts.find(q, rows)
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
            st.caption(md(f"From the exhibit index of the {found.tenk.label()}. Indentures, credit agreements and "
                          "their amendments are ticked."))
            refs = []
            if found.tenq is not None and st.checkbox(f"Latest 10-Q: {found.tenq.label()}", value=True,
                                                      key=f"bd_sec_tick_q_{found.tenq.acc}"):
                refs.append(sec_filings.ref_filing(found.tenq, got["cik"]))
            debt = [e for e in found.exhibits if e.debt]
            other = [e for e in found.exhibits if not e.debt]
            if not debt:
                st.caption("No indenture or credit agreement is listed in the exhibit index.")
            show_other = bool(other) and st.toggle(f"Also list the other {len(other)} exhibits 4.x and 10.x",
                                                   key="bd_sec_other")
            for e in debt + (other if show_other else []):
                where = "" if e.source.startswith("10-K") else f" [{e.source}]"
                label = e.label() + where + ("" if e.linked else " (no link: download it from SEC)")
                if st.checkbox(md(label), value=e.debt and e.linked, key=_tick_key(e), disabled=not e.linked,
                               help=e.description):
                    refs.append(sec_filings.ref_exhibit(e))
            if st.button(f"Pull the {len(refs)} ticked document{'s' if len(refs) != 1 else ''}", key="bd_sec_go",
                         disabled=not refs, type="primary"):
                with st.spinner("Reading the documents from SEC EDGAR (big agreements take a few seconds each "
                                "the first time)..."):
                    sec_debt_pull(refs, got)
                got.pop("from_saved", None)
        for d in got.get("docs", []):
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
    st.subheader("Against the 10-Ks")
    readings, pending, docs = tenk_readings(ups, sample)
    if not ups and not sample:
        got = sec_numbers(data)
        if got is None:
            st.info("Upload the company's 10-Ks on the left (the latest and the one from two years earlier give five "
                    "years) to compare your model's actual years with them. With the company's ticker at the top of the model "
                    "(as in the template), the app uses the numbers SEC publishes instead.")
            sec_pull_here("tenk_cmp", "the latest 10-K and the one from two years earlier, for the comparison.")
            return None
        who, st_ = got
        st.caption(md(f"Compared with **{who}**'s income statement and balance sheet as SEC publishes them with each 10-K. "
                      "Upload the 10-Ks on the left to check the segment numbers too."))
        return _tenk_results(data, name, ("SEC", who, tuple(st_.years), len(st_.lines)), sec_history.history(st_, who), st_)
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


def _tenk_results(data: bytes, name: str, key: tuple, h, readings):
    """The comparison itself. readings: the 10-Ks read, or the Statements from SEC."""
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
        return (h, res, readings) if not res.problems else None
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
            out.append(f"<td class='num'>{tip(esc(_num(ln.values[y])), doc + (f', p.{page}: ' if page else ': ') + chr(34) + quote + chr(34), right=True)}</td>")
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
        st.info(("This needs the 10-K numbers in the Model Check and Consolidations tab first" if howto else
                 "This needs the 10-K numbers above first") + ": the income statement and balance sheet come from the "
                "same place.")
        return
    readings = got[2]
    sec = isinstance(readings, stmts.Statements)
    if not sec and not any(it.kind in segs.STATEMENT_KINDS and it.checked for rd in readings for it in rd.items):
        st.info("The 10-K readings have no income statement or balance sheet lines. Press **Read again** next to a "
                "10-K above and read it with the new file: it now includes those pages.")
        return
    key = ("SEC", name, tuple(readings.years), len(readings.lines)) if sec else \
        tuple(sorted((rd.document, len(rd.items)) for rd in readings))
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
            c1.download_button("(1) Download this document's file", text, key=f"gd_dl_{tag}", mime="text/plain",
                               file_name=f"{Path(d.name).stem}_guidance_for_ai.txt")
            c1.caption(f"{len(guide_engine.relevant_pages(d))} pages, about {len(text) // 4:,} tokens. (2) Attach it, "
                       "with the other files, in one new conversation.")
            c2.text_area("(3) Paste the AI's answer for this document here, then press Ctrl + Enter", key=f"gd_paste_{tag}", height=110,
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
    cw_chart(chart.properties(height=260), width="stretch")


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
    if not sbuild.buildable(h):
        st.warning(f"The {what} needs each segment's revenue, and none could be used from these 10-Ks"
                   + (f": {len(h.unverified)} numbers were left out because they or their quote were not found in the "
                      "10-K. In the Model Check and Consolidations tab, press Read again next to each 10-K and paste a "
                      "new reply from your AI chat." if h.unverified else
                      ": the AI's reply has segment names but no revenue for them. In the Model Check and "
                      "Consolidations tab, press Read again next to each 10-K and paste a new reply."))
        if h.unverified:
            with st.expander(f"Left out: {len(h.unverified)} lines"):
                st.markdown(md("\n".join(f"- {x}" for x in h.unverified)))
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
