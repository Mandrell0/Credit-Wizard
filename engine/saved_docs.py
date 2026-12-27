"""Saved companies: each company's uploaded documents, and the app's readings of them, kept so anyone using the
app can reload them from a drop-down instead of uploading (and reading) them again.

Where they are kept:
- a private GitHub repository, when SAVED_DOCS_REPO ("owner/name") and SAVED_DOCS_TOKEN are set (the Streamlit
  secrets on the live app, or .env): lasts through restarts and updates;
- otherwise a folder next to the app (saved_companies/), for use on one computer.

Layout: <company>/<kind>/<file name>; the readings sit in <company>/readings/. The token is never shown or logged.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

KINDS = {"bond_models": "Models (bond function)", "bond_documents": "Indenture, credit agreements and 10-Q",
         "model": "Model (model function)", "tenks": "10-Ks", "guidance": "Guidance documents",
         "pasted": "Pasted text (earnings call and the like)",
         "pitch_deck": "Pitch deck", "pitch_report": "Pitch report",
         "sec_documents": "Pulled from SEC"}
READINGS = "readings"
PASTED_KIND = "pasted"             # text pasted instead of a PDF: one file per document, with its parts
SEC_KIND = "sec_documents"         # what was pulled from SEC, in up to two files:
SEC_FILE = "sec_pull.json"         # the bond function's debt documents: which ones (pulled again when loaded)
CORE_FILE = "sec_filings.json.gz"  # the 10-Ks, latest 10-Q and earnings release, with their text
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class SaveError(Exception):
    pass


@dataclass
class SavedFile:
    """A saved document that behaves like an uploaded file (name, getvalue)."""
    name: str
    data: bytes

    def getvalue(self) -> bytes:
        return self.data

    def read(self) -> bytes:
        return self.data

    @property
    def size(self) -> int:
        return len(self.data)


def folder_name(company: str) -> str:
    """A safe folder name for a company ("XPO, Inc." stays readable)."""
    name = re.sub(r"[^\w .,&'()-]", "_", (company or "").strip()).strip(" .")
    return name[:80]


def file_name(name: str) -> str:
    """An uploaded file's name as a single path part: no folders hidden in it (a slash would bury the file where the
    list can't see it), and never "." or ".."."""
    n = re.sub(r"[/\\]+", "_", str(name or "")).strip()
    return n if n.strip(".") else "file"


def pasted_name(name: str) -> str:
    """The file name for a pasted document called name: only characters every computer allows."""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(name or "")).strip(" .")
    return f"{n[:100].strip(' .') or 'Pasted text'}.json"


def _streamlit_secret(name: str) -> tuple:
    """(value, where) from the Streamlit secrets: a top-level line, else inside any [section] (e.g. [github])."""
    try:
        import streamlit as st
        sec = st.secrets
        v = sec.get(name)
        if v not in (None, "") and not hasattr(v, "keys"):
            return str(v), "Streamlit secrets"
        for section in list(sec.keys()):
            table = sec.get(section)
            if hasattr(table, "keys") and table.get(name) not in (None, ""):
                return str(table.get(name)), f"Streamlit secrets, under [{section}]"
    except Exception:                                   # noqa: BLE001  (no secrets file, or one that won't parse)
        pass
    return "", ""


def _clean(name: str, value: str) -> str:
    """The token loses every space, tab and line break (a paste can split it); both lose wrapping quotes; the repo
    also loses a pasted https://github.com/ address and .git."""
    v = str(value).strip().strip('"').strip("'").strip()
    if name == "SAVED_DOCS_TOKEN":
        return re.sub(r"\s+", "", v)
    v = re.sub(r"^(https?://)?(www\.)?github\.com/", "", v, flags=re.I)
    return re.sub(r"\.git$", "", v.strip().strip("/")).strip().strip("/")


def _setting_from(name: str) -> tuple:
    """(value, where it came from). The Streamlit secrets come first: they are what the live app's Secrets box
    holds, and reading them picks up an edit straight away. Then the environment, then the project's .env."""
    v, where = _streamlit_secret(name)
    if v.strip():
        return _clean(name, v), where
    v = os.environ.get(name, "")
    if v.strip():
        return _clean(name, v), "environment variable"
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            k, _, val = line.partition("=")
            if k.strip() == name and val.strip():
                return _clean(name, val), ".env file"
    except OSError:
        pass
    return "", ""


def _setting(name: str) -> str:
    return _setting_from(name)[0]


def diagnose(timeout: int = 20) -> list:
    """Plain lines on the GitHub connection, for the Saved Companies box. Never shows the token or any part of it:
    only where it was found, its length and what kind of token it looks like."""
    repo, repo_from = _setting_from("SAVED_DOCS_REPO")
    token, token_from = _setting_from("SAVED_DOCS_TOKEN")
    lines = [f"SAVED_DOCS_REPO: {'found in ' + repo_from + ': ' + repo if repo else 'not found'}."]
    if not token:
        lines.append("SAVED_DOCS_TOKEN: not found.")
    else:
        kind = ("a fine-grained token (starts with github_pat_)" if token.startswith("github_pat_") else
                "a classic token (starts with ghp_)" if token.startswith("ghp_") else
                "not a GitHub personal access token (it should start with github_pat_)")
        lines.append(f"SAVED_DOCS_TOKEN: found in {token_from}; {len(token)} characters; {kind}.")
    if os.environ.get("CREDIT_SAVED_DIR"):
        lines.append("CREDIT_SAVED_DIR is set, so a folder is used instead of GitHub (tests).")
        return lines
    if not (repo and token):
        lines.append("Both settings are needed: until then, saved documents stay in the app's own folder.")
        return lines

    def get(path: str) -> tuple:
        req = urllib.request.Request(f"{GitHubStore.API}/{path}", headers={
            "Authorization": f"Bearer {token}", "User-Agent": "CreditWizard", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, {}
        except urllib.error.URLError:
            return None, {}
    code, me = get("user")
    if code is None:
        lines.append("GitHub could not be reached from the app.")
        return lines
    lines.append("The token: " + (f"accepted by GitHub (account {me.get('login', '?')})." if code == 200 else
                                  "rejected by GitHub (401: expired, deleted or copied wrong)." if code == 401 else
                                  f"GitHub answered {code}."))
    code, info = get(f"repos/{repo}")
    lines.append(f"The repository {repo}: " + (
        f"opens ({'private' if info.get('private') else 'PUBLIC'}; default branch {info.get('default_branch')})."
        if code == 200 else
        "not found for this token (404): the name is wrong, or the token was not given this repository." if code == 404
        else f"GitHub answered {code}."))
    if code != 200:
        return lines
    g = GitHubStore(repo, token)                         # the same calls the app makes, step by step
    for label, step in (("Reading and a test write (nothing is committed)", g.check),
                        ("Listing the saved companies", lambda: f"{len(g.listing())} saved so far")):
        try:
            out = step()
            lines.append(f"{label}: works" + (f" ({out})." if out else "."))
        except Exception as e:                            # noqa: BLE001
            lines.append(f"{label}: failed: {e}")
    return lines


# ------------------------------------------------------------------------------------------------ on this computer

class LocalStore:
    where = "on this computer"

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def listing(self) -> dict:
        """{company: {kind: [file names]}}."""
        out = {}
        if not self.folder.exists():
            return out
        for c in sorted(p for p in self.folder.iterdir() if p.is_dir()):
            kinds = {k.name: sorted(f.name for f in k.iterdir() if f.is_file()) for k in c.iterdir() if k.is_dir()}
            if any(v for k, v in kinds.items() if k != READINGS):
                out[c.name] = kinds
        return out

    def names(self, company: str, kind: str) -> list:
        """The file names in one folder ([] when there is none)."""
        p = self.folder / company / kind
        return sorted(f.name for f in p.iterdir() if f.is_file()) if p.is_dir() else []

    def read(self, company: str, kind: str, name: str) -> bytes:
        return (self.folder / company / kind / name).read_bytes()

    def save(self, company: str, items: list) -> None:
        """items: [(kind, file name, bytes)]."""
        for kind, name, data in items:
            p = self.folder / company / kind / file_name(name)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)


# ------------------------------------------------------------------------------------------------ private GitHub

FIX_TOKEN = ("To fix it: on GitHub, Settings, Developer settings, Personal access tokens, Fine-grained tokens, "
             "Generate new token; Repository access: Only select repositories, the saved-documents repository; "
             "Permissions: Contents, Read and write. Then in Streamlit (the app's Settings, Secrets) set "
             "SAVED_DOCS_TOKEN to the new token and SAVED_DOCS_REPO to \"owner/name\" of that repository, and save.")


class GitHubStore:
    where = "in the team's private GitHub folder"
    API = "https://api.github.com"

    def __init__(self, repo: str, token: str, branch: str = ""):
        self.repo, self._token = _clean("SAVED_DOCS_REPO", repo), _clean("SAVED_DOCS_TOKEN", token)
        self.branch = branch

    def url(self, path: str) -> str:
        """The API address. The repository itself has no slash after its name: GitHub answers "not found" for
        .../repos/owner/name/ (the bug behind "could not open the repository" with a good token, Dec 2026)."""
        base = f"{self.API}/repos/{self.repo}"
        return f"{base}/{path}" if path else base

    def _call(self, method: str, path: str, body: Optional[dict] = None, raw: bool = False):
        req = urllib.request.Request(
            self.url(path), method=method,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers={"Authorization": f"Bearer {self._token}", "User-Agent": "CreditWizard",
                     "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise SaveError("GitHub no longer accepts the token in SAVED_DOCS_TOKEN: it has expired, been deleted "
                                "or regenerated on GitHub, or was copied wrong. " + FIX_TOKEN) from None
            if e.code in (403, 429) and (e.headers.get("x-ratelimit-remaining") == "0" or e.headers.get("retry-after")):
                raise SaveError("GitHub's hourly limit for this token is used up. It resets within the hour; "
                                "nothing needs changing.") from None
            if e.code == 403:
                raise SaveError("GitHub accepts the token but won't let it do this: in the token's settings on "
                                "GitHub, Contents must be 'Read and write' for this repository. " + FIX_TOKEN
                                ) from None
            if e.code == 404 and path == "git/blobs":
                raise SaveError("The token can read the repository but not write to it: Contents must be 'Read and "
                                "write'. " + FIX_TOKEN) from None
            if e.code == 404 and path != "":
                raise SaveError(f"GitHub answered 'not found' for {path.split('?')[0]} in {self.repo} (the "
                                "repository itself opens).") from None
            if e.code == 404:
                raise SaveError(f"GitHub could not open the repository {self.repo}. Either the name in "
                                "SAVED_DOCS_REPO is wrong, or (most often) the token in SAVED_DOCS_TOKEN has no "
                                "access to it: GitHub answers 'not found' for a private repository the token cannot "
                                "see. Keep the repository private and give the token access instead: " + FIX_TOKEN
                                ) from None
            if e.code == 409:
                raise SaveError(f"The repository {self.repo} is empty: add a README file to it on GitHub "
                                "once, then try again.") from None
            try:
                why = str(json.loads(e.read() or b"{}").get("message") or "")
            except Exception:                            # noqa: BLE001
                why = ""
            err = SaveError(f"GitHub answered {e.code}" + (f": {why}" if why else "") + ".")
            err.code = e.code
            raise err from None
        except urllib.error.URLError:
            raise SaveError("Could not reach GitHub.") from None
        return data if raw else (json.loads(data) if data else {})

    def _branch(self) -> str:
        if not self.branch:
            self.branch = self._call("GET", "")["default_branch"]
        return self.branch

    def check(self) -> str:
        """Raises SaveError if the token cannot read AND write the repository; returns a warning ("" if none).
        The write test makes a tiny loose file that no folder points to (GitHub clears those away), so nothing in
        the repository changes."""
        info = self._call("GET", "")
        self._call("GET", f"git/trees/{self._branch()}")
        self._call("POST", "git/blobs", {"content": "Q3JlZGl0IFdpemFyZCBjaGVjaw==", "encoding": "base64"})
        if not info.get("private", True):
            return (f"The repository {self.repo} is PUBLIC, so anyone can see the saved documents: on GitHub, "
                    "make it private (Settings, Danger Zone, Change visibility).")
        return ""

    def listing(self) -> dict:
        tree = self._call("GET", f"git/trees/{self._branch()}?recursive=1").get("tree", [])
        out = {}
        for e in tree:
            parts = e["path"].split("/")
            if e["type"] != "blob" or len(parts) != 3:
                continue
            c, kind, name = parts
            out.setdefault(c, {}).setdefault(kind, []).append(name)
        return {c: k for c, k in sorted(out.items()) if any(v for kk, v in k.items() if kk != READINGS)}

    def names(self, company: str, kind: str) -> list:
        """The file names in one folder ([] when there is none)."""
        tree = self._call("GET", f"git/trees/{self._branch()}?recursive=1").get("tree", [])
        start = f"{company}/{kind}/"
        return sorted(e["path"][len(start):] for e in tree if e["type"] == "blob" and e["path"].startswith(start))

    def read(self, company: str, kind: str, name: str) -> bytes:
        path = "/".join(urllib.parse.quote(x) for x in (company, kind, name))
        return self._call("GET", f"contents/{path}?ref={self._branch()}", raw=True)

    def save(self, company: str, items: list) -> None:
        """Every file in one commit (git blobs and a tree: files up to 100MB). If someone else saved in between
        (GitHub refuses the update: 422), it is made again on top of theirs, once."""
        if not items:
            return
        try:
            self._save(company, items)
        except SaveError as e:
            if getattr(e, "code", None) != 422:
                raise
            self._save(company, items)

    def _save(self, company: str, items: list) -> None:
        b = self._branch()
        head = self._call("GET", f"git/ref/heads/{b}")["object"]["sha"]
        base = self._call("GET", f"git/commits/{head}")["tree"]["sha"]
        entries = []
        for kind, name, data in items:
            blob = self._call("POST", "git/blobs", {"content": base64.b64encode(data).decode("ascii"),
                                                    "encoding": "base64"})["sha"]
            entries.append({"path": f"{company}/{kind}/{file_name(name)}", "mode": "100644", "type": "blob",
                            "sha": blob})
        tree = self._call("POST", "git/trees", {"base_tree": base, "tree": entries})["sha"]
        commit = self._call("POST", "git/commits", {"message": f"Saved documents: {company}", "tree": tree,
                                                    "parents": [head]})["sha"]
        self._call("PATCH", f"git/refs/heads/{b}", {"sha": commit})


def store_key(local_folder: Path) -> str:
    """Which store the settings point to right now (no token in it): the app keeps one store per key, so secrets
    added while the app runs take effect on the next click."""
    if os.environ.get("CREDIT_SAVED_DIR"):
        return "local:" + os.environ["CREDIT_SAVED_DIR"]
    repo, token = _setting("SAVED_DOCS_REPO"), _setting("SAVED_DOCS_TOKEN")
    if repo and token:
        import hashlib
        return f"github:{repo}:{hashlib.sha256(token.encode()).hexdigest()[:8]}"
    return f"local:{local_folder}"


def store(local_folder: Path):
    """The GitHub store when its two settings are there, else the folder on this computer. CREDIT_SAVED_DIR (tests)
    always uses a folder."""
    if os.environ.get("CREDIT_SAVED_DIR"):
        return LocalStore(Path(os.environ["CREDIT_SAVED_DIR"]))
    repo, token = _setting("SAVED_DOCS_REPO"), _setting("SAVED_DOCS_TOKEN")
    if repo and token:
        return GitHubStore(repo, token)
    return LocalStore(local_folder)


def _made_from(data: bytes) -> list:
    """The documents an AI reading of the bond function was made from: it is named by its own id, and lists them
    inside ({"fingerprints": {"indenture": "a48c..."}})."""
    try:
        got = json.loads(data.decode("utf-8")).get("fingerprints")
    except (ValueError, UnicodeDecodeError, AttributeError):
        return []
    return [str(v) for v in got.values()] if isinstance(got, dict) else []


def readings_for(data_list: list, folders: list, fingerprints: tuple = ()) -> list:
    """(file name, bytes) of every saved reading of these documents: named after the document's fingerprint, or (the
    bond function's readings) listing only these documents inside. fingerprints: documents that are not kept as
    files (those pulled from SEC), by their fingerprint."""
    from .documents import fingerprint
    fps = {fingerprint(d)[:16] for d in data_list} | {f[:16] for f in fingerprints if f}
    out = []
    for folder in folders:
        folder = Path(folder)
        if not folder.exists():
            continue
        for f in folder.glob("*.json"):
            if any(fp in f.name for fp in fps):
                out.append((f.name, f.read_bytes()))
                continue
            try:
                data = f.read_bytes()
            except OSError:
                continue
            made = _made_from(data) if b'"fingerprints"' in data else []
            if made and all(m[:16] in fps for m in made):
                out.append((f.name, data))
    return out
