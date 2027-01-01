"""The portfolio function's engine: the holdings sheet, the schedule of quarterly releases and the portfolio's
figures. SEC is never called: the filings are made up."""
import datetime as dt
import io
import json

import pytest

from engine import portfolio as P
from engine.sec_filings import Filing

SHEET = (
    "Company,Ticker,CUSIP,Bond,Coupon (%),Maturity,Par held ($),Purchase price,Purchase date,Price now,Rating,"
    "Industry,Analyst,Call schedule,Confirmed earnings date\n"
    "Example Co.,EXMP,123456AB7,6.500% Senior Notes due 2030,6.5,2030-06-15,250000,99.25,2026-10-15,,BB,Industrials,"
    "First Last,,\n"
    "Acme Freight,ACME,00000AAA1,7.125% notes due 2031,7.125,2031-06-01,400000,101,2026-10-15,98,BB+,Transport,"
    "A. Analyst,2026 103.563%; 2027 101.781%; 2028 100%,2027-02-05\n"
    "Beta Retail,BETA,11111BBB2,5.75% notes due 2029,,06/30/2029,300000,95,10/01/2026,,B,Retail,B. Analyst,,\n"
    "Gamma Chem,GAMA,,8% notes due 2032,8,2032-03-15,,100,,,CCC+,Chemicals,,,\n")


def test_the_sheet_reads_each_holding_and_lists_what_is_missing():
    held, problems = P.read_sheet(SHEET.encode(), "holdings.csv")
    assert [h.company for h in held] == ["Acme Freight", "Beta Retail", "Gamma Chem"]   # the example row is skipped
    a, b, g = held
    assert a.coupon == 7.125 and a.maturity == dt.date(2031, 6, 1) and a.par == 400000 and a.price == 98
    assert a.confirmed == dt.date(2027, 2, 5) and a.calls.startswith("2026")
    assert b.coupon == 5.75 and b.maturity == dt.date(2029, 6, 30) and b.purchase_date == dt.date(2026, 10, 1)
    assert g.par is None
    assert problems == ["Row 5 (Gamma Chem): no par held, so its value and yield can't be worked out."]


def test_the_sheet_reads_an_excel_file_with_other_header_words():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["CREDIT holdings, Dec 2026"])
    ws.append(["Issuer", "Symbol", "CUSIP", "Security", "Coupon", "Maturity", "Face amount", "Cost", "Sector"])
    ws.append(["Acme Freight", "acme", "00000aaa1", "7.125% notes", 0.07125, dt.datetime(2031, 6, 1), 400000, 101,
               "Transport"])
    buf = io.BytesIO()
    wb.save(buf)
    held, problems = P.read_sheet(buf.getvalue(), "holdings.xlsx")
    assert len(held) == 1 and problems == []
    h = held[0]
    assert (h.ticker, h.cusip, h.coupon, h.maturity, h.par, h.purchase_price, h.industry) == \
        ("ACME", "00000AAA1", 7.125, dt.date(2031, 6, 1), 400000, 101, "Transport")


def test_a_sheet_without_a_company_column_says_so():
    assert P.read_sheet(b"Ticker,CUSIP\nACME,1\n", "x.csv") == \
        ([], ["The sheet needs a Company column (download the template to see the columns)."])
    assert P.read_sheet(P.template_csv(), "t.csv")[0] == []          # the template's example row is not a holding


# ------------------------------------------------------------------ the schedule

def _f(form, filed, period="", items=""):
    return Filing(form, (form + filed).replace("-", "").replace("/", ""), period, filed, "m.htm", items)


HISTORY = [_f("10-Q", "2026-10-30", "2026-09-30"), _f("8-K", "2026-10-29", items="2.02,9.01"),
           _f("10-Q", "2026-07-31", "2026-06-30"), _f("8-K", "2026-07-30", items="2.02,9.01"),
           _f("10-Q", "2026-05-01", "2026-03-31"), _f("8-K", "2026-04-30", items="2.02,9.01"),
           _f("10-K", "2026-02-10", "2025-12-31"), _f("8-K", "2026-02-05", items="2.02,9.01"),
           _f("10-Q", "2025-10-31", "2025-09-30"), _f("8-K", "2025-10-30", items="2.02,9.01")]
INFO = P.Company(1, "Large accelerated filer", "1231")


def test_the_next_release_is_the_10k_estimated_52_weeks_after_last_year():
    r = P.next_release(HISTORY, INFO, "Acme", "ACME", today=dt.date(2026, 12, 20))
    assert r.period_end == dt.date(2026, 12, 31) and r.form == "10-K"
    assert r.earnings.status == "estimated" and r.earnings.day == dt.date(2027, 2, 4)   # 2026-02-05 + 364 days
    assert r.earnings.day.weekday() == dt.date(2026, 2, 5).weekday()
    assert r.filing.status == "estimated" and r.filing.day == dt.date(2027, 2, 9)
    assert r.deadline == dt.date(2027, 3, 1)                       # 60 days after Dec 31, a Monday
    assert r.notes == []


def test_a_confirmed_date_wins_over_the_estimate_and_a_filed_one_over_both():
    r = P.next_release(HISTORY, INFO, today=dt.date(2026, 12, 20), confirmed=dt.date(2027, 2, 6))
    assert r.earnings.status == "confirmed" and r.earnings.day == dt.date(2027, 2, 6)
    filed = [_f("8-K", "2027-02-03", items="2.02,9.01")] + HISTORY
    r = P.next_release(filed, INFO, today=dt.date(2027, 2, 4), confirmed=dt.date(2027, 2, 6))
    assert r.earnings.status == "filed" and r.earnings.day == dt.date(2027, 2, 3)


def test_a_mid_year_quarter_is_a_10q_and_a_late_filing_is_flagged():
    hist = [f for f in HISTORY if f.filed < "2026-07-01"]          # last on file: the March quarter
    r = P.next_release(hist, P.Company(1, "", "1231"), today=dt.date(2026, 9, 1))
    assert r.form == "10-Q" and r.period_end == dt.date(2026, 6, 30)
    assert r.deadline == dt.date(2026, 8, 14)                       # 45 days: no category listed
    assert any("Past SEC's 10-Q deadline" in n for n in r.notes)
    assert any("no filer category" in n for n in r.notes)


def test_the_calendar_marks_estimates():
    r = P.next_release(HISTORY, INFO, "Acme", "ACME", today=dt.date(2026, 12, 20))
    ics = P.calendar_ics([r], stamp=dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)).decode()
    assert ics.startswith("BEGIN:VCALENDAR") and ics.count("BEGIN:VEVENT") == 2
    assert "SUMMARY:ACME earnings release and call (estimated)" in ics
    assert "DTSTART;VALUE=DATE:20270204" in ics


def test_no_filings_says_so():
    r = P.next_release([], INFO, "Acme")
    assert r.period_end is None and "SEC lists no 10-Q or 10-K" in r.notes[0]


# ------------------------------------------------------------------ the figures

TODAY = dt.date(2026, 12, 20)


def _held():
    held, _ = P.read_sheet(SHEET.encode(), "h.csv")
    return held


def test_each_bond_is_valued_with_its_yield_duration_and_weight():
    v = P.value(_held(), {"11111BBB": 97.0}, TODAY)
    a, b, g = v
    assert a.price_source == "sheet" and a.price == 98
    assert a.ytw == pytest.approx(a.ytm, abs=0.01) and a.ytm > 7.125            # below par: yields above coupon
    assert a.market_value == pytest.approx(400000 * (98 + a.accrued) / 100)
    assert a.gain == pytest.approx(400000 * (98 - 101) / 100)
    assert b.price_source == P.DATED and b.price == 97
    assert g.market_value is None and g.weight is None
    assert a.weight + b.weight == pytest.approx(1.0)
    assert a.dv01 == pytest.approx(a.market_value * a.duration / 10000)


def test_the_summary_adds_up_and_flags_concentration_and_the_mandate():
    s = P.summary(P.value(_held(), {}, TODAY))
    v = P.value(_held(), {}, TODAY)
    assert s.market_value == pytest.approx(sum(x.market_value for x in v if x.market_value))
    assert s.shock_up == pytest.approx(-s.dv01 * 100)
    assert set(s.by_rating) == {"BB", "B"} and sum(s.by_rating.values()) == pytest.approx(1.0)
    assert list(s.ladder) == [2029, 2031]
    flags = " ".join(s.flags)
    assert "Gamma Chem: 8% notes due 2032 is rated CCC+, outside the fund's B to BBB range" in flags
    assert "Beta Retail: 5.75% notes due 2029 has no price now: valued at its purchase price" in flags
    assert "2 companies are above the maximum for one company (6.25% of the bonds)" in flags and "Acme Freight (" in flags     # no Treasuries or cash given
    assert "maximum for one industry" in flags
    assert s.missing == ["Gamma Chem: 8% notes due 2032: no par held, so it is left out of the totals"]


def test_a_trade_on_paper_moves_the_portfolio():
    held = _held()
    buy = P.Position("Delta Energy", "DELT", bond="9% notes due 2030", coupon=9.0, maturity=dt.date(2030, 1, 15),
                     par=300000, price=100.0, rating="B+", industry="Energy")
    before, after = P.what_if(held, {1: 300000}, buy, {}, TODAY)         # sell all of Beta Retail
    assert "Beta Retail" not in after.by_issuer and "Delta Energy" in after.by_issuer
    assert after.ytw > before.ytw                                        # a 9% bond at par for a 5.75% one at 95
    assert after.count == before.count
    same, _ = P.what_if(held, {}, None, {}, TODAY)
    assert same.market_value == pytest.approx(before.market_value)


def test_a_sheet_in_the_teams_own_words_is_read():
    """Headers as a Bloomberg export or a broker sheet has them (Px, S&P, Cpn, Face, Cost), Moody's ratings, a bond
    that has matured and a line with no par held."""
    import datetime as dt
    from engine import portfolio_perf as F
    sheet = ("Issuer,Ticker,CUSIP,Security,Cpn,Maturity Date,Face,Cost,Trade Date,Px,S&P,Sector\n"
             "Carnival Corp,CCL,143658BR2,6% Senior Notes due 2029,6.000%,05/01/2029,\"$250,000\",98.25,3/15/2026,"
             "101.5,BB+/Ba1,Consumer\n"
             "Moody Only Inc,MOO,000000MOO,6.5% Notes due 2031,6.5,2031-03-15,100000,100,2026-03-15,101,Ba2,TMT\n"
             "Matured Co,MAT,000000MAT,5% Notes due 2026,5,2026-06-01,100000,100,2025-01-02,100,bb,Industrials\n"
             "Tiny Position,TNY,000000TNY,7% Notes due 2030,7,2030-08-01,0,100,2026-08-01,100,B+,Energy\n")
    positions, problems = P.read_sheet(sheet.encode(), "export.csv")
    ccl, moo, mat, tiny = positions
    assert ccl.price == 101.5 and ccl.purchase_price == 98.25 and ccl.par == 250000 and ccl.rating == "BB+/Ba1"
    assert moo.rating == "Ba2" and P.bucket(moo.rating) == "BB" and mat.rating == "BB"
    assert [P.notch(r) for r in ("Ba2", "B3", "Baa3", "Caa1", "BB-")] == [P.SCALE.index(x) for x in
                                                                         ("BB", "B-", "BBB-", "CCC+", "BB-")]
    today = dt.date(2026, 12, 20)
    v = P.value(positions, {}, today)
    assert v[2].market_value is None and "matured" in v[2].problem          # repaid: not in the portfolio's value
    assert P.summary(v).market_value == pytest.approx(sum(x.market_value for x in v if x.market_value))
    perfs = F.performance(v, today)
    assert perfs[2].total_return is None                                     # no coupons after maturity
    best, worst = F.best_worst(perfs)
    assert "Tiny" not in worst.label and "Tiny" not in best.label           # no par held: not a holding


def test_a_sheet_from_a_european_excel_and_a_plain_price_column():
    from engine import portfolio as PF
    raw = ("Company;Ticker;CUSIP;Coupon;Maturity;Par;Purchase price;Purchase date;Price\n"
           "XPO;XPO;98379KAB8;7,125;2031-06-01;100.000;104,50;2026-01-15;105,25\n").encode()
    p = PF.read_sheet(raw, "h.csv")[0][0]
    assert (p.coupon, p.par, p.purchase_price, p.price) == (7.125, 100000.0, 104.5, 105.25)
    p = PF.read_sheet(b'Company,Coupon,Par,Price\nXPO,7.125,"100,000",105.25\n', "h.csv")[0][0]
    assert p.price == 105.25 and p.par == 100000.0             # "Price" alone is today's price
    p = PF.read_sheet(b"Company,Coupon,Par,Market value\nXPO,7.125,100000,105250\n", "h.csv")[0][0]
    assert p.price is None                                      # a market value is never read as a price


def _dated(rows, name="holdings.csv"):
    return P.sheet_prices("\n".join(rows).encode(), name)


def test_the_sheet_carries_prices_by_date():
    rows = ["Company,CUSIP,Purchase price,Purchase date,Price now,2026-10-30,Price 11/30/2026",
            "Acme,00000AAA1,101,2026-10-15,98,99.5,97.25", "Beta,,95,2026-10-01,,96,", "Gamma,22222CCC3,90,2026-10-01,,abc,n/a"]
    pts, problems = _dated(rows)
    assert [(p.cusip, p.day, p.price) for p in pts] == [("00000AAA1", "2026-10-30", 99.5), ("00000AAA1", "2026-11-30", 97.25)]
    assert len(problems) == 2 and "no CUSIP" in problems[0] and "abc" in problems[1]
    held, _ = P.read_sheet("\n".join(rows).encode())
    assert held[0].price == 98 and held[0].purchase_price == 101 and held[1].price is None      # never read as Price now


def test_an_excel_sheet_carries_prices_by_date_and_a_prices_sheet():
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(["Company", "CUSIP", dt.datetime(2026, 11, 30)])
    wb.active.append(["Acme", "00000AAA1", 97.25])
    ws = wb.create_sheet("Prices")
    for r in (["CUSIP", "Date", "Price"], ["00000AAA1", dt.datetime(2026, 12, 18), 96.5]):
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    pts, problems = P.sheet_prices(buf.getvalue(), "h.xlsx")
    assert [(p.day, p.price) for p in pts] == [("2026-11-30", 97.25), ("2026-12-18", 96.5)] and not problems


def test_the_template_shows_a_column_per_date_and_reads_back():
    raw = P.template_csv(dt.date(2026, 12, 24))
    assert b"2026-09-30,2026-10-31,2026-11-30" in raw
    mine = raw.replace(b"Example Co.", b"Mine Co.")
    assert P.read_sheet(mine)[1] == [] and [p.price for p in P.sheet_prices(mine)[0]] == [98.75, 99.5, 100.25]
