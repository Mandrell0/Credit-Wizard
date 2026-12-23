"""Each company's own fiscal quarters, the earnings date sources (announced on SEC, Alpha Vantage's calendar), the
call status of each bond, and annualized returns. SEC and Alpha Vantage are never called: their answers are made up
in the shapes they really have."""
import datetime as dt
import json

import pytest

from engine import bond_math as bm
from engine import earnings_calendar as EC
from engine import portfolio as P
from engine import portfolio_perf as perf
from engine.sec_filings import Filing

D = dt.date


def _f(form, filed, period="", items="", primary="m.htm"):
    return Filing(form, (form + filed + period).replace("-", "").replace("/", ""), period, filed, primary, items)


def _hist(periods: list) -> list:
    """(form, period end, filed) -> filings, each with its results 8-K the day before the 10-Q / 10-K."""
    out = []
    for form, end, filed in periods:
        out.append(_f(form, filed, end))
        out.append(_f("8-K", (D.fromisoformat(filed) - dt.timedelta(days=1)).isoformat(), items="2.02,9.01"))
    return out


# ------------------------------------------------------------------ fiscal calendars

def test_a_calendar_year_company_reports_its_december_quarter_as_the_10k():
    hist = _hist([("10-Q", "2026-09-30", "2026-10-30"), ("10-Q", "2026-06-30", "2026-07-31"),
                  ("10-Q", "2026-03-31", "2026-05-01"), ("10-K", "2025-12-31", "2026-02-10"),
                  ("10-Q", "2025-09-30", "2025-10-31")])
    r = P.next_release(hist, P.Company(1, "Large accelerated filer", "1231"), today=D(2026, 12, 20))
    assert r.period_end == D(2026, 12, 31) and r.form == "10-K" and r.fiscal == "Fiscal Q4 2026"
    assert r.quarter == "Fiscal Q4 2026, ends 2026-12-31"


def test_a_september_year_end_on_month_ends_shows_the_december_quarter_as_fiscal_q1():
    # like Post Holdings: fiscal year ends September 30, quarters end on month ends
    hist = _hist([("10-K", "2026-09-30", "2026-11-14"), ("10-Q", "2026-06-30", "2026-08-07"),
                  ("10-Q", "2026-03-31", "2026-05-08"), ("10-Q", "2025-12-31", "2026-02-06"),
                  ("10-K", "2025-09-30", "2025-11-14")])
    r = P.next_release(hist, P.Company(1, "Large accelerated filer", "0930"), today=D(2026, 12, 20))
    assert r.period_end == D(2026, 12, 31) and r.form == "10-Q" and r.fiscal == "Fiscal Q1 2027"


def test_a_52_53_week_company_ends_its_quarter_on_a_saturday_not_december_31():
    # like Performance Food Group: years end on the Saturday nearest June 30
    hist = _hist([("10-Q", "2026-09-26", "2026-11-04"), ("10-K", "2026-06-27", "2026-08-12"),
                  ("10-Q", "2026-03-28", "2026-05-06"), ("10-Q", "2025-12-27", "2026-02-04"),
                  ("10-Q", "2025-09-27", "2025-11-05"), ("10-K", "2025-06-28", "2025-08-13")])
    r = P.next_release(hist, P.Company(1, "Large accelerated filer", "0627"), today=D(2026, 12, 20))
    assert r.period_end == D(2026, 12, 26) and r.period_end.weekday() == 5
    assert r.form == "10-Q" and r.fiscal == "Fiscal Q2 2027"
    assert "52 weeks" in r.period_basis


def test_a_year_ending_on_the_saturday_nearest_december_31_can_end_in_january():
    # like US Foods: fiscal 2026 ends on January 2, 2027 and is named for 2026
    hist = _hist([("10-Q", "2026-10-03", "2026-11-06"), ("10-Q", "2026-07-04", "2026-08-07"),
                  ("10-Q", "2026-04-04", "2026-05-08"), ("10-K", "2026-01-03", "2026-02-18"),
                  ("10-Q", "2025-09-27", "2025-11-07"), ("10-K", "2024-12-28", "2025-02-19")])
    r = P.next_release(hist, P.Company(1, "Large accelerated filer", "0103"), today=D(2026, 12, 20))
    assert r.period_end == D(2027, 1, 2) and r.form == "10-K" and r.fiscal == "Fiscal Q4 2026"


def test_a_53rd_week_is_added_when_the_year_end_rule_says_so():
    # like Gen Digital: years end on the Friday closest to March 31; fiscal 2026 ended April 3, 2026 (53 weeks)
    recent = [("10-Q", "2025-12-26", "2026-02-04"), ("10-Q", "2025-09-26", "2025-11-05"),
              ("10-Q", "2025-06-27", "2025-08-06"), ("10-K", "2025-03-28", "2025-05-15"),
              ("10-Q", "2024-12-27", "2025-02-05"), ("10-K", "2024-03-29", "2024-05-16")]
    # two year ends fit both "Friday nearest March 31" and "last Friday of March": 52 weeks, with the caveat
    r = P.next_release(_hist(recent), P.Company(1, "Large accelerated filer", "0328"), today=D(2026, 3, 1))
    assert r.period_end == D(2026, 3, 27) and "53rd week" in r.period_basis
    # an older year end (April 1, 2022) settles the rule: the year has a 53rd week
    r = P.next_release(_hist(recent + [("10-K", "2023-03-31", "2023-05-18"), ("10-K", "2022-04-01", "2022-05-19")]),
                       P.Company(1, "Large accelerated filer", "0328"), today=D(2026, 3, 1))
    assert r.period_end == D(2026, 4, 3) and r.form == "10-K"           # 14 weeks after December 26
    assert "has a 53rd week" in r.period_basis and r.fiscal == "Fiscal Q4 2026"


def test_a_last_saturday_of_december_year_follows_its_own_rule():
    # like Charles River: years end on the last Saturday of December
    hist = _hist([("10-Q", "2026-09-26", "2026-11-05"), ("10-Q", "2026-06-27", "2026-08-06"),
                  ("10-Q", "2026-03-28", "2026-05-07"), ("10-K", "2025-12-27", "2026-02-18"),
                  ("10-Q", "2025-09-27", "2025-11-06"), ("10-K", "2024-12-28", "2025-02-19")])
    r = P.next_release(hist, P.Company(1, "Large accelerated filer", "1227"), today=D(2026, 12, 20))
    assert r.period_end == D(2026, 12, 26) and r.form == "10-K"


def test_saturday_quarters_with_a_september_30_year_end():
    # like TransDigm: the year ends September 30, the quarters in between on Saturdays
    hist = _hist([("10-K", "2026-09-30", "2026-11-10"), ("10-Q", "2026-06-27", "2026-08-07"),
                  ("10-Q", "2026-03-28", "2026-05-08"), ("10-Q", "2025-12-27", "2026-02-06"),
                  ("10-K", "2025-09-30", "2025-11-12")])
    r = P.next_release(hist, P.Company(1, "Large accelerated filer", "0930"), today=D(2026, 12, 20))
    assert r.period_end == D(2026, 12, 26) and r.form == "10-Q" and r.fiscal == "Fiscal Q1 2027"


# ------------------------------------------------------------------ earnings date sources

CAL_HIST = _hist([("10-Q", "2026-09-30", "2026-10-30"), ("10-Q", "2026-06-30", "2026-07-31"),
                  ("10-Q", "2026-03-31", "2026-05-01"), ("10-K", "2025-12-31", "2026-02-10"),
                  ("10-Q", "2025-09-30", "2025-10-31")])
INFO = P.Company(1, "Large accelerated filer", "1231", "https://investors.acme.com")


def test_the_sources_rank_typed_then_announced_then_alpha_vantage_then_the_estimate():
    today = D(2026, 12, 20)
    est = P.next_release(CAL_HIST, INFO, today=today)
    assert est.earnings.status == "estimated" and est.earnings.day == D(2027, 2, 8)      # 2026-02-09 + 364
    exp = P.next_release(CAL_HIST, INFO, today=today, expected=D(2027, 2, 4))
    assert exp.earnings.status == "expected" and exp.earnings.day == D(2027, 2, 4)
    assert "Alpha Vantage's expected date" in exp.earnings.show()
    ann = P.Dated(D(2027, 2, 5), "announced", "the company's announcement", "https://www.sec.gov/x")
    got = P.next_release(CAL_HIST, INFO, today=today, announced=ann, expected=D(2027, 2, 4))
    assert got.earnings.status == "announced" and got.earnings.day == D(2027, 2, 5)
    assert "confirmed: company announcement, SEC" in got.earnings.show()
    typed = P.next_release(CAL_HIST, INFO, today=today, confirmed=D(2027, 2, 6), announced=ann,
                           expected=D(2027, 2, 4))
    assert typed.earnings.status == "confirmed" and typed.earnings.day == D(2027, 2, 6)


def test_an_alpha_vantage_date_for_another_quarter_is_ignored():
    r = P.next_release(CAL_HIST, INFO, today=D(2026, 12, 20), expected=D(2026, 11, 1))   # before the quarter ends
    assert r.earnings.status == "estimated"


ANNOUNCEMENT = ("Acme Freight Inc. (NYSE: ACME) will release its fourth quarter and full year 2026 results before the "
                "market opens on Thursday, February 5, 2027, and will host a conference call that morning at 8:30 "
                "a.m. Eastern Time. The company's 2025 annual meeting was held on May 14, 2026.")


def test_an_announcement_8k_gives_the_date_and_its_link():
    assert P.find_announced(ANNOUNCEMENT, D(2026, 12, 31), D(2027, 3, 31)) == D(2027, 2, 5)
    assert P.find_announced("The board met on January 20, 2027 to review dividends.", D(2026, 12, 31),
                            D(2027, 3, 31)) is None
    fs = CAL_HIST + [_f("8-K", "2027-01-14", items="7.01,9.01", primary="acme8k.htm"),
                     _f("8-K", "2027-01-05", items="5.02")]
    seen = []

    def read(f):
        seen.append(f.items)
        return ANNOUNCEMENT
    got = P.announced_date(1, fs, D(2026, 12, 31), D(2027, 3, 1), D(2027, 1, 20), read=read)
    assert got.day == D(2027, 2, 5) and got.status == "announced"
    assert got.link == "https://www.sec.gov/Archives/edgar/data/1/" + fs[-2].acc + "/acme8k.htm"
    assert seen == ["7.01,9.01"]                                    # the officer-change 8-K is not read
    assert P.announced_date(1, CAL_HIST, D(2026, 12, 31), D(2027, 3, 1), D(2027, 1, 20), read=read) is None


def test_the_company_site_from_sec_is_only_ever_a_plain_https_link():
    assert P.site_link("www.acme.com") == "https://www.acme.com"
    assert P.site_link("https://investors.acme.com/news") == "https://investors.acme.com/news"
    assert P.site_link("javascript:alert(1)") == "" and P.site_link("") == "" and P.site_link("a b.com") == ""


AV_CSV = ("symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay\n"
          "ACME,Acme Freight,2027-02-04,2026-12-31,1.20,USD,pre-market\n"
          "PFGC,Performance Food,2027-02-03,2026-12-31,1.05,USD,pre-market\n"
          "BETA,Beta Retail,2027-03-10,2027-01-31,0.4,USD,post-market\n")


def test_alpha_vantage_calendar_is_one_request_a_day_for_every_company(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "test-key")
    cache, usage, calls = tmp_path / "cal.json", tmp_path / "use.json", []

    def download(url):
        calls.append(url)
        return AV_CSV
    rows, msg = EC.expected_dates(D(2026, 12, 20), cache=cache, download=download, usage=usage)
    assert msg == "" and set(rows) == {"ACME", "PFGC", "BETA"} and len(calls) == 1
    assert "horizon=3month" in calls[0] and "symbol=" not in calls[0]
    rows2, _ = EC.expected_dates(D(2026, 12, 20), cache=cache, download=download, usage=usage)
    assert rows2 == rows and len(calls) == 1                        # the same day: the saved copy
    assert json.loads(usage.read_text())["used"] == 1
    assert EC.expected_for(rows, "ACME", D(2026, 12, 31)) == D(2027, 2, 4)
    assert EC.expected_for(rows, "PFGC", D(2026, 12, 26)) == D(2027, 2, 3)      # a 52/53-week quarter matches
    assert EC.expected_for(rows, "ACME", D(2026, 9, 30)) is None                # another quarter
    assert EC.expected_for(rows, "ZZZZ", D(2026, 12, 31)) is None


def test_alpha_vantage_without_a_key_or_with_an_error_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
    monkeypatch.setattr(EC.keys, "secret", lambda name: "")
    rows, msg = EC.expected_dates(D(2026, 12, 20), cache=tmp_path / "c.json", usage=tmp_path / "u.json")
    assert rows == {} and "ALPHAVANTAGE_API_KEY" in msg
    monkeypatch.setattr(EC.keys, "secret", lambda name: "k")
    rows, msg = EC.expected_dates(D(2026, 12, 20), cache=tmp_path / "c.json", usage=tmp_path / "u.json",
                                  download=lambda u: '{"Information": "rate limit"}')
    assert rows == {} and "could not be read" in msg


def test_the_calendar_file_marks_expected_dates():
    r = P.next_release(CAL_HIST, INFO, "Acme", "ACME", today=D(2026, 12, 20), expected=D(2027, 2, 4))
    ics = P.calendar_ics([r], stamp=dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)).decode()
    assert "SUMMARY:ACME earnings release and call (expected)" in ics


# ------------------------------------------------------------------ calls

def _bond(calls: str, maturity=D(2031, 6, 1)):
    return P.Position("Acme", "ACME", "00000AAA1", "7.125% notes due 2031", 7.125, maturity, 100000, 100.0,
                      D(2026, 1, 14), None, "BB", "Industrials", "", calls)


def test_full_call_dates_are_read_as_written_and_years_on_the_coupon_date():
    m = D(2031, 6, 1)
    assert bm.parse_calls("2026-06-01 103.563%; 2027-06-01 101.781%; 2028-06-01 100%", m) == \
        [(D(2026, 6, 1), 103.563), (D(2027, 6, 1), 101.781), (D(2028, 6, 1), 100.0)]
    assert bm.parse_calls("06/15/2027 103.188%; 06/15/2028 101.594%", m) == \
        [(D(2027, 6, 15), 103.188), (D(2028, 6, 15), 101.594)]
    assert bm.parse_calls("2026 103.563%; 2027 101.781%; 2028 100%", m)[0] == (D(2026, 6, 1), 103.563)


def test_a_bond_past_its_first_call_says_since_when_and_at_what_price():
    cs = P.call_status(_bond("2026-06-01 103.563%; 2027-06-01 101.781%; 2028-06-01 100%"), D(2026, 12, 20))
    assert cs.callable_now and cs.since == D(2026, 6, 1) and cs.price == 103.563
    assert (cs.next_date, cs.next_price) == (D(2027, 6, 1), 101.781)
    assert cs.text.startswith("Callable now at 103.563% (callable since 2026-06-01)")
    later = P.call_status(_bond("2026-06-01 103.563%; 2027-06-01 101.781%; 2028-06-01 100%"), D(2027, 8, 1))
    assert later.since == D(2026, 6, 1) and later.price == 101.781 and "this price since 2027-06-01" in later.text


def test_a_bond_before_its_first_call_gives_the_date_and_price():
    cs = P.call_status(_bond("Make-whole until 2028-06-01; 2028-06-01 103.563%; 2029-06-01 100%"), D(2026, 12, 20))
    assert not cs.callable_now and (cs.next_date, cs.price) == (D(2028, 6, 1), 103.563)
    assert "first call 2028-06-01 at 103.563%" in cs.text and "make-whole" in cs.text


def test_no_call_schedule_is_not_guessed():
    cs = P.call_status(_bond(""), D(2026, 12, 20))
    assert not cs.given and cs.text.startswith("Not given")
    assert not P.call_status(_bond("callable at some point"), D(2026, 12, 20)).given


def test_every_example_bond_has_a_call_schedule_with_a_source():
    held, problems = P.read_sheet(P.example_sheet(), "example_holdings.csv")
    sources = (P.EXAMPLE_SHEET.parent / "SOURCES.md").read_text(encoding="utf-8")
    full = [h for h in held if bm.parse_calls(h.calls, h.maturity)]
    first = [h for h in held if h.calls and not bm.parse_calls(h.calls, h.maturity)]
    empty = [h for h in held if not h.calls]
    assert len(full) == 6 and len(first) == 8 and len(empty) == 6
    for h in first:
        cs = P.call_status(h, D(2026, 12, 20))
        assert cs.given and cs.price is None and (cs.next_date or cs.since), h.company
    for h in full + first:
        assert h.company.split()[0].split("(")[0] in sources, h.company
    xpo = next(h for h in held if h.ticker == "XPO")
    assert P.call_status(xpo, D(2026, 12, 20)).price == 103.563          # from the indenture in this repository
    for h in held:
        assert h.cusip in sources


def test_a_source_with_only_the_first_call_date_shows_the_price_as_not_given():
    cs = P.call_status(_bond("Make-whole until 2029-03-01; first call 2029-03-01 (prices in the indenture)"),
                       D(2026, 12, 20))
    assert not cs.callable_now and cs.next_date == D(2029, 3, 1) and cs.price is None
    assert "price not given" in cs.text
    past = P.call_status(_bond("first call 2025-06-15 (prices in the indenture)"), D(2026, 12, 20))
    assert past.callable_now and past.since == D(2025, 6, 15) and past.price is None


# ------------------------------------------------------------------ annualized returns

def test_annualizing_compounds_and_skips_short_periods():
    assert perf.annualize(10.0, 365) == pytest.approx(10.0)
    assert perf.annualize(2.0, 91) == pytest.approx((1.02 ** (365 / 91) - 1) * 100)      # a quarter's 2% ~ 8.3%
    assert perf.annualize(2.0, 91) == pytest.approx(8.27, abs=0.01)
    assert perf.annualize(-5.0, 182) == pytest.approx((0.95 ** (365 / 182) - 1) * 100)
    assert perf.annualize(1.0, 29) is None and perf.annualize(None, 100) is None


def test_each_bond_is_annualized_over_the_days_held():
    p = _bond("")
    b = perf.bond_return(p, 102.0, D(2026, 12, 20))
    assert b.days == (D(2026, 12, 20) - D(2026, 1, 14)).days
    assert b.yearly == pytest.approx(perf.annualize(b.total_return, b.days))
    young = perf.bond_return(_bond(""), 101.0, D(2026, 2, 1))     # 18 days: too short
    assert young.total_return is not None and young.yearly is None


def _pts(cusip, prices):
    return [bm.PricePoint(d, px, cusip, None, "test") for d, px in prices]


def test_the_portfolio_growth_is_time_weighted_so_a_new_purchase_is_not_growth():
    a = P.Position("A", "A", "AAAAAAAA1", "a", 0.0, D(2030, 1, 1), 100000, 100.0, D(2026, 1, 3), None, "BB", "X")
    b = P.Position("B", "B", "BBBBBBBB2", "b", 0.0, D(2030, 1, 1), 100000, 100.0, D(2026, 7, 4), None, "BB", "X")
    pts = _pts("AAAAAAAA1", [("2026-01-03", 100.0), ("2026-07-03", 110.0), ("2026-12-19", 110.0)]) + \
        _pts("BBBBBBBB2", [("2026-07-04", 100.0), ("2026-12-19", 100.0)])
    line = perf.growth_line([a, b], pts, today=D(2026, 12, 19))
    assert line[-1][1] == pytest.approx(10.0, abs=0.01)          # A's 10% only: B's purchase adds nothing
    old = perf.history([a, b], pts, today=D(2026, 12, 19))["Portfolio"][-1][1]
    assert old == pytest.approx(5.0, abs=0.01)                     # the cost-weighted figure halves it
    got = {g.name: g for g in perf.periods(line, D(2026, 12, 19))}
    assert set(got) == {"Last 3 months", "Last 6 months", "Since the first purchase"}   # the year began before
    assert got["Last 3 months"].ret == pytest.approx(0.0, abs=0.01)
    s = got["Since the first purchase"]
    assert s.days == 350 and s.annualized == pytest.approx(perf.annualize(s.ret, 350))
    assert got["Last 3 months"].short and not s.short


# ------------------------------------------------------------------ the screens

def _open_example(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from test_app import APP
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.run()
    at.checkbox(key="pf_example").check().run()
    assert not at.exception, at.exception
    return at


def test_manage_the_portfolio_shows_calls_and_annualized_returns(monkeypatch):
    from test_portfolio_app import page
    at = _open_example(monkeypatch)
    text = page(at)
    for bit in ("Callable now?", "Since / first call", "Annualized", "Growth, Annualized",
                "Annualized growth:", "if the trend continues", "365 / days"):
        assert bit in text, bit
    assert "Callable now" in text or "Not yet" in text
    calls = next(e for e in at.expander if e.label.startswith("Calls: the call schedule"))     # a dropdown, closed
    assert calls.proto.expanded is False


def test_the_schedule_fills_in_fiscal_quarters_and_announced_dates_with_links(monkeypatch):
    """The schedule tab, with SEC and Alpha Vantage made up: a 52/53-week company's quarter, an announcement found
    on SEC (with its link), an Alpha Vantage date and an estimate, each labelled."""
    from streamlit.testing.v1 import AppTest
    from test_app import APP
    from test_portfolio import SHEET
    from test_portfolio_app import page
    from engine import sec_facts, sec_filings
    pfg = _hist([("10-Q", "2026-09-26", "2026-11-04"), ("10-K", "2026-06-27", "2026-08-12"),
                 ("10-Q", "2026-03-28", "2026-05-06"), ("10-Q", "2025-12-27", "2026-02-04"),
                 ("10-Q", "2025-09-27", "2025-11-05"), ("10-K", "2025-06-28", "2025-08-13")])
    today = dt.date.today()
    ann_day = today + dt.timedelta(days=20)
    cal = _hist([("10-Q", "2026-09-30", "2026-10-30"), ("10-Q", "2026-06-30", "2026-07-31"),
                 ("10-Q", "2026-03-31", "2026-05-01"), ("10-K", "2025-12-31", "2026-02-10"),
                 ("10-Q", "2025-09-30", "2025-10-31")])
    ann_8k = _f("8-K", (today - dt.timedelta(days=2)).isoformat(), items="7.01,9.01", primary="ann.htm")
    by_cik = {1: cal, 2: pfg, 3: cal + [ann_8k]}
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [
        ("ACME", "Acme Freight Inc.", 1), ("BETA", "Beta Retail Corp", 2), ("GAMA", "Gamma Chem Inc.", 3)])
    monkeypatch.setattr(sec_filings, "filings", lambda cik, **k: by_cik[int(cik)])
    monkeypatch.setattr(P, "company_info", lambda cik, *a, **k: P.Company(int(cik), "Large accelerated filer", "",
                                                                           "https://investors.gamma.com" if int(cik) == 3
                                                                           else ""))
    text = (f"Gamma Chem will report fourth quarter 2026 results on {ann_day:%B} {ann_day.day}, {ann_day.year}, "
            "and host a conference call that morning.")
    monkeypatch.setattr(sec_filings, "fetch_document",
                        lambda cik, f, *a, **k: type("Doc", (), {"pages": [type("Pg", (), {"text": text})()]})())
    monkeypatch.setattr(EC, "expected_dates", lambda *a, **k: (
        {"BETA": [[(today + dt.timedelta(days=30)).isoformat(), "2026-12-31"]]}, ""))
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.session_state["pf_sheet_given"] = (SHEET.encode(), "holdings.csv")
    at.run()
    assert not at.exception, at.exception
    at.button(key="pf_schedule_go").click().run()
    assert not at.exception, at.exception
    t = page(at)
    assert "Dates last refreshed" in t
    assert "is almost always the same day, so one date covers both" in t
    assert "Fiscal Q2 2027, ends 2026-12-26" in t                 # Beta: a 52/53-week year, fiscal Q2
    assert "confirmed (typed in)" in t                            # Acme: the date typed in the sheet
    assert "confirmed by the company (SEC)" in t                  # Gamma: its 8-K announcement
    assert ann_day.isoformat() in t and "ann.htm" in t            # with the link to the filing
    assert "Alpha Vantage&#x27;s expected date" in t or "Alpha Vantage's expected date" in t    # Beta
    assert "investors.gamma.com" in t


def test_a_bond_with_only_a_first_call_date_is_flagged_above_par():
    """With no call prices the yield to worst can only run to maturity: above par, the screen says so."""
    first_only = "Make-whole until 2027-02-01; first call 2027-02-01 (prices in the indenture)"
    vals = P.value([_bond(first_only)], {}, D(2026, 12, 20))
    vals[0].price = 103.25
    assert P.calls_unpriced(vals) == [vals[0].p.label]
    vals[0].price = 97.75                                                       # below par: a call is not the worst
    assert P.calls_unpriced(vals) == []
    priced = P.value([_bond("2027-02-01 103.313%; 2028-02-01 101.656%; 2029-02-01 100%")], {}, D(2026, 12, 20))
    priced[0].price = 103.25
    assert P.calls_unpriced(priced) == []


def test_the_average_yield_over_the_bonds_lives_leaves_out_a_call_today():
    calls = "2026-06-01 103.563%; 2027-06-01 101.781%; 2028-06-01 100%"
    a, b = _bond(calls), P.Position("Beta", "BETA", "11111BBB2", "6% notes due 2030", 6.0, D(2030, 6, 1), 100000,
                                    100.0, D(2026, 1, 14), 100.0, "BB", "Retail", "", "")
    a.price = 105.25
    vals = P.value([a, b], {}, D(2026, 12, 20))
    assert vals[0].worst.startswith(bm.CALL_TODAY) and vals[0].ytw < -10
    life = P.life_ytw(vals, D(2026, 12, 20))
    one = bm.yields(105.25, 7.125, a.maturity, bm.parse_calls(calls, a.maturity), D(2026, 12, 20), call_today=False)
    w0, w1 = vals[0].market_value, vals[1].market_value
    assert life == pytest.approx((one.ytw * 100 * w0 + vals[1].ytw * w1) / (w0 + w1))
    assert P.life_ytw([vals[1]], D(2026, 12, 20)) is None                     # nothing priced to a call today
