"""The SEC_USER_AGENT setting: SEC asks automated tools for a name and email; it goes to sec.gov and nowhere else."""
from engine import keys


def test_sec_gets_the_name_and_email_and_no_other_site_does(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test Team test@example.org")
    for url in ("https://data.sec.gov/api/xbrl/companyfacts/CIK0001166003.json",
                "https://www.sec.gov/files/company_tickers.json", "https://efts.sec.gov/LATEST/search-index?q=x"):
        assert keys.agent(url) == {"User-Agent": "Test Team test@example.org"}, url
    for url in ("https://www.alphavantage.co/query?function=GLOBAL_QUOTE", "https://api.stlouisfed.org/fred/x",
                "https://notsec.gov.example.com/", "https://sec.gov.evil.example/"):
        assert "test@example.org" not in keys.agent(url)["User-Agent"], url


def test_without_the_setting_sec_gets_the_placeholder(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "")
    monkeypatch.setattr(keys, "ENV_FILE", keys.ENV_FILE.with_name("no-such-file.env"))
    assert keys.agent("https://data.sec.gov/x") == {"User-Agent": keys.SEC_FALLBACK}
