"""A company like SS&C: one segment, one statement of comprehensive income, short filings with every number in a paragraph of its own."""
import json

from engine import documents as D
from engine import ebitda_adjust as A
from engine import ltm as L
from engine import sec_statements as Q
from engine import segments as S
from engine import statements as T
from engine import whole_company as W

BREAK = "<hr style='page-break-after:always'/>"


def table(*rows):
    return "<table>" + "\n".join("<tr>" + "\n".join(f"<td><p>{c}</p></td>" for c in r) + "</tr>" for r in rows) + "</table>"


def filing(rows, title="CONSOLIDATED STATEMENTS OF COMPREHENSIVE INCOME", kind="10k", date="2025-12-31", span="Year Ended December 31,"):
    filler = [f"<p>Company, Inc.</p>{table((span, ''), (f'Item {n}', f'1,{n}00.5', f'2,{n}31.4'))}" for n in range(1, 6)]
    page = f"<p>Company, Inc.</p><p>{title}</p><p>(in millions)</p>" + table((span, ""), *rows)
    return D.read_html(("<body>" + BREAK.join(filler + [page]) + "</body>").encode(), f"Co {kind}", kind, date)


YEARS = [("", 2025, 2024, 2023), ("Revenues:",), ("Software services", "$", "5,211.1", "$", "4,840.3", "$", "4,488.3"),
         ("License and related", "1,061.1", "1,041.7", "1,014.5"), ("Total revenues", "6,272.2", "5,882.0", "5,502.8"),
         ("Cost of services", "2,839.3", "2,618.8", "2,472.0"), ("Selling and marketing", "625.0", "584.2", "550.9"),
         ("Operating income", "2,807.9", "2,679.0", "2,479.9"), ("Provision for income taxes", "176.1", "132.0", "249.1"),
         ("Net income", "2,631.8", "2,547.0", "2,230.8"), ("Other comprehensive loss", "(8.6", ")", "(1.2", ")", "0.2")]
MONTHS = [("", 2026, 2025), ("Cloud services", "4,264.1", "3,847.0"), ("License and related", "768.7", "771.7"),
          ("Total revenues", "5,032.8", "4,618.7"), ("Cost of services", "2,284.0", "2,075.4"), ("Selling and marketing", "466.9", "449.4"),
          ("Operating income", "2,281.9", "2,093.9"), ("Provision for income taxes", "214.3", "150.0"), ("Net income", "2,067.6", "1,943.9")]
ROLES = {"Software services": "revenue", "Cloud services": "revenue", "License and related": "revenue", "Cost of services": "operating_cost",
         "Selling and marketing": "operating_cost", "Provision for income taxes": "tax"}


def reading(doc, rows, years):
    items = []
    for r in rows[1:]:
        v = [float(x.replace(",", "")) for x in r[1:] if x.replace(",", "").replace(".", "").isdigit()]
        if len(v) == len(years):
            quote = next(x for x in doc.pages[5].text.split("\n") if x.startswith(r[0]))
            items.append({"segment": "Total", "item": r[0], "kind": "income_statement", "role": ROLES.get(r[0], "subtotal"),
                          "unit": "$ millions", "values": dict(zip(map(str, years), v)), "sources": [{"page": 6, "quote": quote}]})
    return S.check_reading({"company": "Co", "units": "millions of US dollars", "years": years, "items": items}, doc)


def test_the_tables_numbers_are_not_taken_for_footers():
    d = filing(YEARS)
    assert "Software services $5,211.1 $4,840.3 $4,488.3" in d.pages[5].text and "Other comprehensive loss (8.6) (1.2) 0.2" in d.pages[5].text
    assert all("Year Ended December 31," in p.text for p in d.pages)                       # nor the words over the columns
    assert d.removed_lines == ["Company, Inc."]


def test_page_numbers_still_go():
    text, gone = D.clean_pages([f"Indenture\n- {n} -\n1,{n}00.5\nPage {n} of 9\nwords {n}{n} here" for n in range(3, 9)])
    assert gone == ["- # -", "Indenture", "Page # of #", "words # here"] and "1,300.5" in text[0]


def test_a_copy_saved_before_gets_its_numbers_back():
    d = filing(YEARS)
    d.removed_lines.append("#,#.#")
    d.pages[5].text = "stripped"
    assert "5,211.1" in D.from_json(D.to_json(d)).pages[5].text


def test_a_long_cell_keeps_its_paragraphs():
    long_ = "word " * 60
    assert D._html_text(f"<table><tr><td><p>One.</p><p>{long_}</p></td></tr></table>").startswith("One.\nword")


def test_the_one_statement_goes_to_the_ai():
    assert S.relevant_pages(filing(YEARS))[6] == "income statement or balance sheet"
    other = filing([("", 2025, 2024, 2023), ("Net income", "1,111.1", "2,222.2", "3,333.3"), *[(f"Line {n}", "1,111.1", "2,222.2") for n in range(9)]])
    assert 6 not in S.relevant_pages(other)                                                # comprehensive income alone


def test_the_last_twelve_months_of_a_company_read_as_a_whole():
    k, q = filing(YEARS), filing(MONTHS, kind="10q", date="2026-09-30", span="Nine Months Ended September 30,")
    h = W.history(T.collect([reading(k, YEARS, [2025, 2024, 2023])]), "Co", {2023: 670.4, 2024: 680.1, 2025: 703.8})
    r = reading(q, MONTHS, [2026, 2025])
    got = L.columns(h, r, q.date, 9, depreciation={2026: 544.7, 2025: 521.1})
    v = got.values
    assert round(v[("All", "Total revenue")], 1) == 6686.3 and not got.cost_notes
    assert round(v[("Whole company", "Software services")], 1) == 5628.2                   # "Cloud services" since
    assert round(v[("All", "Adjusted EBITDA")], 1) == round(6686.3 - (2839.3 + 2284.0 - 2075.4) - (625 + 466.9 - 449.4) + 703.8 + 544.7 - 521.1, 1)
    alone = L.columns(h, r, q.date, 9)
    assert ("All", "Adjusted EBITDA") not in alone.values and alone.cost_notes                                          # no D&A for the months: no EBITDA made up
    h.units = "thousands of US dollars"                                                   # SEC's own statements
    for x in h.lines:
        x.values = {y: n * 1000 for y, n in x.values.items()}
    got = L.columns(h, r, q.date, 9, depreciation={2026: 544700, 2025: 521100})
    assert round(got.values[("All", "Total revenue")]) == 6686300


# ------------------------------------------------------------------------------------------ adjusted EBITDA

YEAR_END = """Reconciliation of Net Income to EBITDA and Adjusted Consolidated EBITDA
Net income $798.7 $761.7
Interest expense, net 426.3 451.9
Provision for income taxes 176.1 132.0
Depreciation and amortization 703.8 680.1
EBITDA 2,104.9 2,025.7
Stock-based compensation 403.1 278.8
Acquired EBITDA 42.5 19.4
Consolidated EBITDA $2,550.5 $2,323.9
Acquired EBITDA (42.5) (19.4)
Adjusted Consolidated EBITDA $2,508.0 $2,304.5
Adjusted Consolidated EBITDA attributable to noncontrolling interest (43.2) (44.1)
"""
LATEST = """Reconciliation of Net Income to EBITDA and Adjusted Consolidated EBITDA
Net income $659.7 $604.7 $853.7
Interest expense, net 319.6 314.9 430.9
Provision for income taxes 214.3 150.0 240.4
Depreciation and amortization 544.7 521.1 727.3
Stock-based compensation 185.8 172.9 416.0
Acquired EBITDA — — 2.8
Consolidated EBITDA $1,924.1 $1,763.6 $2,671.1
Acquired EBITDA — — (2.8)
Adjusted Consolidated EBITDA $1,924.1 $1,763.6 $2,668.3
"""
KIND = {"Net income": "net_income", "Interest": "interest", "Provision": "tax", "Depreciation": "d_and_a", "EBITDA": "ebitda",
        "Consolidated EBITDA": "adjusted_ebitda", "Adjusted Consolidated EBITDA $": "adjusted_ebitda"}


def releases():
    a, b = D.from_text(YEAR_END, "Co earnings release 2026-02-05", "earnings"), D.from_text(LATEST, "Co earnings release 2026-10-22", "earnings")
    a.date, b.date = "2026-02-05", "2026-10-22"
    return a, b


def answer(*parts):
    items = {}
    for d, cols in parts:
        seen = {}
        for row in d.pages[0].text.split("\n")[1:]:
            name = row.split(" $")[0].rstrip("0123456789.,()— ")
            n = seen[name] = seen.get(name, 0) + 1
            vals = [0.0 if x == "—" else -S._value(x.strip("()")) if x.startswith("(") else S._value(x) for x in row[len(name):].replace("$", "").split()]
            kind = next((k for w, k in KIND.items() if row.startswith(w)), "adjustment")
            it = items.setdefault((name, n), {"item": name, "kind": kind, "values": {}, "sources": []})
            it["values"].update(zip(cols, vals))
            it["sources"].append({"document": d.name, "page": 1, "quote": row})
    return {"company": "Co", "units": "millions", "items": list(items.values()), "periods": {
        "2025": "2025-12-31", "2024": "2024-12-31", "ytd": "2026-09-30", "ytd_prior": "2025-09-30", "ltm": "2026-09-30"}}


def test_the_fourth_quarters_release_gives_the_fiscal_years():
    a, b = releases()
    assert A.candidates([], [b], a) == [a, b] and A.candidates([], [a], a) == [a]
    adj = A.read(json.loads(json.dumps(answer((a, ["2025", "2024"]), (b, ["ytd", "ytd_prior", "ltm"])))), [a, b])
    assert adj.years == ["2025", "2024"] and not adj.odd and A.problem(adj) == ""
    assert adj.of("adjusted_ebitda")[0].name == "Adjusted Consolidated EBITDA"            # not the subtotal before it
    assert not any("noncontrolling" in x.name for x in adj.of("adjustment"))
    assert adj.printed() and adj.ltm_ok() and round(adj.ltm(adj.total())) == 2668300


def test_the_last_twelve_months_are_worked_out_when_not_printed():
    a, b = releases()
    reply = answer((a, ["2025", "2024"]), (b, ["ytd", "ytd_prior", "ltm"]))
    for it in reply["items"]:
        it["values"].pop("ltm", None)
    adj = A.read(reply, [a, b])
    assert not adj.printed() and adj.ltm_ok() and round(adj.ltm(adj.total())) == round(2508000 + 1924100 - 1763600)


# ------------------------------------------------------------------------------------------ SEC's data

def test_a_sign_two_filings_disagree_on():
    line = lambda n, item, role, v: T.Line(T.IS, item, role, {2021: v}, order=n)                               # noqa: E731
    lines = [line(1, "Operating income", "operating_cost", 1242.3e3), line(2, "Other income (expense), net", "other_income", 18.2e3),
             line(3, "Net income", "subtotal", 1224.1e3)]
    signs = {"Operating income": 1, "Other income (expense), net": 1}
    Q._wrong_signs(lines, signs, lambda ln, y: False)
    assert lines[1].values[2021] == 18.2e3                                                 # no other filing says so: left alone
    Q._wrong_signs(lines, signs, lambda ln, y: True)
    assert lines[1].values[2021] == -18.2e3
    Q._wrong_signs(lines, signs, lambda ln, y: True)                                       # it adds up now
    assert lines[1].values[2021] == -18.2e3
