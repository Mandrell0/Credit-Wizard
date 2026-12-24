"""Credit Wizard screens: the Pitch Report tab (a standard two-page PDF of the whole pitch, also as a Word file).

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

from engine import default_history as dh
from engine import pitch_report as preport
from engine import report_docx

REPORT_INTRO = """**The pitch report**: the whole pitch on two pages, in CREDIT's standard format and Virginia Tech
colours: what the company is and where its revenue comes from, our thesis, the bond's terms, how strict the
covenants are, FCCR against the buy floors (**1.50x** in the base case, **1.25x** in the downside), the risks and their mitigants,
maturities, recovery and expected loss, the industry and peers, management and capital allocation, how we expect it
to do until maturity, and our scorecard rating.

The numbers come from the other tabs. The story comes from the Credit Story tab. Your AI writes the short
paragraphs about the business (step 2). Anything not there yet says **Missing info** in grey, so you can see what
to fill."""
REPORT_EXAMPLE = ROOT / "fixtures" / "pitch_report"
REPORT_FROM_APP, REPORT_FROM_DECK = "The app's results (steps below)", "Your own slide deck"


def check_report_reply(reply: str, key: tuple, _docs: list, _allowed: tuple):
    try:
        return preport.read_reply(reply, _docs, _allowed)
    except cstory.ReplyError as e:
        return e


def example_report_writing(allowed: tuple):
    """The XPO example paragraphs (checked against the XPO sample documents), or None."""
    try:
        docs = [docs_engine.load(d, p.stem) for d in EXAMPLE_DOCS for p in sorted(d.glob("*.json"))]
        return preport.read_reply((REPORT_EXAMPLE / "xpo_report.json").read_text(encoding="utf-8"), docs, allowed)
    except Exception:                                # noqa: BLE001  (fixtures missing: no example)
        return None


def report_pages(pdf: bytes, scale: float = 1.4) -> list:
    """The PDF's pages as pictures, for the preview."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    return [doc[i].render(scale=scale).to_pil() for i in range(len(doc))]


def report_word(header, sections):
    """The report as a Word file, made once per content (a rerun that changes nothing reuses it); None if it fails,
    so the PDF download still works."""
    key = repr((header, [(s.title, s.paragraphs, repr(s.figure)) for s in sections]))
    got = st.session_state.get("report_docx_made")
    if got and got[0] == key:
        return got[1]
    try:
        data = report_docx.build(header, sections)
    except Exception as e:                          # noqa: BLE001  (no Word file: the PDF above still works)
        st.caption(f"No Word copy here ({plain_reason(e)}); the PDF has the report.")
        return None
    st.session_state["report_docx_made"] = (key, data)
    return data


def show_pitch_report_tab(company: str, bond: str, terms: dict, cap: dict, read_docs: list) -> None:
    st.subheader("Build the Pitch Report")
    st.markdown(md(REPORT_INTRO))
    xpo = bool(globals().get("use_samples")) or company.upper().startswith("XPO")
    secs = deck.sections(list(EXPORT["tables"]), dict(EXPORT["notes"]), dict(EXPORT["charts"]))
    facts = deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))
    allowed = deck_writer.allowed_numbers(secs, facts)
    story = ss.get("credit_story_obj")
    source = st.radio("Build the report from", [REPORT_FROM_DECK, REPORT_FROM_APP], key="report_source",
                      horizontal=True, captions=["Upload the deck the team already made; the app's results fill "
                                                 "what the deck leaves out.",
                                                 "The numbers from the other tabs, the story from the Credit Story "
                                                 "tab, the paragraphs from your AI."])
    if source == REPORT_FROM_DECK:
        show_deck_report(company, bond, dict(EXPORT), story, facts)
        return

    # ---- step 1: what only the team knows
    with st.container(border=True):
        st.markdown("**Step 1.** The team's part")
        c1, c2 = st.columns(2)
        analysts = c1.text_input("Analysts", key="report_analysts", placeholder="e.g. Firstname Lastname, Firstname Lastname",
                                 help="Every analyst on the pitch, as they should appear on the report.")
        industry = c2.text_input("Industry", key="report_industry", placeholder="e.g. Trucking: less-than-truckload")
        if not (industry or "").strip() and company:
            try:
                found = dh.lookup_sic(company, online=False) or dh.lookup_sic(company)
            except Exception:                      # noqa: BLE001  (SEC not answering: the box stays empty)
                found = None
            if found and found.get("sic_name"):
                industry = found["sic_name"]
                c2.caption(md(f"Left empty, so the report uses SEC's industry for {company}: **{industry}**. Type "
                              "your own to replace it."))
        c3, c4 = st.columns(2)
        scorecard = c3.text_input("Our scorecard rating", key="report_scorecard", placeholder="e.g. Ba1",
                                  help="The rating from the team's scorecard. The report explains what it means.")
        logo = c4.file_uploader("Company logo (PNG or JPG)", type=["png", "jpg", "jpeg"], key="report_logo",
                                help="Top right of page 1. Without it, the report shows an empty box.")
        note_ = st.text_area("What drove the scorecard (optional)", key="report_scorecard_note", height=68,
                             placeholder="One or two sentences: the factors that moved the score.")
        call_radio("report_call")
        if story is None:
            st.caption("No credit story yet: the thesis and risks fill in once the Credit Story tab has one.")

    # ---- step 2: the AI's paragraphs
    writing = None
    example = example_report_writing(allowed) if xpo else None
    with st.container(border=True):
        st.markdown("**Step 2.** The paragraphs about the business, written by your AI")
        if example is not None and st.checkbox("Use the XPO example paragraphs", key="report_example",
                                               value=bool(globals().get("use_samples")),
                                               help="Written before from the XPO sample documents and checked. "
                                                    "Untick it to write your own company's."):
            writing = example
            st.caption("The XPO example: every sentence's page and quote checked against the sample documents.")
        else:
            docs = story_documents(read_docs)
            if not docs:
                st.info("Add the company's 10-K, 10-Qs and earnings call or presentation first (in the sidebar or "
                        "the Slides and Downloads tab). Until then those paragraphs say Missing info.")
            else:
                maturity = facts.get("maturity", "")
                text = preport.report_file(company, bond, docs, secs, facts, call=deck_call(), maturity=maturity,
                                           story=story)
                st.download_button("Download the file for your AI (.txt)", data=text.encode("utf-8"),
                                   file_name=f"{slug(company)}_pitch_report_for_your_AI.txt", mime="text/plain",
                                   key="report_file")
                st.markdown("Attach it in your AI (Claude preferred) with this message:")
                st.code(preport.first_message(), language=None, wrap_lines=True)
                reply = st.text_area("Paste the AI's reply here, then press Ctrl + Enter", key="report_reply", height=100)
                if (reply or "").strip():
                    got = check_report_reply(reply, (zlib.crc32(reply.encode()),), docs, allowed)
                    if isinstance(got, cstory.ReplyError):
                        st.error(md("This reply could not be used: " + "; ".join(got.problems)))
                        if got.message:
                            st.code(got.message, language=None, wrap_lines=True)
                    else:
                        writing = got
        if writing is not None:
            bad = writing.problems()
            if bad:
                st.warning(md(f"{len(bad)} paragraph{'s' if len(bad) != 1 else ''} to check before printing (the "
                              "figures are not in the quotes given or the results):\n\n"
                              + "\n".join(f"- **{w}**: {why}" for w, _, why in bad)))
            else:
                st.success("Every paragraph checked out against its page and quote.")

    # ---- step 3: the report
    with st.container(border=True):
        st.markdown("**Step 3.** The report")
        logo_bytes = logo.getvalue() if logo is not None else None
        if logo_bytes is None and writing is not None and writing is example and \
                (REPORT_EXAMPLE / "xpo_logo.png").exists():
            logo_bytes = (REPORT_EXAMPLE / "xpo_logo.png").read_bytes()
        short_bond = str(((terms or {}).get("our_bond") or {}).get("name") or bond)
        team = preport.Team(analysts=analysts, industry=industry, company=company, bond=short_bond, call=deck_call(),
                            scorecard=scorecard, scorecard_note=note_, logo=logo_bytes)
        parts = preport.sections(dict(EXPORT), facts, story, writing, team)
        made = preport.build(dict(EXPORT), facts, story, writing, team)
        if os.environ.get("CREDIT_DUMP_REPORT"):        # tests only: the report as the tab makes it
            Path(os.environ["CREDIT_DUMP_REPORT"]).write_bytes(made.pdf)
        if not made.fits:
            st.warning(f"The report runs to {made.pages} pages even at the smallest text size: shorten the AI's "
                       "paragraphs or the scorecard note.")
        c1, c2 = st.columns(2)
        c1.download_button(f"Download the pitch report (PDF, {made.pages} pages)", data=made.pdf,
                           file_name=f"{slug(company)}_pitch_report.pdf", mime="application/pdf",
                           key="report_pdf", type="primary", width="stretch")
        word = report_word(preport.header(team, dict(facts or {})), parts)
        if word is not None:
            c2.download_button("Download as Word (.docx)", data=word, file_name=f"{slug(company)}_pitch_report.docx",
                               mime=report_docx.MIME, key="report_docx", width="stretch",
                               help="The same report as an editable Word document. Word does not squeeze it to "
                                    "two pages, so it may run a little longer than the PDF.")
        gaps = preport.gaps(parts)
        if gaps:
            with st.expander(f"Missing info to fill ({len(gaps)})"):
                st.dataframe(pd.DataFrame(gaps, columns=["Section", "What is missing"]), hide_index=True,
                             width="stretch")
        with st.expander("Preview", expanded=False):
            try:
                for img in report_pages(made.pdf):
                    st.image(img, width="stretch")
            except Exception as e:                  # noqa: BLE001  (no preview: the download still works)
                st.caption(f"No preview here ({plain_reason(e)}); the download above has the report.")
