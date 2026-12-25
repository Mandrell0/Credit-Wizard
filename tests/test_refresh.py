"""The app updated while a page is open: what the page holds keeps working (engine/refresh.py)."""
import dataclasses
import importlib.util
import sys

from engine import documents as D
from engine import refresh


def _old(name):
    """The engine file loaded a second time: its classes are not the ones the app uses now."""
    now = sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, now.__file__)
    old = importlib.util.module_from_spec(spec)
    sys.modules[name] = old
    try:
        spec.loader.exec_module(old)
    finally:
        sys.modules[name] = now
    return old


def test_a_document_pulled_before_an_update_is_recognised_after_it():
    old = _old("engine.documents")
    doc = old.Document("XPO 10-K", "a1", "10k", "2026-02-14", [old.Page(1, "text", "text")], "edgar")
    page = {"sec_core": {"tenks": [doc], "again": (doc,)}, "n": 3}
    assert not isinstance(doc, D.Document)
    assert refresh.bring_up_to_date(page) == 2                                     # the document and its page, once each
    assert isinstance(page["sec_core"]["tenks"][0], D.Document) and isinstance(doc.pages[0], D.Page)
    assert doc.page_count == 1 and refresh.bring_up_to_date(page) == 0


def test_a_field_added_by_the_update_gets_its_default(monkeypatch):
    @dataclasses.dataclass
    class Rec:
        a: int = 1
    old = Rec(5)

    @dataclasses.dataclass
    class New:
        a: int = 1
        notes: list = dataclasses.field(default_factory=list)
    for c in (Rec, New):
        c.__module__, c.__qualname__ = "engine.documents", "Rec"
    monkeypatch.setattr(D, "Rec", New, raising=False)
    assert refresh.bring_up_to_date([old]) == 1
    assert old.a == 5 and old.notes == []


def test_the_model_tab_opens_with_filings_pulled_before_an_update():
    from streamlit.testing.v1 import AppTest
    from test_app import APP
    old = _old("engine.documents")
    docs = [old.Document(f"XPO 10-K FY{y}", f"x{y}", "10k", f"{y + 1}-02-14", [old.Page(1, "Item 7. Outlook", "Item 7. Outlook")],
                         "edgar") for y in (2023, 2025)]
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Build and Improve the Model"
    core = {"cik": 1166003, "ticker": "XPO", "name": "XPO, Inc.", "tenks": docs, "guides": [], "eightks": [],
            "since": "2021-01-01"}
    at.session_state["sec_core"] = core
    at.run()
    assert not at.exception, at.exception
    assert isinstance(at.session_state["sec_core"]["tenks"][0], D.Document)
