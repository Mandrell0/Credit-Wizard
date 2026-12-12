"""The two slide formats (Milestone 11 step 1): the format files are used as they are, so writing a slide's own
content back must give the identical file, copies must carry their charts and pictures, and Format 1 is spread to
the full slide width."""

import io
import re

import pytest
from lxml import etree
from pptx import Presentation

from engine import deck_catalog as C
from engine import deck_formats as F


def _norm(el) -> str:
    x = re.sub(r' (dirty|err|smtClean)="[^"]*"', "", etree.tostring(el, encoding="unicode"))
    return re.sub(r' xmlns(:\w+)?="[^"]*"', "", x)


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_the_catalog_describes_every_slide_of_the_format(fmt):
    prs = F.load(fmt)
    cat = C.CATALOG[fmt]
    assert [s.no for s in cat] == list(range(1, len(prs.slides) + 1))
    assert len({s.key for s in cat}) == len(cat)
    roles = F.roles(fmt, prs)
    for s in cat:
        titles = [F.text_of(F.shape_by_id(prs.slides[s.no - 1], i)) for i, _, r in roles[s.no] if r == F.TITLE]
        if s.fill in (C.TITLE, C.DIVIDER):
            assert titles == []
        else:
            assert len(titles) == 1, (s.no, titles)
            assert " ".join(titles[0].split()).startswith(" ".join(s.title.split())), (s.no, titles[0])


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_writing_each_slide_s_own_text_and_tables_back_gives_the_same_file(fmt):
    prs = F.load(fmt)
    roles = F.roles(fmt, prs)
    n_text = n_table = 0
    for n, slide in enumerate(prs.slides, 1):
        for sid, name, r in roles[n]:
            sh = F.shape_by_id(slide, sid)
            if r in (F.TEXT, F.TITLE):
                before = _norm(sh.text_frame._txBody)
                F.write_text(sh, F.read_text(sh))
                assert _norm(sh.text_frame._txBody) == before, (n, name)
                n_text += 1
            elif r == F.TABLE:
                before = _norm(sh.table._tbl)
                F.write_table(sh, F.read_table_rich(sh))
                assert _norm(sh.table._tbl) == before, (n, name)
                n_table += 1
    assert (n_text, n_table) == ((272, 16) if fmt == "1" else (409, 20))


def test_new_text_takes_the_shape_s_own_look():
    prs = F.load("1")
    slide = prs.slides[2]                                             # Investment Thesis
    sh = next(s for s in slide.shapes if F.text_of(s).startswith("Stronger credit"))
    styles = F.text_styles(sh)
    old = F.read_text(sh)
    F.write_text(sh, F.paras_from_text("**Lower leverage:** net debt fell to 2.0x\n**Cash flow:** $500M a year"),
                 styles)
    new = F.read_text(sh)
    assert [[(r.text, r.bold) for r in p.runs] for p in new] == [
        [("Lower leverage:", True), (" net debt fell to 2.0x", False)],
        [("Cash flow:", True), (" $500M a year", False)]]
    ps = sh.text_frame._txBody.findall(F.A + "p")
    first_old = styles[old[0].style].p
    assert _norm(ps[0].find(F.A + "pPr")) == _norm(first_old.find(F.A + "pPr"))
    font = lambda r: (r.find(F.A + "rPr").get("sz"), r.find(F.A + "rPr").find(F.A + "latin").get("typeface"))
    assert font(ps[0].findall(F.A + "r")[0]) == font(first_old.findall(F.A + "r")[0])


def test_tables_grow_and_shrink_in_their_own_style():
    prs = F.load("1")
    sh = next(s for s in prs.slides[11].shapes if getattr(s, "has_table", False) and s.has_table)   # Capital Structure
    width = sum(int(c.get("w")) for c in sh.table._tbl.find(F.A + "tblGrid"))
    header = F.read_table(sh)[0]
    rows = [header] + [[f"Loan {k}", "100", "S + 200", "2030", ""] for k in range(20)]
    F.write_table(sh, rows)
    assert F.read_table(sh) == rows
    F.write_table(sh, [header + ["Extra"], ["a", "b", "c", "d", "e", "f"]])
    assert F.read_table(sh) == [header + ["Extra"], ["a", "b", "c", "d", "e", "f"]]
    assert abs(sum(int(c.get("w")) for c in sh.table._tbl.find(F.A + "tblGrid")) - width) < 10
    F.write_table(sh, [["**Bold**\nsecond line", "x"]])
    cell = F.read_table_rich(sh)[0][0]
    assert [[(r.text, r.bold) for r in p.runs] for p in cell] == [[("Bold", True)], [("second line", False)]]


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_copied_slides_keep_their_pictures_and_charts_of_their_own(fmt):
    prs = F.load(fmt)
    n = len(prs.slides)
    texts = [[F.text_of(sh) for sh in s.shapes] for s in prs.slides]
    F.keep_slides(prs, [i for k in range(n) for i in (k, k)])           # each slide, then a copy of it
    has_chart = lambda s: [sh for sh in s.shapes if getattr(sh, "has_chart", False) and sh.has_chart]
    copies = [k for k in range(1, 2 * n, 2) if has_chart(prs.slides[k])]
    for k in copies:
        for sh in has_chart(prs.slides[k]):
            d = F.read_chart(sh)
            F.write_chart(sh, d["categories"], {nm: [9.0] * len(v) for nm, v in d["series"].items()})
    buf = io.BytesIO()
    prs.save(buf)
    again = Presentation(io.BytesIO(buf.getvalue()))
    assert len(again.slides) == 2 * n
    assert all([F.text_of(sh) for sh in again.slides[2 * k + j].shapes] == texts[k] for k in range(n) for j in (0, 1))
    for k in copies:
        values = lambda s: [v for sh in has_chart(s) for vs in F.read_chart(sh)["series"].values() for v in vs]
        assert set(values(again.slides[k])) == {9.0}
        assert set(values(again.slides[k - 1])) != {9.0}               # the original keeps its numbers
    assert all(sh.image.blob for s in again.slides for sh in s.shapes if sh.shape_type == 13)


def test_slides_can_be_dropped_and_put_in_any_order():
    prs = F.load("2")
    F.keep_slides(prs, [3, 0, 5])
    buf = io.BytesIO()
    prs.save(buf)
    again = Presentation(io.BytesIO(buf.getvalue()))
    titles = [[F.text_of(sh) for sh in s.shapes if F.role(sh) == F.TITLE] for s in again.slides]
    assert titles == [["Business History"], [], ["Combined Operating Footprint"]]


def test_format_1_uses_the_full_slide_width_and_format_2_is_left_as_it_is():
    assert F.FORMATS["1"].widen and not F.FORMATS["2"].widen
    prs = F.load("1")
    F.widen(prs)
    for n, s in enumerate(prs.slides, 1):
        if n == 1:
            continue                                                   # the title slide has its own layout
        roles = {i: r for i, _, r in F.slide_roles(s)}
        for sh in s.shapes:
            x, y, w, h = F.inches(sh)
            if F.is_rule(sh):
                assert abs(x - 0.45) < 0.02 and abs(x + w - 12.88) < 0.02, (n, sh.name)
            if roles[sh.shape_id] == F.TITLE:
                assert abs(x - 0.45) < 0.02, (n, sh.name)
            if roles[sh.shape_id] in (F.TEXT, F.TABLE, F.CHART) and not F.designed_full_width(s):
                assert x >= 0.44 and x + w <= 12.89, (n, sh.name, x, x + w)
            if roles[sh.shape_id] == F.TABLE:
                cols = sum(int(c.get("w")) for c in sh.table._tbl.find(F.A + "tblGrid"))
                assert abs(cols - sh.width) < 100, (n, sh.name)
    logo = next(sh for sh in prs.slides[1].shapes if sh.name == "CREDIT logo")
    assert abs(F.inches(logo)[0] + F.inches(logo)[2] - 12.88) < 0.02 and abs(F.inches(logo)[2] - 0.736) < 0.01
