"""Odd but ordinary inputs: dates written other ways, damaged saved files, tickers SEC doesn't know."""
import datetime as dt
import io
import json
import threading

import openpyxl
import pytest

from engine import bond_math as bm
from engine import cache_files, fred
from engine import portfolio as P
from engine import portfolio_perf as PP
from engine import sec_facts as sf
from engine.model_loader import ModelFormatError, load_team_model

TODAY = dt.date(2026, 12, 20)
HEAD = "Company,Coupon,Maturity,Par,Price,Purchase price,Purchase date,Calls\n"


def test_dates_the_way_people_write_them():
    for text in ("2031-06-01", "6/1/2031", "6/1/31", "01-Jun-2031", "1-Jun-31", "June 1, 2031", "2031/06/01",
                 "6/1/2031 0:00", "2031-06-01T00:00:00"):
        assert P._date(text) == dt.date(2031, 6, 1), text
    assert P._date("soon") is None


def test_a_figure_that_cannot_be_read_is_said_not_dropped_quietly():
    ps, problems = P.read_sheet((HEAD + "Acme,7,sometime,nan,99,98,2025-01-01,\n").encode())
    assert ps[0].maturity is None and ps[0].par is None
    assert any('maturity "sometime"' in x for x in problems) and any('par held "nan"' in x for x in problems)


def test_call_schedule_without_percent_signs():
    mat = dt.date(2031, 6, 1)
    want = [(dt.date(2027, 6, 1), 103.563), (dt.date(2028, 6, 1), 100.0)]
    for text in ("2027: 103.563; 2028: 100", "6/1/2027 at 103.563, 6/1/2028 at par",
                 "103.563% on June 1, 2027; par on June 1, 2028"):
        assert bm.parse_calls(P._call_text(text), mat) == want, text
    kept = "2028-06-01 103.563%; 2029-06-01 101.781%"
    assert P._call_text(kept) == kept


def test_holdings_that_net_to_zero_do_not_stop_the_page():
    ps, _ = P.read_sheet((HEAD + "A,7,2031-06-01,-100000,99,98,2025-01-01,\nB,7,2031-06-01,100000,99,98,2025-01-01,\n")
                         .encode())
    v = P.value(ps, today=TODAY)
    s, perf = P.summary(v), PP.performance(v, TODAY)
    PP.recommendations(v, s, perf, {}, PP.diversification(s), TODAY)


def test_buying_more_of_a_bond_averages_the_price_paid():
    held = P.Position("Acme", cusip="X", coupon=7, maturity=dt.date(2031, 6, 1), par=100000, price=99,
                      purchase_price=90)
    more = P.Position("Acme", cusip="X", coupon=7, maturity=dt.date(2031, 6, 1), par=100000, price=99,
                      purchase_price=100)
    _, after = P.what_if([held], {}, more, today=TODAY)
    before = P.what_if([held], {}, None, today=TODAY)[0]
    assert abs(after.market_value - 2 * before.market_value) < 1
    assert abs(before.gain - 9000) < 1 and abs(after.gain - 8000) < 1        # 9 points on one half, -1 on the other


def test_price_file_from_excel():
    wb = openpyxl.Workbook()
    wb.active.append(["Date", "Price"])
    wb.active.append([dt.date(2026, 12, 1), 101.5])
    buf = io.BytesIO()
    wb.save(buf)
    pts = bm.read_price_file(buf.getvalue(), "prices.xlsx")
    assert [(p.day, p.price) for p in pts] == [("2026-12-01", 101.5)]


def test_a_ticker_sec_does_not_have_is_not_another_company():
    rows = [("CARG", "CarGurus, Inc.", 1), ("CVNA", "Carvana Co.", 2), ("KAR", "Car Parts Group, Inc.", 3),
            ("BRK-B", "Berkshire Hathaway Inc", 4), ("RXT", "Rackspace Technology, Inc.", 5)]
    assert sf.find("CAR", rows)                                  # a search box may offer look-alikes
    assert sf.match("CAR", "Avis Budget Group", rows) is None    # a holding must not become one
    assert sf.match("brk.b", "", rows)[2] == 4
    assert sf.match("", "Carvana", rows)[2] == 2
    assert sf.match("", "Rackspace", rows)[2] == 5


def test_a_damaged_saved_file_is_treated_as_missing(tmp_path):
    bad = tmp_path / "fred.json"
    bad.write_text('{"DGS5": {"sid"', encoding="utf-8")
    assert fred.load(["DGS5"], cache=bad, fetch=False) == {}
    assert cache_files.read(tmp_path / "none.json", {}) == {}


def test_saving_while_others_read_never_shows_half_a_file(tmp_path):
    path, bad, stop = tmp_path / "x.json", [], threading.Event()
    cache_files.write(path, "[" + "1," * 50000 + "1]")

    def reader():
        while not stop.is_set():
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except OSError:
                pass                                  # Windows may refuse to open it mid-swap: treated as missing
            except ValueError:
                bad.append(1)
    t = threading.Thread(target=reader)
    t.start()
    for _ in range(20):
        try:
            cache_files.write(path, "[" + "2," * 50000 + "2]")
        except OSError:
            pass                                      # Windows may refuse while it is read: the old copy stays
    stop.set()
    t.join()
    assert not list(tmp_path.glob("*.tmp"))
    assert cache_files.read(path) is not None
    assert not bad


def test_a_file_that_is_not_excel_is_explained_not_a_crash():
    ps, problems = P.read_sheet(b"not a workbook", "holdings.xlsx")
    assert ps == [] and "could not be read" in problems[0]
    for bad in (b"", b"not a workbook"):
        with pytest.raises(ModelFormatError, match="could not be opened"):
            load_team_model(io.BytesIO(bad), "model.xlsx")


def _facts(**tags):
    from engine import sec_facts
    row = lambda v: [{"start": "2025-01-01", "end": "2025-12-31", "val": v, "form": "10-K", "fp": "FY",
                      "filed": "2026-02-20", "accn": "1"}]
    return sec_facts.Facts({"entityName": "Acme", "cik": 1, "facts": {"us-gaap": {
        t: {"units": {"USD": row(v)}} for t, v in tags.items()}}})


def test_revenue_is_the_total_not_a_part_of_it():
    contract = "RevenueFromContractWithCustomerExcludingAssessedTax"
    pick = lambda f: f.annual(["Revenues", contract], "2025-12-31").value
    assert pick(_facts(Revenues=133e6, **{contract: 979e6})) == 979e6      # Verra Mobility: a part tagged Revenues
    assert pick(_facts(Revenues=1100e6, **{contract: 979e6})) == 1100e6    # leases on top of contracts: the total
    assert pick(_facts(Revenues=900e6, **{contract: 979e6})) == 900e6      # hedging losses taken off


def test_a_year_restated_after_a_spin_off_keeps_the_new_total():
    from engine import sec_facts
    contract = "RevenueFromContractWithCustomerExcludingAssessedTax"
    row = lambda v, accn, filed: {"start": "2025-01-01", "end": "2025-12-31", "val": v, "form": "10-K", "fp": "FY",
                                  "filed": filed, "accn": accn}
    f = sec_facts.Facts({"entityName": "Acme", "cik": 1, "facts": {"us-gaap": {
        contract: {"units": {"USD": [row(12.8e9, "1", "2026-02-20")]}},
        "Revenues": {"units": {"USD": [row(12.8e9, "1", "2026-02-20"), row(7.2e9, "2", "2027-02-20")]}}}}})
    assert f.annual(["Revenues", contract], "2025-12-31").value == 7.2e9


def test_a_company_with_no_tagged_revenue_gets_a_plain_message():
    from engine import model_build
    with pytest.raises(ValueError, match="no revenue"):
        model_build.gather(_facts(NetIncomeLoss=5e6))
