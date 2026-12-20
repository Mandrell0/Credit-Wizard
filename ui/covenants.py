"""Credit Wizard screens: covenants, the bond title, the Review box.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

CAT_TABLES = {"debt": ["fccr"], "liens": ["permissions liens"], "rp": ["permissions rp"],
              "bank_tests": ["covenant tests"]}


HANDBOOK_URL = "https://www.stblaw.com/docs/default-source/Publications/leveraged-finance-101---a-covenant-handbook"


def show_covenants(result, terms, choice) -> None:
    """Milestone 8: the scorecard, then one box per handbook category (what it is, what our documents say,
    compared with typical, what it means for us), with that category's yearly tables inside its box."""
    cats = K.build(terms, result)
    section("Covenants, by category", [],
            intro="Every covenant, sorted into the Simpson Thacher handbook's categories (Leveraged Finance 101) "
                  "and compared with its typical terms: a scorecard first, then one box per category with what our "
                  "documents say and what it means for us. 'p.' numbers are the handbook's pages.")
    EXPORT["sheet"], EXPORT["title"] = "Covenant terms", "Key findings"
    findings = K.key_findings(cats)
    with st.container(border=True, key="key_findings"):
        st.markdown("<div class='anchor' id='key-findings'></div><b>Key findings</b> (most important first; each "
                    "link opens the full detail below)", unsafe_allow_html=True)
        items = "".join(
            f"<li><span class='dot' style='{colour_css(col) if col else 'background:#ccc'}'></span>{gloss(esc(text))}"
            f" <a class='more' href='#cat-{cid}' target='_self'>{esc(next(c.name for c in cats if c.id == cid))} "
            "details →</a></li>" for text, cid, col in findings)
        st.markdown(f"<ul class='findings'>{items}</ul>", unsafe_allow_html=True)
        record(["Where"], [R(text, [C(next(c.name for c in cats if c.id == cid), col)]) for text, cid, col in findings],
               "Finding", slide=False)
        if not ss.get("review"):
            with st.expander("Other documents worth reading (covenants can sit in documents not uploaded)"):
                other_documents_box(terms, cats, heading=False)
        with st.expander("The covenant handbook (PDF)"):
            st.markdown(f"[Download *Leveraged Finance 101: A Covenant Handbook*]({HANDBOOK_URL}) (Simpson Thacher, "
                        "2022, free on the firm's website). The categories and the 'p.' page numbers here follow it.")
    # the two compact covenant slides (on by default; the detailed covenant slides stay available, unticked)
    EXPORT["title"] = "Covenants: key findings"
    srows, sbullets = K.summary_slide(cats, terms, result)
    record(["Verdict and main point"], [R(n, [C(pt, col)]) for n, col, pt in srows], "Category", slide_left=True)
    comment(sbullets)
    tcols, trows, tbullets = K.tests_slide(terms, result, cats)
    if trows:
        EXPORT["title"] = "Covenant tests and headroom"
        record(tcols, [R(n, [C(x, col) for x, col in cells]) for n, cells in trows], "Test")
        comment(tbullets)
    EXPORT["title"] = "Covenant scorecard"
    for group, members in K.scorecard(cats):
        table(["Verdict", "In short", "Terms checked"], [
            R(c.name, [C(c.verdict, c.color), C(c.summary), C(f"{len(c.checked)} of {len(c.items)}")],
              href=f"#cat-{c.id}", name_tip=c.what)
            for c in members], first=group, col_cls=["left", "left wrap", ""], slide_drop=["Terms checked"])
    worst = [c for c in cats if c.verdict in (K.EXPOSED, K.LOOSER) or c.color == flags.RED]
    comment([f"{c.name}: {c.verdict.lower()}. {c.summary}" for c in worst][:5] or
            ["Every category read so far is standard or tighter than the handbook's typical terms."])
    st.caption("Hover over a covenant's name (dotted underline) to see what it means. "
               "Green: standard or tighter than typical. Yellow: looser than typical (weaker for us). Red: a "
               "standard protection is missing, or a test breaks. Grey: not checked yet. No colour: for "
               "information (the handbook gives no typical term).")
    for c in cats:
        with st.container(border=True, key=f"cat_{c.id}"):
            st.markdown(f"<div class='anchor' id='cat-{c.id}'></div>", unsafe_allow_html=True)
            st.subheader(c.name, anchor=False, help=c.what)
            pages = f" · see handbook p.{c.pages}" if c.pages else " · beyond the handbook"
            st.markdown(f"<span class='chip' style='{colour_css(c.color)}'>{esc(c.verdict)}</span>"
                        f"<span style='opacity:.6;font-size:.85rem'>{esc(pages)}</span>", unsafe_allow_html=True)
            st.markdown(f"**What it is.** {esc(c.what)}")
            EXPORT["sheet"], EXPORT["title"] = "Covenant terms", f"Covenants: {c.name}"
            nums = any(i.numbers for i in c.items)
            cols = ["What our documents say", "Compared with typical"] + (["Our numbers"] if nums else []) + \
                   ["Page and quote"]
            rows = []
            for i in c.items:
                cells = [C(i.says), C(i.verdict, i.color, K.UNCHECKED_TIP if i.verdict == K.UNCHECKED else "",
                                      under=i.typical)]
                if nums:
                    cells.append(C(i.numbers, i.colour or ""))
                cells.append(C(i.where, under=i.quote))
                rows.append(R(i.name, cells, name_tip=i.definition or ""))
            table(cols, rows, first="Term", col_cls=["left wrap"] * len(cols), slide=False)
            if c.meaning:
                st.markdown("**What it means for us**")
                bullets(c.meaning)
            if c.id in CAT_TABLES:
                show_scenario_tables(terms, choice, result, CAT_TABLES[c.id])
            st.markdown("<a class='more' href='#key-findings' target='_self'>↑ Back to the key findings</a>",
                        unsafe_allow_html=True)
            if c.id == "rp":
                note("Dividends and buybacks year by year, against free cash flow: see Free cash flow on the Cash flow, debt capacity "
                     "and liquidity tab.", small=True)


def bond_title(terms: dict) -> str:
    """'SM Energy Company: 6.750% Senior Notes due 2029 (6.750% coupon, matures Aug 1, 2029)'."""
    company = terms.get("company") or "Unknown company"
    bond = terms.get("our_bond") or {}
    if not bond:
        return f"{company}: no bond indenture read yet"
    parts = []
    if bond.get("coupon") is not None:
        parts.append(f"{bond['coupon'] * 100:.3f}% coupon")
    try:
        d = dt.date.fromisoformat(str(bond.get("maturity_date"))[:10])
        parts.append(f"matures {d.year}" if bond.get("maturity_year_only") else
                     f"matures {d.strftime('%b')} {d.day}, {d.year}")
    except ValueError:
        pass
    name = bond.get("name") or bond.get("short_name") or "our bond"
    return f"{company}: {name}" + (f" ({', '.join(parts)})" if parts else "")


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
