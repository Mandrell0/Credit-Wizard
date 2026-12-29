"""A company's AI replies are kept without pressing Save, and come back when the company is pulled from SEC again."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from engine import saved_docs as V
from engine import segments as S
from test_build_check import DA, FIRST, PARTS, doc, item

APP = str(Path(__file__).resolve().parent.parent / "app.py")
FULL = {**FIRST, "items": FIRST["items"] + PARTS + [DA]}
LOST = {**FULL, "items": FULL["items"][:2] + [item("EIG", "Cost of sales", "cost", "not in the 10-K", 9919, 9728, 9819)] + FULL["items"][3:]}


@pytest.fixture
def place(tmp_path, monkeypatch):
    import streamlit as st
    st.cache_data.clear()
    st.cache_resource.clear()
    monkeypatch.setenv("CREDIT_SAVED_DIR", str(tmp_path / "saved"))
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path / "seg"))
    (tmp_path / "seg").mkdir()
    yield tmp_path
    st.cache_data.clear()
    st.cache_resource.clear()


def pull(cik=893538, ticker="SM", name="SM Energy Co", at=None):
    """The company's filings as if just pulled from SEC."""
    if at is None:
        at = AppTest.from_file(APP, default_timeout=300)
        at.session_state["function"] = "Build and Improve the Model"
    at.session_state["sec_core"] = {"cik": cik, "ticker": ticker, "name": name, "since": "2021-12-24", "tenks": [doc()],
                                    "guides": [], "eightks": [], "eight_list": []}
    at.run()
    assert not at.exception, at.exception
    return at


def restart(place):
    """The live app's folders are emptied by a restart; the team's saved folder is not."""
    import streamlit as st
    for f in (place / "seg").iterdir():
        f.unlink()
    st.cache_data.clear()


def asked(at):
    return [t.key for t in at.text_area if (t.key or "").startswith("seg_paste_")]


def test_a_reply_is_kept_without_save_and_returns_with_the_ticker(place):
    at = pull()
    assert asked(at) and not (place / "saved").exists()                  # nothing read yet: nothing to save
    next(t for t in at.text_area if t.key == asked(at)[0]).set_value(json.dumps(FULL)).run()
    next(b for b in at.button if (b.key or "").startswith("seg_check_")).click().run()
    at.run()
    assert not at.exception, at.exception
    (company, kinds), = V.LocalStore(place / "saved").listing().items()
    assert company.startswith("SM Energy") and any(n.startswith("seg__") for n in kinds[V.READINGS])
    restart(place)
    again = pull()                                                       # a new visit: only the ticker, no pick
    assert not asked(again) and again.selectbox(key="saved_company").value == company


def saved_as(place, company, cik, reading=FULL):
    """Saved earlier by hand under this name."""
    S.save_reading(place / "seg", doc().fingerprint, reading)
    pull(cik, "", company)
    restart(place)


def test_another_company_with_a_similar_name_is_not_picked(place):
    saved_as(place, "SM", 1)                                             # a different SEC number
    at = pull()
    assert asked(at) and at.session_state["sec_core"]["cik"] == 893538


def test_choosing_none_afterwards_is_respected(place):
    saved_as(place, "SM Energy", 893538)
    at = pull()
    assert at.selectbox(key="saved_company").value == "SM Energy"
    none = at.selectbox(key="saved_company").options[0]
    at.selectbox(key="saved_company").set_value(none).run()
    at.run()
    assert at.selectbox(key="saved_company").value == none and not at.exception


def test_a_failed_download_of_a_reading_is_tried_again(place, monkeypatch):
    saved_as(place, "SM Energy", 893538)
    real, calls = V.LocalStore.read, []

    def flaky(self, company, kind, name):
        if kind == V.READINGS and not calls:
            calls.append(name)
            raise V.SaveError("Could not reach GitHub.")
        return real(self, company, kind, name)
    monkeypatch.setattr(V.LocalStore, "read", flaky)
    at = pull()
    at.run()
    assert calls and not asked(at)


def test_a_reply_added_later_joins_the_saved_company(place):
    saved_as(place, "SM Energy", 893538)
    at = pull()
    S.save_reading(place / "seg", doc().fingerprint + "_ltm", {"items": []})
    at.run()
    names = V.LocalStore(place / "saved").listing()["SM Energy"][V.READINGS]
    assert any("_ltm" in n for n in names) and not at.exception


def test_an_uploaded_model_is_never_saved_by_itself(place):
    S.save_reading(place / "seg", doc().fingerprint, FULL)
    pull()
    (kinds,) = V.LocalStore(place / "saved").listing().values()
    assert set(kinds) == {V.SEC_KIND, V.READINGS}


def test_a_complete_reading_is_not_offered_again(place):
    saved_as(place, "SM Energy", 893538)
    at = pull()
    assert not asked(at) and not [b for b in at.button if (b.key or "").startswith("seg_again_")]
    assert not [e for e in at.expander if e.label.startswith("Important information is missing")]


def test_read_again_asks_for_the_reply_again_and_keeps_the_new_one(place):
    """Also in a later visit, where the reading was already in the app's folder: the saved old one must not come back."""
    saved_as(place, "SM Energy", 893538, LOST)
    pull()                                                               # the old reading is in the folder now
    at = pull()
    assert not asked(at)
    next(b for b in at.button if (b.key or "").startswith("seg_again_")).click().run()
    at.run()
    assert asked(at) and not at.exception
    new = {**FULL, "document": "read again"}
    next(t for t in at.text_area if t.key == asked(at)[0]).set_value(json.dumps(new)).run()
    next(b for b in at.button if (b.key or "").startswith("seg_check_")).click().run()
    at.run()
    assert not asked(at)
    restart(place)
    again = pull()
    kept = S.load_reading(place / "seg", doc().fingerprint)
    assert not asked(again) and kept["answer"]["document"] == "read again"


def test_a_second_check_can_be_undone_in_a_later_visit_and_stays_undone(place):
    S.save_reading(place / "seg", doc().fingerprint, FULL, checked=["revenue"], first=FIRST,
                   seconds=[{"kind": "revenue", "reply": {"items": PARTS + [DA]}}])
    pull()
    restart(place)
    at = pull()
    at.button(key="bc_undo_revenue").click().run()
    at.run()
    assert not at.exception, at.exception
    restart(place)
    at = pull()
    assert S.load_reading(place / "seg", doc().fingerprint)["answer"] == FIRST
    assert not at.exception and not [b for b in at.button if b.key == "bc_undo_revenue"]
