"""Credit Wizard screens: the Slides tab.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# =================================================================== slides

DETAIL_HELP = ("Full detail: the tables and number cards as on the Results tab. Headings only: just the name "
               "of each line, with its main number (LTM where there is one).")


SLIDE_FORMATS = {"Format 1: the XPO deck": "1", "Format 2: the SM Energy deck": "2"}
SLIDE_CHOICES = ["Only the Credit Wizard slides", "The full presentation"]

SLIDE_STEPS = """**How to make the slides**

1. **Choose what to make**: only the Credit Wizard slides, or the full presentation (every slide of the format's
   deck, in its order, with the Credit Wizard slides put where they belong).
2. **Choose the format**: Format 1 is CREDIT's XPO deck, Format 2 its SM Energy deck. The slides are copies of that
   deck's own slides, so the fonts, colours, tables, boxes and spacing are the same (Format 1 uses the full width of
   the slide).
3. **Add the company's documents**: its 10-Ks and, if you have them, management's guidance (earnings call, investor
   presentation, 10-Q). They give the Revenue and Cost build slides (each 10-K is read once through your AI chat and
   saved; the same readings are used in the "Analyze and improve the model" function) and, for the full
   presentation, the pages your AI writes the slides from.
4. **Tick the Credit Wizard slides you want**: choose how much detail each one shows and whether it gets commentary.
5. **Full presentation only: have your AI write the slides.** Download the file the app makes, attach it in your
   AI chat with the message shown and paste the reply back; then send the next message for each part and paste
   each reply. The app checks every quote against its page and every number against the quotes and the Credit
   Wizard results; anything that does not check out is left empty and listed in "To verify". You can skip this
   step: the boxes then stay [to write].
   **Pre-make the whole deck** (a tick box under the format) fills the slides the presentation used to leave
   empty, with nothing to do: the income statement, balance sheet and financial snapshot from the company's
   10-Ks and latest 10-Q on SEC EDGAR, a peer comparison (the peers' own SEC numbers; change the tickers if a
   closer competitor is missing) and the industry charts from FRED. Your AI's file then has these numbers too.
6. **Press "Make the slides"**: a wheel shows while they are made, with about how long it takes. Then download
   them.
7. **Finish them in PowerPoint**: fill in the boxes marked [fill in] on the title slide and paste the company's logo
   where the dashed box says so. In the full presentation, the grey [to write] and [ ] boxes are what is left to
   write, the empty tables and charts are for numbers, and each dashed box says what picture to paste; the
   "To verify" slides at the end (and the list under the download button) say what is left to do and check."""


def slide_format(full: bool = False) -> tuple:
    """(format "1" or "2", None, label): CREDIT's two formats (the team's own decks only)."""
    options = list(SLIDE_FORMATS)
    if ss.get("slide_fmt") not in options:
        ss.slide_fmt = options[0]
    choice = st.radio("Slide format", options, key="slide_fmt", horizontal=True)
    fmt = SLIDE_FORMATS[choice]
    if fmt:
        deck_name = deck_fmt.FORMATS[fmt].name.split("(")[-1].rstrip(")")        # "the XPO deck"
        st.caption(f"Made from copies of {deck_name}'s own slides"
                   + (", spread to the full width of the slide." if deck_fmt.FORMATS[fmt].widen else "."))
        return fmt, None, choice
    return "1", None, choice


SLIDE_BUILD_HELP = ("The Revenue build and Cost build slides come from the 10-Ks (five years of segment numbers) and, "
                    "when read, management's guidance, the same way as the build tabs of the \"Analyze and improve "
                    "the model\" function. Changes made in those tabs during this visit are used.")


PREMAKE_HELP = ("Fills, from what the app can get by itself (no AI, nothing to pay): the income statement, balance "
                "sheet and financial snapshot (five years from the 10-Ks and the last twelve months from the latest "
                "10-Q, as tagged on SEC EDGAR), a peer comparison and the industry charts (FRED). They are added to "
                "the slide list in step 4 and to the file for your AI in step 5, so the writing can quote them.")


@st.cache_data(ttl=86400, show_spinner=False, max_entries=8)
def premake_company(cik: int, ticker: str) -> tuple:
    """(Build or None, message, suggested peers [(ticker, name, cik)]) for the company, from SEC EDGAR."""
    facts, msg = sec_facts.load(cik, fetch=True, keep=mbuild.KEEP_TAGS)
    if facts is None:
        return None, msg, []
    try:
        b = mbuild.gather(facts, ticker)
    except Exception as e:                                   # noqa: BLE001
        return None, f"Not enough tagged 10-K numbers on SEC EDGAR ({e}).", []
    c = mbuild._cols(b.years)[-1]
    rev = (b.hist["revenue"].get(c) or 0.0) * 1000.0
    revs = deck_premake.revenues(deck_premake.frame_year(b.years[-1]))
    peers = deck_premake.peer_candidates(cik, rev, sec_company_list(), revs, most=8,
                                         sic=deck_premake.sic_of(cik) or "")
    return b, "", peers


@st.cache_data(ttl=86400, show_spinner=False, max_entries=8)
def premake_peers(cik: int, ticker: str, chosen: tuple) -> tuple:
    b, _, _ = premake_company(cik, ticker)
    builds, problems = deck_premake.load_peers(b, list(chosen))
    return builds, problems


def premake_box(company: str, fmt: str) -> tuple:
    """The 'Pre-make the whole deck' box: ([slide sections], {chart slot: chart})."""
    on = st.checkbox("Pre-make the whole deck for me", key="slide_premake", help=PREMAKE_HELP,
                     disabled=fmt is None)
    if not on:
        st.caption("Tick to fill the income statement, balance sheet, financial snapshot, peer and industry slides "
                   "from SEC EDGAR and FRED.")
        return [], {}
    rows = sec_company_list()
    found = sec_facts.find(company, rows) if company and company != "Company" else []
    if not found:
        st.warning(md(f"'{company}' was not found on SEC EDGAR (only US-listed companies file there), so these "
                      "slides stay empty."))
        return [], {}
    ticker, name, cik = found[0]
    if len(found) > 1 and found[0][1].lower().rstrip(".") != company.lower().rstrip("."):
        ticker, name, cik = st.selectbox("Which company on SEC EDGAR?", found, key="slide_premake_co",
                                         format_func=lambda r: f"{r[1]} ({r[0]})")
    with st.spinner("Getting the 10-K and 10-Q numbers from SEC EDGAR: about 10 seconds..."):
        b, msg, suggested = premake_company(cik, ticker)
    if b is None:
        st.warning(md(msg))
        return [], {}
    secs = deck_premake.statement_sections(b)
    key = f"slide_peers_{cik}"
    if key not in ss:
        ss[key] = ", ".join(t for t, _, _ in suggested[:deck_premake.PEERS])
    typed = st.text_input("Peers (tickers, separated by commas)", key=key,
                          help="Suggested: listed companies with the closest SEC industry code and revenue. SEC's "
                               "codes are broad, so check them and type a closer competitor's ticker if one is "
                               "missing.")
    chosen, unknown = [], []
    for t in [x.strip().upper() for x in typed.split(",") if x.strip()][:8]:
        hit = next((r for r in rows if r[0].upper() == t), None)
        (chosen.append(hit) if hit and hit[2] != cik else unknown.append(t))
    if unknown:
        st.caption("Not found on SEC EDGAR: " + ", ".join(unknown))
    if chosen:
        with st.spinner(f"Getting {len(chosen)} peers' numbers from SEC EDGAR: about {3 * len(chosen)} seconds..."):
            builds, problems = premake_peers(cik, ticker, tuple(chosen))
        for x in problems:
            st.caption(x)
        peer = deck_premake.peer_section(b, builds)
        if peer:
            secs.append(peer)
    charts = deck_premake.industry_charts(deck_premake.industry_of(cik))
    texts, done = deck_premake.chart_texts(fmt, charts)
    made = [s.name for s in secs] + [f"Industry chart: {w}" for _, w in done]
    st.success(md(f"**Pre-made from {b.company}'s filings:** " + "; ".join(made) + ". They are in the slide list "
                  "below, ticked."))
    return secs, texts


def slide_build_sections() -> list:
    """The Revenue build and Cost build as slide sections, from the 10-Ks and guidance read so far ([] if none)."""
    sample_ok = bool(ss.get("use_samples"))
    with st.expander("3. Add the company's documents (10-Ks and guidance)",
                     expanded=False):
        st.caption(SLIDE_BUILD_HELP)
        c1, c2 = st.columns(2)
        tenks = c1.file_uploader("The company's 10-Ks (.pdf)", type=["pdf"], accept_multiple_files=True,
                                 key="slide_seg_upload", help="The latest 10-K and the one from two years earlier "
                                                              "give five years.")
        guides = c2.file_uploader("Management's guidance (.pdf, optional): earnings call, investor presentation, 10-Q",
                                  type=["pdf"], accept_multiple_files=True, key="slide_gd_upload")
        guides = (guides or []) + paste_box("slide_gd", c2)
        pulled = edgar_box("slide", st)
        tenks = tenks or pulled.get("tenks") or []
        guides = guides + (pulled.get("guides") or [])
        sample = gd_sample = False
        if sample_ok:
            sample = c1.checkbox("Use the XPO sample 10-Ks (2025 and 2023)", key="slide_seg_sample",
                                 disabled=bool(tenks))
            gd_sample = c2.checkbox("Use the XPO sample guidance (Q3 2026)", key="slide_gd_sample",
                                    disabled=bool(guides))
        if not tenks and not sample:
            return []
        readings, pending, _ = tenk_readings(tenks or [], sample)
        if pending:
            show_tenk_paste(pending)
        lists, g_pending, _ = guidance_readings(with_outlook(guides or [], tenks, gd_sample), gd_sample)
        if g_pending:
            show_guide_paste(g_pending)
        if not readings:
            return []
        h = segs.combine(readings)
        if not [x for x in h.segments if segs._key(x) not in ("total", "corporate")]:
            st.info("The 10-Ks give no segment numbers, so there are no build slides.")
            return []
        g = [x for x in guide_engine.combine([items for _, items in lists]) if x.checked]
        key = tuple(sorted((rd.document, len(rd.items)) for rd in readings)) + tuple(
            sorted((d.name, len(items)) for d, items in lists))
        rsimple, csimple = bool(ss.get("simple_rev")), bool(ss.get("simple_cost"))
        out = []
        for case in ("base", "downside"):
            a = segment_analysis(key, h, g, rsimple, case)
            r_ed = ss.get(f"rev_edits_{case}_{int(rsimple)}", {})
            sbuild.compute(a, r_ed)
            c = cost_analysis(key, h, g, rsimple, csimple, case)
            c_ed = ss.get(f"cost_edits_{case}_{int(rsimple)}{int(csimple)}", {})
            if c.segments:
                cbuild.compute(c, a, c_ed)
            if case == "base":                 # the two-half Segment Analysis (the standard credit approach)
                sa = deck_cw.segment_analysis(a, c if c.segments else None, r_ed)
                if sa:
                    out.append(sa)
            out += deck_cw.segment_sections(a, c if c.segments else None, r_ed, c_ed, case)
        st.caption(f"{len(out)} build slides added to the list below ({sum(s.default for s in out)} ticked: the "
                   "downside versions and the cost of each segment are there to tick).")
        return out


COMMENTARY_HELP = ("Commentary: the app writes 4-5 short bullets for each slide from the numbers, following the "
                   "pitch guide: each bullet carries a number, ratios are explained, covenants are judged on "
                   "headroom (about 25% is normal) and on whether the downside case breaks them, FCCR against the "
                   "BUY thresholds (1.5x base, 1.25x downside) and recovery against the ~40% norm for senior "
                   "unsecured bonds. It sits beside the table, or underneath when the table is too wide. Edit the "
                   "wording in PowerPoint before presenting.")


WISH_HELP = ("Optional. Say in your own words what the slides should show or focus on, e.g. 'only the covenant "
             "tests, liquidity and recovery, recovery first, no commentary on the tables' or 'keep it to 8 slides "
             "and focus the commentary on refinancing risk'. Leave it empty to use the ticks above.")


def slide_wishes_box(secs: list, company: str, bond: str):
    """The optional instructions box. Returns the plan from the AI's pasted reply, or None (use the ticks)."""
    with st.expander("Tell the app what you want in the slides (optional)", expanded=False):
        wish = st.text_area("What should the slides show or focus on?", key="slide_wish", help=WISH_HELP,
                            placeholder="e.g. Only covenants, liquidity and recovery. Put recovery first. "
                                        "Focus the commentary on refinancing risk.")
        if not (wish or "").strip():
            st.caption(WISH_HELP)
            return None
        st.markdown("**Step 1.** Copy this (the copy button is at its top right) and paste it into your AI of "
                    "choice (Claude preferred).")
        st.code(wishes.build_prompt(wish, secs, company, bond), language=None, wrap_lines=True, height=160)
        reply = st.text_area("**Step 2.** Paste the AI's response here", key="slide_wish_reply", height=120)
        if not (reply or "").strip():
            st.info("Until a reply is pasted, the ticks above are used.")
            return None
        plan = wishes.read_reply(reply, secs)
        if plan is None:
            st.error("The reply could not be read. Paste the AI's whole reply (it should be one block starting "
                     "with { and ending with }).")
            return None
        if not wishes.same_request(wish, plan.request_echo):
            st.warning("This reply was for a different request. Copy the prompt again (step 1), paste it into "
                       "your AI and paste the new reply.")
            return None
        st.markdown("**What the app will make, in this order:**")
        bullets(plan.understood or ["Nothing"])
        if plan.problems:
            st.markdown("**Left out or not possible:**")
            bullets(plan.problems)
        return plan if plan.requests else None


def findings_box(secs: list, facts: dict, company: str, bond: str, agree=None) -> None:
    """Every finding in one file for the user's AI chat, with a first message: to work on the deck or the story
    with Claude (both kinds of slides; the full presentation's step 5 also writes the boxes)."""
    with st.container(border=True):
        st.markdown("**Send the findings to Claude**")
        st.caption("Every table and note in Credit Wizard, your call and your credit story, in one small text file. "
                   "Attach it in Claude (or your AI of choice) with the message below to brainstorm the deck, test "
                   "the call or draft talking points. A link can't do this: Claude can't open the app, and your "
                   "results are only in your session.")
        lb = edgar_state("slide").get("lookback")
        text = findings_file.findings_file(company, bond, secs, facts, call=deck_call(),
                                           story=story_for_deck(),
                                           events=lookback.for_the_writer(lb) if lb else "",
                                           lessons=ss.get("default_lessons") or (),
                                           agree=findings_file.agree_block(agree) if agree else "")
        ss["findings_text"] = text
        c1, c2 = st.columns([1, 2])
        c1.download_button("Download the findings (.txt)", data=text.encode("utf-8"), key="findings_dl",
                           file_name=f"{slug(company)}_credit_wizard_findings.txt", mime="text/plain")
        c2.caption(f"{len(text.splitlines()):,} lines, about {len(text) // 4:,} tokens: fits easily in one chat.")
        st.markdown("Then paste this as your first message (the copy button is at its top right):")
        st.code(findings_file.first_message(company, bond), language=None, wrap_lines=True)


NO_CALL = "Not made yet"
CALL_HELP = ("Your AI argues all three sides whatever the call. With a call, its case comes first and only its case "
             "(and what would change it) goes in the slides' speaker notes and the recommendation box. The AI never "
             "makes the call itself.")


CALL_KEYS = ("deck_call", "slide_call")


def call_radio(key: str, label: str = "The team's call", where=None) -> str:
    """The team's call, picked here or on the other tab: both pickers show the same call (whichever was changed
    last). Returns "" when none is made yet."""
    where = where or st
    team = ss.get("team_call", NO_CALL)
    if key in ss and ss[key] != ss.get(f"{key}_seen", ss[key]):
        team = ss["team_call"] = ss[key]               # changed here since the last run
        ss[f"{key}_seen"] = team
        if any(k in ss and ss[k] != team for k in CALL_KEYS if k != key):
            st.rerun()                                  # the other picker was drawn already: draw it again
    elif ss.get(key) != team:
        ss[key] = team                                  # changed on the other tab
    c = where.radio(label, (NO_CALL,) + deck_writer.CALLS, horizontal=True, key=key, help=CALL_HELP)
    ss["team_call"] = ss[f"{key}_seen"] = c
    return "" if c == NO_CALL else c


def deck_call() -> str:
    """The team's call (Slides tab or Credit story tab), or "" when none is made yet."""
    c = ss.get("team_call") or NO_CALL
    return "" if c == NO_CALL else c


def deck_lead() -> str:
    """The storyline picked for the deck, or "" (all of them, as the story tells it)."""
    return ss.get("deck_lead") or ""


def story_for_deck() -> str:
    """The credit story for the AI files, led by the storyline picked for the call ("" when none is written)."""
    told = ss.get("credit_story_obj")
    return cstory.writer_text(told, deck_call(), deck_lead()) if told else ""


ALL_LINES = "All of them, as the story tells it"


def call_and_storyline_box() -> None:
    """Pick the call and the storyline each time a deck is made (the Credit story tab shares the call)."""
    with st.container(border=True):
        st.markdown("**Your call and storyline for this deck**")
        call = call_radio("slide_call", "Recommendation")
        told = ss.get("credit_story_obj")
        lines = cstory.storylines(told, call) if told and call else []
        if lines:
            lead = st.radio("The storyline the deck leads with", [ALL_LINES] + lines, key=f"deck_lead_{call}",
                            help="The stories your AI wrote for this call in the Credit story tab. The one picked "
                                 "opens the executive summary and the investment thesis; the others support it.")
            ss["deck_lead"] = "" if lead == ALL_LINES else lead
        else:
            ss["deck_lead"] = ""
            st.caption("Pick a call to choose its storyline." if told else
                       "Write the credit story in the Credit story tab to choose a storyline: its BUY, HOLD and SELL "
                       "cases give the storylines. Until then the slides follow the results.")
        if call:
            st.caption(md(f"The recommendation box reads **{call.upper()}**, and the speaker notes argue its case."))


def slide_documents() -> list:
    """The company's documents added in step 3 (uploads, or the XPO samples), as read by the app."""
    docs = []
    pulled = edgar_state("slide")
    for key, sample_key, samples in (("slide_seg_upload", "slide_seg_sample", sample_tenks),
                                     ("slide_gd_upload", "slide_gd_sample", sample_guidance)):
        sec = pulled.get("tenks" if key == "slide_seg_upload" else "guides") or []
        ups = (ss.get(key) or sec or saved("tenks" if key == "slide_seg_upload" else "guidance")) + (
            (ss.get("slide_gd_pasted") or []) + (sec if ss.get(key) else []) if key == "slide_gd_upload" else [])
        if ups:
            docs += [read_any(u) for u in ups]
        elif ss.get(sample_key) and ss.get("use_samples"):
            docs += [d for d, _ in samples()]
    return docs + list(pulled.get("eightks") or [])


@st.cache_data(show_spinner=False, max_entries=4)
def deck_slots(fmt: str, key: tuple, _requests: list, standard: bool = False, fair: bool = False) -> list:
    """The boxes of the full presentation (key: the format and the Credit Wizard slides placed in it)."""
    return deck_full.build(fmt, _requests, {}, "Company", "", "", {"fair_value": "x"} if fair else {},
                           standard=standard).slots


@st.cache_data(show_spinner=False, max_entries=40)
def check_deck_reply(reply: str, key: tuple, _slots: list, _docs: list, _allowed: tuple):
    try:
        return deck_writer.read_part(reply, _slots, _docs, _allowed)
    except deck_writer.ReplyError as e:
        return e


WRITE_HELP = ("Your AI writes every [to write] box of the presentation as a credit analyst, from the company's "
              "documents (the useful pages of the 10-K and of the guidance, with the liquidity section and the debt "
              "note) and the Credit Wizard results, with a page and a quote for each fact and every sum shown. The file is long and the AI answers in parts so each reply fits: allow a few minutes a "
              "part. Use one chat for all the parts.")


def deck_reply_file(fmt: str, sig: tuple, docs: list) -> Path:
    """Where the AI's replies for this deck are kept: named after the documents' fingerprints, so they are saved
    with a saved company and come back with its documents."""
    fps = sorted(d.fingerprint for d in docs)
    crc = zlib.crc32(repr((fmt, sig, fps)).encode())
    return SEG_CACHE / ("deck_" + "_".join(f[:16] for f in fps[:6]) + f"_{crc:08x}.json")


def deck_replies(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def keep_deck_reply(path: Path, part: int, reply: str) -> None:
    got = deck_replies(path)
    if got.get(str(part)) == reply:
        return
    got[str(part)] = reply
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, indent=1), encoding="utf-8")
    except OSError:
        pass                                 # keeping it is a nicety: the reply still works now


def deck_writing_box(fmt: str, reqs: list, company: str, bond: str, secs: list, facts: dict) -> tuple:
    """Step 5 of the full presentation: the file for the AI and the replies, part by part. Returns (texts, extra)
    for deck_full.build from the replies checked so far."""
    st.markdown("**5. Have your AI write the slides** (optional)")
    docs = slide_documents()
    if not docs:
        st.info("Add the company's 10-K (and guidance, if you have it) in step 3 first: the AI writes the slides from "
                "them. Without it the boxes stay [to write].")
        sec_pull_here("deckw", "the 10-Ks, latest 10-Q and earnings release the AI writes the slides from.")
        return {}, {}, "", {}
    coverage_box(docs)
    st.caption(WRITE_HELP)
    call = deck_call()
    told = ss.get("credit_story_obj")
    lead = deck_lead()
    st.markdown(md(f"**The team's call:** {call or 'not made yet'}. "
                   + ((f"The slides lead with the storyline '{lead}'." if lead else
                       "The slides follow the credit story from the Credit story tab.") if told else
                      "Write the credit story in the Credit story tab first: the slides then follow it.")
                   + " Change the call and storyline above step 5."), unsafe_allow_html=True)
    sig_story = (call, lead)
    sig = (fmt, tuple(r.section.title for r in reqs), sig_story)
    with st.spinner("Listing the boxes to write: about 5 seconds..."):
        slots = deck_slots(fmt, sig[:2], reqs, bool(ss.get("slide_standard")), bool(facts.get("fair_value")))
    ps = deck_writer.parts(slots)
    lb = edgar_state("slide").get("lookback")
    file_text = deck_writer.writing_file(fmt, slots, company, bond, docs, secs, facts, call=call,
                                         headlines=tuple(r.section.title for r in reqs),
                                         events=lookback.for_the_writer(lb) if lb else "",
                                         story=story_for_deck(), lessons=ss.get("default_lessons") or ())
    allowed = deck_writer.allowed_numbers(secs, facts)
    n_boxes = len(deck_writer.ai_slots(slots))
    used = ", ".join(d.name for d in deck_writer.pick_documents(docs))
    st.markdown(md(f"**Step 1.** Download this file ({n_boxes} boxes on {sum(len(x) for x in ps)} slides, in "
                   f"{len(ps)} parts; pages from {used})."))
    st.download_button("Download the file for your AI (.txt)", data=file_text.encode("utf-8"),
                       file_name=f"{slug(company)}_slides_for_your_AI_format{fmt}.txt", mime="text/plain",
                       key="deck_write_file")
    st.markdown("**Step 2.** Attach it in your AI of choice (Claude preferred) with this message (the copy button "
                "is at its top right):")
    st.code(deck_writer.first_message(len(ps)), language=None, wrap_lines=True)
    kept_at = deck_reply_file(fmt, sig[:2], docs)
    kept = deck_replies(kept_at)
    rkeys = [f"deck_reply_{fmt}_{zlib.crc32(repr(sig[:2]).encode())}_{i}" for i in range(1, len(ps) + 1)]
    one_file_deck_story(company, bond, secs, facts, file_text, rkeys, kept)    # the story and slides in one file
    if kept:
        st.caption(md(f"✓ {len(kept)} of {len(ps)} parts already written by your AI for these documents are filled "
                      "in below: only the rest need the AI."))
    out, filled, left = [], 0, 0
    for i in range(1, len(ps) + 1):
        rkey = rkeys[i - 1]
        if rkey not in ss and kept.get(str(i)):
            ss[rkey] = kept[str(i)]
        reply = st.text_area(f"**Step {i + 2}.** Paste the AI's reply to part {i} of {len(ps)} here",
                             key=rkey, height=100)
        if not (reply or "").strip():
            break
        w = check_deck_reply(reply, sig + (i,), slots, docs, allowed)
        if isinstance(w, deck_writer.ReplyError):
            st.error(md("This reply could not be used: " + "; ".join(w.problems)))
            st.markdown("Send this to the AI, then paste its new reply in the box above:")
            st.code(w.message, language=None, wrap_lines=True)
            break
        if w.part and w.part != i:
            st.warning(f"This is the AI's reply to part {w.part}, not part {i}. Paste it in the right box, or ask "
                       f"the AI for part {i}.")
            break
        out.append(w)
        keep_deck_reply(kept_at, i, reply)
        filled += w.filled
        left += len(w.left_out)
        msg = f"Part {i}: {w.filled} box{'es' if w.filled != 1 else ''} filled"
        if w.left_out:
            msg += f", {len(w.left_out)} left empty (they are on the To verify list with the reason)"
        if w.left_out:
            st.warning(md(msg + "."))
        else:
            st.success(md(msg + "."))
        for x in w.problems:
            st.caption(x)
        if i < len(ps):
            st.markdown(f"Send this for part {i + 1}:")
            st.code(deck_writer.next_message(i + 1, len(ps)), language=None, wrap_lines=True)
    if out:
        st.caption(f"So far: {filled} boxes written and checked, {left} left empty, from {len(out)} of {len(ps)} "
                   "parts. Press the button below whenever you like; parts not pasted stay [to write].")
    texts, extra = deck_writer.combine(out)
    if told:                                 # the Credit story tab's story (with the team's edits) goes in the notes
        ds = cstory.deck_story(told)
        notes = deck_writer.story_notes(ds.driver, ds.cases, ds.would_change, call)
    else:
        notes = story_box(deck_writer.story_of(out), call)
    return texts, extra, notes, deck_writer.sources_of(out)


def coverage_box(docs: list) -> None:
    """What the documents cover, before anything is built: each part a credit pitch needs, found or missing."""
    rows = deck_writer.coverage(docs, lookback_done=bool(edgar_state("slide").get("lookback")))
    missing = [r for r in rows if not r[1]]
    with st.container(border=True):
        st.markdown(f"**What the documents cover** ({len(rows) - len(missing)} of {len(rows)} found)")
        st.markdown("\n".join(f"- {'✓' if ok else '✗'} **{what}:** {md(where)}" for what, ok, where in rows))
        if missing:
            st.warning(md("Missing: " + ", ".join(r[0] for r in missing) + ". The AI cannot write boxes that need "
                          "them from a source, so those stay [to write]. Add the documents in step 3 (or pull them "
                          "from SEC EDGAR) before building."))


def story_lines(text: str) -> list:
    """The bullets typed in a story box: one per line, with any leading dash or dot taken off."""
    return [x for x in (" ".join(ln.split()).lstrip("-•* ").strip() for ln in (text or "").splitlines()) if x]
