"""Bring the Bloomberg data back in one step.

    python scripts/restore_bloomberg.py path/to/credit-wizard-original-2026-12-20-b.bundle

Copies every Bloomberg file (and the original slide templates with their Bloomberg screenshots) out of the
private backup bundle into this checkout, and turns the switch in engine/bloomberg.py off (HIDDEN = False).
Then commit and push. Note: once pushed to a public repo, the Bloomberg data is public again.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import bloomberg  # noqa: E402

TMP_REF = "refs/bloomberg-backup/master"


def git(*args: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, **kw)


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    bundle = Path(sys.argv[1]).resolve()
    if not bundle.exists():
        sys.exit(f"Backup not found: {bundle}")
    git("fetch", "--quiet", "--no-tags", str(bundle), f"+refs/heads/master:{TMP_REF}")
    try:
        for rel in bloomberg.FILES + bloomberg.TEMPLATES:
            data = git("show", f"{TMP_REF}:{rel}", capture_output=True).stdout
            out = ROOT / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            print(f"restored {rel}")
    finally:
        git("update-ref", "-d", TMP_REF)
    switch = ROOT / "engine" / "bloomberg.py"
    text = switch.read_text(encoding="utf-8")
    new = re.sub(r"^HIDDEN = True", "HIDDEN = False", text, count=1, flags=re.M)
    switch.write_text(new, encoding="utf-8")
    print("switch: HIDDEN = False. Now commit and push:")
    print('  git add -A && git commit -m "Bring back the Bloomberg data" && git push')


if __name__ == "__main__":
    main()
