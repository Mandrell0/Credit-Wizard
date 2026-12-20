"""Milestone 19 part D: the optional FINRA TRACE lookup. The network is never used: `_post` is replaced."""
import base64
import datetime as dt
import json
import urllib.error

import pytest

from engine import finra

CUSIP = "98379KAB8"


@pytest.fixture
def key(monkeypatch):
    vals = {finra.CLIENT_ID: "my-id", finra.CLIENT_SECRET: "my-secret"}
    monkeypatch.setattr(finra.keys, "secret", lambda n: vals.get(n, ""))
    finra._token.clear()
    yield vals
    finra._token.clear()


class FakeFinra:
    """Answers the token call, then the query call, recording what was sent."""

    def __init__(self, query=(200, "[]"), token=(200, json.dumps({"access_token": "tok", "expires_in": 1799}))):
        self.token, self.query, self.calls = token, query, []

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, headers, body))
        if url.startswith(finra.TOKEN_URL.split("?")[0]):
            return self.token
        return self.query


TRADES = [
    {"cusip": CUSIP, "tradeExecutionDate": "2026-12-16", "lastSalePrice": 101.0, "quantity": 2000000,
     "maturityDate": "2031-06-01", "yield": 6.8},
    {"cusip": CUSIP, "tradeExecutionDate": "2026-12-18", "lastSalePrice": 101.5, "quantity": 1000000,
     "maturityDate": "2031-06-01", "yield": 6.7},
]


def test_off_without_a_key(monkeypatch):
    monkeypatch.setattr(finra.keys, "secret", lambda n: "")
    called = []
    monkeypatch.setattr(finra, "_post", lambda *a: called.append(a))
    assert not finra.enabled()
    pts, msg = finra.fetch_trades(CUSIP)
    assert pts == [] and "no FINRA key" in msg and not called


def test_saved_reply_gives_price_points(key, monkeypatch):
    fake = FakeFinra(query=(200, json.dumps(TRADES)))
    monkeypatch.setattr(finra, "_post", fake)
    pts, msg = finra.fetch_trades(CUSIP.lower(), days=10, today=dt.date(2026, 12, 20))
    assert [(p.day, p.price, p.size) for p in pts] == [("2026-12-16", 101.0, 2e6), ("2026-12-18", 101.5, 1e6)]
    assert pts[0].source == "FINRA TRACE" and "2 trades" in msg and "2026-12-18" in msg
    # token call: basic auth with the id and secret, nothing else
    url, headers, body = fake.calls[0]
    assert url == finra.TOKEN_URL and body is None
    assert base64.b64decode(headers["Authorization"].split()[1]).decode() == "my-id:my-secret"
    # query: bearer token, our CUSIP and the date range only
    url, headers, body = fake.calls[1]
    assert url == "https://api.finra.org/data/group/fixedIncomeMarket/name/" + finra.DATASET
    assert headers["Authorization"] == "Bearer tok"
    sent = json.loads(body)
    assert sent["compareFilters"][0]["fieldValue"] == CUSIP
    assert sent["dateRangeFilters"][0]["startDate"] == "2026-12-10"
    assert "my-secret" not in body.decode() and "my-secret" not in json.dumps(headers)


def test_token_is_reused(key, monkeypatch):
    fake = FakeFinra(query=(200, json.dumps(TRADES)))
    monkeypatch.setattr(finra, "_post", fake)
    finra.fetch_trades(CUSIP)
    finra.fetch_trades(CUSIP)
    assert sum(1 for c in fake.calls if c[0] == finra.TOKEN_URL) == 1


def test_dataset_name_can_be_set_in_env(key, monkeypatch):
    key[finra.DATASET_SETTING] = "someOtherDataset"
    fake = FakeFinra(query=(200, json.dumps(TRADES)))
    monkeypatch.setattr(finra, "_post", fake)
    finra.fetch_trades(CUSIP)
    assert fake.calls[1][0].endswith("/name/someOtherDataset")


def test_latest_price(key, monkeypatch):
    monkeypatch.setattr(finra, "_post", FakeFinra(query=(200, json.dumps(TRADES))))
    got = finra.latest_price(CUSIP, today=dt.date(2026, 12, 20))
    assert got["price"] == 101.5 and got["day"] == "2026-12-18" and got["trades"] == 2
    assert got["vwap_5d"] == pytest.approx((101.0 * 2 + 101.5) / 3)


@pytest.mark.parametrize("token, query, words", [
    ((401, ""), (200, "[]"), "did not accept the key"),
    ((500, ""), (200, "[]"), "sign-in service answered with an error"),
    ((200, "not json"), (200, "[]"), "could not read"),
    ((200, json.dumps({"access_token": "t"})), (403, "{}"), "paid FINRA licence"),
    ((200, json.dumps({"access_token": "t"})), (404, "{}"), "no dataset named"),
    ((200, json.dumps({"access_token": "t"})), (400, "{}"), "did not accept the query"),
    ((200, json.dumps({"access_token": "t"})), (401, "{}"), "expired or was refused"),
    ((200, json.dumps({"access_token": "t"})), (503, ""), "error (503)"),
    ((200, json.dumps({"access_token": "t"})), (204, ""), "no trades"),
    ((200, json.dumps({"access_token": "t"})), (200, "[]"), "no trades"),
    ((200, json.dumps({"access_token": "t"})), (200, "<html>"), "could not be read"),
    ((200, json.dumps({"access_token": "t"})), (200, json.dumps([{"a": 1}])), "could not be read"),
])
def test_failures_return_a_plain_message(key, monkeypatch, token, query, words):
    monkeypatch.setattr(finra, "_post", FakeFinra(query=query, token=token))
    pts, msg = finra.fetch_trades(CUSIP)
    assert pts == [] and words in msg


def test_network_down_and_surprises_never_raise(key, monkeypatch):
    def down(*a):
        raise urllib.error.URLError("no route")
    monkeypatch.setattr(finra, "_post", down)
    assert finra.fetch_trades(CUSIP) == ([], "FINRA could not be reached (no internet, or the service is down)")

    def odd(*a):
        raise RuntimeError("boom")
    monkeypatch.setattr(finra, "_post", odd)
    pts, msg = finra.fetch_trades(CUSIP)
    assert pts == [] and "RuntimeError" in msg
    assert finra.latest_price(CUSIP)["price"] is None


def test_bad_cusip_not_sent(key, monkeypatch):
    called = []
    monkeypatch.setattr(finra, "_post", lambda *a: called.append(a))
    pts, msg = finra.fetch_trades("XPO 7.125 2031")
    assert pts == [] and "CUSIP" in msg and not called


def test_how_to_get_a_key():
    steps = finra.how_to_get_a_key()
    text = " ".join(steps)
    assert len(steps) >= 4 and "developer.finra.org" in text
    assert "FINRA_CLIENT_ID" in text and "FINRA_CLIENT_SECRET" in text
