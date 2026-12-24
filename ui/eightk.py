"""Credit Wizard screens: the portfolio function's New 8-Ks tab. One button checks SEC for the 8-Ks each holding's
company filed lately; one AI file has your AI grade every one 1 to 10 for our bond, in depth, with quotes the app
checks against the filing. The engine is engine/eightk.py.

Run by app.py in its own namespace, in order (see ui/__init__.py). This file only defines things."""
from __future__ import annotations

from engine import eightk

EIGHTK_TAB = "New 8-Ks"
EIGHTK_HELP = """**New 8-Ks: what the companies we hold told SEC lately, and how much it matters to our bonds**

1. **Press "Check SEC for new 8-Ks".** The app lists every 8-K each company in the portfolio filed in the period
   you pick, straight from SEC EDGAR, with the filing's text and the agreements attached to it (new indentures,
   credit agreements, merger agreements). Long agreements go in as their key passages: size, rate, maturity,
   security, covenants, calls and defaults.
2. **Have your AI grade them.** Download the AI file, attach it in your AI chat with the message shown, and paste
   the reply back. Your AI reads each filing and grades it 1 to 10 for our bond, with what changed, what it
   means for the bond, the key numbers, and what to watch, each point quoted from the filing.
3. **Read the red ones first.** Red means a big effect on our bond, good or bad: the headline says which. The app
   checks every quote against its page; a point whose quote is not there is
   left out and listed under "Not checked", and a grade with no checked quote is not shown.
4. **Grades are kept.** They are saved with the team's saved companies, so next time everyone sees them and the AI
   file holds only the 8-Ks nobody has graded yet."""
EIGHTK_COLOURS = {eightk.RED: "#b42318", eightk.GOLD: "#a86b00", eightk.GREY: "#6f6f6f"}
EIGHTK_ON_DARK = {eightk.RED: "#F28B82", eightk.GOLD: "#F2C230", eightk.GREY: "#B9AEBC"}      # the word beside the badge
EIGHTK_WORDS = {eightk.RED: "read it now", eightk.GOLD: "worth reading", eightk.GREY: "routine"}


def eightk_badge(g) -> str:
    if g is None or g.grade is None:
        return ("<span style='background:#e8e8e8;color:#333;border-radius:6px;padding:1px 8px;font-weight:600'>"
                "Not graded</span>")
    c = EIGHTK_COLOURS[g.colour]
    word = (EIGHTK_ON_DARK if is_dark() else EIGHTK_COLOURS)[g.colour]
    return (f"<span style='background:{c};color:#fff;border-radius:6px;padding:1px 8px;font-weight:700'>"
            f"{g.grade}/10</span> <span style='color:{word};font-weight:600'>{EIGHTK_WORDS[g.colour]}</span>")


def eightk_fetch(positions: list, days: int) -> None:
    """Reads the 8-Ks from SEC for every company in the portfolio; saves them in ss['pf_8k']."""
    companies = {}
    for p in positions:
        companies.setdefault(p.ticker or p.company, []).append(p)
    try:
        names = sec_company_list()
    except Exception:                                        # noqa: BLE001  (SEC can't be reached)
        names = []
    entries, problems, none, unknown = [], [], [], []
    today = dt.date.today()
    if not names:                                            # no list at all: SEC didn't answer, the tickers are fine
        ss["pf_8k"] = {"entries": [], "problems": [
            "SEC EDGAR's list of companies could not be read just now (SEC did not answer), so no 8-Ks could be "
            "checked. Press the button to try again in a few minutes."], "none": [], "days": days,
            "at": dt.datetime.now(dt.timezone.utc), "companies": tuple(sorted(companies))}
        return
    with st.spinner("Checking SEC EDGAR for each company's 8-Ks and their agreements..."):
        for key, ps in companies.items():
            first = ps[0]
            hit = sec_facts.match(first.ticker, first.company, names or [])
            if hit is None:
                unknown.append(f"{first.company} ({first.ticker})" if first.ticker else first.company)
                continue
            cik = int(hit[2])
            try:
                fs = eightk.recent(cik, days, today)
            except sec_filings.SecError as e:
                problems.append(f"{first.company}: {e}")
                continue
            if not fs:
                none.append(first.company)
            for f in fs:
                entries.append(eightk.read_pages(eightk.Entry(first.company, hit[0], cik, f, ps)))
    if unknown:
        problems.insert(0, f"Not found on SEC EDGAR, so no 8-Ks: {', '.join(unknown)}. Check each ticker in the "
                           "holdings sheet (SEC lists the parent company's ticker for a subsidiary's bonds).")
    eightk_load_grades(entries)
    ss["pf_8k"] = {"entries": entries, "problems": problems, "none": none, "days": days,
                   "at": dt.datetime.now(dt.timezone.utc), "companies": tuple(sorted(companies))}


def eightk_load_grades(entries: list) -> None:
    """The team's kept grades for these 8-Ks, from where saved companies are kept. A grade made in this visit wins.
    One that is not there yet is normal; any other failure is said once and never stops the tab."""
    from concurrent.futures import ThreadPoolExecutor
    grades = dict(ss.get("pf_8k_grades") or {})
    want = [e for e in entries if grades.get(e.key) is None or grades[e.key].grade is None]
    ss.pop("pf_8k_store_problem", None)
    if not want:
        return

    def read(e):
        try:
            return e, eightk.from_json(store.read(eightk.SAVED_FOLDER, saved_docs.READINGS, eightk.saved_name(e.key)),
                                       e), ""
        except FileNotFoundError:
            return e, None, ""
        except Exception as x:                           # noqa: BLE001  (see saved_store)
            return e, None, "" if "answered 'not found'" in str(x) else str(x)

    try:
        store = saved_store()
        first = read(want[0])                            # one call first: it also looks up the store's branch
        with ThreadPoolExecutor(max_workers=6) as pool:
            rows = [first] + ([] if first[2] else list(pool.map(read, want[1:])))
    except Exception as x:                               # noqa: BLE001
        rows = [(want[0], None, str(x))]
    for e, g, problem in rows:
        if g is not None:
            grades[e.key] = g
        elif problem:
            ss["pf_8k_store_problem"] = f"The team's kept grades could not be read: {problem}"
    ss["pf_8k_grades"] = grades


def eightk_save_grades(entries: list, got: dict) -> None:
    """Keeps the new grades for the team, all in one save. Grades whose quotes all failed are not kept."""
    items = [(saved_docs.READINGS, eightk.saved_name(e.key), eightk.to_json(e, got[e.key]))
             for e in entries if e.key in got and got[e.key].grade is not None]
    ss.pop("pf_8k_store_problem", None)
    if not items:
        return
    try:
        saved_store().save(eightk.SAVED_FOLDER, items)
    except Exception as x:                               # noqa: BLE001  (see saved_store)
        ss["pf_8k_store_problem"] = f"The grades show here but could not be kept for next time: {x}"


def eightk_grade(entries: list) -> None:
    grades = dict(ss.get("pf_8k_grades") or {})
    done = tuple(k for k, g in grades.items() if g is not None and g.grade is not None)
    got, problems = eightk.read_replies(ss.get("pf_8k_reply") or "", entries, graded=done)
    for k, g in got.items():
        if g.grade is not None or k not in done:         # a reply that fails its checks never replaces a good grade
            grades[k] = g
    ss["pf_8k_grades"] = grades
    ss["pf_8k_reply_problems"] = problems
    eightk_save_grades(entries, got)


def eightk_points(title: str, points: list) -> list:
    if not points:
        return []
    return ["", f"**{title}**", ""] + [f"- {p.point} *({p.source}: \"{p.quote}\")*" for p in points]


def eightk_show(e, g, label: str = "") -> None:
    with st.container(border=True):
        tag = f" <span style='opacity:.6'>({label} in the AI file)</span>" if label else ""
        st.markdown(f"{eightk_badge(g)} &nbsp; **{md(e.filing.filed)}: {md(e.items())}** "
                    f"([the filing on SEC]({e.url})){tag}", unsafe_allow_html=True)
        if e.problem:
            st.warning(md(e.problem))
        if e.agreements:
            st.caption(md("Agreements read: " + "; ".join(e.agreements) + "."))
        if e.left_out:
            st.caption(md("Not in the AI file: " + " ".join(e.left_out)))
        if eightk.outdated(e, g):
            st.info("This grade was made before the app read the attached agreements. This 8-K is in the AI file "
                    "again, so it can be graded with them.")
        if g is None:
            return
        if g.headline:
            st.markdown(md(f"**{g.headline}**"))
        lines = []
        if g.read:
            lines.append(f"- **{g.read}**" + (f": {g.why}" if g.why else ""))
        elif g.why:
            lines.append(f"- {g.why}")
        lines += eightk_points("What changed", g.changed)
        lines += eightk_points("What it means for our bond", g.bond)
        lines += eightk_points("Key numbers", g.numbers)
        if g.watch:
            lines += ["", "**What to watch**", ""] + [f"- {w}" for w in g.watch]
        if lines:
            st.markdown(md("\n".join(lines)))
        if g.on and g.grade is not None:
            st.caption(f"Graded {g.on}")
        if g.grade is None:
            st.warning("None of this grade's quotes were found in the filing, so the grade is not shown. Ask your AI "
                       "to quote the filing word for word and paste the reply again.")
        if g.unchecked:
            with st.expander(f"Not checked ({len(g.unchecked)}): quote not found in the filing"):
                st.markdown(md("\n".join(f"- {p.point} *(said p. {p.page}: \"{p.quote}\")*" for p in g.unchecked)))


def eightk_ai_box(entries: list, grades: dict) -> None:
    every = [e for e in entries if e.pages]
    if not every:
        return
    new = [e for e in every if grades.get(e.key) is None or grades[e.key].grade is None
           or eightk.outdated(e, grades[e.key])]
    old = len(every) - len(new)
    if old:
        st.caption(md(f"{old} of these {len(every)} {'is' if old == 1 else 'are'} already graded."))
        again = st.checkbox("Grade them all again", key="pf_8k_again",
                            help="Puts every 8-K in the AI file, not just those without a grade.")
        if not new and not again:
            st.success("Every 8-K here has a grade.")
            return
        readable = every if again else new
    else:
        readable = every
    texts = eightk.ai_files(readable)
    n = len(texts)
    with st.container(border=True):
        st.markdown(md(f"**Have your AI grade these {len(readable)} 8-K{'s' if len(readable) != 1 else ''}**"
                       + (f" ({n} parts)" if n > 1 else "")))
        st.caption("Your AI reads each filing, with its attached agreements, and grades it for our bonds. Claude is preferred: it reads long "
                   "filings well.")
        if n > 1:
            st.info(md(f"Too long for one AI chat, so it is split into {n} parts. Send each part in the same chat "
                       "(or a new one); paste every reply in the box below."))
        cols = st.columns(min(n, 4))
        for i, t in enumerate(texts, 1):
            cols[(i - 1) % len(cols)].download_button(
                "(1) Download the AI file" + (f", part {i} of {n}" if n > 1 else ""), t.encode("utf-8"),
                file_name="new_8ks" + (f"_part{i}" if n > 1 else "") + ".txt", mime="text/plain",
                key=f"pf_8k_dl_{i}")
        st.markdown("**(2) Attach it in your AI chat and send this:**")
        st.code(eightk.FIRST_MESSAGE, language=None, wrap_lines=True)
        if n > 1:
            st.caption(f"With each next part: {eightk.NEXT_MESSAGE}")
        st.text_area("(3) Paste the AI's reply here, then press Ctrl + Enter (several replies one after the other are fine)",
                     key="pf_8k_reply", height=110, placeholder="The reply starts with ```json")
        st.button("Grade the 8-Ks", key="pf_8k_grade", type="primary", on_click=eightk_grade, args=(every,),
                  help="Reads the reply, checks every quote against its page in the filing, and shows the grades.")


def pf_8ks(positions: list) -> None:
    st.markdown(md(EIGHTK_HELP))
    if not positions:
        st.info("Upload the holdings sheet on the left first, or tick the example portfolio.")
        return
    c1, c2 = st.columns([1, 2])
    days = c1.selectbox("Filed in the last", list(eightk.DAYS), index=1, key="pf_8k_days",
                        format_func=lambda d: f"{d} days")
    if c2.button("Check SEC for new 8-Ks", key="pf_8k_go", type="primary"):
        eightk_fetch(positions, days)
    got = ss.get("pf_8k")
    if not got:
        return
    try:
        from zoneinfo import ZoneInfo
        when = got["at"].astimezone(ZoneInfo("America/New_York")).strftime("%b %d, %Y at %I:%M %p ET")
    except Exception:                                    # noqa: BLE001
        when = got["at"].strftime("%b %d, %Y at %H:%M UTC")
    entries = got["entries"]
    st.caption(md(f"Checked {when}: {len(entries)} 8-K{'s' if len(entries) != 1 else ''} in the last {got['days']} "
                  "days."))
    for x in got["problems"]:
        st.warning(md(x))
    grades = ss.get("pf_8k_grades") or {}
    labels = {k: i for i, k in eightk.ids([e for e in entries if e.pages]).items()}
    if ss.get("pf_8k_store_problem"):
        st.warning(md(ss["pf_8k_store_problem"]))
    for x in ss.get("pf_8k_reply_problems") or []:
        st.warning(md(x))
    if entries:
        eightk_ai_box(entries, grades)

    def top(e):
        g = grades.get(e.key)
        return g.grade if g is not None and g.grade is not None else 0

    by_company = {}
    for e in entries:
        by_company.setdefault(e.company, []).append(e)
    order = sorted(by_company, key=lambda c: (-max(top(e) for e in by_company[c]), c))
    for company in order:
        es = sorted(by_company[company], key=lambda e: (top(e), e.filing.filed), reverse=True)
        bonds = "; ".join(sorted({p.bond for p in es[0].bonds if p.bond}))
        st.markdown(md(f"#### {company}" + (f" ({es[0].ticker})" if es[0].ticker else "")))
        if bonds:
            st.caption(md(f"Our bonds: {bonds}"))
        for e in es:
            eightk_show(e, grades.get(e.key), labels.get(e.key, ""))
    if got["none"]:
        st.markdown(md("#### No new 8-Ks"))
        st.markdown(md("\n".join(f"- {c}" for c in sorted(got["none"]))))
