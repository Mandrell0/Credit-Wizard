"""Milestone 15: the team's feedback on the XPO deck (nothing blank, charts, the standard order, interpreted
takeaways, the two-half segment analysis)."""
import io
import json
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

from engine import deck_full, deck_standard, deck_writer, interpret
from engine import slides as old

ROOT = Path(__file__).resolve().parent.parent


def _secs():
    d = json.loads((ROOT / "fixtures" / "xpo_export.json").read_text(encoding="utf-8"))
    return old.sections(d["tables"], d["notes"], d.get("charts", {}))


# ------------------------------------------------------------------------------------------------ nothing blank

def test_one_bad_figure_drops_its_sentence_not_the_box():
    def judge(x):
        return "9 not in its quotes or the Credit Wizard results" if "9%" in x else ""
    kept, dropped = deck_writer._trimmed("Top five under 11% of revenue. The top ten average 9% each. About 55,000 "
                                         "customers.", "9 not in its quotes", judge)
    assert kept == "Top five under 11% of revenue. About 55,000 customers."
    assert dropped == ["The top ten average 9% each."]
    assert deck_writer._trimmed("Only 9% here.", "9 not in its quotes", judge) == ("", [])


def test_a_caption_with_no_figure_needs_no_quote():
    allowed = (set(), set())
    assert deck_writer._judge("XPO LTL yield ex-fuel, change on the year (bars) vs tonnage per day (line)", None, {},
                              allowed, short_ok=False) == ""
    assert deck_writer._judge("[Largest holders and % owned: Bloomberg HDS]", None, {}, allowed, short_ok=False) == ""
    assert deck_writer._judge("Yield rose 6.0% in 2025.", None, {}, allowed, short_ok=False)   # a figure: checked


def test_an_unwritten_box_says_what_goes_in_it():
    got = deck_full._what_to_write("Ownership: Jacobs' firm holds 12% and insiders bought in 2025")
    assert got.startswith("[to write: Ownership: ...") and "Jacobs" not in got and got != deck_full.PLACEHOLDER
    named = deck_full._what_to_write("XPO's LTL network: 300 terminals and 12% share", "1")
    assert "XPO" not in named and "300" not in named and named.startswith("[to write: about")


def test_the_ai_is_told_to_interpret_and_to_chart_to_maturity():
    text = deck_writer.INSTRUCTIONS
    assert "INTERPRET, never describe" in text and "run to the bond's maturity year" in text
    assert "Every box you are given gets written" in text and "Leave out the box that holds the" not in text


# ------------------------------------------------------------------------------------------------ charts

def test_charts_have_an_off_white_line_a_legend_below_and_a_y_axis():
    from pptx.enum.chart import XL_LEGEND_POSITION
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    data = {"categories": ["2022", "2023", "2024", "2025", "2026P", "2031P"],
            "series": {"LTL adjusted EBITDA ($mm)": [1002, 1080, 1170, 1272, 1386, 1830],
                       "LTL margin (%)": [21.4, 22.0, 22.9, 23.6, 26.1, 27.0]}}
    ch = deck_full.new_chart("1", s, (0.5, 0.5, 6.0, 3.4), data).chart
    assert ch.legend.position == XL_LEGEND_POSITION.BOTTOM
    line = ch.plots[1].series[0]
    assert str(line.format.line.color.rgb) == deck_full.LINE_ON_BARS
    assert str(line.marker.format.line.color.rgb) == deck_full.INK          # a dark rim: seen on white
    assert ch.value_axis.visible


# ------------------------------------------------------------------------------------------------ the order

def test_the_standard_order_moves_the_slides_and_drops_mispricing_without_a_fair_value():
    secs = _secs()
    secs = deck_standard.sections(secs, {"issuer": "XPO, Inc."}) + secs
    if not any(s.key == deck_standard.MATURITIES for s in secs):      # it needs the app's SEC debt table
        t = {"sheet": "Standard", "title": "x", "first": "", "columns": ["2026"],
             "rows": [{"label": "Due", "formula": "", "cls": "", "cells": [{"text": "1", "color": "", "under": False}]}]}
        secs.append(old.Section(deck_standard.MATURITIES, "Debt Maturities and Liquidity",
                                "Debt Maturities and Liquidity", "", [t]))
    keys = deck_standard.STANDARD_KEYS
    reqs = [old.SlideRequest(s, old.FULL, True) for s in secs if s.key in keys]
    b = deck_full.build("1", reqs, {}, "XPO, Inc.", "Notes", "Dec 2026", {"issuer": "XPO, Inc."}, standard=True)
    t = b.titles
    i = t.index("Capital Structure")
    assert t[i + 1:i + 3] == ["Debt Maturities and Liquidity", "Debt Capacity and Recovery"]
    j = t.index("Output Downside")
    assert t[j + 1:j + 4] == ["Free Cash Flow: Base and Downside", "Covenants: key findings",
                              "Covenant tests and headroom"]
    assert "Mispricing and Fair Spread" not in t and "Altman Z-Score and Loan to Value" not in t
    assert "Expected Loss + Altman Z" in t
    plain = deck_full.build("1", reqs, {}, "XPO, Inc.", "Notes", "Dec 2026", {"issuer": "XPO, Inc."}).titles
    assert "Mispricing and Fair Spread" in plain                     # without the tick nothing moves


# ------------------------------------------------------------------------------------------------ interpreting

def test_covenant_takeaways_say_what_it_means_for_the_credit():
    secs = interpret.apply(_secs())
    find = next(s for s in secs if s.title.startswith("Covenants: key findings")).commentary
    text = " ".join(find)
    assert "Biggest covenant risk, priming" in text and "recovery falls from" in text
    assert "Net for the credit" in find[-1]
    assert not any("is looser than typical." in b for b in find)          # no more describing
    tests = " ".join(next(s for s in secs if s.title.startswith("Covenant tests")).commentary)
    assert "interest is safe even in a recession" in tests and "headroom" in tests
    assert "1.20x above CREDIT's 1.25x hurdle" in tests


def test_the_combined_slides_interpret():
    secs = _secs()
    got = {s.title: " ".join(s.commentary) for s in deck_standard.sections(secs, {})}
    assert "Good for us: free cash flow stays positive" in got["Free Cash Flow: Base and Downside"]
    assert "More room is worse for us" in got["Debt Capacity and Recovery"]
    assert "the call rests on default being unlikely" in got["Debt Capacity and Recovery"]


def test_peers_say_where_the_company_is_better_and_worse_with_the_credit_format_box():
    def row(l, cells):
        return {"label": l, "formula": "", "cls": "", "cells": [{"text": c, "color": "", "under": False}
                                                                for c in cells]}
    t = {"sheet": "Pre-made", "title": "Peer Comparison", "first": "",
         "columns": ["Revenue ($mm)", "EBITDA ($mm)", "EBITDA margin", "Debt / EBITDA", "Net debt / EBITDA",
                     "EBITDA / interest", "Fiscal year"],
         "rows": [row("XPO, Inc. (XPO)", ["$8,157", "$1,175", "14.4%", "2.8x", "2.5x", "5.6x", "2025"]),
                  row("A (A)", ["$5,800", "$1,900", "32.8%", "0.1x", "0.0x", "99.0x", "2025"]),
                  row("B (B)", ["$3,200", "$700", "21.9%", "1.1x", "1.0x", "20.0x", "2025"]),
                  row("C (C)", ["$4,200", "$420", "10.0%", "1.4x", "1.2x", "12.0x", "2025"])]}
    sec = old.Section("Pre-made | Peer Comparison", "Peer Comparison", "Peer Comparison", "", [t])
    s = interpret.apply([sec])[0]
    text = " ".join(s.commentary)
    assert "Where XPO, Inc. is better:** size $8,157mm revenue" in text
    assert "Where XPO, Inc. is worse:** margin 14.4%" in text and "For the credit" in text
    box = s.tables[-1]
    assert old._is_cards(box) and box["rows"][0]["cells"][0]["text"] == "Please use the CREDIT format"


def test_bold_marks_become_real_bold_on_the_slides():
    from engine import deck_cw
    runs = deck_cw._lead_runs("**Good for us:** interest is safe.")
    assert [(r.text, r.bold) for r in runs] == [("Good for us:", True), (" interest is safe.", False)]


def test_the_segment_analysis_puts_one_segment_each_side_with_how_and_where_it_goes():
    from engine import deck_cw
    from engine import segment_build as sb
    years_a, years_p = [2024, 2025], [2026, 2027, 2028, 2029, 2030, 2031]

    def seg(name, rev0, g):
        i = sb.Input(f"{name}.g", name, "Shipments", "", sb.GROWTH, {2025: 0.01}, {y: g for y in years_p},
                     "the 10-K's own trend", reasons={y: "the 10-K's own trend" for y in years_p})
        rev = {2024: rev0, 2025: rev0 * 1.02}
        for y in years_p:
            rev[y] = rev[y - 1] * (1 + g)
        return sb.Segment(name, "growth", f"{name} grows at its own rate.", [i],
                          rows=[sb.Row(f"{name} revenue", "", rev, "total")], revenue=rev)
    a = sb.Analysis("$mm", years_a, years_p, [seg("Europe", 3000, -0.02), seg("LTL", 5000, 0.04)])
    s = deck_cw.segment_analysis(a)
    left, right = s.tables
    assert (left["half"], left["first"], right["half"], right["first"]) == ("left", "LTL", "right", "Europe")
    assert left["columns"] == ["2025", "2026E", "2027E", "2028E", "2029E", "2030E"]       # through 2030
    assert left["notes"][0].startswith("**How it is built:** LTL grows")
    assert "we expect it to grow through 2030" in left["notes"][1]
    assert "we expect it to fall through 2030" in right["notes"][1]
    kept = old._slide_table(left)
    assert kept["half"] == "left" and kept["notes"] == left["notes"]
