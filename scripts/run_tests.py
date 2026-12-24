"""Runs every test, several groups at the same time, so the full run takes minutes instead of half an hour.

    .venv\\Scripts\\python.exe scripts\\run_tests.py              every test
    .venv\\Scripts\\python.exe scripts\\run_tests.py eightk sec   only the test files with these words in their name
    .venv\\Scripts\\python.exe scripts\\run_tests.py --at-once 2  fewer at the same time (a slower, lighter run)

Nothing is skipped: each group is an ordinary pytest run (a very slow file's tests are shared out between groups), in its own process with its own
temporary folders. How many run at once depends on the processors and on the memory free right now, so the computer
stays usable. How long each file took is remembered (.test_times.json), and the slowest start first.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMES = ROOT / ".test_times.json"
SPLIT_SECONDS = 90           # a file slower than this is shared out between groups
GROUP_SECONDS = 60           # short files are run together until they add up to about this
GB_EACH, GB_SPARE = 0.6, 0.8  # memory one group may need, and what is left for everything else
MOST = 6


def free_gb() -> float:
    """Memory free right now, in GB (a careful 2 when the system will not say)."""
    try:
        if os.name == "nt":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e")]
            s = Status()
            s.length = ctypes.sizeof(s)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return s.free / 2 ** 30
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable"):
                return int(line.split()[1]) / 2 ** 20
    except (OSError, ValueError, AttributeError):
        pass
    return 2.0


def workers() -> int:
    by_memory = int((free_gb() - GB_SPARE) / GB_EACH)
    return max(1, min(MOST, (os.cpu_count() or 2) // 2, by_memory))


def parts(file: Path, seconds: float) -> list:
    """[(what to run, its seconds)]: the whole file, or a slow file's tests dealt out into parts that can run at the
    same time. Only files of plain test functions are split; each test is in exactly one part."""
    text = file.read_text(encoding="utf-8")
    tests = list(dict.fromkeys(re.findall(r"^def (test_\w+)", text, re.M)))
    n = min(math.ceil(seconds / SPLIT_SECONDS), len(tests))
    if n < 2 or re.search(r"^class Test|^[ \t]+def test_|^(?:async def|test_\w+\s*=)", text, re.M):
        return [((str(file),), seconds)]
    return [(tuple(f"{file}::{t}" for t in tests[i::n]), seconds / n) for i in range(n)]


def groups(files: list, times: dict) -> list:
    """What to run together, about GROUP_SECONDS each, slowest first. A file never timed counts by size."""
    cost = dict(p for f in files for p in parts(f, times.get(f.name, f.stat().st_size / 1500)))
    out, cur, size = [], [], 0.0
    for f in sorted(cost, key=lambda f: -cost[f]):
        if cur and size + cost[f] > GROUP_SECONDS:
            out.append((size, cur))
            cur, size = [], 0.0
        cur.extend(f)
        size += cost[f]
    if cur:
        out.append((size, cur))
    return [g for _, g in sorted(out, key=lambda x: -x[0])]


def run(files: list, folder: Path, n: int) -> tuple:
    """(exit code, the output, {test file name: seconds}, {outcome: how many})."""
    xml = folder / f"{n}.xml"
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}",
                        *files], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    took, counts = {}, {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    try:
        for suite in ET.parse(xml).getroot().iter("testsuite"):
            for k in counts:
                counts[k] += int(suite.get(k, 0))
            for case in suite.iter("testcase"):
                name = (case.get("classname") or "").split(".")
                file = next((f"{p}.py" for p in name if p.startswith("test_")), "")
                took[file] = took.get(file, 0.0) + float(case.get("time") or 0)
    except (ET.ParseError, OSError):
        counts["errors"] += 1                       # the run died before it could report: never a pass
    return r.returncode, r.stdout + r.stderr, took, counts


def names(group: list) -> str:
    """'test_app (12 tests), test_fred'"""
    count = {}
    for x in group:
        file, _, test = x.partition(".py::")
        stem = Path(file).stem
        count[stem] = count.get(stem, 0) + bool(test)
    return ", ".join(f"{k} ({n} tests)" if n else k for k, n in count.items())


def main() -> int:
    a = argparse.ArgumentParser(description="Run the tests, several groups at the same time.")
    a.add_argument("words", nargs="*", help="only test files with one of these words in the name")
    a.add_argument("--at-once", type=int, default=0, help="how many groups run at the same time")
    args = a.parse_args()
    files = [f for f in sorted((ROOT / "tests").glob("test_*.py"))
             if not args.words or any(w in f.name for w in args.words)]
    if not files:
        print("No test file has that name.")
        return 2
    try:
        times = json.loads(TIMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        times = {}
    todo, at_once, start = groups(files, times), args.at_once or workers(), time.time()
    print(f"{len(files)} test files in {len(todo)} groups, {at_once} at a time.", flush=True)
    total, bad, seconds = {}, [], {}
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(at_once) as pool:
        jobs = [pool.submit(run, g, Path(tmp), i) for i, g in enumerate(todo)]
        for g, j in zip(todo, jobs):
            code, text, took, counts = j.result()
            for k, v in took.items():
                seconds[k] = seconds.get(k, 0.0) + v
            for k, v in counts.items():
                total[k] = total.get(k, 0) + v
            ok = code in (0, 5)                      # 5: the file has no tests to run
            print(f"{'ok    ' if ok else 'FAILED'} {names(g)[:110]}", flush=True)
            if not ok:
                bad.append(text)
                for line in re.findall(r"^(?:FAILED|ERROR|E  ).*", text, re.M)[:20]:      # which ones, at once
                    print("       " + line[:300], flush=True)
    times.update({k: round(v, 1) for k, v in seconds.items() if k})
    try:
        TIMES.write_text(json.dumps(dict(sorted(times.items())), indent=0), encoding="utf-8")
    except OSError:
        pass
    for text in bad:
        print("\n" + "=" * 100 + "\n" + text)
    failed = total["failures"] + total["errors"]
    print(f"\n{total['tests'] - failed - total['skipped']} passed, {failed} failed, {total['skipped']} skipped in "
          f"{(time.time() - start) / 60:.1f} minutes.")
    return 1 if bad or failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
