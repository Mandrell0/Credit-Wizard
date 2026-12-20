"""The page itself, top to bottom: the page settings and CSS, the intro, the function picked, the sidebar boxes, the
start screen, the bond picked, the tabs and every section drawn in its tab. Everything it calls is defined in the
other ui/ files, which run before it.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


st.set_page_config(page_title="Credit Wizard", page_icon=str(ICON) if ICON.exists() else None, layout="wide")


st.markdown(CSS, unsafe_allow_html=True)


ss["ai_tasks_before"] = ss.pop("ai_tasks", {})     # the One AI file box: the tasks the boxes listed on the last run


_GLOSS_RE = re.compile(r"(?<![\w.])(" + "|".join(re.escape(k) for k in _GLOSS_KEYS) + r")(?!\w)", re.IGNORECASE)


if "base_bundle" not in ss:
    if not fixture_prefixes():
        st.error("No saved terms found in the fixtures folder.")
        st.stop()
    set_base_bundle(load_fixture_bundle(fixture_prefixes()[0]))


if not ss.get("intro_seen") and INTRO.exists() and not os.environ.get("CREDIT_NO_INTRO"):
    ss["intro_seen"] = True              # once per visit: the wizard, the spell, the deck (click to skip)
    art = base64.b64encode((ROOT / "assets" / "intro.svg").read_bytes()).decode()
    st.html(INTRO.read_text(encoding="utf-8").replace("{{ART}}", "data:image/svg+xml;base64," + art))


with st.container(key="cw_head"):
    head_l, head_r = st.columns([1, 6], vertical_alignment="center")
    if LOGO.exists():
        head_l.image(str(LOGO), width=110)
    head_r.title("Credit Wizard")


ss.setdefault("function", MODEL_FUNCTION)


FUNCTION = st.radio("Which function do you want to use?", [MODEL_FUNCTION, BOND_FUNCTION, POSITION_FUNCTION],
                    key="function", horizontal=True,
                    captions=["Checks your model against the filings, or builds a full model from them.",
                              "Covenants, debt capacity, recovery and value, from your model (or one the app builds) "
                              "and the company's documents.",
                              "Watches a bond the fund holds: new filings, the numbers since the pitch, alerts."])


if FUNCTION == MODEL_FUNCTION:
    show_modeling_function()
    st.stop()


if FUNCTION == POSITION_FUNCTION:
    show_positions_function()
    st.stop()


st.divider()


prepare_saved()


with st.sidebar:
    st.header("1. Your Models")
    uploads = st.file_uploader("Upload your model files (.xlsx), one per scenario", type=["xlsx"],
                               accept_multiple_files=True, key="model_uploads")
    if not uploads:
        uploads = saved("bond_models")
        using_saved(uploads)
    ss.setdefault("use_samples", False)      # off at the start: nothing is shown until you load something
    built_model = ss.get("bond_built") if not uploads else None
    use_samples = st.checkbox("Use the XPO sample models (Base + Downside)", key="use_samples",
                              disabled=bool(uploads) or bool(built_model),
                              help="To try the app. Ignored when you upload your own files.")
    with st.expander("No model yet? Build the model from the company's filings", expanded=False):
        bond_build_box(bool(uploads))
        built_model = ss.get("bond_built") if not uploads else None
    models_box = st.container()     # how each model was read (filled once the models are loaded)

    docs_box = st.container()       # 2. company documents   (filled below, once that code is defined)
    read_box = st.container()       # 3. reading them with an AI chat
    company_box = st.container()    # 4. which company the Results tab shows
    with st.container():            # 5. saved companies, at the end
        saved_companies_box()


sources = [(f.name, f.getvalue()) for f in uploads] if uploads else \
    [(built_model[0], built_model[1])] if built_model else \
    ([(p.name, p.read_bytes()) for p in SAMPLE_MODELS if p.exists()] if use_samples else [])


row_choices = load_row_choices()


for name, data in sources:
    try:
        models.append(load_model_bytes(name, data, tuple(sorted(row_choices.get(name, {}).items()))))
        model_files.append((name, data))
    except ModelFormatError as e:
        model_errors.append(str(e))
    except Exception as e:  # a file openpyxl cannot read at all
        model_errors.append(f"{name}: could not open this file as an Excel model ({e}).")


# Run was pressed: a loading wheel at the top of the page stays until every result has been drawn
RUNNING = ss.pop("free_run_pending", None)


WAIT_BOX = st.empty()


if RUNNING:
    WAIT_BOX.markdown("<div class='wait'><span class='wheel'></span><div>Checking the AI's responses and running "
                      "the results...<small>This can take up to 2 minutes, depending on the size of the "
                      "documents. Please wait.</small></div></div>", unsafe_allow_html=True)


show_how_models_were_read()


with docs_box:
    read_docs = sidebar_documents()
    checklist_slot = st.container()


if RUNNING:
    run_free_replies([d for d in read_docs if d.fingerprint in RUNNING])


with read_box:
    companies_read, unread_docs = sidebar_reading(read_docs)


with company_box:
    download_slot = sidebar_company(companies_read, read_docs)


# nothing loaded yet (no models, no documents, no terms file): show the steps instead of any company
NOTHING_LOADED = not sources and not read_docs and ss.get("terms_file") is None


with checklist_slot:
    st.markdown("**Documents**")
    documents_checklist({} if NOTHING_LOADED else ss.base_bundle, {d.doc_type for d in read_docs})


review_open = rv.open_items(ss.review["items"], ss.review["decisions"]) if ss.get("review") else []


if NOTHING_LOADED:
    st.markdown(START_PURPOSE)
    documents_needed()
    st.divider()
    st.markdown(START_STEPS)
    end_wait()
    st.stop()


edited_cap, edited_recovery = debt_inputs(ss.base_bundle)      # the boxes are drawn inside Results


# which bond we are analyzing: picked at the top of Results (read here first, since everything depends on it)
BOND_KEY = f"bond_pick_{slug(ss.base_bundle['terms'].get('company') or 'company')}"


bond_opts = bonds.options(ss.base_bundle["terms"], edited_cap)


BOND_BY_LABEL = {o.label: o.key for o in bond_opts}


if ss.get(BOND_KEY) not in BOND_BY_LABEL:
    ss.pop(BOND_KEY, None)


saved_bond = load_bond_choices().get(ai.company_key(ss.base_bundle["terms"].get("company") or "") or "")


bond_choice = bonds.apply(ss.base_bundle["terms"], edited_cap, BOND_BY_LABEL.get(ss.get(BOND_KEY)) or saved_bond)


base_terms, edited_cap = bond_choice.terms, bond_choice.capital_structure


current_bundle = {**ss.base_bundle, "terms": base_terms, "capital_structure": edited_cap,
                  "recovery": edited_recovery}


download_slot.download_button("Download these terms (.json)", json.dumps(current_bundle, indent=2, default=str),
                              file_name=f"{slug(base_terms.get('company', 'terms'))}_terms_bundle.json",
                              mime="application/json")


st.markdown(f"### {esc(bond_title(base_terms))}")


all_tabs = main_tabs(len(unread_docs))


tab_home, tab_cov, tab_cash, tab_value, tab_defaults, tab_story, tab_slides = all_tabs[-7:]


OTHER_TABS[:] = [tab_cov, tab_cash, tab_value, tab_defaults, tab_story, tab_slides]


if unread_docs:         # the documents come first: their own yellow tab, and a reminder at the top of every other tab
    with all_tabs[0]:
        with st.container(border=True):
            show_free_route(unread_docs)
    n_unread = len(unread_docs)
    for t in all_tabs[1:]:
        with t:
            st.markdown(f"<div class='todo'>{n_unread} document{'s' if n_unread != 1 else ''} still to read: "
                        f"start with the yellow <a href='#read-first'>{read_first_label(n_unread)}</a> tab. "
                        "Until then the results use the saved terms.</div>", unsafe_allow_html=True)


with tab_home:      # Home: the bond, the documents, what's missing, downloads, review and alerts
    show_bond_picker()
    mismatch = [m.company for m in models if m.company and not ai.same_company(m.company,
                                                                               base_terms.get("company", ""))]
    if mismatch:
        st.warning(md(f"The model is for {mismatch[0]}, but the terms shown are {base_terms.get('company')}'s. "
                      "Pick the right company in the sidebar, or upload that company's model."))
    if review_open:
        st.info(md(f"{len(review_open)} item{'s' if len(review_open) != 1 else ''} to review: see Review further "
                   "down this tab. "
                   "The results below use the documents' values until you decide."))
    EXPORT["tab"] = "Home"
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
        st.info("Upload at least one of your models, or tick 'Use the XPO sample models' in the sidebar.")
        stop_results()
    try:
        LOAD_PROBLEMS.clear()
        LOAD_PROBLEMS.extend(ss.get("company_gaps") or [])
        terms = terms_from_dict(base_terms, problems=LOAD_PROBLEMS)
        cap = capital_structure_from_dict(edited_cap, problems=LOAD_PROBLEMS)
    except (TermsError, KeyError, ValueError, TypeError) as e:
        st.error(md(f"The results cannot run yet: {plain_reason(e)}"))
        st.caption("Fix the terms file, or the debt table below.")
        debt_box(open_=True)
        stop_results()

    choice = ss.get("ebitda_choice", CREDIT)
    drsk = ss.get("drsk")
    our_ytw = ss.get("our_ytw")
    ytw = ss.get("ytw")
    own = ss.get("refi_own")
    ss.saved_issuer_rating = (edited_recovery or {}).get("published", {}).get("issuer_rating") or ""
    ss.refi_options = refi_options(cap, (ytw / 100) if ytw else None, ss.saved_issuer_rating)
    ss.model_sofr = model_sofr(models)
    refi_rate, refi_source = refi_engine.choose(ss.refi_options, (own / 100) if own else None)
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


with tab_slides:        # the downloads sit with the slides: every way to take the results out of the app
    with st.container(border=True):
        st.subheader("Download the results")
        export_slot = st.container()


with tab_home:
    review_box(top=True)
    alert_slot = st.empty()
    run_section("The alerts", lambda: show_alerts(alert_slot, *build_alerts(result, terms, cap)), box=False)


with tab_cov:
    EXPORT["tab"] = "EBITDA and covenants"
    EXPORT["sheet"] = "EBITDA"
    run_section("EBITDA: issuer vs. yours", show_ebitda, result)
    run_section("Analysts' forecasts", show_consensus, models, terms)
    run_section("Covenants, by category", show_covenants, result, terms, choice)
    flush_cards()


with tab_cash:
    EXPORT["tab"] = "Cash flow, debt capacity and liquidity"
    show_scenario_tables(terms, choice, result, ["payout", "capacity", "liquidity"],
                         after={"liquidity": debt_box})


with tab_value:
    EXPORT["tab"] = "Loss, recovery and value"
    EXPORT["sheet"] = "Company-wide"
    run_section("Refinancing the next large maturity", show_refinancing, result)
    run_section("Altman Z-score", show_zscore, result, edited_recovery)
    run_section("Equity cushion (market value)", show_equity_cushion, terms, cap, models)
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


run_section("The download buttons", _exports, box=False)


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


with tab_slides:
    run_section("Save as a holding", show_save_holding, result, terms, cap, edited_recovery)


end_wait()          # every result is drawn: take the loading wheel away
