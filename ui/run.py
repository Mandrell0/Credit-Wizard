"""Credit Wizard screens: draws the tabs: the script's main flow.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

SECTION_PROBLEMS: list = []     # sections that could not be drawn, for the "What's missing" box
LOAD_PROBLEMS: list = []        # gaps found while reading the terms and the debt table


def run_section(title: str, fn, *args, box: bool = True, **kwargs):
    """Draw one part of the results in its own box. If it fails (usually a blank input), say so in plain English
    where it would have been, note it for the summary at the top, and let the rest of the page carry on.
    box=False: the part draws into a slot placed elsewhere, so no box here."""
    try:
        if box:
            with st.container(border=True):
                return fn(*args, **kwargs)
        return fn(*args, **kwargs)
    except ScriptControlException:
        raise                                   # st.stop() and reruns are not failures
    except Exception as e:                      # noqa: BLE001
        HIDDEN["on"] = False
        why = plain_reason(e)
        SECTION_PROBLEMS.append(f"{title} could not be shown: {why}.")
        st.warning(md(f"**{title}** could not be shown: {why}. The rest of the results still ran; see "
                      "\"What's missing\" at the top."))
        with st.expander("Technical detail (for fixing the app)"):
            st.code("".join(traceback.format_exception(type(e), e, e.__traceback__))[-2500:])
        return None


def show_missing(slot, result) -> None:
    """One box at the top listing everything that is missing or did not work, grouped, in plain English."""
    def uniq(items):
        out = []
        for x in items:
            if x and x not in out:
                out.append(x)
        return out
    scen = []
    for s in result.scenarios:
        for pr in s.problems:
            scen.append(f"{s.name}: {pr}" if len(result.scenarios) > 1 else pr)
    groups = [("Sections that could not be shown", uniq(SECTION_PROBLEMS)),
              ("Parts of the analysis that were skipped", uniq(result.problems + scen)),
              ("Gaps in the terms and debt table", uniq(LOAD_PROBLEMS)),
              ("Not found in the documents or models", uniq(result.open_items))]
    total = sum(len(g) for _, g in groups)
    if not total:
        return
    with slot.expander(f"What's missing or didn't work ({total})", expanded=False, icon="⚠️"):
        for title, items in groups:
            if items:
                st.markdown(f"**{title}**\n" + "\n".join(f"- {esc(x)}" for x in items))


OTHER_TABS: list = []      # the tabs after the first, once drawn


def stop_results() -> None:
    review_box()
    for tab in OTHER_TABS:      # the results could not run: say where to look
        with tab:
            st.info("The results appear here once the steps in the first tab are done.")
    end_wait()
    st.stop()


TAB_SCRIPT = """
<script>
// Keeps the main tab bar pinned with the page's own background colour, and jumps to the top of a tab when it
// is picked while the page is scrolled down.
const doc = window.parent.document;
function setup() {
  const bar = doc.querySelector('.st-key-main_tabs [role="tablist"]');
  if (!bar) return;
  const app = doc.querySelector('.stApp');
  if (app) bar.style.backgroundColor = getComputedStyle(app).backgroundColor;
  if (bar.dataset.cwTop) return;
  bar.dataset.cwTop = '1';
  bar.addEventListener('click', (e) => {
    if (!e.target.closest('[role="tab"]')) return;
    const box = doc.querySelector('.st-key-main_tabs');
    const header = doc.querySelector('[data-testid="stHeader"]');
    const off = header ? header.getBoundingClientRect().height : 60;
    if (box && box.getBoundingClientRect().top < off) box.scrollIntoView({block: 'start'});
  });
}
// The reminder's link opens the yellow first tab. Streamlit can replace this frame on a rerun, which stops the old
// frame's handler, so each new copy takes the old handler off and puts its own on.
function readFirst() {
  if (doc.cwReadFirst) doc.removeEventListener('click', doc.cwReadFirst, true);
  doc.cwReadFirst = (e) => {
    const a = e.target.closest && e.target.closest('a[href="#read-first"]');
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    const tab = doc.querySelector('.st-key-main_tabs [role="tab"]');
    if (tab) { tab.click(); doc.querySelector('.st-key-main_tabs').scrollIntoView({block: 'start'}); }
  };
  doc.addEventListener('click', doc.cwReadFirst, true);
}
setup();
readFirst();
setInterval(setup, 1000);
</script>
"""


def main_tabs(unread: int = 0, waiting: bool = False) -> list:
    """The tabs, "Read your documents first" in front: yellow while documents wait to be read. The tab bar stays pinned under
    the top bar while scrolling (CSS below plus TAB_SCRIPT)."""
    if unread or waiting:
        yellow_first_tab("main_tabs")
    with st.container(key="main_tabs"):
        tabs = st.tabs([read_first_label(unread)] + TAB_NAMES)
    with st.container(key="tab_script"):
        st.iframe(TAB_SCRIPT, height=1)
    return tabs


st.markdown(f"### {esc(bond_title(base_terms))}")
nothing_read = not base_terms.get("documents") and not base_terms.get("covenants")
must_read = len(split_needed(unread_docs, base_terms.get("our_bond") or {})[0]) if unread_docs else 0
tab_first, tab_cov, tab_cash, tab_value, tab_defaults, tab_story, tab_slides, tab_report = main_tabs(must_read, nothing_read)
OTHER_TABS[:] = [tab_cov, tab_cash, tab_value, tab_defaults, tab_story, tab_slides, tab_report]
if must_read:           # a reminder at the top of every other tab
    for t in OTHER_TABS:
        with t:
            read_first_note(must_read, f"<a href='#read-first'>{read_first_label(must_read)}</a>")
with tab_first:         # the bond, the documents, what's missing, the review and the alerts
    b1, b2 = st.columns([3, 1])
    with b1:
        show_bond_picker()
    with b2:
        rating_box(base_terms.get("company") or "", ss.base_bundle["recovery"])
    if unread_docs:
        with st.container(border=True):
            show_free_route(unread_docs)
    elif nothing_read:
        with st.container(border=True):
            show_get_documents(company_analyzed())
    mismatch = [m.company for m in models if m.company and not ai.same_company(m.company,
                                                                               base_terms.get("company", ""))]
    if mismatch:
        # one company's covenants against another's numbers mean nothing, so the results wait
        theirs, same_key = base_terms.get("company") or "another company", f"same_co_{slug(mismatch[0])}"
        if ss.get(same_key) != theirs:
            st.error(md(f"Your model is for {mismatch[0]}, but the bond terms and debt loaded are {theirs}'s, so the "
                        f"results are not shown. Upload {mismatch[0]}'s indenture, credit agreement and latest 10-Q in "
                        "the sidebar (or load them under Saved companies)."))
        if st.checkbox("They are the same company under two names (a parent and the bond's issuer, for example): "
                       "show the results", value=ss.get(same_key) == theirs, key=f"{same_key}_{slug(theirs)}"):
            if ss.get(same_key) != theirs:
                ss[same_key] = theirs
                st.rerun()
        else:
            ss.pop(same_key, None)
            stop_results()
    if review_open:
        st.info(md(f"{len(review_open)} item{'s' if len(review_open) != 1 else ''} to review: see Review further "
                   "down. "
                   "The results below use the documents' values until you decide."))
    EXPORT["tab"] = "Documents"
    if base_terms.get("company"):            # the bond's company starts the SEC boxes when nothing is picked yet
        ss["bond_company_hint"] = re.sub(r",? (inc|corp|corporation|co|ltd|plc|llc)\.?$", "",
                                         str(base_terms["company"]), flags=re.I)
    show_terms_and_sources()
    if ss.get("company_problems"):
        for p in ss.company_problems:
            st.error(md(p))
        stop_results()
    if not models:
        for e in model_errors:
            st.error(e)
        st.info("Upload your model on the left.")
        stop_results()
    try:
        LOAD_PROBLEMS.clear()
        LOAD_PROBLEMS.extend(ss.get("company_gaps") or [])
        terms = terms_from_dict(base_terms, problems=LOAD_PROBLEMS)
        cap = capital_structure_from_dict(edited_cap, problems=LOAD_PROBLEMS)
    except (TermsError, KeyError, ValueError, TypeError) as e:
        st.error(md(f"The results cannot run yet: {plain_reason(e)}"))
        stop_results()

    choice = ss.get("ebitda_choice", CREDIT)
    drsk = ss.get("drsk")
    our_ytw = ss.get("our_ytw")
    ss.saved_issuer_rating = (edited_recovery or {}).get("published", {}).get("issuer_rating") or ""
    ss.refi_options = refi_options(cap, ss.saved_issuer_rating)
    ss.model_sofr = model_sofr(models)
    refi_rate, refi_source = refi_engine.choose(ss.refi_options)
    one_refi_rate(base_terms.get("company") or "", ss.refi_options, refi_rate)
    opts = Options(                 # SOFR comes from the model; new-debt spreads use the standard defaults
        ebitda_choice=choice, shock_bp=0.0, refi_rate=refi_rate, refi_source=refi_source,
        default_prob=(drsk / 100) if drsk is not None else None,
        bond_ytw=(our_ytw / 100) if our_ytw is not None else None)
    try:
        result = analyze(models, terms, cap, edited_recovery, opts)
        DECK_CHARTS[deck_full.DOWNSIDE_CHART] = deck_full.downside_chart(result)
    except (ModelFormatError, ValueError, KeyError) as e:
        st.error(md(f"Could not run the analysis: {e}"))
        stop_results()

    SECTION_PROBLEMS.clear()
    missing_slot = st.container()
with tab_first:
    review_box(top=True)
    alert_slot = st.empty()
    run_section("The alerts", lambda: show_alerts(alert_slot, *build_alerts(result, terms, cap)), box=False)
    run_section("Save as a holding", holding_box, result, base_terms, edited_cap, box=False)

with tab_cov:
    EXPORT["tab"] = "EBITDA and covenants"
    EXPORT["sheet"] = "EBITDA"
    run_section("EBITDA: issuer vs. yours", show_ebitda, result)
    run_section("Covenants, by category", show_covenants, result, terms, choice)
    flush_cards()

with tab_cash:
    EXPORT["tab"] = "Cash flow, debt capacity and liquidity"
    show_scenario_tables(terms, choice, result, ["payout", "capacity", "liquidity"])
    run_section("Loan-to-value", show_loan_to_value, models)
    flush_cards()

with tab_value:
    EXPORT["tab"] = "Loss, recovery and value"
    EXPORT["sheet"] = "Company-wide"
    run_section("Refinancing the next large maturity", show_refinancing, result)
    run_section("Altman Z-score", show_zscore, result, edited_recovery)
    run_section("Recovery (S&P method)", show_recovery, result, edited_recovery, terms)
    run_section("The recovery assumptions", recovery_box)
    run_section("Expected loss and market-implied default", show_expected_loss, result, terms, edited_recovery)
    if WRDS_UPLOADS:
        run_section("Credit default swap spread (Markit)", show_cds, terms)
    run_section("Fair price", show_pricing, terms)
    run_section("Closest competitors", show_competitors, terms)
    flush_cards()

with tab_defaults:
    EXPORT["tab"] = "Defaults"
    EXPORT["sheet"] = "Default history"
    run_section("Why US companies in your industry defaulted", show_default_history, terms, edited_recovery,
                result)
    flush_cards()
show_missing(missing_slot, result)
if os.environ.get("CREDIT_DUMP_EXPORT"):        # tests only: the recorded results, for the slide tests
    Path(os.environ["CREDIT_DUMP_EXPORT"]).write_text(json.dumps(
        {k: EXPORT[k] for k in ("tables", "notes", "charts")}, default=str, indent=1), encoding="utf-8")

with tab_story:
    run_section("Credit story", lambda: show_story_tab(base_terms.get("company") or "Company",
                                                       bond_title(base_terms).split(": ", 1)[-1], base_terms,
                                                       edited_cap, read_docs))

with tab_slides:
    run_section("Slides", lambda: show_slides_tab(list(EXPORT["tables"]), dict(EXPORT["notes"]), dict(EXPORT["charts"]), base_terms.get("company") or "Company", bond_title(base_terms)
                    .split(": ", 1)[-1], base_terms, edited_cap))

with tab_report:
    run_section("Pitch report", lambda: show_pitch_report_tab(base_terms.get("company") or "Company",
                                                              bond_title(base_terms).split(": ", 1)[-1], base_terms,
                                                              edited_cap, read_docs))

end_wait()          # every result is drawn: take the loading wheel away
