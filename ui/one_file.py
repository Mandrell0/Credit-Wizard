"""Credit Wizard screens: one AI file and one paste box for many boxes (Milestone 19 part A).

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file.

How it knows what is still waiting: the boxes that each make a file for the AI (10-K segments, guidance,
competitor KPIs, the five-year look back, slide wishes, default summaries) are left exactly as they are. This file
wraps each of them so that, when the box is drawn with something still to read, it notes what (the "seen" list).
The documents still to read (the yellow tab) come straight from the sidebar's list.

How the reply reaches the boxes: the pasted reply is split by its block labels and each answer is WRITTEN INTO THE
BOX'S OWN PASTE KEY (seg_paste_..., gd_paste_..., free_paste_..., kpi_paste_..., story_reply_..., deck_reply_...),
then the box's own "Check the reply" step runs, as if the person had pasted it there. The per-box routes stay, for
redoing one piece."""
from __future__ import annotations

from engine import one_file as one_engine

ONE_FILE_RUN = {"drawn": False}                 # this run (the file is run again on every rerun)
ss["one_file_run"] = ss.get("one_file_run", 0) + 1
ONE_SEEN = ss.setdefault("one_file_seen", {})   # block id -> what a box was still waiting for, and on which run
ONE_KEEP_RUNS = 3                               # a box not drawn for this many runs is no longer waiting

ONE_HELP = ("Instead of a file and a reply for every box, one file asks your AI for everything still waiting, each "
            "request in its own labelled block with its usual rules (a page and a quote for every fact). Paste the "
            "AI's answers back in the one box below: the app puts each answer in its own box and checks it there. "
            "The boxes further down stay, to redo one piece.")


# ------------------------------------------------------------------------------------- noting what is waiting

def _one_seen(block_id: str, kind: str, **data) -> None:
    ONE_SEEN[block_id] = {"kind": kind, "run": ss["one_file_run"], **data}


def _one_label(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text))[:48].strip("_") or "x"


def _one_wrap(name: str, after) -> None:
    """Replace the box `name` in this namespace by itself plus `after` (which notes what it waits for). The box is
    unchanged; if noting fails, the box still works."""
    orig = globals().get(name)
    if orig is None or getattr(orig, "_one_file", False):
        return

    def wrapped(*a, **k):
        out = orig(*a, **k)
        try:
            after(*a, **k)
        except Exception:                       # noqa: BLE001  (noting is a nicety: the box itself has run)
            pass
        return out
    wrapped._one_file = True
    wrapped.__name__, wrapped.__doc__ = name, orig.__doc__
    globals()[name] = wrapped


def _seen_tenks(pending, *_a, **_k) -> None:
    for d in pending:
        if docs_engine.picture_only(d) and len(d.empty_pages) == d.page_count:
            continue                            # nothing the AI can read (the box says so)
        _one_seen(f"tenk_{d.fingerprint[:12]}", "tenk", doc=d, title=f"10-K segment numbers: {d.name}")


def _seen_guides(pending, *_a, **_k) -> None:
    for d in pending:
        if docs_engine.picture_only(d) and len(d.empty_pages) == d.page_count:
            continue
        _one_seen(f"gd_{d.fingerprint[:12]}", "guide", doc=d, title=f"Management's guidance: {d.name}")


def _seen_kpis(companies, heads, industry, *_a, **_k) -> None:
    if not ss.get("peer_kpi_on"):
        return
    for (_t, _name, cik), label in zip(companies, heads):
        try:
            got = competitor_filings(int(cik), label, industry or "")
        except Exception:                       # noqa: BLE001  (SEC unreachable for this one: the others still count)
            continue
        doc, _found, kpis = got or (None, None, None)     # kpis: only those not found automatically
        if doc is None or peers_engine.load_reading(SEG_CACHE, doc.fingerprint) is not None:
            continue
        _one_seen(f"kpi_{doc.fingerprint[:12]}", "kpi", doc=doc, label=label, kpis=kpis,
                  title=f"Competitor operating KPIs: {label}")


def _seen_lookback(prefix, got, *_a, **_k) -> None:
    if got.get("cik") and not (ss.get(f"{prefix}_lb_reply_{got['cik']}") or "").strip():
        eight = got.get("eight_list") or []
        _one_seen("lookback", "lookback", prefix=prefix, cik=got["cik"], title="Five-year look back (deals, refinancings, ratings)",
                  body=lookback.build_prompt(got["name"], got["ticker"], got["since"], eight),
                  note="use web search for this block")


def _seen_wishes(secs, company, bond, *_a, **_k) -> None:
    wish = (ss.get("slide_wish") or "").strip()
    if wish and not (ss.get("slide_wish_reply") or "").strip():
        _one_seen("slide_wishes", "wishes", title="What the slides should show (your instructions)",
                  body=wishes.build_prompt(wish, secs, company, bond))


def _seen_summaries(picks, *_a, **_k) -> None:
    prepared = ss.get("sum_docs") or {}
    for sm in picks:
        d = sm.default
        key = dres.key_of(d)
        if prepared.get(key) and not (ss.get(f"sum_reply_{key}") or "").strip():
            _one_seen(f"sum_{_one_label(key)}", "summary", d=d, key=key, label=f"{d.company} ({d.date})",
                      title=f"Written summary of a default: {d.company} ({d.date})")


_one_wrap("show_tenk_paste", _seen_tenks)
_one_wrap("show_guide_paste", _seen_guides)
_one_wrap("competitor_kpis", _seen_kpis)
_one_wrap("lookback_box", _seen_lookback)
_one_wrap("slide_wishes_box", _seen_wishes)
_one_wrap("show_summary_route", _seen_summaries)


# ------------------------------------------------------------------------------------- each kind of box

def _one_body(e: dict) -> str:
    """The box's own file for the AI (made by the box's own function, so the text and rules are the same)."""
    kind = e["kind"]
    if kind == "tenk":
        return segs.reading_file(e["doc"])
    if kind == "guide":
        return guide_engine.reading_file(e["doc"])
    if kind == "free":
        return free_file(e["doc"])
    if kind == "kpi":
        return peers_engine.reading_file(e["label"], e["doc"], e["kpis"])
    if kind == "summary":
        return dres.summary_file(e["d"], (ss.get("sum_docs") or {}).get(e["key"]) or []) + "\n\n" + \
            dres.SUMMARY_MESSAGE
    return e.get("body") or ""


def _one_done(e: dict) -> bool:
    """True when the box has what it needs (its reading saved, or its reply in)."""
    kind, d = e["kind"], e.get("doc")
    if kind == "tenk":
        saved = segs.load_reading(SEG_CACHE, d.fingerprint)
        return bool(saved and saved.get("prompt_version") == segs.PROMPT_VERSION)
    if kind == "guide":
        saved = guide_engine.load_reading(SEG_CACHE, d.fingerprint)
        return bool(saved and saved.get("prompt_version") == guide_engine.PROMPT_VERSION)
    if kind == "kpi":
        return peers_engine.load_reading(SEG_CACHE, d.fingerprint) is not None
    if kind == "free":
        return d.fingerprint not in {x.fingerprint for x in globals().get("unread_docs") or []}
    if kind == "lookback":
        return bool((ss.get(f"{e['prefix']}_lb_reply_{e['cik']}") or "").strip())
    if kind == "wishes":
        return bool((ss.get("slide_wish_reply") or "").strip())
    if kind == "summary":
        return not (ss.get("sum_docs") or {}).get(e["key"]) or bool((ss.get(f"sum_reply_{e['key']}") or "").strip())
    if kind == "story":
        return bool(ss.get("credit_story_obj")) or all((ss.get(f"story_reply_{i}") or "").strip()
                                                      for i in range(1, cstory.N_PARTS + 1))
    if kind == "deck":
        return all((ss.get(k) or "").strip() for k in e["keys"])
    return False


def _one_trouble(e: dict) -> str:
    """Why the box could not use the answer it was given ('' if none)."""
    d = e.get("doc")
    tag = d.fingerprint[:12] if d is not None else ""
    err = {"tenk": f"seg_err_{tag}", "guide": f"gd_err_{tag}", "kpi": f"kpi_err_{tag}",
           "free": f"free_err_{tag}"}.get(e["kind"])
    return "the box below says what to fix" if err and ss.get(err) else ""


def _one_put(e: dict, label: str, text: str) -> None:
    """Write one answer into the box's own paste key, then run the box's own check (as its button would)."""
    kind, d = e["kind"], e.get("doc")
    tag = d.fingerprint[:12] if d is not None else ""
    if kind == "tenk":
        ss[f"seg_paste_{tag}"] = text
        check_tenk_reply(d)
    elif kind == "guide":
        ss[f"gd_paste_{tag}"] = text
        check_guide_reply(d)
    elif kind == "kpi":
        ss[f"kpi_paste_{tag}"] = text
        check_kpi_reply(d, e["label"], tag)
    elif kind == "free":
        ss[f"free_paste_{tag}"] = text          # checked by the free route's Run step (started below)
    elif kind == "lookback":
        ss[f"{e['prefix']}_lb_reply_{e['cik']}"] = text
    elif kind == "wishes":
        ss["slide_wish_reply"] = text
    elif kind == "summary":
        ss[f"sum_reply_{e['key']}"] = text
        ss["sum_pick"] = e["label"]             # its box opens on this default: press "Check and save" there
    elif kind == "story":
        ss[f"story_reply_{label.rsplit('_', 1)[-1]}"] = text
    elif kind == "deck":
        ss[e["keys"][int(label.rsplit("_", 1)[-1]) - 1]] = text


# ------------------------------------------------------------------------------------- the boxes

def one_blocks(entries: dict) -> list:
    """[Block] for the entries still waiting, in a steady order (the reading steps first)."""
    order = {"free": 0, "tenk": 1, "guide": 2, "lookback": 3, "kpi": 4, "summary": 5, "wishes": 6, "story": 7,
             "deck": 8}
    out = []
    for bid, e in sorted(entries.items(), key=lambda x: (order.get(x[1]["kind"], 9), x[0])):
        out.append(one_engine.Block(bid, e["title"], _one_body(e), tuple(e.get("answers") or ()), e.get("note", "")))
    return out


def one_fill(box: str, entries: dict) -> None:
    """The Fill button (runs before the next run, so every box picks up its answer when it is drawn)."""
    text = ss.get(f"one_reply_{box}") or ""
    asked = [lab for bid, e in entries.items() for lab in (e.get("answers") or (bid,))]
    if one_engine.is_the_file(text):
        ss[f"one_status_{box}"] = {"error": "This is the file the app made for the AI, not the AI's reply. Attach "
                                            "the file in your AI chat, send the message, then paste what it writes."}
        return
    got = one_engine.split_reply(text, asked)
    if not got.answers:
        ss[f"one_status_{box}"] = {"error": "No answers found: each answer must start with its label line, like "
                                            f"{one_engine.start(asked[0] if asked else 'id')}. Paste the AI's "
                                            "whole reply."}
        return
    status = dict(ss.get(f"one_status_{box}") or {})
    status.pop("error", None)
    by_label = {lab: bid for bid, e in entries.items() for lab in (e.get("answers") or (bid,))}
    run_free = []
    for label, answer in got.answers.items():
        bid = by_label.get(label)
        if bid is None:
            continue
        _one_put(entries[bid], label, answer)
        status[label] = "in"
        if entries[bid]["kind"] == "free":
            run_free.append(entries[bid]["doc"].fingerprint)
    for label in got.missing:
        status.setdefault(label, "missing")
    status["unknown"] = got.unknown
    ss[f"one_status_{box}"] = status
    ss[f"one_asked_{box}"] = {**(ss.get(f"one_asked_{box}") or {}), **entries}
    if run_free:                                # the free route's Run, for the documents answered
        ss.free_run_pending = run_free
    ss[f"one_reply_{box}"] = ""                 # ready for the next message


def one_checklist(box: str) -> None:
    """✅ filled / ⚠️ missing or not usable, for every answer asked for since the first Fill."""
    status = ss.get(f"one_status_{box}") or {}
    entries = ss.get(f"one_asked_{box}") or {}
    if status.get("error"):
        st.error(md(status["error"]))
    if not any(k not in ("error", "unknown") for k in status):
        return
    lines = []
    for bid, e in entries.items():
        for label in e.get("answers") or (bid,):
            s = status.get(label)
            part = f" (part {label.rsplit('_', 1)[-1]})" if e.get("answers") else ""
            if s == "in" and _one_trouble(e):
                lines.append(f"- ⚠️ {e['title']}{part}: answered, but it could not be used yet: {_one_trouble(e)}.")
            elif s == "in" or _one_done(e):
                lines.append(f"- ✅ {e['title']}{part}: filled.")
            elif s == "missing":
                lines.append(f"- ⚠️ {e['title']}{part}: missing from the reply. Write \"next\" in the chat, or use "
                             "its own box below.")
            else:
                lines.append(f"- ⏳ {e['title']}{part}: not pasted yet.")
    if status.get("unknown"):
        lines.append("- Not asked for, so not used: " + ", ".join(status["unknown"]) + ".")
    st.markdown(md("**What the reply filled**\n\n" + "\n".join(lines)))


def one_box(box: str, entries: dict, heading: str, help_: str, file_stem: str, intro: str = "") -> None:
    """One file (or as few parts as needed) for these entries, one paste box, and the checklist."""
    if not entries:                             # everything is in: only the checklist is left
        with st.container(border=True):
            st.markdown(md(f"**{heading}**: nothing left to ask your AI."))
            one_checklist(box)
        return
    blocks = one_blocks(entries)
    texts = one_engine.files(blocks, intro=intro)
    n = len(texts)
    with st.container(border=True):
        st.markdown(md(f"**{heading}** ({len(blocks)} request{'s' if len(blocks) != 1 else ''}"
                       + (f", in {n} parts" if n > 1 else ", one file") + ")"))
        st.caption(md(help_))
        st.markdown(md("Asks for: " + "; ".join(b.title for b in blocks) + "."))
        if n > 1:
            st.info(md(f"Too long for one AI chat, so it is split into {n} parts (as few as possible). Use a new "
                       "chat for each part; paste every reply in the same box below."))
        cols = st.columns(min(n, 4))
        for i, t in enumerate(texts, 1):
            cols[(i - 1) % len(cols)].download_button(
                "(1) Download the AI file" + (f", part {i} of {n}" if n > 1 else ""), t.encode("utf-8"),
                file_name=f"{file_stem}" + (f"_part{i}" if n > 1 else "") + ".txt", mime="text/plain",
                key=f"one_dl_{box}_{i}")
            cols[(i - 1) % len(cols)].caption(f"About {one_engine.tokens(t):,} tokens.")
        st.markdown("**(2) Attach it in a new conversation with your AI (Claude preferred) and send this:**")
        st.code(one_engine.first_message(n), language=None, wrap_lines=True)
        st.caption(f"Then, while answers are left, just type: {one_engine.NEXT_MESSAGE}")
        st.text_area("(3) Paste the AI's reply here, then press Ctrl + Enter (one message or several, one after the other)",
                     key=f"one_reply_{box}", height=110,
                     placeholder=f"The reply starts with {one_engine.start(blocks[0].labels()[0])}")
        st.button("Fill the boxes", key=f"one_fill_{box}", type="primary", on_click=one_fill, args=(box, entries),
                  help="Puts each answer in its own box and checks it there. Paste the next message and press again "
                       "as often as needed.")
        one_checklist(box)


def one_file_box() -> None:
    """At the top of the documents step: one file for every reading still waiting. Drawn once per run, where it
    first comes up (the yellow 'Read your documents first' tab, or the Home tab when that tab is not there)."""
    if ONE_FILE_RUN["drawn"]:
        return
    ONE_FILE_RUN["drawn"] = True
    now = ss["one_file_run"]
    for d in globals().get("unread_docs") or []:
        _one_seen(f"doc_{d.fingerprint[:12]}", "free", doc=d, title=f"{d.type_label}: {d.name}")
    for bid, e in list(ONE_SEEN.items()):       # forget what is done, or no longer shown
        if (e["kind"] == "free" and e["run"] != now) or now - e["run"] >= ONE_KEEP_RUNS or _one_done(e):
            ONE_SEEN.pop(bid, None)
    entries = dict(ONE_SEEN)
    if not entries and not ss.get("one_status_docs"):
        return
    company = (globals().get("base_terms") or {}).get("company") or "company"
    one_box("docs", entries, "One AI file for everything still to read", ONE_HELP,
            f"{slug(company)}_everything_for_your_AI")


DECK_STORY_INTRO = ("THE CREDIT STORY AND THE SLIDES TOGETHER: answer the story blocks first. The slides (block "
                    "deck) then keep to the story you wrote: the storyline in deck_1 restates it (same driver, same "
                    "risks, the same arguments for Buy, Hold and Sell, shortened).")


def one_file_deck_story(company: str, bond: str, secs: list, facts: dict, deck_text: str, deck_keys: list,
                        kept: dict) -> None:
    """Next to the deck writing: the slides and the credit story asked in one file; one reply fills both."""
    story_left = not ss.get("credit_story_obj") and not all(
        (ss.get(f"story_reply_{i}") or "").strip() for i in range(1, cstory.N_PARTS + 1))
    deck_left = not all((ss.get(k) or "").strip() or kept.get(str(i)) for i, k in enumerate(deck_keys, 1))
    entries = {}
    docs = story_documents(globals().get("read_docs") or []) if story_left else []
    if docs:
        story_secs = deck.sections(list(EXPORT["tables"]), dict(EXPORT["notes"]), dict(EXPORT["charts"]))
        entries["story"] = {"kind": "story", "title": "The credit story (Credit story tab)",
                            "answers": tuple(f"story_{i}" for i in range(1, cstory.N_PARTS + 1)),
                            "body": cstory.story_file(company, bond, docs, story_secs, facts,
                                                      lessons=ss.get("default_lessons") or ())}
    if deck_left:
        entries["deck"] = {"kind": "deck", "title": "The slides' [to write] boxes", "keys": list(deck_keys),
                           "answers": tuple(f"deck_{i}" for i in range(1, len(deck_keys) + 1)), "body": deck_text}
    if len(entries) < 2 and not ss.get("one_status_deck"):
        return                                  # only one of them left: its own steps are enough
    one_box("deck", entries, "Or: the slides and the credit story in one AI file",
            "One file asks your AI for the credit story and the slides together; the replies fill the Credit story "
            "tab and the boxes below. The steps below stay, to redo one part.",
            f"{slug(company)}_story_and_slides_for_your_AI",
            intro=DECK_STORY_INTRO if len(entries) == 2 else "")
