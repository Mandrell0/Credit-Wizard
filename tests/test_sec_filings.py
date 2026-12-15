"""SEC EDGAR pulls, tested with made-up SEC answers (no network)."""
import json

import pytest

from engine import sec_filings as S

CIK = 1166003


def _submissions():
    recent = {"form": ["8-K", "10-Q", "8-K", "10-K", "10-Q", "10-K", "10-K", "8-K"],
              "accessionNumber": ["0001166003-26-000050", "0001166003-26-000040", "0001166003-26-000030",
                                  "0001166003-26-000010", "0001166003-25-000090", "0001166003-25-000010",
                                  "0001166003-24-000010", "0001166003-24-000005"],
              "reportDate": ["", "2026-09-30", "", "2025-12-31", "2025-09-30", "2024-12-31", "2023-12-31", ""],
              "filingDate": ["2026-11-02", "2026-10-30", "2026-03-04", "2026-02-10", "2025-10-30", "2025-02-11",
                             "2024-02-08", "2024-01-15"],
              "primaryDocument": ["xpo8k.htm", "xpo10q.htm", "xpo8k2.htm", "xpo10k.htm", "q.htm", "k24.htm",
                                  "k23.htm", "deal8k.htm"],
              "items": ["2.02,9.01", "", "1.01,2.03,9.01", "", "", "", "", "2.01,9.01"],
              "primaryDocDescription": ["8-K", "10-Q", "8-K", "10-K", "10-Q", "10-K", "10-K", "8-K"]}
    return {"cik": str(CIK), "name": "XPO, Inc.",
            "filings": {"recent": recent, "files": [{"name": f"CIK{CIK:010d}-submissions-001.json",
                                                      "filingFrom": "2015-01-01", "filingTo": "2023-12-31"}]}}


def _older():
    return {"form": ["8-K", "10-K"], "accessionNumber": ["0001166003-22-000001", "0001166003-22-000002"],
            "reportDate": ["", "2021-12-31"], "filingDate": ["2022-08-02", "2022-02-08"],
            "primaryDocument": ["spin.htm", "k21.htm"], "items": ["2.01,9.01", ""],
            "primaryDocDescription": ["8-K", "10-K"]}


TENK = b"""<html><body><p>UNITED STATES SECURITIES AND EXCHANGE COMMISSION</p><p>FORM 10-K</p>
<p>For the fiscal year ended December 31, 2025</p><hr style="page-break-after:always"/>
<p>Item 7. Management's Discussion and Analysis</p><p>Liquidity and Capital Resources</p>
<table><tr><td>Revenue</td><td>$</td><td>8,157</td></tr></table>
<hr style="page-break-after:always"/><p>Item 8. Financial Statements</p></body></html>"""
TENQ = b"""<html><body><p>FORM 10-Q</p><p>For the quarterly period ended September 30, 2026</p>
<hr style="page-break-after:always"/><p>Item 2. Management's Discussion and Analysis</p>
<hr style="page-break-after:always"/><p>Item 3. Market risk</p></body></html>"""
EIGHTK = b"<html><body><p>FORM 8-K</p><p>Item 2.01 Completion of Acquisition</p></body></html>"
PRESS = b"<html><body><p>XPO completes the sale of its intermodal business for $710 million.</p></body></html>"


class FakeSec:
    def __init__(self):
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if url.endswith(f"CIK{CIK:010d}.json"):
            return json.dumps(_submissions()).encode()
        if url.endswith("submissions-001.json"):
            return json.dumps(_older()).encode()
        if url.endswith("index.json"):
            return json.dumps({"directory": {"item": [{"name": "deal8k.htm"}, {"name": "xpo-ex99_1.htm"},
                                                      {"name": "R1.htm"}]}}).encode()
        if url.endswith("xpo10k.htm"):
            return TENK
        for older in ("k24", "k23", "k21"):                  # each 10-K its own year, as filed
            if url.endswith(f"{older}.htm"):
                return TENK.replace(b"2025", b"20" + older[1:].encode())
        if url.endswith(("xpo10q.htm", "q.htm")):
            return TENQ
        if url.endswith("deal8k.htm"):
            return EIGHTK
        if url.endswith("ex99_1.htm"):
            return PRESS
        raise S.SecError(f"no such page {url}")


def test_filings_newest_first_and_only_the_forms_asked(tmp_path):
    fake = FakeSec()
    fs = S.filings(CIK, ("10-K", "10-Q"), cache=tmp_path, download=fake)
    assert [f.form for f in fs] == ["10-Q", "10-K", "10-Q", "10-K", "10-K"]
    assert fs[1].accession == "0001166003-26-000010" and fs[1].primary == "xpo10k.htm"
    assert not any("submissions-001" in u for u in fake.calls)       # nothing older asked for


def test_older_pages_are_read_for_a_five_year_window(tmp_path):
    fake = FakeSec()
    fs = S.filings(CIK, ("8-K",), since="2021-12-15", cache=tmp_path, download=fake)
    assert [f.filed for f in fs] == ["2026-11-02", "2026-03-04", "2024-01-15", "2022-08-02"]
    assert any("submissions-001" in u for u in fake.calls)


def test_core_picks_the_latest_10k_the_one_two_years_back_and_the_latest_10q(tmp_path):
    fs = S.filings(CIK, cache=tmp_path, download=FakeSec())
    assert [(f.form, f.period) for f in S.core(fs)] == [("10-Q", "2026-09-30"), ("10-K", "2025-12-31"),
                                                        ("10-K", "2023-12-31")]


def test_credit_8ks_keep_deals_and_new_debt_not_earnings(tmp_path):
    fs = S.filings(CIK, ("8-K",), cache=tmp_path, download=FakeSec())
    got = S.credit_8ks(fs)
    assert [f.filed for f in got] == ["2026-03-04", "2024-01-15"]
    assert got[0].label() == "8-K filed 2026-03-04: Material agreement, New debt"


def test_a_10k_becomes_a_document_with_its_printed_pages(tmp_path):
    fs = S.filings(CIK, ("10-K",), cache=tmp_path, download=FakeSec())
    d = S.fetch_document(CIK, fs[0], "XPO", cache=tmp_path, download=FakeSec())
    assert d.name == "XPO 10-K FY2025 (SEC EDGAR)" and d.doc_type == "10k" and d.date == "2025-12-31"
    assert d.page_count == 3 and "Revenue $8,157" in d.page(2).text
    assert not d.type_guessed


def test_an_8k_comes_with_its_press_release(tmp_path):
    fs = S.filings(CIK, ("8-K",), cache=tmp_path, download=FakeSec())
    deal = [f for f in fs if f.primary == "deal8k.htm"][0]
    d = S.fetch_document(CIK, deal, "XPO", cache=tmp_path, download=FakeSec())
    assert d.doc_type == "8k" and d.date == "2024-01-15"
    assert any("$710 million" in p.text for p in d.pages) and "Completion of Acquisition" in d.page(1).text


def test_a_filing_is_downloaded_once(tmp_path):
    fake = FakeSec()
    fs = S.filings(CIK, ("10-K",), cache=tmp_path, download=fake)
    S.fetch_document(CIK, fs[0], "XPO", cache=tmp_path, download=fake)
    n = len(fake.calls)
    S.fetch_document(CIK, fs[0], "XPO", cache=tmp_path, download=fake)
    assert len(fake.calls) == n


def test_a_refusal_is_explained(tmp_path):
    def refuse(url):
        raise S.SecError("SEC refused the request (403).")
    with pytest.raises(S.SecError, match="403"):
        S.filings(CIK, cache=tmp_path, download=refuse)


def test_requests_carry_the_sec_user_agent_setting(monkeypatch):
    from engine import keys
    seen = {}

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    def fake_open(req, timeout=0):
        seen["agent"] = req.get_header("User-agent")
        return Reply()
    monkeypatch.setenv(keys.SEC_USER_AGENT, "Credit Wizard Jane Doe jane@school.edu")
    monkeypatch.setattr(S.urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(S, "PAUSE", 0)
    S._download("https://data.sec.gov/submissions/CIK0001166003.json")
    assert seen["agent"] == "Credit Wizard Jane Doe jane@school.edu" and S.agent_is_set()


# ------------------------------------------------------------------ the five-year look back
from engine import lookback as L  # noqa: E402


def _eight_ks(tmp_path):
    return S.filings(CIK, ("8-K",), since="2021-12-15", cache=tmp_path, download=FakeSec())


def test_the_lookback_prompt_lists_only_sec_8ks(tmp_path):
    ks = _eight_ks(tmp_path)
    p = L.build_prompt("XPO, Inc.", "XPO", "2021-12-15", ks)
    assert "0001166003-24-000005  filed 2024-01-15  items: Acquisition or sale" in p
    assert "rating" in p and "source" in p and "2021-12-15" in p


def test_the_lookback_reply_keeps_sourced_events_and_real_8ks(tmp_path):
    ks = _eight_ks(tmp_path)
    reply = """```json
{"events": [
 {"date": "2024-01-15", "kind": "acquisition", "what": "Bought 28 Yellow terminals for $870 million.",
  "source": "https://example.com/xpo-yellow", "eight_k": "0001166003-24-000005"},
 {"date": "2025-06-01", "kind": "rating", "what": "S&P raised XPO to BB+.", "source": ""},
 {"date": "2019-01-01", "kind": "plan", "what": "Old plan.", "source": "https://example.com/old"},
 {"date": "2026-03-04", "kind": "new debt", "what": "New notes.", "source": "https://example.com/notes",
  "eight_k": "0009999999-26-000001"}],
 "read_8ks": [{"accession": "0001166003-26-000030", "why": "the new notes"},
              {"accession": "0009999999-26-000001", "why": "made up"}]}
```"""
    lb = L.read_reply(reply, ks, "2021-12-15")
    probs = {e.what: e.problem for e in lb.events}
    assert probs["Bought 28 Yellow terminals for $870 million."] == ""
    assert "no link" in probs["S&P raised XPO to BB+."]
    assert "before the five years" in probs["Old plan."]
    assert "not one SEC lists" in probs["New notes."]
    assert [a for a, _ in lb.picks] == ["0001166003-26-000030", "0001166003-24-000005"]
    assert lb.problems and "0009999999-26-000001" in lb.problems[0]
    assert "Yellow" in L.for_the_writer(lb) and "BB+" not in L.for_the_writer(lb)


def test_a_reply_without_json_is_explained(tmp_path):
    with pytest.raises(L.ReplyError, match="no JSON"):
        L.read_reply("Sorry, I cannot browse.", _eight_ks(tmp_path), "2021-12-15")
