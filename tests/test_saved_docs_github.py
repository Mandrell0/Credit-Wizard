"""Saved companies against a fake GitHub that behaves like the real API (Dec 2026, after the live bug): a private
repository with one "Initial commit", refs, commits, trees, blobs and raw contents kept in memory. It refuses
addresses that end in a slash, as GitHub does, which is what made a good token read as "could not open the
repository". Proves the round trip: save, list, load, save again on top, and the app's own Save and load buttons."""
import base64
import hashlib
import io
import json
import urllib.error
import urllib.parse
import urllib.request

import pytest

from engine import saved_docs as S

REPO = "Owner/credit-wizard-saved"
TOKEN = "github_pat_" + "A" * 82
API = f"https://api.github.com/repos/{REPO}"


class _Resp(io.BytesIO):
    def __init__(self, data: bytes, status: int = 200):
        super().__init__(data)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeGitHub:
    """Just enough of GitHub's git database API for the store. Objects are kept by a hash of their content."""

    def __init__(self, token: str = TOKEN):
        self.token, self.blobs, self.trees, self.commits, self.calls = token, {}, {}, {}, []
        readme = self._blob(b"# saved\n")
        tree = self._tree({"README.md": readme})
        self.refs = {"main": self._commit(tree, [], "Initial commit")}
        self.race = 0                    # how many ref updates to refuse as "not a fast forward"

    def _sha(self, kind: str, payload) -> str:
        return hashlib.sha1((kind + json.dumps(payload, sort_keys=True, default=str)).encode()).hexdigest()

    def _blob(self, data: bytes) -> str:
        sha = self._sha("blob", base64.b64encode(data).decode())
        self.blobs[sha] = data
        return sha

    def _tree(self, files: dict) -> str:                 # {path: blob sha}, flat
        sha = self._sha("tree", files)
        self.trees[sha] = dict(files)
        return sha

    def _commit(self, tree: str, parents: list, msg: str) -> str:
        sha = self._sha("commit", [tree, parents, msg])
        self.commits[sha] = {"tree": tree, "parents": parents, "message": msg}
        return sha

    def files(self) -> dict:
        return {p: self.blobs[s] for p, s in self.trees[self.commits[self.refs["main"]]["tree"]].items()}

    def __call__(self, req, timeout=None):
        url, method = req.full_url, req.get_method()
        self.calls.append((method, url))
        body = json.loads(req.data) if req.data else None
        if req.headers.get("Authorization") != f"Bearer {self.token}":
            return self._err(req, 404)                    # a private repository the token can't see
        parsed = urllib.parse.urlsplit(url)
        path, query = parsed.path, urllib.parse.parse_qs(parsed.query)
        if path.endswith("/"):
            return self._err(req, 404)                    # GitHub: no slash at the end
        if path == "/user":
            return self._ok({"login": "Owner"})
        base = f"/repos/{REPO}"
        if not path.startswith(base):
            return self._err(req, 404)
        rest = path[len(base):]
        if rest == "" and method == "GET":
            return self._ok({"full_name": REPO, "private": True, "default_branch": "main"})
        if rest.startswith("/git/trees/") and method == "GET":
            ref = rest[len("/git/trees/"):]
            if ref not in self.refs:
                return self._err(req, 404)
            files = self.trees[self.commits[self.refs[ref]]["tree"]]
            return self._ok({"tree": [{"path": p, "type": "blob", "sha": s} for p, s in files.items()],
                             "truncated": False})
        if rest == "/git/blobs" and method == "POST":
            return self._ok({"sha": self._blob(base64.b64decode(body["content"]))}, 201)
        if rest.startswith("/git/ref/heads/") and method == "GET":
            b = rest[len("/git/ref/heads/"):]
            return self._ok({"object": {"sha": self.refs[b]}}) if b in self.refs else self._err(req, 404)
        if rest.startswith("/git/commits/") and method == "GET":
            c = self.commits.get(rest[len("/git/commits/"):])
            return self._ok({"tree": {"sha": c["tree"]}}) if c else self._err(req, 404)
        if rest == "/git/trees" and method == "POST":
            files = dict(self.trees[body["base_tree"]])
            for e in body["tree"]:
                parts = e["path"].split("/")
                if any(x in ("", ".", "..") for x in parts):
                    return self._err(req, 422, "tree.path contains a malformed path component")
                files[e["path"]] = e["sha"]
            return self._ok({"sha": self._tree(files)}, 201)
        if rest == "/git/commits" and method == "POST":
            return self._ok({"sha": self._commit(body["tree"], body["parents"], body["message"])}, 201)
        if rest.startswith("/git/refs/heads/") and method == "PATCH":
            b = rest[len("/git/refs/heads/"):]
            if self.race:
                self.race -= 1
                other = self._commit(self.commits[self.refs[b]]["tree"], [self.refs[b]], "someone else")
                self.refs[b] = other
                return self._err(req, 422, "Update is not a fast forward")
            if self.refs[b] not in self.commits[body["sha"]]["parents"]:
                return self._err(req, 422, "Update is not a fast forward")
            self.refs[b] = body["sha"]
            return self._ok({"object": {"sha": body["sha"]}})
        if rest.startswith("/contents/") and method == "GET":
            want = urllib.parse.unquote(rest[len("/contents/"):])
            files = self.files() if query.get("ref", ["main"])[0] == "main" else {}
            if want not in files:
                return self._err(req, 404)
            return _Resp(files[want])
        return self._err(req, 404)

    @staticmethod
    def _ok(obj, status=200):
        return _Resp(json.dumps(obj).encode(), status)

    @staticmethod
    def _err(req, code, message="Not Found"):
        raise urllib.error.HTTPError(req.full_url, code, message, {},
                                     io.BytesIO(json.dumps({"message": message}).encode()))


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.delenv("CREDIT_SAVED_DIR", raising=False)
    monkeypatch.setattr(S, "_streamlit_secret", lambda name: ("", ""))
    monkeypatch.setenv("SAVED_DOCS_REPO", REPO)
    monkeypatch.setenv("SAVED_DOCS_TOKEN", TOKEN)
    return fake


def test_a_good_token_on_a_near_empty_repo_checks_lists_saves_loads_and_saves_again(github, tmp_path):
    store = S.store(tmp_path)
    assert isinstance(store, S.GitHubStore)
    assert store.check() == ""
    assert store.listing() == {}                                       # only a README: no companies yet
    company = S.folder_name("AT&T, Inc. (Test) Ünïcode")
    store.save(company, [("pitch_deck", "Q3 deck v2.pptx", b"deck-bytes"),
                         ("guidance", "10-Q, Sep 30 (final).pdf", b"%PDF-1"),
                         (S.READINGS, "extract__abc.json", b"{}")])
    got = store.listing()
    assert got == {company: {"pitch_deck": ["Q3 deck v2.pptx"], "guidance": ["10-Q, Sep 30 (final).pdf"],
                             S.READINGS: ["extract__abc.json"]}}
    assert store.read(company, "pitch_deck", "Q3 deck v2.pptx") == b"deck-bytes"
    assert store.read(company, "guidance", "10-Q, Sep 30 (final).pdf") == b"%PDF-1"
    store.save(company, [("pitch_report", "report.pdf", b"%PDF-2")])          # a second save keeps the first
    assert set(S.store(tmp_path).listing()[company]) == {"pitch_deck", "guidance", S.READINGS, "pitch_report"}
    assert "README.md" in github.files()
    assert not [u for _, u in github.calls if urllib.parse.urlsplit(u).path.endswith("/")]


def test_a_file_name_with_a_slash_or_dots_is_saved_where_the_list_sees_it(github, tmp_path):
    store = S.store(tmp_path)
    store.save("Acme", [("pitch_deck", "drafts/final deck.pptx", b"a"), ("guidance", "..", b"b")])
    assert store.listing() == {"Acme": {"pitch_deck": ["drafts_final deck.pptx"], "guidance": ["file"]}}
    assert store.read("Acme", "pitch_deck", "drafts_final deck.pptx") == b"a"


def test_a_save_that_races_another_is_made_again_on_top_of_it(github, tmp_path):
    github.race = 1
    store = S.store(tmp_path)
    store.save("Acme", [("pitch_deck", "deck.pptx", b"a")])
    assert store.listing() == {"Acme": {"pitch_deck": ["deck.pptx"]}}
    assert [c["message"] for c in github.commits.values()].count("someone else") == 1


def test_a_token_without_access_still_says_so_and_the_check_shows_each_step(github, tmp_path):
    text = "\n".join(S.diagnose())
    assert "accepted by GitHub (account Owner)" in text and "opens (private; default branch main)" in text
    assert "Reading and a test write (nothing is committed): works." in text
    assert "Listing the saved companies: works (0 saved so far)." in text
    github.token = "github_pat_other"
    with pytest.raises(S.SaveError, match="could not open the repository"):
        S.store(tmp_path).listing()


def test_the_apps_save_and_load_buttons_round_trip_through_github(github, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from test_app import APP
    from test_pitch_update import _deck_bytes
    pptx = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    st.cache_data.clear()
    st.cache_resource.clear()
    at = AppTest.from_file(APP, default_timeout=180)
    at.session_state["function"] = "Monitor a Position"
    at.run()
    assert not at.exception, at.exception
    assert any("Connected to the team's private GitHub folder" in str(c.value) for c in at.sidebar.caption)
    assert not at.sidebar.error, [e.value for e in at.sidebar.error]
    at.file_uploader(key="pu_deck").set_value(("Acme pitch.pptx", _deck_bytes(), pptx)).run()
    at.sidebar.text_input(key="save_as").set_value("Acme Round Trip").run()
    at.sidebar.button(key="save_uploads").click().run()
    assert not at.exception, at.exception
    assert any("Saved 1 document" in str(s.value) for s in at.sidebar.success), [e.value for e in at.sidebar.error]
    assert "Acme Round Trip/pitch_deck/Acme pitch.pptx" in github.files()
    st.cache_data.clear()
    again = AppTest.from_file(APP, default_timeout=180)
    again.session_state["function"] = "Monitor a Position"
    again.run()
    again.sidebar.selectbox(key="saved_company").set_value("Acme Round Trip").run()
    assert not again.exception, again.exception
    side = "\n".join(str(c.value) for c in again.sidebar.caption)
    side = "\n".join(str(c.value) for c in list(again.caption) + list(again.markdown))
    assert "Using the saved Acme pitch.pptx" in side and "✓ Acme pitch.pptx" in side
