"""Email alerts: who gets which filing, once, and signing up with a code."""
import datetime as dt
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from engine import filing_alerts as F
from engine import saved_docs

APP = str(Path(__file__).resolve().parent.parent / "app.py")
NOW = dt.datetime(2026, 12, 21, 15, tzinfo=dt.timezone.utc)


def sec(*rows):
    keys = ("form", "accessionNumber", "filingDate", "acceptanceDateTime", "items", "primaryDocument")
    return json.dumps({"filings": {"recent": {k: [r[n] for r in rows] for n, k in enumerate(keys)}}}).encode()


XPO = sec(("8-K", "1-26-3", "2026-12-21", "2026-12-21T14:30:00.000Z", "2.02,9.01", "a.htm"),
          ("4", "1-26-2", "2026-12-21", "2026-12-21T14:20:00.000Z", "", "b.xml"),
          ("8-K", "1-26-1", "2026-12-18", "2026-12-18T14:20:00.000Z", "5.02", "c.htm"))
THC = sec(("10-Q", "2-26-1", "2026-12-21", "2026-12-21T14:45:00.000Z", "", "q.htm"))


def store(tmp_path):
    s = saved_docs.LocalStore(tmp_path)
    F.follow(s, [{"company": "XPO", "ticker": "XPO", "cik": 1, "industry": "Industrials"},
                 {"company": "Tenet", "ticker": "THC", "cik": 2, "industry": "Healthcare"}], NOW - dt.timedelta(days=9))
    return s


def check(s, mail, now=NOW):
    return F.run(s, now, lambda url: XPO if "0000000001" in url else THC, mail, 0)


def test_each_person_gets_what_they_chose_once(tmp_path):
    s, out = store(tmp_path), []
    F.save_person(s, F.Person("any@x.org"), NOW)
    F.save_person(s, F.Person("health@x.org", ["Healthcare"]), NOW)
    F.save_person(s, F.Person("earnings@x.org", [], [F.EARNINGS]), NOW)
    F.save_person(s, F.Person("none@x.org", ["Energy"], [F.ANNUAL]), NOW)
    F.save_person(s, F.Person("gone@x.org"), NOW)
    F.stop(s, "gone@x.org")
    mail = lambda to, subject, text, body: out.append((to, subject, text))       # noqa: E731
    assert check(s, mail)["emails"] == 3
    got = {to: (subject, text) for to, subject, text in out}
    assert set(got) == {"any@x.org", "health@x.org", "earnings@x.org"}
    assert got["any@x.org"][0] == "2 new filings: Tenet, XPO" and "c.htm" not in got["any@x.org"][1]     # filed before they signed up
    assert got["health@x.org"][0] == "Tenet: Quarterly report (10-Q)" and got["earnings@x.org"][0] == "XPO: Earnings release (8-K)"
    assert check(s, mail)["emails"] == 0 and len(out) == 3
    assert b"gone@x.org" not in s.read(F.FOLDER, F.KIND, F.person_file("gone@x.org")) and s.listing() == {}


def test_a_failed_email_is_tried_again_and_one_bad_company_stops_nothing(tmp_path):
    s, out = store(tmp_path), []
    F.save_person(s, F.Person("a@x.org"), NOW)

    def fails(*a):
        raise F.AlertError("no")
    assert check(s, fails)["failed"] == 1

    def get(url):
        if "0000000001" in url:
            raise OSError("down")
        return THC
    got = F.run(s, NOW, get, lambda *a: out.append(a), 0)
    assert got["not read"] == 1 and got["emails"] == 1
    assert check(s, lambda *a: out.append(a))["emails"] == 1 and len(out) == 2                          # XPO, once SEC answers


def test_a_company_added_later_starts_then(tmp_path):
    s = store(tmp_path)
    F.follow(s, F.companies(s) + [{"company": "New", "ticker": "N", "cik": 3, "industry": ""}], NOW)
    assert [c["added"] < F.now_text(NOW) for c in F.companies(s)] == [True, True, False]


@pytest.mark.parametrize("form, items, kinds", [
    ("10-K/A", "", [F.ANNUAL]), ("NT 10-Q", "", [F.LATE]), ("8-K", "1.01,2.02,9.01", [F.EARNINGS, F.DEBT]), ("8-K", "7.01,9.01", [F.NEWS]),
    ("8-K", "2.03,8.01", [F.DEBT, F.NEWS]), ("8-K", "", [F.NEWS]), ("4", "", []), ("424B5", "", [])])
def test_kinds(form, items, kinds):
    assert F.kinds_of(form, items) == kinds


def test_industries_and_addresses():
    assert [F.industry_of(x) for x in ("Healthcare", "Technology", "Consumer Discretionary", "Transportation", "Oil & Gas", "Banks", "")] == [
        "Healthcare", "TMT", "Consumer", "Industrials", "Energy", "", ""]
    assert F.clean_email(" A.b@Vt.edu ") == "a.b@vt.edu" and not F.clean_email("a@b.c\nBcc: x@y.z") and not F.clean_email("nobody")
    assert "<script>" not in F.letter([F.Filing("<script>", 1, "1", "10-K", "", "2026-12-21", "", "https://x")])[2]


def test_sending_needs_the_account_and_hides_it(monkeypatch):
    for k in ("ALERT_EMAIL", "ALERT_PASSWORD"):
        monkeypatch.setattr(F.keys, "secret", lambda name: "")
    with pytest.raises(F.AlertError):
        F.send("a@x.org", "s", "t")
    monkeypatch.setattr(F.keys, "secret", lambda name: {"ALERT_EMAIL": "club@x.org", "ALERT_PASSWORD": "ab cd"}.get(name, ""))
    seen = []

    class Server:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, who, password): seen.append((who, password))
        def send_message(self, m): seen.append((m["To"], m["Subject"]))
    monkeypatch.setattr(F.smtplib, "SMTP_SSL", Server)
    F.send("a@x.org", "New\nfiling", "t", "<p>t</p>")
    assert seen == [("club@x.org", "abcd"), ("a@x.org", "New filing")]


def test_the_log_names_nobody(tmp_path, monkeypatch, capsys):
    import scripts.send_alerts as run
    assert run.main() == 0
    monkeypatch.setattr(run.filing_alerts, "can_send", lambda: True)
    monkeypatch.setattr(run.saved_docs, "_setting", lambda name: "x")
    monkeypatch.setattr(run.saved_docs, "store", lambda p: 1 / 0)
    assert run.main() == 1
    s = store(tmp_path)
    F.save_person(s, F.Person("a@x.org"), NOW)
    monkeypatch.setattr(run.saved_docs, "store", lambda p: s)
    real = F.run
    monkeypatch.setattr(run.filing_alerts, "run", lambda st: real(st, NOW, lambda url: XPO, lambda *a: None, 0))
    assert run.main() == 0
    text = capsys.readouterr().out
    assert "emails: 1" in text and "@" not in text and "XPO" not in text


def _signed_in(who, monkeypatch, tmp_path, owner="me@vt.edu"):
    """The app with this person's address confirmed by its code, and the emails sent."""
    monkeypatch.setenv("CREDIT_SAVED_DIR", str(tmp_path))
    mails, real = [], F.keys.secret
    monkeypatch.setattr(F, "can_send", lambda: True)
    monkeypatch.setattr(F, "send", lambda to, subject, text, body="": mails.append((to, subject)))
    monkeypatch.setattr(F.keys, "secret", lambda name: owner if name == "ALERT_OWNER" else real(name))
    from engine import sec_facts
    monkeypatch.setattr(sec_facts, "match", lambda ticker, company, names: (ticker or company, company, sum(map(ord, company))))
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["function"] = "Monitor a Position"
    at.run()
    next(x for x in at.text_input if x.key == "al_email").input(who)
    next(x for x in at.button if x.key == "al_ask").click().run()
    next(x for x in at.text_input if x.key == "al_typed").input(mails[0][1][:6])
    next(x for x in at.button if x.key == "al_confirm").click().run()
    assert not at.exception, at.exception
    return at, mails


def test_the_owner_chooses_the_portfolio_and_tests_it(tmp_path, monkeypatch):
    at, mails = _signed_in("Me@Vt.edu", monkeypatch, tmp_path)
    s, button = saved_docs.LocalStore(tmp_path), lambda key: next(x for x in at.button if x.key == key)
    assert button("al_test").disabled and button("al_follow").disabled                      # nothing chosen, no sheet open
    button("al_example").click().run()
    assert not at.exception and len(F.companies(s)) >= 15 and F.source(s)["name"] == "example portfolio"
    monkeypatch.setattr(F, "newest", lambda followed: [F.Filing("XPO", 1, "1", "10-Q", "", "2026-11-01", "", "https://x")])
    button("al_test").click().run()
    assert mails[-1] == ("me@vt.edu", "Test: XPO: Quarterly report (10-Q)")
    at.session_state["pf_sheet_given"] = (b"Company,Ticker,CUSIP,Coupon,Maturity,Par held,Purchase price,Purchase date,Price now\n"
                                          b"\"XPO, Inc.\",XPO,98379JAA3,7.125,2031-06-01,100000,100,2026-01-05,101\n", "ours.csv")
    at.run()
    button("al_follow").click().run()
    assert not at.exception and [c["company"] for c in F.companies(s)] == ["XPO, Inc."] and F.source(s)["name"] == "holdings sheet"


@pytest.mark.parametrize("owner", ["me@vt.edu", ""])
def test_nobody_else_sees_or_uses_the_owners_box(tmp_path, monkeypatch, owner):
    at, mails = _signed_in("other@vt.edu", monkeypatch, tmp_path, owner)
    assert not {"al_example", "al_follow", "al_test"} & {b.key for b in at.button}
    assert not any("Only you see this box" in str(c.value) for c in at.caption)
    next(x for x in at.button if x.key == "al_save").click().run()                          # they still sign up
    assert not at.exception and F.load_person(saved_docs.LocalStore(tmp_path), "other@vt.edu") and not F.companies(saved_docs.LocalStore(tmp_path))
    assert not F.is_owner("") and not F.is_owner("other@vt.edu")


def test_the_test_email_has_the_latest_filing_of_each_company(tmp_path):
    got = F.newest(F.companies(store(tmp_path)), 5, NOW, lambda url: XPO if "0000000001" in url else THC, 0)
    assert [(f.company, f.acc) for f in got] == [("XPO", "1-26-3"), ("Tenet", "2-26-1")]


def test_signing_up_on_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIT_SAVED_DIR", str(tmp_path))
    mails = []
    monkeypatch.setattr(F, "can_send", lambda: True)
    monkeypatch.setattr(F, "send", lambda to, subject, text, body="": mails.append((to, subject)))
    F.follow(saved_docs.LocalStore(tmp_path), [{"company": "XPO", "ticker": "XPO", "cik": 1, "industry": "Industrials"}])
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["function"] = "Monitor a Position"
    at.run()
    box = lambda kind, key: next(x for x in getattr(at, kind) if x.key == key)          # noqa: E731
    box("text_input", "al_email").input("Me@Vt.edu")
    box("button", "al_ask").click().run()
    assert mails[0][0] == "me@vt.edu"
    box("text_input", "al_typed").input("nope")
    box("button", "al_confirm").click().run()
    assert any("not the code" in w.value for w in at.warning) and not [b for b in at.button if b.key == "al_save"]
    box("text_input", "al_typed").input(mails[0][1][:6])
    box("button", "al_confirm").click().run()
    box("multiselect", "al_industries").set_value(["Industrials", "TMT"])
    box("multiselect", "al_documents").set_value([F.QUARTERLY])
    box("button", "al_save").click().run()
    assert not at.exception
    p = F.load_person(saved_docs.LocalStore(tmp_path), "me@vt.edu")
    assert p.industries == ["Industrials", "TMT"] and p.documents == [F.QUARTERLY]
    box("button", "al_stop").click().run()
    assert F.load_person(saved_docs.LocalStore(tmp_path), "me@vt.edu") is None and not at.exception
