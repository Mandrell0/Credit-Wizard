"""Hover definitions on the covenant tab, on screen: the names in its tables and its category headings."""

import html
import re

from engine import covenant_help as H
from engine.categories import CATEGORIES
from tests.test_app import run_app, tables

WHAT = {name: what for _, name, _, _, what in CATEGORIES}


def _name_tip(table_html: str, label: str) -> str:
    """The hover text on a row's name ('' if none)."""
    for tr in re.findall(r"<tr class='[^']*'>(.*?)</tr>", table_html):
        first = re.findall(r"<td[^>]*>(.*?)</td>", tr)[0]
        if re.sub(r"<span class='tt'>.*?</span>|<[^>]+>", "", first).strip().startswith(label):
            m = re.match(r"\s*(?:<a [^>]*>)?\s*<span class='tip g'>.*?<span class='tt'>(.*?)</span>", first) or \
                re.match(r"\s*<span class='tip g'>.*?<span class='tt'>(.*?)</span>", first)
            return html.unescape(m.group(1)) if m else ""
    raise AssertionError(f"row '{label}' not found")


def test_covenant_names_show_their_definition_on_hover():
    at = run_app()
    assert not at.exception, at.exception
    debt = next(t for t in tables(at) if ">Fixed charge coverage ratio (ratio debt test)" in t
                and "Page and quote" in t)
    assert _name_tip(debt, "Fixed charge coverage ratio") == H.DEFINITIONS["ratio_debt_fccr"]
    assert _name_tip(debt, "General debt basket") == H.DEFINITIONS["general_debt"]
    call = next(t for t in tables(at) if ">Make-whole price" in t and "Page and quote" in t)
    assert _name_tip(call, "Make-whole price").startswith("Make-whole price: the price to repay")
    bank = next(t for t in tables(at) if ">Secured net leverage ratio" in t and "Page and quote" in t)
    assert _name_tip(bank, "Equity cure right") == H.DEFINITIONS["equity_cure"]
    # every covenant row on the tab has one
    for t in tables(at):
        if "Page and quote" in t and "<th>Term</th>" in t:
            for tr in re.findall(r"<tr class='[^']*'>(.*?)</tr>", t):
                assert "<span class='tip g'>" in re.findall(r"<td[^>]*>(.*?)</td>", tr)[0], tr[:120]


def test_category_names_show_what_they_are_on_hover():
    at = run_app()
    score = next(t for t in tables(at) if "<th>The bond (indenture)</th>" in t)
    assert "<span class='tip g'><a href='#cat-debt'" in score
    assert ">Debt</a><span class='tt'>" in score
    heads = {s.value: s for s in at.tabs[1].subheader}
    assert heads["Debt"].help == WHAT["Debt"]
    assert heads["Maintenance tests"].help == WHAT["Maintenance tests"]
