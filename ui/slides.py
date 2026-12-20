"""The Slides and Downloads tab: formats, pre-making the deck, the AI's writing, the call and storyline, the slide list
and the download buttons.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


# =================================================================== slides

DETAIL_HELP = ("**Full detail** puts the slide's whole table on it, every row and every year, with the number "
               "cards above it, exactly as that result shows in its tab (made smaller to fit, or carried onto a "
               "second slide). **Headings only** shows a short list instead: the name of each line with one number "
               "beside it, the last twelve months (LTM, from the latest 10-Q) where the table has that column, "
               "otherwise its latest year.")


SLIDE_FORMATS = {"Format 1: the XPO deck": "1", "Format 2: the SM Energy deck": "2"}


SLIDE_CHOICES = ["Only the Credit Wizard slides", "The full presentation"]


SLIDE_STEPS = """**How to make the slides**

1. **Choose what to make**: only the Credit Wizard slides, or the full presentation (every slide of the format's
   deck, in its order, with the Credit Wizard slides put where they belong).
2. **Choose the format**: Format 1 is CREDIT's XPO deck, Format 2 its SM Energy deck. The slides are copies of that
   deck's own slides, so the fonts, colours, tables, boxes and spacing are the same (Format 1 uses the full
   width of the slide).
3. **Add the company's documents**: its 10-Ks and management's guidance (earnings call, investor presentation,
   10-Q).
4. **Tick the Credit Wizard slides you want**: choose how much detail each one shows and whether it gets
   commentary.
5. **Full presentation only: have your AI write the slides.** Download the file the app makes, attach it in your
   AI chat with the message shown, and paste the reply back here. Then send your AI the next message the app shows
   for each part, and paste each reply back the same way. The app checks every quote against its page and every
   number against the quotes and the Credit Wizard results; anything that does not check out is left empty and
   listed in "To verify". You can skip this step: the boxes then stay [to write].
   **Pre-make the whole deck** (a tick box under the format) also fills the slides the presentation would
   otherwise leave empty.
6. **Press "Make the slides"**, then download them."""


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
                    "when read, management's guidance, the same way as the build tabs of the \"Build and Improve "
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


def findings_box(secs: list, facts: dict, company: str, bond: str) -> None:
    """Every finding in one file for the user's AI chat, with a first message: to work on the deck or the story
    with Claude (both kinds of slides; the full presentation's step 5 also writes the boxes)."""
    with st.container(border=True):
        st.markdown("**Send the findings to Claude**")
        st.markdown("Every table and note in Credit Wizard, your call and your credit story, in one small text "
                    "file. **Download the file below and attach it in Claude (or your AI of choice), then send the "
                    "message under it.** Use it to brainstorm the deck, to test the call (have the AI argue the "
                    "other side of your Buy, Hold or Sell and see whether your case holds up), or to draft talking "
                    "points (what to say about each slide when you present).")
        lb = edgar_state("slide").get("lookback")
        text = findings_file.findings_file(company, bond, secs, facts, call=deck_call(),
                                           story=story_for_deck(),
                                           events=lookback.for_the_writer(lb) if lb else "",
                                           lessons=ss.get("default_lessons") or (),
                                           call_check=ss.get("call_check") or ())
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
    allowed = deck_writer.allowed_numbers(secs, facts, ss.get("default_lessons") or ())
    rkeys = [f"deck_reply_{fmt}_{zlib.crc32(repr(sig[:2]).encode())}_{i}" for i in range(1, len(ps) + 1)]
    ai_task(one_file.Task("slides", f"The slides (Format {fmt})", "Slides", file_text,
                          answers=tuple((f"slides-{i}", f"Slides, part {i} of {len(ps)}")
                                        for i in range(1, len(ps) + 1))),
            lambda got, rkeys=rkeys: [ss.__setitem__(k, got[f"slides-{i}"]) for i, k in enumerate(rkeys, 1)
                                      if got.get(f"slides-{i}")])
    with st.container(border=True):
        st.markdown("**The slides and the credit story in one file** (optional)")
        st.caption("Asks your AI for the credit story and the slides together, in one chat: one reply fills both.")
        one_file_box(WRITE_KINDS, key="one_file_write")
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


def deck_facts(terms: dict, cap: dict, ytw: float | None) -> dict:
    """The bond's terms for the full presentation's key terms table, from the documents read. Missing ones are left
    out (the slide shows [fill in])."""
    bond = terms.get("our_bond") or {}
    scale = 1000.0 if "million" in str(terms.get("units") or cap.get("units") or "").lower() else 1.0
    out = {"issuer": terms.get("company") or ""}
    if bond.get("secured") is not None:
        out["security"] = "Senior secured" if bond["secured"] else "Senior unsecured"
    if bond.get("coupon") is not None:
        out["coupon"] = f"{bond['coupon'] * 100:.3f}%"
    try:
        d = dt.date.fromisoformat(str(bond.get("maturity_date"))[:10])
        out["maturity"] = str(d.year) if bond.get("maturity_year_only") else d.strftime("%m/%d/%Y")
    except ValueError:
        pass
    if bond.get("principal"):
        out["amount"] = money(float(bond["principal"]) * scale)
    debts = [i for i in (cap.get("instruments") or []) if clean(i.get("principal"))]
    if debts:
        cs = 1000.0 if "million" in str(cap.get("units") or "").lower() else 1.0
        total = sum(float(i["principal"]) for i in debts) * cs
        sec = sum(float(i["principal"]) for i in debts if i.get("secured")) * cs
        out["capital_structure"] = f"{money(total)} total debt, {money(sec)} secured"
    ours = next((i for i in (cap.get("instruments") or []) if i.get("is_our_bond")), None)
    try:
        if ours and ours.get("issue_date"):
            out["issued"] = dt.date.fromisoformat(str(ours["issue_date"])[:10]).strftime("%m/%d/%Y")
    except ValueError:
        pass
    if ytw is not None:
        out["ytw"] = f"{ytw:.3f}%"
    # the Fair price section's Bloomberg inputs (Loss, recovery and value tab), when typed in
    px = {k: ss.get(k) for k, *_ in PRICE_INPUTS}
    if px.get("px_clean") is not None:
        acc = px.get("px_accrued")
        out["price"] = (f"{px['px_clean'] + acc:.2f} / {px['px_clean']:.2f}" if acc is not None
                        else f"{px['px_clean']:.2f} (clean)")
        out["clean_price"] = px["px_clean"]
    if px.get("px_oas") is not None:
        out["spread"] = f"+{px['px_oas']:.0f} bp OAS"
    if px.get("px_duration") is not None:
        out["duration"] = f"{px['px_duration']:.2f}"
    if all(v is not None for v in px.values()):
        f = pricing.fair_value(px["px_clean"], px["px_accrued"], px["px_duration"], px["px_oas"], px["px_fair"])
        out["fair_clean"] = f.fair_clean
        out["fair_value"] = f"{f.fair_clean:.2f} vs {f.clean_price:.2f} today"
    if ss.get("saved_issuer_rating"):
        out["ratings"] = f"S&P {ss['saved_issuer_rating']}"
    return {k: v for k, v in out.items() if v not in (None, "")}


def show_verify(items: list) -> None:
    """The full presentation's to-do list, as on its 'To verify' slides."""
    with st.container(border=True):
        st.markdown(f"**To verify before presenting** ({len(items)} item{'s' if len(items) != 1 else ''}, also on "
                    "the \"To verify\" slides at the end of the deck)")
        st.dataframe(pd.DataFrame(items, columns=["Slide", "What to do"]), hide_index=True, width="stretch")


# ------------------------------------------------------------------- step 4: the slide list, by heading
SLIDE_HEADING_ORDER = ("Standard credit approach", "Home", "EBITDA and covenants", "Cash flow, debt capacity and liquidity",
                       "Loss, recovery and value", "Defaults", "Revenue and cost builds",
                       "Financial statements and peers", "Other results")


SLIDE_PICK_CSS = """<style>
.sl-head{font-weight:700;color:#861F41;font-size:1.02rem;border-bottom:2px solid #E8D9C4;margin:.9rem 0 .25rem;
 padding-bottom:.1rem}
.sl-sub{font-weight:600;color:#5B5048;font-size:.92rem;margin:.35rem 0 .05rem 1.4rem}
.sl-cols{font-size:.78rem;color:#7A6F66;font-weight:600}
[class*="st-key-slrow1_"] [data-testid="stColumn"]:first-child{padding-left:1.4rem}
[class*="st-key-slrow"] [data-testid="stHorizontalBlock"]{gap:.5rem}
</style>"""


def _slide_place(sec) -> tuple:
    """(heading, subheading) for a slide section in the step 4 list."""
    sheet = sec.key.split(" | ", 1)[0]
    if sheet == deck_standard.SHEET:
        return "Standard credit approach", ""
    tab = next((t.get("tab") for t in sec.tables if isinstance(t, dict) and t.get("tab")), "")
    if sheet.startswith("Revenue build"):
        return "Revenue and cost builds", "Revenue build"
    if sheet.startswith("Cost build"):
        return "Revenue and cost builds", "Cost build"
    if sheet == deck_premake.SHEET:
        return "Financial statements and peers", ""
    title = sec.name
    if tab == "EBITDA and covenants" or sheet in ("EBITDA", "Covenant terms", "All scenarios"):
        if sheet == "EBITDA":
            return "EBITDA and covenants", "EBITDA"
        if title.startswith("What the bond lets"):
            return "EBITDA and covenants", "What the bond lets the company do"
        return "EBITDA and covenants", "Covenants"
    if tab == "Loss, recovery and value":
        if title.startswith(("Altman", "Equity cushion", "Expected loss", "Credit default")):
            return tab, "Default risk"
        if title.startswith(("Recovery", "Fair price", "Closest competitors")):
            return tab, "Recovery and value"
        return tab, ""
    if tab:
        return tab, ""
    if sheet == "Terms and sources":
        return "Home", ""
    return "Other results", ""


def slide_rows(secs: list) -> list:
    """The step 4 list: [(heading, [(subheading, [(main section, [downside versions])])])]. A Downside version
    of a slide (another scenario's sheet, or a build's downside) rides on its Base row as a tick."""
    skip = deck.FIXED_SHEETS + ("All scenarios", deck_premake.SHEET, "Default history", deck_standard.SHEET)
    scen = [x.key.split(" | ", 1)[0] for x in secs]
    scen = [sh for sh in dict.fromkeys(scen) if sh not in skip and not sh.startswith(("Revenue build", "Cost build"))]
    first = scen[0] if scen else ""
    keys = {x.key for x in secs}
    mains, downs = [], {}
    for x in secs:
        sheet, rest = x.key.split(" | ", 1) if " | " in x.key else (x.key, "")
        base = None
        if sheet.endswith(" (downside)"):
            base = sheet[:-len(" (downside)")] + " | " + rest
        elif first and sheet in scen and sheet != first:
            base = f"{first} | {rest}"
        if base in keys:
            downs.setdefault(base, []).append(x)
        else:
            mains.append(x)
    groups: dict = {}
    for x in mains:
        h, sub = _slide_place(x)
        groups.setdefault(h, {}).setdefault(sub, []).append((x, downs.get(x.key, [])))
    order = list(SLIDE_HEADING_ORDER) + [h for h in groups if h not in SLIDE_HEADING_ORDER]
    return [(h, list(groups[h].items())) for h in order if h in groups]


STANDARD_HELP = ("Ticks the team's standard set of slides, each with its key takeaways: the title slide, the fair "
                 "price with the bond's terms, EBITDA issuer vs. yours, the covenant key findings and the tests and "
                 "headroom, and four combined slides: free cash flow (Base and Downside), debt maturities and "
                 "liquidity with the refinancing rate, debt capacity and recovery, and the Altman Z-score with loan "
                 "to value, plus the Segment Analysis (one segment each side) and the Revenue and Cost build "
                 "appendices. In the full presentation: capital structure, then maturities and liquidity, then "
                 "debt capacity and recovery; output downside, then free cash flow, then the covenants; Expected "
                 "Loss + Altman Z as the format has it; Mispricing only when there is a fair value.")


STANDARD_WARNING = "Do not check any additional boxes if you only want the standard credit approach."


# what the standard tick adds: (section key or None for the title slide, name, what it shows, what it needs)
STANDARD_LIST = [
    (None, "Title slide", "the company, the bond and your call", ""),
    ("Standard | fair price and bond terms", "Fair price and bond terms",
     "the bond's terms and fair value, in the Executive Summary", "the bond's terms on the Home tab"),
    ("EBITDA | EBITDA: issuer vs. yours", "EBITDA: issuer vs. yours",
     "management's EBITDA against ours, and what the add-backs do to leverage", "the EBITDA tab"),
    (deck_standard.DEFAULTS, "Default history: what it says about our bond",
     "the industry's default record, why companies like ours defaulted and the 5 closest defaults, as risks and "
     "mitigants", "the Defaults tab"),
    ("Revenue build | analysis", "Segment Analysis",
     "one segment each side: its lines to 2030, how they are built, and where they go and why",
     "the company's 10-Ks in step 3"),
    ("Standard | free cash flow", "Free Cash Flow: Base and Downside",
     "cash left after payouts and leverage in both cases", "the Cash flow tab"),
    ("Covenant terms | Covenants: key findings", "Covenants: key findings",
     "the looser terms and what each could cost us", "the covenant terms"),
    ("Covenant terms | Covenant tests and headroom", "Covenant tests and headroom",
     "every test's headroom in the Base and Downside, and the risk in the room", "the covenant terms"),
    ("Standard | debt maturities and liquidity", "Debt Maturities and Liquidity",
     "the maturity walls, liquidity against them and the refinancing rate", "the debt table on the Home tab"),
    ("Standard | debt capacity and recovery", "Debt Capacity and Recovery",
     "how much debt could be added ahead of us and our recovery", "the Debt capacity and Recovery tabs"),
    ("Standard | altman z-score and loan to value", "Altman Z-Score and Loan to Value",
     "default risk and loan to value, on the Expected Loss + Altman Z slide", "the Default risk tab"),
    ("Revenue build | all", "Revenue build (appendix)", "every segment's revenue to the bond's maturity",
     "the company's 10-Ks in step 3"),
    ("Cost build | all", "Cost build (appendix)", "costs, EBITDA and margin by segment",
     "the company's 10-Ks in step 3"),
]


def _standard_ticked() -> None:
    if ss.get("slide_standard"):
        ss.standard_just_ticked = True


def _slide_row(n: int, level: int, name: str, key: str, default: bool, down: list, has_comm: bool,
               std: bool = False) -> tuple:
    """One row of the list: Include | Downside too | Detail | Commentary. Returns (include, downside, detail, notes)."""
    with st.container(key=f"slrow{level}_{n}"):
        c = st.columns([5.4, 1.15, 1.7, 1.25], vertical_alignment="center")
        # the starting tick is part of the key: a graph switched on (which ticks its slide) shows at once
        tag = f"{int(default)}{'s' if std else ''}"           # the standard tick starts every row afresh
        inc = c[0].checkbox(name, value=default, key=f"sl_inc_{key}_{tag}")
        dn = False
        if down:
            d0 = any(d.default for d in down)
            d0 = d0 and not std
            dn = c[1].checkbox("Downside", value=d0, key=f"sl_dn_{key}_{int(d0)}{'s' if std else ''}",
                               help=f"Also make the Downside version of '{name}', right after it.")
        det = c[2].selectbox("Detail", deck.DETAILS, key=f"sl_det_{key}", label_visibility="collapsed",
                             help=DETAIL_HELP)
        com = c[3].checkbox("Notes", value=has_comm, key=f"sl_com_{key}{'s' if std else ''}", help=COMMENTARY_HELP)
    return inc, dn, det, com


def slide_picker(secs: list, company: str) -> list:
    """Step 4: every Credit Wizard slide under its tab's heading, subsections indented; a Downside tick on each
    slide that has a Downside version. Returns the slide requests in list order."""
    st.markdown(SLIDE_PICK_CSS, unsafe_allow_html=True)
    std = st.checkbox("**Standard credit approach**", key="slide_standard", help=STANDARD_HELP,
                      on_change=_standard_ticked)
    if ss.pop("standard_just_ticked", False) and std:
        st.toast(STANDARD_WARNING, icon="⚠️")
    combined = [x for x in secs if x.key.startswith(deck_standard.SHEET + " | ")]
    secs = [x for x in secs if x not in combined]          # made only by the tick: no rows of their own
    standard = []                                          # the sections the tick adds, in its order
    if std:
        st.warning(STANDARD_WARNING)
        have = {x.key: x for x in combined + secs}
        st.markdown("**The standard credit approach adds these slides from Credit Wizard, each with takeaways "
                    "on what it means for the credit:**")
        lines = []
        for key, name, what, needs in STANDARD_LIST:
            if key is None or key in have:
                lines.append(f"- **{name}**: {what}")
                if key is not None:
                    standard.append(have[key])
            else:
                lines.append(f"- <span style='color:#9a9a9a'>{esc(name)}: not yet ({esc(needs)})</span>")
        st.markdown("\n".join(lines), unsafe_allow_html=True)
        secs = [x for x in secs if x.key not in deck_standard.STANDARD_KEYS]     # no second row for them
    hd = st.columns([5.4, 1.15, 1.7, 1.25])
    for col, t in zip(hd, ("Slide (tick to include)", "Downside too", "Detail", "Commentary")):
        col.markdown(f"<div class='sl-cols'>{t}</div>", unsafe_allow_html=True)
    requests, n = [], 0
    ranks = []                                  # each request's place in the standard order
    if std:                                     # the title slide comes with the tick
        requests.append(deck.SlideRequest(None, deck.FULL, True))
        ranks.append(-1)
    else:
        inc, _, det, com = _slide_row(n, 0, deck.TITLE_SLIDE + f": {company}", "title", True, [], False)
        if inc:
            requests.append(deck.SlideRequest(None, det or deck.FULL, com))
            ranks.append(-1)
    for heading, subs in slide_rows(secs):
        st.markdown(f"<div class='sl-head'>{esc(deck_cw.title_case(heading))}</div>", unsafe_allow_html=True)
        for sub, items in subs:
            level = 0
            if sub:
                st.markdown(f"<div class='sl-sub'>{esc(deck_cw.title_case(sub))}</div>", unsafe_allow_html=True)
                level = 1
            for sec, down in items:
                n += 1
                k = f"{zlib.crc32(sec.key.encode()):08x}"
                name = re.sub(r"\s*\((Base case|base case|Base)\)$", "", sec.name) if down else sec.name
                has_c = bool(sec.commentary or sec.row_commentary)
                on = False if std else sec.default           # the tick adds its own slides: nothing ticked
                inc, dn, det, com = _slide_row(n, level, name, k, on, down, has_c and not std, std)
                if inc:
                    requests.append(deck.SlideRequest(sec, det or deck.FULL, com))
                    ranks.append(deck_standard.rank(sec.key))
                if dn:
                    requests += [deck.SlideRequest(d, det or deck.FULL, com) for d in down]
                    ranks += [deck_standard.rank(sec.key)] * len(down)
    st.caption(md("\"Downside too\" adds the same slide for the Downside case right after it. " + DETAIL_HELP))
    if std:                                     # the standard slides join, with commentary, in their own order
        for x in standard:
            requests.append(deck.SlideRequest(x, deck.FULL, True))
            ranks.append(deck_standard.rank(x.key))
        order = sorted(range(len(requests)), key=lambda i: ranks[i])
        requests = [requests[i] for i in order]
    return requests


def deck_call_check(terms: dict, cap: dict) -> None:
    """Milestone 19 C: does the made deck agree with the call? The score and any warnings, above the download
    button (and in the findings file). It only warns: the call and the slides stay as they are."""
    tag = zlib.crc32(ss.slides_bytes)
    if ss.get("deck_bullets_for") != tag:
        try:
            ss["deck_bullets"] = call_check.bullets_of(ss.slides_bytes)
        except Exception:                                # noqa: BLE001  (an unreadable deck: no check)
            ss["deck_bullets"] = []
        ss["deck_bullets_for"] = tag
    facts = deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))
    cc = call_check.check(ss["deck_bullets"], deck_call(), facts.get("fair_clean"), facts.get("clean_price"))
    ss["call_check"] = cc.lines()
    with st.container(border=True):
        st.markdown(md(f"**Does the deck agree with the call ({deck_call() or 'no call made yet'})?** {cc.score}"))
        for w in cc.warnings:
            st.warning(md(w))
        if cc.by_slide:
            with st.expander("Bullets for and against, slide by slide"):
                st.markdown("\n".join(f"- {md(t)}: {f} for, {a} against" for t, f, a in cc.by_slide))


def show_slides_tab(tables: list, notes: dict, charts: dict, company: str, bond: str,
                    terms: dict | None = None, cap: dict | None = None) -> None:
    st.subheader("Make slides from the results")
    st.markdown(md(SLIDE_STEPS))
    what = st.radio("1. What to make", SLIDE_CHOICES, key="slide_what", horizontal=True,
                    captions=["The results as slides, in the format you choose.",
                              "Every slide of the format's deck in its order, emptied of the old company and "
                              "ready for this one, with the Credit Wizard slides you tick put in their place."])
    full = what == SLIDE_CHOICES[1]
    st.markdown("**2. The format**")
    fmt, _, label = slide_format(full)
    premade, premade_texts = [], {}
    if full:
        premade, premade_texts = premake_box(company, fmt)

    secs = interpret.apply(deck.sections(tables, notes, charts) + slide_build_sections() + premade)
    secs = deck_standard.sections(secs, deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))) + secs
    st.markdown("**4. The Credit Wizard slides**" + (" to put in the presentation" if full else ""))
    requests = slide_picker(secs, company)
    plan = slide_wishes_box(secs, company, bond)
    if plan is not None:
        requests = plan.requests
        st.caption(f"{len(requests)} slide{'s' if len(requests) != 1 else ''} from your instructions "
                   "(long sections may add a continuation slide). Clear the instructions to use the ticks again.")
    else:
        st.caption(f"{len(requests)} slide{'s' if len(requests) != 1 else ''} ticked "
                   "(long sections may add a continuation slide).")
    call_and_storyline_box()
    findings_box(secs, deck_facts(terms or {}, cap or {}, ss.get("our_ytw")), company, bond)
    texts, extra, story, sources = {}, {}, "", {}
    if full:
        cw_reqs = [r for r in requests if r.section is not None]          # the title slide is the format's own
        st.caption(f"The presentation keeps every slide of the format and adds these {len(cw_reqs)}.")
        texts, extra, story, sources = deck_writing_box(fmt, cw_reqs, company, bond, secs,
                                        deck_facts(terms or {}, cap or {}, ss.get("our_ytw")))
        texts = {**texts, **premade_texts}
    label_ = "6. Make the full presentation" if full else "6. Make the slides"
    if st.button(label_, type="primary", disabled=not (requests or full), key="make_slides"):
        when = dt.date.today().strftime("%B %Y")
        palette = {k: (v[0], v[1]) for k, v in PALETTE.items()}
        secs_needed = deck_full.estimate_seconds(fmt, requests) if full else deck_cw.estimate_seconds(requests)
        what_ = "the full presentation" if full else f"{len(requests)} slides"
        bar = st.progress(0.0, text=f"Making {what_}: about {secs_needed} seconds.")

        def progress(done: int, total: int) -> None:
            bar.progress(done / total, text=f"Made {done} of {total} slides (about {secs_needed} seconds in all).")
        try:
            report, verify = [], []
            with st.spinner(f"Making {what_}: about {secs_needed} seconds..."):
                if full:
                    facts = deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))
                    built = deck_full.build(fmt, cw_reqs, palette, company, bond, when, facts, texts=texts,
                                            progress=progress, extra=extra, story=story,
                                            call=deck_call(), sources=sources, charts=DECK_CHARTS,
                                            standard=bool(ss.get("slide_standard")))
                    ss.slides_bytes, report, verify = built.data, built.report, built.verify
                else:
                    ss.slides_bytes = deck_cw.build(fmt, requests, palette, company, bond, when, progress, report)
            ss.slides_name = (f"{slug(company)}_" + ("presentation" if full else "slides")
                              + (f"_format{fmt}" if fmt else "") + ".pptx")
            ss.slides_report = report
            ss.slides_verify = verify
        except Exception as e:
            for k in ("slides_bytes", "slides_report", "slides_verify"):
                ss.pop(k, None)
            st.error(md(f"The slides could not be made ({type(e).__name__}: {e})."))
        bar.empty()
    if ss.get("slides_bytes"):
        deck_call_check(terms, cap)
        st.download_button("Download the slides (.pptx)", data=ss.slides_bytes, key="slides_download",
                           file_name=ss.get("slides_name", "slides.pptx"),
                           mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        rep = ss.get("slides_report") or []
        if rep:
            with st.expander("Format check: what the app checked and fixed", expanded=False):
                bullets(rep)
        if ss.get("slides_verify"):
            show_verify(ss.slides_verify)


SECTION_PROBLEMS: list = []     # sections that could not be drawn, for the "What's missing" box


LOAD_PROBLEMS: list = []        # gaps found while reading the terms and the debt table


def _exports():
    ss.export_xlsx_bytes = xl.workbook(EXPORT["tables"], PALETTE, heading=terms.company,
                                       units="Dollar amounts in $ millions, as on the screen. Colours as on the "
                                             "screen.")
    e1, e2 = export_slot.columns(2)
    page = share.html_report(EXPORT["tables"], EXPORT["notes"], EXPORT["charts"], PALETTE, terms.company,
                             bond_title(base_terms).split(": ", 1)[-1], dt.date.today().strftime("%B %d, %Y"),
                             "Dollar amounts in $ millions. Colours as in the app. Made with Credit Wizard."
                             "")
    e2.download_button(
        "Share: download a web page (.html)", key="export_html", data=page.encode("utf-8"),
        file_name=f"{slug(terms.company)}_covenant_results.html", mime="text/html",
        help="One file with every table, its colours, the commentary and any graphs switched on. Send it by email "
             "or Teams: anyone can open it in a browser (no app needed) and print it to PDF.")
    e1.download_button(
        "Download the results (Excel)", key="export_xlsx", data=ss.export_xlsx_bytes,
        file_name=f"{slug(terms.company)}_covenant_results.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        help="Every table on every tab, one sheet per scenario, plus company-wide results, covenant terms and the "
             "terms with their sources.")
