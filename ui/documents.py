"""The documents: the saved terms, the documents checklist, SEC EDGAR pulls, saved companies, reading the deal
documents with an AI chat (the free route), the sidebar's document, reading and company boxes, the terms table and
the Review box.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


# ============================================================ terms bundles
# A "bundle" holds everything loaded about one company:
#   terms (covenants, baskets, notes), capital_structure (10-Q debt), recovery (S&P inputs)

def fixture_prefixes() -> list:
    return sorted(p.name[: -len("_terms.json")] for p in FIXTURES.glob("*_terms.json"))


def load_fixture_bundle(prefix: str) -> dict:
    return {
        "terms": json.loads((FIXTURES / f"{prefix}_terms.json").read_text(encoding="utf-8")),
        "capital_structure": json.loads((FIXTURES / f"{prefix}_capital_structure.json").read_text(encoding="utf-8")),
        "recovery": json.loads((FIXTURES / f"{prefix}_sp_recovery.json").read_text(encoding="utf-8")),
    }


def set_base_bundle(bundle: dict) -> None:
    ss.base_bundle = bundle
    ss.bundle_version = ss.get("bundle_version", 0) + 1


# ======================================================= documents checklist
# (type, name, words that identify it in a file name, why it helps)
# The only documents the analysis reads. A term loan agreement is needed only if the company has a term loan.
REQUIRED_DOCS = [
    ("indenture", "Bond indenture", ("indenture",), "Our bond's covenants, baskets and definitions."),
    ("revolver", "Revolver credit agreement", ("revolver", "revolving", "credit agreement"),
     "The banks' maintenance covenants and the revolver's size."),
    ("term_loan", "Term loan credit agreement (only if the company has one)", ("term loan", "tla", "tlb"),
     "Bank covenants and the term loan's terms. Skip it if the company has no term loan."),
    ("10q", "Most recent 10-Q", ("10-q", "10q"), "Today's debt, cash and latest quarter."),
]


IF_ANY = {"term_loan"}            # not counted as missing


def documents_on_file(bundle: dict) -> set:
    """Document types behind the loaded terms, by a 'type' field or by words in the name."""
    found = set()
    docs = list((bundle.get("terms", {}).get("documents") or {}).items())
    src = (bundle.get("recovery") or {}).get("source") or {}
    if src.get("document"):
        docs.append(("rating", {"type": "rating", "short_name": src["document"]}))
    for key, d in docs:
        if d.get("type"):
            found.add(d["type"])
            continue
        text = " ".join(str(x) for x in (key, d.get("short_name", ""), d.get("file", ""))).lower()
        for t, _, words, _ in REQUIRED_DOCS:
            if any(w in text for w in words):
                found.add(t)
                break
    return found


def documents_checklist(bundle: dict, uploaded: set = frozenset()) -> None:
    have = documents_on_file(bundle) | set(uploaded)

    def items(lst):
        return "".join(
            f"<li class='{'have' if t in have else 'miss'}' title='{html.escape(why, quote=True)}'>"
            f"<span class='mk'>{'✓' if t in have else '○'}</span>{html.escape(name)}</li>" for t, name, _, why in lst)
    st.markdown("<div class='docs'><div class='dh'>Needed</div><ul>" + items(REQUIRED_DOCS) + "</ul></div>",
                unsafe_allow_html=True)
    missing = [n for t, n, _, _ in REQUIRED_DOCS if t not in have and t not in IF_ANY]
    if missing:
        st.caption("Missing required: " + ", ".join(missing) + ". Results that need them may be incomplete.")
    else:
        st.caption("✓ = behind the terms in use, or uploaded. Hover a document to see why it helps.")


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
            hits = sec_facts.find(q, sec_company_list())
            if not hits:
                st.caption("No SEC filer by that ticker or name.")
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
            st.caption(md(f"Pulled for {got.get('ticker') or got.get('name')}: used everywhere in the app that "
                          "reads the company's filings."))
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
        reply = st.text_area("**Step 2.** Paste the AI's reply here", key=f"{prefix}_lb_reply", height=100)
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
            hits = sec_facts.find(q, sec_company_list())
            if not hits:
                st.caption("No SEC filer by that ticker or name.")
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
    return f"{n} document{'s' if n != 1 else ''} of {rec.get('ticker') or rec.get('name') or 'the company'}" if rec \
        else "none"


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


def _restore_readings(company: str, kinds: dict) -> None:
    """Copy the company's saved readings into the app's reading folders, so its documents count as read."""
    for name in kinds.get(saved_docs.READINGS, []):
        prefix, _, file = name.partition("__")
        folder = {"extract": EXTRACT_CACHE, "seg": SEG_CACHE}.get(prefix)
        if folder is None or (folder / file).exists():
            continue
        try:
            data = _saved_file(company, saved_docs.READINGS, name, ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR))
        except Exception:                     # noqa: BLE001  (see saved_store)
            return
        folder.mkdir(parents=True, exist_ok=True)
        (folder / file).write_bytes(data)


def _sync_readings(company: str, kinds: dict) -> None:
    """Readings made since the company was saved (e.g. its 10-Ks read through the AI chat) are saved with it."""
    datas = [f.data for k in saved_docs.KINDS for f in saved(k) if k in kinds]
    got = sec_debt_state()
    fps = tuple(d.fingerprint for d in got.get("docs", [])) if got.get("from_saved") == company else ()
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
    """'Save' button: every file in the upload boxes, and the app's readings of them, under the company's name."""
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
    sec_item, fps = _sec_pull_item()
    if not items and sec_item is None:
        ss["save_msg"] = ("error", "Upload the company's documents in the boxes below (or pull them from SEC) "
                                   "first, then save them.")
        return
    n = len(items) + len(sec_debt_state().get("refs") or []) * (sec_item is not None)
    datas = [d for _, _, d in items]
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
    ss["save_msg"] = ("success", f"Saved {n} document{'s' if n != 1 else ''} for {company} "
                                 f"{saved_store().where}.")


def prepare_saved() -> None:
    """Start of every run (before the upload boxes read them): the picked company's saved readings are put back,
    and readings made since it was saved are added to it."""
    c = ss.get("saved_company")
    if not c or c == NONE_SAVED:
        return
    kinds = saved_listing().get(c)
    if kinds is None:
        return
    _restore_readings(c, kinds)
    _sync_readings(c, kinds)


def saved_companies_box() -> None:
    """End of the sidebar in both functions: pick a company to fill every upload box with its saved documents
    (the boxes above read the pick from the session, so they fill in the same run)."""
    st.header("Saved Companies")
    store_status()
    listing = saved_listing()
    names = list(listing)
    if ss.get("saved_company") not in [NONE_SAVED] + names:
        ss["saved_company"] = NONE_SAVED
    st.selectbox("Load a company's saved documents", [NONE_SAVED] + names, key="saved_company",
                 help="Documents uploaded earlier for this company fill every upload box below, in both functions, "
                      "with what the app has already read from them. A file you upload yourself is used instead "
                      "of the saved one.")
    c = ss.get("saved_company")
    if c and c != NONE_SAVED:
        kinds = listing.get(c, {})
        shown = lambda k: (saved_sec_summary() if k == saved_docs.SEC_KIND else ", ".join(kinds[k]))  # noqa: E731
        st.caption(md("  \n".join(f"**{label}:** {shown(k)}" for k, label in saved_docs.KINDS.items()
                                    if kinds.get(k))))
        if not ss.get("save_as"):
            ss["save_as"] = c
    with st.expander("Save my uploads for next time"):
        st.text_input("Company name", key="save_as", placeholder="e.g. XPO")
        st.button("Save", on_click=save_uploads, type="primary", key="save_uploads")
        st.caption(f"Saves every file in the upload boxes below {saved_store().where}, with what the app has read "
                   "from them. Anyone using the app can then load them from the list above.")
    msg = ss.pop("save_msg", None)
    if msg:
        (st.success if msg[0] == "success" else st.error)(msg[1])


EXPORT_INTRO = """Builds CREDIT's underwriting model (the August 2026 template) for any US-listed company: five
years of 10-K numbers, the last twelve months from the latest 10-Q, and five projected years. The reason for every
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


# ================================================================ documents tab
# Milestone 3: read the deal PDFs (text of every page, with PDF page numbers), search them, and check
# that every quote behind the saved terms is on the page it cites. Nothing here changes the results yet.

DOC_CACHE = ROOT / "document_cache"


TYPE_KEYS = list(docs_engine.TYPE_LABELS)


@st.cache_resource(show_spinner=False, max_entries=40)
def read_document(name: str, data: bytes):
    """Read once per file; the text is also saved in document_cache/ for next time."""
    return docs_engine.load_or_read(data, name, DOC_CACHE)


def sample_documents(terms: dict) -> list:
    """The PDFs the saved terms cite, if they are in the project folder."""
    out = []
    for info in (terms.get("documents") or {}).values():
        f = ROOT / str(info.get("file", ""))
        if info.get("file") and f.exists() and f.suffix.lower() == ".pdf":
            out.append((f.name, f.read_bytes()))
    return out


ONLINE = bool(os.environ.get("CREDIT_ONLINE"))      # set on an online copy: no folder reading


def folder_files(folder: str) -> tuple:
    """Every PDF in a folder on this computer: ([(name, bytes)], problem or "")."""
    path = Path(folder.strip().strip('"'))
    if not path.is_dir():
        return [], f"Folder not found: {path}"
    pdfs = sorted(f for f in path.iterdir() if f.suffix.lower() == ".pdf" and f.is_file())
    if not pdfs:
        return [], f"No PDF files in {path}"
    return [(f.name, f.read_bytes()) for f in pdfs], ""


@st.cache_resource(show_spinner=False)
def _saved_documents(names: tuple) -> dict:
    return docs_engine.saved_documents(DOC_CACHE)


def saved_documents() -> dict:
    """Every PDF read before, from its saved text copy (kept in memory until a new file is saved)."""
    names = tuple(sorted(p.name for p in DOC_CACHE.glob("*.json"))) if DOC_CACHE.is_dir() else ()
    return _saved_documents(names)


SAMPLE_READINGS = ROOT / "fixtures" / "sample_readings"


def seed_sample_readings() -> None:
    """The sample documents come already read: their saved readings ship with the app (the reading folder itself
    is not kept online), so they are copied in when missing. CREDIT_NO_SAMPLE_READINGS=1 (tests) leaves them
    unread, to try the reading steps."""
    if os.environ.get("CREDIT_NO_SAMPLE_READINGS") or not SAMPLE_READINGS.exists():
        return
    EXTRACT_CACHE.mkdir(parents=True, exist_ok=True)
    for f in SAMPLE_READINGS.glob("*.json"):
        if not (EXTRACT_CACHE / f.name).exists():
            (EXTRACT_CACHE / f.name).write_bytes(f.read_bytes())


def load_documents() -> tuple:
    files = [(f.name, f.getvalue()) for f in (ss.get("doc_uploads") or saved("bond_documents"))]
    folder_problem = ""
    if not ONLINE and (ss.get("doc_folder") or "").strip():
        found, folder_problem = folder_files(ss.doc_folder)
        names = {n for n, _ in files}
        files += [(n, d) for n, d in found if n not in names]
    if not files and ss.get("use_sample_docs", False) and not sec_debt_documents():
        files = [f for pre in fixture_prefixes() for f in sample_documents(load_fixture_bundle(pre)["terms"])]
        seed_sample_readings()
    docs, problems = [], [folder_problem] if folder_problem else []
    if files:
        with st.spinner("Reading the documents..."):
            for name, data in files:
                try:
                    docs.append(read_document(name, data))
                except docs_engine.DocumentError as e:
                    problems.append(f"Could not read {name}: {e}")
    have = {d.fingerprint for d in docs}
    docs += [d for d in sec_debt_documents() if d.fingerprint not in have]      # pulled from SEC in the sidebar
    return docs, problems


# ============================================================ reading the documents with an AI chat (Milestone 4)
# Each document is read on its own, with the same instructions, free through the person's own AI chat
# account: one small file per document, then paste the AI's reply. Every answer is saved, so a document is
# only read once.
# The answers are grouped by company, and the Results tab shows the company picked in the sidebar.

RESULT_COLOUR = {ai.SAME: flags.GREEN, ai.DIFFERENT: flags.RED, ai.MISSING: flags.YELLOW, ai.EXTRA: flags.NA}


CHECK_COLOUR = {docs_engine.FOUND: flags.GREEN, "corrected": flags.YELLOW, docs_engine.NOT_FOUND: flags.RED,
                docs_engine.NO_DOCUMENT: flags.NA}


def blank_recovery(company: str) -> dict:
    """S&P recovery inputs are not in the deal documents: until they are typed in, the recovery uses these."""
    return {"company": company, "units": "$ thousands",
            "source": {"document": "Not entered yet: type the S&P inputs under Recovery on the Results tab",
                       "url": "", "criteria": "S&P recovery rating criteria", "date": "not entered"},
            "assumptions": {"default_year": None, "default_scenario": "", "ebitda_at_emergence": 0,
                            "ebitda_multiple": 5.0, "discrete_asset_value": 0, "discrete_asset_note": "",
                            "admin_cost_pct": 0.05, "priority_claims": 0, "revolver_draw_at_default": 0.85},
            "published": {"net_enterprise_value": 0, "first_lien_claims": 0, "first_lien_recovery_grade": "n.a.",
                          "first_lien_recovery_pct": 0, "unsecured_claims": 0, "unsecured_recovery_grade": "n.a.",
                          "unsecured_recovery_pct": 0, "issuer_rating": "n.a."}}


def save_unreadable(parts: list) -> None:
    try:        # the text that could not be read, kept on this computer only, to see what went wrong
        EXTRACT_CACHE.mkdir(parents=True, exist_ok=True)
        (EXTRACT_CACHE / "last_unreadable_answer.txt").write_text(
            "\n\n===== next part =====\n\n".join(p or "" for p in parts), encoding="utf-8")
    except OSError:
        pass


def fixture_for(company: str):
    """The saved terms (prefix, bundle) of the same company, if there are any."""
    for pre in fixture_prefixes():
        b = load_fixture_bundle(pre)
        if ai.same_company(b["terms"].get("company", pre), company):
            return pre, b
    return None, None


# ---------------------------------------------------------------- sidebar 2: company documents

def sidebar_documents() -> list:
    st.header("2. Company Documents")
    st.file_uploader("Upload the indenture, credit agreements and latest 10-Q (.pdf)", type=["pdf"],
                     accept_multiple_files=True, key="doc_uploads",
                     help="Any number of files, for one or more companies. You can select every file in a folder "
                          "at once. Each document is read once and saved.")
    if not ss.get("doc_uploads"):
        using_saved(saved("bond_documents"))
    if not ONLINE:
        st.text_input("Or read every PDF in a folder on this computer", key="doc_folder",
                      placeholder="Paste the folder's path from File Explorer",
                      help="Every .pdf file in that folder is read. Leave empty to skip.")
    sec_debt_box()
    st.checkbox("Read the sample documents behind the saved terms", key="use_sample_docs", value=False,
                disabled=bool(ss.get("doc_uploads") or ss.get("doc_folder") or saved("bond_documents")
                              or sec_debt_documents()),
                help="The XPO PDFs in the project folder. Ignored when you upload files or read a folder.")
    docs, problems = load_documents()
    for p in problems:
        st.error(md(p))
    return docs


# ---------------------------------------------------------------- sidebar 3: reading them with an AI chat

def sidebar_reading(docs: list) -> tuple:
    """(companies read so far, documents not read yet)."""
    st.header("3. Read Them with Your AI Chat (Free)")
    companies, unread = ai.group_companies(docs, EXTRACT_CACHE, frozenset(ss.get("reread", ())))
    if unread:
        note(f"{len(unread)} document{'s' if len(unread) != 1 else ''} to read with your AI of choice "
             "(Claude preferred; free or paid plan): the steps are in the yellow \"Read your documents first\" tab. "
             "Each document is read once and saved.", small=True)
    elif docs:
        note(f"All {sum(len(c.docs) for c in companies)} documents read.", small=True)
    skipped = ai.skipped_documents(docs)
    if skipped:
        note("Not read (only indentures, credit agreements, 10-Qs and 10-Ks are): " +
             ", ".join(d.name for d in skipped), small=True)
    one_file_box()                       # Milestone 19 A: every open AI file (documents, 10-Ks, guidance, KPIs) in one
    return companies, unread


# ---------------------------------------------------------------- sidebar 4: which company

def company_bundle(company, docs: list) -> tuple:
    """(bundle for the Results tab, its quote counts, problems, review items, review decisions) for a company
    read from documents. The review decisions saved for the company are applied."""
    result = ai.company_result(company, docs)
    _, saved = fixture_for(company.name)
    items = rv.find_items(result["bundle"], saved)
    decisions = rv.load_decisions(EXTRACT_CACHE, company.name)
    b = rv.apply(result["bundle"], decisions)
    counts = ai.check_quotes(b, docs)
    recovery = copy.deepcopy(saved["recovery"]) if saved else blank_recovery(company.name)
    problems = ai.loadable(b)
    cap = b.get("capital_structure")
    if not cap:
        ss.company_gaps = ["No 10-Q (debt table) has been read for this company yet, so results that need the "
                           "debt table (liquidity, recovery, refinancing, debt capacity) are skipped. Upload its "
                           "latest 10-Q."]
        cap = {"company": company.name, "units": "$ thousands", "as_of": dt.date.today().isoformat(), "cash": 0,
               "instruments": [], "buybacks": {}}
    bundle = {"terms": b["terms"], "capital_structure": cap, "recovery": recovery, "review": decisions}
    return bundle, {"bundle": b, "counts": counts}, problems, items, decisions


def default_company(options: dict) -> str:
    """The first choice: the company the uploaded models are for, else a company read from the documents,
    else the first saved terms."""
    names = [m.company for m in models if m.company]
    for label, (kind, item) in options.items():
        company = item.name if kind == "docs" else (item.upper() if kind == "saved" else "")
        if names and company and any(ai.same_company(company, n) for n in names):
            return label
    return next((label for label, (kind, _) in options.items() if kind == "docs"), next(iter(options)))


def sidebar_company(companies: list, docs: list):
    picker = st.container()         # shown only when there is more than one company to choose from
    files = st.expander("Save or load terms (.json)")
    options = {f"{pre.upper()} (saved terms)": ("saved", pre) for pre in fixture_prefixes()}
    for c in companies:
        options[f"{c.name} (from your documents)"] = ("docs", c)
    loaded = files.file_uploader("Load terms you downloaded earlier", type=["json"], key="terms_file",
                                 help="Brings back a reading without going through the AI again.")
    if loaded is not None:
        try:
            bundle = json.loads(loaded.getvalue().decode("utf-8"))
            if not all(k in bundle for k in ("terms", "capital_structure", "recovery")):
                raise ValueError("file needs 'terms', 'capital_structure' and 'recovery' sections")
            options[f"{bundle['terms'].get('company', loaded.name)} (loaded file)"] = ("file", (loaded.file_id,
                                                                                               bundle))
        except (ValueError, UnicodeDecodeError) as e:
            files.error(f"Could not read that terms file: {e}")
    labels = list(options)

    just = ss.pop("ai_just_read", None)            # a document was just read: show its company
    if just:
        for label, (kind, item) in options.items():
            if kind == "docs" and any(d.fingerprint == just for d in item.docs):
                ss.company_choice = label
    if ss.get("company_choice") not in labels:
        ss.company_choice = default_company(options)
    if len(labels) > 1:
        with picker:
            st.header("4. Company")
            choice = st.selectbox("Show the results for", labels, key="company_choice")
    else:
        choice = labels[0]
    kind, item = options[choice]

    if kind == "saved":
        sig = ("saved", item)
    elif kind == "file":
        sig = ("file", item[0])
    else:
        sig = ("docs", tuple(r.run_id for r in item.runs), ss.get("review_version", 0))
    view_sig = sig + tuple(sorted(d.fingerprint for d in docs))
    if ss.get("active_sig") != sig:
        ss.active_sig = sig
        ss.review = None
        if kind == "saved":
            set_base_bundle(load_fixture_bundle(item))
            ss.company_problems = []
            ss.company_gaps = []
        elif kind == "file":
            set_base_bundle(item[1])
            ss.company_problems = []
            ss.company_gaps = []
        else:
            ss.company_gaps = []
            bundle, view, problems, items, decisions = company_bundle(item, docs)
            set_base_bundle(bundle)
            ss.company_problems = problems
            ss.review = {"company": item.name, "items": items, "decisions": decisions,
                         "bundle": view["bundle"]}
            _, saved = fixture_for(item.name)
            ss.terms_view = {"bundle": view["bundle"], "counts": view["counts"], "company": item, "saved": saved}
            ss.view_sig = view_sig
        ss.view_sig = view_sig if kind == "docs" else None
    if ss.get("view_sig") != view_sig:              # the terms table, with every quote checked
        ss.view_sig = view_sig
        if kind == "docs":
            bundle, view, *_ = company_bundle(item, docs)
            _, saved = fixture_for(item.name)
            ss.terms_view = {"bundle": view["bundle"], "counts": view["counts"], "company": item, "saved": saved}
        else:
            bundle = copy.deepcopy(ss.base_bundle)
            counts = ai.check_quotes(bundle, docs, saved_documents())
            ss.terms_view = {"bundle": bundle, "counts": counts, "company": None, "saved": None}
    if kind == "docs" and len(labels) > 1:
        with picker:
            note(f"Read from {len(item.docs)} document{'s' if len(item.docs) != 1 else ''}.", small=True)
    return files.empty()


# ---------------------------------------------------------------- results tab: free route and terms table

def free_file(doc) -> str:
    files = ss.setdefault("ai_free_files", {})
    if doc.fingerprint not in files:
        files[doc.fingerprint] = ai.document_file(doc)
    return files[doc.fingerprint]


def reply_text(tag: str) -> str:
    """The AI's reply for one document: the uploaded reply file if there is one, otherwise the pasted text."""
    up = ss.get(f"free_up_{tag}")
    if up is not None:
        return up.getvalue().decode("utf-8", errors="replace")
    return ss.get(f"free_paste_{tag}", "") or ""


def ai_choice_label(name: str) -> str:
    return "Claude (preferred)" if name == "Claude" else name


def ai_picker(key: str, where=st) -> str:
    """Which AI chat the replies come from. Saved with each reading, so its label says who wrote it."""
    return where.selectbox("Which AI are you using?", ai.AI_CHOICES, key=key, format_func=ai_choice_label,
                           help="Claude is preferred: the instructions were written and tested with it. The app "
                                "checks every reply the same way whichever AI wrote it.")


def start_free_run(pending: list) -> None:
    """The Run button: the replies are checked at the start of the next run, under a loading wheel."""
    ss.free_run_pending = [d.fingerprint for d in pending]


def run_free_replies(pending: list) -> None:
    """Check every pasted reply, save the good ones, keep a message for the others."""
    reader = ss.get("ai_used") or "Claude"
    for d in pending:
        tag = d.fingerprint[:12]
        text = reply_text(tag)
        try:
            answer = ai.parse_answer(text)
        except ai.AnswerError as e:
            ss[f"free_err_{tag}"] = (e.problems, e.fix_message)
            save_unreadable([text])
        else:
            ss.pop(f"free_err_{tag}", None)
            ai.save_run(ai.free_document_run(answer, d, reader), EXTRACT_CACHE)
            ss.setdefault("reread", set()).discard(d.fingerprint)
            ss.ai_just_read = d.fingerprint


def _fill_document(answer: str, tag: str, fingerprint: str) -> None:
    """The One AI file box: the document's answer goes in its paste box and is checked on the next run (as Run)."""
    ss[f"free_paste_{tag}"] = answer
    ss.free_run_pending = list(dict.fromkeys(list(ss.get("free_run_pending") or []) + [fingerprint]))


def show_free_route(unread: list) -> None:
    pending = unread
    if not pending:
        return
    st.subheader("Read your documents with your AI chat (free)")
    n = len(pending)
    st.markdown(md(
        f"{n} document{'s' if n != 1 else ''} still to read.\n\n"
        "1. **Download each of the files the wizard made for you** (one per document, below).\n"
        "2. **Copy the message below and paste it into your AI of choice (Claude preferred)**, with that "
        "document's file attached. Use a new conversation for each document.\n"
        "3. **Paste the response the AI gave you for each document under its own box.** The response starts "
        "with {.\n"
        "4. **Press Run** at the bottom. Wait up to 2 minutes for it to run, depending on size."))
    ai_picker("ai_used")
    st.markdown("**The message to send with every document**")
    st.code(ai.PASTE_MESSAGE, language=None, wrap_lines=True)
    for i, d in enumerate(pending, 1):
        tag = d.fingerprint[:12]
        ai_task(one_file.Task(f"doc:{tag}", f"{d.type_label}: {d.name}", "Document", free_file(d)),
                lambda got, tag=tag, fp=d.fingerprint: _fill_document(got[f"doc:{tag}"], tag, fp))
        with st.container(border=True):
            st.markdown(f"**{i}. {esc(d.type_label)}:** {esc(d.name)}")
            c1, c2 = st.columns([1, 2])
            c1.download_button("(1) Download this document's file", free_file(d),
                               file_name=f"{slug(d.name.rsplit('.', 1)[0])}_for_ai.txt", mime="text/plain",
                               key=f"free_dl_{tag}")
            c1.caption(f"About {ai.document_tokens(d):,} tokens. (2) Attach it in a new conversation with "
                       "your AI and send the message above.")
            with c1.expander("Attaching doesn't work? Copy the text instead"):
                st.caption("Press the copy icon at the top right of the box, paste it into your AI's chat box "
                           "(most AI chats turn long text into an attachment), then send the message above.")
                st.code(free_file(d), language=None, height=120)
            if d.fingerprint in ss.get("reread", ()):
                c1.button("Keep the saved reading instead", key=f"keep_{tag}",
                          on_click=lambda f=d.fingerprint: ss.reread.discard(f))
            c2.text_area("(3) Paste the AI's response for this document here", key=f"free_paste_{tag}",
                         height=110, placeholder="The response starts with {\"company\": ...")
            c2.file_uploader("...or upload the AI's response, if it gave it as a file", key=f"free_up_{tag}",
                             type=["json", "txt", "md"],
                             help="Only the AI's answer goes here, not the file from step (1).")
            if ss.get(f"free_err_{tag}"):
                problems, fix = ss[f"free_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {p}" for p in problems[:8]) +
                            ("\n- ..." if len(problems) > 8 else "")))
                c2.caption("If the AI needs to fix it, send this in the same conversation, then paste "
                           "its new reply and press Run again:")
                c2.code(fix, language=None, wrap_lines=True)
    filled = sum(bool(reply_text(d.fingerprint[:12]).strip()) for d in pending)
    ready = filled == len(pending)
    st.button("Run", key="free_run", type="primary", disabled=not ready, on_click=start_free_run,
              args=(pending,), width="stretch",
              help="Checks every reply, then the other tabs show the company's terms and results. It can "
                   "take up to 2 minutes, depending on size.")
    if not ready:
        st.caption(f"{filled} of {len(pending)} replies pasted. Run turns on when every document has a reply "
                   "(click outside the last box after pasting).")


def show_terms_and_sources() -> None:
    view = ss.get("terms_view")
    if not view:
        return
    EXPORT["sheet"], EXPORT["title"] = "Terms and sources", "Every term, with its page and quote"
    bundle, counts = view["bundle"], view["counts"]
    n = sum(counts.values())
    found = counts.get(docs_engine.FOUND, 0)
    unverified = counts.get(docs_engine.NOT_FOUND, 0)
    title = f"Terms and sources: {n} quotes"
    if counts.get(docs_engine.NO_DOCUMENT, 0) == n:
        title += " (upload the documents to check them; files read before are checked automatically)"
    else:
        absent = counts.get(docs_engine.NO_DOCUMENT, 0)
        title += (f", {found} on the cited page" + (f", {unverified} not found" if unverified else "") +
                  (f", {absent} in a document not uploaded" if absent else ""))
    if unverified:
        st.warning(md(f"{unverified} quote{'s' if unverified != 1 else ''} could not be found in the documents. "
                      "Those terms are marked ✗ unverified in 'Terms and sources'. Check them before relying on "
                      "them."))
    with st.expander(title, expanded=False):
        rows = ai.rows(bundle)
        docs_info = bundle["terms"].get("documents", {})
        table(["Type", "Value", "Document", "Page", "Quote", "Check"],
              [R(r.term, [r.group, C(r.value if len(r.value) < 110 else r.value[:107] + "…", "", r.value),
                          docs_engine.TYPE_LABELS.get(docs_info.get(r.document, {}).get("type"),
                                                      docs_info.get(r.document, {}).get("short_name", r.document)),
                          str(r.source.get("page", "")),
                          C(r.source.get("quote", "")[:80] + ("…" if len(r.source.get("quote", "")) > 80 else ""), "",
                            f"{r.source.get('section', '')}: {r.source.get('quote', '')}"),
                          C(ai.check_text(r.source), CHECK_COLOUR.get(r.source.get("check"), ""))])
               for r in rows], first="Term", col_cls=["left", "left wrap", "left", "", "left wrap", "left"])
        comp = view.get("company")
        if comp is not None and comp.runs:
            note("Read by: " + "; ".join(f"{d.name} ({r.reader}, {r.created[:10]})"
                                         for d, r in zip(comp.docs, comp.runs)), small=True)
        if bundle["terms"].get("not_found"):
            types = {(d or {}).get("type") for d in docs_info.values()}
            gaps, elsewhere = ai.real_gaps(bundle["terms"]["not_found"], types)
            if gaps:
                note("Not found in the documents read: " + "; ".join(gaps[:12]) +
                     (f" (and {len(gaps) - 12} more)" if len(gaps) > 12 else ""), small=True)
            if elsewhere:
                note(f"{elsewhere} other item{'s' if elsewhere != 1 else ''} the AI listed as not found sit in "
                     "another document you uploaded (for example bank tests in the credit agreement, or the debt "
                     "table in the 10-Q), so they are not gaps.", small=True)
        if view.get("saved"):
            comps = ai.compare(bundle, view["saved"])
            ok, total = ai.score(comps)
            st.markdown(f"**Comparison with the saved {esc(view['saved']['terms'].get('company', ''))} terms: "
                        f"{ok} of {total} match**")
            table(["From the documents", "Saved", "Result"],
                  [R(c.term, [C(c.ai or "—"), C(c.saved or "—"), C(c.result, RESULT_COLOUR[c.result])], c.group)
                   for c in comps], first="Term", col_cls=["left wrap", "left wrap", ""])


# ---------------------------------------------------------------- the Review box (Milestone 5), end of Results
# Only the items where a person has to decide something; every other term is in "Terms and sources".

def _typed(item, tag: str, docs: list) -> tuple:
    """(what was typed, in the terms' units, or None; a problem or "")."""
    f, out = item.fields, {}
    if "date" in f:
        d = ss.get(f"rv_date_{tag}")
        if not d:
            return None, "Type the date."
        out["date"] = d.isoformat()
    if "limit" in f:
        if ss.get(f"rv_limit_{tag}") is None:
            return None, "Type the limit."
        out["limit"] = float(ss[f"rv_limit_{tag}"])
    if "amount" in f:
        if ss.get(f"rv_amount_{tag}") is None:
            return None, "Type the amount."
        out["amount"] = from_mm(ss[f"rv_amount_{tag}"])
    if "pct" in f and ss.get(f"rv_pct_{tag}") is not None:
        out["pct"] = from_pct(ss[f"rv_pct_{tag}"]) or None
    if "family" in f:
        out["family"], out["direction"] = ss.get(f"rv_family_{tag}"), ss.get(f"rv_direction_{tag}")
    if "page" in f:
        page, quote = ss.get(f"rv_page_{tag}"), (ss.get(f"rv_quote_{tag}") or "").strip()
        if not quote:                         # the value alone is fine: it is marked as typed in, with no quote
            out["source"] = {"document": item.document, "typed": True,
                             "section": TYPED_NO_QUOTE, **({"page": int(page)} if page else {})}
            return out, ""
        if not page:
            return None, "Add the PDF page the quote is on (or clear the quote to save the value alone)."
        info = ss.review["bundle"]["terms"]["documents"]
        doc = docs_engine.match_documents(info, docs, saved_documents()).get(item.document)
        result, pages = docs_engine.check_citation(quote, int(page), doc)
        if result == docs_engine.NOT_FOUND:
            return None, f"That quote is not in the document. Copy it word for word from p.{int(page)}."
        if result == docs_engine.NO_DOCUMENT:
            return None, "That document has not been uploaded or read before, so the quote cannot be checked."
        out["source"] = {"document": item.document, "page": pages[0] if result == docs_engine.OTHER_PAGE else
                         int(page), "section": (ss.get(f"rv_section_{tag}") or "").strip() or
                         "Typed in on the Review", "quote": quote}
    return out, ""


def decide(tag: str, docs: list) -> None:
    r = ss.review
    item = next(i for i in r["items"] if i.tag == tag)
    choice = next(c for c in item.choices if c.label == ss.get(f"rv_choice_{tag}", item.choices[0].label))
    typed = None
    if choice.key == "type":
        typed, problem = _typed(item, tag, docs)
        if problem:
            ss[f"rv_err_{tag}"] = problem
            return
    ss.pop(f"rv_err_{tag}", None)
    decisions = {**r["decisions"], item.id: rv.decision(item, choice, typed)}
    rv.save_decisions(EXTRACT_CACHE, r["company"], decisions)
    ss.review_version = ss.get("review_version", 0) + 1


def undo(item_id: str) -> None:
    r = ss.review
    decisions = {k: v for k, v in r["decisions"].items() if k != item_id}
    rv.save_decisions(EXTRACT_CACHE, r["company"], decisions)
    ss.review_version = ss.get("review_version", 0) + 1


def show_review(items: list, docs: list) -> None:
    r = ss.get("review")
    if not r:
        note("Nothing to review. This tab lists only what needs a person when terms are read from your documents: "
             "disagreements with the saved terms, values found only in part, missing terms, quotes not found, "
             "and out-of-date filings.")
        return
    if not items:
        st.success("Nothing to review: every item has a decision.")
    else:
        note(f"{len(items)} item{'s' if len(items) != 1 else ''} need{'s' if len(items) == 1 else ''} a decision. "
             "Each one is saved for this company, and the Results tab uses it at once.", small=True)
    terms = r["bundle"]["terms"]
    for item in items:
        tag = item.tag
        with st.container(border=True):
            st.markdown(f"**{esc(item.title)}** · {esc(rv.KIND_LABELS[item.kind])}")
            note(item.detail, small=True)
            for ch in item.choices:
                if ch.value or ch.source:
                    st.markdown(md(f"- **{ch.label.replace('Keep the ', '').replace('Use the ', '').capitalize()}:** "
                                   f"{ch.value}" + (f" ({rv._src_text(ch.source, terms)})" if ch.source else "")))
            labels = [c.label for c in item.choices]
            pick = st.radio("Your decision", labels, key=f"rv_choice_{tag}")
            if next(c for c in item.choices if c.label == pick).key == "type":
                f = item.fields
                cols = st.columns(3)
                n = 0
                def col():
                    nonlocal n
                    n += 1
                    return cols[(n - 1) % 3]
                if "family" in f:
                    col().selectbox("Ratio", ["secured_leverage", "total_leverage", "gross_leverage", "coverage"],
                                    key=f"rv_family_{tag}", format_func=lambda x: x.replace("_", " "))
                    col().selectbox("Must stay", ["max", "min"], key=f"rv_direction_{tag}",
                                    format_func=lambda x: "at or below (max)" if x == "max" else "at or above (min)")
                if "date" in f:
                    col().date_input("Date", value=None, key=f"rv_date_{tag}")
                if "limit" in f:
                    col().number_input("Limit (x)", value=None, step=0.25, key=f"rv_limit_{tag}")
                if "amount" in f:
                    col().number_input("Amount ($mm)", value=None, key=f"rv_amount_{tag}")
                if "pct" in f:
                    col().number_input("% of EBITDA (if any)", value=None, key=f"rv_pct_{tag}")
                if "page" in f:
                    col().number_input("PDF page (optional)", value=None, min_value=1, step=1,
                                       key=f"rv_page_{tag}")
                    col().text_input("Section (optional)", key=f"rv_section_{tag}")
                    st.text_input("Quote (optional), word for word from that page", key=f"rv_quote_{tag}",
                                  help="Leave it empty to save just the value: it is then marked \"typed in by "
                                       "you, no quote\". A quote you add is checked against the page.")
            st.button("Save decision", key=f"rv_save_{tag}", type="primary", on_click=decide, args=(tag, docs))
            if ss.get(f"rv_err_{tag}"):
                st.error(md(ss[f"rv_err_{tag}"]))
    done = r["decisions"]
    if done:
        with st.expander(f"Decided ({len(done)})"):
            for iid, d in done.items():
                c1, c2 = st.columns([5, 1])
                c1.markdown(md(f"**{d.get('title', iid)}:** {d.get('label', d.get('choice'))} "
                               f"({str(d.get('when', ''))[:16].replace('T', ' ')})"))
                c2.button("Undo", key=f"rv_undo_{hashlib_tag(iid)}", on_click=undo, args=(iid,))


def hashlib_tag(text: str) -> str:
    return rv.Item(text, "", "", "", {}, []).tag


def end_wait() -> None:
    WAIT_BOX.empty()


TAB_NAMES = ["Home", "EBITDA and Covenants", "Cash Flow, Debt Capacity and Liquidity", "Loss, Recovery and Value",
             "Defaults", "Credit Story", "Slides and Downloads"]


START_PURPOSE = """**Function's Purpose:**

Buying a bond means lending money to a company, so two questions decide the call: can the company keep paying
us, and what protects us if it cannot? This function answers both. Give it your model (one file per scenario,
such as Base and Downside) and the company's legal documents: the bond's indenture, its bank loan agreements and
its latest 10-Q. It reads the promises the company made to its lenders (its covenants and baskets, each with a
page and quote), then runs your numbers through them year by year in every scenario: how close the company is
to its limits, how much more debt could be added ahead of us, whether its cash and revolver cover what comes
due, and how much we would get back in a default. The results come as tables, charts and slides ready for the
pitch.

**What it finds, tab by tab**

*Home*
- **Terms and sources:** every term read from the documents, each with its page and a quote, and whether the
  quote was found on that page.
- **Review:** only the terms where you need to decide something, such as a value that is missing or that the
  documents and the saved terms disagree on.
- **Alerts:** errors in your model and anything that changes how far the results can be trusted.

*EBITDA and covenants*
- **EBITDA:** your adjusted EBITDA next to the company's own figure, and which add-backs you accept.
- **Covenants, by category:** a scorecard, then every covenant sorted into the categories of the Simpson Thacher
  covenant handbook and compared with the typical terms, each with its page and quote. Inside the categories:
  - **FCCR (fixed charge coverage):** how many times earnings cover the interest bill (yours after capital
    spending), and the bond's ratio test for new debt.
  - **What the bond lets the company do:** whether it is allowed to add secured debt or pay cash out to
    shareholders.
  - **Covenant tests:** the banks' limits (such as maximum debt to earnings), whether the company passes each
    year, and how far earnings could fall before it fails.

*Cash flow, debt capacity and liquidity*
- **Free cash flow:** the cash left each year after capital spending and interest, and how much goes to
  shareholders and how much pays down debt.
- **New debt capacity** (estimate): how much more the company could borrow under the bond's rules, with each
  line's formula worked through.
- **Liquidity vs. maturities:** whether cash and the revolver cover the debt coming due each year, and a chart of
  when each loan and bond comes due (with the revolver).
- **Debt instruments:** every loan and bond, with its size, rate, issue date and maturity.

*Loss, recovery and value*
- **Refinancing** (estimate): what replacing the next large maturity would cost: your Bloomberg yield to worst if
  you type it in, otherwise the newest loan rate plus a fixed-rate premium, with market yields as checks.
- **Altman Z-score:** a standard early warning of financial distress, with the S&P rating whose median score is
  closest.
- **Recovery** (S&P method, estimate): how much bondholders would get back if the company defaulted.
- **Expected loss and market-implied default** (estimate): the loss to expect, and the chance of default the
  bond's spread is paying for.
- **Fair price** (estimate): what the bond is worth at the spread you think is fair, against today's price.

*Defaults*
- **Why companies defaulted:** how often US companies at each S&P rating have defaulted, and why companies in
  this industry did.

*Slides and downloads*
- The results as an Excel file or a web page to share, and slides in CREDIT's format with commentary.

Each result has a "how" box with the inputs, the math and the source."""


START_STEPS = """**Follow the steps on the left-hand side:**

Saved this company before? Go straight to step 5.

1. **Your models:** upload your model files (.xlsx), one per scenario (for example Base and Downside).
2. **Company documents:** upload the bond's indenture, the credit agreements (revolver, term loan) and the
   latest 10-Q (.pdf). You can select all of them at once, or paste the path of a folder that holds them.
3. **Read them with your AI chat (free):** the steps then appear in a yellow tab, "Read your documents first". Download each file the
   wizard made, attach it in a new conversation with your AI of choice (Claude preferred) with the message
   shown, paste the AI's response back into that document's box, and press Run. Each document is read once and
   saved.
4. **Company:** if the documents are for more than one company, pick which one to show.
5. **Saved companies** (at the bottom of the left side):
   - **To load a company saved before:** pick it under **Load a company's saved documents**. Every upload box
     above fills itself with its documents, already read, in both functions, so you can skip steps 1 to 4.
     A file you upload yourself is used instead of the saved one.
   - **To save a new company:** once its documents are uploaded, open **Save my uploads for next time**, type
     the company's name and press **Save**. What your AI chat reads later is added to it on its own. Everyone
     using the app can then load it from the list.

The results, slides and downloads appear here once your models and documents are in.

To try the app first, tick **Use the XPO sample models** and **Read the sample documents behind the saved
terms**."""


def stale_documents() -> list:
    """This company's indentures and credit agreements read before the covenant checklist was added."""
    r = ss.get("review")
    comp = next((c for c in companies_read if r and ai.same_company(c.name, r["company"])), None)
    if comp is None:
        return []
    return [d for d, run in zip(comp.docs, comp.runs)
            if d.doc_type in ("indenture", "revolver", "term_loan") and run.prompt_version < ai.PROMPT_VERSION
            and d.fingerprint not in ss.get("reread", ())]


def read_again(fingerprints: list) -> None:
    ss.setdefault("reread", set()).update(fingerprints)


def other_documents_box(terms_, cats=None, heading: bool = True) -> None:
    """Which other documents to read, so no covenant is missed; and a button to re-read old readings."""
    stale = stale_documents()
    if stale:
        st.warning(md(f"{len(stale)} document{'s were' if len(stale) != 1 else ' was'} read with an "
                      "older version of the reading steps, so some terms may be missing or show 'Not checked yet': "
                      + ", ".join(d.name for d in stale) + f". Read {'them' if len(stale) != 1 else 'it'} again (free, "
                      "through your AI chat) for the covenant checklist and every definition page; the current "
                      "reading is used until then."))
        st.button("Read these documents again", key="read_again", on_click=read_again,
                  args=([d.fingerprint for d in stale],))
    if heading:
        st.markdown("**Other documents worth reading**")
    st.caption("Covenants can sit in documents that were not uploaded. To be sure nothing is missed, also read:")
    st.markdown(md("\n".join(f"- {b}" for b in K.other_documents(terms_, cats))))


def review_box(top: bool = False) -> None:
    """The review items: on the Home tab (only for terms read from documents)."""
    if not ss.get("review"):
        return
    if not top:
        st.divider()
    with st.container(border=True, key="review_box"):
        st.header(f"Review ({len(review_open)})" if review_open else "Review")
        show_review(review_open, read_docs)
        t_ = globals().get("terms")
        if t_ is not None:
            r_ = globals().get("result")
            other_documents_box(t_, K.build(t_, r_) if r_ is not None else None)
