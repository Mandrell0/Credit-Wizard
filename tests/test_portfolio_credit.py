"""Each holding's expected loss, FCCR and leverage: read from the holdings sheet, the team's underwriting model or
the pitch deck, with where each came from. Nothing is calculated, and nothing is ever made up for real holdings."""
import io
from pathlib import Path

import openpyxl
from streamlit.testing.v1 import AppTest

from deck_samples import make_pdf, make_pptx
from engine import portfolio as P
from engine import portfolio_credit as PC
from test_app import APP
from test_portfolio import SHEET
from test_portfolio_app import page

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"

CREDIT_SHEET = (
    "Company,Ticker,CUSIP,Bond,Coupon (%),Maturity,Par held ($),Expected loss (% of par),FCCR (x),Leverage (x)\n"
    "Acme Freight,ACME,00000AAA1,7.125% notes due 2031,7.125,2031-06-01,400000,1.2%,2.8x,3.4x\n"
    "Beta Retail,BETA,11111BBB2,5.75% notes due 2029,5.75,2029-06-30,300000,150 bp,1.3,\n"
    "Gamma Chem,GAMA,,8% notes due 2032,8,2032-03-15,100000,,,\n"
    "Delta Oil,DLTA,,9% notes due 2030,9,2030-03-15,100000,250%,lots,4.1 X\n")


def test_the_sheet_reads_expected_loss_fccr_and_leverage_with_their_source():
    held, problems = P.read_sheet(CREDIT_SHEET.encode(), "holdings.csv")
    a, b, g, d = held
    assert a.credit["expected_loss"].value == 1.2 and a.credit["fccr"].value == 2.8
    assert a.credit["leverage"].value == 3.4 and a.credit["fccr"].source == P.SHEET
    assert b.credit["expected_loss"].value == 1.5 and b.credit["fccr"].value == 1.3 and "leverage" not in b.credit
    assert g.credit == {}                                          # empty cells stay empty: nothing guessed
    assert d.credit == {"leverage": P.Figure(4.1, P.SHEET)}
    assert any("expected loss of 250% of par" in p for p in problems)
    assert any('couldn\'t read the FCCR "lots"' in p for p in problems)
    assert not any("par held" in p for p in problems)              # "% of par" is not the par column


def test_old_sheets_without_the_columns_still_read():
    held, _ = P.read_sheet(SHEET.encode(), "holdings.csv")
    assert [h.credit for h in held] == [{}, {}, {}] and held[0].par == 400000


def test_a_decimal_expected_loss_and_excel_percent_cells():
    held, _ = P.read_sheet(b"Company,Expected loss (decimal),Par held\nA,0.012,100\n", "h.csv")
    assert held[0].credit["expected_loss"].value == 1.2
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Company", "Coupon (%)", "Expected loss", "FCCR", "Leverage"])
    ws.append(["Acme Freight", 0.07125, 0.009, 3.1, 2.2])
    ws["B2"].number_format = "0.000%"
    ws["C2"].number_format = "0.0%"
    buf = io.BytesIO()
    wb.save(buf)
    held, _ = P.read_sheet(buf.getvalue(), "h.xlsx")
    assert abs(held[0].credit["expected_loss"].value - 0.9) < 1e-9 and abs(held[0].coupon - 7.125) < 1e-9
    assert held[0].credit["fccr"].value == 3.1 and held[0].credit["leverage"].value == 2.2


def test_the_template_has_the_three_columns():
    head = P.template_csv().decode().splitlines()[0]
    for col in ("Expected loss (% of par)", "FCCR (x)", "Leverage (x)"):
        assert col in head


def test_the_model_gives_ltm_fccr_and_debt_to_ebitda():
    r = PC.read_file(MODEL.read_bytes(), MODEL.name)
    assert not r.problem and r.company.startswith("XPO")
    assert abs(r.figures["fccr"].value - 4.58) < 0.01                    # Output tab, LTM
    assert abs(r.figures["leverage"].value - 2.19) < 0.01                # Debt / Adj. EBITDA, LTM
    assert "LTM" in r.figures["fccr"].source and MODEL.name in r.figures["fccr"].source
    assert "expected_loss" not in r.figures


def test_the_deck_gives_fccr_net_leverage_and_expected_loss():
    for data, name, unit in ((make_pptx(), "Acme_pitch.pptx", "slide"), (make_pdf(), "acme deck.pdf", "page")):
        r = PC.read_file(data, name)
        assert r.figures["fccr"].value == 2.9 and r.figures["leverage"].value == 3.1      # first column, base case
        assert r.figures["expected_loss"].value == 0.8
        assert f"{unit} " in r.figures["fccr"].source and "net debt" in r.figures["leverage"].source


def test_files_fill_only_what_the_sheet_leaves_empty_and_say_which_holding():
    held, _ = P.read_sheet(CREDIT_SHEET.encode(), "holdings.csv")
    held.append(P.Position("XPO", "XPO"))
    reads = [PC.read_file(make_pptx(), "Acme_pitch.pptx"), PC.read_file(MODEL.read_bytes(), MODEL.name),
             PC.Read("mystery.xlsx", figures={"fccr": P.Figure(9.0, "x")}), PC.Read("bad.pptx", problem="broken")]
    out, notes = PC.fill(held, reads)
    acme, xpo = out[0], out[4]
    assert acme.credit["fccr"].value == 2.8 and acme.credit["fccr"].source == P.SHEET       # the sheet wins
    assert abs(xpo.credit["fccr"].value - 4.58) < 0.01 and "model" in xpo.credit["fccr"].source
    assert held[4].credit == {}                                      # the inputs aren't changed in place
    text = " ".join(notes)
    assert "→ XPO: used its FCCR, leverage" in text and "Acme Freight: nothing new" in text
    assert "mystery.xlsx: not used" in text and "bad.pptx: broken" in text


def test_a_file_that_fits_two_holdings_is_not_used():
    held = [P.Position("United Rentals", "URI"), P.Position("United Airlines", "UAL")]
    i, why = PC.match(held, PC.Read("united.xlsx", company="United Holdings"))
    assert i is None and "more than one holding" in why
    assert PC.match(held, PC.Read("URI_model.xlsx"))[0] == 0


def test_the_example_portfolio_has_labelled_made_up_figures():
    held, problems = P.read_sheet(P.example_sheet(), P.EXAMPLE_SHEET.name)
    assert not problems and len(held) == 20
    assert all(set(h.credit) == set(PC.FIELDS) for h in held)
    marked = PC.mark_example(held)
    assert all(f.made_up and f.source == PC.EXAMPLE_SOURCE for h in marked for f in h.credit.values())
    assert not any(f.made_up for h in held for f in h.credit.values())


def _open(monkeypatch, **state):
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def test_every_bond_extends_with_the_three_columns_only_when_asked(monkeypatch):
    at = _open(monkeypatch, pf_sheet_given=(CREDIT_SHEET.encode(), "holdings.csv"),
               pf_credit_given=[(MODEL.read_bytes(), "GAMA_model.xlsx")])
    toggle = at.toggle(key="pf_credit_cols")
    assert toggle.value is False and toggle.label.startswith("Show expected loss, FCCR and leverage")
    text = page(at)
    assert "Expected Loss, FCCR and Leverage" not in text                     # no separate table any more
    assert "Debt / EBITDA (a pitch deck" not in text and "2.80x" not in text and "Source: holdings sheet" not in text  # as it was
    assert "GAMA_model.xlsx → Gamma Chem: used its FCCR, leverage" in text
    toggle.set_value(True).run()
    assert not at.exception, at.exception
    text = page(at)
    for bit in ("Expected loss", "Debt / EBITDA (a pitch deck", "1.20%", "2.80x", "3.40x", "4.58x", "Not given",
                "Source: holdings sheet", "Expected loss (% of par)"):
        assert bit in text, bit
    assert text.index("Industry</th>") < text.index("Debt / EBITDA (a pitch deck")   # right of the old columns


def test_the_example_shows_made_up_figures_with_a_mark(monkeypatch):
    at = _open(monkeypatch, pf_example=True, pf_credit_cols=True)
    text = page(at)
    assert "0.90% †" in text and "3.40x †" in text and "Example figure, made up" in text
