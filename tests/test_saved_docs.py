"""Saved companies: documents saved once (with the app's readings of them) fill the upload boxes again, in both
functions, from a drop-down."""
import json
import os
from pathlib import Path

from streamlit.testing.v1 import AppTest

from engine import saved_docs as S

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_MODEL = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"


def test_saved_files_come_back_by_company_and_kind(tmp_path):
    st_ = S.LocalStore(tmp_path)
    co = S.folder_name("XPO, Inc.")                                  # Windows drops a final dot
    st_.save(co, [("model", "m.xlsx", b"abc"), ("tenks", "a.pdf", b"1"), ("tenks", "b.pdf", b"2"),
                           (S.READINGS, "seg__x.json", b"{}")])
    assert st_.listing() == {co: {"model": ["m.xlsx"], "tenks": ["a.pdf", "b.pdf"],
                                           S.READINGS: ["seg__x.json"]}}
    assert st_.read(co, "tenks", "b.pdf") == b"2"
    st_.save("Readings only", [(S.READINGS, "r.json", b"{}")])
    assert "Readings only" not in st_.listing()                    # a company needs documents to be listed
    f = S.SavedFile("m.xlsx", b"abc")
    assert f.getvalue() == b"abc" and f.size == 3                  # stands in for an uploaded file


def test_company_names_make_safe_folder_names():
    assert S.folder_name("  XPO, Inc. ") == "XPO, Inc"
    assert S.folder_name("A/B: C") == "A_B_ C"
    assert S.folder_name("   ") == ""


def test_readings_are_found_by_the_documents_fingerprint(tmp_path):
    from engine.documents import fingerprint
    data = b"a document"
    fp = fingerprint(data)
    (tmp_path / f"{fp[:16]}.json").write_text("{}")
    (tmp_path / f"guidance_{fp}.json").write_text("{}")
    (tmp_path / "other.json").write_text("{}")
    assert sorted(n for n, _ in S.readings_for([data], [tmp_path])) == sorted([f"{fp[:16]}.json",
                                                                               f"guidance_{fp}.json"])


def test_github_saves_every_file_in_one_commit(monkeypatch):
    calls = []

    def fake(self, method, path, body=None, raw=False):
        calls.append((method, path, body))
        return {"": {"default_branch": "main"}, "git/ref/heads/main": {"object": {"sha": "head"}},
                "git/commits/head": {"tree": {"sha": "base"}}, "git/blobs": {"sha": f"blob{len(calls)}"},
                "git/trees": {"sha": "tree"}, "git/commits": {"sha": "new"}}.get(path, {})

    monkeypatch.setattr(S.GitHubStore, "_call", fake)
    S.GitHubStore("team/saved", "token").save("XPO", [("tenks", "a.pdf", b"1"), ("model", "m.xlsx", b"2")])
    paths = [(m, p) for m, p, _ in calls]
    assert paths == [("GET", ""), ("GET", "git/ref/heads/main"), ("GET", "git/commits/head"), ("POST", "git/blobs"),
                     ("POST", "git/blobs"), ("POST", "git/trees"), ("POST", "git/commits"),
                     ("PATCH", "git/refs/heads/main")]
    tree = next(b for m, p, b in calls if p == "git/trees")
    assert tree["base_tree"] == "base" and [e["path"] for e in tree["tree"]] == ["XPO/tenks/a.pdf", "XPO/model/m.xlsx"]
    assert next(b for m, p, b in calls if p == "git/refs/heads/main")["sha"] == "new"


def test_the_github_store_is_used_only_with_both_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("CREDIT_SAVED_DIR", raising=False)
    monkeypatch.setattr(S, "ENV_FILE", tmp_path / "none.env")
    monkeypatch.setenv("SAVED_DOCS_REPO", "team/saved")
    monkeypatch.delenv("SAVED_DOCS_TOKEN", raising=False)
    assert isinstance(S.store(tmp_path), S.LocalStore)
    monkeypatch.setenv("SAVED_DOCS_TOKEN", "t")
    assert isinstance(S.store(tmp_path), S.GitHubStore)


def test_a_saved_company_fills_the_upload_boxes_in_both_functions():
    folder = Path(os.environ["CREDIT_SAVED_DIR"])
    S.LocalStore(folder).save("Test Co", [("model", SAMPLE_MODEL.name, SAMPLE_MODEL.read_bytes())])
    import streamlit as st
    st.cache_data.clear()                         # the list of companies as earlier tests left it
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
    at.session_state["function"] = "Build and Improve the Model"
    at.run()
    assert not at.exception, at.exception
    assert "Test Co" in at.selectbox(key="saved_company").options
    at.selectbox(key="saved_company").set_value("Test Co").run()
    assert not at.exception, at.exception
    captions = " ".join(str(c.value) for c in at.sidebar.caption)
    assert f"Using the saved {SAMPLE_MODEL.name}" in captions                  # the model box is filled
    assert at.checkbox(key="review_sample").disabled                           # so the sample is not needed
    # switching function keeps the company, and its model fills the other function's model box
    at.radio(key="function").set_value("Interpret the Results").run()
    assert not at.exception, at.exception
    assert at.selectbox(key="saved_company").value == "Test Co"
    assert f"Using the saved {SAMPLE_MODEL.name}" in " ".join(str(c.value) for c in at.sidebar.caption)
    assert at.checkbox(key="use_samples").disabled


def test_a_replys_box_is_saved_with_the_company_and_comes_back():
    """A pasted AI reply (deck, model review, sums) was gone at the next visit: it is saved with the picked company."""
    store = S.store(Path(os.environ["CREDIT_SAVED_DIR"]))
    store.save("Reply Co", [("model", SAMPLE_MODEL.name, SAMPLE_MODEL.read_bytes())])
    store.save("Other Co", [("model", SAMPLE_MODEL.name, SAMPLE_MODEL.read_bytes())])

    import streamlit as st

    def visit():
        st.cache_data.clear()
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
        at.run()
        at.selectbox(key="saved_company").set_value("Reply Co").run()
        assert not at.exception, at.exception
        return at

    at = visit()
    at.session_state["deck_reply"] = "the deck's reply"
    at.run()
    assert not at.exception, at.exception
    assert "reply__boxes.json" in store.listing()["Reply Co"][S.READINGS]
    again = visit()
    assert again.session_state["deck_reply"] == "the deck's reply"
    again.selectbox(key="saved_company").set_value("Other Co").run()             # never shown under another company
    assert not again.exception and not again.session_state["deck_reply"]
    assert S.READINGS not in store.listing()["Other Co"] or \
        "reply__boxes.json" not in store.listing()["Other Co"][S.READINGS]


def test_the_store_key_follows_the_settings_without_showing_the_token(monkeypatch, tmp_path):
    monkeypatch.delenv("CREDIT_SAVED_DIR", raising=False)
    monkeypatch.setattr(S, "ENV_FILE", tmp_path / "none.env")
    monkeypatch.delenv("SAVED_DOCS_REPO", raising=False)
    monkeypatch.delenv("SAVED_DOCS_TOKEN", raising=False)
    assert S.store_key(tmp_path).startswith("local:")
    monkeypatch.setenv("SAVED_DOCS_REPO", "team/saved")
    monkeypatch.setenv("SAVED_DOCS_TOKEN", "secret-token")
    k = S.store_key(tmp_path)                       # secrets added later: a new key, so a new store
    assert k.startswith("github:team/saved:") and "secret-token" not in k


def test_github_errors_say_why_the_token_stopped_working(monkeypatch):
    import email.message
    import urllib.error
    import urllib.request
    import pytest
    from engine import saved_docs as sd

    def answer(code, **headers):
        h = email.message.Message()
        for k, v in headers.items():
            h[k.replace("_", "-")] = v

        def fail(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, code, "", h, None)
        monkeypatch.setattr(urllib.request, "urlopen", fail)

    store = sd.GitHubStore("owner/repo", "not-a-real-token")     # as the app makes it: the repository is read first
    for code, headers, says in ((401, {}, "expired, been deleted"), (403, {}, "Read and write"),
                                (403, {"x_ratelimit_remaining": "0"}, "hourly limit"),
                                (404, {}, "could not open the repository")):
        answer(code, **headers)
        with pytest.raises(sd.SaveError, match=says):
            store.listing()


def test_a_storage_failure_never_stops_the_app(monkeypatch):
    """After an update, a store made before it raises the old SaveError class, which `except S.SaveError` wouldn't
    catch: any failure must still show as a message in the box, not as a crash."""
    class SaveError(Exception):                    # a different class with the same name
        pass

    class Broken:
        where = "in the team's private GitHub folder"

        def listing(self):
            raise SaveError("GitHub could not open the repository owner/repo.")

    monkeypatch.setattr(S, "store", lambda folder: Broken())
    monkeypatch.setattr(S, "store_key", lambda folder: "broken-store-for-this-test")
    import streamlit as st
    st.cache_data.clear()
    st.cache_resource.clear()
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
    at.session_state["function"] = "Build and Improve the Model"
    at.run()
    assert not at.exception, at.exception
    assert any("could not open the repository" in str(w.value) for w in at.warning)


def test_the_connection_check_reads_writes_and_warns_about_a_public_repository(monkeypatch):
    import pytest
    from engine import saved_docs as sd
    calls = []

    def fake(self, method, path, body=None, raw=False):
        calls.append((method, path))
        if method == "POST":
            if self.repo == "owner/readonly":
                raise sd.SaveError("GitHub accepts the token but won't let it do this")
            return {"sha": "abc"}
        return {"private": self.repo != "owner/public", "tree": []}
    monkeypatch.setattr(sd.GitHubStore, "_call", fake)
    assert sd.GitHubStore("owner/repo", "t", branch="main").check() == ""
    assert ("POST", "git/blobs") in calls                   # the write test: a loose file, no commit
    assert not any(m == "PATCH" for m, _ in calls)          # no branch is moved
    assert "PUBLIC" in sd.GitHubStore("owner/public", "t", branch="main").check()
    with pytest.raises(sd.SaveError, match="won't let it"):
        sd.GitHubStore("owner/readonly", "t", branch="main").check()


def test_token_problems_say_how_to_fix_the_token_not_to_make_the_repo_public(monkeypatch):
    import io
    import urllib.error
    import urllib.request
    from engine.saved_docs import GitHubStore, SaveError
    for code in (401, 403, 404):
        def boom(*a, code=code, **k):
            raise urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b""))
        monkeypatch.setattr(urllib.request, "urlopen", boom)
        try:
            GitHubStore("owner/repo", "t").check()
        except SaveError as e:
            msg = str(e)
        assert "Contents, Read and write" in msg and "SAVED_DOCS_TOKEN" in msg, (code, msg)
        assert "make it public" not in msg.lower()


def test_the_token_loses_stray_spaces_line_breaks_and_quotes(monkeypatch):
    from engine import saved_docs as S
    monkeypatch.setenv("SAVED_DOCS_TOKEN", ' "github_pat_ABC\n DEF " ')
    monkeypatch.setenv("SAVED_DOCS_REPO", " https://github.com/Owner/saved.git/ ")
    assert S._setting("SAVED_DOCS_TOKEN") == "github_pat_ABCDEF"
    assert S._setting("SAVED_DOCS_REPO") == "Owner/saved"
    g = S.GitHubStore(" Owner/saved ", "github_pat_A B\n")
    assert g.repo == "Owner/saved" and g._token == "github_pat_AB"


def test_settings_under_a_section_of_the_streamlit_secrets_are_found(monkeypatch):
    import streamlit as st
    from engine import saved_docs as S

    class Table(dict):
        pass
    fake = Table(github=Table(SAVED_DOCS_TOKEN="github_pat_X", SAVED_DOCS_REPO="o/r"))
    monkeypatch.setattr(st, "secrets", fake)
    monkeypatch.delenv("SAVED_DOCS_TOKEN", raising=False)
    assert S._setting_from("SAVED_DOCS_TOKEN") == ("github_pat_X", "Streamlit secrets, under [github]")
    monkeypatch.setattr(st, "secrets", Table(SAVED_DOCS_TOKEN="github_pat_NEW", other="x"))
    monkeypatch.setenv("SAVED_DOCS_TOKEN", "github_pat_OLD")      # a value left over in the environment loses
    assert S._setting("SAVED_DOCS_TOKEN") == "github_pat_NEW"


def test_a_missing_path_is_not_reported_as_the_repository(monkeypatch):
    import io
    import urllib.error
    import urllib.request
    from engine.saved_docs import GitHubStore, SaveError

    def boom(req, *a, **k):
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, io.BytesIO(b""))
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    g = GitHubStore("o/r", "t", branch="main")
    try:
        g.listing()
    except SaveError as e:
        assert "git/trees/main" in str(e) and "could not open the repository" not in str(e)


def test_the_check_names_where_each_setting_came_from_and_never_shows_the_token(monkeypatch):
    import io
    import json
    import urllib.request
    from engine import saved_docs as S
    tok = "github_pat_" + "Z" * 82
    monkeypatch.delenv("CREDIT_SAVED_DIR", raising=False)
    monkeypatch.setattr(S, "_streamlit_secret", lambda name: ("", ""))
    monkeypatch.setenv("SAVED_DOCS_TOKEN", tok)
    monkeypatch.setenv("SAVED_DOCS_REPO", "Owner/saved")

    class R(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(req, *a, **k):
        if req.full_url.endswith("/user"):
            return R(json.dumps({"login": "Owner"}).encode())
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, io.BytesIO(b""))
    import urllib.error
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    text = "\n".join(S.diagnose())
    assert "found in environment variable: Owner/saved" in text
    assert "93 characters; a fine-grained token" in text and "accepted by GitHub (account Owner)" in text
    assert "not found for this token (404)" in text
    assert "ZZZ" not in text


def test_the_check_button_shows_its_lines_under_saved_companies(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from test_app import APP
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.run()
    at.sidebar.button(key="saved_diag").click().run()
    assert not at.exception, at.exception
    text = "\n".join(str(m.value) for m in at.sidebar.markdown)
    assert "SAVED_DOCS_REPO" in text and "SAVED_DOCS_TOKEN" in text and "CREDIT_SAVED_DIR is set" in text


def test_the_repository_address_has_no_trailing_slash_and_a_good_token_lists(monkeypatch):
    """The live bug (Dec 2026): GET .../repos/owner/name/ (slash at the end) is 'not found' on GitHub, so a good
    token showed 'could not open the repository'. A fake GitHub that, like the real one, refuses the slash."""
    import io
    import json as js
    import urllib.error
    import urllib.request
    from engine import saved_docs as S
    seen = []

    class R(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def github(req, *a, **k):
        url = req.full_url.split("?")[0]
        seen.append((req.get_method(), url))
        base = "https://api.github.com/repos/Owner/saved"
        if url.endswith("/"):
            raise urllib.error.HTTPError(req.full_url, 404, "x", {}, io.BytesIO(b""))
        if url == base:
            return R(js.dumps({"default_branch": "main", "private": True}).encode())
        if url == base + "/git/trees/main":
            return R(js.dumps({"tree": []}).encode())
        if url == base + "/git/blobs":
            return R(js.dumps({"sha": "abc"}).encode())
        if url == "https://api.github.com/user":
            return R(js.dumps({"login": "Owner"}).encode())
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, io.BytesIO(b""))
    monkeypatch.setattr(urllib.request, "urlopen", github)
    g = S.GitHubStore("Owner/saved", "github_pat_x")
    assert g.check() == "" and g.listing() == {}
    assert ("GET", "https://api.github.com/repos/Owner/saved") in seen
    monkeypatch.delenv("CREDIT_SAVED_DIR", raising=False)
    monkeypatch.setattr(S, "_streamlit_secret", lambda name: ("", ""))
    monkeypatch.setenv("SAVED_DOCS_TOKEN", "github_pat_x")
    monkeypatch.setenv("SAVED_DOCS_REPO", "Owner/saved")
    text = "\n".join(S.diagnose())
    assert "Reading and a test write (nothing is committed): works." in text
    assert "Listing the saved companies: works (0 saved so far)." in text
