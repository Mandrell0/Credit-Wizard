"""Screen tests: run app.py headless with Streamlit's test runner.

The results tables are drawn as HTML (so they can show hover tips), so these tests
read the HTML text of each table.
"""

import json
import os
import re
import tempfile
from pathlib import Path

import pytest

from conftest import ROOT, _bloomberg

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest
APP = str(ROOT / "app.py")
os.environ.setdefault("CREDIT_EXTRACT_CACHE", tempfile.mkdtemp(prefix="credit_runs_"))   # never the real runs


def run_app(xpo: bool = True):
    """The app as it opens. xpo=True ticks 'Use the XPO sample models' first (most tests use XPO)."""
    at = AppTest.from_file(APP, default_timeout=90)
    at.session_state["function"] = "Interpret the Results"
    if xpo:
        at.session_state["use_samples"] = True
    at.run()
    return at


def html_blocks(at) -> list:
    return [str(m.value) for m in at.markdown]


def tables(at) -> list:
    return [b for b in html_blocks(at) if b.startswith("<table class='ct'>")]


def row_cells(table_html: str, label: str) -> list:
    """Cell texts (tags stripped, hover text dropped) of the first row whose name starts with label."""
    for tr in re.findall(r"<tr class='[^']*'>(.*?)</tr>", table_html):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr)
        name = re.sub(r"<span class='(tt|fx)'>.*?</span>", "", tds[0])
        name = re.sub(r"<[^>]+>", "", name).replace("▸", "").strip()
        if name.startswith(label):
            out = []
            for td in tds[1:]:
                td = re.sub(r"<span class='(tt|fx)'>.*?</span>", "", td)
                out.append(re.sub(r"<[^>]+>", "", td).replace("&#36;", "$").strip())
            return out
    raise AssertionError(f"row '{label}' not found")


def find_table(at, label: str) -> str:
    return next(t for t in tables(at) if f">{label}" in t or f"<b>{label}" in t)


def all_text(at) -> str:
    return "\n".join(html_blocks(at) + [str(e.value) for e in at.subheader]).replace("&#36;", "$")


def test_app_opens_with_xpo_samples():
    at = run_app()
    assert not at.exception, at.exception
    assert not at.error, [e.value for e in at.error]
    text = all_text(at)
    assert "Base case" not in [t.label for t in at.tabs]                # a switch on each table, not tabs
    assert at.radio(key="scn_fccr").options == ["Base case", "Downside case"]
    assert "Covenant terms" not in [t.label for t in at.tabs]          # item 27: tab removed
    assert "<h4>Model issues</h4>" in text and "<h4>Anomalies in the results</h4>" in text
    assert "Check (should be 0)&#x27; is off by -$83.5mm (2024)" in text
    assert "placeholder label" not in text and "#REF!" not in text      # details are left out
    assert "1st lien" in text and "$125mm bought back" in text
    assert "Revenue jumps" not in text and "your model accepts only" not in text   # projections are the team's call
    assert "Base case and Downside case:" not in text                  # same in every scenario: no prefix
    assert "3. Options" not in [h.value for h in at.sidebar.header]   # round 4: options removed
    assert "Missing or assumed information" not in text
    assert "2023A: capex ($1,533mm) exceeds your" in text          # the one odd number in the XPO models
    assert "Show the full working" not in [e.label for e in at.expander]
    assert "How rates on new debt are built" not in text
    assert "class='tip g'" in text                                    # glossary hover words


def test_fccr_rows_and_nothing_due():
    at = run_app()
    fccr = find_table(at, "Your FCCR")
    cells = row_cells(fccr, "Your FCCR")
    assert cells[0] == "-3.20x" and cells[3] == "4.58x"                # 2023A, LTM
    assert "reported EBITDA)" not in fccr                             # item 9: row removed
    assert "(Your Adj. EBITDA − capex) ÷ interest expense" in fccr  # formula under the name
    liq = find_table(at, "Liquidity going into the year")
    assert row_cells(liq, "Liquidity ÷ maturities")[0] == "nothing due"
    assert "Cash $260mm + undrawn revolver $600mm" in liq.replace("&#36;", "$")   # hover breakdown


def test_screen_numbers_match_the_engine(result):
    at = run_app()
    cap = find_table(at, "Total new debt capacity")
    base = result.scenarios[0]
    ltm = base.periods.index("LTM")
    parts = [row_cells(cap, lab)[ltm] for lab in ("(1) Ratio debt", "(2) Bank-loan basket", "(3) General debt")]
    total = row_cells(cap, "Total new debt capacity")[ltm]
    to_num = lambda s: float(s.replace("$", "").replace("mm", "").replace(",", ""))
    assert abs(sum(map(to_num, parts)) - to_num(total)) <= 2      # (1)+(2)+(3) = total, within rounding
    liq = find_table(at, "Liquidity going into the year")
    assert row_cells(liq, "Liquidity ÷ maturities")[-1] == "1.09x"   # 2031: revolver assumed extended


def test_colours_are_applied():
    at = run_app()
    fccr = find_table(at, "Your FCCR")
    assert "background-color:#f5c6cb" in fccr       # 2023A -3.20x red
    assert "background-color:#ffeeba" in fccr       # 2024A 1.76x yellow
    assert "background-color:#c3e6cb" in fccr       # later years green


def test_each_table_has_its_own_scenario_switch(result):
    at = run_app()
    keys = [r.key for r in at.radio if r.key and r.key.startswith("scn_")]
    assert keys == ["scn_fccr", "scn_permissions liens", "scn_permissions rp", "scn_covenant tests",
                    "scn_payout", "scn_capacity", "scn_liquidity"]
    base_fccr = row_cells(find_table(at, "Your FCCR"), "Your FCCR")
    base_cap = row_cells(find_table(at, "Total new debt capacity"), "Total new debt capacity")
    at.radio(key="scn_fccr").set_value("Downside case").run()
    assert not at.exception, at.exception
    down = result.scenarios[1]
    fccr = row_cells(find_table(at, "Your FCCR"), "Your FCCR")
    assert fccr != base_fccr and len(fccr) == len(down.periods)
    assert row_cells(find_table(at, "Total new debt capacity"), "Total new debt capacity") == base_cap   # others stay


def test_rate_change_under_the_fccr_table():
    at = run_app()
    before = row_cells(find_table(at, "Your FCCR"), "Your FCCR")[3]
    at.number_input(key="s0_fccr_bp").set_value(200).run()
    fccr = find_table(at, "Your FCCR")
    assert row_cells(fccr, "Your FCCR")[3] != before
    assert "Extra interest from the rate change" in fccr
    assert f"before the rate change: {before}" in fccr


def test_choosing_suggested_ebitda_changes_capacity():
    at = run_app()
    cap = lambda a: row_cells(find_table(a, "Total new debt capacity"), "Total new debt capacity")[3]
    before = cap(at)
    at.radio(key="ebitda_choice").set_value("suggested").run()
    assert not at.exception
    assert cap(at) != before


def test_drsk_gives_expected_loss():
    at = run_app()
    assert "<div class='cl'>Expected yield</div>" not in all_text(at)
    at.number_input(key="drsk").set_value(2.0).run()
    assert not at.exception, at.exception
    text = all_text(at)
    assert "Expected yield" in text and "$100,000" in text


def test_ebitda_choice_changes_every_ratio():
    at = run_app()
    fccr = lambda a: row_cells(find_table(a, "Your FCCR"), "Your FCCR")
    sec = lambda a: next(t for t in tables(a) if ("(Secured debt − cash) ÷ Your" in t or
                         "(Secured debt − cash) ÷ Reported" in t) and "EBITDA cushion" in t)
    before_f, before_s = fccr(at), row_cells(sec(at), "Secured net leverage ratio")
    assert row_cells(sec(at), "Secured net leverage ratio") and "Suggested Adj. EBITDA ▸" not in sec(at)   # one ratio row only
    at.radio(key="ebitda_choice").set_value("reported").run()
    assert fccr(at)[4] != before_f[4]                                 # projected year moves too
    assert row_cells(sec(at), "Secured net leverage ratio")[3] != before_s[3]


def test_dividends_table_and_zscore():
    at = run_app()
    div = find_table(at, "Total paid to shareholders")
    assert row_cells(div, "Share buybacks")[0] == "$0mm"              # 2023A: past years shown too
    assert row_cells(div, "Share buybacks")[3] == "$400mm"            # 2026P
    z = find_table(at, "Base case")
    assert row_cells(z, "Base case")[3] == "4.79"                    # LTM Z" score
    assert "BB+" in z
    assert len(at.get("vega_lite_chart")) == (2 if _bloomberg.hidden() else 3)   # industry chart needs Bloomberg data; + the rating index spread chart; Z-score chart hidden until asked for (the
                                                                  # other one is the debt maturity chart)
    at.toggle(key="graph_zscore").set_value(True).run()
    assert len(at.get("vega_lite_chart")) >= 2


def test_fair_price_matches_the_worked_example():
    at = run_app()
    for key, v in (("px_clean", 94.0), ("px_accrued", 2.47), ("px_duration", 3.43), ("px_oas", 450.0),
                   ("px_fair", 400.0)):
        at.number_input(key=key).set_value(v)
    at.run()
    t = find_table(at, "6. Mispricing")
    assert row_cells(t, "5. Fair clean price")[-1] == "95.65"
    assert row_cells(t, "6. Mispricing")[-1] == "+1.65 points"


def test_documents_checklist_in_sidebar():
    at = run_app()
    side = "\n".join(str(m.value) for m in at.sidebar.markdown if str(m.value).startswith("<div class='docs'>"))
    assert "Bond indenture" in side and "Most recent 10-Q" in side and "only if the company has one" in side
    for gone in ("10-K", "Investor presentation", "earnings", "Industry", "Recommended"):
        assert gone not in side, gone
    assert "<li class='have'" in side
    assert "Missing required" not in "\n".join(str(c.value) for c in at.sidebar.caption)


def lead_money(cell: str) -> float:
    """$275mm38% of cash -> 275 ; -$38mm -> -38"""
    m = re.match(r"(-?)\$([\d,]+)mm", cell)
    return float(m.group(1) + m.group(2).replace(",", ""))


def test_free_cash_flow_table_includes_payouts_and_debt_paid_down():
    at = run_app()
    t = find_table(at, "Total paid to shareholders")
    labels = [re.sub(r"<[^>]+>", "", x).replace("▸", "").strip()
              for x in re.findall(r"<td class='lab'>(.*?)</td>", re.sub(r"<span class='(tt|fx)'>.*?</span>", "", t))]
    assert labels[0] == "Free cash flow" and "Debt paid down" in labels and "Share buybacks" in labels
    debt = row_cells(t, "Debt paid down")[3]
    assert debt.startswith("$275mm")                                   # 2026P
    raw = t.replace("&#36;", "$")
    assert "$3,313mm →" not in raw and "Paid down debt" not in raw     # just the year's change
    assert not any(x for x in at.markdown if "Cash generated" in str(x.value))     # the old tables are gone
    assert not any(x for x in at.markdown if "Less: taxes, working capital and other" in str(x.value))


def test_zscore_grey_zone_is_grey():
    at = run_app()
    z = find_table(at, "Base case")
    assert "background-color:#c6cacf" in z                        # LTM 4.79 is in the grey zone
    assert "Between the BBB- median (5.05) and the BB+ median (4.65)" in z


def test_refinancing_rate_table_on_first_open():
    at = run_app()
    assert not at.exception, at.exception
    opts = {o.key: o for o in at.session_state["refi_options"]}
    assert set(opts) == {"rating", "bond"}                       # only these two
    assert opts["rating"].rate and "BB+" in opts["rating"].how    # the saved rating at once (saved BB index yield)
    text = all_text(at).replace("&#x27;", "'")
    assert "✓ Market yield for a BB+ rating" in text and "The company's newest bond" in text
    for gone in ("Newest loan rate", "Check: spread at issue", "Your own rate", "Bloomberg yield to worst you entered", "The bond yield you typed"):
        assert gone not in text
    assert not [n for n in at.number_input if n.key in ("refi_own", "ytw")]


# ------------------------------------------------------------ Milestone 4: documents in the sidebar, read by Claude

TYPE_OF = {"Bond indenture": "indenture", "Revolver credit agreement": "revolver",
           "Term loan credit agreement": "term_loan", "10-Q": "10q"}


def ai_app(monkeypatch, tmp_path, online=False, samples=False):
    monkeypatch.setenv("CREDIT_EXTRACT_CACHE", str(tmp_path))
    if online:
        monkeypatch.setenv("CREDIT_ONLINE", "1")
    else:
        monkeypatch.delenv("CREDIT_ONLINE", raising=False)
    at = run_app()
    if samples:
        at.sidebar.checkbox(key="use_sample_docs").check().run()
    return at


@pytest.fixture
def fresh_cache():
    """For tests that fake the readings: what the app remembers of them is cleared before the next test."""
    import streamlit as st
    st.cache_data.clear()
    yield
    st.cache_data.clear()


def free_rows(at) -> list:
    """[(document type, its reply box key)] for every document still to read, in screen order."""
    boxes = [t.key for t in at.text_area if t.key.startswith("free_paste_")]
    kinds = [re.match(r"\*\*(.+?):\*\* ", str(m.value)) for m in at.markdown]
    kinds = [TYPE_OF[k.group(1)] for k in kinds if k and k.group(1) in TYPE_OF]
    assert len(kinds) == len(boxes), (kinds, boxes)
    return list(zip(kinds, boxes))


def check_each(at) -> None:
    """Presses Check the reply for every document with a pasted reply, one at a time."""
    for key in [b.key for b in at.button if str(b.key).startswith("free_check_")]:
        if at.text_area(key=key.replace("free_check_", "free_paste_")).value:
            at.button(key=key).click().run()


def answers_by_type() -> dict:
    from extraction_helpers import _all_sources, perfect_answer, per_document
    return {_all_sources(a)[0]["document"]: a for a in per_document(perfect_answer())}


def test_no_documents_tab_and_the_sidebar_steps():
    at = run_app()
    assert not at.exception, at.exception
    labels = [t.label for t in at.tabs if not t.label.startswith(("BUY", "HOLD", "SELL"))]   # the XPO story's
    assert labels == ["Read your documents first", "EBITDA and Covenants", "Cash Flow, Debt Capacity and Liquidity",
                      "Loss, Recovery and Value", "Defaults", "Credit Story", "Slides",
                      "Pitch Report"]   # no debt tab
    assert not any(e.label.startswith("Change the debt table") for e in at.expander)
    assert any(e.label.startswith("Change the recovery assumptions") for e in at.expander)
    heads = [h.value for h in at.sidebar.header]
    assert heads == ["1. Your Models", "2. Company Documents", "Saved Companies"]   # one company:
    assert not [s for s in at.selectbox if s.key == "company_choice"]                            # no picker
    assert any(e.label == "Save or load terms (.json)" for e in at.sidebar.expander)
    assert any("Terms and sources" in e.label for e in at.expander)


def test_free_route_has_one_row_per_document(monkeypatch, tmp_path):
    from engine.extraction import PASTE_MESSAGE
    at = ai_app(monkeypatch, tmp_path, samples=True)
    assert not at.exception, at.exception
    assert "Download the file and paste the message below to AI (Claude preferred)." in [m.value for m in at.markdown]
    assert [c.value for c in at.code].count(PASTE_MESSAGE) == 1          # the same message for every document
    assert len([b for b in at.get("download_button") if b.label == "Download the file" and b.key.startswith("free_dl_")]) == 4
    assert sorted(t for t, _ in free_rows(at)) == ["10q", "indenture", "revolver", "term_loan"]
    ups = [u for u in at.get("file_uploader") if str(u.proto.id).find("free_up_") >= 0 or
           "AI's response" in u.proto.label]
    assert len(ups) == 4                                                  # a reply upload box for each document
    text = all_text(at)
    assert "75 quotes, 74 on the cited page, 1 in a document not uploaded" in \
        " ".join(e.label for e in at.expander)          # saved terms checked (the lease table is in the 10-K)
    assert "Secured net leverage" in text                                 # results still show meanwhile
    # the documents come first: the yellow tab, and a reminder at the top of every other tab
    labels = [t.label for t in at.tabs]
    assert labels[0].startswith("Read your documents first (") and labels[1] == "EBITDA and Covenants"
    first = at.tabs[0]
    assert "Download the file and paste the message below to AI (Claude preferred)." in [x.value for x in first.markdown]
    assert any(x.key and "bond" in str(x.key) for x in first.selectbox)              # the bond is chosen here
    other = " ".join(str(m.value) for m in at.tabs[1].markdown)
    assert "still to read" in other and "href='#read-first'" in other
    assert "paste the message below to AI" not in other


def test_pasting_each_reply_reads_the_company_and_runs_the_results(monkeypatch, tmp_path):
    import json
    answers = answers_by_type()
    at = ai_app(monkeypatch, tmp_path, samples=True)
    rows = free_rows(at)
    for n, (kind, box) in enumerate(rows, 1):                             # each one on its own, and it goes once it is good
        at.text_area(key=box).set_value(json.dumps(answers[kind])).run()
        at.button(key=box.replace("free_paste_", "free_check_")).click().run()
        assert not at.exception, at.exception
        left = [b for _, b in free_rows(at)]
        assert box not in left and len(left) <= 4 - n
    assert not at.exception, at.exception
    assert not free_rows(at)
    assert at.selectbox(key="company_choice").value == "XPO, Inc. (from your documents)"
    assert "3. Company" in [h.value for h in at.sidebar.header]                # two to choose from: shown
    assert not at.error, [e.value for e in at.error]
    assert any(e.label == "Terms and sources: 33 quotes, 33 on the cited page" for e in at.expander)
    text = all_text(at)
    assert "Comparison with the saved XPO, Inc. terms: 26 of 26 match" in text
    t = next(t for t in tables(at) if "Check" in t and "quote on p.131" in t)
    assert "≤ 3.00x maintenance, quarterly" in t
    assert row_cells(find_table(at, "Secured net leverage"), "Secured net leverage")   # results run on them
    at.selectbox(key="company_choice").set_value("XPO (saved terms)").run()
    assert not at.exception, at.exception


def test_the_ai_used_is_saved_with_each_reading(monkeypatch, tmp_path):
    import json
    from engine import extraction as ai
    answers = answers_by_type()
    at = ai_app(monkeypatch, tmp_path, samples=True)
    words = lambda: " ".join(str(m.value) for m in list(at.markdown) + list(at.caption))
    assert "Download the file and paste the message below to AI (Claude preferred)." in words()
    assert at.selectbox(key="ai_pick_docs").value == "Claude"                  # Claude is the first choice
    at.selectbox(key="ai_pick_docs").set_value("ChatGPT")
    for kind, box in free_rows(at):
        at.text_area(key=box).set_value(json.dumps(answers[kind]))
    at.run()
    check_each(at)
    assert not at.exception, at.exception
    runs = ai.load_runs(tmp_path)
    assert len(runs) == 4 and {r.reader for r in runs} == {"ChatGPT"}
    assert "(ChatGPT, " in words()                                       # "Read by: ... (ChatGPT, date)"
    assert ai.reader_name("claude.ai") == "Claude"                       # readings saved before the choice


def test_the_message_pasted_back_is_recognised(monkeypatch, tmp_path):
    from engine.extraction import PASTE_MESSAGE
    at = ai_app(monkeypatch, tmp_path, samples=True)
    for _, box in free_rows(at):
        at.text_area(key=box).set_value(PASTE_MESSAGE)
    at.run()
    check_each(at)
    assert any("This is the message to send to the AI, not its reply" in e.value for e in at.error)


def test_a_broken_reply_gives_a_message_to_send_claude(monkeypatch, tmp_path):
    at = ai_app(monkeypatch, tmp_path, samples=True)
    for _, box in free_rows(at):
        at.text_area(key=box).set_value('{"company": "X", "covenants": [')
    at.run()
    check_each(at)
    assert any("could not be used yet" in e.value for e in at.error)
    assert any("continue the JSON" in c.value for c in at.code)


def test_everything_is_free_no_key_box_and_an_online_copy_has_no_folder_option(monkeypatch, tmp_path):
    at = ai_app(monkeypatch, tmp_path, online=True, samples=True)
    assert not at.exception, at.exception
    assert not [t for t in at.text_input if t.key in ("ai_typed_key", "doc_folder")]
    assert not any("Read Them" in h.value for h in at.sidebar.header)              # only the yellow tab has it
    assert at.tabs[0].label.startswith("Read your documents first")
    side = " ".join(str(m.value) for m in at.sidebar.markdown)
    assert "API" not in side


def test_folder_option_reads_every_pdf(monkeypatch, tmp_path):
    import shutil
    folder = tmp_path / "deal docs"
    folder.mkdir()
    shutil.copy(ROOT / "XPO 2026 Q3 10Q.pdf", folder)
    at = ai_app(monkeypatch, tmp_path / "runs")
    at.sidebar.text_input(key="doc_folder").set_value(str(folder)).run()
    assert not at.exception, at.exception
    assert [t for t, _ in free_rows(at)] == ["10q"]


# ------------------------------------------------------------ Milestone 5: the Review tab

def test_the_sample_documents_come_already_read(monkeypatch, tmp_path):
    monkeypatch.delenv("CREDIT_NO_SAMPLE_READINGS", raising=False)                # as on the live app
    at = ai_app(monkeypatch, tmp_path, samples=True)                              # an empty reading folder
    assert not at.exception, at.exception
    assert [t.label for t in at.tabs][0] == "Read your documents first"              # nothing left to count
    assert not any(str(b.key).startswith("free_check_") for b in at.button)                      # nothing to read
    assert len(list(tmp_path.glob("*.json"))) == 4                                 # the shipped readings, copied in


def read_xpo_with_two_open_items(monkeypatch, tmp_path):
    import json
    from extraction_helpers import _all_sources
    from test_review import xpo_answers
    answers = {_all_sources(a)[0]["document"]: a for a in xpo_answers()}
    at = ai_app(monkeypatch, tmp_path, samples=True)
    for kind, box in free_rows(at):
        at.text_area(key=box).set_value(json.dumps(answers[kind]))
    at.run()
    check_each(at)
    assert not at.exception, at.exception
    return at


def review_radio(at, option: str):
    return next(r for r in at.radio if r.key.startswith("rv_choice_") and option in r.options)


def review_header(at) -> str:
    return next((h.value for h in at.header if h.value.startswith("Review")), "")


def test_saved_terms_have_no_review_box():
    at = run_app()
    assert "Review" not in [t.label for t in at.tabs] and review_header(at) == ""


def test_review_tab_lists_only_the_open_items_and_decisions_change_the_results(monkeypatch, tmp_path):
    at = read_xpo_with_two_open_items(monkeypatch, tmp_path)
    assert "Review" not in [t.label for t in at.tabs]                          # a box, not a tab
    assert review_header(at) == "Review (2)" and at.main.header[0].value == "Review (2)"    # first in tab 1
    assert any("2 items to review: see Review further down" in i.value for i in at.info)
    assert len([r for r in at.radio if r.key.startswith("rv_choice_")]) == 2      # nothing else is repeated
    lien = lambda a: next(b for b in a.session_state["base_bundle"]["terms"]["baskets"] if b["id"] == "general_liens")
    assert lien(at)["greater_of_amount"] == 480000
    radio = review_radio(at, "Use the saved value")
    radio.set_value("Use the saved value").run()
    at.button(key=radio.key.replace("rv_choice_", "rv_save_")).click().run()
    assert not at.exception, at.exception
    assert review_header(at) == "Review (1)"
    assert lien(at)["greater_of_amount"] == 150000                                  # the results use it at once
    assert row_cells(find_table(at, "Secured net leverage"), "Secured net leverage")


def test_a_typed_value_needs_a_quote_that_is_on_the_page(monkeypatch, tmp_path):
    import datetime as dt
    at = read_xpo_with_two_open_items(monkeypatch, tmp_path)
    radio = review_radio(at, "Type the exact maturity date")
    radio.set_value("Type the exact maturity date").run()
    tag = radio.key.replace("rv_choice_", "")
    at.date_input(key=f"rv_date_{tag}").set_value(dt.date(2031, 6, 1))
    at.number_input(key=f"rv_page_{tag}").set_value(129)
    at.text_input(key=f"rv_quote_{tag}").set_value("a sentence that is not in the indenture")
    at.run()
    at.button(key=f"rv_save_{tag}").click().run()
    assert any("That quote is not in the document" in e.value for e in at.error)
    assert review_header(at) == "Review (2)"
    at.text_input(key=f"rv_quote_{tag}").set_value("Global Note attached hereto on June 1, 2031").run()
    at.button(key=f"rv_save_{tag}").click().run()
    assert not at.exception, at.exception
    assert review_header(at) == "Review (1)"
    bond = at.session_state["base_bundle"]["terms"]["our_bond"]
    assert bond["maturity_date"] == "2031-06-01" and bond["source"]["page"] == 129
    at2 = ai_app(monkeypatch, tmp_path, samples=True)                                # reopening keeps the decision
    at2.selectbox(key="company_choice").set_value("XPO, Inc. (from your documents)").run()
    assert review_header(at2) == "Review (1)"


def test_a_typed_value_can_be_saved_without_a_quote(monkeypatch, tmp_path):
    import datetime as dt
    at = read_xpo_with_two_open_items(monkeypatch, tmp_path)
    radio = review_radio(at, "Type the exact maturity date")
    radio.set_value("Type the exact maturity date").run()
    tag = radio.key.replace("rv_choice_", "")
    at.date_input(key=f"rv_date_{tag}").set_value(dt.date(2031, 6, 1)).run()
    at.button(key=f"rv_save_{tag}").click().run()                                   # no page, no quote
    assert not at.exception, at.exception
    assert not at.error and review_header(at) == "Review (1)"
    bond = at.session_state["base_bundle"]["terms"]["our_bond"]
    assert bond["maturity_date"] == "2031-06-01"
    assert bond["source"].get("typed") and not bond["source"].get("quote")          # the AI's old quote is gone


# ---------------------------------------------------------------- Milestone 6: covenant terms and export

def test_covenants_sorted_into_handbook_categories_with_a_scorecard():
    at = run_app()
    assert not at.exception, at.exception
    heads = [s.value for s in at.tabs[1].subheader]
    i = heads.index("Covenants, by category")
    for name in ("Debt", "Liens (secured debt)", "Restricted payments and investments", "Unrestricted subsidiaries",
                 "Asset sales", "Change of control", "Mergers", "Affiliate transactions", "Reporting",
                 "Call protection", "Events of default and fall-away", "EBITDA and net income definitions",
                 "Maintenance tests", "Incremental debt and MFN", "Mandatory paydowns", "Serta-type uptiering"):
        assert name in heads[i:], name
    score = next(t for t in tables(at) if "<th>The bond (indenture)</th>" in t)
    assert row_cells(score, "Change of control")[0] == "Looser than typical"     # double trigger (p.15)
    assert row_cells(score, "Liens (secured debt)")[0] == "Looser than typical"  # cash netting with no cap (p.13)
    assert row_cells(score, "Debt")[0] == "Standard"                             # ratio debt at 2.00x (p.8)
    assert row_cells(score, "Mergers")[0] == "Standard"                          # read by hand from XPO (p.22)
    debt = next(t for t in tables(at) if ">Fixed charge coverage ratio (ratio debt test)" in t and "Page and quote" in t)
    assert row_cells(debt, "Fixed charge coverage ratio")[1] == "Standard"
    assert "Ratio debt at an FCCR of at least 2.00x (p.8)." in debt                    # the typical term, under it
    assert "p.59" in row_cells(debt, "Fixed charge coverage ratio")[3]                # page and quote kept
    eod = next(t for t in tables(at) if ">Cross-acceleration" in t and "Page and quote" in t)
    assert "p.85" in row_cells(eod, "Cross-acceleration")[2]
    text = all_text(at)
    assert "CREDIT needs above 1.50x" in text and "CREDIT needs above 1.25x" in text      # CREDIT's FCCR lines
    assert "so there is no springing section" in text
    # each category's yearly tables come right after its heading
    assert heads.index("FCCR (fixed charge coverage)") > heads.index("Debt")
    assert heads.index("Covenant tests") > heads.index("Maintenance tests")
    assert at.get("download_button")


def results_tables(monkeypatch, tmp_path) -> tuple:
    """(the app, {sheet: rows of every table}): what the slides are made from."""
    out = tmp_path / "results.json"
    monkeypatch.setenv("CREDIT_DUMP_EXPORT", str(out))
    at = run_app()
    book = {}
    for t in json.loads(out.read_text(encoding="utf-8"))["tables"]:
        book.setdefault(t["sheet"], []).extend(t["rows"])
    return at, book


def test_the_results_for_the_slides_match_the_screen(result, monkeypatch, tmp_path):
    at, book = results_tables(monkeypatch, tmp_path)
    assert list(book) == ["Terms and sources", "EBITDA", "Covenant terms", "Base case", "Downside case",
                          "Company-wide", "Default history"]
    for sheet, s in zip(("Base case", "Downside case"), result.scenarios):
        row = next(r for r in book[sheet] if r["label"] == "Your FCCR")
        assert [x["text"] for x in row["cells"][:len(s.periods)]] == [
            f"{s.fccr[k]['credit'].value:.2f}x" for k in s.periods]                 # every scenario
    assert row["cells"][0]["color"] == "red"                         # 2023A red, as on screen
    cross = next(r for r in book["Covenant terms"] if r["label"].startswith("Cross-acceleration"))
    assert any("p.85" in str(x["text"]) for x in cross["cells"])
    assert any(r["label"].startswith("Change of control put") for r in book["Covenant terms"])
    offered = [b.label for b in at.get("download_button")]
    assert not any("Excel" in x or "web page" in x for x in offered)       # the results leave as slides only


# ---------------------------------------------------------------- the company and bond at the top; reading models

def test_the_company_and_bond_are_at_the_top():
    at = run_app()
    heads = [str(m.value) for m in at.markdown if str(m.value).startswith("### ")]
    assert heads and "XPO" in heads[0] and "7.125%" in heads[0] and "matures Jun 1, 2031" in heads[0]
    assert any(str(s.value).startswith("What the bond lets XPO, Inc. do") for s in at.subheader)


def test_the_removed_boxes_stay_removed():
    at = run_app()
    labels = [e.label for e in at.expander]
    assert "How your model was read" not in labels and not any("No model yet" in x for x in labels)
    assert not any("One AI file for everything" in str(m.value) for m in at.markdown)


def test_sp_boxes_in_the_recovery_section(tmp_path):
    at = run_app()
    box = lambda label: next(w for w in list(at.selectbox) + list(at.text_input) if w.label == label)
    assert box("S&P issuer rating").value == "BB+" and box("S&P recovery rating on our bond").value == "6"
    assert "S&P recovery %" not in [w.label for w in at.number_input]          # one recovery box, not two
    assert not [w for w in list(at.selectbox) + list(at.text_input) if w.label == "Date of the S&P report (optional)"]
    assert "S&P issuer rating" in [w.label for w in at.tabs[0].selectbox]       # beside the bond, in the first tab
    # a new grade: its % range is shown (the saved 0% of grade '6' is not kept)
    box("S&P recovery rating on our bond").set_value("3")
    box("S&P issuer rating").set_value("BBB-")
    at.run()
    assert not at.exception, at.exception
    text = all_text(at).replace("&#x27;", "'")
    assert "50-70%" in text and "grade '3'" in text and "BBB-" in text
    from engine.recovery import grade_range
    assert [grade_range(g) for g in ("1+", "1", "2", "3", "6")] == ["100%", "90-100%", "70-90%", "50-70%", "0-10%"]


def test_slides_tab_makes_a_deck():
    import io
    from pptx import Presentation
    at = run_app()
    assert any(t.label == "Slides" for t in at.tabs)
    fmt = at.radio(key="slide_fmt")
    assert fmt.value == "Format 1: the XPO deck" and "Format 2: the SM Energy deck" in fmt.options
    assert at.radio(key="slide_what").value == "Only the Credit Wizard slides"
    text = all_text(at)
    assert "How to make the slides" not in text and "agree with the call" not in text
    assert "A link can't do this" not in text and "uses the full width" not in text
    for choice, name in (("Format 1: the XPO deck", "format1"), ("Format 2: the SM Energy deck", "format2")):
        fmt = at.radio(key="slide_fmt").set_value(choice)
        at.run()
        next(b for b in at.button if b.key == "make_slides").click()
        at.run()
        assert not at.exception, at.exception
        assert at.session_state["slides_name"].endswith(f"{name}.pptx")
        prs = Presentation(io.BytesIO(at.session_state["slides_bytes"]))
        assert len(prs.slides) > 5
        first = " ".join(sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame)
        assert "XPO" in first and "7.125%" in first and "[fill in]" in first
        notes = [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.name == "Commentary"]
        assert len(notes) >= 5                                              # pitch-guide commentary
        old = [w for w in at.warning if "since the slides were made" in str(w.value)]
        assert not old                                                      # nothing changed since they were made
        titles = [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.name == "Title"]
        cov = [x for x in titles if x.startswith("Covenant")]
        assert cov == ["Covenants: key findings", "Covenant tests and headroom"]   # two compact covenant slides
        assert not any(x.startswith(("FCCR", "What the bond lets")) for x in titles)
        report = " ".join(at.session_state["slides_report"])
        assert "Nothing runs off the slide" in report
    assert any(b.label == "Download the slides (.pptx)" for b in at.get("download_button"))
    at.radio(key="slide_fmt").set_value("Format 1: the XPO deck").run()
    assert any("since the slides were made" in str(w.value) for w in at.warning) and len(at.toast) == 1


def test_slide_list_has_headings_and_a_downside_tick_per_slide():
    import io
    import re
    from pptx import Presentation
    at = run_app()
    heads = [re.sub("<[^>]+>", "", str(m.value)) for m in at.markdown if "class='sl-head'" in str(m.value)]
    assert heads[:4] == ["Documents", "EBITDA and Covenants", "Cash Flow, Debt Capacity and Liquidity",
                         "Loss, Recovery and Value"]
    subs = [re.sub("<[^>]+>", "", str(m.value)) for m in at.markdown if "class='sl-sub'" in str(m.value)]
    assert {"EBITDA", "Covenants", "Default Risk", "Recovery and Value"} <= set(subs)
    names = [c.label for c in at.checkbox if (c.key or "").startswith("sl_inc_")]
    assert "Free cash flow" in names and not any("Downside case" in x for x in names)   # one row per slide
    fcf_key = next(c.key for c in at.checkbox if c.label == "Free cash flow")[len("sl_inc_"):].split("_")[0]
    fcf = next(c.key for c in at.checkbox if (c.key or "").startswith(f"sl_dn_{fcf_key}_"))
    count = lambda: int(re.search(r"(\d+) slides? ticked", " ".join(str(c.value) for c in at.caption)).group(1))
    before = count()
    at.checkbox(key=fcf).check().run()
    assert not at.exception, at.exception
    assert count() == before + 1
    next(b for b in at.button if b.key == "make_slides").click().run()
    prs = Presentation(io.BytesIO(at.session_state["slides_bytes"]))
    subtitles = [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame]
    assert any("Downside" in t for t in subtitles)


def test_slides_tab_makes_the_full_presentation():
    import io
    from pptx import Presentation
    at = run_app()
    at.radio(key="slide_what").set_value("The full presentation")
    at.run()
    assert not at.exception, at.exception
    assert "My own format (upload a .pptx)" not in at.radio(key="slide_fmt").options     # Format 1 or 2 only
    next(b for b in at.button if b.key == "make_slides").click()
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["slides_name"].endswith("presentation_format1.pptx")
    prs = Presentation(io.BytesIO(at.session_state["slides_bytes"]))
    assert len(prs.slides) > 30
    words = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "[to write]" in words and "Covenants: Key Findings" in words and "To Verify" in words
    cells = " ".join(c.text for s in prs.slides for sh in s.shapes if sh.has_table
                     for r in sh.table.rows for c in r.cells)
    assert "7.125%" in cells and "Senior unsecured" in cells                    # key terms from the documents
    assert at.session_state["slides_verify"]
    assert "To verify before presenting" in all_text(at)


def test_full_presentation_takes_the_ais_writing():
    import io
    import json
    from pptx import Presentation
    at = run_app()
    at.radio(key="slide_what").set_value("The full presentation")
    at.run()
    assert not any(b.key == "deck_write_file" for b in at.get("download_button"))       # no documents yet
    at.checkbox(key="slide_seg_sample").check()
    at.checkbox(key="slide_gd_sample").check()
    at.run()
    assert not at.exception, at.exception
    assert any(b.key == "deck_write_file" for b in at.get("download_button"))
    assert any("Reply with part 1 of" in str(c.value) for c in at.code)
    box = next(t for t in at.text_area if (t.key or "").startswith("deck_reply_") and t.key.endswith("_1"))
    tenk = "XPO 2025 10-K.pdf"
    box.set_value(json.dumps({"part": 1, "slides": [{"slide": "thesis", "texts": [
        {"id": "thesis.title", "text": "Why the 2031 Notes Work"},
        {"id": "thesis.47", "text": "**Room to grow:** more than 30% excess door capacity.",
         "sources": [{"document": tenk, "page": 7, "quote": "building more than 30% excess door capacity"}]},
        {"id": "thesis.55", "text": "About 18 billion pounds of freight a year.",
         "sources": [{"document": tenk, "page": 8, "quote": "we moved approximately 16 billion pounds of freight"}]}]}]}))
    at.run()
    assert not at.exception, at.exception
    assert any("Part 1: 2 boxes filled, 1 left empty" in str(w.value) for w in at.warning)
    assert any("Now part 2 of" in str(c.value) for c in at.code)
    next(b for b in at.button if b.key == "make_slides").click()
    at.run()
    assert not at.exception, at.exception
    prs = Presentation(io.BytesIO(at.session_state["slides_bytes"]))
    words = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "Why the 2031 Notes Work" in words and "Room to grow:" in words and "18 billion" not in words
    assert "Sources: XPO 2025 10-K, p. 7." in words                     # where the fact came from, on the slide
    assert any("Left out (18 not in its quotes" in what for _, what in at.session_state["slides_verify"])


def test_slides_tab_pulls_the_filings_from_sec_edgar(monkeypatch, tmp_path):
    """Made-up SEC answers (no network): the 10-Ks and the 10-Q come in by ticker, the look back's reply picks the
    8-Ks, they are pulled, and the slide writer gets all of them."""
    import json
    from engine import sec_facts, sec_filings
    from test_sec_filings import CIK, FakeSec
    fake = FakeSec()
    monkeypatch.setattr(sec_filings, "_download", fake)
    monkeypatch.setattr(sec_filings, "CACHE", tmp_path)
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [("XPO", "XPO, Inc.", CIK)])
    at = run_app()
    at.radio(key="slide_what").set_value("The full presentation")
    at.run()
    at.text_input(key="slide_edgar_q").set_value("XPO")
    at.run()
    next(b for b in at.button if b.key == "slide_edgar_go").click()
    at.run()
    assert not at.exception, at.exception
    got = at.session_state["slide_edgar"]
    assert [d.name for d in got["tenks"]] == ["XPO 10-K FY2025 (SEC EDGAR)", "XPO 10-K FY2023 (SEC EDGAR)"]
    assert [d.name for d in got["guides"]] == ["XPO 10-Q 2026-09-30 (SEC EDGAR)",
                                               "XPO earnings release 2026-11-02 (SEC EDGAR)"]   # 8-K item 2.02, ex. 99.1
    assert any(t.key.startswith("slide_lb_reply_") for t in at.text_area if t.key)
    next(t for t in at.text_area if str(t.key).startswith("slide_lb_reply_")).set_value(json.dumps({
        "events": [{"date": "2024-01-15", "kind": "acquisition", "what": "Bought Yellow terminals for $870 million.",
                    "source": "https://example.com/yellow", "eight_k": "0001166003-24-000005"}],
        "read_8ks": [{"accession": "0001166003-24-000005", "why": "the deal"}]}))
    at.run()
    assert not at.exception, at.exception
    next(b for b in at.button if b.key == "slide_lb_go").click()
    at.run()
    assert not at.exception, at.exception
    assert [d.name for d in at.session_state["slide_edgar"]["eightks"]] == ["XPO 8-K 2024-01-15 (SEC EDGAR)"]
    text = " ".join(str(m.value) for m in at.markdown)
    assert "XPO 10-Q 2026-09-30 (SEC EDGAR)" in text and "XPO 8-K 2024-01-15 (SEC EDGAR)" in text
    missing = " ".join(str(w.value) for w in at.warning if "Not in the documents" in str(w.value))
    assert "Deal history" not in missing and "10-Q" not in missing and "Earnings call" not in missing


def test_model_review_pulls_the_10ks_from_sec_edgar(monkeypatch, tmp_path):
    """The model side takes the same pull: the 10-Ks go to the 10-K comparison, and the newest 10-K's MD&A joins the
    guidance documents for the forward-looking checks (the earnings call stays where it is)."""
    from engine import sec_facts, sec_filings
    from test_sec_filings import CIK, FakeSec
    monkeypatch.setattr(sec_filings, "_download", FakeSec())
    monkeypatch.setattr(sec_filings, "CACHE", tmp_path)
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [("XPO", "XPO, Inc.", CIK)])
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.text_input(key="mr_edgar_q").set_value("XPO").run()
    next(b for b in at.button if b.key == "mr_edgar_go").click()
    at.run()
    assert not at.exception, at.exception
    assert len(at.session_state["mr_edgar"]["tenks"]) == 2
    assert at.checkbox(key="seg_sample").disabled                        # the pulled 10-Ks stand in for the sample


def test_one_sec_pull_serves_the_whole_app(monkeypatch, tmp_path):
    """Where a tab asks for the 10-Ks it offers the SEC pull right there; that pull is the same one the sidebar and
    the Slides tab use, and the company picked starts every other SEC box."""
    from engine import sec_facts, sec_filings
    from test_sec_filings import CIK, FakeSec
    monkeypatch.setattr(sec_filings, "_download", FakeSec())
    monkeypatch.setattr(sec_filings, "CACHE", tmp_path)
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [("XPO", "XPO, Inc.", CIK)])
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    assert not at.exception, at.exception
    at.text_input(key="nomodel_rev_sec_query").set_value("XPO").run()      # in the Revenue build tab itself
    next(b for b in at.button if b.key == "nomodel_rev_sec_go").click()
    at.run()
    assert not at.exception, at.exception
    assert len(at.session_state["mr_edgar"]["tenks"]) == 2                 # the sidebar has them too
    assert at.checkbox(key="seg_sample").disabled
    at.radio(key="function").set_value("Interpret the Results").run()
    assert not at.exception, at.exception
    assert at.text_input(key="bd_sec_q").value == "XPO"                    # the bond side starts with the company
    at.radio(key="slide_what").set_value("The full presentation").run()
    assert at.session_state["slide_edgar"]["tenks"][0].name == "XPO 10-K FY2025 (SEC EDGAR)"
    assert at.text_input(key="slide_edgar_q").value == "XPO"


def test_filings_pulled_from_sec_are_saved_with_the_company_and_load_without_a_click(monkeypatch, tmp_path):
    import streamlit as st
    from engine import sec_facts, sec_filings
    from test_sec_filings import CIK, FakeSec
    monkeypatch.setenv("CREDIT_SAVED_DIR", str(tmp_path / "saved"))
    monkeypatch.setattr(sec_filings, "_download", FakeSec())
    monkeypatch.setattr(sec_filings, "CACHE", tmp_path / "sec")
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [("XPO", "XPO, Inc.", CIK)])
    st.cache_data.clear()
    st.cache_resource.clear()
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.text_input(key="mr_edgar_q").set_value("XPO").run()
    at.button(key="mr_edgar_go").click().run()
    at.text_input(key="save_as").set_value("Pull Test").run()
    at.button(key="save_uploads").click().run()                            # nothing uploaded: the pull alone is saved
    assert not at.exception, at.exception
    assert any("Saved 4 documents for Pull Test" in s.value for s in at.success), [s.value for s in at.success]
    want = [d.fingerprint for d in at.session_state["sec_core"]["tenks"]]

    def no_sec(*a, **k):
        raise AssertionError("SEC was asked again")
    monkeypatch.setattr(sec_filings, "_download", no_sec)
    monkeypatch.setattr(sec_filings, "CACHE", tmp_path / "empty")
    st.cache_data.clear()                                                  # the list of companies is kept a minute
    new = run_app()
    new.radio(key="function").set_value("Build and Improve the Model").run()
    new.selectbox(key="saved_company").set_value("Pull Test").run()
    assert not new.exception, new.exception
    got = new.session_state["sec_core"]
    assert [d.fingerprint for d in got["tenks"]] == want and len(got["guides"]) == 2 and got["eight_list"]
    assert any("Loaded with the saved company Pull Test" in c.value for c in new.caption)
    new.selectbox(key="saved_company").set_value(new.selectbox(key="saved_company").options[0]).run()
    assert not new.exception and not new.session_state["sec_core"]         # another company never sees them


def test_ten_ks_without_checked_segment_numbers_still_build(monkeypatch, fresh_cache):
    from engine import segments
    real = segments.check_reading

    def none_found(answer, doc):
        r = real(answer, doc)
        for i in r.items:
            if i.kind not in segments.STATEMENT_KINDS:
                i.checked, i.problem = False, "quote not found"
        return r
    monkeypatch.setattr(segments, "check_reading", none_found)
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    assert not at.exception, at.exception
    assert not [w.value for w in at.warning if "needs each segment's revenue" in w.value]     # it always builds
    at.radio(key="function").set_value("Interpret the Results").run()
    at.checkbox(key="slide_seg_sample").check().run()
    assert not at.exception, at.exception


def test_the_build_tabs_and_slides_work_when_a_segment_has_ended(monkeypatch, fresh_cache):
    from engine import segments
    real = segments.check_reading

    def ended(answer, doc):
        r = real(answer, doc)
        for i in r.items:
            if i.segment == "North American LTL":
                i.values = {y: v for y, v in i.values.items() if y < 2025}
        return r
    monkeypatch.setattr(segments, "check_reading", ended)
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    assert not at.exception, at.exception
    assert "export_rev_build" in at.session_state
    at.radio(key="function").set_value("Interpret the Results").run()
    at.checkbox(key="slide_seg_sample").check().run()
    assert not at.exception, at.exception


def test_slides_tab_adds_the_revenue_and_cost_build_slides():
    import io
    from pptx import Presentation
    at = run_app()
    at.checkbox(key="slide_seg_sample").check()
    at.checkbox(key="slide_gd_sample").check()
    at.run()
    assert not at.exception, at.exception
    next(b for b in at.button if b.key == "make_slides").click()
    at.run()
    assert not at.exception, at.exception
    prs = Presentation(io.BytesIO(at.session_state["slides_bytes"]))
    titles = [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.name == "Title"]
    assert "Revenue Build: All Segments" in titles and "Cost Build: All Segments" in titles
    assert "Revenue Build: North American LTL" in titles
    assert not any("downside" in t.lower() for t in titles)                 # downside versions are unticked


def test_slide_instructions_pick_the_slides_from_the_pasted_reply():
    import io
    import json
    from pptx import Presentation
    at = run_app()
    wish = "Only the title slide and the first section, retitled"
    at.session_state["slide_wish"] = wish
    at.run()
    prompt = next(str(c.value) for c in at.code if "ANALYST'S REQUEST" in str(c.value))
    assert wish in prompt and "[s1]" in prompt
    at.session_state["slide_wish_reply"] = json.dumps({"request": wish, "slides": [
        {"id": "title"}, {"id": "s1", "title": "My chosen slide", "commentary": False}]})
    at.run()
    assert not at.exception, at.exception
    assert "from your instructions" in " ".join(str(c.value) for c in at.caption)
    next(b for b in at.button if b.key == "make_slides").click()
    at.run()
    prs = Presentation(io.BytesIO(at.session_state["slides_bytes"]))
    titles = [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.name == "Title"]
    assert titles and all(t.startswith("My chosen slide") for t in titles)
    assert not any(sh.name == "Commentary" for s in prs.slides for sh in s.shapes)


def test_graph_switch_draws_base_and_downside_and_goes_on_the_slide():
    import io
    from pptx import Presentation
    at = run_app()
    key = next(t.key for t in at.toggle if t.key.startswith("graph_fccr"))
    at.toggle(key=key).set_value(True).run()
    assert not at.exception, at.exception
    pick = next(m for m in at.multiselect if m.key.startswith("graph_lines_fccr"))
    assert pick.value == ["Your FCCR (base)", "Your FCCR (downside)"]
    assert "Indenture FCCR (downside)" in pick.options
    pick.set_value(["Your FCCR (downside)"]).run()
    next(b for b in at.button if b.key == "make_slides").click()
    at.run()
    prs = Presentation(io.BytesIO(at.session_state["slides_bytes"]))
    fccr = next(s for s in prs.slides if any(sh.name == "Title" and sh.text_frame.text.startswith("FCCR")
                                             for sh in s.shapes))
    chart = next(sh.chart for sh in fccr.shapes if sh.has_chart)
    assert [sr.name for sr in chart.plots[0].series] == ["Your FCCR (downside)"]


def test_a_change_in_the_recovery_box_reruns_the_results():
    at = run_app()
    box = next(n for n in at.number_input if (n.key or "").startswith("r2_"))      # EBITDA multiple
    before = html_blocks(at)
    box.set_value(9.0).run()
    assert not at.exception, at.exception
    assert html_blocks(at) != before                              # the recovery used the new multiple




def test_bond_picker_choice_changes_the_title_and_is_remembered(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIT_BOND_CHOICES", str(tmp_path / "bonds.json"))
    at = run_app()
    assert not at.exception, at.exception
    title = lambda: next(m.value for m in at.markdown if m.value.startswith("### "))
    pick = next(s for s in at.selectbox if s.label == "Bond we're analyzing")
    assert "7.125%" in title() and "indenture read" in pick.options[pick.index]
    other = next(j for j, o in enumerate(pick.options) if "7.125%" not in o and "not read yet" in o)
    pick.select_index(other).run()
    assert not at.exception, at.exception
    assert "7.125%" not in title()
    assert any("No indenture for" in w.value for w in at.warning)
    assert (tmp_path / "bonds.json").exists()                        # remembered for next time


def test_a_bond_is_known_after_its_indenture_is_read():
    from types import SimpleNamespace as N
    from engine import bonds
    now = [N(key="a", label="6.375% Senior Notes Due 2031 · $500mm · indenture read"), N(key="b", label="4.5% Notes Due 2029 · $300mm · indenture not read yet")]
    assert bonds.find(now, "6.375% Senior Notes Due 2031 · $500mm · indenture not read yet") == "a"      # the label an open page still holds
    assert bonds.find(now, "b") == "b" and bonds.find(now, "gone") is None and bonds.find(now, None) is None


def test_nothing_loaded_shows_the_steps_and_no_company():
    at = run_app(xpo=False)
    assert not at.exception, at.exception
    assert not at.sidebar.checkbox(key="use_samples").value                 # XPO is not ticked at the start
    text = " ".join(m.value for m in at.markdown)
    assert any("Upload your model on the left" in str(i.value) for i in at.info)
    assert "Follow the steps" not in text and "Function's Purpose" not in text
    assert "XPO, Inc." not in text and "7.125%" not in text                  # no bond is named
    assert not [s for s in at.selectbox if s.label == "Bond we're analyzing"]
    at.sidebar.checkbox(key="use_samples").check().run()                     # ticking XPO brings the results
    assert any(m.value.startswith("### XPO") for m in at.markdown)


def test_tabs_hold_their_sections_and_the_free_cash_flow_table_adds_up(result):
    at = run_app()
    assert not at.exception, at.exception
    heads = lambda i: [s.value for s in at.tabs[i + 1].subheader]     # after Home
    assert "Covenants, by category" in heads(0) and "Free cash flow" in heads(1) and "Fair price" not in heads(1)
    assert any(h.startswith("Liquidity") for h in heads(1)) and any(h.startswith("Refinancing") for h in heads(2))
    assert any(h.startswith("Altman") for h in heads(2))
    s = result.scenarios[0]
    k = next(k for k in s.periods if k.endswith("P"))
    fcf = s.model.value("free_cash_flow", k)
    t = find_table(at, "Total paid to shareholders")
    from engine.explain import money
    assert money(fcf) in row_cells(t, "Free cash flow")              # the model's Output-tab free cash flow
    assert "Dividends and buybacks" not in heads(1)                   # one table now, called Free cash flow


def test_the_first_tab_holds_what_was_above_the_ebitda_add_backs():
    at = run_app()
    assert not at.exception, at.exception
    home, cov = at.tabs[0], at.tabs[1]
    assert home.label == "Read your documents first"
    home_text = " ".join(str(m.value) for m in home.markdown)
    cov_text = " ".join(str(m.value) for m in cov.markdown)
    assert any("Terms and sources" in e.label for e in home.expander)          # documents and quotes
    assert "Breaks the limit" not in home_text                                  # no colour key on Home
    assert not home.get("download_button") and "Save as a holding" not in [e.label[:17] for e in home.expander]   # on Slides
    assert any(t.label == "Slides" for t in at.tabs)
    assert "Breaks the limit" not in cov_text and not any("Terms and sources" in e.label for e in cov.expander)
    assert "EBITDA" in cov_text                                                 # the first tab starts at EBITDA


def test_which_function_question_switches_between_the_bond_and_modeling_help():
    at = run_app()
    assert not at.exception, at.exception
    q = at.radio(key="function")
    assert "Which function" not in q.label and q.value == "Interpret the Results"
    assert list(q.options) == ["Build and Improve the Model", "Interpret the Results",
                              "Monitor a Position"]                       # model first
    assert len([t for t in at.tabs if not t.label.startswith(("BUY", "HOLD", "SELL"))]) == 8   # the bond side
    q.set_value("Build and Improve the Model").run()
    assert not at.exception, at.exception
    assert [t.label for t in at.tabs] == ["Read your documents first", "Model Check and Consolidations", "Projections",
                                          "Projection Building", "Revenue Build", "Cost Build", "Full Model Export"]   # no bond tabs
    text = " ".join(str(m.value) for m in at.markdown)
    assert "**Recommended:** the latest 10-K" in text and "Function's Purpose" not in text
    at.checkbox(key="review_sample").check().run()                     # the XPO sample model is checked
    assert not at.exception, at.exception
    assert [t.label for t in at.tabs] == ["Read your documents first", "Model Check and Consolidations", "Projections",
                                          "Projection Building", "Revenue Build", "Cost Build", "Full Model Export"]
    assert [s.value for s in at.tabs[1].subheader] == [
        "Income statement and balance sheet: keep separate or combine",
        "Suggestions for XPO_CREDIT_Underwriting_Model Base.xlsx", "Against the 10-Ks"]
    assert [s.value for s in at.tabs[2].subheader] == ["How to project each line"]
    assert [h.value for h in at.tabs[2].header] == ["Checks Against Management's Guidance"]
    tables = " ".join(str(m.value) for m in at.markdown if "ct findings" in str(m.value))
    assert "Dividends % of Net Income" in tables and "#REF!" in tables
    at.radio(key="function").set_value("Interpret the Results").run()
    assert len([t for t in at.tabs if not t.label.startswith(("BUY", "HOLD", "SELL"))]) == 8


def test_the_income_statement_and_balance_sheet_calls_use_the_xpo_sample():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="review_sample").check().run()
    assert any("needs the 10-K numbers below first" in str(i.value) for i in at.info)
    at.checkbox(key="seg_sample").check().run()
    assert not at.exception, at.exception
    labels = [e.label for e in at.expander]
    assert "Income statement (10 lines in the model)" in labels
    assert "Balance sheet (20 lines in the model, 1 to look at)" in labels
    html_ = " ".join(str(m.value) for m in at.markdown)
    assert "29 of 30 lines already set up the suggested way; 1 to look at: Paid-in capital and other equity" in html_
    assert "<tr class='into'><td><span class='tip'><span class='g'>Operating taxes and licenses" in html_ and "XPO 2025 10-K.pdf, p.66" in html_
    assert "How to project each line" in [x.value for x in at.tabs[2].subheader] and "Zero it out" in html_
    assert "Days receivable (DSO)" in html_ and "Debt schedule" in html_ and "RECOMMENDED" in html_
    assert "Why: CREDIT&#x27;s standard: every model" in html_ or "Why: CREDIT's standard: every model" in html_
    assert "Days receivable × revenue ÷ 365<span class='ok'> ✓</span>" in html_
    # the Revenue and Cost build ways link to their tabs (opened by MODEL_TAB_SCRIPT, no reload)
    assert "<a class='tablink' href='#tab-Revenue-Build' target='_self'>the Revenue Build tab ↗</a>" in html_
    assert "href='#tab-Cost-Build'" in html_
    assert any("a.tablink" in str(e.proto) for e in at.get("iframe"))
    assert "What the company pays other carriers" in html_                    # hovering over a line's name
    assert "lines read" not in " ".join(str(c.value) for c in at.caption)     # no reading lines when all is found


def test_the_segment_analysis_builds_xpo_revenue_and_takes_edits():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()                       # no model needed for the segment tab
    assert not at.exception, at.exception
    seg = at.tabs[4]
    assert [s.value for s in seg.subheader] == ["Revenue Build"]
    assert "How to project each line" in [s.value for s in at.tabs[2].subheader]          # both tabs work without a model
    assert any(e.label.startswith("Balance sheet (") for e in at.tabs[1].expander)
    assert not [i for t in at.tabs[1:3] for i in t.info if "Upload your model" in str(i.value) and str(i.value) != "Upload your model first."]
    html_ = " ".join(str(m.value) for m in seg.markdown)
    assert "#### North American LTL" in html_ and "#### European Transportation" in html_
    assert "Working days" in html_ and "2030E" in html_ and "10,346" not in html_   # no guidance yet
    assert any("follow history only" in str(c.value) for c in seg.caption)
    at.checkbox(key="gd_sample").check().run()
    html_ = " ".join(str(m.value) for m in at.tabs[4].markdown)
    assert "10,346" in html_                                          # total revenue 2030E with the guidance
    assert "low end" in html_ and "Revenue CAGR of 6% to 8%" in html_  # why, on hover


def test_the_model_is_compared_with_the_xpo_sample_10ks():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="review_sample").check().run()
    assert any("compares your model with the company's 10-Ks" in str(i.value) for i in at.info)
    at.checkbox(key="seg_sample").check().run()
    assert not at.exception, at.exception
    assert "Against the 10-Ks" in [s.value for s in at.subheader]
    labels = [e.label for e in at.expander]
    assert "To fix: actual years that differ from the 10-K (3)" in labels      # rounding-only ones left out
    assert "Questions: in the 10-K but not in the model (5)" in labels
    assert not any("match the 10-K" in x or "built from several" in x for x in labels)   # nothing to change: counted
    assert any("19 rows match the 10-K, 5 add up several 10-K lines correctly, 2 differ only by rounding" in
               str(c.value) for c in at.caption)
    html_ = " ".join(str(m.value) for m in at.markdown)
    assert "2024: the model has 4,900,000, the 10-K says 4,899" in html_        # the $1mm revenue gap
    assert "leaves out Corporate" in html_ and "XPO 2025 10-K.pdf, p.89" in html_


def test_the_projections_are_checked_against_the_xpo_sample_guidance():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="review_sample").check().run()
    assert any("needs the 10-K comparison in the Model Check and Consolidations tab first" in str(i.value)
               for i in at.info)
    at.checkbox(key="seg_sample").check().run()
    assert any("No guidance yet" in str(i.value) for i in at.info)
    at.checkbox(key="gd_sample").check().run()
    assert not at.exception, at.exception
    labels = [e.label for e in at.expander]
    assert "Outside guidance: more cautious than management (4)" in labels
    assert "Guidance your model agrees with (5)" in labels and "Segments (2)" not in labels      # split section removed
    assert "Outside the past range: management gives a direction, not a number (6)" in labels   # no number to match
    html_ = " ".join(str(m.value) for m in at.markdown)
    assert "Revenue CAGR of 6% to 8%" in html_ and "Keep it split ✓" not in html_
    assert not any("Projections out of line with history" in e.label for e in at.expander)   # moved, see above


def test_a_transcript_can_be_pasted_instead_of_uploaded(monkeypatch, tmp_path):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="review_sample").check().run()
    at.checkbox(key="seg_sample").check().run()
    at.checkbox(key="gd_pshow").check().run()
    at.text_area(key="gd_ptext").set_value("too short").run()
    at.button(key="gd_padd").click().run()
    assert any("too short" in str(e.value) for e in at.error)
    words = "\n\n".join(f"Paragraph {i}. For 2027 we expect revenue growth of 4% to 6% and adjusted EBITDA of "
                         f"$1.3 billion to $1.4 billion." for i in range(80))
    at.text_input(key="gd_pname").set_value("Q3 2026 call")
    at.text_area(key="gd_ptext").set_value(words).run()
    at.button(key="gd_padd").click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["gd_pasted"]) == 1 and at.text_area(key="gd_ptext").value == ""
    text = " ".join(str(m.value) for m in at.markdown)
    assert "Q3 2026 call" in text and "(Earnings call transcript" in text                # listed and waiting
    assert any(b.label == "Download the file" for b in at.get("download_button"))
    assert "**Q3 2026 call** (Earnings" in text                                  # its own reading box
    rm = next(b for b in at.button if b.key.startswith("gd_prm_"))
    rm.click().run()
    assert at.session_state["gd_pasted"] == []


def test_a_pasted_call_is_saved_with_the_uploads_and_loads_next_time(monkeypatch, tmp_path):
    import streamlit as st
    monkeypatch.setenv("CREDIT_SAVED_DIR", str(tmp_path / "saved"))
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path / "seg"))
    words = "\n\n".join(f"Paragraph {i}. For 2027 we expect revenue growth of 4% to 6%." for i in range(80))
    st.cache_data.clear()
    st.cache_resource.clear()
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="gd_pshow").check().run()
    at.text_input(key="gd_pname").set_value("Q3: 2026 call?")          # characters a file name can't have
    at.text_area(key="gd_ptext").set_value(words).run()                # pasted, "Add the pasted text" never pressed
    at.text_input(key="save_as").set_value("Paste Test").run()
    at.button(key="save_uploads").click().run()
    assert not at.exception, at.exception
    assert any("Saved 1 document" in str(s.value) for s in at.success), [e.value for e in at.error]
    first = at.session_state["gd_pasted"][0]
    assert [p.name for p in (tmp_path / "saved" / "Paste Test" / "pasted").iterdir()] == ["Q3_ 2026 call_.json"]

    st.cache_data.clear()
    again = run_app()
    again.radio(key="function").set_value("Build and Improve the Model").run()
    again.checkbox(key="review_sample").check().run()
    again.checkbox(key="seg_sample").check().run()
    again.selectbox(key="saved_company").set_value("Paste Test").run()
    assert not again.exception, again.exception
    assert any("Using the saved pasted text: Q3: 2026 call?" in str(x.value) for x in again.caption)
    keys = [b.key for b in again.get("download_button") if b.key]
    assert any(first.fingerprint[:12] in k for k in keys), keys         # the same document: its reading box is there
    again.radio(key="function").set_value("Monitor a Position").run()   # and in the other functions
    assert not again.exception, again.exception
    assert any("✓ Q3: 2026 call? (transcript" in str(x.value) for x in again.caption)


def test_every_paste_box_says_to_press_ctrl_enter():
    import ast
    missing = []
    for f in sorted((ROOT / "ui").glob("*.py")):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "text_area" and n.args:
                label = ast.unparse(n.args[0])
                if "Paste" in label and "Ctrl + Enter" not in label:
                    missing.append((f.name, label))
    assert not missing, missing


def test_the_left_column_can_be_made_twice_as_wide():
    at = run_app()
    wide = lambda: any("min(600px" in str(m.value) for m in at.markdown)     # noqa: E731
    assert not wide()
    at.button(key="cw_widen_btn").click().run()
    assert wide()
    at.button(key="cw_widen_btn").click().run()
    assert not wide() and not at.exception


def test_the_intro_plays_once_per_visit(monkeypatch):
    monkeypatch.delenv("CREDIT_NO_INTRO", raising=False)
    at = run_app()
    assert not at.exception, at.exception
    intro = [e for e in at.get("html") if "Bang, Baby!" in str(e.proto)]
    assert len(intro) == 1
    at.radio(key="function").set_value("Build and Improve the Model").run()
    assert not [e for e in at.get("html") if "Bang, Baby!" in str(e.proto)]     # not again on the next click



def test_the_cost_build_projects_xpo_costs_and_meets_the_guidance():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    assert not at.exception, at.exception
    cost = at.tabs[5]
    assert [s.value for s in cost.subheader] == ["Cost Build"]
    html_ = " ".join(str(m.value) for m in cost.markdown)
    assert "#### North American LTL" in html_ and "#### Corporate" in html_
    assert "Productivity gain" in html_ and "Purchased transportation, % of revenue" in html_
    assert "Adjusted operating ratio" in html_ and "3,424" in html_          # the 10-K's 2025 total salaries
    assert "**Management's guidance**" not in html_                          # nothing to check without guidance
    at.checkbox(key="gd_sample").check().run()
    assert not at.exception, at.exception
    html_ = " ".join(str(m.value) for m in at.tabs[5].markdown)
    assert html_.count("✓ meets it") == 3 and "250 basis points or better" in html_
    assert "costs aimed at management" in " ".join(str(c.value) for c in at.tabs[5].caption)


def test_the_downside_and_simple_switches_change_both_builds():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    at.checkbox(key="gd_sample").check().run()
    at.toggle(key="down_rev").set_value(True).run()                 # one switch for both build tabs
    assert not at.exception, at.exception
    assert at.session_state["down_cost"] is True
    rev = " ".join(str(m.value) for m in at.tabs[4].markdown)
    assert "Base case total revenue" in rev and "Downside, the trough" in rev      # the Why these numbers drop-down
    cost = " ".join(str(m.value) for m in at.tabs[5].markdown)
    assert "Fixed-cost deleverage" in cost and "Base case adjusted EBITDA" in cost
    assert cost.count("✗ misses it") == 2                         # the downside is not meant to meet the guidance
    at.toggle(key="simple_cost").set_value(True).run()
    at.toggle(key="simple_rev").set_value(True).run()
    assert not at.exception, at.exception
    assert "Operating costs" in " ".join(str(m.value) for m in at.tabs[5].markdown)          # several lines in one
    assert "Pounds per day" in " ".join(str(m.value) for m in at.tabs[4].markdown)
    at.toggle(key="down_cost").set_value(False).run()
    assert at.session_state["down_rev"] is False
    assert " ".join(str(m.value) for m in at.tabs[5].markdown).count("✓ meets it") == 3


def test_other_cost_schedules_are_built_from_a_dropdown(monkeypatch):
    import zlib
    from engine import fuel_price
    monkeypatch.setattr(fuel_price, "attach", lambda h, live=None: setattr(h, "fuel_price", None) or h)   # with a price, fuel is always built
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    cost = at.tabs[5]
    assert "View other recommended schedules" in [e.label for e in cost.expander]
    text = lambda: " ".join(str(m.value) for m in at.tabs[5].markdown)      # noqa: E731
    fuel = "Fuel, operating expenses and supplies"
    assert "High importance" in text() and f"{fuel}, per unit: growth" not in text()
    seg = "North American LTL"
    tag = "costb00" + f"{zlib.crc32(seg.encode()):08x}"
    at.session_state[f"sb_kept_{tag}"] = typed = {f"cost|{seg}|Purchased transportation|share": {2026: 0.04}}    # a number typed before
    at.run()
    press = lambda label: next(b for b in at.tabs[5].button if b.label == label and b.key == f"sched_{zlib.crc32(f'{seg}|{fuel}'.encode()):08x}").click().run()   # noqa: E731
    press("Build schedule")
    assert not at.exception, at.exception
    assert f"{fuel}, per unit: growth" in text()
    assert at.session_state["cost_edits_base_00"] == typed                   # kept when the rows change
    assert any(m == "unit" for ln, m in next(s for s in at.session_state["export_cost_build"].segments if s.name == seg).lines if ln.item == fuel)
    press("Remove schedule")
    assert not at.exception and f"{fuel}, per unit: growth" not in text() and at.session_state["cost_edits_base_00"] == typed
    at.toggle(key="simple_cost").set_value(True).run()
    assert not at.exception and "View other recommended schedules" not in [e.label for e in at.tabs[5].expander]


def test_build_tabs_download_excel():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    at.toggle(key="down_rev").set_value(True).run()
    assert not at.exception, at.exception
    labels = [str(e.proto.label) for e in at.get("download_button")]
    assert "Download the revenue build (Excel)" in labels
    assert "Download the revenue and cost builds (Excel)" in labels


def test_debt_capacity_explains_each_line_and_shows_the_maturity_chart():
    at = run_app()
    assert not at.exception, at.exception
    html_ = " ".join(str(m.value) for m in at.markdown)
    how = next(e for e in at.expander if e.label == "How each line is worked out")
    text = " ".join(str(m.value) for m in how.markdown)
    for line in ("(1) Ratio debt", "(2) Bank-loan basket left", "(3) General debt basket left",
                 "Total new debt capacity", "of which can be secured", "secured room the banks allow"):
        assert line in text                                                   # every line of the table
    assert text.count("Formula:") == 6 and "LTM:" in text                    # its formula, one year worked
    assert "Debt maturities and revolver" in html_                            # the maturity chart's heading
    assert any("Finance leases" in str(m.value) for m in at.markdown)         # undated debt listed under it


def test_zscore_names_its_version_industry_rank_and_explains_each_piece():
    at = run_app()
    assert not at.exception, at.exception
    text = " ".join(str(m.value) for m in at.markdown)
    assert "Z\"-score (non-manufacturers)" in text and "· Transportation" in text     # one line, chosen by the app
    assert not [r for r in at.radio if "Z-score" in r.label or "formula" in r.label.lower()]
    how = next(e for e in at.expander if e.label == "How the Z-score is worked out")
    inner = " ".join(str(m.value) for m in how.markdown)
    for x in ("X1", "X2", "X3", "X4"):
        assert f"**{x}:" in inner
    assert "X5" not in inner.split("Altman")[0] or "original Z only" not in inner   # Z" has no X5 line
    assert "= **4.79**" in inner and "safe above 5.85, distress below 4.35" in inner


def test_fred_adds_the_rating_index_spread_and_todays_sofr():
    at = run_app()
    assert not at.exception, at.exception
    text = " ".join(str(m.value) for m in at.markdown)
    assert "**The market's spread for BB+ bonds (S&P rates XPO, Inc. BB+)**" in text
    caps = " ".join(str(c.value) for c in at.caption)
    assert "SOFR today:" in caps and "in your model for 2026P" in caps
    assert "fred.stlouisfed.org/series/BAMLH0A1HYBB" in caps and "BAMLC0A4CBBB" in caps    # both indices cited
    assert re.search(r"The BB\+ .*?spread is \d{2,3}bp today", caps)     # the notch estimate (FRED's latest day)
    assert "67% of the way" not in caps and not [n for n in at.number_input if n.key == "px_notch_oas"]


def test_fred_checks_the_cost_build_against_wages_and_the_revenue_build_has_no_demand_check():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    assert not at.exception, at.exception
    rev = " ".join(str(m.value) for m in at.tabs[4].markdown)
    assert "Total revenue" in rev and "Industry demand" not in rev and "truck tonnage" not in rev
    assert not [s for s in at.selectbox if s.key == "demand_industry"]
    cost = " ".join(str(m.value) for m in at.tabs[5].markdown)
    assert "#### Wage inflation check (FRED)" in cost and "Industry: hourly pay, Transportation" in cost
    assert "North American LTL: wage inflation" in cost


def test_wrds_sections_hidden_and_free_forecasts_shown(tmp_path, monkeypatch):
    import json
    from engine import default_history as dh, market
    monkeypatch.delenv("WRDS_UPLOADS", raising=False)
    cik = dh.lookup_sic("XPO, Inc.", online=False)["cik"]
    est = {"estimates": [{"date": f"{y}-12-31", "horizon": "fiscal year", "revenue_estimate_average": str(v * 1e6),
                          "revenue_estimate_low": str(v * 0.95e6), "revenue_estimate_high": str(v * 1.05e6),
                          "revenue_estimate_analyst_count": "20.00", "eps_estimate_average": "5.0"}
                         for y, v in ((2026, 9000), (2027, 9500))]}           # made-up numbers
    cache = tmp_path / "est.json"
    cache.write_text(json.dumps({str(int(cik)): {"ticker": "XPO", "fetched": "2026-12-14", "raw": est}}))
    monkeypatch.setattr(market, "ESTIMATES_CACHE", cache)
    at = run_app()
    assert not at.exception, at.exception
    text = " ".join(str(m.value) for m in at.markdown)
    assert "Analysts' average" not in text                 # moved to the model's Projections tab
    assert "see the Projections tab of *Build and Improve the Model*" not in text
    assert "IBES consensus" not in text and "Credit default swap spread" not in text
    assert "Upload the IBES consensus file" not in [u.label for u in at.get("file_uploader")]
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="review_sample").check().run()
    assert not at.exception, at.exception
    proj = " ".join(str(m.value) for m in next(t for t in at.tabs if t.label == "Projections").markdown)
    import html
    proj = html.unescape(proj)
    assert "Analysts' average" in proj and "9,000mm" in proj and "9,500mm" in proj
    assert "Your model" in proj and "Yours against theirs" in proj, proj[:3000]
    assert "Growth: analysts" in proj and "+5.6%" in proj          # 9,500 / 9,000
    assert "Debt ÷ EBITDA: analysts" in proj and "EBITDA ÷ interest: your model" in proj
    assert "EPS" not in proj and "earnings per share" not in proj.lower()


def test_ibes_and_markit_files_add_their_sections(monkeypatch):
    monkeypatch.setenv("WRDS_UPLOADS", "on")
    data = Path(__file__).parent / "data"
    at = AppTest.from_file(APP, default_timeout=90)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    for key, f in (("ibes_file", "ibes_sample.csv"), ("markit_file", "markit_sample.csv")):
        at.session_state[key + "_given"] = ((data / f).read_bytes(), f)
    at.run()
    assert not at.exception, at.exception
    text = " ".join(str(m.value) for m in at.markdown)
    assert "5-year CDS spread" in text and "185bp" in text and "3.08% a year" in text
    at.radio(key="function").set_value("Build and Improve the Model").run()        # IBES sits with the analysts
    at.checkbox(key="review_sample").check().run()
    assert not at.exception, at.exception
    proj = " ".join(str(m.value) for m in next(t for t in at.tabs if t.label == "Projections").markdown)
    assert "Revenue: consensus (median)" in proj and "8,900mm" in proj and "Revenue: your base case" in proj


def test_without_an_sp_report_the_app_estimates_the_recovery_assumptions():
    at = run_app()
    b = at.session_state["base_bundle"]
    b["recovery"]["assumptions"]["ebitda_at_emergence"] = 0
    b["recovery"]["source"]["date"] = "not entered"
    at.session_state["base_bundle"] = b
    at.session_state["bundle_version"] = at.session_state["bundle_version"] + 1     # fresh boxes
    at.run()
    assert not at.exception, at.exception
    ebitda = next(w for w in at.number_input if w.label == "EBITDA at default ($mm)")
    assert 380 < ebitda.value < 480
    caps = " ".join(str(c.value) for c in at.caption)
    assert "has used since March 31, 2026" not in caps
    # the business sets the multiple, and is remembered; the rebound raises the recovery
    box = lambda label: next(w for w in at.selectbox if w.label == label)
    multiple = lambda: next(w for w in at.number_input if w.label == "EBITDA multiple (x)").value
    matched = box("Business").value
    assert matched == "Transportation, cyclical" and multiple() == 5.0
    box("Business").set_value("Telecom and cable").run()
    assert not at.exception and multiple() == 6.0 and box("Business").value == "Telecom and cable"
    box("Business").set_value(matched).run()
    assert not at.exception and multiple() == 5.0
    before = html_blocks(at)
    assert "No rebound after a recession is counted" in " ".join(str(m.value) for m in at.markdown)
    box("Rebound after a recession").set_value(0.15).run()
    assert not at.exception and html_blocks(at) != before
    assert "No rebound after a recession is counted" not in " ".join(str(m.value) for m in at.markdown)


def _offline_xpo(tmp_path, monkeypatch) -> dict:
    """XPO's filings, SOFR, the Fed's outlook and its debt, all from tests/data (no network)."""
    import json
    import openpyxl
    from engine import model_build as mb, sec_facts as sf
    data = Path(__file__).parent / "data"
    cache = tmp_path / "facts"
    cache.mkdir()
    (cache / "0001166003.json").write_text((data / "sec_xpo_facts.json").read_text())
    monkeypatch.setattr(sf, "CACHE", cache)
    monkeypatch.setattr(sf, "load", lambda cik, fetch=True, cache=cache, keep=None, timeout=30.0:
                        (sf.Facts(json.loads((data / "sec_xpo_facts.json").read_text())["raw"]), ""))
    monkeypatch.setattr(sf, "companies", lambda fetch=True: [("XPO", "XPO, Inc.", 1166003),
                                                              ("XPOF", "Xponential Fitness, Inc.", 1802156)])
    from engine import fred
    monkeypatch.setattr(mb, "sofr_history", lambda fetch=True: fred.Series(
        **json.loads((data / "sofr_history_sample.json").read_text())))
    from engine import sec_statements as secst
    real = secst.annual
    pages = {"ok": True}
    monkeypatch.setattr(secst, "annual", lambda cik, ends, fetch=True, cache=None:
                        real(cik, ends, fetch=False, cache=data / "sec_statements") if pages["ok"] else None)
    from engine import debt_stack, rate_outlook
    real_stack = debt_stack.read
    monkeypatch.setattr(debt_stack, "read", lambda cik, fetch=True, cache=None:
                        real_stack(cik, fetch=False, cache=data / "sec_statements"))
    from engine import filing_items
    real_items = filing_items.read
    monkeypatch.setattr(filing_items, "read", lambda cik, years, fetch=True, cache=None, any_hedge=False:
                        real_items(cik, years, fetch=False, cache=data / "sec_statements"))
    monkeypatch.setattr(rate_outlook, "load", lambda fetch=None, today=None: rate_outlook.from_json(
        json.loads((data / "rate_outlook_sample.json").read_text())))
    real_check = secst.ltm_check
    monkeypatch.setattr(secst, "ltm_check", lambda cik, fetch=True, cache=None:
                        real_check(cik, fetch=False, cache=data / "sec_statements"))
    from engine import deck_premake
    monkeypatch.setattr(deck_premake, "sic_of", lambda cik, fetch=True: "4213")
    return pages


def test_full_model_export_builds_the_template_for_any_company(tmp_path, monkeypatch):
    pages = _offline_xpo(tmp_path, monkeypatch)
    at = AppTest.from_file(APP, default_timeout=180)
    at.session_state["function"] = "Build and Improve the Model"
    at.run()
    assert not at.exception, at.exception
    tab = at.tabs[6]
    assert tab.label == "Full Model Export"
    tab.text_input(key="mx_query").set_value("XPO").run()
    assert at.selectbox(key="mx_pick").value[1] == "XPO, Inc."
    ask = next(x for x in at.selectbox if x.label == "Which XPO, Inc. bond are you analyzing?")
    assert ask.value is None and at.button(key="mx_build").disabled                # the app can't know: it asks first
    ask.set_value("another").run()
    next(x for x in at.number_input if x.label == "The year it matures").set_value(2031).run()
    at.button(key="mx_build").click().run()
    assert not at.exception, at.exception
    text = " ".join(str(m.value) for m in at.markdown) + " ".join(str(m.value) for m in at.success)
    assert "fiscal years 2021-2025" in text and "2026-09-30" in text
    assert "add up to the 10-K's net income in every year" in text and "net income 316mm vs. the 10-K" in text
    assert "Salaries, wages and employee benefits" in text and "Worth checking against the documents" in text
    assert not any("What to read first" in e.label for e in at.expander)
    assert "fitted to the company" not in text and "Numbers: SEC EDGAR" not in " ".join(str(c.value) for c in at.caption)
    assert any("Industry: **Transportation**" in str(c.value) and "TRUCKD11" in str(c.value) for c in at.caption)
    assert not [w for w in at.warning if "No share price" not in str(w.value)]     # the fitted model, not the template
    assert any("Revenue and Cost Builds in this model come from the company's income statement" in str(i.value) for i in at.info)
    assert any(e.label.startswith("Model checklist: ") for e in at.expander)
    missed = [t for t in at.session_state["mx_result"][1].checked if t.ok is False]
    assert not missed, missed
    built = at.session_state["mx_result"][2]                                # its numbers are in the file, and it is checked
    from engine import model_values
    assert not model_values.no_numbers(built)
    assert "Suggestions for XPO, Inc. (built by the app)" in " ".join(str(h.value) for h in at.subheader)
    assert any("LTM column:" in str(i.value) and "Q3" in str(i.value) for i in at.info)   # said before the build
    assert "Where this model needed the most judgment" in text
    offered = [b.proto.label for b in at.get("download_button")]
    assert "Download the model (.xlsx)" in offered
    assert "Download the revenue and cost builds (Excel)" in offered          # built from the model: no 10-K was read
    import io
    import openpyxl
    assert "CreditWizardSchedules" not in openpyxl.load_workbook(io.BytesIO(built)).defined_names      # the box is off to start
    assert not [w for w in at.warning if "since the model was made" in str(w.value)]
    assert not [i for i in at.info if "Your Revenue Build" in str(i.value)]        # the app's own builds are not called yours
    at.run()                                             # the model opens the build tabs: that is not a change either
    assert not [w for w in at.warning if "since the model was made" in str(w.value)]
    at.checkbox(key="mx_schedules").check().run()
    assert any("since the model was made" in str(w.value) for w in at.warning) and len(at.toast) == 1
    assert any("Press the button again to build it with Credit Wizard's" in str(c.value) for c in at.caption)
    at.button(key="mx_build").click().run()
    assert not at.exception, at.exception
    assert any("(in the Financial model input tab) drive this model" in str(i.value) for i in at.info)
    assert not [w for w in at.warning if "since the model was made" in str(w.value)]          # built again: up to date
    made = openpyxl.load_workbook(io.BytesIO(at.session_state["mx_result"][2]))
    assert "CreditWizardSchedules" in made.defined_names and "Schedules" not in made.sheetnames       # all in the one tab
    # the statement pages can't be read: the template layout instead, and the app says so
    pages["ok"] = False
    at.button(key="mx_build").click().run()
    assert not at.exception, at.exception
    assert any("couldn't be fitted" in str(w.value) for w in at.warning)
    text = " ".join(str(m.value) for m in at.markdown)
    assert "Revenue growth:" in text and at.get("download_button")


def test_the_bond_function_can_build_the_model_from_the_filings(tmp_path, monkeypatch):
    pytest.importorskip("formulas")
    _offline_xpo(tmp_path, monkeypatch)
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.run()
    assert not at.exception, at.exception
    at.session_state["mx_built_as"] = (1166003, "XPO", None, False, "XPO, Inc.")       # as the Full Model Export tab leaves it
    at.run()
    at.checkbox(key="bm_use").check().run()
    assert not at.exception, at.exception
    assert any("Using the model built for **XPO, Inc.**" in str(x.value) for x in at.success)
    text = " ".join(str(m.value) for m in at.markdown)
    assert "Base case (built by Credit Wizard)" in text or "XPO, Inc." in text
    assert not any("could not open" in str(e.value) for e in at.error)
    everything = " ".join(str(x.value) for kind in (at.markdown, at.error, at.warning, at.info, at.caption) for x in kind)
    for wrong in ("FCCR does not match", "EBITDA + add-backs", "does not roll forward"):
        assert wrong not in everything, wrong         # a model the app built reads as cleanly as the team's
    assert "past share repurchases are $0" not in everything      # XPO's $125mm of 2025 comes from its cash flow statement
    model = at.session_state["bond_built"][1]
    ws = __import__("openpyxl").load_workbook(__import__("io").BytesIO(model), data_only=True)["Financial model input"]
    paid = next(r for r in ws.iter_rows(min_col=3, max_col=8, values_only=True) if r[0] == "Share repurchases")
    assert any(isinstance(v, (int, float)) and v < 0 for v in paid[1:])
    assert at.checkbox(key="use_samples").disabled                      # the built model is used, not the samples
    assert "Base case (built by Credit Wizard)" in at.session_state["bond_built"][0]
    at.checkbox(key="bm_use").uncheck().run()
    assert not at.exception and "bond_built" not in at.session_state


def test_full_presentation_can_be_premade(monkeypatch):
    import io
    import json
    from pptx import Presentation
    from engine import deck_premake, fred, sec_facts as sf
    data = Path(__file__).parent / "data"
    facts = lambda: sf.Facts(json.loads((data / "sec_xpo_facts.json").read_text())["raw"])   # noqa: E731
    monkeypatch.setattr(sf, "companies", lambda fetch=True: [("XPO", "XPO, Inc.", 1166003),
                                                              ("PEER", "Peer Freight Inc.", 1802156)])
    monkeypatch.setattr(sf, "load", lambda cik, fetch=True, keep=None, **k: (facts(), ""))
    monkeypatch.setattr(deck_premake, "revenues", lambda year, fetch=True: {1802156: 7.0e9})
    monkeypatch.setattr(deck_premake, "sic_of", lambda cik, fetch=True: "4700")
    monkeypatch.setattr(deck_premake, "peer_candidates",
                        lambda cik, rev, rows, revs, most=8, sic="": [("PEER", "Peer Freight Inc.", 1802156)])
    obs = {f"{y}-{m:02d}-01": 100.0 + y for y in range(2014, 2026) for m in range(1, 13)}
    monkeypatch.setattr(fred, "load", lambda sids, **k: {"TRUCKD11": fred.Series("TRUCKD11", "", "", "Monthly", obs)})
    at = run_app()
    at.radio(key="slide_what").set_value("The full presentation")
    at.run()
    box = at.checkbox(key="slide_premake")
    assert not box.value                                                # off until ticked
    box.check().run()
    assert not at.exception, at.exception
    assert at.text_input(key="slide_peers_1166003").value == "PEER"     # suggested peers, editable
    made = " ".join(str(s.value) for s in at.success)
    assert "Income Statement" in made and "Peer Comparison" in made and "TRUCKD11" in made
    next(b for b in at.button if b.key == "make_slides").click()
    at.run()
    assert not at.exception, at.exception
    titles = [sh.text_frame.text for s in Presentation(io.BytesIO(at.session_state["slides_bytes"])).slides
              for sh in s.shapes if sh.has_text_frame and sh.name.startswith("Title")]
    assert "Peer Comparison" in titles and any(t.endswith("| Income Statement") for t in titles)
    todo = " ".join(w for _, w in at.session_state["slides_verify"])
    assert "Paste the model's balance sheet" not in todo


def test_projection_building_asks_about_every_line_and_its_answers_reach_the_builds(monkeypatch):
    from engine import fuel_price
    monkeypatch.setattr(fuel_price, "attach", lambda h, live=None: setattr(h, "fuel_price", None) or h)   # diesel moves every week
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    at.checkbox(key="gd_sample").check().run()
    assert not at.exception, at.exception
    pb = at.tabs[3]
    assert pb.label == "Projection Building" and [s.value for s in pb.subheader] == ["Projection Building"]
    html_ = " ".join(str(m.value) for m in pb.markdown)
    assert "questions for XPO" in html_ and "Downside" in html_
    assert "A sale or spin-off: European business" in html_            # a deal found in the 10-Q, p.32
    assert any("Let Credit Wizard decide everything left" in b.label for b in at.button)
    assert "10,346" in " ".join(str(m.value) for m in at.tabs[4].markdown)    # the app's own projections first
    at.session_state["pb_ans"] = {"xpo_inc": {"rev|base|North American LTL|Shipments per day": {
        "pick": "other", "text": "grows 2% a year", "values": {str(y): 0.02 for y in range(2026, 2031)},
        "why": "2026-2030: 2%."}}}
    at.run()
    assert not at.exception, at.exception
    rev = " ".join(str(m.value) for m in at.tabs[4].markdown)
    assert "of 2025 revenue</span>" in rev      # each segment's share, beside its name
    assert "10,372" in rev                      # total revenue 2030E from the answer
    assert any("Your answers" in str(m.value) for m in at.tabs[3].markdown)


def test_free_cash_flow_note_says_where_money_beyond_free_cash_flow_comes_from():
    at = run_app()
    notes = [str(m.value) for m in at.markdown if "of free cash flow;" in str(m.value)]
    base = next(n for n in notes if "3,959" in n)                    # base: 76% to shareholders + 30% to debt
    assert "more than the free cash flow, which comes from cash on hand or new borrowing" in base
    down = next(n for n in notes if "2,000" in n)                    # downside: 38% + 57%, within free cash flow
    assert "cash on hand" not in down


def _pb_session():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    at.checkbox(key="gd_sample").check().run()
    assert not at.exception, at.exception
    return at


def test_two_people_on_the_same_company_keep_their_own_projection_answers():
    one, two = _pb_session(), _pb_session()
    one.button(key="pb_all").click().run()                              # person one: Credit Wizard decides all
    assert not one.exception, one.exception
    assert one.session_state["pb_ans"]["xpo_inc"]
    two.run()
    assert not (two.session_state["pb_ans"].get("xpo_inc") or {})        # person two still has none


def test_answers_are_shared_only_when_saved_with_the_company():
    import os
    import streamlit as st
    from engine import saved_docs as S
    folder = Path(os.environ["CREDIT_SAVED_DIR"])
    model = Path(APP).parent / "XPO_CREDIT_Underwriting_Model Base.xlsx"
    S.LocalStore(folder).save("Answers Co", [("model", model.name, model.read_bytes())])
    st.cache_data.clear()

    def session():
        at = _pb_session()
        at.selectbox(key="saved_company").set_value("Answers Co").run()
        assert not at.exception, at.exception
        return at
    one = session()
    one.button(key="pb_all").click().run()
    assert not [n for n in S.LocalStore(folder).listing().get("Answers Co", {}).get(S.READINGS, [])
                if "answers" in n]                                       # nothing shared yet
    one.button(key="pb_share").click().run()                            # shared on purpose
    assert not one.exception, one.exception
    assert any("Saved with Answers Co" in str(c.value) for c in one.caption)
    two = session()                                                      # the next person starts from them
    assert (two.session_state["pb_ans"].get("xpo_inc@Answers Co") or {})


def test_the_questions_say_when_they_are_finished_and_guidance_shows_its_source():
    at = _pb_session()
    finished = lambda: [str(x.value) for x in at.success if "You are finished" in str(x.value)]              # noqa: E731
    table = next(str(m.value) for m in at.markdown if "Management says</th>" in str(m.value))
    rows = table.split("<tr>")[2:]
    assert rows and all("class='tt'>From " in r.split("<td")[-1] and "p." in r.split("<td")[-1] for r in rows)   # on every number
    assert not finished()
    at.button(key="pb_open").click().run()
    n = 0
    while not at.button(key="pb_next").disabled:
        at.button(key="pb_next").click().run()
        at.button(key="pb_open").click().run()
        n += 1
        assert n < 60
    assert any("This is the last part." in str(x.value) and "still to answer" in str(x.value) for x in at.info)
    at.button(key="pb_all").click().run()
    assert not at.exception, at.exception
    assert len(finished()) == 1 and at.button(key="pb_open").label == "Change an answer"
    at.button(key="pb_open").click().run()
    assert any("Press Save and close" in x for x in finished())


def test_credit_wizard_can_decide_the_rest_of_one_part():
    at = _pb_session()
    at.button(key="pb_open").click().run()
    at.button(key="pb_rest").click().run()
    assert not at.exception, at.exception
    ans = at.session_state["pb_ans"]["xpo_inc"]
    picked = [q for q, a in ans.items() if a["pick"] == "decide"]
    assert picked and len(picked) < len(at.session_state["pb_dialog_qs"])           # this part only
    at.button(key="pb_open").click().run()
    assert not at.exception and all(at.session_state[f"pbr_{q}"] == "decide" for q in picked)


def test_other_without_a_view_is_not_finished():
    from types import SimpleNamespace as N
    from engine import questionnaire as Q
    qs = [N(id="a", kind="growth"), N(id="b", kind=Q.CHOICE), N(id="c", kind="growth")]
    ans = {"a": {"pick": Q.OTHER}, "b": {"pick": Q.OTHER, "why": "kept"}, "c": {"pick": Q.DECIDE}}
    assert [q.id for q in Q.unfinished(qs, ans)] == ["a"]
    ans["a"]["values"] = {"2027": 0.04}
    assert Q.unfinished(qs, ans) == []


def test_the_export_takes_the_segments_when_only_the_company_gives_its_costs(monkeypatch, fresh_cache):
    """Revenue by segment, costs for the whole company only: the Full Model Export still gets every segment's revenue, and the costs."""
    from engine import segments
    real = segments.check_reading

    def no_segment_costs(answer, doc):
        r = real(answer, doc)
        r.items = [i for i in r.items if i.kind in segments.STATEMENT_KINDS or i.kind.startswith("revenue") or i.kind == "measure"]
        return r
    monkeypatch.setattr(segments, "check_reading", no_segment_costs)
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    assert not at.exception, at.exception
    a, c = at.session_state["export_rev_build"], at.session_state["export_cost_build"]
    assert len(a.segments) == 2 and len(c.segments) == 1
    assert all(c.segments[0].revenue[y] == pytest.approx(a.total[y]) for y in a.projected)
    assert all(v is not None for v in c.total("Adjusted EBITDA").values())
