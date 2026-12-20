"""Position monitoring (Milestone 19 part B): saving a holding, the latest numbers, new filings and the check.
No network: SEC's numbers come from the saved test file and the filings list is written here."""
import copy
import json
from pathlib import Path

import pytest

from engine import positions as P
from engine import sec_facts as sf

DATA = Path(__file__).parent / "data"


def pitch() -> P.Snapshot:
    return P.Snapshot(headroom_pct=40.0, fccr=3.2, leverage=2.1, debt_room=800.0, liquidity=1200.0,
                      maturities_2y=400.0, recovery_pct=55.0, secured_debt=500.0, total_debt=3000.0,
                      interest_coverage=5.0, rating="BB", last_filing="2026-07-30", period_end="2026-06-30")


def holding(**kw) -> P.Holding:
    h = dict(company="Acme Freight Inc.", ticker="ACME", cik="1234567", cusip="00000AB12",
             bond="7.125% Senior Notes due 2031", call="buy",
             reasons=[P.Reason("Leverage is low for the rating", "leverage"),
                      {"text": "Plenty of cover for fixed charges", "figure": "fccr"},
                      "Strong market position"],
             purchase_date="2026-08-15", purchase_price=101.5, ytw=6.4, fair_value=104.0, pitch=pitch(),
             last_checked="2026-08-15")
    h.update(kw)
    return P.Holding(**h)


def no_network(url):
    raise AssertionError(f"the test tried to reach {url}")


# ----------------------------------------------------------------------------------------------- saving
def test_save_and_load_round_trip(tmp_path):
    h = holding()
    assert h.call == "BUY" and all(isinstance(r, P.Reason) for r in h.reasons)
    path = P.save(h, tmp_path)
    assert path.name == "ACME_00000AB12.json"
    (tmp_path / "broken.json").write_text("not json")                 # a damaged file is skipped
    [back] = P.load_all(tmp_path)
    assert back == h
    assert P.from_json(h.to_json().encode()) == h                     # an uploaded file (bytes)


# ----------------------------------------------------------------------------------------------- the latest numbers
def test_snapshot_from_sec_reads_the_latest_quarter():
    raw = json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"]
    snap = P.snapshot_from_sec(sf.Facts(raw), "TEST")
    assert snap.period_end == "2026-09-30" and snap.last_filing == "2026-10-29"
    assert snap.leverage == pytest.approx(1.76, abs=0.01) and snap.fccr == pytest.approx(5.18, abs=0.01)
    assert snap.total_debt == pytest.approx(2995.0) and snap.liquidity == pytest.approx(260.0)
    assert snap.secured_debt is None and snap.headroom_pct is None and snap.rating == ""
    assert any("secured debt" in n for n in snap.notes) and any("cash only" in n for n in snap.notes)

    # a quarter that tags secured debt
    raw2 = copy.deepcopy(raw)
    raw2["facts"]["us-gaap"]["SecuredDebt"] = {"units": {"USD": [
        {"end": "2026-09-30", "val": 750_000_000, "form": "10-Q", "filed": "2026-10-29", "accn": "x", "fp": "Q3"}]}}
    snap2 = P.snapshot_from_sec(sf.Facts(raw2), "TEST", undrawn_revolver=1000.0)
    assert snap2.secured_debt == pytest.approx(750.0) and snap2.liquidity == pytest.approx(1260.0)


# ----------------------------------------------------------------------------------------------- new filings
def write_submissions(cache: Path, cik: int) -> None:
    rows = [  # form, accession, report date, filed, document, items
        ("8-K", "0001234567-26-000050", "", "2026-11-20", "acme-8k.htm", "2.03,9.01"),
        ("10-Q", "0001234567-26-000040", "2026-09-30", "2026-10-29", "acme-10q.htm", ""),
        ("8-K", "0001234567-26-000030", "", "2026-09-02", "acme-8k2.htm", "5.02"),
        ("4", "0001234567-26-000020", "", "2026-09-01", "form4.xml", ""),
        ("10-Q", "0001234567-26-000010", "2026-06-30", "2026-07-30", "acme-10q2.htm", ""),
    ]
    recent = {k: [r[i] for r in rows] for i, k in enumerate(
        ("form", "accessionNumber", "reportDate", "filingDate", "primaryDocument", "items"))}
    path = cache / str(cik) / "submissions.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"cik": str(cik), "filings": {"recent": recent, "files": []}}))


def test_new_filings_flags_an_8k_with_new_debt(tmp_path):
    write_submissions(tmp_path, 1234567)
    fs = P.new_filings(1234567, "2026-08-15", cache=tmp_path, download=no_network)
    assert [(f.form, f.filed) for f in fs] == [("8-K", "2026-11-20"), ("10-Q", "2026-10-29"), ("8-K", "2026-09-02")]
    debt = fs[0]
    assert debt.items == ["2.03", "9.01"] and [i for i, _ in debt.flags] == ["2.03"]
    assert "New debt" in debt.flags[0][1] and not debt.serious
    assert debt.link.endswith("/1234567/000123456726000050/acme-8k.htm")
    assert fs[2].flags[0][0] == "5.02" and fs[1].flags == []
    # only filings after the date given
    assert [f.filed for f in P.new_filings(1234567, "2026-10-29", cache=tmp_path, download=no_network)] == \
        ["2026-11-20"]

    check = P.compare(holding(), pitch(), fs)
    assert check.flagged == [fs[0], fs[2]]
    assert any(a.key == "secured_debt" and "2.03" in a.text for a in check.alerts)
    assert check.action == "review"


# ----------------------------------------------------------------------------------------------- the check
def test_nothing_changed_shows_no_change():
    check = P.compare(holding(), pitch(), [])
    assert check.action == "no change" and check.alerts == []
    assert all(r.verdict == "same" for r in check.rows)
    assert "Leverage (net debt / EBITDA) is unchanged at 2.1x" in [r.reading for r in check.rows]
    assert [t.status for t in check.thesis] == ["still holds", "still holds", "not checked"]


def test_more_debt_raises_leverage_and_secured_debt_alerts():
    later = P.Snapshot(**{**pitch().__dict__, "leverage": 2.9, "secured_debt": 900.0, "total_debt": 3600.0,
                          "fccr": 3.1, "period_end": "2026-09-30"})
    check = P.compare(holding(), later, [])
    keys = {a.key for a in check.alerts}
    assert {"leverage", "secured_debt"} <= keys and "fccr" not in keys
    row = {r.key: r for r in check.rows}
    assert row["leverage"].reading == "Leverage (net debt / EBITDA) rose from 2.1x to 2.9x: worse for us"
    assert row["leverage"].change == pytest.approx(0.8)
    assert row["fccr"].verdict == "worse"                                # 0.1x lower: no alert, but weaker
    thesis = {t.figure: t.status for t in check.thesis}
    assert thesis["leverage"] == "broken" and thesis["fccr"] == "weaker"
    assert check.action == "consider selling"


def test_fccr_headroom_and_liquidity_alerts():
    later = P.Snapshot(**{**pitch().__dict__, "fccr": 2.5, "headroom_pct": 20.0, "liquidity": 300.0})
    check = P.compare(holding(), later, [])
    keys = [a.key for a in check.alerts]
    assert "fccr" in keys and "headroom_pct" in keys and "liquidity" in keys
    low = P.Snapshot(**{**pitch().__dict__, "fccr": 1.8})
    low_pitch = holding(pitch=P.Snapshot(**{**pitch().__dict__, "fccr": 2.0}))
    assert [a.key for a in P.compare(low_pitch, low, []).alerts] == ["fccr"]      # small drop, but under 2.0x


def test_rating_cut_is_detected():
    assert P.notch("BB+ (stable)") < P.notch("BB") < P.notch("B-") < P.notch("CCC+") < P.notch("D")
    assert P.notch("NR") is None
    cut = P.Snapshot(**{**pitch().__dict__, "rating": "B+"})
    check = P.compare(holding(), cut, [])
    assert [a.key for a in check.alerts] == ["rating"]
    row = [r for r in check.rows if r.key == "rating"][0]
    assert row.verdict == "worse" and "cut from BB to B+ (2 notches)" in row.reading
    assert check.action == "review"
    up = P.compare(holding(), P.Snapshot(**{**pitch().__dict__, "rating": "BB+"}), [])
    assert up.alerts == [] and up.action == "keep"


def test_price_drop_alert():
    check = P.compare(holding(), pitch(), [], price=95.0)
    assert [a.key for a in check.alerts] == ["price"] and "6.5 points" in check.alerts[0].text
    assert check.action == "review"
    small = P.compare(holding(), pitch(), [], price=98.0)               # 3.5 points: no alert
    assert small.alerts == [] and [r.verdict for r in small.rows if r.key == "price"] == ["worse"]


def test_serious_8k_suggests_selling(tmp_path):
    f = P.NewFiling("8-K", "2026-12-01", "", ["2.04"], [("2.04", P.WATCH_ITEMS["2.04"])], "link", "8-K")
    check = P.compare(holding(), pitch(), [f])
    assert check.action == "consider selling" and any(a.key == "filing" for a in check.alerts)


def test_download_file_round_trip():
    a = holding()
    b = holding(company="Beta Corp", ticker="BETA", cusip="11111CD34", call="HOLD", purchase_price=None)
    raw = P.to_bytes([a, b])
    doc = json.loads(raw)
    assert doc["kind"] == P.FILE_KIND and doc["version"] == P.FILE_VERSION and len(doc["holdings"]) == 2
    assert P.from_bytes(raw) == [a, b]
    assert P.from_bytes(P.to_bytes(a)) == [a]                         # one holding on its own
    assert P.from_bytes(a.to_json()) == [a]                           # a file from save()
    newer = json.dumps({**doc, "version": P.FILE_VERSION + 1})
    with pytest.raises(ValueError, match="newer version"):
        P.from_bytes(newer)
    with pytest.raises(ValueError, match="not a holdings file"):
        P.from_bytes(b"hello")
