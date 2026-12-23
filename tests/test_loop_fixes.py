"""Mistakes found by running real companies through the app (Avis, Sabre, Cleveland-Cliffs), kept from coming back."""
import io
from types import SimpleNamespace as NS

import openpyxl
import pytest

from engine import model_build as MB, model_values as MV, sec_statements as SS, statements as T


def _avis():
    rows = [("Cash and cash equivalents", "cash", 519), ("Total current assets", "subtotal", 519),
            ("Goodwill", "goodwill", 1129),
            ("Total assets exclusive of assets under vehicle programs", "subtotal", 1648),
            ("Program cash", "other_liability", 94), ("Vehicles, net", "other_liability", 18720),
            ("Total assets under vehicle programs", "subtotal", 18814), ("Total assets", "subtotal", 20462),
            ("Accounts payable", "payables", 2865), ("Total current liabilities", "subtotal", 2865),
            ("Long-term debt", "debt", 6049),
            ("Total liabilities exclusive of liabilities under vehicle programs", "subtotal", 8914),
            ("Debt", "equity", 4792), ("Deferred income taxes", "equity", 2677), ("Other", "equity", 387),
            ("Total Liabilities under vehicle programs", "subtotal", 7856),
            ("Common stock", "equity", 1), ("Total stockholders' equity", "subtotal", 1)]
    return [T.Line(T.BS, n, role, {2025: v * 1000.0}, order=k) for k, (n, role, v) in enumerate(rows)]


def test_a_part_total_does_not_end_the_assets():
    lines = _avis()
    SS._programs(lines)
    at = SS.sections(lines)
    role = {x.item: x.role for x in lines}
    assert at["Vehicles, net"] == "nca" and role["Vehicles, net"] == "ppe"
    assert at["Vehicle debt"] == "ncl" and role["Vehicle debt"] == "debt"
    assert role["Vehicle deferred income taxes"] == "deferred_tax" and at["Common stock"] == "eq"


@pytest.mark.parametrize("label, whole", [("Total assets", True), ("Total assets (a)", True), (
    "Total assets exclusive of assets under vehicle programs", False), ("Total assets under vehicle programs", False)])
def test_only_the_real_total_is_total_assets(label, whole):
    assert bool(SS.TOTAL_ASSETS.match(label)) == whole


def test_a_par_value_line_is_not_a_per_share_figure():
    assert not SS.PER_SHARE.search("Common shares - par value $0.125 per share")
    assert SS.PER_SHARE.search("Earnings per share, basic") and SS.PER_SHARE.search("Dividends declared per share")


def test_an_amount_cut_from_a_label_takes_its_bracket_with_it():
    assert SS.clean("Receivables (net of allowance for doubtful accounts of $84 and $76, respectively)") == "Receivables"


def _payer(div, bb, net):
    cols = MB._cols(["2023-12-31", "2024-12-31", "2025-12-31"])
    pick = lambda xs, s=1: {c: s * x * 1000.0 for c, x in zip(cols, xs)}  # noqa: E731
    b = NS(hist={"pretax": pick(net), "tax": {}, "dividends": pick(div, -1), "buybacks": pick(bb, -1)},
           years=["2023-12-31", "2024-12-31", "2025-12-31"], last_year=2025, assumptions={})
    MB.payout_assumptions(b)
    return b.assumptions


def test_payments_that_stopped_are_not_projected():
    a = _payer([355, 0, 0], [951, 70, 7], [1635, -1817, -995])                     # Avis
    assert not any(a["payout"].values) and a["payout"].why.startswith("none: the last dividend")
    assert abs(a["buybacks"].values[0]) == pytest.approx(70 / 1635)                # what it buys now, not 2023's $951mm
    a = _payer([100, 100, 100], [50, 50, 50], [400, 400, 400])                     # a steady payer is unchanged
    assert abs(a["payout"].values[0]) == pytest.approx(0.25) and abs(a["buybacks"].values[0]) == pytest.approx(0.125)


def test_the_templates_offset_cells_are_calculated():
    wb = openpyxl.Workbook()
    w = wb.active
    for r, (n, v) in enumerate([("Base", 1), ("Down", 2), ("Up", 3), ("growth", 4), ("Base", 5), ("Down", 6)], 222):
        w[f"C{r}"], w[f"F{r}"] = n, v
    was = "=OFFSET(F$222,MATCH($F$12,$C$223:$C$225,0)+MATCH($C215,$C$222:$C$227,0)-1,0)"
    w["F215"] = was
    buf = io.BytesIO()
    wb.save(buf)
    now = openpyxl.load_workbook(io.BytesIO(MV._no_offset(buf.getvalue()))).active["F215"].value
    assert now == "=INDEX(F$222:F$227,MATCH($F$12,$C$223:$C$225,0)+MATCH($C215,$C$222:$C$227,0)-1+1)"
    w["F215"] = "=F222+1"
    buf = io.BytesIO()
    wb.save(buf)
    assert MV._no_offset(buf.getvalue()) == buf.getvalue()                         # nothing to change: left alone


@pytest.mark.parametrize("now, quote, missing", [
    ("$1,204mm", "Total debt was $1,204 million", False), ("$1.2bn", "Total debt was $1,204 million", False),
    ("4.1x", "Net leverage of 4.1 times", False), ("$1,402mm", "Total debt was $1,204 million", True),
    ("lower", "Total debt was $1,204 million", False), ("$5mm", "", False)])
def test_a_new_figure_must_be_in_its_quote(now, quote, missing):
    from engine import pitch_update as PU
    assert PU._not_quoted({"now": now, "sources": [{"quote": quote}]}) == missing


def test_an_equity_total_without_the_word_total_is_not_counted_twice():
    """Lamar: "Stockholders' equity" sat among the equity lines and the balance sheet was out by the whole equity."""
    from engine import sec_statements as SS, statements as T
    def lines(total):
        rows = [("Total liabilities", "subtotal", (500.0, 520.0)), ("Additional paid-in-capital", "equity", (300.0, 310.0)),
                ("Accumulated deficit", "retained_earnings", (-100.0, -90.0)),
                ("Non-controlling interest", "equity", (5.0, 6.0)), ("Stockholders\u2019 equity", "equity", total)]
        out = []
        for i, (n, r, v) in enumerate(rows):
            ln = T.Line(T.BS, n, r, dict(zip((2024, 2025), v)))
            ln.order = i
            out.append(ln)
        SS._equity_total(out)
        return out[-1]
    assert lines((205.0, 226.0)).role == "subtotal"          # with the minority's share
    assert lines((200.0, 220.0)).role == "subtotal"          # without it
    assert lines((40.0, 45.0)).role == "equity"              # a line of its own stays one


def _costs(rows, ltm_rev=1000.0):
    """rows: name -> (three years' cost, LTM cost, fitted share, is it on a trend) on revenue of 1,000 a year."""
    from types import SimpleNamespace as N
    from engine import model_fit as F
    cols = ["F", "G", "H"]
    items = [N(key="rev", kind="rev", hist=dict.fromkeys(cols, 1000.0), ltm=ltm_rev)]
    for n, (hist, ltm, share, trend) in rows.items():
        items.append(N(key=n, kind="cost", way="pct_revenue", hist={c: -v for c, v in zip(cols, hist)}, ltm=-ltm,
                       value=share, why="", trend=trend))
    f = N(cols=cols, is_items=items)
    F._costs_together(f)
    return {i.key: i.value for i in items[1:]}


def test_costs_move_to_their_latest_share_together():
    """HCA: salaries were held at their low latest share and other costs at an older, lower one: a margin never earned."""
    hca = _costs({"Salaries": ((454, 441, 435), 426, 0.426, True), "Other": ((198, 210, 209), 226, 0.209, False)})
    assert abs(hca["Other"] - 0.226) < 1e-9 and hca["Salaries"] == 0.426
    # a margin inside the recent range is left alone, and so is a company with no trend
    ok = _costs({"Salaries": ((454, 441, 435), 426, 0.426, True), "Other": ((198, 210, 209), 209, 0.209, False)})
    assert ok["Other"] == 0.209
    none = _costs({"Salaries": ((454, 441, 450), 426, 0.45, False), "Other": ((198, 210, 209), 226, 0.15, False)})
    assert none["Other"] == 0.15


def test_a_lines_side_of_the_balance_sheet_beats_a_word_in_its_name():
    """Charter's equipment loan was added to property and equipment, and the projected balance sheet drifted apart."""
    from engine import sec_statements as SS, statements as T
    rows = {"Equipment installment plan financing facility": ("ppe", "ncl", "debt"),
            "Customer equipment deposits": ("ppe", "cl", "other_liability"),
            "Notes receivable, net": ("debt", "nca", "other_asset"),
            "Property and equipment, net": ("ppe", "nca", "ppe"), "Long-term debt": ("debt", "ncl", "debt")}
    lines = [T.Line(T.BS, n, r[0], {2025: 1.0}) for n, r in rows.items()]
    SS._right_side(lines, {n: r[1] for n, r in rows.items()})
    assert {x.item: x.role for x in lines} == {n: r[2] for n, r in rows.items()}


def test_a_built_model_that_does_not_balance_is_named():
    import io
    import openpyxl
    from engine import model_values as V
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = V.FMI
    for r, row in ((5, ["Fiscal year", 2025, 2026, "LTM"]), (6, ["Fiscal year end date", 1, 2, 3]),
                   (9, ["Balance check", 0.4, -171953.8, 0])):
        for c, v in enumerate(row, 3):
            ws.cell(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    assert V.unbalanced(buf.getvalue()) == {2026: -171953.8}


@pytest.mark.parametrize("name,role", [
    ("Net losses (gains) on sales, consolidation and deconsolidation of facilities", "one_off"),
    ("Losses (gains) on sales of facilities", "one_off"), ("Gain on sale of business, net", "one_off"),
    ("Gains on sales of rental equipment", None), ("Sales of hospital supplies", None)])
def test_money_made_selling_hospitals_is_a_one_off(name, role):
    """Tenet's $2.9bn gain on hospitals sold in 2024 was counted in its Adj. EBITDA (6,978 against about 4,000)."""
    import re
    from engine import statements as T
    got = next((r for p, r in T.GUESS if re.search(p, name.lower())), None)
    assert (got == "one_off") == (role == "one_off"), got


def test_a_company_that_grew_since_its_year_end_is_said():
    from types import SimpleNamespace as N
    from engine import model_fit as F
    def f(assets, debt):
        return N(ltm_ok=True, bs_items=[N(kind="nca", tag="ppe", role="ppe", hist={"H": 154213.0}, ltm=assets),
                                        N(kind="ncl", tag="debt", role="debt", hist={"H": 94756.0}, ltm=debt)])
    assert F._grew_since(f(178465.0, 107052.0), "H")[0] == "Total assets"       # Charter
    assert F._grew_since(f(156000.0, 110000.0), "H")[0] == "Debt"
    assert F._grew_since(f(158000.0, 96000.0), "H") is None


def test_restructuring_kept_in_projected_costs_is_added_back_there_too():
    from engine import model_fit as MF
    rev = NS(kind="rev", hist={"F": 1000.0, "G": 1000.0, "H": 1000.0}, ltm=1000.0)
    f = NS(is_items=[rev], cols=["F", "G", "H"], ltm_ok=True, inside={"F": 10.0, "G": 30.0, "H": 25.0, MF.LTM: 40.0})
    assert MF._inside_share(f) == pytest.approx(0.025)
    f.inside[MF.LTM] = 5.0                                  # the program is ending: no more than its latest share
    assert MF._inside_share(f) == pytest.approx(0.005)
    del f.inside["F"]                                       # not every year: a one-off, not projected
    assert MF._inside_share(f) == 0.0


def test_added_years_do_not_compound_a_jumpy_line():
    from engine import model_loader as ML
    P = ML.Period
    m = ML.TeamModel.__new__(ML.TeamModel)
    m.scenario_name, m.warnings, m.periods = "Base case", [], [P("2029P", 2029, "P"), P("2030P", 2030, "P")]
    m.lines = {"current_debt": {}, "revolver": {}, "long_term_debt": {"2029P": 900.0, "2030P": 900.0},
               "cfo": {"2029P": 107.8, "2030P": 134.4}, "capex": {"2029P": 93.2, "2030P": 96.0},
               "free_cash_flow": {"2029P": 14.6, "2030P": 38.4}, "net_income": {"2029P": 10.0, "2030P": 30.0},
               "cash": {"2029P": 100.0, "2030P": 138.4}, "net_change_cash": {"2029P": 14.6, "2030P": 38.4}}
    ML.extend_to_year(m, 2032)
    fcf = m.lines["free_cash_flow"]
    assert fcf["2031P"] == pytest.approx(m.lines["cfo"]["2031P"] - m.lines["capex"]["2031P"]) and fcf["2031P"] < 75
    assert m.lines["net_income"]["2032P"] == pytest.approx(70.0)                 # +20 a year, not three times as much
    assert m.lines["cash"]["2031P"] == pytest.approx(138.4 + fcf["2031P"])


def test_a_table_row_is_not_a_company_and_old_leverage_is_not_todays():
    from engine import deck_report as DR, portfolio_credit as PC
    assert not DR._names_a_company("What matures | \u2014 | \u2014 | 40") and DR._names_a_company("XPO, Inc.")
    assert PC._period_pick({"2024A": 14.4, "2025A": None, "2026P": 15.0}) == "2026P"
    assert PC._period_pick({"2025A": 2.3, "2026P": 1.9}) == "2025A"


def test_no_payouts_are_not_said_to_take_more_than_debt_paydown():
    from engine import commentary as CM
    row = lambda p, lev: NS(period=p, cash_generated=100.0, debt_repaid=0.0, total=0.0, added_to_cash=100.0, left_after=100.0,
                            free_cash_flow=100.0, total_net_leverage=lev, rp_status="x")
    said = " ".join(CM.payout(NS(payout_rows=[row("2026P", 6.0), row("2027P", 5.0)])))
    assert "neither payouts nor debt paydown" in said and "take more cash" not in said


def test_the_apps_own_deck_gives_its_fccr_and_blanks_are_not_answers():
    from engine import deck_report as DR
    body = ("Test | Who | Limit | LTM | Base low | Downside low\nYour FCCR | CREDIT | > 1.50x base / > 1.25x downside | "
            "0.99x | 1.03x (2026P) | 0.83x (2027P)\nIndustry: [fill in]")
    deck = NS(titles=["Covenant Tests"], slides=lambda: [(1, "Covenant Tests", body)])
    figs, where = DR.figures_of(deck)
    assert figs["fccr"] == {"Base case": {"LTM": 0.99}} and where["fccr"] == 1
    assert "industry" not in DR.facts_of(deck)[0]


@pytest.mark.parametrize("revenue, fall", [((100, 110, 120, 130, 140), -0.05), ((100, 110, 108, 115, 120), -0.05),
                                           ((100, 110, 88, 95, 100), -0.2)])
def test_a_downturn_always_has_a_fall_in_revenue(revenue, fall):
    from engine import model_build as mb, questionnaire as Q
    cols = mb._cols([1] * 5)
    b = NS(rev_build=None, segments=[("Company", None, [0.02] * 5)], hist={"revenue": dict(zip(cols, revenue))},
           years=[f"{y}-12-31" for y in range(2021, 2026)], segment_why="", rev_long={}, cost_build=None)
    b.last_year = 2025
    ys = list(range(2026, 2031))
    q = next(x for x in Q._model_revenue(b, ys) if x.id == "model|down|rev_total")
    assert list(q.options[0].values.values())[0] == pytest.approx(fall, abs=1e-4)
