"""Credit Wizard screens: documents tab, the AI chat route, the Review box.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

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
            if not isinstance(bundle, dict) or not all(isinstance(bundle.get(k), dict) for k in
                                                        ("terms", "capital_structure", "recovery")):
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


def show_free_route(unread: list) -> None:
    pending = unread
    if not pending:
        return
    one_file_box()          # one AI file for every reading still waiting (ui/one_file.py)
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
            c2.text_area("(3) Paste the AI's response for this document here, then press Ctrl + Enter", key=f"free_paste_{tag}",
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
    one_file_box()          # here when there is no yellow "Read your documents first" tab (ui/one_file.py)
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


# Run was pressed: a loading wheel at the top of the page stays until every result has been drawn
RUNNING = ss.pop("free_run_pending", None)
WAIT_BOX = st.empty()
if RUNNING:
    WAIT_BOX.markdown("<div class='wait'><span class='wheel'></span><div>Checking the AI's responses and running "
                      "the results...<small>This can take up to 2 minutes, depending on the size of the "
                      "documents. Please wait.</small></div></div>", unsafe_allow_html=True)


def end_wait() -> None:
    WAIT_BOX.empty()


show_how_models_were_read()
with docs_box:
    read_docs = sidebar_documents()
    checklist_slot = st.container()
if RUNNING:
    run_free_replies([d for d in read_docs if d.fingerprint in RUNNING])
with read_box:
    companies_read, unread_docs = sidebar_reading(read_docs)
with company_box:
    download_slot = sidebar_company(companies_read, read_docs)
# nothing loaded yet (no models, no documents, no terms file): show the steps instead of any company
NOTHING_LOADED = not sources and not read_docs and ss.get("terms_file") is None
with checklist_slot:
    st.markdown("**Documents**")
    documents_checklist({} if NOTHING_LOADED else ss.base_bundle, {d.doc_type for d in read_docs})


review_open = rv.open_items(ss.review["items"], ss.review["decisions"]) if ss.get("review") else []
TAB_NAMES = ["Home", "EBITDA and Covenants", "Cash Flow, Debt Capacity and Liquidity", "Loss, Recovery and Value",
             "Defaults", "Credit Story", "Slides and Downloads", "Pitch Report"]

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
- **Refinancing** (estimate): what replacing the next large maturity would cost: your own rate or
  Bloomberg yield if you type one in, otherwise the company's newest bond if it was sold in the last two years, otherwise
  today's market yield for its rating. A model built by Credit Wizard uses the same rate.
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

*Pitch report*
- The whole pitch on two pages (PDF) in CREDIT's standard format: thesis, terms, covenants, FCCR against the
  buy floors (1.50x base, 1.25x downside), risks, maturities, recovery, peers, management, outlook and the scorecard.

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
     above fills itself with its documents, already read, in all three functions, so you can skip steps 1 to 4.
     A file you upload yourself is used instead of the saved one.
   - **To save a new company:** once its documents are uploaded, open **Save my uploads for next time**, type
     the company's name and press **Save**. What your AI chat reads later is added to it on its own. Everyone
     using the app can then load it from the list.

The results, slides and downloads appear here once your models and documents are in.

To try the app first, tick **Use the XPO sample models** and **Read the sample documents behind the saved
terms**."""

if NOTHING_LOADED:
    st.markdown(START_PURPOSE)
    documents_needed()
    st.divider()
    st.markdown(START_STEPS)
    with st.expander("Already made your pitch deck? Build the two-page pitch report from it",
                     expanded=ss.get("deck_file") is not None):
        show_deck_report()
    end_wait()
    st.stop()
edited_cap, edited_recovery = debt_inputs(ss.base_bundle)      # the boxes are drawn inside Results

# which bond we are analyzing: picked at the top of Results (read here first, since everything depends on it)
BOND_KEY = f"bond_pick_{slug(ss.base_bundle['terms'].get('company') or 'company')}"
bond_opts = bonds.options(ss.base_bundle["terms"], edited_cap)
BOND_BY_LABEL = {o.label: o.key for o in bond_opts}
if ss.get(BOND_KEY) not in BOND_BY_LABEL:
    ss.pop(BOND_KEY, None)
saved_bond = load_bond_choices().get(ai.company_key(ss.base_bundle["terms"].get("company") or "") or "")
bond_choice = bonds.apply(ss.base_bundle["terms"], edited_cap, BOND_BY_LABEL.get(ss.get(BOND_KEY)) or saved_bond)
base_terms, edited_cap = bond_choice.terms, bond_choice.capital_structure

# What is typed about one bond (its price, yield, CUSIP) or one company (default chance, the call, the story) stays
# with it. Without this, picking another company kept the last one's numbers in the boxes and used them.
BOND_BOXES = {**{k: None for k in ("px_clean", "px_accrued", "px_duration", "px_oas", "px_fair", "px_fill_price",
                                   "px_notch_oas", "px_fill_result", "px_autofilled", "our_ytw", "px_call_text",
                                   "hold_new_price", "hold_new_date")},
              "px_cusip": "", "hold_new_cusip": "", "hold_new_for": None,
              **{f"hold_new_reason_{n}": "" for n in range(3)}, **{f"hold_new_fig_{n}": "" for n in range(3)}}
COMPANY_BOXES = {**{k: None for k in ("drsk", "drsk_other", "drsk_other_years", "ytw", "refi_own")},
                 "team_call": "Not made yet", "credit_story_obj": None, "deck_lead": "",
                 "report_industry": "", "report_scorecard": "", "report_scorecard_note": "", "report_reply": "",
                 "story_reply_1": "", "story_reply_2": "", "story_redo": False,
                 "default_industry": ...}              # ...: take the box's own starting value (from the SIC code)


def keep_boxes_with(what: str, owner: tuple, boxes: dict) -> None:
    """When the bond (or company) on screen changes: put away what was typed for the last one, and bring back what
    was typed for this one before (blank the first time)."""
    last, ss[f"boxes_of_{what}"] = ss.get(f"boxes_of_{what}"), owner
    if last is None or last == owner:
        return
    kept = ss.setdefault("boxes_kept", {})
    kept[(what, last)] = {k: ss[k] for k in boxes if k in ss}
    mine = kept.get((what, owner), {})
    for k, blank in boxes.items():
        if k in mine:
            ss[k] = mine[k]
        elif blank is ...:
            ss.pop(k, None)
        elif k in ss:
            ss[k] = blank


_company = ai.company_key(base_terms.get("company") or "") or str(base_terms.get("company") or "")
keep_boxes_with("company", (_company,), COMPANY_BOXES)
keep_boxes_with("bond", (_company, bond_choice.option.key if bond_choice.option else ""), BOND_BOXES)
current_bundle = {**ss.base_bundle, "terms": base_terms, "capital_structure": edited_cap,
                  "recovery": edited_recovery}
download_slot.download_button("Download these terms (.json)", json.dumps(current_bundle, indent=2, default=str),
                              file_name=f"{slug(base_terms.get('company', 'terms'))}_terms_bundle.json",
                              mime="application/json")
