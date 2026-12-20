"""Credit Wizard screens: the slide list and the standard credit approach.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

from engine import call_check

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
     "how often the industry defaulted, why, and the defaults most like ours, as risks and mitigants",
     "the Defaults tab"),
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
        st.markdown(f"<div class='sl-head'>{esc(heading)}</div>", unsafe_allow_html=True)
        for sub, items in subs:
            level = 0
            if sub:
                st.markdown(f"<div class='sl-sub'>{esc(sub)}</div>", unsafe_allow_html=True)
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
    st.caption("Tick a slide to include it. \"Downside too\" adds the same slide for the Downside case right "
               "after it. " + DETAIL_HELP)
    if std:                                     # the standard slides join, with commentary, in their own order
        for x in standard:
            requests.append(deck.SlideRequest(x, deck.FULL, True))
            ranks.append(deck_standard.rank(x.key))
        order = sorted(range(len(requests)), key=lambda i: ranks[i])
        requests = [requests[i] for i in order]
    return requests


def deck_call_check(requests: list, facts: dict):
    """Milestone 19 part C: do the takeaways of the slides going into the deck agree with the team's call? Only the
    bullets that will be on the slides count (a slide made without its notes adds none). Never changes anything."""
    secs = [r.section for r in requests if r.section is not None and r.commentary]
    ytw = ss.get("our_ytw")
    return call_check.check(secs, deck_call(), fair_clean=facts.get("fair_clean"),
                            clean_price=facts.get("clean_price"), ytw=ytw)


def call_check_box(r) -> None:
    """The score, warnings naming the slides that pull the other way, and each slide's for / against."""
    with st.container(border=True, key="call_check_box"):
        st.markdown("**Does the deck agree with the call?**")
        st.markdown(md(f"**{r.score}**"))
        if r.warnings:
            st.warning(md("\n\n".join(r.warnings)))
        elif r.call in ("BUY", "SELL"):
            st.caption("The takeaways fit the call.")
        st.caption("This only reads the takeaways: it never changes your call or the slides.")
        if r.slides:
            with st.expander("Each slide's takeaways for and against the bond", expanded=False):
                st.dataframe(pd.DataFrame([(s.title, s.for_, s.against, s.net) for s in r.slides],
                                          columns=["Slide", "For", "Against", "Net"]),
                             hide_index=True, width="stretch")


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
    facts_ = deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))
    agree = deck_call_check(requests, facts_)
    findings_box(secs, facts_, company, bond, agree=agree)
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
    if requests:
        call_check_box(agree)
    if ss.get("slides_bytes"):
        st.download_button("Download the slides (.pptx)", data=ss.slides_bytes, key="slides_download",
                           file_name=ss.get("slides_name", "slides.pptx"),
                           mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        rep = ss.get("slides_report") or []
        if rep:
            with st.expander("Format check: what the app checked and fixed", expanded=False):
                bullets(rep)
        if ss.get("slides_verify"):
            show_verify(ss.slides_verify)
