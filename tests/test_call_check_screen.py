"""Milestone 19 part C on the Slides tab: does the deck agree with the call?"""
from engine import call_check
from test_app import run_app


def _box_text(at) -> str:
    return " ".join(str(m.value) for m in at.markdown) + " " + " ".join(str(w.value) for w in at.warning)


def _standard_buy(at):
    at.checkbox(key="slide_standard").check().run()
    at.radio(key="slide_call").set_value("Buy").run()
    return at


def test_the_score_shows_after_making_slides():
    at = _standard_buy(run_app())
    next(b for b in at.button if b.key == "make_slides").click().run()
    assert not at.exception, at.exception
    assert at.session_state["slides_bytes"]
    text = _box_text(at)
    assert "Does the deck agree with the call?" in text
    assert "bullets for," in text and "against" in text and "BUY" in text


def test_a_buy_whose_deck_is_all_risks_warns_and_names_the_slides(monkeypatch):
    monkeypatch.setattr(call_check, "lean", lambda text: -1)          # every takeaway reads as a risk
    at = _standard_buy(run_app())
    assert not at.exception, at.exception
    warn = " ".join(str(w.value) for w in at.warning)
    assert "Your deck argues the other way" in warn and "the call is BUY" in warn
    assert "Slides pulling hardest the other way:" in warn
    assert "argues against a BUY" in _box_text(at)
    assert at.radio(key="slide_call").value == "Buy"                  # it never changes the call


def test_a_hold_is_balanced_or_leaning_with_no_warning(monkeypatch):
    monkeypatch.setattr(call_check, "lean", lambda text: -1)
    at = run_app()
    at.checkbox(key="slide_standard").check().run()
    at.radio(key="slide_call").set_value("Hold").run()
    assert "leans against the bond" in _box_text(at)
    assert not any("argues the other way" in str(w.value) for w in at.warning)


def test_a_matching_deck_does_not_warn(monkeypatch):
    monkeypatch.setattr(call_check, "lean", lambda text: 1)
    at = _standard_buy(run_app())
    assert not any("argues the other way" in str(w.value) for w in at.warning)
    assert "fits a BUY" in _box_text(at)


def test_the_findings_file_has_the_check(monkeypatch):
    monkeypatch.setattr(call_check, "lean", lambda text: -1)
    at = _standard_buy(run_app())
    text = at.session_state["findings_text"]
    assert "DOES THE DECK AGREE WITH THE CALL?" in text
    block = text[text.index("DOES THE DECK AGREE"):]
    assert "Score: " in block and "argues against a BUY" in block and "Your deck argues the other way" in block
