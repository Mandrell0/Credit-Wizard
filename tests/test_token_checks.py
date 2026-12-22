"""The two token checks: a warning when the app opens and the GitHub token is bad or about to expire, and the block on
committing a key. No network; every token here is made up, and put together from pieces so this file passes its own
check."""
import datetime as dt
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_saved_docs_github import REPO, TOKEN, github  # noqa: F401  (a fixture)

from engine import saved_docs as S
from engine import token_watch as W

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_secrets as C  # noqa: E402

TODAY = dt.date(2027, 1, 1)
FAKE = "github" + "_pat_" + "B" * 60


def early(monkeypatch, tmp_path, ends=None):
    monkeypatch.setattr(W, "expiry", lambda token: ends)
    return W.early(REPO, TOKEN, lambda: S.store(tmp_path), TODAY)


def test_a_good_token_says_nothing(github, monkeypatch, tmp_path):  # noqa: F811
    assert early(monkeypatch, tmp_path) == [] == early(monkeypatch, tmp_path, dt.date(2027, 6, 1))
    assert W.early("", "", None) == []                               # not set up


def test_a_bad_token_is_an_error_and_is_never_shown(github, monkeypatch, tmp_path):  # noqa: F811
    github.token = "another"
    [(level, msg)] = early(monkeypatch, tmp_path)
    assert level == "error" and "before you start" in msg and TOKEN not in msg


def test_a_token_about_to_expire_is_a_warning(github, monkeypatch, tmp_path):  # noqa: F811
    [(level, msg)] = early(monkeypatch, tmp_path, dt.date(2027, 1, 8))
    assert level == "warning" and "expires in 7 days (2027-01-08)" in msg


def test_half_the_settings_and_a_slow_github():
    assert "SAVED_DOCS_REPO is missing" in W.early("", TOKEN, None)[0][1]
    assert "SAVED_DOCS_TOKEN is missing" in W.early(REPO, "", None)[0][1]

    class Slow:
        def check(self):
            time.sleep(1)
    start = time.time()
    assert W.early(REPO, TOKEN, Slow, wait=0.1) == [] and time.time() - start < 0.9


def test_expiry_reads_githubs_header(monkeypatch):
    class Answer:
        headers = {W.EXPIRES: "2027-01-15 05:00:00 UTC"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(W.urllib.request, "urlopen", lambda *a, **k: Answer())
    assert W.expiry(TOKEN) == dt.date(2027, 1, 15)
    monkeypatch.setattr(Answer, "headers", {})
    assert W.expiry(TOKEN) is None


def test_the_app_opens_with_the_warning_on_every_function(github, monkeypatch):  # noqa: F811
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from test_app import APP
    github.token = "another"
    st.cache_data.clear()
    st.cache_resource.clear()
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    assert any("fix this before you start" in e.value for e in at.main.error)
    at.radio(key="function").set_value("Monitor a Position").run()
    assert any("fix this before you start" in e.value for e in at.main.error)
    st.cache_data.clear()
    st.cache_resource.clear()


# ------------------------------------------------------------------------------------------- the block on commits
def test_shapes_and_own_values_are_found_and_never_printed(tmp_path):
    env = tmp_path / ".env"
    env.write_text("FRED_API_KEY=abcdef0123456789\nSAVED_DOCS_REPO=owner/some-long-name\nEIA_API_KEY=\n")
    own = C.own_values([env])
    assert own == {"abcdef0123456789": "FRED_API_KEY"}
    found = C.look(f"x = '{FAKE}' and abcdef0123456789", own)
    assert len(found) == 2 and not any(FAKE in f or "abcdef" in f for f in found)
    assert C.look("SAVED_DOCS_TOKEN starts with github_pat_ or ghp_", own) == []
    assert all(C.SECRET_FILES.search(n) for n in (".env", ".streamlit/secrets.toml", "a/b.pem", ".env.local"))
    assert not any(C.SECRET_FILES.search(n) for n in (".env.example", "engine/keys.py", ".streamlit/config.toml"))


def test_git_refuses_a_commit_with_a_token_and_allows_a_clean_one(tmp_path):
    def git(*a):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=tmp_path,
                              capture_output=True, text=True)
    if git("init", "-q").returncode:
        pytest.skip("git is not here")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "check_secrets.py").write_bytes((ROOT / "scripts" / "check_secrets.py").read_bytes())
    done = subprocess.run([sys.executable, "scripts/check_secrets.py", "--install"], cwd=tmp_path, capture_output=True,
                          text=True)
    assert "Installed" in done.stdout, done.stderr
    git("add", ".")
    first = git("commit", "-m", "clean")
    assert first.returncode == 0, first.stdout + first.stderr
    (tmp_path / "a b.py").write_text(f"token = '{FAKE}'\n")
    git("add", ".")
    no = git("commit", "-m", "leak")
    said = no.stdout + no.stderr
    assert no.returncode != 0 and "STOPPED" in said and "a b.py: a GitHub token" in said and FAKE not in said
    (tmp_path / "a b.py").write_text("token = saved_setting()\n")
    (tmp_path / ".env").write_text("X=1\n")
    git("add", ".")
    assert ".env: a file that holds passwords" in "".join((lambda r: (r.stdout, r.stderr))(git("commit", "-m", "env")))
    git("rm", "-q", "--cached", ".env")
    assert git("commit", "-m", "fixed").returncode == 0
    assert "leak" not in git("log", "--oneline").stdout


def test_no_file_in_the_project_holds_a_key():
    got = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_secrets.py"), "--all"], cwd=ROOT,
                         capture_output=True, text=True)
    if "could not run" in got.stderr:
        pytest.skip("not a git checkout")
    assert got.returncode == 0, got.stdout
