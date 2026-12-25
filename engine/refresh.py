"""Keeps an open page working when the app is updated under it.

An update (git push) loads the engine files again, so each of their classes exists twice: the new one, and the old one
that whatever a person already pulled or uploaded was made from. The new code does not recognise the old ones ("'Document'
object has no attribute 'getvalue'"). bring_up_to_date moves everything a page holds on to the new classes.
"""
from __future__ import annotations

import dataclasses
import importlib
import sys

_PLAIN = (str, bytes, bytearray, int, float, bool, type(None))


def _new_class(cls):
    """The class of the same name in the engine loaded now, or None when cls is that one (or is not the engine's)."""
    if not str(cls.__module__).startswith("engine."):
        return None
    try:                                         # (a file the page has not come to yet is loaded now)
        new = sys.modules.get(cls.__module__) or importlib.import_module(cls.__module__)
    except ImportError:                          # the update removed it
        return None
    for part in cls.__qualname__.split("."):
        new = getattr(new, part, None)
    return new if isinstance(new, type) and new is not cls else None


def _missing(obj) -> None:
    """Fields the new version added: their default."""
    if not dataclasses.is_dataclass(obj):
        return
    for f in dataclasses.fields(obj):
        if f.name not in vars(obj) and f.default_factory is not dataclasses.MISSING:
            object.__setattr__(obj, f.name, f.default_factory())       # (a plain default is on the class already)


def bring_up_to_date(things) -> int:
    """Walk what the page holds (dicts, lists, the engine's own records) and move each old record to its new class, in
    place. Returns how many were moved."""
    moved, seen, todo = 0, set(), [things]
    while todo:
        x = todo.pop()
        if isinstance(x, _PLAIN) or isinstance(x, type) or id(x) in seen:
            continue
        seen.add(id(x))
        if isinstance(x, dict):
            todo += list(x.keys()) + list(x.values())
        elif isinstance(x, (list, tuple, set, frozenset)):
            todo += list(x)
        elif str(type(x).__module__).startswith("engine.") and hasattr(x, "__dict__"):
            new = _new_class(type(x))
            if new is not None:
                try:
                    object.__setattr__(x, "__class__", new)
                    _missing(x)
                    moved += 1
                except (TypeError, AttributeError):        # no longer the same kind of record: left as it was
                    pass
            todo += list(vars(x).values())
    return moved
