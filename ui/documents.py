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


def bond_id(company: str, bond: dict) -> tuple:
    """Which bond an uploaded indenture belongs to: the company, the coupon and the maturity year."""
    return (ai.company_key(company or "") or str(company or ""), round(float(bond.get("coupon") or 0), 5),
            str(bond.get("maturity_date") or "")[:4])


def bond_files() -> tuple:
    """(the indentures uploaded for one bond of the company being analyzed, problems). What the person uploads there is an
    indenture, whatever its first page looks like (a short supplemental indenture, for example)."""
    import dataclasses
    who, docs, problems = company_analyzed(), [], []
    mine = ai.company_key(who[0]) or who[0] if who else None
    for owner, (name, data) in (ss.get("bond_files") or {}).items():
        if mine is not None and owner[0] != mine:
            continue
        try:
            docs.append(dataclasses.replace(read_document(name, data), doc_type="indenture"))
        except docs_engine.DocumentError as e:
            problems.append(f"Could not read {name}: {e}")
    return docs, problems


def load_documents() -> tuple:
    files = [(f.name, f.getvalue()) for f in (ss.get("doc_uploads") or saved("bond_documents"))]
    folder_problem = ""
    if not ONLINE and (ss.get("doc_folder") or "").strip():
        found, folder_problem = folder_files(ss.doc_folder)
        names = {n for n, _ in files}
        files += [(n, d) for n, d in found if n not in names]
    if not files and ss.get("use_sample_docs", False) and not sec_debt_documents() and not (uploads or built_model):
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
    given, bad = bond_files()                 # the indentures uploaded for one bond, under the bond picker
    mine = {d.fingerprint for d in given}
    docs, problems = given + [d for d in docs if d.fingerprint not in mine], problems + bad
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
    sec_debt_box()
    st.file_uploader("Or upload the indenture, credit agreements and latest 10-Q (.pdf)", type=["pdf"],
                     accept_multiple_files=True, key="doc_uploads",
                     help="Any number of files, for one or more companies. You can select every file in a folder "
                          "at once. Each document is read once and saved.")
    if not ss.get("doc_uploads"):
        using_saved(saved("bond_documents"))
    if not ONLINE:
        st.text_input("Or read every PDF in a folder on this computer", key="doc_folder",
                      placeholder="Paste the folder's path from File Explorer",
                      help="Every .pdf file in that folder is read. Leave empty to skip.")
    st.checkbox("Read the sample documents behind the saved terms", key="use_sample_docs", value=False,
                disabled=bool(ss.get("doc_uploads") or ss.get("doc_folder") or saved("bond_documents")
                              or sec_debt_documents()),
                help="The XPO PDFs in the project folder. Ignored when you upload files or read a folder.")
    docs, problems = load_documents()
    for p in problems:
        st.error(md(p))
    return docs


# ---------------------------------------------------------------- which documents are read, and for which company

def company_analyzed():
    """(name, ticker, SEC number or None) of the company being analyzed: the one the model is for, else the one picked in
    the SEC box; None when nothing says. Every result follows it."""
    online = not os.environ.get("CREDIT_OFFLINE_RESEARCH")              # the tests: nothing from SEC
    if models:
        hit = None
        if built_model and ss.get("bond_built_from"):
            hit = (ss["bond_built_from"][1] or "", built_model[3], ss["bond_built_from"][0])
        elif online:
            try:
                hit = _company_in(model_files[0][1]) or sec_facts.match("", models[0].company or "", sec_company_list())
            except Exception:                            # noqa: BLE001  (SEC can't be reached: the model's own name)
                hit = None
        if hit:
            return nice_company(hit[1], hit[0]), hit[0], int(hit[2])
        if models[0].company:
            return nice_company(models[0].company), "", None
    got = sec_debt_state()
    if got.get("cik"):
        return nice_company(got.get("name") or "", got.get("ticker") or ""), got.get("ticker") or "", int(got["cik"])
    return ("Your company", "", None) if models else None


@st.cache_data(show_spinner="Reading the company's bonds, loans and cash from SEC...", ttl=86400, max_entries=20)
def _filings_debt(company: str, cik: int, sofr) -> dict:
    got = filing_terms.read(company, cik, sofr)
    if got is None:
        raise LookupError(company)                       # not kept, so the next run asks SEC again
    return got


def _is_ours(name: str, who) -> bool:
    """Is this the company being analyzed (or one half of a combined one)?"""
    whole = models[0].company or "" if models else ""
    return any(part.strip() and ai.same_company(part, name) for part in [who[0], *whole.split("+")])


def company_core() -> dict:
    """The filings pulled from SEC, only when they are the analyzed company's: another one's never reach its story or slides."""
    got, who = edgar_state("slide"), company_analyzed()
    if not got.get("cik") or not who or int(got["cik"]) == who[2] or _is_ours(got.get("name") or "", who):
        return got
    return {}


def own_saved(kind: str) -> list:
    """The saved company's documents, only when it is the analyzed company."""
    c, who = ss.get("saved_company") or "", company_analyzed()
    first = (re.findall(r"[a-z0-9]+", c.lower()) or [""])[0]
    names = (who[0] + " " + (models[0].company or "" if models else "")).lower() if who else ""
    if who and first and first not in re.findall(r"[a-z0-9]+", names) and first != who[1].lower():
        return []
    return saved(kind)


def own_docs(docs: list) -> list:
    """Without the documents read as another company's."""
    mine = base_terms.get("company") or ""
    other = {d.fingerprint for c in companies_read if mine and not ai.same_company(c.name, mine) for d in c.docs}
    return [d for d in docs if d.fingerprint not in other]


def filings_debt(company: str):
    """The company's debt table from the numbers SEC publishes with its latest 10-Q (free, no AI), or None."""
    if os.environ.get("CREDIT_OFFLINE_RESEARCH"):
        return None
    try:
        who = company_analyzed()
        cik = who[2] if who and who[2] and ai.same_company(who[0], company) else None
        if cik is None:
            hit = sec_facts.match("", company, sec_company_list())
            cik = hit[2] if hit else None
        if cik is None:
            return None
        s = fred_series((fred.SOFR,), dt.date.today().isoformat()).get(fred.SOFR)
        rate = s.latest()[1] / 100 if s and s.latest() else None
        return copy.deepcopy(_filings_debt(company, int(cik), rate))
    except Exception:                                    # noqa: BLE001  (SEC can't be reached, or it tags no debt)
        return None


@st.cache_data(show_spinner=False, ttl=3600, max_entries=20)
def _filings_leases(cik: int):
    return filing_terms.read_leases(cik)


def filings_leases(company: str, cap: dict):
    """What the company owes on leases, from SEC (free): the debt table doesn't always list them. None when not known."""
    if cap.get("leases"):
        return cap["leases"]
    if os.environ.get("CREDIT_OFFLINE_RESEARCH") or not company:
        return None
    try:
        who = company_analyzed()
        cik = who[2] if who and who[2] and ai.same_company(who[0], company) else None
        if cik is None:
            hit = sec_facts.match("", company, sec_company_list())
            cik = hit[2] if hit else None
        return _filings_leases(int(cik)) if cik else None
    except Exception:                                    # noqa: BLE001  (SEC can't be reached)
        return None


NO_DEBT = ("{}'s debt could not be read from SEC, so results that need it (liquidity, recovery, refinancing, debt capacity) "
           "are skipped. Upload its latest 10-Q.")


def debt_or_blank(company: str) -> dict:
    """The debt table when no 10-Q has been read: SEC's own numbers, else an empty one (and the gap is listed)."""
    got = filings_debt(company)
    if got is not None:
        return got
    ss.company_gaps = [NO_DEBT.format(company)]
    return {"company": company, "units": "$ thousands", "as_of": dt.date.today().isoformat(), "cash": 0, "instruments": [],
            "buybacks": {}}


def filings_bundle(who: tuple) -> tuple:
    """(bundle, problems) for a company none of whose documents have been read: its own debt, no covenants yet."""
    name = who[0]
    bundle = {"terms": filing_terms.terms(name), "capital_structure": debt_or_blank(name), "recovery": blank_recovery(name)}
    if bonds.options(bundle["terms"], bundle["capital_structure"]):
        return bundle, []
    return bundle, [f"{name}'s bonds could not be read from SEC. Get its indenture on the left (from SEC, or upload "
                    "it) and read it below."]


def documents_read(docs: list) -> tuple:
    """(companies read so far, documents not read yet)."""
    companies, unread = ai.group_companies(docs, EXTRACT_CACHE, frozenset(ss.get("reread", ())))
    got = sec_debt_state()
    who = company_analyzed()
    pulled = {d.fingerprint for d in bond_files()[0]} if who else set()        # uploaded for this company's bond
    if who and who[2] and got.get("cik") and int(got["cik"]) == who[2]:
        pulled |= {d.fingerprint for d in got.get("docs") or []}
    if pulled:
        # documents pulled for this company are its own, whatever name is on them: SM Energy owes Civitas's old notes
        mine = [c for c in companies if ai.same_company(c.name, who[0]) or all(d.fingerprint in pulled for d in c.docs)]
        if mine:
            home = mine[0]
            home.name = who[0]
            for c in mine[1:]:
                home.docs += c.docs
                home.runs += c.runs
            companies = [home] + [c for c in companies if c not in mine]
    skipped = ai.skipped_documents(docs)
    if skipped:
        with docs_box:
            note("Not read (only indentures, credit agreements, 10-Qs and 10-Ks are): " +
                 ", ".join(d.name for d in skipped), small=True)
    return companies, unread


# ---------------------------------------------------------------- sidebar 3: which company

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
    cap = b.get("capital_structure") or debt_or_blank(company.name)
    problems = ai.loadable({**b, "terms": bonds.apply(b["terms"], cap, None).terms})
    bundle = {"terms": b["terms"], "capital_structure": cap, "recovery": recovery, "review": decisions}
    return bundle, {"bundle": b, "counts": counts}, problems, items, decisions


def default_company(options: dict, who) -> str:
    """The first choice: the company being analyzed, else one read from the documents, else the first."""
    for label, (kind, item) in options.items():
        company = (item.name if kind == "docs" else item.upper() if kind == "saved" else item[0] if kind == "filings" else
                   item[1]["terms"].get("company", ""))
        if who and company and ai.same_company(company, who[0]):
            return label
    return next((label for label, (kind, _) in options.items() if kind == "docs"), next(iter(options)))


def sidebar_company(companies: list, docs: list):
    picker = st.container()         # shown only when there is more than one company to choose from
    files = st.expander("Save or load terms (.json)")
    who = company_analyzed()
    # the sample company's saved terms only for its own model, never for another company's
    options = {f"{pre.upper()} (saved terms)": ("saved", pre) for pre in fixture_prefixes()
               if (ai.same_company(load_fixture_bundle(pre)["terms"].get("company", pre), who[0]) if who else not companies)}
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
    if who and not any(ai.same_company(who[0], item.name if kind == "docs" else item.upper() if kind == "saved" else
                                       item[1]["terms"].get("company", "")) for kind, item in options.values()):
        options[f"{who[0]} (from its SEC filings)"] = ("filings", who)
    labels = list(options)
    if ss.get("company_choice_for") != (who[0] if who else ""):      # another model: its own company, not the last one's
        ss.company_choice_for = who[0] if who else ""
        ss.pop("company_choice", None)

    just = ss.pop("ai_just_read", None)            # a document was just read: show its company
    if just:
        for label, (kind, item) in options.items():
            if kind == "docs" and any(d.fingerprint == just for d in item.docs):
                ss.company_choice = label
    if ss.get("company_choice") not in labels:
        ss.company_choice = default_company(options, who)
    if len(labels) > 1:
        with picker:
            st.header("3. Company")
            choice = st.selectbox("Show the results for", labels, key="company_choice")
    else:
        choice = labels[0]
    kind, item = options[choice]

    if kind == "saved":
        sig = ("saved", item)
    elif kind == "file":
        sig = ("file", item[0])
    elif kind == "filings":
        sig = ("filings", item)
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
        elif kind == "filings":
            ss.company_gaps = []
            bundle, ss.company_problems = filings_bundle(item)
            set_base_bundle(bundle)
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
            if kind == "filings":                        # nothing read yet: no quotes to check
                ss.terms_view = None
                return files.empty()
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


def start_free_run(pending: list, extra: bool = False) -> None:
    """Check the reply: it is checked at the start of the next run, under a loading wheel. extra: one of the additional documents,
    whose list then stays open for the next one."""
    ss.free_run_pending = [d.fingerprint for d in pending]
    ss.free_more_open = extra


def run_free_replies(pending: list) -> None:
    """Check every pasted reply, save the good ones, keep a message for the others."""
    reader = ai_used()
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


def rate_words(coupon) -> str:
    """A regular expression for a coupon however it is written: 7%, 7.0%, 7.000%."""
    whole, _, rest = f"{coupon * 100:.3f}".partition(".")
    rest = rest.rstrip("0")
    return rf"(?<![\d.]){whole}" + (rf"\.{rest}0*" if rest else r"(?:\.0+)?") + r"\s?%"


def own_indenture(docs: list, bond: dict):
    """The chosen bond's own indenture among these: the one that names its coupon next to its maturity year most often (a
    bond's own indenture does so ten times or more; another bond's only lists it once or twice). None: not among them."""
    if not bond.get("coupon"):
        return None
    rx = re.compile(rate_words(bond["coupon"]) + ".{0,80}?" + str(bond.get("maturity_date") or "")[:4], re.S)
    best, most = None, 2
    for d in docs:
        if d.doc_type == "indenture" and d.page_count >= 30:
            n = len(rx.findall("\n".join(p.text for p in d.pages)))
            if n > most:
                best, most = d, n
    return best


def split_needed(docs: list, bond: dict, own=None) -> tuple:
    """(needed, the rest) of the documents to read: the chosen bond's own indenture and the newest full credit agreement.
    Short supplements and amendments change little, and the debt and cash come from SEC's own numbers."""
    ind = [d for d in docs if d.doc_type == "indenture"]
    bank = [d for d in docs if d.doc_type in ai.BANK_TYPES]
    own = own or own_indenture(ind, bond)
    need = ind if not bond.get("coupon") else [own] if own is not None else []
    if bank:
        most = max(d.page_count for d in bank)
        need = need + [max((d for d in bank if d.page_count >= 0.6 * most), key=lambda d: (d.date or "", d.page_count))]
    if not need:
        return docs, []
    keep = {d.fingerprint for d in need}
    return need, [d for d in docs if d.fingerprint not in keep]


def bond_file(docs: list, bond: dict):
    """The indenture uploaded for this bond, among these documents."""
    f = (ss.get("bond_files") or {}).get(bond_id(base_terms.get("company"), bond))
    if not f:
        return None
    fp = read_document(*f).fingerprint
    return next((d for d in docs if d.fingerprint == fp), None)


def indenture_missing() -> bool:
    """The chosen bond's own indenture is neither read nor uploaded."""
    bond, opt = base_terms.get("our_bond") or {}, bond_choice.option
    return bool(opt is not None and bond.get("coupon") and opt.indenture_bond is None
                and bond_file(read_docs, bond) is None and own_indenture(read_docs, bond) is None)


def to_read(unread: list) -> tuple:
    """(needed, the rest) of the documents still to read: the chosen bond's own indenture, and the newest credit agreement
    unless one was read already."""
    bond = base_terms.get("our_bond") or {}
    need, rest = split_needed(unread, bond, bond_file(unread, bond))
    have = {d.get("type") for d in (base_terms.get("documents") or {}).values()}
    first = [d for d in need if (d.doc_type == "indenture" or d.doc_type in ai.BANK_TYPES)
             and not (d.doc_type in ai.BANK_TYPES and have & set(ai.BANK_TYPES))]
    if first or indenture_missing() or have:
        need = first
    keep = {d.fingerprint for d in need}
    return need, [d for d in unread if d.fingerprint not in keep]


def documents_left() -> int:
    """The number on the yellow first tab: documents to read, the chosen bond's indenture if it isn't here yet, and a credit
    agreement when the company has none here."""
    bank = any(d.doc_type in ai.BANK_TYPES for d in read_docs)
    nothing = not base_terms.get("documents") and not base_terms.get("covenants")
    return len(to_read(unread_docs)[0]) + indenture_missing() + (nothing and not bank)


def keep_bond_file(key: str, owner: tuple) -> None:
    f = ss.get(key)
    if f is not None:
        ss["bond_files"] = {**(ss.get("bond_files") or {}), owner: (f.name, f.getvalue())}


def drop_bond_file(owner: tuple) -> None:
    ss["bond_files"] = {k: v for k, v in (ss.get("bond_files") or {}).items() if k != owner}


def show_bond_indenture(who) -> None:
    """Under the bond picker: the chosen bond's own indenture, needed for its covenants."""
    bond, opt = base_terms.get("our_bond") or {}, bond_choice.option
    if opt is None or not bond.get("coupon"):
        return
    name, owner = bond.get("name") or "this bond", bond_id(base_terms.get("company"), bond)
    given = bond_file(read_docs, bond)
    doc = given or own_indenture(read_docs, bond)
    if not indenture_missing():
        if doc is None:
            return                                          # read earlier: its terms are listed below
        c1, c2 = st.columns([5, 1])
        c1.markdown(md(f"✓ **Indenture for {name}:** {doc.name}"))
        if given is not None:
            c2.button("Remove", key="bond_ind_drop", on_click=drop_bond_file, args=(owner,))
            if not re.search(rate_words(bond["coupon"]), "\n".join(p.text for p in given.pages)):
                st.warning(md(f"This file never mentions {bond['coupon'] * 100:g}%. Check that it is the right bond's indenture."))
        return
    with st.container(border=True):
        st.markdown(md(f"**Upload the indenture for {name}**"))
        key = f"bond_ind_{slug('_'.join(map(str, owner)))}"
        st.file_uploader("The bond's indenture (.pdf)", type=["pdf"], key=key, on_change=keep_bond_file, args=(key, owner),
                         label_visibility="collapsed")
        got = sec_debt_state()
        if got.get("docs"):
            st.caption("It is not among the documents pulled from SEC. A company that was bought may have sold this bond, so "
                       "look in that company's filings.")
        elif who and who[2] and (unread_docs or base_terms.get("documents")):
            st.button("Or get it from SEC", key="get_bond_ind", on_click=get_documents, args=(who,))


def get_documents(who: tuple) -> None:
    """The button's work: the company's indentures and credit agreements from SEC EDGAR, all of them."""
    sec_debt_find((who[1], who[0], who[2]))
    got = sec_debt_state()
    if got.get("list"):
        sec_debt_pull([sec_filings.ref_exhibit(e) for e in got["list"].exhibits if e.debt and e.linked], got)


def show_get_documents(who) -> None:
    """Nothing read yet: one button gets the company's documents."""
    name = who[0] if who else "the company"
    st.markdown(md(f"**Recommended:** {name}'s indenture and newest credit agreement, for the covenants."))
    if who and who[2]:
        st.button("Get them from SEC", key="get_debt_docs", type="primary", on_click=get_documents, args=(who,),
                  help="Every indenture and credit agreement listed in the latest 10-K and 10-Qs. The app then picks the two "
                       "worth reading for your bond. It can take a minute.")
        if sec_debt_state().get("error"):
            st.error(sec_debt_state()["error"])
    else:
        st.caption("Upload them on the left.")


@st.cache_data(show_spinner="Picking the documents worth adding...", max_entries=20)
def _extra_docs(key: tuple, _docs: list, _needed: list, _debt: list, _bond: dict, company: str) -> list:
    """[(fingerprint, what it is, importance, why)] of the additional documents. key: what they depend on."""
    return [(x.doc.fingerprint, x.what, x.importance, x.why) for x in extra_docs.pick(_docs, _needed, _debt, _bond, company)]


def additional_documents() -> list:
    """The up to three agreements besides the required ones, with a sentence on each for this company."""
    bond, debt = base_terms.get("our_bond") or {}, edited_cap.get("instruments") or []
    needed, others = split_needed(read_docs, bond, bond_file(read_docs, bond))
    if not others:                                            # nothing could be told apart: every document may be an extra
        needed = []
    key = (tuple(sorted(d.fingerprint for d in read_docs)), tuple(sorted(d.fingerprint for d in needed)), bond.get("coupon"),
           str(bond.get("maturity_date")), bool(bond.get("secured")),
           tuple((str(x.get("name")), x.get("principal"), str(x.get("maturity_date"))) for x in debt))
    return _extra_docs(key, read_docs, needed, debt, bond, base_terms.get("company") or "")


def debt_reading_lists(unread: list) -> tuple:
    """(required, additional, {fingerprint: (what, importance, why)}). Of the documents pulled from SEC only the few worth adding
    are listed; a document the person uploaded always is."""
    need, rest = to_read(unread)
    about = {fp: (what, high, why) for fp, what, high, why in additional_documents()} if rest else {}
    pulled = {d.fingerprint for d in sec_debt_documents()}
    order = list(about)
    more = [d for d in rest if d.fingerprint in about or d.fingerprint not in pulled or d.fingerprint in ss.get("reread", ())]
    more.sort(key=lambda d: order.index(d.fingerprint) if d.fingerprint in about else len(order))
    return need, more, about


def show_free_route(need: list, rest: list, about: dict) -> None:
    n = len(need)
    if not need and not rest:
        return
    ai_message(ai.PASTE_MESSAGE)
    if n + len(rest) > 1:
        st.caption("Use a new chat for each document.")
    if need:
        st.markdown("#### Required")
        for d in need:
            reading_box(d)
    if rest:
        with st.expander(f"Additional documents ({len(rest)}, optional)", expanded=bool(ss.get("free_more_open")) or (
                not need and any(d.fingerprint in ss.get("reread", ()) for d in rest))):
            for d in rest:
                reading_box(d, about.get(d.fingerprint), extra=True)
            left = len(unread_docs) - n - len(rest)
            if left:
                st.caption(f"Left out: {left} more from SEC (older versions, short amendments, or little to add).")


def reading_box(d, about: tuple = None, extra: bool = False) -> None:
    """One document: its file to download, and the box for the AI's reply. about: an additional one's (what, importance, why)."""
    tag = d.fingerprint[:12]
    with st.container(border=True):
        st.markdown(f"**{esc(d.type_label)}:** {esc(d.name)}")
        if about:
            st.markdown(md(f"**{about[1]} importance.** {about[2]}"))
        c1, c2 = st.columns([1, 2])
        c1.download_button("Download the file", free_file(d),
                           file_name=ai_file_name(d, "terms"), mime="text/plain",
                           key=f"free_dl_{tag}")
        if d.fingerprint in ss.get("reread", ()):
            c1.button("Keep the saved reading instead", key=f"keep_{tag}",
                      on_click=lambda f=d.fingerprint: ss.reread.discard(f))
        c2.text_area("Paste the AI's reply here, then press Ctrl + Enter", key=f"free_paste_{tag}",
                     height=110, placeholder="The response starts with {\"company\": ...")
        c2.file_uploader("...or upload the AI's response, if it gave it as a file", key=f"free_up_{tag}",
                         type=["json", "txt", "md"], help="Only the AI's answer goes here.")
        c2.button("Check the reply", key=f"free_check_{tag}", on_click=start_free_run, args=([d], extra))
        if ss.get(f"free_err_{tag}"):
            problems, fix = ss[f"free_err_{tag}"]
            c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {p}" for p in problems[:8]) +
                        ("\n- ..." if len(problems) > 8 else "")))
            c2.caption("If the AI needs to fix it, send this in the same conversation, then paste "
                       "its new reply and check it again:")
            c2.code(fix, language=None, wrap_lines=True)


def show_terms_and_sources() -> None:
    view = ss.get("terms_view")
    if not view or not sum(view["counts"].values()):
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
    choice = next((c for c in item.choices if c.label == ss.get(f"rv_choice_{tag}")), item.choices[0])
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


# Check the reply was pressed: a loading wheel at the top of the page stays until every result has been drawn
RUNNING = ss.pop("free_run_pending", None)
WAIT_BOX = st.empty()
if RUNNING:
    WAIT_BOX.markdown("<div class='wait'><span class='wheel'></span><div>Checking the AI's response and running "
                      "the results...<small>This can take up to 2 minutes, depending on the size of the "
                      "documents. Please wait.</small></div></div>", unsafe_allow_html=True)


def end_wait() -> None:
    WAIT_BOX.empty()


with docs_box:
    read_docs = sidebar_documents()
    checklist_slot = st.container()
if RUNNING:
    run_free_replies([d for d in read_docs if d.fingerprint in RUNNING])
companies_read, unread_docs = documents_read(read_docs)
with company_box:
    download_slot = sidebar_company(companies_read, read_docs)
# nothing loaded yet (no models, no documents, no terms file): show the steps instead of any company
NOTHING_LOADED = not sources and not read_docs and ss.get("terms_file") is None
with checklist_slot:
    st.markdown("**Documents**")
    documents_checklist({} if NOTHING_LOADED else ss.base_bundle, {d.doc_type for d in read_docs})


review_open = rv.open_items(ss.review["items"], ss.review["decisions"]) if ss.get("review") else []
TAB_NAMES = ["EBITDA and Covenants", "Cash Flow, Debt Capacity and Liquidity", "Loss, Recovery and Value",
             "Defaults", "Credit Story", "Slides", "Pitch Report"]

if NOTHING_LOADED:
    st.info("Upload your model on the left. No model? Build one in Build and Improve the Model.")
    with st.expander("Already made your pitch deck? Build the two-page pitch report from it",
                     expanded=ss.get("deck_file") is not None):
        show_deck_report()
    end_wait()
    st.stop()
edited_cap, edited_recovery = debt_inputs(ss.base_bundle)      # the boxes are drawn inside Results

# which bond we are analyzing: picked at the top of Results (read here first, since everything depends on it)
BOND_KEY = f"bond_pick_{slug(ss.base_bundle['terms'].get('company') or 'company')}"
bond_opts = bonds.options(ss.base_bundle["terms"], edited_cap)
if BOND_KEY in ss:                                        # the same bond, though its label says something new
    ss[BOND_KEY] = bonds.find(bond_opts, ss[BOND_KEY])
    if ss[BOND_KEY] is None:
        del ss[BOND_KEY]
saved_bond = load_bond_choices().get(ai.company_key(ss.base_bundle["terms"].get("company") or "") or "")
if not saved_bond and company_analyzed() and company_analyzed()[2]:       # the bond the model was built for
    built_for = str(ss.get(f"mx_bond_{company_analyzed()[2]}") or "")
    saved_bond = next((o.key for o in bond_opts if o.instrument and o.instrument.get("name") == built_for), None)
bond_choice = bonds.apply(ss.base_bundle["terms"], edited_cap, ss.get(BOND_KEY) or saved_bond)
base_terms, edited_cap = bond_choice.terms, bond_choice.capital_structure

# What is typed about one bond (its price, yield) or one company (default chance, the call, the story) stays
# with it. Without this, picking another company kept the last one's numbers in the boxes and used them.
BOND_BOXES = {**{k: None for k in ("px_clean", "px_accrued", "px_duration", "px_oas", "px_fair", "our_ytw")}}
COMPANY_BOXES = {**{k: None for k in ("drsk", "drsk_other", "drsk_other_years")},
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
download("Download these terms (.json)", json.dumps(current_bundle, indent=2, default=str), key="terms_download",
         file_name=f"{slug(base_terms.get('company', 'terms'))}_terms_bundle.json", mime="application/json",
         what="saved terms", where=download_slot, note_in=download_slot)
