"""A company that changed its SEC number (and ticker): its older 10-Ks are found; and what SEC lacks is asked for."""
import datetime as dt
import json

import pytest

from engine import documents as D
from engine import predecessor as P
from engine import sec_filings as F
from engine import sec_statements as Q

TODAY = dt.date(2026, 12, 27)
HOME = {"business": {"street1": "910 LOUISIANA STREET, SUITE 4200", "zipCode": "77002"}}
NOTICE = b"<p>This Form 8-K establishes the Company as the successor issuer to Summit Midstream Partners, LP, a Delaware limited partnership.</p>"


def sub(name, rows, phone="832-413-4770", files=()):
    cols = ("form", "filingDate", "reportDate", "accessionNumber", "primaryDocument", "items")
    return json.dumps({"name": name, "phone": phone, "addresses": HOME if phone else {}, "filings": {
        "files": list(files), "recent": {c: [r[n] for r in rows] for n, c in enumerate(cols)}}}).encode()


def ten(fy, stem, form="10-K"):
    return (form, f"{fy + 1}-03-10", f"{fy}-12-31", f"0000000001-{fy % 100}-{fy % 97:06d}", f"{stem}-{fy}1231.htm", "")


NEW = sub("Summit Midstream Corp", [("10-Q", "2026-11-05", "2026-09-30", "0000000001-26-000099", "q.htm", ""), ten(2025, "smlp"), ten(2024, "smlp"),
                                    ("8-K12B", "2024-08-01", "", "0000000001-24-000050", "n.htm", "1.01")])
OLD = sub("Summit Midstream Partners, LP", [ten(y, "smlp") for y in (2023, 2022, 2021, 2020)])


def sec(pages):
    """A pretend SEC: the first page whose address holds the key."""
    def get(url, *_):
        return next((v for k, v in pages.items() if k in url), None)
    return get


def both(old=OLD, new=NEW, notice=NOTICE, found=(2, 1)):
    return {"CIK0000000002.json": new, "CIK0000000001.json": old, "n.htm": notice,
            "browse-edgar": b"".join(f"<cik>{c:010d}</cik>".encode() for c in found)}


def test_the_older_registration_is_found():
    assert [(b.cik, b.name, b.last) for b in P.before(2, sec(both()), today=TODAY)] == [(1, "Summit Midstream Partners, LP", "2023-12-31")]
    quiet = both(notice=b"<p>Nothing about it.</p>")                                # no name in the notice: the same phone will do
    assert P.before(2, sec(quiet), today=TODAY)


@pytest.mark.parametrize("old", [
    sub("Summit Materials, Inc.", [ten(2023, "sum")], phone="303-000-0000"),         # another company with a like name
    sub("Summit Midstream Partners, LP", [ten(y, "smlp") for y in (2025, 2024, 2023)]),   # still files: a parent or a subsidiary
    sub("Summit Midstream Partners, LP", [ten(2019, "smlp")])])                      # stopped years before
def test_other_companies_are_not(old):
    pages = both(old, notice=b"")
    if b"Materials" in old:
        pages["CIK0000000001.json"] = old.replace(b"77002", b"80202")
    assert P.before(2, sec(pages), today=TODAY) == []


def test_an_old_company_is_never_looked_up():
    asked = []

    def get(url, *_):
        asked.append(url)
        return sub("XPO, Inc.", [ten(y, "xpo") for y in range(2025, 2015, -1)])
    assert P.before(9, get, today=TODAY) == [] and len(asked) == 1


def test_the_filings_join_and_are_read_from_the_old_number(tmp_path):
    asked = []

    def download(url):
        asked.append(url)
        got = sec(both())(url)
        if got is None:
            raise F.SecError("no")
        return got
    fs = F.filings(2, since="2021-12-27", cache=tmp_path, download=download)
    pair = [f for f in F.core(fs) if f.form == "10-K"]
    assert [(f.period[:4], f.cik, f.filer) for f in pair] == [("2025", 0, ""), ("2023", 1, "Summit Midstream Partners, LP")]
    with pytest.raises(F.SecError):
        F.fetch_document(2, pair[1], "SMC", tmp_path, download)
    assert "/data/1/" in asked[-1]
    cik, back = F.from_ref(json.loads(json.dumps(F.ref_filing(pair[1], 2))))
    assert cik == 1 and back.acc == pair[1].acc
    assert F.older_names(fs) == ["Summit Midstream Partners, LP"]


def test_the_statements_use_both(monkeypatch, tmp_path):
    get = sec(both())
    monkeypatch.setattr(Q, "_get", lambda url, path, fetch, max_age_days=None: (get(url) or b"").decode() or None)
    assert [(f.period[:4], f.cik) for f in Q.filings(2, True, tmp_path) if f.form == "10-K"] == [
        ("2025", 0), ("2024", 0), ("2023", 1), ("2022", 1), ("2021", 1), ("2020", 1)]


def test_an_old_ticker_gives_the_company_today():
    hits = json.dumps({"hits": {"hits": [{"_id": "a:smlp-20231231.htm", "_source": {"ciks": ["0000000001"]}},
                                         {"_id": "b:other-20231231.htm", "_source": {"ciks": ["0000000007"]}}]}}).encode()
    rows = [("SMC", "Summit Midstream Corp", 2), ("OTH", "Other Inc", 7)]
    assert P.old_ticker("SMLP", rows, sec({"efts": hits, **both()})) == [rows[0]]
    assert P.old_ticker("ZZZZ", rows, sec({"efts": hits})) == [] and P.old_ticker("Summit Midstream", rows, sec({})) == []


def doc(kind, date):
    return D.Document(kind, "f", kind, date, [D.Page(1, "x", "x")], "test")


def filed(form, period):
    return F.Filing(form, "1", period, period, "a.htm")


def test_what_is_missing_is_asked_for():
    full = [doc("10k", "2025-12-31"), doc("10k", "2023-12-31"), doc("10q", "2026-09-30"), doc("earnings", "2026-11-01")]
    fs = [filed("10-Q", "2026-09-30"), filed("10-K", "2025-12-31"), filed("10-K", "2023-12-31")]
    assert F.missing("ABC", fs, full, TODAY) == []
    kinds = lambda docs, f=fs, day=TODAY: [(k, t) for k, t in F.missing("ABC", f, docs, day)]              # noqa: E731
    one = kinds([full[0]] + full[2:])
    assert len(one) == 1 and one[0][0] == "10k" and "FY2023" in one[0][1] and "only one 10-K" in one[0][1] and "Upload" in one[0][1]
    near = kinds([full[0], doc("10k", "2024-12-31")] + full[2:])
    assert "FY2024 one was pulled instead" in near[0][1]
    assert "FY2025 10-K could not be read" in kinds(full[1:])[0][1]
    assert [k for k, _ in kinds(full[:2])] == ["guide", "guide"]
    early = kinds(full[:2] + full[3:], fs[1:], dt.date(2026, 3, 1))                  # the first 10-Q isn't out yet
    assert early == []


def test_the_year_before_stands_in():
    fs = [filed("10-K", "2025-12-31"), filed("10-K", "2024-12-31")]
    assert [f.period[:4] for f in F.core(fs)] == ["2025", "2024"]
    assert [f.period[:4] for f in F.core(fs + [filed("10-K", "2023-12-31")])] == ["2025", "2023"]
