"""Credit Wizard screens: the Credit story tab.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# ------------------------------------------------------------------------------------------------ the credit story
STORY_INTRO = """**The credit story**: what drives this bond, the case for **BUY**, **HOLD** and **SELL** (each with
several lines of argument, its drawbacks and what would change it), the biggest risks and the recent events. Your own
AI chat writes it from the Credit Wizard results and the company's documents; the app checks every bullet's page,
quote and numbers. The slides then follow it."""
STORY_CSS = """<style>
.cs-driver{font-size:1.08rem;font-weight:600;color:#4A0F22;border-left:5px solid #C8A13A;padding:.35rem .8rem;
 background:#FBF6EC;margin:.2rem 0 .6rem}
.cs-card{border:1px solid #E2D9CC;border-radius:8px;padding:.7rem .9rem .5rem;margin:.5rem 0;background:#FFFFFF}
.cs-title{font-weight:700;color:#861F41;font-size:1.02rem}
.cs-sum{color:#5B5048;font-style:italic;margin:.1rem 0 .35rem}
.cs-card ul,.cs-box ul{margin:.1rem 0 .2rem 1.1rem;padding:0}
.cs-card li,.cs-box li{margin:.18rem 0}
.cs-tag{display:inline-block;font-size:.72rem;font-weight:600;border-radius:9px;padding:0 .45rem;margin-right:.35rem;
 vertical-align:1px;white-space:nowrap}
.cs-numbers{background:#E6EEF8;color:#1F4E79}.cs-business{background:#E7F3E8;color:#1E5B2A}
.cs-industry{background:#EEE7F6;color:#4B2C7A}.cs-events{background:#FFF1D6;color:#7A4B00}
.cs-people{background:#FBE3EA;color:#861F41}.cs-bond{background:#E5F2F2;color:#0F5555}.cs-other{background:#EEE;color:#444}
.cs-src{color:#7A6F66;cursor:help;font-size:.8rem}
.cs-check{color:#B54708;font-weight:600;cursor:help;font-size:.8rem}
.cs-box{border-radius:8px;padding:.55rem .8rem;margin:.4rem 0}
.cs-down{background:#FDF0EE;border:1px solid #F1C9C2}.cs-change{background:#FFF8E5;border:1px solid #F0DDA8}
.cs-box b.h{display:block;margin-bottom:.15rem}
.cs-risk{width:100%;border-collapse:collapse;font-size:.92rem}
.cs-risk th{background:#861F41;color:#fff;text-align:left;padding:.35rem .5rem}
.cs-risk td{border-bottom:1px solid #E7DED3;padding:.4rem .5rem;vertical-align:top}
.cs-pill{border-radius:9px;padding:0 .5rem;font-weight:700;font-size:.78rem}
.cs-High{background:#FBE3E0;color:#A12A1A}.cs-Medium{background:#FFF1D6;color:#7A4B00}.cs-Low{background:#E7F3E8;color:#1E5B2A}
.cs-ev{display:grid;grid-template-columns:6.5rem 1fr;gap:.2rem .8rem;margin:.25rem 0}
.cs-when{font-weight:700;color:#861F41}
</style>"""


def _bold(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(text))


def _point_html(p, tag: bool = True) -> str:
    """One bullet: its topic tag, the words, a hover with its sources and a 'check' mark if it did not check out."""
    t = ""
    if tag and p.topic:
        t = f"<span class='cs-tag cs-{cstory.TOPICS.get(p.topic, 'other')}'>{esc(p.topic)}</span>"
    src = "; ".join(f"{d}" + (f", p.{pg}" if pg else "") + (f": \u201c{q[:160]}\u201d" if q else "")
                    for d, pg, q in p.sources)
    after = f" <span class='cs-src' title='{esc(src)}'>\u24d8</span>" if src else ""
    if p.problem:
        after += f" <span class='cs-check' title='{esc(p.problem)}'>\u26a0 check</span>"
    return f"<li>{t}{_bold(p.text)}{after}</li>"


def _case_html(case) -> str:
    out = []
    for s in case.stories:
        out.append(f"<div class='cs-card'><div class='cs-title'>{_bold(s.title)}</div>"
                   + (f"<div class='cs-sum'>{_bold(s.summary)}</div>" if s.summary else "")
                   + "<ul>" + "".join(_point_html(p) for p in s.points) + "</ul></div>")
    return "".join(out)


def _list_box(title: str, points: list, cls: str) -> str:
    if not points:
        return ""
    return (f"<div class='cs-box {cls}'><b class='h'>{esc(title)}</b><ul>"
            + "".join(_point_html(p, tag=False) for p in points) + "</ul></div>")


def show_credit_story(story, call: str) -> None:
    """The story, laid out to read at a glance."""
    st.markdown(STORY_CSS, unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("#### The investment story")
        if story.driver:
            st.markdown(f"<div class='cs-driver'>{_bold(story.driver.text)}</div>", unsafe_allow_html=True)
        if story.summary:
            st.markdown("<ul>" + "".join(_point_html(p, tag=False) for p in story.summary) + "</ul>",
                        unsafe_allow_html=True)
        if story.key_numbers:
            for k, col in zip(story.key_numbers, st.columns(len(story.key_numbers))):
                col.metric(k.label, k.value, help=(k.note or None) if not k.problem else f"Check: {k.problem}")
                if k.note:
                    col.caption(k.note)
    order = ([call] if call in cstory.CALLS and call in story.cases else []) + \
        [c for c in cstory.CALLS if c in story.cases and c != call]
    if order:
        with st.container(border=True):
            st.markdown("#### BUY, HOLD or SELL: the case for each")
            st.caption("Each side argued as its best advocate would. Hover \u24d8 for a bullet's source; "
                       "\u26a0 check marks a bullet whose figures did not match its quote.")
            for c, tab in zip(order, st.tabs([c.upper() + (" (the team's call)" if c == call else "")
                                              for c in order])):
                case = story.cases[c]
                with tab:
                    st.markdown(_case_html(case), unsafe_allow_html=True)
                    left, right = st.columns(2)
                    left.markdown(_list_box(f"Drawbacks of {c.upper()}", case.drawbacks, "cs-down"),
                                  unsafe_allow_html=True)
                    right.markdown(_list_box("What would make us change it", case.would_change, "cs-change"),
                                   unsafe_allow_html=True)
    if story.risks:
        with st.container(border=True):
            st.markdown("#### The biggest risks")
            rows = "".join(
                f"<tr><td><b>{esc(r.risk)}</b></td><td>{_bold(r.impact.text)}"
                + (f" <span class='cs-check' title='{esc(r.impact.problem)}'>\u26a0 check</span>"
                   if r.impact.problem else "")
                + f"</td><td>" + (f"<span class='cs-pill cs-{r.likelihood}'>{esc(r.likelihood)}</span> "
                                  if r.likelihood else "")
                + f"{esc(r.why_likely)}</td><td>{_bold(r.mitigants)}</td></tr>" for r in story.risks)
            st.markdown("<table class='cs-risk'><tr><th>Risk</th><th>What it does to the credit</th>"
                        f"<th>How likely</th><th>What offsets it</th></tr>{rows}</table>", unsafe_allow_html=True)
    if story.events:
        with st.container(border=True):
            st.markdown("#### Recent events")
            st.markdown("".join(
                f"<div class='cs-ev'><div class='cs-when'>{esc(e.when)}</div><div>{_bold(e.event.text)}"
                + (f"<br><span style='color:#5B5048'>For bondholders: {_bold(e.meaning)}</span>" if e.meaning else "")
                + (f" <span class='cs-check' title='{esc(e.event.problem)}'>\u26a0 check</span>"
                   if e.event.problem else "") + "</div></div>" for e in story.events), unsafe_allow_html=True)
    probs = story.problems()
    if probs:
        with st.expander(f"To check before using it ({len(probs)})"):
            st.markdown("\n".join(f"- **{md(w)}:** {md(t[:140])} ({md(why)})" for w, t, why in probs))


# --- the Edit switch: each part as plain lines, read back into the story

def _case_text(case) -> str:
    lines = []
    for s in case.stories:
        lines.append(f"## {s.title}" + (f" | {s.summary}" if s.summary else ""))
        lines += [f"- [{p.topic}] {p.text}" if p.topic else f"- {p.text}" for p in s.points]
    lines.append("Drawbacks:")
    lines += [f"- {p.text}" for p in case.drawbacks]
    lines.append("What would make us change it:")
    lines += [f"- {p.text}" for p in case.would_change]
    return "\n".join(lines)


def _keep(text: str, old: dict, topic: str = ""):
    """A bullet as edited: its sources and check stay when the words are unchanged."""
    p = old.get(text)
    return p if p is not None else cstory.Point(text, topic)


def _case_from_text(text: str, before):
    old = {p.text: p for s in before.stories for p in s.points} if before else {}
    old.update({p.text: p for p in (before.drawbacks + before.would_change)} if before else {})
    case, where = cstory.Case(), "story"
    for raw in (text or "").splitlines():
        ln = raw.strip()
        if not ln:
            continue
        if ln.startswith("##"):
            title, _, summ = ln.lstrip("#").strip().partition(" | ")
            case.stories.append(cstory.Story(title.strip(), summ.strip()))
            where = "story"
        elif ln.lower().startswith("drawbacks"):
            where = "drawbacks"
        elif ln.lower().startswith("what would"):
            where = "change"
        else:
            body = ln.lstrip("-•* ").strip()
            m = re.match(r"\[([^\]]+)\]\s*(.*)", body)
            topic, body = (cstory._topic(m.group(1)), m.group(2).strip()) if m else ("", body)
            if not body:
                continue
            p = _keep(body, old, topic)
            if m and p.topic != topic:
                p = cstory.Point(p.text, topic, p.sources, p.problem)
            if where == "drawbacks":
                case.drawbacks.append(p)
            elif where == "change":
                case.would_change.append(p)
            else:
                if not case.stories:
                    case.stories.append(cstory.Story("The case"))
                case.stories[-1].points.append(p)
    return case


def edit_credit_story(story, tag: int):
    """The Edit switch: the driver, the story bullets and each case as text; returns the story as edited."""
    import copy
    out = copy.deepcopy(story)
    st.caption("One line per bullet. In each case: \"## Headline | one-line summary\" starts a story, \"- [Topic] "
               "text\" is a bullet, then the lines under \"Drawbacks:\" and \"What would make us change it:\". "
               "Bullets you change lose their source mark until you check them.")
    drv = st.text_area("What drives this credit", value=story.driver.text if story.driver else "",
                       key=f"cs_ed_driver_{tag}", height=70)
    if drv.strip() != (story.driver.text if story.driver else ""):
        out.driver = cstory.Point(" ".join(drv.split())) if drv.strip() else None
    summ = story_lines(st.text_area("The story", value="\n".join(f"- {p.text}" for p in story.summary),
                                    key=f"cs_ed_summary_{tag}", height=120))
    old = {p.text: p for p in story.summary}
    out.summary = [_keep(t, old) for t in summ]
    for c in cstory.CALLS:
        before = story.cases.get(c) or cstory.Case()
        t = st.text_area(f"The case for {c.upper()}", value=_case_text(before), key=f"cs_ed_{c}_{tag}", height=320)
        case = _case_from_text(t, before)
        if case:
            out.cases[c] = case
        else:
            out.cases.pop(c, None)
    return out


def story_reply_file(docs: list) -> Path:
    fps = sorted(d.fingerprint for d in docs)
    crc = zlib.crc32(repr(("story", cstory.PROMPT_VERSION, fps)).encode())
    return SEG_CACHE / ("story_" + "_".join(f[:16] for f in fps[:6]) + f"_{crc:08x}.json")


@st.cache_data(show_spinner=False, max_entries=20)
def check_story_reply(reply: str, key: tuple, _docs: list, _allowed: tuple):
    try:
        return cstory.read_part(reply, _docs, _allowed)
    except cstory.ReplyError as e:
        return e


def story_documents(read_docs: list) -> list:
    """The documents for the story: the sidebar's and those added for the slides (10-Ks, guidance, SEC pulls)."""
    try:
        extra = slide_documents()
    except Exception:                         # noqa: BLE001  (the slides' boxes not filled yet)
        extra = []
    return cstory.story_documents(list(read_docs or []) + extra)


EXAMPLE_STORY = ROOT / "fixtures" / "credit_story"      # the XPO story, written before from the sample documents
EXAMPLE_DOCS = [ROOT / "fixtures" / "segments" / "docs", ROOT / "fixtures" / "guidance" / "docs"]


@st.cache_resource(show_spinner=False)
def example_story():
    """The XPO example story (both parts, read and checked against the XPO sample documents), or None."""
    try:
        docs = [docs_engine.load(d, p.stem) for d in EXAMPLE_DOCS for p in sorted(d.glob("*.json"))]
        parts = [cstory.read_part((EXAMPLE_STORY / f"xpo_part{n}.json").read_text(encoding="utf-8"), docs,
                                  (set(), set())) for n in range(1, cstory.N_PARTS + 1)]
        return cstory.combine(parts)
    except Exception:                                # noqa: BLE001  (fixtures missing: no example)
        return None


def show_story_tab(company: str, bond: str, terms: dict, cap: dict, read_docs: list) -> None:
    st.subheader("Credit Story")
    st.markdown(md(STORY_INTRO))
    call = call_radio("deck_call")
    xpo = bool(globals().get("use_samples")) or company.upper().startswith("XPO")
    example = example_story() if xpo else None       # only for XPO: another company's slides never take it
    if example is not None:
        ss.setdefault("story_example", bool(globals().get("use_samples")))
        if st.checkbox("Show the XPO example story (BUY, HOLD and SELL)", key="story_example",
                       help="The story the app's AI steps wrote for XPO from the sample documents. Untick it to "
                            "write the story for your own company."):
            st.caption("The XPO example, written before from the sample 10-Ks, 10-Q, earnings call and investor "
                       "presentation. Each call has its own tab below.")
            ss["credit_story_obj"] = example
            show_credit_story(example, call)
            return
    docs = story_documents(read_docs)
    secs = deck.sections(list(EXPORT["tables"]), dict(EXPORT["notes"]), dict(EXPORT["charts"]))
    facts = deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))
    allowed = deck_writer.allowed_numbers(secs, facts)
    kept_at = story_reply_file(docs) if docs else None
    kept = deck_replies(kept_at) if kept_at else {}
    parts, errors = [], []
    for i in range(1, cstory.N_PARTS + 1):
        rkey = f"story_reply_{i}"
        if not (ss.get(rkey) or "").strip() and kept.get(str(i)):   # also after the hidden box dropped it
            ss[rkey] = kept[str(i)]
    got_any = any((ss.get(f"story_reply_{i}") or "").strip() for i in range(1, cstory.N_PARTS + 1))
    ckey = zlib.crc32(repr(sorted(allowed[0])[:50]).encode())
    done = []                                # every part in and read: the steps are hidden, the story shown
    for i in range(1, cstory.N_PARTS + 1):
        r = (ss.get(f"story_reply_{i}") or "").strip()
        got = check_story_reply(r, (i, ckey), docs, allowed) if r and docs else None
        if got is None or isinstance(got, cstory.ReplyError):
            done = []
            break
        done.append(got)
    if done and kept_at:                      # kept before the box is hidden, so they come back on every visit
        for i in range(1, cstory.N_PARTS + 1):
            keep_deck_reply(kept_at, i, ss[f"story_reply_{i}"])
    if done and not ss.get("story_redo"):
        story = cstory.combine(done)
        tag = zlib.crc32(repr([p.text for _, p in story.points()]).encode())
        if st.toggle("Edit the wording", key="cs_edit", help="Change any headline or bullet. What you edit is what "
                                                              "the slides use."):
            story = edit_credit_story(story, tag)
        ss["credit_story_obj"] = story
        show_credit_story(story, call)
        if st.button("Redo the story with your AI", key="story_redo_btn",
                     help="Shows the steps again, to paste new replies (after a new 10-Q, for example)."):
            ss["story_redo"] = True
            st.rerun()
        return
    if done and st.button("Done: hide the steps", key="story_hide_btn"):
        ss["story_redo"] = False
        st.rerun()
    with st.expander("Write the story with your AI", expanded=True):
        if not docs:
            st.info("Add the company's 10-K, 10-Qs and earnings call or presentation first: in the sidebar, or in "
                    "step 3 of the Slides and downloads tab. The AI writes the story from them and from the results.")
            sec_pull_here("story", "the 10-Ks, latest 10-Q and earnings release the story is written from.")
        else:
            st.markdown(md("**Step 1.** Download this file (the Credit Wizard results and the useful pages of: "
                           + ", ".join(d.name for d in docs) + ")."))
            text = cstory.story_file(company, bond, docs, secs, facts, lessons=ss.get("default_lessons") or ())
            st.download_button("Download the file for your AI (.txt)", data=text.encode("utf-8"),
                               file_name=f"{slug(company)}_credit_story_for_your_AI.txt", mime="text/plain",
                               key="story_file")
            st.markdown("**Step 2.** Attach it in your AI of choice (Claude preferred) with this message (the copy "
                        "button is at its top right). Allow a few minutes for each part.")
            st.code(cstory.first_message(), language=None, wrap_lines=True)
            st.caption("Or ask for the story and the slides together, in one AI file: Slides and downloads tab, the "
                       "full presentation's step 5.")
        for i in range(1, cstory.N_PARTS + 1):
            what = "the story, events, risks and BUY" if i == 1 else "HOLD and SELL"
            reply = st.text_area(f"**Step {i + 2}.** Paste the AI's reply to part {i} ({what}) here, then press Ctrl + Enter",
                                 key=f"story_reply_{i}", height=100, disabled=not docs)
            if not (reply or "").strip():
                break
            got = check_story_reply(reply, (i, ckey), docs, allowed)
            if isinstance(got, cstory.ReplyError):
                st.error(md("This reply could not be used: " + "; ".join(got.problems)))
                st.markdown("Send this to the AI, then paste its new reply in the box above:")
                st.code(got.message, language=None, wrap_lines=True)
                errors.append(i)
                break
            parts.append(got)
            if kept_at:
                keep_deck_reply(kept_at, i, reply)
            n = len(got.points())
            bad = len(got.problems())
            (st.warning if bad else st.success)(md(f"Part {i}: {n} bullets read" + (f", {bad} to check (marked "
                                                                                     "\u26a0 below)" if bad else
                                                                                     ", all checked") + "."))
            if i < cstory.N_PARTS:
                st.markdown(f"Send this for part {i + 1}:")
                st.code(cstory.next_message(i + 1), language=None, wrap_lines=True)
    story = cstory.combine(parts) if parts else None
    if not story:
        ss.pop("credit_story_obj", None)
        if not got_any:
            st.info("No story yet: follow the steps above. Until then the slides ask the AI for a short storyline of "
                    "their own.")
        return
    tag = zlib.crc32(repr([p.text for _, p in story.points()]).encode())
    if st.toggle("Edit the wording", key="cs_edit", help="Change any headline or bullet. What you edit is what the "
                                                          "slides use."):
        story = edit_credit_story(story, tag)
    ss["credit_story_obj"] = story
    show_credit_story(story, call)


def story_box(story, call: str) -> str:
    """The bond's story (from part 1 of the AI's replies): what drives the credit and the main arguments for Buy, Hold
    and Sell, as bullets the team can edit. Returns the text for the speaker notes of the executive summary and the
    key event slides (with a call, only that side's case)."""
    if not story:
        return ""
    tag = zlib.crc32(repr((story.driver, story.cases, story.would_change, story.paragraph)).encode())
    with st.container(border=True):
        if story.paragraph and not (story.driver or story.cases):       # a part 1 written before the bullets
            st.markdown("**The story**: what really drives this credit, in one paragraph (this reply was written "
                        "before the bullets for Buy, Hold and Sell: paste part 1 again from a new file to get them). "
                        "Edit it here; it goes in the speaker notes of the executive summary and the key event slides.")
            if story.problems:
                st.warning(md("Check its figures before using it: " + "; ".join(story.problems) + "."))
            return st.text_area("The story", value=story.paragraph, key=f"deck_story_{tag}", height=180,
                                label_visibility="collapsed").strip()
        st.markdown("**The story**: the main arguments for each position, written by your AI from the documents. "
                    "Edit any bullet (one per line). "
                    + (f"Only the case for {call} and what would change it go in the speaker notes"
                       if call else "All three cases go in the speaker notes")
                    + " of the executive summary and the key event slides.")
        if story.problems:
            st.warning(md("Check these before using them (their figures are not in the quotes given or the Credit "
                          "Wizard results):\n\n" + "\n".join(f"- {x}" for x in story.problems)))
        driver = st.text_input("What drives this credit", value=story.driver, key=f"deck_story_driver_{tag}")
        order = ([call] if call in deck_writer.CALLS else []) + [c for c in deck_writer.CALLS if c != call]
        cases = {}
        for c, col in zip(order, st.columns(len(order))):
            got = story.cases.get(c, [])
            cases[c] = story_lines(col.text_area(
                f"The case for {c}" + (" (the team's call)" if c == call else ""),
                value="\n".join(f"- {b}" for b in got), key=f"deck_story_{c.lower()}_{tag}", height=260,
                placeholder="The AI gave no bullets for this side."))
        change = story_lines(st.text_area("What would change the call",
                                          value="\n".join(f"- {b}" for b in story.would_change),
                                          key=f"deck_story_change_{tag}", height=90))
    return deck_writer.story_notes(driver.strip(), cases, change, call)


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
