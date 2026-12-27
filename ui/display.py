"""Credit Wizard screens: tables, cards and the slide recorder; the function picker.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# =================================================================== display

def colour_css(color: str) -> str:
    if color not in PALETTE:
        return ""
    bg, fg = PALETTE[color]
    return f"background-color:{bg};color:{fg}"


def C(text, color: str = "", hover: str = "", under: str = "") -> dict:
    """One table cell: shown text, colour name, an optional hover tip and an optional small line underneath."""
    return {"text": text, "color": color, "tip": hover, "under": under}


def _cell(v) -> dict:
    if v is None:
        return C("")
    if isinstance(v, dict):
        return v
    if hasattr(v, "display"):
        return C(v.display, v.color)
    if isinstance(v, tuple):
        return C(*v)
    return C(str(v))


def R(label: str, cells: list, formula: str = "", hover: str = "", cls: str = "", href: str = "",
      name_tip: str = "") -> dict:
    """One table row: name, cells, a small formula line under the name, and a hover tip on the ▸ arrow.
    href: the name is a link (e.g. '#cat-debt' jumps to that box). name_tip: hovering the name itself (dotted
    underline) shows this text, e.g. what a covenant is."""
    return {"label": label, "cells": cells, "formula": formula, "hover": hover, "cls": cls, "href": href,
            "name_tip": name_tip}


# Every table drawn is also recorded here (with its section title and sheet) for the Excel download.
DECK_CHARTS: dict = {}       # the app's own charts for the full deck (deck_full.APP_CHARTS)
EXPORT = {"sheet": "Results", "title": "", "tab": "", "tables": [], "cards": [], "notes": {}, "charts": {}}
GRAPH_SLOTS = {}        # section title -> the empty space under its visible table, where its graph goes
HIDDEN = {"on": False}  # True while the other scenarios are drawn (hidden, only for the downloads)


def comment(lines) -> None:
    """Slide commentary for the section being drawn (sheet and title as recorded for the export): a list of
    bullets, or {"per_row": [...]} for one bullet beside each table row."""
    if lines:
        EXPORT["notes"][f"{EXPORT['sheet']} | {EXPORT['title'] or 'Results'}"] =             dict(lines) if isinstance(lines, dict) else list(lines)


def flush_cards() -> None:
    """Number cards drawn so far become one small table (label, value, note) in the export."""
    if EXPORT["cards"]:
        rows, EXPORT["cards"] = EXPORT["cards"], []
        record(["Value", "Note"], rows, "")


def record(columns: list, rows: list, first: str, **slide) -> None:
    """slide: how the table goes on a slide (slide=False leaves it off; slide_drop=[columns];
    formulas=True writes each row's formula under its name; rows_per_slide=n)."""
    EXPORT["tables"].append({
        "sheet": EXPORT["sheet"], "title": EXPORT["title"], "tab": EXPORT["tab"], "first": first,
        "columns": [str(c) for c in columns],
        "rows": [{"label": r["label"], "formula": r["formula"], "cls": r["cls"],
                  "cells": [{k: _cell(c)[k] for k in ("text", "color", "under")} for c in r["cells"]]}
                 for r in rows], **slide})


def table(columns: list, rows: list, first: str = "", col_cls: list = None, col_tips: list = None,
          look: str = "", **slide) -> None:
    """Draw an HTML table. Hover tips work on row names (the ▸ arrow), on cells and, with col_tips (one text per
    column, "" for none), on the column headings. look="fit": only as wide as what is in it."""
    flush_cards()
    record(columns, rows, first, **slide)
    col_cls = col_cls or [""] * len(columns)
    n = len(columns)
    col_tips = list(col_tips or []) + [""] * (n - len(col_tips or []))
    head = f"<th>{esc(first)}</th>" + "".join(
        f"<th class='{c}'>{tip(esc(h), t, right=j >= n - 3, cls='hd') if t else esc(h)}</th>"
        for j, (h, c, t) in enumerate(zip(columns, col_cls, col_tips)))
    body = []
    for r in rows:
        name = f"<b>{esc(r['label'])}</b>" if "total" in r["cls"] else esc(r["label"])
        if r.get("href"):
            name = f"<a href='{r['href']}' target='_self'>{name}</a>"
        if r.get("name_tip"):
            name = tip(name, r["name_tip"], cls="g")
        if r["hover"]:
            name += tip("<span class='arw'>▸</span>", r["hover"])
        if r["formula"]:
            name += f"<span class='fx'>{esc(r['formula'])}</span>"
        tds = [f"<td class='lab'>{name}</td>"]
        for j, raw in enumerate(r["cells"]):
            c = _cell(raw)
            inner = esc(c["text"])
            if c.get("under"):
                inner += f"<span class='fx'>{esc(c['under'])}</span>"
            if c["tip"]:
                inner = tip(inner, c["tip"], right=j >= n - 3)
            style = colour_css(c["color"])
            tds.append(f"<td class='{col_cls[j]}' style='{style}'>{inner}</td>")
        body.append(f"<tr class='{r['cls']}'>{''.join(tds)}</tr>")
    st.markdown(f"<table class='{f'ct {look}'.strip()}'><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>",
                unsafe_allow_html=True)
    if not HIDDEN["on"] and not first and EXPORT["title"] not in GRAPH_SLOTS:
        GRAPH_SLOTS[EXPORT["title"]] = st.container()



WRDS_TYPES = ["csv", "xlsx", "xls"]


def wrds_upload(key: str, label: str, how: str):
    """An upload box with where-to-get-it directions; the parsed file, or None (with the reason shown)."""
    up = st.file_uploader(label, type=WRDS_TYPES, key=key, help=how)
    st.caption(md(how))
    data, name = (up.getvalue(), up.name) if up is not None else (ss.get(key + "_given") or (None, None))
    if data is None:                                    # *_given: a (bytes, name) pair set by the tests
        return None
    try:
        return wf.read_table(data, name), name
    except wf.FileProblem as e:
        st.warning(md(f"{name}: {e}"))
        return None


IBES_HOW = ("**Where:** WRDS → IBES → IBES Academic → Summary History → Summary Statistics (Non-EPS, "
            "statsum_xepsus). Company: the ticker. Measures: **SAL** (revenue), **EBT** (EBITDA), **EBI** (EBIT). "
            "Fiscal period: annual. Output: .csv or Excel. All amounts are in $ millions.")


# IBES and Markit come from WRDS, which students can't use: their upload boxes stay hidden unless the secret
# WRDS_UPLOADS is set (e.g. WRDS_UPLOADS = "on" once someone with WRDS access can download the files).
WRDS_UPLOADS = bool(keys.secret("WRDS_UPLOADS"))
FORECASTS_FRESH_DAYS = 7          # analysts' forecasts change slowly: a saved copy this recent needs no new request


def forecast_button(cik: str, fetched: str) -> None:
    """Uses one of the day's requests on the shared Alpha Vantage key, only when pressed."""
    left = market.uses_left()
    try:
        age = (dt.date.today() - dt.date.fromisoformat(fetched)).days if fetched else None
    except ValueError:
        age = None
    fresh = age is not None and age < FORECASTS_FRESH_DAYS
    a, b = st.columns([1.4, 3], vertical_alignment="center")
    pressed = a.button("Get analysts' forecasts", key="get_forecasts", disabled=not cik or left == 0 or fresh,
                       help="Uses one of the day's requests on the shared Alpha Vantage key.")
    b.markdown(md(f"**{left} of {market.DAILY_LIMIT} uses left today.** Limited use per day for all users, so be "
                  "careful using it too much." + (f" The saved forecasts are under {FORECASTS_FRESH_DAYS} days old: "
                                                  "no need to use one." if fresh else "")))
    if pressed:
        with st.spinner("Getting the analysts' forecasts..."):
            _, _, _, msg = market.load_estimates(cik, fetch=True)
        ss.forecast_msg = msg
        st.rerun()




def model_lines(m) -> dict:
    """{year: revenue $mm} of a team model's projected years."""
    vals = {pp.year: m.value("revenue", pp.key) for pp in (m.projected if m and m.lines.get("revenue") else [])}
    return {y: v / 1000.0 for y, v in vals.items() if v is not None}


def build_lines() -> dict:
    """{year: revenue $mm} from the Revenue build when it has been made this visit (no model needed)."""
    a = ss.get("export_rev_build")
    if a is None:
        return {}
    k = 1 / 1000.0 if "thousand" in str(a.units).lower() or "000" in str(a.units) else 1.0
    return {y: a.total[y] * k for y in a.projected if a.total.get(y) is not None}


def analysts_company() -> tuple:
    """(cik, name) of the company the forecasts are for: the one pulled from SEC, else the model's own company."""
    core = ss.get("sec_core") or {}
    if core.get("cik"):
        return str(core["cik"]), core.get("ticker") or core.get("name", "")
    for name in (ss.get("sec_ticker"), ss.get("analysts_company_name"),
                 "XPO" if ss.get("review_sample") or ss.get("seg_sample") else ""):
        if name:
            found = dh.lookup_sic(name, online=False) or dh.lookup_sic(name)
            if found:
                return str(found["cik"]), name
    return "", ""


def show_analysts(ours_rev: dict, ours_label: str, models_for_ibes=None) -> None:
    """The analysts' forecasts against the projections: every figure the free source gives, then the IBES upload.
    The IBES file stands on its own: it shows with no Alpha Vantage key and when the free source has nothing."""
    st.markdown("#### Analysts' forecasts")
    show_free_forecasts(ours_rev, ours_label)
    if WRDS_UPLOADS and models_for_ibes:
        show_ibes(models_for_ibes)


def show_free_forecasts(ours_rev: dict, ours_label: str) -> None:
    """The Alpha Vantage revenue forecasts against the projections: one short table per question."""
    cik, name = analysts_company()
    if not cik:
        note("Pick the company in an SEC box on the left (or upload its model) to see the analysts' forecasts.",
             small=True)
        return
    fc, ticker, fetched, msg = market.load_estimates(cik)
    if keys.secret(keys.ALPHA_VANTAGE):
        forecast_button(cik, fetched)
    if ss.get("forecast_msg"):
        st.warning(md(ss.pop("forecast_msg")))
    hit = market.saved_estimates(cik)
    ests = analysts.parse(hit.get("raw"))
    ys = [e for e in analysts.years(ests) if e.revenue]
    if not ys:
        note(msg or "No forecasts for this company.", small=True)
        return
    cols = [e.label for e in ys]

    def money_(v):
        return C(f"${v:,.0f}mm" if v else "n.a.")

    def diff(ours, cons):
        if ours is None or not cons:
            return C("n.a.")
        d = ours / cons - 1
        return C(f"{d * 100:+.1f}%", flags.RED if abs(d) > 0.10 else "")
    mine = ours_label[:1].upper() + ours_label[1:]
    g = analysts.growth(ests)
    ours_g = {y: ours_rev[y] / ours_rev[y - 1] - 1 for y in ours_rev if y - 1 in ours_rev and ours_rev[y - 1]}
    st.markdown("**1. Revenue: is yours close to what analysts expect?**")
    rows = [R("Analysts' average", [money_(e.revenue) for e in ys])]
    if ours_rev:
        rows += [R(mine, [money_(ours_rev.get(e.year)) for e in ys]),
                 R("Yours against theirs", [diff(ours_rev.get(e.year), e.revenue) for e in ys], cls="total")]
    table(cols, rows, first="Fiscal year")
    both = [e for e in ys if e.year in ours_rev]
    red = [str(e.year) for e in both if abs(ours_rev[e.year] / e.revenue - 1) > 0.10]
    bullets([f"More than 10% away from the analysts in {', '.join(red)} (in red): check the assumptions behind those years."
             if red else "Your revenue is within 10% of the analysts' average in every year both cover." if both else
             "Your projections and the analysts' forecasts have no year in common." if ours_rev else
             "Upload your model (or make the Revenue build) to compare your projections."])
    if g:
        st.markdown("**2. Growth: do you grow faster or slower?**")
        shown = [e for e in ys if e.year in g]
        rows = [R("Analysts", [C(f"{g[e.year]:+.1%}") for e in shown])]
        if ours_g:
            rows.append(R(mine, [C(f"{ours_g[e.year]:+.1%}" if e.year in ours_g else "n.a.") for e in shown]))
        table([e.label for e in shown], rows, first="Revenue growth")
        said = analysts.growth_reading(g, ours_g)
        if said:
            bullets([said])
    st.markdown(f"**{3 if g else 2}. How sure are the analysts?**")
    table(cols, [R("Lowest forecast", [money_(e.revenue_low) for e in ys]),
                 R("Highest forecast", [money_(e.revenue_high) for e in ys]),
                 R("Gap between them", [C(f"{e.spread:.0%}" if e.spread is not None else "n.a.",
                                          flags.RED if (e.spread or 0) > analysts.WIDE else "") for e in ys],
                   hover="The highest less the lowest forecast, as a share of the average."),
                 R("Number of analysts", [C(str(e.revenue_analysts or "n.a.")) for e in ys])], first="Fiscal year")
    said = analysts.spread_reading(ests)
    if said:
        bullets([said])
    qs = [q for q in analysts.quarters(ests, dt.date.today().isoformat()) if q.revenue][:4]
    if qs:
        st.markdown(f"**{4 if g else 3}. The coming quarters**")
        table([q.label for q in qs], [R("Analysts' average revenue", [money_(q.revenue) for q in qs]),
                                      R("Number of analysts", [C(str(q.revenue_analysts or "n.a.")) for q in qs])],
              first="Quarter")
    st.caption(md(f"Source: analysts' estimates from Alpha Vantage ({ticker or name}), saved {fetched or 'n.a.'}."))


def show_ibes(models) -> None:
    st.markdown("**IBES consensus (from WRDS), with EBITDA**")
    got = wrds_upload("ibes_file", "Upload the IBES consensus file", IBES_HOW)
    if got is None:
        return
    df, name = got
    try:
        f = wf.read_ibes(df)
    except wf.FileProblem as e:
        st.warning(md(f"{name}: {e}"))
        return
    m = models[0] if models else None
    proj = [pp for pp in m.projected] if m else []
    years = sorted({y for v in f.values.values() for y in v})
    rows = []
    for measure, keys_ in (("Revenue", ("revenue",)), ("EBITDA", ("adj_ebitda", "ebitda")), ("EBIT", ())):
        cons = f.values.get(measure)
        if not cons:
            continue
        key = next((k for k in keys_ if m and m.lines.get(k)), None)
        ours = {pp.year: m.value(key, pp.key) / 1000.0 for pp in proj if key and m.value(key, pp.key) is not None}
        n = max((c.analysts or 0) for c in cons.values())
        rows.append(R(f"{measure}: consensus (median)", [C(f"${cons[y].median:,.0f}mm" if y in cons else "n.a.",
                                                            hover=(f"{cons[y].analysts or '?'} analysts, as of "
                                                                   f"{cons[y].as_of}; range ${cons[y].low or 0:,.0f}"
                                                                   f"-{cons[y].high or 0:,.0f}mm") if y in cons
                                                            else "") for y in years],
                      hover=f"Up to {n} analysts."))
        if ours:
            label = {"adj_ebitda": "Adjusted EBITDA", "ebitda": "EBITDA", "revenue": "Revenue"}[key]
            rows.append(R(f"{measure}: your base case ({label})",
                          [C(f"${ours[y]:,.0f}mm" if y in ours else "n.a.") for y in years]))
            rows.append(R("Difference", [C("n.a." if y not in ours or y not in cons or not cons[y].median else
                                           f"{(ours[y] / cons[y].median - 1) * 100:+.1f}%",
                                           flags.RED if y in ours and y in cons and cons[y].median and
                                           abs(ours[y] / cons[y].median - 1) > 0.10 else "") for y in years],
                          cls="total"))
    if not rows:
        st.warning("The file has no revenue or EBITDA forecasts for these years.")
        return
    table([str(y) for y in years], rows, first="Fiscal year")
    big = [r for r in rows if r["label"] == "Difference" and any(c.get("color") for c in r["cells"])]
    note(("Red: more than 10% away from the consensus. Check the assumptions behind those years." if big else
          "Your base case is within 10% of the consensus in every year shown.") +
         " IBES EBITDA follows each analyst's own definition, closer to reported than adjusted EBITDA.", small=True)
    st.caption(f"Source: IBES Summary History via WRDS ({name}){', ' + f.company if f.company else ''}.")



def show_modeling_function() -> None:
    """The second function: checks on the team's model. Suggestions only; the model is never changed."""
    prepare_saved()
    with st.sidebar:
        st.header("1. Your Model")
        up = st.file_uploader("Upload your model (.xlsx)", type=["xlsx"], key="review_upload")
        if up is None and saved("model"):
            up = saved("model")[0]
            using_saved([up])
        st.checkbox("Use the XPO sample model", key="review_sample", disabled=up is not None,
                    help="To try the checks. Ignored when you upload your own file.")
        st.header("2. The Company's 10-Ks")
        pulled = edgar_box("mr", st)
        tenks = st.file_uploader("Or upload the 10-Ks (.pdf)", type=["pdf"], accept_multiple_files=True,
                                 key="seg_upload")
        if not tenks and pulled.get("tenks") and not (pulled.get("from_saved") and saved("tenks")):
            tenks = pulled["tenks"]
        elif not tenks:
            tenks = saved("tenks")
            using_saved(tenks)
        st.checkbox("Use the XPO sample 10-Ks (2025 and 2023)", key="seg_sample", disabled=bool(tenks),
                    help="Readings of XPO's 2025 and 2023 10-Ks, already checked, to try the comparison.")
        st.header("3. Management's Guidance")
        if pulled.get("guides"):
            st.caption(md("From SEC: " + ", ".join(d.name for d in pulled["guides"]) + "."))
        guides = st.file_uploader("Or upload the earnings call transcript, investor presentation and 10-Q (.pdf)",
                                  type=["pdf"], accept_multiple_files=True, key="gd_upload")
        if not guides:
            guides = saved("guidance")
            using_saved(guides)
        guides = (guides or []) + paste_box("gd", st) + (pulled.get("guides") or [])
        st.checkbox("Use the XPO sample (Q3 2026 call, presentation and 10-Q)", key="gd_sample",
                    disabled=bool(guides), help="Readings of XPO's Q3 2026 documents, already checked.")
        guides = with_outlook(guides, tenks or [], bool(ss.get("gd_sample")))
        saved_companies_box()
    built = ss.get("mx_result")
    if up is not None:
        data, name = model_numbers(up.getvalue()), up.name
    elif ss.get("review_sample") and SAMPLE_MODEL.exists():
        data, name = SAMPLE_MODEL.read_bytes(), SAMPLE_MODEL.name
    elif built and len(built) == 5 and not ss.get("seg_sample"):
        data, name = built[2], f"{built[1].company} (built by the app)"
    else:
        data, name = None, None
    keep_statements(tenks or [], bool(ss.get("seg_sample")))
    tenk_docs = [read_any(u) for u in tenks or []]
    try:
        who = filings_company(tenk_docs) if tenk_docs else None
    except Exception:                                        # noqa: BLE001  (SEC can't be reached: named as uploaded)
        who = None
    name_files_for(who[0] if who else "XPO" if ss.get("seg_sample") else "", tenk_docs)
    ss["mr_model_data"] = data                # the tabs that work without 10-Ks ask it which company this is
    sampled = bool(ss.get("seg_sample")) and not tenks
    to_read = len(tenk_readings(tenks, False)[1]) + ltm_to_read(tenks, guides) if tenks else 0
    if to_read or not (tenks or sampled):
        yellow_first_tab("model_tabs")
    with st.container(key="model_tabs"):
        first_tab, check_tab, proj_tab, pb_tab, rev_tab, cost_tab, export_tab = st.tabs(
            [read_first_label(to_read), *MODEL_TABS[1:]])
    with st.container(key="model_tab_script"):
        st.iframe(MODEL_TAB_SCRIPT, height=1)
    with first_tab:
        if sampled:
            st.success("The XPO sample is already read.")
        if not sampled or (guides and guidance_readings(guides, False)[1]):
            model_reading(tenks or [], guides or [], sampled)
    if to_read:
        for tab in (check_tab, proj_tab, pb_tab, rev_tab, cost_tab):
            with tab:
                read_first_note(to_read, f"<a class='tablink' href='#tab-first' target='_self'>{read_first_label(to_read)}</a>")
    if data is None and not tenks and not ss.get("seg_sample"):
        for tab, k in ((check_tab, "nomodel_check"), (proj_tab, "nomodel_proj"), (rev_tab, "nomodel_rev"), (cost_tab, "nomodel_cost")):
            with tab:
                sec_pull_here(k)
        with proj_tab:
            with st.container(border=True):
                show_analysts({}, "")
        with pb_tab:
            sec_pull_here("nomodel_pb")
        with export_tab:
            show_export_tab()
        return
    with pb_tab:
        show_pb_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with rev_tab:
        show_segment_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with cost_tab:
        show_cost_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with export_tab:
        show_export_tab("XPO" if (ss.get("review_sample") and up is None) or sampled else "")
    if data is None:                          # no model yet: the recommendations from the 10-Ks alone
        with check_tab:
            st.caption("No model yet. Once you upload or build one, it is checked against these.")
            with st.container(border=True):
                got = show_tenk_section(None, "", tenks or [], bool(ss.get("seg_sample")))
            show_optional_readings(tenks or [], guides or [])
            with st.container(border=True):
                show_statement_section(None, "", got, "layout")
        with proj_tab:
            with st.container(border=True):
                show_statement_section(None, "", got, "howto")
            with st.container(border=True):
                show_guidance_section(None, "", got, None, guides or [], bool(ss.get("gd_sample")))
            with st.container(border=True):
                show_analysts(build_lines(), "your Revenue build")
        return
    with st.spinner("Checking the model..."):
        res = review_model(data, name)
    with check_tab:
        with st.container(border=True):
            show_findings(res)                # errors in the model first
        with st.container(border=True):
            got = show_tenk_section(data, name, tenks or [], bool(ss.get("seg_sample")))
        show_optional_readings(tenks or [], guides or [])
        with st.container(border=True):
            show_statement_section(data, name, got, "layout")
    with proj_tab:
        with st.container(border=True):
            show_statement_section(data, name, got, "howto")
        with st.container(border=True):
            show_guidance_section(data, name, got, res, guides or [], bool(ss.get("gd_sample")))
        with st.container(border=True):
            try:
                m = load_model_bytes(name, data)
            except Exception as e:                  # noqa: BLE001  (a model the loader can't read: no comparison)
                ss["analysts_model_problem"] = f"{type(e).__name__}: {e}"
                m = None
            show_analysts(model_lines(m), "your model", [m] if m else None)


INTRO = ROOT / "assets" / "intro.html"
if not ss.get("intro_seen") and INTRO.exists() and not os.environ.get("CREDIT_NO_INTRO"):
    ss["intro_seen"] = True              # once per visit: the wizard, the spell, the deck (click to skip)
    art = base64.b64encode((ROOT / "assets" / "intro.svg").read_bytes()).decode()
    st.html(INTRO.read_text(encoding="utf-8").replace("{{ART}}", "data:image/svg+xml;base64," + art))

with st.container(key="cw_head"):
    with st.container(key="cw_theme"):
        st.toggle(":material/dark_mode: Dark mode", key="dark_mode", on_change=_remember_choice,
                  help="Switch the whole app to dark colours. Kept in the address, so a reload or a shared link "
                       "opens the same way.")
    head_l, head_r = st.columns([1, 6], vertical_alignment="center")
    if LOGO.exists():
        head_l.image(str(LOGO), width=150)
    head_r.markdown(brand_html(is_dark()), unsafe_allow_html=True)
ss.setdefault("function", MODEL_FUNCTION)
FUNCTION = st.radio("Function", [MODEL_FUNCTION, BOND_FUNCTION, POSITION_FUNCTION], label_visibility="collapsed",
                    key="function", horizontal=True, width="stretch",       # drawn as three cards (ui/common.py)
                    captions=["Check your model, or build one from filings.",
                              "Test covenants, debt capacity and recovery.", POSITION_CAPTION])
early_token_warning()
if FUNCTION == MODEL_FUNCTION:
    show_modeling_function()
    st.stop()
if FUNCTION == POSITION_FUNCTION:
    show_portfolio_function()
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
    models_box = st.container()     # a main line read from a row with a similar name (filled once the models are loaded)
    bond_build_box(bool(uploads))
    built_model = ss.get("bond_built") if not uploads else None
    use_samples = bool(use_samples and not uploads and not built_model)      # never next to your own model

    docs_box = st.container()       # 2. company documents   (filled below, once that code is defined)
    company_box = st.container()    # 3. which company the Results tab shows
    with st.container():            # 4. saved companies, at the end
        saved_companies_box()
