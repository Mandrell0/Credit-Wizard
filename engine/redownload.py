"""Whether a file someone downloaded still matches what the app would give them now.

    signature(thing) -> str        the same for the same content, whatever it is made of (text, numbers, dates, tables,
                                   charts, the app's own records), in this run or the next
    stale(taken, now) -> bool      a download's parts {name: signature} against today's: a new or changed part makes it
                                   old; a part that is no longer needed (an answer already pasted back) does not

Word, Excel and PowerPoint files carry the time they were made, so the app compares what goes into them, not their bytes.
"""
from __future__ import annotations

import dataclasses
import hashlib
import re

_ADDRESS = re.compile(r" at 0x[0-9A-Fa-f]+")
_COUNTER = re.compile(r"\b(param|view|layer|concat|hconcat|vconcat|facet|repeat)_\d+")     # altair numbers its charts
_DEEPEST = 40


def _feed(h, x, depth: int) -> None:
    put = lambda s: h.update(str(s).encode("utf-8", "replace") + b"\x1f")
    put(type(x).__name__)
    if depth > _DEEPEST or x is None or isinstance(x, (str, int, float, bool)):
        put(repr(x) if not isinstance(x, str) else x)
    elif isinstance(x, (bytes, bytearray)):
        h.update(bytes(x))
    elif dataclasses.is_dataclass(x) and not isinstance(x, type):
        for f in dataclasses.fields(x):
            put(f.name)
            _feed(h, getattr(x, f.name, None), depth + 1)
    elif isinstance(x, dict):
        put(len(x))
        for k, v in x.items():
            _feed(h, k, depth + 1)
            _feed(h, v, depth + 1)
    elif isinstance(x, (list, tuple)):
        put(len(x))
        for v in x:
            _feed(h, v, depth + 1)
    elif isinstance(x, (set, frozenset)):
        for v in sorted(map(repr, x)):
            put(v)
    elif callable(x) and hasattr(x, "__qualname__"):
        put(x.__qualname__)
    elif hasattr(x, "to_json"):                       # a table (pandas) or a chart (altair, plotly)
        try:
            put(_COUNTER.sub(r"\1", str(x.to_json())))
        except Exception:                             # noqa: BLE001  (no such copy: its words)
            put(_ADDRESS.sub("", repr(x)))
    elif type(x).__repr__ is object.__repr__ and hasattr(x, "__dict__"):
        _feed(h, vars(x), depth + 1)
    else:
        put(_ADDRESS.sub("", repr(x)))


def signature(thing) -> str:
    h = hashlib.sha1()
    _feed(h, thing, 0)
    return h.hexdigest()


def stale(taken: dict, now: dict) -> bool:
    return any(taken.get(k) != v for k, v in now.items())
