"""Credit Wizard screens: the pitch report from the team's own slide deck (engine/deck_report.py).

Shown in two places: on the Pitch Report tab ("Build the report from: your own slide deck"), where the app's own
results fill whatever the deck leaves out, and on the start page of "Interpret the Results", for a team that has only
its deck. Run by app.py in its own namespace, in order (see ui/__init__.py); it only defines functions, which are
called later."""
from __future__ import annotations

from engine import deck_report as dreport
from engine import pitch_report as preport
from engine import report_docx

DECK_INTRO = """Upload the pitch deck the team already made (**PowerPoint .pptx**, or a **PDF** of the slides; from
Google Slides or Keynote, export one of those). The app reads every slide and pulls out what the two-page pitch
report needs: the company and bond, the analysts and the call, the bond's terms, the thesis, the paragraphs about the
business, the risks and mitigants, recent events, and FCCR, leverage, recovery and expected loss where the slides
show them. You then check and fix every field before the report is made. Nothing is made up: anything the deck does
not have says **Missing info** on the report."""
DECK_AI = """The app's own reading works best on slides with clear titles ("Investment Thesis", "Key Risks",
"Management") and labelled terms ("Coupon: 6.875%"). If it missed things, your AI chat can read the deck instead
(free, the same route as the credit story): download the file, attach it in your AI (Claude preferred) with the
message below, and paste the reply back. Every quote and number it gives is checked against the slides."""
LIKELIHOODS = ["", "Low", "Medium", "High"]


def deck_word(header, sections):
    """The deck's report as a Word file, made once per content; None if it fails (the PDF still works)."""
    key = repr((header, [(s.title, s.paragraphs, repr(s.figure)) for s in sections]))
    got = ss.get("deck_docx_made")
    if got and got[0] == key:
        return got[1]
    try:
        data = report_docx.build(header, sections)
    except Exception as e:                          # noqa: BLE001  (no Word file: the PDF still works)
        st.caption(f"No Word copy here ({plain_reason(e)}); the PDF has the report.")
        return None
    ss["deck_docx_made"] = (key, data)
    return data


def deck_read(data: bytes, name: str):
    """The deck, read once per upload (kept for the visit)."""
    fp = docs_engine.fingerprint(data)
    got = ss.get("deck_read")
    if got and got[0] == fp:
        return got[1]
    deck_ = dreport.read(data, name)
    ss["deck_read"] = (fp, deck_)
    return deck_


def _seed_frames(pulled, sig: str) -> None:
    """The tables the team edits, made fresh for each new deck or AI reply."""
    ss["deck_df_thesis"] = pd.DataFrame({"Thesis bullet": pulled.thesis or [""]})
    ss["deck_df_risks"] = pd.DataFrame(
        [[r.get("risk", ""), r.get("likelihood", ""), r.get("text", ""), r.get("mitigant", "")] for r in pulled.risks]
        or [["", "", "", ""]], columns=["Risk", "Likelihood", "What it does", "Mitigant"])
    ss["deck_df_events"] = pd.DataFrame(
        [[e.get("when", ""), e.get("what", ""), e.get("meaning", "")] for e in pulled.events] or [["", "", ""]],
        columns=["When", "What happened", "What it means for bondholders"])
    cols = sorted({c for k in ("fccr", "net_leverage") for case in (pulled.figures.get(k) or {}).values()
                   for c in case}, key=lambda c: (0 if c.endswith("A") else (1 if c == "LTM" else 2), c))
    if not cols:
        y = dt.date.today().year
        cols = [f"{y - 1}A", f"{y}P", f"{y + 1}P", f"{y + 2}P"]
    rows = []
    for k, name in (("fccr", "FCCR"), ("net_leverage", "Net leverage")):
        for case in dreport.CASES:
            got = (pulled.figures.get(k) or {}).get(case) or {}
            rows.append([f"{name}, {case.lower()}"] + [got.get(c) for c in cols])
    ss["deck_df_figures"] = pd.DataFrame(rows, columns=["Row"] + cols)
    ss["deck_sig"] = sig


def _where(pulled, key: str) -> str:
    n = pulled.where.get(key)
    return f"From slide {n}." if n else "Not found in the deck."


def _edited_figures(df) -> dict:
    out = {}
    for _, r in df.iterrows():
        label = str(r["Row"])
        key = "fccr" if label.startswith("FCCR") else "net_leverage"
        case = "Downside case" if "downside" in label.lower() else "Base case"
        vals = {}
        for c in df.columns[1:]:
            try:
                v = clean(r[c])
                v = float(str(v).rstrip("xX")) if v not in (None, "") else None
            except ValueError:
                v = None
            if v is not None:
                vals[dreport.period(c) or str(c)] = v
        if vals:
            out.setdefault(key, {})[case] = vals
    return out


def _rows(df, cols: list) -> list:
    out = []
    for _, r in df.iterrows():
        vals = [str(clean(r[c]) or "").strip() for c in cols]
        if any(vals):
            out.append(vals)
    return out


def show_deck_report(company: str = "", bond: str = "", app_export: dict | None = None, app_story=None,
                     app_facts: dict | None = None) -> None:
    """Upload a deck, check what was pulled, download the report. The app's own results (app_export, app_story,
    app_facts), when there are any, fill what the deck leaves out."""
    app_facts = dict(app_facts or {})
    has_results = bool((app_export or {}).get("tables"))
    st.markdown(md(DECK_INTRO))
    up = st.file_uploader("Your pitch deck (.pptx or .pdf)", type=["pptx", "pdf"], key="deck_file")
    if up is None:
        st.caption("Old .ppt files: open them in PowerPoint and save as .pptx first.")
        return
    try:
        deck_ = deck_read(up.getvalue(), up.name)
    except docs_engine.DocumentError as e:
        st.error(md(f"The deck could not be read: {e}"))
        return
    app_pull = dreport.pull(deck_)

    # ---- optional: the team's AI reads the deck
    ai = None
    reply = ""
    with st.expander("Optional: let your AI read the deck instead (free)", expanded=False):
        st.markdown(md(DECK_AI))
        st.download_button("Download the deck file for your AI (.txt)",
                           data=dreport.deck_file(deck_, company, bond).encode("utf-8"),
                           file_name=f"{slug(up.name.rsplit('.', 1)[0])}_deck_for_your_AI.txt", mime="text/plain",
                           key="deck_ai_file")
        st.code(dreport.first_message(), language=None, wrap_lines=True)
        reply = st.text_area("Paste the AI's reply here, then press Ctrl + Enter", key="deck_reply", height=100)
        if (reply or "").strip():
            try:
                ai = dreport.read_reply(reply, deck_)
                st.success("The AI's reading is used below; the app's own reading fills anything it left out.")
            except dreport.ReplyError as e:
                st.error(md("This reply could not be used: " + "; ".join(e.problems)))
                if e.message:
                    st.code(e.message, language=None, wrap_lines=True)
    pulled = dreport.merge(app_pull, ai)

    found = pulled.found()
    st.success(md(f"Read **{deck_.doc.page_count} slides** ({deck_.kind}). Found: " + (", ".join(found) or "nothing "
                  "the report uses yet; fill the fields below or try the AI option above") + "."))
    with st.expander("What the app read on each slide"):
        st.dataframe(pd.DataFrame([[n, t, dreport.kind_of(t) or "-"] for n, t, _ in deck_.slides()],
                                  columns=["Slide", "Title", "Used for"]), hide_index=True, width="stretch")

    sig = f"{docs_engine.fingerprint(up.getvalue())}-{zlib.crc32((reply or '').encode()) if ai else 0}"
    if ss.get("deck_sig") != sig:
        _seed_frames(pulled, sig)
    k = lambda name: f"deck_{name}_{sig}"
    if pulled.problems:
        st.warning(md(f"{len(pulled.problems)} thing{'s' if len(pulled.problems) != 1 else ''} the AI gave did not "
                      "check out against the slides; check them below before printing:\n\n"
                      + "\n".join(f"- **{dreport.LABELS.get(key, key)}**: {why}" for key, why in pulled.problems.items())))

    # ---- check and fix every field
    fallback = {"company": company if company != "Company" else "", "bond": bond,
                "call": deck_call() if "deck_call" in globals() else ""}
    fallback.update({key: str(app_facts.get(key) or "") for key in dreport.FACT_KEYS})
    values = {}
    with st.container(border=True):
        st.markdown("**Check what was pulled from the deck.** Fix anything wrong; blank fields say Missing info.")
        c1, c2 = st.columns(2)
        for i, key in enumerate(("company", "bond", "analysts", "industry")):
            values[key] = (c1 if i % 2 == 0 else c2).text_input(
                dreport.LABELS[key], value=pulled.values.get(key) or fallback.get(key, ""), key=k(key),
                help=_where(pulled, key))
        c1, c2 = st.columns(2)
        calls = ["", *cstory.CALLS]
        start = pulled.values.get("call") or fallback.get("call") or ""
        values["call"] = c1.selectbox("Recommendation", calls, index=calls.index(start) if start in calls else 0,
                                      key=k("call"), help=_where(pulled, "call"))
        values["scorecard"] = c2.text_input(dreport.LABELS["scorecard"], value=pulled.values.get("scorecard", ""),
                                            key=k("scorecard"), help=_where(pulled, "scorecard"))
        values["scorecard_note"] = st.text_input(dreport.LABELS["scorecard_note"],
                                                 value=pulled.values.get("scorecard_note", ""), key=k("scorecard_note"))
        st.markdown("*The bond's terms*")
        cols = st.columns(3)
        for i, key in enumerate(dreport.FACT_KEYS):
            values[key] = cols[i % 3].text_input(dreport.LABELS[key], value=pulled.values.get(key) or
                                                 fallback.get(key, ""), key=k(key), help=_where(pulled, key))
        logo = st.file_uploader("Company logo (PNG or JPG, optional)", type=["png", "jpg", "jpeg"], key="deck_logo")

    with st.container(border=True):
        st.markdown("**The thesis and the paragraphs** (2 to 3 sentences each fit the two pages best)")
        thesis_df = st.data_editor(ss["deck_df_thesis"], num_rows="dynamic", hide_index=True, width="stretch",
                                   key=k("ed_thesis"))
        texts = {}
        for key in dreport.TEXT_KEYS:
            texts[key] = st.text_area(dreport.LABELS[f"texts.{key}"], value=pulled.texts.get(key, ""), height=80,
                                      key=k(f"t_{key}"), help=_where(pulled, f"texts.{key}"))
        st.markdown("*Risks and mitigants* (up to 4, worst first)")
        risks_df = st.data_editor(ss["deck_df_risks"], num_rows="dynamic", hide_index=True, width="stretch",
                                  key=k("ed_risks"), column_config={"Likelihood": st.column_config.SelectboxColumn(
                                      options=LIKELIHOODS)})
        st.markdown("*Recent events* (up to 3)")
        events_df = st.data_editor(ss["deck_df_events"], num_rows="dynamic", hide_index=True, width="stretch",
                                   key=k("ed_events"))

    with st.container(border=True):
        st.markdown("**Figures from the deck**")
        if has_results:
            st.caption("The app's own results (worked out from your model and the filings) are used for FCCR, "
                       "leverage, recovery and expected loss; these deck figures fill only what the app has none of.")
        else:
            st.caption("FCCR and net leverage show on the report only with both the base and the downside rows. "
                       "Use P after projected years (2027P) and A after actual ones.")
        figs_df = st.data_editor(ss["deck_df_figures"], hide_index=True, width="stretch", key=k("ed_figures"),
                                 disabled=["Row"])
        c = st.columns(4)
        rec = c[0].text_input("Recovery (%)", value=("" if pulled.figures.get("recovery") is None else
                                                     f"{pulled.figures['recovery']:g}"), key=k("f_recovery"),
                              help=_where(pulled, "figures.recovery"))
        pd_ = c[1].text_input("Chance of default (1 yr)", value=pulled.figures.get("default_chance", ""),
                              key=k("f_pd"), help=_where(pulled, "figures.default_chance"))
        lgd = c[2].text_input("Loss if it defaults", value=pulled.figures.get("loss_given_default", ""),
                              key=k("f_lgd"), help=_where(pulled, "figures.loss_given_default"))
        el = c[3].text_input("Expected loss a year", value=pulled.figures.get("expected_loss", ""), key=k("f_el"),
                             help=_where(pulled, "figures.expected_loss"))

    # ---- the report, through the same builder as the rest of the tab
    figures = _edited_figures(figs_df)
    try:
        figures["recovery"] = float(str(rec).strip().rstrip("%")) if str(rec).strip() else None
    except ValueError:
        figures["recovery"] = None
        st.warning("Recovery must be a number (a percent), so it is left out.")
    pct = lambda v: (v.strip() if "%" in v else f"{v.strip()}%") if str(v).strip() else ""
    figures.update({"default_chance": pct(pd_), "loss_given_default": pct(lgd), "expected_loss": pct(el)})
    thesis = [t for t, in _rows(thesis_df, ["Thesis bullet"])]
    risks = [{"risk": a, "likelihood": b, "text": c_, "mitigant": d} for a, b, c_, d in
             _rows(risks_df, ["Risk", "Likelihood", "What it does", "Mitigant"])]
    events = [{"when": a, "what": b, "meaning": c_} for a, b, c_ in
              _rows(events_df, ["When", "What happened", "What it means for bondholders"])]
    kept = {}                                  # an AI text kept as it was, though it did not check out
    for key, why in pulled.problems.items():
        if key.startswith("texts.") and texts.get(key[6:]) == pulled.texts.get(key[6:]):
            kept[key] = why
        elif key.startswith("thesis.") and int(key[7:]) < len(thesis) and \
                int(key[7:]) < len(pulled.thesis) and thesis[int(key[7:])] == pulled.thesis[int(key[7:])]:
            kept[key] = why
    facts = {**{key: v for key, v in app_facts.items() if key not in dreport.FACT_KEYS},
             **dreport.facts_from(values, issuer=values.get("company") or company)}
    if "clean_price" in app_facts and "clean_price" not in facts and not values.get("price"):
        facts["clean_price"] = app_facts["clean_price"]
    team = dreport.team_from(values, logo.getvalue() if logo is not None else None)
    export = dreport.export_from(figures, app_export, values.get("call_schedule", ""))
    story = dreport.story_from(events, app_story)
    writing = dreport.writing_from(texts, thesis, risks, kept)
    parts = preport.sections(export, facts, story, writing, team)
    made = preport.build(export, facts, story, writing, team)
    if os.environ.get("CREDIT_DUMP_REPORT"):        # tests only: the report as the screen makes it
        Path(os.environ["CREDIT_DUMP_REPORT"]).write_bytes(made.pdf)
    with st.container(border=True):
        st.markdown("**Your pitch report**")
        if not made.fits:
            st.warning(f"The report runs to {made.pages} pages even at the smallest text size: shorten the "
                       "paragraphs or the thesis.")
        name = slug(values.get("company") or company or "company")
        c1, c2 = st.columns(2)
        c1.download_button(f"Download the pitch report (PDF, {made.pages} pages)", data=made.pdf,
                           file_name=f"{name}_pitch_report.pdf", mime="application/pdf", key="deck_report_pdf",
                           type="primary", width="stretch")
        word = deck_word(preport.header(team, facts), parts)
        if word is not None:
            c2.download_button("Download as Word (.docx)", data=word, file_name=f"{name}_pitch_report.docx",
                               mime=report_docx.MIME, key="deck_report_docx", width="stretch",
                               help="The same report as an editable Word document. Word does not squeeze it to "
                                    "two pages, so it may run a little longer than the PDF.")
        gaps = preport.gaps(parts)
        if gaps:
            with st.expander(f"Missing info to fill ({len(gaps)})"):
                st.dataframe(pd.DataFrame(gaps, columns=["Section", "What is missing"]), hide_index=True,
                             width="stretch")
        with st.expander("Preview", expanded=False):
            try:
                import pypdfium2 as pdfium
                doc = pdfium.PdfDocument(made.pdf)
                for i in range(len(doc)):
                    st.image(doc[i].render(scale=1.4).to_pil(), width="stretch")
            except Exception as e:                  # noqa: BLE001  (no preview: the download still works)
                st.caption(f"No preview here ({plain_reason(e)}); the download above has the report.")
