"""Stops a password, token or API key from being committed: this repository is public.

    python scripts/check_secrets.py             the lines about to be committed (Git runs this before every commit)
    python scripts/check_secrets.py --all       every file Git keeps
    python scripts/check_secrets.py --install   makes Git run it before every commit on this computer (once is enough)

It looks for the shapes GitHub, Anthropic, AWS and others give their keys, and for the exact values in this computer's own
.env and .streamlit/secrets.toml. It names the file and what was found, and never prints the key. Exit code 1 = stop."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHAPES = [
    ("a GitHub token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}|\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("an Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("an OpenAI-style API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}")),
    ("an AWS key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("a Slack token", re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{20,}")),
    ("a private key", re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")),
]
SECRET_FILES = re.compile(r"(?:^|/)(?:\.env(?!\.example$)[^/]*|secrets\.toml|[^/]+\.pem|id_(?:rsa|ed25519))$", re.I)
SECRET_NAMES = re.compile(r"key|token|secret|password", re.I)

HOOK = """#!/bin/sh
# Credit Wizard: stop a commit that contains a token or key (scripts/check_secrets.py). Installed with --install.
main="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"
check="$main/scripts/check_secrets.py"
[ -f "$check" ] || check="scripts/check_secrets.py"
for py in "$main/.venv/Scripts/python.exe" "$main/.venv/bin/python" python3 python; do
  if "$py" -c "" >/dev/null 2>&1; then exec "$py" "$check"; fi
done
echo "The check for tokens and keys could not run (Python was not found), so nothing was committed."
exit 1
"""


def git(*args: str) -> str:
    # the folder the commit is made in, which may be another worktree of this repository
    got = subprocess.run(["git", "-c", "core.quotepath=false", *args], capture_output=True)
    if got.returncode:
        raise SystemExit("The check for tokens and keys could not run: " + got.stderr.decode("utf-8", "replace"))
    return got.stdout.decode("utf-8", "replace")


def own_values(files=(ROOT / ".env", ROOT / ".streamlit" / "secrets.toml")) -> dict:
    """{value: its name} of the keys on this computer: the settings whose name says key, token, secret or password."""
    out = {}
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            name, _, value = line.partition("=")
            value = value.strip().strip("\"'").strip()
            if SECRET_NAMES.search(name) and not name.strip().startswith("#") and len(value) >= 12:
                out[value] = name.strip()
    return out


def look(text: str, own: dict) -> list:
    """What was found in a text, in words, never the key itself."""
    found = [what for what, shape in SHAPES if shape.search(text)]
    return found + [f"the value of {name} from this computer's settings" for value, name in own.items() if value in text]


def staged(own: dict) -> list:
    """[(file, what)] in the lines the next commit adds."""
    names = [n for n in git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0") if n]
    bad = [(n, "a file that holds passwords or keys") for n in names if SECRET_FILES.search(n)]
    current, added = "", {}
    in_header = True
    for line in git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--no-prefix",
                    "--diff-filter=ACMR").splitlines():
        if line.startswith("diff --git "):
            in_header = True
        elif line.startswith("@@"):
            in_header = False
        elif in_header and line.startswith("+++ "):
            current = line[4:].strip()
        elif not in_header and line.startswith("+"):
            added.setdefault(current, []).append(line[1:])
    return bad + [(n, what) for n, lines in added.items() for what in look("\n".join(lines), own)]


def everything(own: dict) -> list:
    top = Path(git("rev-parse", "--show-toplevel").strip())
    bad = []
    for n in (x for x in git("ls-files", "-z").split("\0") if x):
        if SECRET_FILES.search(n):
            bad.append((n, "a file that holds passwords or keys"))
        try:
            data = (top / n).read_bytes()
        except OSError:
            continue
        if b"\0" not in data[:8000]:                    # text files only
            bad += [(n, what) for what in look(data.decode("utf-8", "replace"), own)]
    return bad


def install() -> str:
    hook = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()) / "hooks" / "pre-commit"
    if hook.exists() and "check_secrets.py" not in hook.read_text(encoding="utf-8", errors="replace"):
        raise SystemExit(f"{hook} already exists and does something else: nothing was changed.")
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(HOOK, encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    return f"Installed: every commit on this computer is checked first ({hook})."


def main(args: list) -> int:
    if "--install" in args:
        print(install())
        return 0
    bad = everything(own_values()) if "--all" in args else staged(own_values())
    if not bad:
        if "--all" in args:
            print("No tokens or keys found.")
        return 0
    print("STOPPED: this looks like a password, token or key, and the repository is public.")
    for name, what in bad:
        print(f"  {name}: {what}")
    print("Take it out of the file (keys belong in .env or the Streamlit secrets), then commit again. If a key was "
          "already pushed, make a new one: deleting it is not enough.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
