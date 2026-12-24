"""Dark mode (the switch at the top, kept in the address) and the Credit Wizard wordmark."""
import json

from streamlit.testing.v1 import AppTest

from test_app import APP

DARK_MARK = "Streamlit's data tables: drawn on a canvas"


def css(at) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def open_app(**state):
    at = AppTest.from_file(APP, default_timeout=180)
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def test_the_wordmark_has_the_hat_on_the_d_with_sparkles_and_a_stream():
    at = open_app()
    page = css(at)
    assert "aria-label='Credit Wizard'" in page and "Credit Wizar<span class='cw-d'>d<svg class='cw-hat'" in page
    assert page.count("class='cw-spark") == 5 and "class='cw-stream'" in page
    assert "prefers-reduced-motion" in page                    # the movement stops for people who turn it off
    assert "<div class='cw-wrap'" in page and DARK_MARK not in page             # light by default
    assert at.toggle(key="dark_mode").value is False


def test_the_switch_turns_the_whole_app_dark_and_keeps_it_in_the_address():
    at = open_app()
    at.toggle(key="dark_mode").set_value(True).run()
    assert not at.exception, at.exception
    page = css(at)
    assert DARK_MARK in page and "<div class='cw-wrap cw-dark'" in page
    assert at.query_params.get("theme") == ["dark"] or at.query_params.get("theme") == "dark"
    at.toggle(key="dark_mode").set_value(False).run()
    assert DARK_MARK not in css(at) and "theme" not in at.query_params


def test_a_link_with_theme_dark_opens_dark():
    at = AppTest.from_file(APP, default_timeout=180)
    at.query_params["theme"] = "dark"
    at.run()
    assert not at.exception, at.exception
    assert at.toggle(key="dark_mode").value is True and DARK_MARK in css(at)


def test_charts_get_light_axes_and_labels_in_dark_mode():
    at = open_app(function="Monitor a Position", pf_example=True, dark_mode=True)
    specs = [json.loads(c.proto.spec) for c in at.get("vega_lite_chart")]
    assert specs, "the example portfolio draws charts"
    for spec in specs:
        axis = spec.get("config", {}).get("axis", {})
        assert axis.get("labelColor") == "#B9AEBC" and axis.get("gridColor") == "#3D3543"
    light = open_app(function="Monitor a Position", pf_example=True)
    assert all("labelColor" not in json.loads(c.proto.spec).get("config", {}).get("axis", {})
               for c in light.get("arrow_vega_lite_chart"))


def test_every_function_runs_in_dark_mode():
    for state in ({"function": "Build and Improve the Model", "review_sample": True},
                  {"function": "Interpret the Results", "use_samples": True},
                  {"function": "Monitor a Position", "pf_example": True}):
        at = open_app(dark_mode=True, **state)
        assert DARK_MARK in css(at)


def test_the_wordmark_uses_the_apps_maroon_and_gold():
    """The title once came in purple, a colour the rest of the app doesn't use."""
    import re
    from pathlib import Path
    src = (Path(__file__).parents[1] / "ui" / "theme.py").read_text(encoding="utf-8")
    mark = src[src.index("/* ---- the wordmark ---- */"):]
    assert "#861F41" in mark and "#F2C230" in mark and "cw-sheen" in mark
    for h in set(re.findall(r"#([0-9A-Fa-f]{6})\b", mark)):
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        assert r >= b, f"#{h} is a blue or purple"


def test_dark_mode_names_only_pieces_this_streamlit_draws():
    """The dark colours find Streamlit's pieces by their test ids. When an update renames one, its colours silently
    stop working (white boxes with white text, Dec 2026): this fails instead."""
    import re
    from pathlib import Path

    import streamlit

    from conftest import ROOT
    theme = (ROOT / "ui" / "theme.py").read_text(encoding="utf-8")
    drawn = "\n".join(f.read_text(encoding="utf-8", errors="ignore")
                      for f in (Path(streamlit.__file__).parent / "static" / "static" / "js").glob("*.js"))
    needed = ["stSelectbox", "stMultiSelect", "stExpander", "stDateInputField", "stDateInputCalendar", "stPopoverButton",
              "stPopoverBody", "stSelectboxVirtualDropdown", "stTabsScrollLeft", "stTabsScrollRight", "stButtonGroup",
              "stCaptionContainer", "stTooltipIcon", "stTextInputRootElement", "stNumberInputContainer"]
    used = set(re.findall(r'data-testid="(st\w+)"', theme))
    assert not [n for n in needed if n not in used], "the dark colours no longer cover these"
    assert not [n for n in needed if n not in drawn], "this Streamlit no longer draws these: recheck dark mode"


def test_dark_mode_covers_the_pop_ups_too():
    page = css(open_app(dark_mode=True))
    assert ':is(.stApp, [data-testid="stPopoverBody"], [role="dialog"]) input' in page
