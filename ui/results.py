"""Credit Wizard screens: models, debt, ratings and the results sections.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# ================================================ load models (fail loudly)

model_errors = []
models = []
model_files = []        # (name, bytes) for each loaded model, in the same order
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



READ_COLOUR = {"exact": "green", "chosen": "green", "close": "yellow", "missing": "red"}
READ_TEXT = {"exact": "found", "chosen": "picked by you", "close": "close match: check it", "missing": "not found"}


def pick_row(model_name: str) -> None:
    key, row = ss.get(f"rowkey_{model_name}"), ss.get(f"rowpick_{model_name}")
    save_row_choice(model_name, key, None if row == "auto" else row)


def show_how_models_were_read() -> None:
    """Sidebar: for each model, which row each main line item came from, and a way to pick another row."""
    if not models:
        return
    with models_box.expander("How your model was read", expanded=False):
        for m in models:
            name = Path(m.path).name
            st.markdown(f"**{esc(name)}** ({esc(m.scenario_name)})")
            shown = [r for r in m.read if r.need != "extra" or r.status in ("close", "chosen")]
            lis = "".join(
                f"<li><span style='{colour_css(READ_COLOUR[r.status])};padding:0 4px;border-radius:3px'>"
                f"{esc(READ_TEXT[r.status])}</span> <b>{esc(r.title)}</b>"
                + (f": row {r.row} '{esc(r.label)}'" if r.row else
                   (": the results that use it show n.a." if r.need == "main" else "")) + "</li>"
                for r in shown)
            st.markdown(f"<ul class='note' style='font-size:0.85em'>{lis}</ul>", unsafe_allow_html=True)
            items = {r.key: r for r in m.read}
            key = st.selectbox("Change a line item", list(items), key=f"rowkey_{name}",
                               format_func=lambda k: items[k].title)
            sheet = items[key].sheet
            rows = ["auto"] + [r for r, _ in m.row_labels.get(sheet, [])]
            labels = dict(m.row_labels.get(sheet, []))
            current = items[key].row if items[key].status == "chosen" else "auto"
            st.selectbox(f"Row to use ('{sheet}' tab)", rows, index=rows.index(current) if current in rows else 0,
                         key=f"rowpick_{name}",
                         format_func=lambda r: "Let the app find it" if r == "auto" else f"Row {r}: {labels[r]}")
            st.button("Use this row", key=f"rowsave_{name}", on_click=pick_row, args=(name,),
                      help="Saved for this model file; the results update at once.")


@st.cache_resource(show_spinner=False)
def open_workbook(name: str, data: bytes):
    """The model's saved values, for the model review (one read per file)."""
    return openpyxl.load_workbook(io.BytesIO(data), data_only=True)


# ================================================ editable debt and recovery

def src_cols(src: dict) -> dict:
    src = src or {}
    return {"source_doc": src.get("document"), "page": src.get("page"),
            "section": src.get("section"), "quote": src.get("quote")}


def src_from(row: dict, default_doc=None) -> dict:
    page = clean(row.get("page"))
    return {"document": clean(row.get("source_doc")) or default_doc,
            "page": int(page) if page is not None else None,
            "section": clean(row.get("section")) or "", "quote": clean(row.get("quote")) or ""}


def editor(df: pd.DataFrame, key: str, column_config: dict, ui=st) -> list:
    if isinstance(ui, _Quiet):          # not drawn here: apply the edits typed into the table (kept by Streamlit)
        return _with_edits(df, ss.get(f"{key}_{ss.bundle_version}"))
    out = st.data_editor(df, key=f"{key}_{ss.bundle_version}", num_rows="dynamic", hide_index=True,
                         column_config=column_config, width="stretch")
    return [{k: clean(v) for k, v in r.items()} for r in out.to_dict("records")]


class _Quiet:
    """Stands in for st while the debt and recovery inputs are only read: the boxes are drawn further down the
    Results tab (under Liquidity and Recovery), but the analysis above needs their values first."""
    def columns(self, n):
        return [self] * (n if isinstance(n, int) else len(n))

    def caption(self, *a, **k):
        pass

    subheader = info = markdown = caption

    def number_input(self, label, value=None, key=None, **k):
        return ss.get(key, value)

    def date_input(self, label, value=None, key=None, **k):
        return ss.get(key, value)


def _with_edits(df: pd.DataFrame, state) -> list:
    """The table's rows after the edits Streamlit keeps for a data editor (changed, deleted and added rows)."""
    rows = [{k: clean(v) for k, v in r.items()} for r in df.to_dict("records")]
    if not isinstance(state, dict):
        return rows
    for i, change in (state.get("edited_rows") or {}).items():
        if int(i) < len(rows):
            rows[int(i)].update(change)
    gone = {int(i) for i in state.get("deleted_rows") or []}
    rows = [r for j, r in enumerate(rows) if j not in gone]
    return rows + [dict(r) for r in state.get("added_rows") or []]


def source_config(doc_keys: list) -> dict:
    return {
        "source_doc": st.column_config.SelectboxColumn("Source document", options=doc_keys, required=True),
        "page": st.column_config.NumberColumn("PDF page", min_value=1, step=1, format="%d", required=True,
                                              help="The PDF page number, not the number printed on the page."),
        "section": st.column_config.TextColumn("Section", required=True),
        "quote": st.column_config.TextColumn("Short quote", required=True, width="large"),
    }


# ---------------------------------------------------------------- S&P rating look-up (top of Results)

SP_NOT_RATED = "Not entered"
SP_NO_GRADE = "None published"
SP_RATINGS = [SP_NOT_RATED] + RATING_LADDER[::-1]
SP_GRADES = [SP_NO_GRADE] + [g for g, _, _ in SP_SCALE]


def sp_links(company: str) -> tuple:
    """(S&P's ratings site, a web search for the company's page on it). S&P's company pages are addressed by
    an internal number, not the name, so there is no direct link."""
    q = urllib.parse.quote_plus(f'"{company}" site:spglobal.com/ratings')
    return "https://www.spglobal.com/ratings/en", f"https://www.google.com/search?q={q}"


def apply_sp_lookup(r: dict) -> None:
    """Copy what was typed in the S&P boxes (Recovery section of Results) into the recovery inputs.
    Either the grade or the % is enough: a % alone gives its grade; a grade alone gives its % range."""
    v = ss.get("bundle_version", 0)
    pub, src = r.setdefault("published", {}), r.setdefault("source", {})
    if f"sp_grade_{v}" not in ss:                 # boxes not shown yet: keep the saved S&P inputs
        return
    rating, grade, p = ss.get(f"sp_rating_{v}"), ss.get(f"sp_grade_{v}"), ss.get(f"sp_pct_{v}")
    pub["issuer_rating"] = "n.a." if rating in (None, SP_NOT_RATED) else rating
    grade = None if grade in (None, SP_NO_GRADE) else grade
    if p is not None and grade is not None and sp_grade(float(p))[0] != grade:
        p = None                       # the saved % belongs to an older grade: the grade picked now wins
    if p is not None and grade is None:
        grade = sp_grade(float(p))[0]
        pub["filled_in"] = f"grade '{grade}' worked out from the {p:.0f}% you entered"
    elif grade is not None and p is None:
        pub["filled_in"] = f"S&P's '{grade}' grade covers {grade_range(grade)} recovery"
    else:
        pub.pop("filled_in", None)
    pub["unsecured_recovery_grade"] = grade or "n.a."
    pub["unsecured_recovery_pct"] = p
    if ss.get(f"sp_date_{v}"):
        src["date"] = ss[f"sp_date_{v}"]


def show_sp_inputs(company: str, r: dict) -> None:
    """The S&P boxes, each with a line saying what it does."""
    v = ss.bundle_version
    pub, src = r.get("published", {}), r.get("source", {})
    site, search = sp_links(company)
    st.markdown("**What S&P says** (optional: type it from S&P's site or report)")
    note("S&P's reports are behind a paywall, so the app cannot fetch them. Ratings are free to see after "
         "signing up on S&P's site. S&P usually gives recovery grades only to companies rated BB+ or lower, so "
         "an investment-grade company often has none.", small=True)
    st.markdown(f"[Open S&P Global Ratings]({site}) (search the company name there) · "
                f"[Find {md(company)}'s S&P page with a web search]({search})")
    # Each box starts from the saved S&P inputs once; after that the box keeps what you typed.
    grade, saved, rating = (pub.get("unsecured_recovery_grade"), pub.get("unsecured_recovery_pct"),
                            pub.get("issuer_rating"))
    date = src.get("date", "")
    ss.setdefault(f"sp_grade_{v}", grade if grade in SP_GRADES else SP_NO_GRADE)
    ss.setdefault(f"sp_pct_{v}", None if saved is None or grade not in SP_GRADES else int(saved))
    ss.setdefault(f"sp_rating_{v}", rating if rating in SP_RATINGS else SP_NOT_RATED)
    ss.setdefault(f"sp_date_{v}", "" if date == "not entered" else date)
    c1, c2, c3 = st.columns([1.1, 1.3, 1])
    c1.selectbox("S&P issuer rating", SP_RATINGS, key=f"sp_rating_{v}")
    c1.caption("The company's overall S&P rating: picks the market spread and default rates used elsewhere.")
    c2.selectbox("S&P recovery rating on our bond", SP_GRADES, key=f"sp_grade_{v}",
                 format_func=lambda g: g if g == SP_NO_GRADE else f"'{g}' ({grade_range(g)} back)")
    c2.caption("From '1+' (all of it back) to '6' (0-10% back). Moves our bond's rating up or down from the "
               "issuer's (e.g. '2' = one notch up).")
    c3.text_input("Date of the S&P report (optional)", key=f"sp_date_{v}", placeholder="e.g. 2026-03-15")
    c3.caption("Shows how old the numbers are.")


def debt_inputs(base: dict, draw: str = "") -> tuple:
    """(capital structure, recovery inputs) with what was typed applied. draw="debt" draws the 10-Q debt boxes,
    draw="recovery" the S&P recovery assumptions; anything else only reads them."""
    c = copy.deepcopy(base["capital_structure"])
    r = copy.deepcopy(base["recovery"])
    apply_sp_lookup(r)
    quiet = _Quiet()
    ui = st if draw == "debt" else quiet
    ui.caption("From the latest 10-Q debt table. Amounts in $ millions, rates in %. Changes here re-run every "
               "result.")
    col1, col2 = ui.columns(2)
    as_of = col1.date_input("Balance sheet date", value=as_date(c.get("as_of")) or dt.date.today(),
                            key=f"asof_{ss.bundle_version}")
    cash = col2.number_input("Cash ($mm)", value=float(to_mm(c.get("cash")) or 0), key=f"cash_{ss.bundle_version}")
    c["as_of"], c["cash"] = as_of.isoformat(), from_mm(cash)

    ui.subheader("Debt instruments")
    yn = {True: "Yes", False: "No", None: "Unknown"}
    df = pd.DataFrame([{
        "id": i.get("id"), "name": i.get("name"), "principal_mm": to_mm(i.get("principal")),
        "commitment_mm": to_mm(i.get("commitment")), "maturity_date": as_date(i.get("maturity_date")),
        "rate_pct": to_pct(i.get("rate")), "rate_type": i.get("rate_type", "fixed"),
        "sofr_margin_pct": to_pct(i.get("sofr_margin")), "secured": yn[i.get("secured")],
        "basket": i.get("basket"), "is_revolver": i.get("is_revolver", False),
        "is_latest_secured_borrowing": i.get("is_latest_secured_borrowing", False),
        "issue_date": as_date(i.get("issue_date")),
        "note": i.get("note", ""), **src_cols(i.get("source"))} for i in c.get("instruments", [])],
        columns=["id", "name", "principal_mm", "commitment_mm", "maturity_date", "issue_date", "rate_pct",
                 "rate_type",
                 "sofr_margin_pct", "secured", "basket", "is_revolver",
                 "is_latest_secured_borrowing", "note", "source_doc", "page", "section", "quote"])
    doc_keys = list(base["terms"].get("documents", {})) + ["10q"]
    rows = editor(df, "debt", {
        "id": st.column_config.TextColumn("Id"),
        "name": st.column_config.TextColumn("Instrument", required=True, width="medium"),
        "principal_mm": st.column_config.NumberColumn("Outstanding $mm", required=True),
        "commitment_mm": st.column_config.NumberColumn("Commitment $mm (revolver)"),
        "maturity_date": st.column_config.DateColumn("Matures"),
        "issue_date": st.column_config.DateColumn("Issued", help="When the bond was issued: the refinancing "
                                                  "rate uses its spread over Treasuries on that day."),
        "rate_pct": st.column_config.NumberColumn("Rate %", format="%.3f"),
        "rate_type": st.column_config.SelectboxColumn("Fixed / floating", options=["fixed", "floating"]),
        "sofr_margin_pct": st.column_config.NumberColumn("SOFR margin %", format="%.3f"),
        "secured": st.column_config.SelectboxColumn("Secured", options=["Yes", "No", "Unknown"]),
        "basket": st.column_config.SelectboxColumn("Uses basket", options=["credit_facilities"]),
        "is_revolver": st.column_config.CheckboxColumn("Revolver"),
        "is_latest_secured_borrowing": st.column_config.CheckboxColumn("Latest secured borrowing"),
        "note": st.column_config.TextColumn("Note"),
        **source_config(sorted(set(doc_keys)))} if ui is st else {}, ui)
    old = {i.get("id"): i for i in c.get("instruments", [])}
    back = {"Yes": True, "No": False, "Unknown": None}
    c["instruments"] = []
    for row in rows:
        if not row.get("name"):
            continue
        iid = row.get("id") or slug(row["name"])
        c["instruments"].append({
            **old.get(iid, {}),                       # keeps fields not shown here (e.g. springing terms)
            "id": iid, "name": row["name"], "principal": from_mm(row.get("principal_mm")) or 0,
            "commitment": from_mm(row.get("commitment_mm")) or 0, "maturity_date": iso(row.get("maturity_date")),
            "issue_date": iso(row.get("issue_date")),
            "rate": from_pct(row.get("rate_pct")), "rate_type": row.get("rate_type") or "fixed",
            "sofr_margin": from_pct(row.get("sofr_margin_pct")), "secured": back.get(row.get("secured")),
            "basket": row.get("basket"), "is_revolver": bool(row.get("is_revolver")),
            "is_latest_secured_borrowing": bool(row.get("is_latest_secured_borrowing")),
            "note": row.get("note") or "", "source": src_from(row, "10q")})

    ui = st if draw == "recovery" else quiet
    est = None
    if not rec_est.has_sp_assumptions(r):          # no S&P report: start from the app's own estimate (S&P method)
        try:
            company = (base.get("terms") or {}).get("company") or r.get("company") or ""
            found = dh.lookup_sic(company, online=False) or dh.lookup_sic(company)
            est = rec_est.estimate(capital_structure_from_dict(c), models[0] if models else None,
                                   dh.industry_of_sic(found["sic"]) if found else None)
            r["assumptions"].update(est.assumptions)
            r["source"] = {"document": "Estimated by Credit Wizard from your model and the 10-Q (S&P's method)",
                           "url": "", "criteria": "Recovery Rating Criteria For Corporate Issuers, "
                                                  "Mar. 31, 2026 (approach)", "date": "today"}
        except Exception:                          # noqa: BLE001  (a debt table still being filled in)
            est = None
    refreshed = None
    if est is None:                                # an S&P report more than a year older than the debt table
        try:
            refreshed = rec_est.refresh_old_report(r, capital_structure_from_dict(c), models[0] if models else None)
        except Exception:                          # noqa: BLE001  (a debt table still being filled in)
            refreshed = None
    a = r["assumptions"]
    v = ss.bundle_version
    if refreshed is not None:
        ui.info(md(f"**S&P's report is from {r['source'].get('date', '')}, more than a year before the 10-Q**, so the "
                   "app redid EBITDA at default and priority claims for today's debt, the way S&P's criteria do. "
                   "S&P's multiple, asset value and other figures are kept. Enter S&P's latest report when you have "
                   "it."))
        ui.markdown(md("\n".join(f"- **{lab}:** {refreshed.how[k]}" for k, lab in (
            ("ebitda_at_emergence", "EBITDA at default"), ("priority_claims", "Priority claims")))))
        ui.caption(md("EBITDA at default = " + " + ".join(f"{n} {money(x)}" for n, x in refreshed.parts)
                      + f" = **{money(sum(x for _, x in refreshed.parts))}**."))
    if est is not None:
        ui.info(md("**No S&P recovery report entered, so the app worked out each starting number itself**, the way "
                   "S&P's recovery criteria do. Change any box below; S&P's own numbers are better when you have "
                   "its report."))
    c1, c2, c3 = ui.columns(3)
    a["ebitda_at_emergence"] = from_mm(c1.number_input("EBITDA at default ($mm)", value=float(to_mm(a.get("ebitda_at_emergence")) or 0), key=f"r1_{v}"))
    a["ebitda_multiple"] = c2.number_input("EBITDA multiple (x)", value=float(a.get("ebitda_multiple") or 5.0), step=0.25, key=f"r2_{v}")
    a["discrete_asset_value"] = from_mm(c3.number_input("Discrete asset value ($mm, after realization)", value=float(to_mm(a.get("discrete_asset_value")) or 0), key=f"r3_{v}"))
    a["admin_cost_pct"] = from_pct(c1.number_input("Admin costs (%)", value=float(to_pct(a.get("admin_cost_pct")) or 5), key=f"r4_{v}"))
    a["priority_claims"] = from_mm(c2.number_input("Priority claims ($mm)", value=float(to_mm(a.get("priority_claims")) or 0), key=f"r5_{v}"))
    a["revolver_draw_at_default"] = from_pct(c3.number_input("Revolver drawn at default (%)", value=float(to_pct(a.get("revolver_draw_at_default")) or 85), key=f"r6_{v}"))
    if est is not None:
        ui.markdown("**How each starting number was worked out**")
        ui.markdown(md("\n".join(f"- **{lab}:** {est.how[k]}" for k, lab in (
            ("ebitda_at_emergence", "EBITDA at default"), ("ebitda_multiple", "EBITDA multiple"),
            ("discrete_asset_value", "Discrete asset value"), ("admin_cost_pct", "Admin costs"),
            ("priority_claims", "Priority claims"), ("revolver_draw_at_default", "Revolver drawn at default")))))
        ui.caption(md("EBITDA at default = " + " + ".join(f"{n} {money(x)}" for n, x in est.parts)
                      + f" = **{money(sum(x for _, x in est.parts))}**."))
    src = r.get("source", {})
    crit = src.get("criteria", "")
    newer = ("" if "2026" in crit or not crit else
             " The grades, notches and unsecured cap shown follow the criteria S&P has used since March 31, 2026.")
    ui.caption(md(f"Source: {src.get('document', '')} ({src.get('date', '')}); criteria: {crit}.{newer} "
                  f"{src.get('url', '')}"))
    return c, r




def card(label: str, value: str, sub: str = "", kind: str = "plain", explain: str = "") -> str:
    """One number card. `explain` shows on hovering the ⓘ next to the label."""
    EXPORT["cards"].append(R(label, [C(value), C(sub)]))
    lab = esc(label) + (tip("<span class='arw'>ⓘ</span>", explain) if explain else "")
    return (f"<div class='card {kind}'><div class='cl'>{lab}</div><div class='cv'>{esc(value)}</div>"
            f"<div class='cs'>{esc(sub)}</div></div>")


def cards(*items: str) -> None:
    flush_cards()
    st.markdown(f"<div class='cards'>{''.join(items)}</div>", unsafe_allow_html=True)


SECTION_NO = [0]        # a key for each section's title bar


def section(title: str, explanations: list, estimate: bool = False, intro: str = "") -> None:
    """Section heading with a 'Sources' box in its top-right corner (only when there are sources)."""
    seen, srcs = set(), []
    for e in explanations:
        for s in (getattr(e, "sources", None) or []):
            t = s.to_text()
            if t not in seen:
                seen.add(t)
                srcs.append(s)
    flush_cards()
    EXPORT["title"] = title
    SECTION_NO[0] += 1
    with st.container(key=f"sechead_{SECTION_NO[0]}"):
        left, right = st.columns([6, 1], vertical_alignment="center")
        left.subheader(title + ("  :orange-badge[ESTIMATE]" if estimate else ""))
        if srcs:
            with right.popover("Sources", help="Document, PDF page, section and quote"):
                for s in srcs:
                    page = f", p.{s.page}" if s.page else ""
                    st.markdown(md(f"**{s.document}{page}** · {s.section}"))
                    st.caption(md(f"“{s.quote}”"))
    if intro:
        note(intro)


def sub(a, b):
    return None if a is None or b is None else a - b


# ------------------------------------------------------ rate change controls

def shock_values(key: str) -> tuple:
    return float(ss.get(f"{key}_bp") or 0), ss.get(f"{key}_mode", FLOATING)


def model_sofr(models):
    """(SOFR as a fraction, the year) from the first model's first projected year, if it has a SOFR row."""
    try:
        m = models[0]
        p0 = m.projected[0].key
        v = m.value("sofr", p0) if m.lines.get("sofr") else None
        return (v, p0) if v is not None else None
    except Exception:
        return None


def sofr_check() -> str:
    """Today's SOFR from FRED next to the model's, as a hint for the rate change."""
    s = fred_series((fred.SOFR,), dt.date.today().isoformat()).get(fred.SOFR)
    if not s or not s.latest():
        return ""
    day, today = s.latest()
    ms = ss.get("model_sofr")
    head = f"**SOFR today: {today:.2f}%** ({day}, [FRED]({s.url}))"
    if not ms:
        return head + ". Your model has no SOFR row to compare with."
    gap = round(today - ms[0] * 100, 2) * 100
    return (head + f" vs. **{ms[0] * 100:.2f}%** in your model for {ms[1]}. " +
            (f"To see today's rate instead, enter **{gap:+.0f}bp** on floating-rate debt." if abs(gap) >= 5 else
             "About the same."))


def shock_controls(key: str, what: str) -> None:
    """Rate-change inputs placed right under the table they change."""
    a, b, c = st.columns([1.3, 2.2, 4])
    a.number_input("Rate change (bp)", value=0, step=25, key=f"{key}_bp",
                   help=f"Changes the {what} table just above. Positive = rates go up. 0 = no change.")
    b.radio("Apply it to", [FLOATING, ALL_DEBT], format_func=MODE_SHORT.get, key=f"{key}_mode", horizontal=True)
    hint = sofr_check()
    if hint:
        c.caption(hint)


def shocked(p, bp: float, mode: str) -> tuple:
    """Period inputs with extra interest from a rate change."""
    if not bp:
        return p, 0.0
    debt = (p.floating_debt if mode == FLOATING else p.total_debt) or 0.0
    extra = debt * bp / 10000.0
    return replace(p, interest=None if p.interest is None else p.interest + extra), extra


def shock_caption(bp: float, mode: str) -> None:
    if bp:
        note(f"Showing results after a {bp:+.0f}bp rate change on {MODE_SHORT[mode].lower()} "
             "(full-year effect; EBITDA and capex unchanged).", small=True)


def with_before(text: str, before: str, bp: float) -> str:
    return text + (f" · before the rate change: {before}" if bp else "")


# --------------------------------------------- hover breakdowns of each number

def why_basis(s, k, choice) -> str:
    b = s.bases.get(k, CREDIT)
    return "" if b == choice else f" ({SHORT[choice]} does not exist for {k}, so {SHORT[b]} is used.)"


def fx_fccr(p, b) -> str:
    e = p.ebitda.get(b)
    return (f"{SHORT[b]} {money(e)} − capex {money(p.capex)} = {money(sub(e, p.capex))}, "
            f"÷ interest expense {money(p.interest)}")


def fx_ratio(fam, p, b, cash_cap=None) -> str:
    e = p.ebitda.get(b)
    if fam == "coverage":
        return f"{SHORT[b]} {money(e)} ÷ interest expense {money(p.interest)}"
    debt = p.secured_debt if fam == "secured_leverage" else p.total_debt
    name = "Secured debt" if fam == "secured_leverage" else "Total debt"
    if fam == "gross_leverage":
        return f"{name} {money(debt)} ÷ {SHORT[b]} {money(e)} (no cash taken off)"
    cash = calc.netted_cash(p, cash_cap)
    capped = f", capped at {money(cash_cap)}" if cash_cap is not None and (p.cash or 0) > cash_cap else ""
    return (f"({name} {money(debt)} − cash {money(cash)}{capped} = {money(sub(debt, cash))}) ÷ {SHORT[b]} "
            f"{money(e)}")


def fx_cushion(fam, p, b, limit, cash_cap=None) -> str:
    e = p.ebitda.get(b)
    if e is None:
        return ""
    if fam == "coverage":
        floor = None if p.interest is None else limit * p.interest
        how = f"{limit:.2f}x × interest {money(p.interest)}"
    else:
        debt = p.secured_debt if fam == "secured_leverage" else p.total_debt
        net = debt if fam == "gross_leverage" else sub(debt, calc.netted_cash(p, cash_cap))
        floor = None if net is None else net / limit
        how = f"net debt {money(net)} ÷ {limit:.2f}x"
    if floor is None:
        return ""
    if floor <= 0:
        return f"Net debt is below zero, so a fall in {SHORT[b]} alone cannot break this test."
    return f"{SHORT[b]} is {money(e)}. The test breaks if it falls to {money(floor)} ({how})."


# ------------------------------------------------------- scenario sections

def show_fccr(s, terms, p, choice) -> None:
    ks = s.periods
    bond_cov = calc.bond_coverage_covenant(terms)
    limit = f"{bond_cov.limit:.2f}x" if bond_cov else "its limit"
    section("FCCR (fixed charge coverage)", [s.fccr[k]["indenture"].explanation for k in ks],
            intro=f"How many times earnings cover the interest bill. Your FCCR takes capex out first. "
                  f"The indenture's version is the bond's ratio debt test: below {limit} {terms.company} cannot "
                  "borrow more under it, but it is not a default.")
    if cm.vehicle_debt(s):
        note(cm.vehicle_debt(s), small=True)
    key = f"{p}_fccr"
    bp, mode = shock_values(key)
    credit_cells, ind_cells, extra_cells = [], [], []
    for k in ks:
        b = s.bases[k]
        q, extra = shocked(s.pdata[k], bp, mode)
        c_new = calc.credit_fccr(q, s.kind, basis=b) if bp else s.fccr[k]["credit"]
        i_new = calc.indenture_fccr(q, terms, b) if bp else s.fccr[k]["indenture"]
        credit_cells.append(C(c_new.display, c_new.color, with_before(fx_fccr(q, b), s.fccr[k]["credit"].display, bp)
                              + why_basis(s, k, choice)))
        ind_cells.append(C(i_new.display, i_new.color,
                           with_before(f"{SHORT[b]} {money(q.ebitda.get(b))} ÷ fixed charges (interest) "
                                       f"{money(q.interest)}", s.fccr[k]["indenture"].display, bp)
                           + why_basis(s, k, choice)))
        extra_cells.append(C(money(extra, 1), "", f"Debt affected {money(extra * 10000 / bp if bp else 0)} × {bp:+.0f}bp"))
    rows = []
    if bp:
        rows.append(R("Extra interest from the rate change", extra_cells, cls="dim"))
    rows += [
        R("Your FCCR", credit_cells, f"(EBITDA − capex) ÷ interest expense · using {SHORT[choice]}",
          f"({SHORT[choice]} − capex) ÷ interest expense. Capex is taken out because it is cash the business "
          "must spend to keep running, so it is not available to pay interest."),
        R("Indenture FCCR", ind_cells, f"EBITDA ÷ fixed charges · using {SHORT[choice]}",
          f"{SHORT[choice]} ÷ fixed charges (interest expense). This is the bond's own test for borrowing more."),
    ]
    table(ks, rows)
    comment(cm.fccr(s, result, terms, bond_cov))
    shock_caption(bp, mode)
    shock_controls(key, "FCCR")


def rule_text(c) -> str:
    op = "at or above" if c.direction == "min" else ("below" if c.strict else "at or below")
    if c.kind == "maintenance":
        when = (f"Checked {c.frequency}" if c.frequency else "Checked regularly") + \
               ". Failing it is a default under those loans."
    elif c.kind == "incurrence":
        when = "Only checked when the company wants to borrow more. Failing it blocks new debt; it is not a default."
    elif c.kind == "springing":
        when = "Only checked when the revolver is drawn above a set level."
    else:
        when = ""
    return f"Must stay {op} {c.limit:.2f}x. {when}"


def show_if_broken(c, terms) -> None:
    """'If broken': what failing this test stops the company doing, each line with its page (quote on hover)."""
    items, sourced = breach.if_broken(c, terms)
    if not items:
        return
    lines = []
    for text, src in items:
        cite = (" " + tip(f"<span class='src'>({esc(src.document)}, p.{src.page}, {esc(src.section)})</span>",
                          f"“{src.quote}”") if src else "")
        lines.append(f"<li>{esc(text)}{cite}</li>")
    tag = "" if sourced else " <i>(general rule: check the agreement)</i>"
    st.markdown(f"<div class='note small'><b>If broken:</b>{tag}<ul style='margin:2px 0 6px 0'>"
                f"{''.join(lines)}</ul></div>", unsafe_allow_html=True)


def show_covenant_tests(s, terms, p, choice) -> None:
    ks = s.periods
    tests0 = s.covenant_tests[ks[0]] if ks else []
    exps = [m.explanation for k in ks for t in s.covenant_tests[k] for m in t.results.values()]
    section("Covenant tests", exps)
    if not tests0:
        note("No covenant tests were entered.")
        return
    if cm.vehicle_debt(s):
        note(cm.vehicle_debt(s), small=True)
    for i, t in enumerate(tests0):
        c, fam = t.covenant, t.family
        key = f"{p}_cov_{fam}"
        bp, mode = shock_values(key) if fam == "coverage" else (0.0, FLOATING)
        st.markdown(f"<div class='covh'><b>{esc(c.name)}</b> · {esc(terms.from_documents(c))}"
                    f"<span class='fx'>{esc(FORMULA[fam].format(e='EBITDA'))}</span></div>",
                    unsafe_allow_html=True)
        note(rule_text(c) + (" " + t.side_note if t.side_note else ""), small=True)
        show_if_broken(c, terms)
        EXPORT["title"] = f"Covenant test: {c.name} ({terms.from_documents(c)})"
        ratio_cells, cush_cells = [], []
        for k in ks:
            b = s.bases[k]
            old = s.covenant_tests[k][i]
            q, _ = shocked(s.pdata[k], bp, mode)
            new = next((x for x in calc.covenant_tests(q, terms, [b]) if x.family == fam), None) if bp else old
            m, m_old = new.results.get(b), old.results.get(b)
            if m is None:
                ratio_cells.append(C("n.a.", flags.NA))
                cush_cells.append(C("n.a.", flags.NA))
                continue
            ratio_cells.append(C(m.display, m.color, with_before(fx_ratio(fam, q, b, c.cash_cap), m_old.display, bp)
                                 + why_basis(s, k, choice)))
            cu = new.cushions.get(b)
            cush_cells.append(C(cu.display, cu.color, fx_cushion(fam, q, b, c.limit, c.cash_cap)))
        rows = [R(c.name, ratio_cells, f"using {SHORT[choice]}", FORMULA[fam].format(e=SHORT[choice])),
                R("EBITDA cushion", cush_cells, "How far EBITDA can fall before the test fails",
                  "1 − limit × interest expense ÷ EBITDA" if fam == "coverage" else
                  "1 − ratio ÷ limit. Debt, cash and interest are held where they are; only EBITDA falls.")]
        table(ks, rows)
        comment(cm.covenant_test(s, result, i))
        if fam == "coverage":
            shock_caption(bp, mode)
            shock_controls(key, "interest coverage")


def show_permissions(s, terms, p, choice, home: str = "") -> None:
    """The permission tests; home ('liens' or 'rp') keeps only that category's."""
    ks = s.periods
    by_name = {c.name: c for c in terms.covenants}
    mine = lambda c: c is not None and (not home or K._covenant_home(c) == home)
    perms0 = [m for m in (s.permissions[ks[0]] if ks else []) if m.display != "Not in force"
              and mine(by_name.get(m.label))]
    if not perms0:
        return
    what = {"liens": ": secured debt", "rp": ": payouts"}.get(home, " (permissions)")
    section(f"What the bond lets {terms.company} do{what}",
            [m.explanation for m in perms0],
            intro=f"These tests can never cause a default. They decide whether {terms.company} is allowed to do "
                  "things that can hurt bondholders, such as adding secured debt that gets repaid before us, or "
                  "paying cash out to shareholders. 'Allowed' is the riskier result for us; 'Not allowed' means "
                  "the bond is holding the company back.")
    rows = []
    for m in perms0:
        c = by_name.get(m.label)
        if c is None:
            continue
        op = "below" if c.strict else "at or below"
        cells = []
        for k in ks:
            mk = next((x for x in s.permissions[k] if x.label == m.label), None)
            if mk is None or mk.value is None:
                cells.append(C("n.a.", flags.NA))
                continue
            ok = mk.color == flags.AVAILABLE
            cells.append(C(times(mk.value), mk.color,
                           fx_ratio(c.family, s.pdata[k], s.bases[k], c.cash_cap) + f"; allowed while {op} {c.limit:.2f}x"
                           + why_basis(s, k, choice), under="Allowed" if ok else "Not allowed"))
        rows.append(R(m.label, cells, cm.permission_note(c), FORMULA[c.family].format(e=SHORT[choice])))
    table(ks, rows, formulas=True)
    comment(cm.permissions(s, terms))
    for c in [c for c in terms.covenants if not c.active and mine(c)]:
        note(f"Not in force yet: {c.name[0].lower() + c.name[1:]} ({terms.from_documents(c)}). {c.inactive_reason}",
             small=True)


def capacity_hovers(q, b, terms, cap_, rate) -> dict:
    """Plain-English working for each debt capacity row, for one year."""
    e = q.ebitda.get(b)
    out = {}
    cov = calc.bond_coverage_covenant(terms)
    if e is None or q.interest is None or cov is None or not rate:
        return out
    allowed = e / cov.limit
    room = max(0.0, allowed - q.interest)
    out["ratio"] = (f"{SHORT[b]} {money(e)} ÷ {cov.limit:.2f}x = {money(allowed)} of interest the bond allows. "
                    f"Less today's interest {money(q.interest)} = {money(room)} of spare interest. At "
                    f"{pct(rate, 2)} a year, that pays for {money(room / rate)} of new debt.")
    cf, gen, gl = terms.baskets.get("credit_facilities"), terms.baskets.get("general_debt"), \
        terms.baskets.get("general_liens")
    if cf:
        used = calc.credit_facilities_used(cap_)
        out["cf"] = (f"Basket = {cf.formula_text} = {money(cf.size(e))}. Already used by the bank loans "
                     f"(revolver at full commitment + term loans): {money(used)}. Left: {money(max(0, cf.size(e) - used))}.")
    if gen:
        used = terms.basket_usage.get("general_debt", {}).get("used", 0) or 0
        out["gen"] = (f"Basket = {gen.formula_text} = {money(gen.size(e))}. Used: {money(used)}. "
                      f"Left: {money(max(0, gen.size(e) - used))}.")
    liens = next((c for c in terms.covenants if c.family == "secured_leverage" and c.is_our_bond), None)
    net_sec = (q.secured_debt or 0) - (q.cash or 0)
    if liens:
        basket_room = (max(0, cf.size(e) - calc.credit_facilities_used(cap_)) if cf else 0) + (gl.size(e) if gl else 0)
        ratio_room = max(0.0, liens.limit * e - net_sec)
        out["sec"] = (f"Two ways to add secured debt: basket room {money(basket_room)} (bank-loan basket left + "
                      f"general lien basket), or the liens test: {liens.limit:.2f}x × {money(e)} − net secured debt "
                      f"{money(net_sec)} = {money(ratio_room)}. The larger counts, capped at the total.")
    bank = next((c for c in terms.covenants if c.family == "secured_leverage" and c.kind == "maintenance"
                 and c.active), None)
    if bank:
        out["bank"] = (f"{bank.limit:.2f}x × {money(e)} = {money(bank.limit * e)} of net secured debt allowed by the "
                       f"banks, less {money(net_sec)} today = {money(max(0, bank.limit * e - net_sec))}.")
    return out


def show_capacity(s, terms, p, result, choice) -> None:
    ks = s.periods
    key = f"{p}_cap"
    bp, mode = shock_values(key)
    section("New debt capacity", [s.capacity[k].explanation for k in ks], estimate=True,
            intro=f"How much more debt {terms.company} could borrow under the bond's rules: (1) ratio debt, which "
                  "the FCCR test allows, plus what is left of (2) the bank-loan basket and (3) the general debt "
                  "basket. The more it can borrow, the "
                  "more lenders can end up ahead of us or beside us.")
    caps, hov = {}, {}
    for k in ks:
        q, _ = shocked(s.pdata[k], bp, mode)
        caps[k] = calc.debt_capacity(q, terms, cap, s.bases[k], result.capacity_rate,
                                     result.capacity_rate_text) if bp else s.capacity[k]
        hov[k] = capacity_hovers(q, s.bases[k], terms, cap, result.capacity_rate)
    bond_cov = calc.bond_coverage_covenant(terms)
    lim = f"{bond_cov.limit:.2f}x" if bond_cov else "the limit"

    def cells(attr, hk=None):
        out = []
        for k in ks:
            v, before = getattr(caps[k], attr), getattr(s.capacity[k], attr)
            out.append(C(money(v), "", with_before(hov[k].get(hk, "") if hk else "", money(before), bp)))
        return out

    total_cells = [C(caps[k].display, "", with_before(
        f"{money(caps[k].ratio_debt)} + {money(caps[k].credit_facilities_left)} + "
        f"{money(caps[k].general_basket_left)}", s.capacity[k].display, bp)) for k in ks]
    rows = [
        R("(1) Ratio debt (FCCR test)", cells("ratio_debt", "ratio"),
          "Spare interest the FCCR test allows ÷ rate on new debt",
          f"The bond lets {terms.company} borrow as long as EBITDA ÷ interest stays at or above {lim}. So the most "
          f"interest it can carry is EBITDA ÷ {lim}. Take away the interest it already pays and you get the spare "
          f"interest. Dividing that by the rate on new debt ({pct(result.capacity_rate, 2)}) turns it into dollars "
          f"of debt. {result.capacity_rate_text}"),
        R("(2) Bank-loan basket left", cells("credit_facilities_left", "cf"),
          "Credit facilities basket minus what the bank loans already use",
          "A fixed allowance for bank loans that does not depend on the ratio. The revolver counts at its full "
          "commitment even if undrawn."),
        R("(3) General debt basket left", cells("general_basket_left", "gen"), "General basket minus what is used",
          "A catch-all allowance for any kind of debt, on top of the ratio and the bank-loan basket."),
        R("Total new debt capacity", total_cells, "(1) + (2) + (3)",
          "All three allowances added up. It is an upper bound: basket debt would also add interest and shrink "
          "the ratio room.", cls="total"),
        R("of which can be secured (liens test)", cells("secured", "sec"), "Part that could rank ahead of us",
          "Secured debt is repaid before us in a default. The bond limits it with the liens test and the lien "
          "baskets.", cls="indent"),
        R("secured room the banks allow", cells("bank_secured_room", "bank"),
          "The bank secured leverage test usually binds first",
          "The bank loans cap secured net leverage too. Their limit is tighter, so in practice it decides how much "
          "secured debt can really be added.", cls="indent"),
    ]
    table(ks, rows)
    capacity_explainer(s, terms, ks, caps, bp, mode, result, lim)
    reading = cm.capacity_reading(s, terms)
    if reading:
        st.markdown(f"<div class='note' style='margin:4px 0 6px 0'><b>What this means for {esc(terms.company)}:</b> "
                    f"{esc(' '.join(reading))}</div>", unsafe_allow_html=True)
    comment(cm.capacity(s, terms))
    shock_caption(bp, mode)
    shock_controls(key, "new debt capacity")


MATURITY_TITLE = "Debt maturities and revolver"


def show_maturities(cap_) -> None:
    """Bars by year of the debt coming due, by kind, with the revolver's full commitment in the year it matures
    (the same view as Bloomberg's DDIS screen). Drawn once (it does not depend on the scenario); it also goes in
    the downloads and on its own slide."""
    if HIDDEN["on"]:
        return
    prof = maturities.profile(cap_)
    if prof is None:
        return
    years = [str(y) for y in prof.years]
    key = dict(zip(years, prof.years))
    st.markdown(f"#### {MATURITY_TITLE}")
    note("When each piece of debt comes due, from the debt table (the same view as Bloomberg's DDIS screen), every "
         "loan, bond, finance lease and other debt included. The revolver shows its full commitment in the year it "
         "matures: the drawn part is debt, the undrawn part is money the company can still borrow until then. "
         "Hover over a bar for what it is.", small=True)
    order = {k: n for n, k in enumerate(prof.kinds)}
    df = pd.DataFrame([{"Year": y, "Kind": k, "Amount": v / 1000.0, "Order": order[k],
                        "What": "; ".join(prof.items.get(key[y], []))}
                       for k in prof.kinds for y, v in zip(years, prof.amounts[k]) if v])
    x = alt.X("Year:N", scale=alt.Scale(domain=years), title=None, axis=alt.Axis(labelAngle=0))
    bars = alt.Chart(df).mark_bar(size=34, stroke=DK_BG if is_dark() else "white", strokeWidth=1).encode(
        x=x, y=alt.Y("sum(Amount):Q", title="$mm", axis=alt.Axis(format=",.0f")),
        color=alt.Color("Kind:N", scale=alt.Scale(domain=prof.kinds,
                                                  range=[maturities.COLOURS[k] for k in prof.kinds]),
                        legend=alt.Legend(orient="top", title=None)),
        order=alt.Order("Order:Q"),
        tooltip=["Year", "Kind", alt.Tooltip("Amount:Q", title="$mm", format=",.0f"), "What"])
    tops = pd.DataFrame([{"Year": y, "Height": sum(prof.amounts[k][j] for k in prof.kinds) / 1000.0,
                          "Label": money(prof.total(key[y]))} for j, y in enumerate(years) if prof.total(key[y])])
    labels = alt.Chart(tops).mark_text(dy=-8, fontSize=11, color=DK_TEXT if is_dark() else "#3D0E21").encode(
        x=x, y="Height:Q", text="Label:N") if len(tops) else None
    cw_chart((bars + labels if labels is not None else bars).properties(height=280), width="stretch")
    for n_ in prof.notes:
        note(n_, small=True)
    if prof.undated:
        note(f"{maturities.NO_DATE} (no maturity date or repayment schedule in the documents): "
             + "; ".join(prof.undated) + ".", small=True)
    # downloads and slides: its own section, under the company-wide sheet
    old = EXPORT["sheet"], EXPORT["title"]
    EXPORT["sheet"], EXPORT["title"] = "Company-wide", MATURITY_TITLE
    record(years, [R(k, [C(money(v) if v else "—") for v in prof.amounts[k]]) for k in prof.kinds] +
           [R("Total debt due", [C(money(prof.total(key[y]))) for y in years], cls="total")], "Maturing in")
    EXPORT["charts"][MATURITY_TITLE] = prof.chart()
    due = {y: prof.total(y) for y in prof.years if y != maturities.NO_DATE}
    peak = max(due, key=due.get)
    names = prof.items[peak]
    listed = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    bullets = [(f"Most debt comes due in {peak}" if due[peak] > 0.5 * sum(due.values()) else
                f"{peak} is the largest single year") + f": {money(due[peak])} ({listed})."]
    ours = prof.amounts[maturities.OUR_BOND]
    if any(ours):
        y = prof.years[next(j for j, v in enumerate(ours) if v)]
        before = sum(v for yy, v in due.items() if yy < y)
        bullets.append(f"Our bond matures in {y}; {money(before)} of debt comes due before it.")
    rv_ = next((i for i in cap_.instruments if i.is_revolver and i.maturity_date), None)
    if rv_:
        bullets.append(f"Revolver: {money(rv_.commitment)} commitment, {money(rv_.principal)} drawn, matures "
                       f"{rv_.maturity_date:%b %Y}.")
    comment(bullets)
    EXPORT["sheet"], EXPORT["title"] = old


def capacity_explainer(s, terms, ks, caps, bp, mode, result, lim) -> None:
    """A drop-down: what each line of the new debt capacity table is, its formula, and one year worked through."""
    if HIDDEN["on"]:
        return
    k = "LTM" if "LTM" in ks else next((x for x in ks if not str(x).endswith("A")), ks[0])
    q, _ = shocked(s.pdata[k], bp, mode)
    e, intr, rate = q.ebitda.get(s.bases[k]), q.interest, result.capacity_rate
    c = caps[k]
    cov = calc.bond_coverage_covenant(terms)
    cf, gen, gl = (terms.baskets.get(x) for x in ("credit_facilities", "general_debt", "general_liens"))
    cf_used = calc.credit_facilities_used(cap)
    gen_used = terms.basket_usage.get("general_debt", {}).get("used", 0) or 0
    liens = next((x for x in terms.covenants if x.family == "secured_leverage" and x.is_our_bond), None)
    bank = next((x for x in terms.covenants if x.family == "secured_leverage" and x.kind == "maintenance"
                 and x.active), None)
    net_sec = (q.secured_debt or 0) - (q.cash or 0)
    ok = e is not None and intr is not None and cov is not None and rate
    co = terms.company
    parts = [
        ("(1) Ratio debt (FCCR test)",
         f"Debt {co} can add while it still passes the bond's coverage test: EBITDA ÷ interest must stay at or "
         f"above {lim}. As long as the test is met, the bond puts no cap on the amount. The room is the extra "
         "interest the company could carry, turned into dollars of debt at today's rate on new debt.",
         f"(EBITDA ÷ {lim} − interest paid today) ÷ rate on new debt",
         f"({money(e)} ÷ {lim} − {money(intr)}) ÷ {pct(rate, 3)} = {money(c.ratio_debt)}" if ok else ""),
        ("(2) Bank-loan basket left",
         "A fixed allowance for bank debt (revolver and term loans) that the company can use even if it fails the "
         "ratio test. The revolver counts at its full commitment, drawn or not, because it can be drawn at any "
         "time.",
         f"Basket size ({cf.formula_text or 'from the indenture'}) − bank debt already counted (revolver commitment "
         "+ term loans)" if cf else "No bank-loan basket was found in the bond.",
         f"{money(cf.size(e))} − {money(cf_used)} = {money(c.credit_facilities_left)}" if cf and e is not None
         else ""),
        ("(3) General debt basket left",
         "A catch-all allowance for any kind of debt, on top of the ratio and the bank-loan basket.",
         f"Basket size ({gen.formula_text or 'from the indenture'}) − amount already used" if gen else
         "No general debt basket was found in the bond.",
         f"{money(gen.size(e))} − {money(gen_used)} = {money(c.general_basket_left)}" if gen and e is not None
         else ""),
        ("Total new debt capacity",
         "All three allowances added up: the most new debt the bond's rules allow. It is an upper bound: debt "
         "taken from the baskets also adds interest, which would shrink the ratio room in (1).",
         "(1) + (2) + (3)",
         f"{money(c.ratio_debt)} + {money(c.credit_facilities_left)} + {money(c.general_basket_left)} = "
         f"{c.display}"),
        ("of which can be secured (liens test)",
         "The part of the new debt that could be secured on the company's assets. Secured lenders are repaid "
         "first in a default, so this is the debt that could rank ahead of us.",
         (f"The smaller of the total and the larger of: (2) + the general liens basket, or {liens.limit:.2f}x × "
          "EBITDA − (secured debt − cash)") if liens else "No liens test was found in the bond.",
         (f"larger of {money(c.credit_facilities_left + (gl.size(e) if gl else 0))} and "
          f"{money(max(0.0, liens.limit * e - net_sec))}, capped at the total = {c.secured_display}")
         if liens and e is not None else ""),
        ("secured room the banks allow",
         "The bank loans have their own test on secured net leverage, checked every quarter. It is tighter than "
         "the bond's, so in practice it limits secured borrowing first.",
         f"{bank.limit:.2f}x × EBITDA − (secured debt − cash)" if bank else "No bank secured leverage test found.",
         f"{bank.limit:.2f}x × {money(e)} − {money(net_sec)} = {money(c.bank_secured_room)}"
         if bank and e is not None and c.bank_secured_room is not None else ""),
    ]
    with st.expander("How each line is worked out"):
        st.caption(f"Each line in plain words, its formula, and {k} worked through. Every year works the same way "
                   "with that year's EBITDA and interest; hover over any number for its own figures.")
        for name, what, formula, example in parts:
            st.markdown(md(f"**{name}**  \n{what}  \nFormula: {formula}" +
                           (f"  \n{k}: {example}" if example else "")))


def show_liquidity(s, terms, p) -> None:
    section("Liquidity vs. maturities", [ly.explanation for ly in s.liquidity],
            intro="Can the company repay the debt coming due each year from cash and its revolver? "
                  "Below 1.00x it would need new borrowing to pay it off. The revolver is assumed to be "
                  "extended when it matures.")
    yrs = [str(ly.year) for ly in s.liquidity]
    by_name = {i.name: i for i in cap.instruments}
    due_tip = lambda ly: "; ".join(f"{n} {money(by_name[n].principal) if n in by_name else ''}" for n in ly.instruments)
    rows = [
        R("Liquidity going into the year",
          [C(money(ly.liquidity), "", f"Cash {money(ly.cash)} + undrawn revolver {money(ly.undrawn_revolver)}")
           for ly in s.liquidity], "Cash + undrawn revolver",
          "Cash at the end of the year before, plus what is still available on the revolver."),
        R("Debt maturing", [C(money(ly.maturing), "", due_tip(ly)) if ly.maturing else "nothing due"
                            for ly in s.liquidity]),
        R("Liquidity ÷ maturities",
          [C(times(ly.coverage), ly.color, f"{money(ly.liquidity)} ÷ {money(ly.maturing)}")
           if ly.coverage is not None else C("nothing due", flags.NA) for ly in s.liquidity],
          "(Cash + undrawn revolver) ÷ debt maturing that year",
          "(Cash + undrawn revolver) ÷ debt maturing that year. Below 1.00x the company must refinance."),
        R("What matures", [C(", ".join(ly.instruments) if ly.maturing else "—") for ly in s.liquidity],
          cls="dim wrap"),
    ]
    table(yrs, rows)
    comment(cm.liquidity(s, terms))
    show_maturities(cap)


def show_payout(s, terms) -> None:
    rp = next((c for c in terms.covenants if c.kind == "permission" and c.family == "total_leverage"), None)
    section("Free cash flow", [s.payout_note] + ([rp] if rp else []),
            intro="The cash left each year after running the business, capex and interest, and where it goes: to "
                  "shareholders, or to paying down debt. Money paid to shareholders is money that is no longer "
                  "there to pay us. Years ending in A are actuals.")
    rows = s.payout_rows
    if not rows:
        note("No years with cash flow data in the model.")
        return
    ks = [y.period for y in rows]
    past = lambda y: y.period.endswith("A")
    lim = f"{rp.limit:.2f}x" if rp else "the limit"
    gen_rp = terms.baskets.get("general_rp")
    bb_src = lambda y: ("Past years: the model's equity roll-forward (share repurchases retired)." if past(y)
                        else "From the model's cash flow statement.")
    dv_src = lambda y: (f"No dividend is paid ({terms.company} pays no dividend per the 10-Q)."
                        if y.dividends == 0 and past(y) else "From the model's cash flow statement.")
    debt_hover = lambda y: ("Past years: the change in total debt on the balance sheet. Negative means it "
                            "borrowed more." if past(y) else
                            "Term debt and revolver repaid, net of new borrowing (the model's financing section).")
    table(ks, [
        R("Free cash flow", [C(money(y.free_cash_flow), flags.RED if (y.free_cash_flow or 0) < 0 else "",
                               "The model's Output tab, 'Free Cash Flow'.") for y in rows], cls="total",
          hover="Cash left after running the business, capex, interest and taxes, before repaying debt or paying "
                "shareholders (the model's Output tab)."),
        R("Share buybacks", [C(money(y.buybacks), "", bb_src(y)) for y in rows]),
        R("Dividends", [C(money(y.dividends), "", dv_src(y)) for y in rows]),
        R("Total paid to shareholders", [C(money(y.total), "", f"Buybacks {money(y.buybacks)} + dividends "
                                                              f"{money(y.dividends)}") for y in rows], cls="total"),
        R("Left after payouts", [C(money(y.left_after), flags.RED if (y.left_after or 0) < 0 else flags.GREEN,
                                   f"Free cash flow {money(y.free_cash_flow)} − payouts {money(y.total)}")
                                 for y in rows], "Free cash flow − payouts",
          "Negative means the payouts need cash on hand or new borrowing."),
        R("Debt paid down", [C(money(y.debt_repaid), flags.RED if (y.debt_repaid or 0) < 0 else "",
                            debt_hover(y)) for y in rows],
          "(negative = new borrowing)", "How much debt the company paid down in the year. Paying down debt lowers "
          "leverage and helps bondholders."),
        R("Total net leverage: unlimited payouts allowed?",
          [C(times(y.total_net_leverage), y.rp_status if y.rp_status in PALETTE else flags.NA,
             f"Total net leverage {times(y.total_net_leverage)}; unlimited payouts are allowed while it is at or "
             f"below {lim}.", under="Allowed" if y.rp_status == flags.AVAILABLE else
             ("Not allowed" if y.rp_status == flags.NOT_AVAILABLE else "n.a."))
           for y in rows], f"(Total debt − cash) ÷ EBITDA; unlimited while ≤ {lim}",
          "Below the limit the bond places no cap on dividends and buybacks. Above it, payouts must fit the "
          "baskets" + (f" (general basket {gen_rp.formula_text})" if gen_rp else "") + "."),
    ])
    comment(cm.payout(s, terms))
    note(s.payout_note.inputs["Summary"], small=True)

    proj = [y for y in rows if not past(y)]
    fcf_total = sum(y.free_cash_flow or 0 for y in proj)
    debt_total = sum(y.debt_repaid or 0 for y in proj)
    pay_total = sum(y.total or 0 for y in proj)
    if proj and fcf_total > 0:
        note(f"Over {proj[0].period}–{proj[-1].period}: {money(fcf_total)} of free cash flow; {money(pay_total)} "
             f"({pay_total / fcf_total * 100:.0f}%) goes to shareholders and {money(debt_total)} "
             f"({debt_total / fcf_total * 100:.0f}%) to paying down debt"
             + (f": together {money(pay_total + debt_total - fcf_total)} more than the free cash flow, which comes "
                "from cash on hand or new borrowing." if pay_total + debt_total > fcf_total * 1.005 else "."),
             small=True)


GRAPH_COLOURS = ["#3c6fb4", "#b4503c", "#2e8b57", "#8a5cb8", "#d08a1e", "#555b66", "#1a9aa0", "#c2477e"]


def show_graph(recorded: list) -> None:
    """A 'Show as a graph' switch under a year-by-year table: every line of every scenario, and a list to pick
    which lines to keep. The lines kept also go on that section's slide."""
    by_title = {}
    for t in recorded:
        by_title.setdefault(t["title"], []).append(t)
    for title, tabs in by_title.items():
        cats = tabs[0]["columns"]
        lines = []
        for t in tabs:
            tag = re.sub(r"\s+case$", "", t["sheet"], flags=re.I).lower()
            for name, vals in deck.line_series(t):
                if len(vals) == len(cats):
                    lines.append((f"{name} ({tag})" if len(tabs) > 1 else name, t["sheet"], vals))
        if not lines or len(cats) < 3:
            continue
        k = slug(title)[:60]
        with GRAPH_SLOTS.get(title) or st.container():
            _graph(title, k, cats, lines)


def _graph(title: str, k: str, cats: list, lines: list) -> None:
    if not st.toggle("Show as a graph", key=f"graph_{k}",
                     help="Draws the table's lines for every scenario. Pick the lines to keep below. The "
                          "lines kept also go on this section's slide."):
        return
    names = [n for n, _, _ in lines]
    first = re.sub(r" \([^)]*\)$", "", names[0])
    default = [n for n in names if re.sub(r" \([^)]*\)$", "", n) == first]
    keep = st.multiselect("Lines to show", names, default=default, key=f"graph_lines_{k}",
                          help="Untick a line to remove it from the graph (and from the slide).")
    chosen = [x for x in lines if x[0] in keep]
    if not chosen:
        note("Pick at least one line to draw.", small=True)
        return
    EXPORT["charts"][title] = {"categories": list(cats), "series": [(n, v) for n, _, v in chosen]}
    df = pd.DataFrame([{"Line": n, "Scenario": scn, "Year": c, "Value": v}
                       for n, scn, vals in chosen for c, v in zip(cats, vals) if v is not None])
    x = alt.X("Year:N", sort=list(cats), title=None, axis=alt.Axis(labelAngle=0))
    y = alt.Y("Value:Q", title=None, scale=alt.Scale(zero=False))
    colour = alt.Color("Line:N", scale=alt.Scale(domain=[n for n, _, _ in chosen],
                                                 range=GRAPH_COLOURS[:len(chosen)] or GRAPH_COLOURS),
                       legend=alt.Legend(orient="top", title=None, labelLimit=320))
    base = alt.Chart(df).encode(x=x, y=y, color=colour, tooltip=["Line", "Year", "Value"])
    dash = alt.StrokeDash("Scenario:N", legend=None)
    chart = (base.mark_line(strokeWidth=2).encode(strokeDash=dash) +
             base.mark_point(filled=True, size=55)).properties(height=300, title=_short(title))
    cw_chart(chart, width="stretch")


def _short(title: str) -> str:
    return re.sub(r"\s*\((from |permissions)[^)]*\)\s*$", "", title).strip()


def pick_scenario(key: str, result) -> tuple:
    """A small Base / Downside switch above one table (one option per uploaded model). (index, scenario)."""
    names = [s.name for s in result.scenarios]
    if len(names) < 2:
        return 0, result.scenarios[0]
    _, right = st.columns([3, 2])
    pick = right.radio(f"Scenario for this table ({key})", names, key=f"scn_{key}", horizontal=True,
                       label_visibility="collapsed",
                       help="Each table has its own switch, so tables can show different scenarios side by side.")
    ix = names.index(pick)
    return ix, result.scenarios[ix]


TABLE_TITLES = {"fccr": "FCCR", "covenant tests": "Covenant tests",
                "permissions liens": "What the bond lets the company do: secured debt",
                "permissions rp": "What the bond lets the company do: payouts",
                "capacity": "New debt capacity", "liquidity": "Liquidity vs. maturities",
                "payout": "Free cash flow"}


def show_scenario_tables(terms, choice: str, result, keys: list, after: dict = None) -> None:
    """The tables that depend on the team's models (only those in keys, in that order), each with its own
    scenario switch."""
    tables_ = [("fccr", lambda s, p: show_fccr(s, terms, p, choice)),
               ("covenant tests", lambda s, p: show_covenant_tests(s, terms, p, choice)),
               ("permissions liens", lambda s, p: show_permissions(s, terms, p, choice, "liens")),
               ("permissions rp", lambda s, p: show_permissions(s, terms, p, choice, "rp")),
               ("capacity", lambda s, p: show_capacity(s, terms, p, result, choice)),
               ("liquidity", lambda s, p: show_liquidity(s, terms, p)),
               ("payout", lambda s, p: show_payout(s, terms))]
    tables_ = sorted((x for x in tables_ if x[0] in keys), key=lambda x: keys.index(x[0]))
    for key, draw in tables_:
        ix, s = pick_scenario(key, result)
        EXPORT["sheet"] = s.name
        start = len(EXPORT["tables"])
        run_section(TABLE_TITLES.get(key, key.capitalize()), draw, s, f"s{ix}")
        if len(result.scenarios) > 1:        # the other scenarios, hidden, only for the Excel download
            with st.container(key=f"exp_hidden_{key.replace(' ', '_')}"):
                HIDDEN["on"] = True
                for j, other in enumerate(result.scenarios):
                    if j != ix:
                        EXPORT["sheet"] = other.name
                        try:
                            draw(other, f"s{j}")
                        except ScriptControlException:
                            raise
                        except Exception:   # noqa: BLE001 - shown scenario already reported; Excel just lacks it
                            pass
                HIDDEN["on"] = False
        flush_cards()
        run_section("The graph", show_graph, [t for t in EXPORT["tables"][start:] if t.get("first", "") == "" and
                                              t.get("columns") != ["Value", "Note"]])
        if after and key in after:
            run_section("The debt table", after[key])
    EXPORT["sheet"] = "Company-wide"


# ----------------------------------------------------------- top of screen

def build_alerts(result, terms, cap) -> tuple:
    """Three lists: errors (the app may be wrong), model issues (the team's spreadsheet), and issues that
    affect this app's results (breaches, odd years, assumptions that drive the projections)."""
    errors, model_issues, app_issues = list(model_errors), [], []
    by_text = {}          # the same item in several scenarios is shown once, naming each scenario

    def add(lst, name, text):
        if text not in by_text:
            by_text[text] = []
            lst.append(text)
        if name and name not in by_text[text]:
            by_text[text].append(name)

    for s, (fname, data) in zip(result.scenarios, model_files):
        m = s.model
        for w in s.warnings:
            add(errors if w.startswith(("Optional row", "No '")) else app_issues, s.name, w.replace("WARNING: ", ""))
        out = m.output_rows.get("FCCR", {})
        if BUILT_TAG in fname:          # a model the app built: its Output tab uses the template's FCCR definition
            out = {}
        off = [k for k in s.periods if isinstance(out.get(k), (int, float)) and s.fccr[k]["credit_team"].value
               is not None and abs(out[k] - s.fccr[k]["credit_team"].value) > 0.01]
        if off:
            add(errors, s.name, "The app's FCCR does not match the model's Output tab in "
                                + ", ".join(off) + ". Check the model's labels.")
        bad = [k for k, v in m.lines.get("balance_check", {}).items() if v and abs(v) > 1]
        if bad:
            add(errors, s.name, "The model's balance sheet does not balance in " + ", ".join(sorted(bad)) + ".")
        for k in s.periods:
            q = s.pdata[k]
            e = q.ebitda.get(CREDIT)
            if e is not None and e <= 0:
                add(app_issues, s.name, f"Your Adj. EBITDA is zero or negative in {k}.")
            if e and q.capex and q.capex > e:
                add(app_issues, s.name, f"{k}: capex ({money(q.capex)}) exceeds your Adj. EBITDA ({money(e)}), "
                                        f"so your FCCR is {s.fccr[k]['credit_team'].display}.")
        breaks = {}
        for k in s.periods:
            b = s.bases[k]
            for t in s.covenant_tests[k]:
                r = t.results.get(b)
                if r and r.color == flags.RED:
                    breaks.setdefault(t.covenant.name, []).append(k)
        for name, years in breaks.items():
            add(app_issues, s.name, f"{name} breaks its limit in {', '.join(years)}.")
        for ly in s.liquidity:
            if ly.coverage is not None and ly.coverage < 1:
                add(app_issues, s.name, f"{ly.year}: cash + revolver ({money(ly.liquidity)}) don't cover the "
                                        f"{money(ly.maturing)} maturing ({times(ly.coverage)}).")
            for n in ly.notes:
                if n.startswith("FLAG: ") and "WOULD spring" in n:
                    add(app_issues, s.name, n[6:])
        try:
            findings = model_checks.review_model(open_workbook(fname, data), m, cap)
        except Exception as e:  # the review must never stop the results
            findings = [model_checks.Finding(model_checks.MODEL, f"The model review could not run ({e}).")]
        for f in findings:
            add(model_issues if f.kind == model_checks.MODEL else app_issues, s.name, f.text)
    for n in result.data_notes:          # "<scenario> model: <text>" -> one line naming each scenario
        name, _, text = n.partition(" model: ")
        add(model_issues, name if text else None, text or n)
    every = {s.name for s in result.scenarios}

    def label(t):                     # name the scenario only when the item is not in all of them
        names = by_text.get(t) or []
        if not names or set(names) == every:
            return t
        return " and ".join(names) + ": " + t
    return [label(t) for t in errors], [label(t) for t in model_issues], [label(t) for t in app_issues]


def show_alerts(slot, errors, model_issues, app_issues) -> None:
    def box(cls, title, items):
        if not items:
            return ""
        return (f"<div class='alerts'><div class='{cls}'><h4>{title}</h4>"
                f"<ul>{''.join(f'<li>{esc(t)}</li>' for t in items)}</ul></div></div>")
    top = box("e", "Errors: the app may not be reading the model correctly", errors)
    row = box("i", "Model issues", model_issues) + box("w", "Anomalies in the results", app_issues)
    body = top + (f"<div class='alertrow'>{row}</div>" if row else "")
    if body:
        slot.markdown(gloss(body), unsafe_allow_html=True)


def show_ebitda(result) -> None:
    first = result.scenarios[0]
    hist = [k for k in first.periods if first.ebitda[k].suggested is not None]
    section("EBITDA: issuer vs. yours", [first.ebitda[k].explanation for k in hist])
    comment(cm.ebitda(result))
    if hist:
        ltm = hist[-1]
        c = first.ebitda[ltm]
        diff = c.difference_suggested_vs_credit
        diff_txt = "same as yours" if not diff else f"{'+' if diff > 0 else ''}{money(diff)} vs. yours"
        st.markdown(
            "<div class='cards'>"
            + card(f"Reported EBITDA ({ltm})", money(c.reported), "Before any add-backs", "rep")
            + f"<div class='grp'><div class='gl'>Adjusted EBITDA ({esc(ltm)})</div><div class='row'>"
            + card("Issuer Adj. EBITDA", money(c.issuer), "The company's own number", "plain",
                   "The company adds back every cost it calls one-off.")
            + card("Your Adj. EBITDA", money(c.credit), "Your model", "main",
                   "Your model accepts only part of some add-backs (the 'Your %' column below).")
            + card("Suggested Adj. EBITDA", money(c.suggested), diff_txt, "plain",
                   "The engine's view, using the rules in the 'Why' column below.")
            + "</div></div></div>", unsafe_allow_html=True)
        note(f"Add-backs for {ltm}: how much of each one your model accepts, and what the app suggests.", small=True)
        items = [i for i in c.items if i.amount]
        table(["Amount", "Your %", "Your value", "Suggested %", "Suggested value", "Difference", "Why"],
              [R(i.name, [money(i.amount, 1), pct(i.team_pct, 0),
                          C(money(i.team_value, 1), "", f"{money(i.amount, 1)} × {pct(i.team_pct, 0)}"),
                          pct(i.suggested_pct, 0),
                          C(money(i.suggested_value, 1), "", f"{money(i.amount, 1)} × {pct(i.suggested_pct, 0)}"),
                          C(money(i.difference, 1), "", "Suggested value − your value"), i.reason]) for i in items],
              first="Add-back", col_cls=["", "pc", "st", "pc", "st", "df", "why"], slide_drop=["Why"])
        by_year = []
        for b in (REPORTED, ISSUER, CREDIT, SUGGESTED):
            cells = []
            for k in hist:
                v, rep = getattr(first.ebitda[k], b), first.ebitda[k].reported
                cells.append(C(money(v), "", "" if b == REPORTED or v is None or rep is None else
                               f"Reported {money(rep)} + add-backs {money(v - rep)}"))
            by_year.append(R(SHORT[b], cells, cls="dim" if b == REPORTED else ""))
        table(hist, by_year, first="By year", slide=False)
    st.radio("EBITDA to use for every ratio below", [CREDIT, SUGGESTED, ISSUER, REPORTED], format_func=SHORT.get,
             key="ebitda_choice", horizontal=True)
    note("Changes every ratio, test and capacity number below. Issuer and Suggested Adj. EBITDA only exist for past "
         "years and LTM, so projected years stay on your Adj. EBITDA. Reported EBITDA changes every year.",
         small=True)


# ------------------------------------------------------------ company-wide

ZONE_COLOUR = {zs.SAFE: flags.GREEN, zs.GREY: "grey", zs.DISTRESS: flags.RED}


Z_PIECES = {   # what each piece measures, its formula and its weight in each version
    "X1": ("Liquidity", "(current assets − current liabilities) ÷ total assets", 6.56, 1.2),
    "X2": ("Earnings kept over the years", "retained earnings ÷ total assets", 3.26, 1.4),
    "X3": ("Operating profit", "EBIT ÷ total assets", 6.72, 3.3),
    "X4": ("Cushion of equity under the debt", "equity ÷ total liabilities (Z″: book equity; Z: market value of "
           "equity)", 1.05, 0.6),
    "X5": ("Sales from the assets", "sales ÷ total assets (original Z only)", None, 1.0),
}


def z_setup(company: str):
    """(formula picked from the industry, why, industry, SEC code); the person's own choice wins for the formula."""
    found = dh.lookup_sic(company)
    sic = found["sic"] if found else None
    auto, why = zind.formula_for_sic(sic)
    if ss.get("z_formula") not in (zs.Z_DOUBLE_PRIME, zs.Z_ORIGINAL) or ss.get("z_formula_for", company) != company:
        ss["z_formula"] = auto or zs.Z_DOUBLE_PRIME
        if auto == zs.Z_ORIGINAL and models and all(m.market_cap is None for m in models):
            ss["z_formula"] = zs.Z_DOUBLE_PRIME      # the original needs a share price: without one it would be blank
    ss["z_formula_for"] = company                    # another company starts from its own industry's formula
    return auto, why, dh.industry_of_sic(sic), found


def z_explainer(first, formula, ks, lines_, safe, distress, auto, why, industry) -> None:
    """A drop-down: each piece of the formula, one year worked through, the lines and where they come from."""
    k = "LTM" if "LTM" in ks else next((x for x in ks if first.zscores[formula][x].value is not None), None)
    z = first.zscores[formula].get(k) if k else None
    dp = formula == zs.Z_DOUBLE_PRIME
    with st.expander("How the Z-score is worked out"):
        st.markdown(md(
            ('**Z″ = 3.25 + 6.56·X1 + 3.26·X2 + 6.72·X3 + 1.05·X4** (Altman\'s version for non-manufacturers and '
             'service companies: sales ÷ assets is left out because it differs so much between industries).') if dp
            else ('**Z = 1.2·X1 + 1.4·X2 + 3.3·X3 + 0.6·X4 + 1.0·X5** (Altman\'s original 1968 version, built on '
                  'public manufacturers).')))
        st.caption(md(f"Picked from the company's industry: {why}."))
        rows = []
        for x, (what, how, w_dp, w_z) in Z_PIECES.items():
            w = w_dp if dp else w_z
            if w is None:
                continue
            v = z.parts.get(x) if z and z.value is not None else None
            rows.append(f"- **{x}: {what}.** {how}. Weight {w}." +
                        (f" {k}: {v:.3f} × {w} = {v * w:.2f}." if v is not None else ""))
        st.markdown(md("\n".join(rows)))
        if z and z.value is not None:
            terms_ = [z.parts[x] * (Z_PIECES[x][2] if dp else Z_PIECES[x][3]) for x in z.parts]
            sum_ = ("3.25" if dp else f"{terms_.pop(0):.2f}") + "".join(
                f" {'−' if t < 0 else '+'} {abs(t):.2f}" for t in terms_)
            st.markdown(md(f"**{k} score:** {sum_} = **{z.value:.2f}**."))
            st.caption(md("The model's numbers: " + "; ".join(f"{a} {money(b)}" for a, b in z.inputs.items()) + "."))
        std_safe, std_distress = zs.ZONES[formula]
        st.markdown(md(f"**Altman's standard lines:** safe above {std_safe:.2f}, distress below {std_distress:.2f} "
                       f"(CREDIT's Altman Z-Score guide, p.7)."))
        if lines_ and lines_.own_lines:
            st.markdown(md(
                f"**{industry}'s own lines (used for the colours):** distress below {distress:.2f}, the score that "
                f"three in four of the industry's {lines_.n_defaults} defaults since 2009 were at or below in their "
                f"last fiscal year before default; safe above {safe:.2f}, the industry's median company "
                f"({lines_.n_peers:,} US public companies with at least ${zind.MIN_ASSETS_MM:,}mm of assets)."))
        elif lines_:
            st.markdown(md(f"**{industry}:** only {lines_.n_defaults} defaults with a score, fewer than "
                           f"{zind.MIN_DEFAULTS}, so Altman's standard lines are used for the colours."))
        st.caption(md("Industry figures: every US public company with at least $500mm of assets (the size of a "
                      "high-yield issuer), its newest full year; each defaulted company's last fiscal year ending "
                      "at most 2 years before default. All from what companies report to the SEC (EDGAR XBRL). "
                      "Defaults: the Bloomberg defaulted-bond sheet. For the original Z, the SEC's market value "
                      "figure is the public float (shares held by outsiders)."))


def show_zscore(result, sp) -> None:
    auto, why, industry, found = z_setup(terms.company)
    formula = ss["z_formula"]
    first = result.scenarios[0]
    section("Altman Z-score", [z.explanation for z in first.zscores[formula].values() if z.explanation],
            intro="Financial health from the balance sheet and earnings; higher is safer. The colour is the zone "
                  "(safe, grey or distress), judged against the company's own industry where its past defaults "
                  "allow; underneath is the S&P rating with the closest 2022 median score.")
    if auto is None:
        st.warning(f"{terms.company}: {why}, so the score is shown for reference only.")
    st.radio("Formula", [zs.Z_DOUBLE_PRIME, zs.Z_ORIGINAL], format_func=zs.FORMULA_LABELS.get, key="z_formula",
             horizontal=True)
    lines_ = zind.lines_for(industry, formula)
    safe, distress = (lines_.safe, lines_.distress) if lines_ else zs.ZONES[formula]
    zone_of = lines_.zone if lines_ else (lambda v: zs.zone(v, formula))
    used = zs.FORMULA_LABELS[formula]
    no_price = auto == zs.Z_ORIGINAL and formula != auto and all(s.model.market_cap is None for s in result.scenarios)
    label = (f"**Used for {terms.company}: {used}**, because {why}." if formula == auto else
             f"**Used for {terms.company}: {used}**. By its industry it would be {zs.FORMULA_LABELS[auto]}, but that "
             "needs the share price and shares outstanding, and your model has none." if no_price else
             f"**Used for {terms.company}: {used}** (your choice; by its industry it would be "
             f"{zs.FORMULA_LABELS.get(auto, 'none')}).")
    ks = first.periods
    zl0 = first.zscores[formula].get("LTM" if "LTM" in ks else ks[0])
    if lines_ and zl0 and zl0.value is not None:
        r_ = lines_.rank(zl0.value)
        if r_ is not None:
            label += (f" Industry: **{industry}**. Its {zl0.period} score of {zl0.value:.2f} is higher than "
                      f"**{r_:.0f}%** of the industry's {lines_.n_peers:,} US public companies with at least "
                      f"${zind.MIN_ASSETS_MM:,}mm of assets (median "
                      f"{lines_.peer_median:.2f}).")
        label += (f" Lines from the industry's own {lines_.n_defaults} past defaults: distress below "
                  f"{distress:.2f}, safe above {safe:.2f}." if lines_.own_lines else
                  f" Too few past defaults in the industry ({lines_.n_defaults}) for its own lines, so Altman's "
                  "standard lines are used.")
    st.markdown(md(label))
    rows = []
    for s in result.scenarios:
        cells = []
        for k in ks:
            z = s.zscores[formula][k]
            if z.value is None:
                cells.append(C("n.a.", flags.NA, "Missing in the model: " + ", ".join(z.missing)))
                continue
            parts = ", ".join(f"{x} {v:.3f}" for x, v in z.parts.items())
            zn = zone_of(z.value)
            cells.append(C(f"{z.value:.2f}", ZONE_COLOUR[zn],
                           f"{parts}. Zone: {zn} (safe above {safe:.2f}, distress below {distress:.2f}). "
                           f"Rating: {zs.rating_position(z.value, formula)}", under=z.rating))
        rows.append(R(s.name, cells, "Score · closest rating underneath",
                      ('Z″ = 3.25 + 6.56 X1 + 3.26 X2 + 6.72 X3 + 1.05 X4. X1 = working capital ÷ total assets, '
                       'X2 = retained earnings ÷ total assets, X3 = EBIT ÷ total assets, X4 = book equity ÷ total '
                       'liabilities.') if formula == zs.Z_DOUBLE_PRIME else
                      ('Z = 1.2 X1 + 1.4 X2 + 3.3 X3 + 0.6 X4 + 1.0 X5. X4 = market value of equity ÷ total '
                       'liabilities (today\'s market cap for every year), X5 = sales ÷ total assets.')))
    table(ks, rows)
    z_explainer(first, formula, ks, lines_, safe, distress, auto, why, industry)
    comment(cm.zscore(result, formula, safe, distress, sp, zone_of=zone_of, history=ss.get("default_history_medians")))
    chips = " ".join(f"<span class='chip' style='{colour_css(ZONE_COLOUR[zn])}'>{lab}</span>" for zn, lab in
                     ((zs.SAFE, f"Safe: above {safe:.2f}"), (zs.GREY, f"Grey zone: {distress:.2f} to {safe:.2f}"),
                      (zs.DISTRESS, f"Distress: below {distress:.2f}")))
    st.markdown(f"<div style='margin:2px 0 4px 0'>{chips}</div>", unsafe_allow_html=True)
    actual = (sp.get("published") or {}).get("issuer_rating")
    ltm = next((k for k in ks if k == "LTM"), None)
    zl = result.scenarios[0].zscores[formula].get(ltm) if ltm else None
    compare = ""
    if actual and zl and zl.value is not None:
        compare = (f" For comparison, S&P's actual issuer rating is {actual}; the {ltm} score's closest median is "
                   f"{zl.rating}" + (" (a match)." if zl.rating == actual else "."))
    note(zs.ZONE_NOTE + compare + " Years ending in P are projections.", small=True)
    if not st.toggle("Show as a graph", key="graph_zscore", value=False,
                     help="Draws the score for every scenario over the years, on the safe, grey and distress "
                          "zones, with the closest S&P rating next to each point."):
        return

    data = []
    for si, s in enumerate(result.scenarios):
        for k in ks:
            z = s.zscores[formula][k]
            if z.value is None:
                continue
            hist_dup = si > 0 and not k.endswith("P")      # past years are the same in every scenario
            data.append({"Scenario": s.name, "Year": k, "Score": round(z.value, 2),
                         "Label": "" if hist_dup else f"{z.rating}, {z.value:.2f}",
                         "Type": "Projected" if k.endswith("P") else "Historical", "pos": si})
    if not data:
        return
    df = pd.DataFrame(data)
    x = alt.X("Year:N", sort=ks, title=None, axis=alt.Axis(labelAngle=0))
    lo, hi = min(df["Score"].min(), distress) - 0.5, max(df["Score"].max(), safe) + 0.5
    y = alt.Y("Score:Q", title=zs.FORMULA_LABELS[formula].split(" (")[0],
              scale=alt.Scale(domain=[lo, hi], nice=False))
    lines = alt.Chart(df).mark_line(strokeWidth=2).encode(
        x=x, y=y, color=alt.Color("Scenario:N", scale=alt.Scale(range=["#3c6fb4", "#b4503c"]),
                                  legend=alt.Legend(orient="top", title=None)),
        strokeDash=alt.StrokeDash("Scenario:N", legend=None))
    dots = alt.Chart(df).mark_point(filled=True, size=80, opacity=1).encode(
        x=x, y=y, fill=alt.Fill("Type:N", scale=alt.Scale(domain=["Historical", "Projected"],
                                                          range=["#9AA0AA" if is_dark() else "#555b66", "#e08a1e"]),
                                legend=alt.Legend(orient="top", title=None)),
        stroke=alt.value("white"), tooltip=["Scenario", "Year", "Score", "Label"])
    up = alt.Chart(df[df["pos"] == 0]).mark_text(align="left", dx=6, dy=-10, fontSize=11).encode(
        x=x, y=y, text="Label:N")
    down = alt.Chart(df[df["pos"] > 0]).mark_text(align="left", dx=6, dy=14, fontSize=11, color="#b4503c").encode(
        x=x, y=y, text="Label:N")
    bands = pd.DataFrame([{"Zone": "Distress", "y": lo, "y2": distress}, {"Zone": "Grey zone", "y": distress, "y2": safe},
                          {"Zone": "Safe", "y": safe, "y2": hi}])
    band_scale = alt.Scale(domain=["Safe", "Grey zone", "Distress"], range=["#c3e6cb", "#c6cacf", "#f5c6cb"])
    zones = alt.Chart(bands).mark_rect(opacity=.45).encode(
        y=alt.Y("y:Q", scale=alt.Scale(domain=[lo, hi], nice=False), title=None), y2="y2:Q",
        color=alt.Color("Zone:N", scale=band_scale, legend=None))
    zone_text = alt.Chart(bands.assign(mid=(bands["y"] + bands["y2"]) / 2)).mark_text(
        align="left", baseline="middle", fontSize=11, opacity=.75, color=DK_MUTED if is_dark() else "#555b66").encode(
        y="mid:Q", x=alt.value(6), text="Zone:N")
    chart = (zones + zone_text + lines + dots + up + down).resolve_scale(
        color="independent").properties(
        height=340, title=f"{zs.FORMULA_LABELS[formula]} trend: {terms.company}")
    cw_chart(chart, width="stretch")


def show_recovery(result, sp, terms) -> None:
    s = result.scenarios[0]
    a, pub = sp["assumptions"], sp.get("published") or {}
    section("Recovery (S&P method)", [r.explanation for r in s.recovery], estimate=True)
    note(f"If {terms.company} defaulted, how much of our bond would we get back? S&P imagines a default in "
         f"{a.get('default_year', 'a future year')} ({str(a.get('default_scenario', '')).lower() or 'a downturn'}). "
         f"It values the business at {a.get('ebitda_multiple', 0):.1f}x the EBITDA it would still earn then "
         f"({money(a.get('ebitda_at_emergence'))}), adds {money(a.get('discrete_asset_value', 0))} for assets "
         f"valued on their own, and takes off {pct(a.get('admin_cost_pct', 0), 0)} for bankruptcy costs. "
         f"Priority claims ({money(a.get('priority_claims'))}) are paid first, then secured lenders (the revolver "
         f"is assumed {pct(a.get('revolver_draw_at_default', 0), 0)} drawn). Whatever is left is shared by "
         f"unsecured creditors like us.")
    show_sp_inputs(terms.company, sp)
    comment(cm.recovery(result, sp, history=ss.get("default_history_medians")))
    items = []
    for r in s.recovery:
        today = r.case == "today"
        explain = (f"Today's debt. Value after costs {money(r.net_ev)}; secured claims {money(r.secured_claims)}; "
                   f"{money(r.left_for_unsecured)} is left for {money(r.unsecured_claims)} of unsecured claims."
                   if today else
                   f"Assumes {terms.company} first borrows all the extra secured debt the liens test allows "
                   f"({money(r.secured_claims - s.recovery[0].secured_claims)}). That debt is repaid before us, "
                   f"so less is left for us. Secured claims {money(r.secured_claims)}; "
                   f"{money(r.left_for_unsecured)} left for unsecured.")
        explain += f" S&P would publish {rec.rounded_for_sp(r.recovery_pct)}% (it rounds down to the nearest 5%)."
        items.append(card("Today" if today else "If it maxes out secured debt", f"{r.recovery_pct:.1f}%",
                          f"S&P grade '{r.grade}' → issue rating {r.issue_rating or 'n.a.'}", "plain", explain))
    grade, sp_pct = pub.get("unsecured_recovery_grade"), pub.get("unsecured_recovery_pct")
    if grade in (None, "", "n.a."):
        items.append(card("S&P published", "n.a.", "nothing entered", "rep",
                          "Type S&P's grade or % in the boxes above."))
    else:
        value = f"{sp_pct:.0f}%" if sp_pct is not None else grade_range(grade)
        date = sp["source"].get("date", "")
        items.append(card("S&P published", value, f"grade '{grade}'" + (f" ({date})" if date and
                          date != "not entered" else ""), "rep",
                          "What S&P itself says for our bond. " + (pub.get("filled_in", "").capitalize() + ". "
                          if pub.get("filled_in") else "") + "Debt may have changed since."))
    cards(*items)


PRICE_INPUTS = [
    ("px_clean", "Clean price", "Bloomberg YAS (price)", "%.3f", "e.g. 94.00"),
    ("px_accrued", "Accrued interest", "Bloomberg YAS → Invoice", "%.3f", "e.g. 2.47"),
    ("px_duration", "Modified duration", "Bloomberg YAS (Mod Dur)", "%.2f", "e.g. 3.43"),
    ("px_oas", "Current spread / OAS (bp)", "Bloomberg YAS (OAS)", "%.0f", "e.g. 450"),
    ("px_fair", "Fair spread (bp)", "Your RV analysis vs. comparable bonds", "%.0f", "e.g. 400"),
]


def saved_rating() -> str:
    """The S&P issuer rating: the Recovery box if drawn, else the one saved with the recovery inputs."""
    key = f"sp_rating_{ss.bundle_version}"
    r = (ss.get(key) if key in ss else ss.get("saved_issuer_rating")) or ""
    return "" if r == SP_NOT_RATED else r


def show_spread_benchmark(terms) -> None:
    """Our bond's spread next to the market spread for its exact S&P rating (notch): estimated from the two ICE BofA
    letter indices around it, or typed in from Bloomberg; with the letter index and where it sits in its range."""
    rating = saved_rating()
    grade = rates_engine.grade_of(rating)
    got = fred_series(tuple(fred.OAS[g] for g in ("BBB", "BB", "B", "CCC", "HY")), dt.date.today().isoformat())
    by = {g: got.get(sid) for g, sid in fred.OAS.items()}
    band = grade if grade in fred.OAS else "HY"
    s = by.get(band)
    if not s or not s.latest():
        note("The market spread for the bond's rating could not be fetched from FRED and there is no saved copy.",
             small=True)
        return
    notch = fred.notch_spread(rating, by) if grade else None
    if notch is not None and notch.series.latest() is None:
        notch = None
    who = (f"{rating} bonds (S&P rates {terms.company} {rating})" if notch else f"{band} bonds (S&P rates "
           f"{terms.company} {rating})" if grade else "all high-yield bonds (no S&P rating entered in Recovery above)")
    st.markdown(f"**The market's spread for {who}**")
    typed = None
    if notch is not None and len(notch.between) == 2:
        a, b = st.columns([1, 2.2], vertical_alignment="center")
        typed = a.number_input(f"Bloomberg spread for {rating} bonds (bp), optional", value=None, format="%.0f",
                               key="px_notch_oas", placeholder="e.g. 180",
                               help=f"The option-adjusted spread of a {rating} index or rating breakdown on "
                                    "Bloomberg. When filled in, it replaces the estimate below.")
        b.markdown(f"<div class='note small'>{esc(notch.how)} Have Bloomberg? Type the real {esc(rating)} spread "
                   "and it replaces the estimate.</div>", unsafe_allow_html=True)
    main = notch.series if notch else s
    day, v = main.latest()
    since = dt.date.fromisoformat(day) - dt.timedelta(days=round(365.25 * fred.SPREAD_YEARS))
    xs = main.since(since)
    lo, med, hi = min(xs), statistics.median(xs), max(xs)
    pctl = main.percentile(v, since)
    level = ("tight: lower than most of the period" if pctl < 33 else
             "wide: higher than most of the period" if pctl > 67 else "about average for the period")
    estimated = notch is not None and len(notch.between) == 2
    name = rating if notch else band
    today_bp = typed if typed is not None else v * 100
    ours = ss.get("px_oas")
    items = []
    if typed is not None:
        items.append(card(f"{rating} spread today", f"{typed:,.0f}bp", "from Bloomberg (typed in)", "plain",
                          f"Our estimate from the ICE BofA indices is {fred_bp(v)}."))
    else:
        items.append(card(f"{name} spread today", fred_bp(v), day + (" · estimate" if estimated else ""), "plain",
                          (notch.how + " " if estimated else "") + "The extra yield over Treasuries the average "
                          f"{name} bond pays (option-adjusted). Source: {s.source()}"))
    if estimated:
        for g in notch.between:                     # on the estimate's day (the latest day both indices have)
            x = by[g].on_or_before(dt.date.fromisoformat(day))
            items.append(card(f"{g} index today", fred_bp(x[1]), x[0], "plain", by[g].source()))
    items += [card(f"Last {fred.SPREAD_YEARS} years" + (" (estimate)" if estimated else ""),
                   f"{fred_bp(lo)} to {fred_bp(hi)}", f"median {fred_bp(med)}", "plain",
                   f"FRED publishes the last {fred.SPREAD_YEARS} years of ICE BofA data."),
              card("Today in that range", f"{ordinal(pctl)} percentile", level, "plain",
                   f"{pctl:.0f}% of the trading days in the last {fred.SPREAD_YEARS} years had a lower spread.")]
    if ours is not None:
        gap = ours - today_bp
        items.append(card(f"Our bond vs. {name}", f"{gap:+,.0f}bp",
                          "wider: pays more than its rating peers" if gap > 0 else
                          "tighter: pays less than its rating peers" if gap < 0 else "the same as its rating peers",
                          "main", f"Our OAS {ours:,.0f}bp − {name} spread {today_bp:,.0f}bp. Wider is cheaper, "
                                  "unless the extra spread is paying for real extra risk."))
    cards(*items)
    rows = [{"Date": k, "Spread (bp)": round(x * 100), "Series": f"{name} (estimate)" if estimated else name}
            for k, x in sorted(main.obs.items()) if k >= since.isoformat()]
    if estimated:
        rows += [{"Date": k, "Spread (bp)": round(x * 100), "Series": f"{g} index"} for g in notch.between
                 for k, x in sorted(by[g].obs.items()) if k >= since.isoformat()]
    df = pd.DataFrame(rows)
    order = [r["Series"] for r in rows[:1]] + ([f"{g} index" for g in notch.between] if estimated else [])
    line = alt.Chart(df).mark_line(strokeWidth=1.5).encode(
        x=alt.X("Date:T", title=None), y=alt.Y("Spread (bp):Q", scale=alt.Scale(zero=False)),
        color=alt.Color("Series:N", sort=order, scale=alt.Scale(domain=order,
                        range=["#861F41", "#B9A9B0", "#D9CFC4"][:len(order)]), legend=alt.Legend(orient="top",
                        title=None)),
        tooltip=["Series:N", "Date:T", "Spread (bp):Q"])
    layers = [line]
    if ours is not None:
        layers.append(alt.Chart(pd.DataFrame([{"y": ours, "Label": f"Our bond {ours:,.0f}bp"}])).mark_rule(
            color="#F2C230", strokeWidth=2, strokeDash=[6, 3]).encode(y="y:Q", tooltip=["Label:N"]))
    title = (f"{rating} spread (estimate) between the ICE BofA {notch.between[0]} and {notch.between[1]} indices"
             if estimated else f"ICE BofA {band} index spread (OAS)")
    cw_chart(alt.layer(*layers).properties(height=200, title=title), width="stretch")
    st.caption(md(f"A starting point for the fair spread: the {name} spread of {today_bp:,.0f}bp today, adjusted for "
                  f"how our bond differs from the average {name} bond (covenants, recovery, size, maturity). Source: "
                  + "; ".join(by[g].source() for g in (notch.between if estimated else (band,)))))


def price_button(cik: str, mv) -> None:
    """Alpha Vantage's free key allows 25 requests a day for everyone using the app: fetched only on a press."""
    left = market.uses_left()
    today = dt.date.today()
    friday = today - dt.timedelta(days=today.weekday() - 4)
    fresh = mv is not None and (mv.fetched == today.isoformat() or         # got today, or a weekend with
                                (today.weekday() >= 5 and mv.price_date >= friday.isoformat()))  # Friday's close
    a, b = st.columns([1.4, 3], vertical_alignment="center")
    pressed = a.button("Get today's share price", key="get_price", disabled=not cik or left == 0 or fresh,
                       help="Uses one of the day's requests on the shared Alpha Vantage key.")
    b.markdown(md(f"**{left} of {market.DAILY_LIMIT} uses left today.** Limited use per day for all users, so be "
                  "careful using it too much." + (" The saved price is recent enough: no need to use one." if fresh
                                                   else "")))
    if pressed:
        with st.spinner("Getting the share price..."):
            got, msg = market.load(cik, today=dt.date.today(), fetch=True)
        ss.price_msg = msg
        st.rerun()


def show_equity_cushion(terms, cap, models) -> None:
    section("Equity cushion (market value)", [],
            intro="How much the stock market says the company's shares are worth, sitting below all the debt. "
                  "The bigger that cushion, the further the business's value could fall before lenders lose "
                  "money. Loan-to-value = debt ÷ (debt + market value of the shares).")
    found = dh.lookup_sic(terms.company)
    cik = found["cik"] if found else ""
    mv, msg = market.load(cik, today=dt.date.today(), fetch=False)
    if found and keys.secret(keys.ALPHA_VANTAGE):
        price_button(cik, mv)
    if ss.get("price_msg"):
        note(ss.pop("price_msg"), small=True)
    if mv is None:
        note(msg, small=True)
        return
    debt = cap.total_debt / 1000.0                     # the debt table is in $ thousands
    ltv = market.loan_to_value(debt, mv)
    level = ("a large cushion" if ltv < 0.4 else "a moderate cushion" if ltv <= 0.6 else "a thin cushion")
    cards(card("Share price", f"${mv.price:,.2f}", f"{mv.ticker}, {mv.price_date}", "plain", mv.source()),
          card("Shares outstanding", f"{mv.shares / 1e6:,.1f}mm", f"{mv.shares_form} cover, {mv.shares_date}",
               "plain", "From the cover page of the company's latest 10-K or 10-Q on SEC EDGAR."),
          card("Market value of equity", f"${mv.value_mm:,.0f}mm", "price × shares", "plain"),
          card("Loan-to-value", f"{ltv * 100:.0f}%", level, "main",
               f"Debt ${debt:,.0f}mm (the debt table) ÷ (debt + ${mv.value_mm:,.0f}mm of equity). A rough guide "
               "used by many high-yield investors: under 40% a large cushion, 40-60% moderate, over 60% thin."))
    m = models[0] if models else None
    px, day = (m.scalars.get("share_price"), m.scalars.get("share_price_date")) if m else (None, None)
    if px:
        gap = mv.price / px - 1
        note(f"Your model's share price: ${px:,.2f}" + (f" (as of {str(day)[:10]})" if day else "") +
             f"; today's is ${mv.price:,.2f} ({gap * 100:+.0f}%). The original Z-score's market-value piece uses "
             "the model's price" + (", so consider updating it." if abs(gap) >= 0.05 else ", which is up to date."),
             small=True)
    if msg:
        note(msg, small=True)
    st.caption("The stock market's value moves every day and can fall fast in a downturn, exactly when lenders need "
               "the cushion. Use it next to the recovery analysis, not instead of it.")


MARKIT_HOW = ("**Where:** WRDS → Markit → CDS → CDS Composites (daily). Company: its Markit ticker or RED code. "
              "Columns: date, spread5y, recovery, tier, ccy, docclause. Dates: at least the last year. "
              "Output: .csv or Excel.")


def show_cds(terms) -> None:
    section("Credit default swap spread (Markit)", [],
            intro="A CDS is insurance against the company defaulting: its price (the spread) is the market's "
                  "yearly charge for that risk. Spread ÷ (1 − recovery) gives the chance of default it prices in, "
                  "the same way as the bond's market-implied default above.")
    got = wrds_upload("markit_file", "Upload the Markit CDS file", MARKIT_HOW)
    if got is None:
        return
    df, name = got
    try:
        f = wf.read_markit(df)
    except wf.FileProblem as e:
        st.warning(md(f"{name}: {e}"))
        return
    day, bp = f.latest()
    rec = f.recovery if f.recovery is not None else 0.40
    pd_cds = wf.cds_implied_default(bp, rec)
    items = [card("5-year CDS spread", f"{bp:,.0f}bp", day, "plain",
                  f"{f.entity} {f.tier} {f.currency} {f.clause}".strip()),
             card("Recovery the CDS assumes", f"{rec * 100:.0f}%", "Markit" if f.recovery is not None else
                  "standard 40% (none in the file)", "plain"),
             card("Default chance it prices in", f"{pd_cds * 100:.2f}% a year", f"{bp:,.0f}bp ÷ (1 − {rec:.0%})",
                  "main", "Yearly chance of default the CDS is paying for.")]
    drsk = ss.get("drsk")
    if drsk is not None:
        items.append(card("Bloomberg DRSK", f"{drsk:.2f}%", "1 year", "plain",
                          "Higher CDS-implied default than DRSK: the market charges more than the model expects, "
                          "which supports a buy (as with the bond spread above)."))
    oas = ss.get("px_oas")
    if oas is not None:
        items.append(card("Bond vs. CDS (basis)", f"{oas - bp:+,.0f}bp", f"our OAS {oas:,.0f}bp − CDS", "plain",
                          "Positive: the bond pays more than the CDS charges, so the bond is cheap against the CDS "
                          "(the maturities differ, so treat it as a rough guide)."))
    cards(*items)
    hist = pd.DataFrame([{"Date": k, "5-year CDS (bp)": round(v)} for k, v in sorted(f.spreads.items())])
    if len(hist) > 1:
        cw_chart(alt.Chart(hist).mark_line(color=DK_ACCENT if is_dark() else "#861F41", strokeWidth=1.5).encode(
            x=alt.X("Date:T", title=None), y=alt.Y("5-year CDS (bp):Q", scale=alt.Scale(zero=False)),
            tooltip=["Date:T", "5-year CDS (bp):Q"]).properties(height=200, title="5-year CDS spread"),
            width="stretch")
    st.caption(f"Source: Markit CDS Composites via WRDS ({name}).")


# ------------------------------------------------ fill the price boxes from a price (Milestone 19 part D)
from engine import bond_math, finra  # noqa: E402

# The boxes a price can fill, and their names on screen. our_ytw is the yield box in "Expected loss" above.
PRICE_FILL = {"px_clean": "Clean price", "px_accrued": "Accrued interest", "px_duration": "Modified duration",
              "px_oas": "Spread (bp)", "our_ytw": "Our bond's yield to worst (Expected loss)"}
PRICE_FILE_HOW = ("**Where:** Bloomberg (the bond → HP, export, save as CSV), TRACE through WRDS (Bond Trades: "
                  "trade date, price, size, CUSIP) or a broker's sheet. Needs a date column and a price column; a "
                  "CUSIP column and a trade size column are optional (the size gives the 5-day size-weighted "
                  "price). Save it as CSV or .xlsx.")
USE_LAST, USE_VWAP = "Last trade", "5-day size-weighted price"
STALE_DAYS = 7          # a price older than this is flagged


def pricing_bond(terms):
    """{coupon_pct, maturity, name} for our bond, or None when its coupon or maturity is missing."""
    b = getattr(terms, "our_bond", None) or {}
    try:
        return {"coupon_pct": float(b["coupon"]) * 100, "maturity": dt.date.fromisoformat(str(b["maturity_date"])),
                "name": terms.bond_short_name}
    except (KeyError, TypeError, ValueError):
        return None


def call_text_of(terms, maturity) -> str:
    """The call schedule as read from the indenture: the quoted language when call dates can be read from it
    (indenture tables look like "2027 101.781%"), else the reader's summary."""
    h = next((x for x in getattr(terms, "handbook_terms", []) or [] if x.id == "call_schedule"), None)
    if h is None:
        o = (getattr(terms, "other_terms", {}) or {}).get("call_schedule")
        return getattr(o, "text", "") or ""
    quote = getattr(h.source, "quote", "") or ""
    from_quote, from_text = bond_math.parse_calls(quote, maturity), bond_math.parse_calls(h.text or "", maturity)
    # the indenture's quote is often cut short ("... 2026 103.563%"): the reader's summary then has the later calls
    return quote if len(from_quote) >= len(from_text) and from_quote else (h.text or quote)


def treasury_curve(day: dt.date) -> dict:
    """{years: Treasury yield %} on the trade date (or the last day before it), from FRED's DGS series."""
    got = fred_series(tuple(fred.TREASURY.values()), dt.date.today().isoformat())
    out = {}
    for years, sid in fred.TREASURY.items():
        x = got[sid].on_or_before(day) if sid in got else None
        if x and x[1] is not None:
            out[years] = x[1]
    return out


def price_file_points():
    """(PricePoints, file name, problem) for the uploaded price file; ([], None, None) when none is uploaded."""
    up = ss.get("px_price_file")
    data, name = (up.getvalue(), up.name) if up is not None else (ss.get("px_price_file_given") or (None, None))
    if data is None:                    # px_price_file_given: a (bytes, name) pair set by the tests
        return [], None, None
    try:
        return bond_math.read_price_file(data, name, ss.get("px_cusip") or ""), name, None
    except bond_math.PriceFileProblem as e:
        return [], name, str(e)


def chosen_price(last: float, vwap) -> tuple:
    """(price, which) following the 'Which price' choice; the last trade when there is no size-weighted price."""
    if ss.get("px_fill_which") == USE_VWAP and vwap is not None:
        return vwap, USE_VWAP.lower()
    return last, USE_LAST.lower()


def fill_price_boxes(how: str, bond: dict) -> None:
    """Button callback (runs before the page is drawn, so it may set the boxes' values, including the yield box
    drawn earlier in "Expected loss"). Works the pricing numbers out from one price and fills ONLY the boxes that
    are still empty: values typed in from Bloomberg always win."""
    res = {"how": how, "price": None, "day": None, "which": "", "vwap": None, "trades": None, "filled": [],
           "kept": [], "explain": [], "problem": None, "message": ""}
    if how == "typed":
        res["price"], res["day"], res["source"] = ss.get("px_fill_price"), dt.date.today().isoformat(), \
            "the price you typed"
        if res["price"] is None:
            res["problem"] = "type a clean price first"
    elif how == "file":
        pts, name, problem = price_file_points()
        res["source"] = f"the price file {name}" if name else "the price file"
        if problem or not pts:
            res["problem"] = f"could not read the price file: {problem}" if problem else "upload a price file first"
        else:
            last, vwap = bond_math.latest(pts)
            res["price"], res["which"] = chosen_price(last.price, vwap)
            res.update(day=last.day, vwap=vwap, last=last.price, trades=len(pts))
    else:                                                   # FINRA TRACE
        res["source"] = finra.SOURCE
        got = finra.latest_price(ss.get("px_cusip") or "")
        res["message"] = got.get("message") or ""
        if got.get("price") is None:
            res["problem"] = "FINRA gave no price" + (f": {res['message']}" if res["message"] else "")
        else:
            res["price"], res["which"] = chosen_price(got["price"], got.get("vwap_5d"))
            res.update(day=got.get("day"), vwap=got.get("vwap_5d"), last=got["price"], trades=got.get("trades"))
    if res["problem"] is None:
        try:
            trade = dt.date.fromisoformat(str(res["day"])[:10])
        except ValueError:
            trade = dt.date.today()
        got = bond_math.fill_from_price(res["price"], bond["coupon_pct"], bond["maturity"],
                                        ss.get("px_call_text") or "", trade, treasury_curve(trade))
        res["problem"], res["explain"], res["note"] = got["problem"], got["explain"], got["note"]
        if not got["problem"]:
            ours = dict(ss.get("px_autofilled") or {})     # boxes this tool filled last time (not typed by you)
            for k in PRICE_FILL:
                v = got.get(k)
                if v is None and got["note"] and k in ours and ss.get(k) == ours[k]:
                    ss[k] = None                           # our own fill from another price: it no longer holds
                    ours.pop(k)
                if v is None or (k == "our_ytw" and not 0 <= v <= 50):     # the yield box takes 0% to 50%
                    continue
                now = ss.get(k)
                if now is None or (k in ours and now == ours[k]):        # empty, or our own earlier fill
                    ss[k] = ours[k] = float(v)
                    res["filled"].append(k)
                else:
                    res["kept"].append(k)
                    ours.pop(k, None)
            ss.px_autofilled = ours
            res["typed_clean"] = ss.get("px_clean") if "px_clean" in res["kept"] else None
    ss.px_fill_result = res


def show_fill_result(res: dict) -> None:
    """What the last fill did: the price and its trade date (flagged when old), the boxes filled and kept,
    and how each number was worked out."""
    if res.get("problem"):
        st.warning(md(f"Nothing was filled: {res['problem']}."))
        return
    day = str(res.get("day") or "")[:10]
    age = (dt.date.today() - dt.date.fromisoformat(day)).days if day else None
    extra = ""
    if res.get("vwap") is not None:
        extra = f" (last trade {res['last']:.3f}; 5-day size-weighted {res['vwap']:.3f})"
    if res.get("trades"):
        extra += f", from {res['trades']} trades"
    st.markdown(md(f"**Filled from {res['source']}:** price {res['price']:.3f}"
                   + (f", the {res['which']}" if res.get("which") else "") + extra
                   + f". Trade date **{day}**" + (f" ({age} days ago)." if age else " (today).")))
    if age is not None and age > STALE_DAYS:
        st.warning(md(f"This price is {age} days old. Bonds can move a lot in that time: check for a newer price "
                      "before relying on the fair value."))
    if res["filled"]:
        note("Filled (empty, or filled here before): " + ", ".join(PRICE_FILL[k] for k in res["filled"]) + ".", small=True)
    if res.get("note"):
        st.warning(md(res["note"]))
    if res["kept"]:
        note("Kept what you typed (typed Bloomberg values always win): " +
             ", ".join(PRICE_FILL[k] for k in res["kept"]) + ".", small=True)
    tc = res.get("typed_clean")
    if tc is not None and abs(tc - res["price"]) > 0.0005:
        note(f"Your typed clean price {tc:.3f} differs from the {res['price']:.3f} used here, so the filled boxes "
             "belong to a different price. Clear the boxes and fill again, or type every box from Bloomberg.",
             small=True)
    if res.get("message"):
        note(res["message"], small=True)
    with st.expander("How these numbers were worked out"):
        st.markdown(md("\n".join(f"- {x}" for x in res["explain"])))
        st.caption("The spread is the yield to worst minus the Treasury yield for the same life: close to, but not "
                   "the same as, Bloomberg's option-adjusted spread (OAS).")


def show_fill_from_price(terms) -> None:
    """No Bloomberg? Fill the empty pricing boxes from one price: typed, from a price file, or from FINRA TRACE."""
    bond = pricing_bond(terms)
    res = ss.get("px_fill_result")
    with st.expander("No Bloomberg? Fill the boxes from a price", expanded=res is not None):
        if bond is None:
            note("Our bond's coupon or maturity is missing, so its yield cannot be worked out from a price.",
                 small=True)
            return
        st.markdown(md(f"Works out the accrued interest, yield to worst, duration and spread of the "
                       f"**{bond['name']}** ({bond['coupon_pct']:g}% coupon, due {bond['maturity']:%b %d, %Y}) "
                       "from one price. Only **empty** boxes are filled; anything typed from Bloomberg stays."))
        a, b = st.columns([1.4, 2.6])
        a.text_input("Bond CUSIP (optional)", key="px_cusip", placeholder="e.g. 98379KAB8",
                     help="Keeps only this bond's rows in a price file, and is needed for the FINRA lookup.")
        if ss.get("px_call_text") is None:              # first time for this bond: what the indenture says
            ss["px_call_text"] = call_text_of(terms, bond["maturity"])
        b.text_input("Call schedule used (from the indenture; edit if needed)", key="px_call_text",
                     help="Call years and prices, e.g. '2027 101.781% 2028 100.000%'. The yield to worst is the "
                          "lowest of the yield to maturity and the yield to each call still to come, a call "
                          "today included when the bond is callable already.")
        st.radio("For a price file or TRACE, use", [USE_LAST, USE_VWAP], key="px_fill_which", horizontal=True,
                 help="The size-weighted price of the last 5 days is steadier than one trade, which may be small.")
        st.markdown("**1. Type a clean price**")
        c1, c2 = st.columns([1.4, 2.6], vertical_alignment="bottom")
        c1.number_input("Clean price", value=None, min_value=1.0, max_value=300.0, format="%.3f",
                        key="px_fill_price", placeholder="e.g. 94.00")
        c2.button("Fill the empty boxes from this price", key="px_fill_typed", on_click=fill_price_boxes,
                  args=("typed", bond))
        st.markdown("**2. Upload a price file**")
        st.file_uploader("Price file (CSV or Excel)", type=["csv", "xlsx"], key="px_price_file", help=PRICE_FILE_HOW)
        st.caption(md(PRICE_FILE_HOW))
        pts, name, problem = price_file_points()
        if problem:
            st.warning(md(f"Could not read the price file: {problem}."))
        elif pts:
            last, vwap = bond_math.latest(pts)
            note(f"{name}: {len(pts)} prices. Last trade {last.price:.3f} on {last.day}" +
                 (f"; 5-day size-weighted price {vwap:.3f}." if vwap is not None else
                  "; no trade sizes, so no size-weighted price."), small=True)
            st.button("Fill the empty boxes from the file", key="px_fill_file", on_click=fill_price_boxes,
                      args=("file", bond))
        st.markdown("**3. Latest TRACE price (FINRA)**")
        if finra.enabled():
            st.button("Get the latest TRACE price", key="px_fill_finra", on_click=fill_price_boxes,
                      args=("finra", bond), disabled=not ss.get("px_cusip"),
                      help="Asks FINRA for the bond's trades of the last 30 days (needs the CUSIP above).")
        else:
            note("FINRA's free key is not set up, so this is switched off. To switch it on (you make the account "
                 "yourself; it is free):", small=True)
            st.markdown(md("\n".join(f"{i}. {s}" for i, s in enumerate(finra.how_to_get_a_key(), 1))))
        if res is not None:
            st.divider()
            show_fill_result(res)


def show_pricing(terms) -> None:
    section("Fair price (hold to maturity)", [], estimate=True,
            intro="Is the bond cheap or expensive? Work out what the price would be if its spread moved to where "
                  "you think it should be (the fair spread), and compare that with today's price. Enter the inputs "
                  "below; where to find each one is written under its name.")
    show_fill_from_price(terms)
    cols = st.columns(len(PRICE_INPUTS))
    for col, (key, label, where, fmt, ph) in zip(cols, PRICE_INPUTS):
        col.number_input(f"{label}", value=None, format=fmt, key=key, placeholder=ph, help=f"Where: {where}")
        col.markdown(f"<div class='note small'>{esc(where)}</div>", unsafe_allow_html=True)
    show_spread_benchmark(terms)
    vals = {k: ss.get(k) for k, *_ in PRICE_INPUTS}
    if any(v is None for v in vals.values()):
        note("Enter all five inputs to see the fair price.", small=True)
        return
    f = pricing.fair_value(vals["px_clean"], vals["px_accrued"], vals["px_duration"], vals["px_oas"],
                           vals["px_fair"])
    table(["Formula", "Result"], [
        R("1. Dirty price today", [C("Clean price + accrued interest"), f"{f.dirty_price:.2f}"]),
        R("2. Spread change", [C("Fair spread − current spread"), f"{f.spread_change_bp:+.0f}bp"]),
        R("3. % price change", [C("−modified duration × spread change"), f"{f.price_change_pct * 100:+.2f}%"]),
        R("4. Fair dirty price", [C("Dirty price × (1 + % price change)"), f"{f.fair_dirty:.2f}"]),
        R("5. Fair clean price", [C("Fair dirty price − accrued interest"), f"{f.fair_clean:.2f}"]),
        R("6. Mispricing", [C("Fair clean price − clean price"),
                            C(f"{f.mispricing:+.2f} points", flags.GREEN if f.mispricing > 0 else
                              (flags.RED if f.mispricing < 0 else ""))], cls="total"),
    ], first="Step", col_cls=["left", ""])
    comment(cm.pricing(f))
    note(f"Fair clean price {f.fair_clean:.2f} vs. {f.clean_price:.2f} today: the bond looks {f.verdict}. "
         "This ignores convexity, so it is best for small spread moves.", small=True)
