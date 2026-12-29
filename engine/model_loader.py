"""Reads a CREDIT team model (.xlsx) by row LABEL, never by cell address.

Row positions move between model versions (EBITDA was row 32 in the old XPO
file and is row 35 now), so every number is found by searching for its label
text. If a required label is missing, loading stops with a clear message.

Units are $ thousands, as in the team models. Signs are normalised so that
interest, capex, buybacks and dividends are POSITIVE numbers here.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import openpyxl

FMI = "Financial model input"
ROW_NAME = "cw_row_"                                 # hidden names in the models the app builds: _named_rows
ADJ = "Adjusted EBITDA"
OUT = "Output"

# Every line item the engine reads, found by its row LABEL. Team models name rows a little differently,
# so each item has, in order:
#   names     the usual names, matched as in the original team model ("exact" = whole label, "prefix" = start)
#   aliases   other names seen in other team models, matched after tidying (case, punctuation, "(enter as -)",
#             short forms such as "Adj." and "Mang.")
#   keywords  if no name matches: a row whose tidied label has ALL the words of one keyword group (and none of
#             the excluded words), inside the right part of the tab (income statement, balance sheet, ...)
# need: "core"  -> the results cannot run without it (loading stops with a clear message)
#       "main"  -> results that use it show n.a. and say which row is missing
#       "extra" -> only some extra results use it
# sign: -1 flips "enter as -" lines to positive. Rows found by alias or keyword for outflows (interest, capex,
#       buybacks, dividends) are made positive whatever their sign in the model.
IS, BS, CF = "income statement", "balance sheet", "cash flow"


@dataclass(frozen=True)
class Item:
    sheet: str
    title: str                       # its name in messages
    names: tuple                     # ((name, "exact" | "prefix"), ...)
    need: str = "extra"
    aliases: tuple = ()
    keywords: tuple = ()             # (("adjusted", "ebitda"), ...)
    exclude: tuple = ()
    section: str = ""                # part of the tab the row must be in ("" = anywhere)
    occurrence: str = "first"
    sign: int = 1
    outflow: bool = False


NOT_RATIOS = ("margin", "%", "growth", "as a", "per share", "/", "ratio", "days")

ITEMS = {
    "revenue": Item(FMI, "Revenue", (("Revenue", "exact"),), "main",
                    ("Revenues", "Total revenue", "Total revenues", "Net revenue", "Net sales", "Sales"),
                    (("revenue",), ("revenues",), ("sales",)), NOT_RATIOS + ("cost", "deferred"), IS),
    "ebitda": Item(FMI, "EBITDA", (("EBITDA", "exact"),), "core", ("Reported EBITDA",),
                   (("ebitda",),), NOT_RATIOS + ("adjusted", "addbacks", "add backs", "management", "credit"), IS),
    "ebitda_addbacks": Item(FMI, "EBITDA add-backs", (("EBITDA addbacks", "exact"),), "main",
                            ("EBITDA add backs", "EBITDA adjustments", "Add-backs", "Addbacks"),
                            (("addbacks",), ("add", "backs"), ("ebitda", "adjustments")), NOT_RATIOS, IS),
    "adj_ebitda": Item(FMI, "Adjusted EBITDA", (("Adj. EBITDA", "exact"),), "main",
                       ("Adjusted EBITDA", "Management adjusted EBITDA", "Mang. Adj. EBITDA",
                        "Management Adj. EBITDA", "CREDIT Adj. EBITDA"),
                       (("adjusted", "ebitda"),), NOT_RATIOS, IS),
    "interest": Item(FMI, "Interest expense", (("Interest expense", "prefix"),), "core",
                     ("Interest", "Net interest expense", "Interest expense net"),
                     (("interest", "expense"),), NOT_RATIOS + ("income", "rate", "total"), IS, sign=-1,
                     outflow=True),
    "net_income": Item(FMI, "Net income", (("Net income", "exact"),), "main",
                       ("Net earnings", "Net income loss"), (("net", "income"), ("net", "earnings")),
                       NOT_RATIOS + ("plus", "less", "before"), IS),
    "cash": Item(FMI, "Cash", (("Cash & equivalents", "prefix"),), "main",
                 ("Cash", "Cash and cash equivalents", "Cash and equivalents"), (("cash",),),
                 NOT_RATIOS + ("flow", "from", "change", "interest", "tax", "paid", "beginning", "minimum",
                               "available", "restricted"), BS),
    "current_debt": Item(FMI, "Current debt", (("Current portion of debt", "prefix"),), "main",
                         ("Short term debt (current portion)", "Short term debt", "Current debt",
                          "Current portion of long term debt"),
                         (("current", "debt"), ("short", "term", "debt"), ("current", "portion")), NOT_RATIOS, BS),
    "revolver": Item(FMI, "Revolver", (("Commercial paper / revolver", "exact"),), "main",
                     ("Revolver", "Revolving credit facility", "Commercial paper"),
                     (("revolver",), ("revolving",), ("commercial", "paper")), NOT_RATIOS, BS),
    "long_term_debt": Item(FMI, "Long-term debt", (("Long term debt (excluding current portion)", "exact"),),
                           "core", ("Long term debt", "Long term debt net", "Total long term debt"),
                           (("long", "term", "debt"),), NOT_RATIOS + ("current portion of",), BS),
    "capex": Item(FMI, "Capital expenditures", (("Plus: Capital expenditures", "exact"),), "main",
                  ("Capital expenditures", "Capex", "Purchases of property and equipment"),
                  (("capital", "expenditures"),), NOT_RATIOS + ("accrual",), sign=1, outflow=True),
    "buybacks": Item(FMI, "Share repurchases", (("Share repurchases", "exact"),), "main",
                     ("Share buybacks", "Buybacks", "Repurchase of common stock", "Stock repurchases",
                      "Repurchases of common stock"),
                     (("share", "repurchases"), ("buybacks",), ("stock", "repurchases"),
                      ("repurchase", "common", "stock")), NOT_RATIOS + ("program", "total"), CF, sign=-1,
                     outflow=True),
    "dividends": Item(FMI, "Dividends", (("Common dividends", "prefix"),), "main",
                      ("Dividends", "Dividends paid", "Cash dividends"), (("dividends",),),
                      NOT_RATIOS + ("payout", "less", "preferred"), CF, sign=-1, outflow=True),
    "wtd_avg_rate": Item(FMI, "Interest rate on debt", (("Weighted average interest rate", "prefix"),), "main",
                         ("Interest rate", "Average interest rate"), (("interest", "rate"),),
                         ("cash", "sofr", "%"), occurrence="last"),
    "sofr": Item(FMI, "SOFR", (("SOFR", "prefix"),)),
    "free_cash_flow": Item(OUT, "Free cash flow (Output tab)", (("Free Cash Flow", "exact"),), "main",
                           ("FCF", "Free cash flow"), (("free", "cash", "flow"),),
                           NOT_RATIOS + ("recurring", "total debt")),
    # Balance sheet and EBIT, for the Altman Z-score (the score shows n.a. without them)
    "ebit": Item(FMI, "EBIT", (("Operating profit (EBIT)", "exact"),), aliases=("EBIT", "Operating income",
                 "Operating profit"), keywords=(("ebit",), ("operating", "income"), ("operating", "profit")),
                 exclude=NOT_RATIOS + ("ebitda",), section=IS),
    "receivables": Item(FMI, "Receivables", (("Accounts receivable", "exact"),), aliases=("Receivables",
                        "Trade receivables"), keywords=(("receivable",), ("receivables",)), exclude=NOT_RATIOS,
                        section=BS),
    "inventories": Item(FMI, "Inventories", (("Inventories", "exact"),), aliases=("Inventory",), section=BS),
    "other_current_assets": Item(FMI, "Other current assets", (("Other current assets", "exact"),),
                                 aliases=("Prepaid expenses and other",), section=BS),
    "derivative_assets": Item(FMI, "Derivative assets", (("Derivative assets", "exact"),), section=BS),
    "total_assets": Item(FMI, "Total assets", (("Total assets", "exact"),), section=BS),
    "payables": Item(FMI, "Accounts payable", (("Accounts payable", "exact"),),
                     aliases=("Accounts payable and accrued expenses", "Payables", "Trade payables"),
                     keywords=(("payable",),), exclude=NOT_RATIOS, section=BS),
    "st_lease": Item(FMI, "Short-term leases", (("Short-term operating lease liabilities", "exact"),), section=BS),
    "accrued": Item(FMI, "Accrued / other current liabilities",
                    (("Accrued expenses & other current liabilities", "exact"),),
                    aliases=("Other current liabilities", "Accrued expenses", "Accrued liabilities"), section=BS),
    "deferred_revenue": Item(FMI, "Deferred revenue", (("Deferred revenue", "prefix"),),
                             aliases=("Deferred revenues", "Unearned revenue", "Contract liabilities"),
                             keywords=(("deferred", "revenue"), ("deferred", "revenues"), ("unearned", "revenue")),
                             exclude=NOT_RATIOS, section=BS),
    "total_liabilities": Item(FMI, "Total liabilities", (("Total liabilities", "exact"),), section=BS),
    "retained_earnings": Item(FMI, "Retained earnings", (("Retained earnings", "prefix"),), section=BS),
    "total_equity": Item(FMI, "Total equity", (("Total equity", "exact"),),
                         aliases=("Total stockholders equity", "Total shareholders equity"), section=BS),
    "balance_check": Item(FMI, "Balance check", (("Balance check", "exact"),)),
    # a company whose vehicles have their own debt (models the app builds; read by the hidden row names only): total
    # debt, interest and EBITDA above are the company's own, and these are what they leave out
    "vehicle_debt": Item(FMI, "Vehicle debt", ()),
    "vehicle_interest": Item(FMI, "Vehicle interest", (), sign=-1),
    "vehicle_depreciation": Item(FMI, "Vehicle depreciation", (), sign=-1),
    "vehicle_debt_flow": Item(FMI, "Vehicle debt issued / repaid", ()),
    "dna": Item(FMI, "Depreciation & amortization", (("Depreciation & amortization", "exact"),),
                aliases=("Depletion depreciation & amortization", "Depreciation and amortization", "D&A"),
                section=IS, outflow=True),
    # Cash flow statement, for "where the free cash flow goes"
    "cfo": Item(FMI, "Cash from operations", (("Cash from operating activities", "exact"),),
                aliases=("Net cash provided by operating activities",), section=CF),
    "cfi": Item(FMI, "Cash from investing", (("Cash from investing activities", "exact"),),
                aliases=("Net cash used in investing activities",), section=CF),
    "debt_flow": Item(FMI, "Debt issued / repaid", (("Long term debt", "exact"),), section=CF),
    "revolver_flow": Item(FMI, "Revolver drawn / repaid", (("Revolver", "exact"),), section=CF),
    "net_change_cash": Item(FMI, "Change in cash", (("Net change in cash during period", "exact"),),
                            aliases=("Net change in cash",), section=CF),
    # the first one: an add-back row by EBITDA if the model has one (the models the app builds), else the cash flow's
    "sbc": Item(FMI, "Stock-based compensation", (("Stock-based compensation", "prefix"),),
                aliases=("Stock based compensation",), exclude=NOT_RATIOS),
    # equity roll-forward row; it also covers past years, which the cash flow forecast leaves blank
    "buybacks_equity": Item(FMI, "Share repurchases (equity roll-forward)", (("Share repurchases (retired", "prefix"),),
                            sign=-1),
}
CORE = [k for k, i in ITEMS.items() if i.need == "core"]

# How a line item was found
EXACT, CLOSE, CHOSEN, MISSING = "exact", "close", "chosen", "missing"


@dataclass
class ReadLine:
    key: str
    title: str
    sheet: str
    need: str
    status: str                 # EXACT, CLOSE, CHOSEN or MISSING
    row: Optional[int] = None
    label: str = ""


# Single-value inputs at the top of the model (value sits to the right of the label).
SCALAR_SPECS = {
    "share_price": "Latest closing share price",
    "share_price_date": "Latest closing share price date",
    "shares_outstanding_mm": "Shares outstanding (millions)",
}

# Output-tab rows kept for checking our numbers against the team's.
OUTPUT_CHECK_ROWS = {
    "FCCR": True,                               # required
    "(Adj. EBITDA - Capex) / Interest": False,
    "Adj. EBITDA": False,
    "Net Debt / Adj. EBITDA": False,
    "Debt / Adj. EBITDA": False,
}


class ModelFormatError(ValueError):
    """The team model does not have a label or layout the engine needs."""


@dataclass
class Period:
    key: str            # "2025A", "LTM", "2026P"
    year: int
    kind: str           # "A" (actual), "LTM", "P" (projected)
    extended: bool = False   # True if the engine added it (model too short)

    @property
    def is_projected(self) -> bool:
        return self.kind == "P"


@dataclass
class AddbackLine:
    name: str
    amounts: dict              # period key -> amount
    team_pct: Optional[float]  # the team's "% of application" (LTM)
    credit_value: Optional[float]


@dataclass
class AdjustedEbitdaTab:
    reported: dict                       # period key -> reported EBITDA
    items: list                          # AddbackLine
    team_total: dict                     # "Adj EBITDA" row (all items at 100%)
    credit_period: Optional[str]         # period the CREDIT column applies to (LTM)
    credit_total: Optional[float]        # CREDIT Adjusted EBITDA
    issuer_reported: dict                # issuer's own reported Adj. EBITDA, by period
    issuer_label: str = ""


def _printed(lines: dict, key: str, period: str, ours: Optional[float]) -> Optional[float]:
    """The model's own total when a line of it isn't there (Gap has no receivables line), or, in a year already reported, when
    our lines don't add up to it."""
    total = lines.get(key, {}).get(period)
    if total is None or ours is not None and (period[-1:] == "P" or abs(ours - total) <= 0.01 * abs(total)):
        return ours
    return total


def case_kind(name: str) -> str:
    """'downside' or 'base' for a case's name: CREDIT's own template calls its downside the "Weak case"."""
    return "downside" if any(w in (name or "").lower() for w in ("downside", "weak", "stress")) else "base"


@dataclass
class TeamModel:
    path: str
    scenario_name: str
    company: str
    last_fiscal_year: int
    periods: list
    lines: dict                          # key -> {period key: value}
    adj_tab: Optional[AdjustedEbitdaTab]
    output_rows: dict                    # Output label -> {period key: value}
    output_debt_table: list = field(default_factory=list)
    output_debt_title: str = ""
    year_end_month: int = 12             # the month its fiscal year ends in
    output_debt_total: Optional[float] = None
    warnings: list = field(default_factory=list)
    scalars: dict = field(default_factory=dict)         # e.g. share price, shares outstanding
    read: list = field(default_factory=list)            # ReadLine: how each line item was found
    row_labels: dict = field(default_factory=dict)      # tab -> [(row, label)], for picking another row

    def current_assets(self, period: str) -> Optional[float]:
        """Cash + receivables + inventories + other current assets (+ current derivative assets, if the model has that
        row). An empty inventories row is a company without any. A model the app built has a total row: see _printed."""
        total = self._sum(period, ("cash", "receivables", "other_current_assets"), ("derivative_assets",))
        return _printed(self.lines, "total_current_assets", period,
                             None if total is None else total + (self.lines.get("inventories", {}).get(period) or 0.0))

    def current_liabilities(self, period: str) -> Optional[float]:
        """Payables + current debt + accrued / other current liabilities + short-term leases + deferred revenue
        + revolver. Short-term leases and deferred revenue count only if the model has those rows."""
        needed = ("payables", "current_debt", "accrued")
        if self.lines.get("current_debt") and self.lines["current_debt"].get(period) is None and \
                self.lines.get("long_term_debt", {}).get(period) is not None:
            needed = ("payables", "accrued")               # blank beside long-term debt: none was due (Match Group 2023)
        total = self._sum(period, needed, ("st_lease", "deferred_revenue"))
        return _printed(self.lines, "total_current_liabilities", period,
                             None if total is None else total + (self.lines.get("revolver", {}).get(period) or 0.0))

    def _sum(self, period: str, needed: tuple, if_present: tuple) -> Optional[float]:
        """Sum of rows for one period. A needed row with no value -> None. A row in if_present that the
        model does not have at all is skipped; one it has but left blank -> None."""
        total = 0.0
        for k in needed + if_present:
            series = self.lines.get(k, {})
            if k in if_present and not series:
                continue
            v = series.get(period)
            if v is None:
                return None
            total += v
        return total

    @property
    def market_cap(self) -> Optional[float]:
        """Today's market value of equity in $ thousands (price x shares in millions x 1000)."""
        price, shares = self.scalars.get("share_price"), self.scalars.get("shares_outstanding_mm")
        return price * shares * 1000.0 if price and shares else None

    def value(self, key: str, period: str) -> Optional[float]:
        return self.lines[key].get(period)

    def period(self, key: str) -> Period:
        for p in self.periods:
            if p.key == key:
                return p
        raise KeyError(key)

    @property
    def period_keys(self) -> list:
        return [p.key for p in self.periods]

    @property
    def projected(self) -> list:
        return [p for p in self.periods if p.kind == "P"]

    @property
    def last_year(self) -> int:
        return max(p.year for p in self.periods if p.kind in ("A", "P"))

    def total_debt(self, period: str) -> Optional[float]:
        parts = [self.value(k, period) for k in ("current_debt", "long_term_debt", "revolver")]
        if parts[0] is None and parts[1] is None:
            return None
        return sum(p or 0.0 for p in parts)

    @property
    def scenario_kind(self) -> str:
        """'downside' or 'base' - picks the CREDIT FCCR colour bands."""
        return case_kind(self.scenario_name)


# ----------------------------------------------------------------- helpers

def _norm(v) -> str:
    return " ".join(str(v).split()).lower() if v is not None else ""


def _is_year(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 1900 <= v <= 2100 and float(v).is_integer()


def _num(v) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


def _label_rows(ws, label: str, match: str, label_cols=range(1, 6)) -> list:
    target = _norm(label)
    rows = []
    for row in ws.iter_rows(min_col=1, max_col=max(label_cols)):
        for cell in row:
            if cell.column not in label_cols or not isinstance(cell.value, str):
                continue
            text = _norm(cell.value)
            if (match == "exact" and text == target) or (match == "prefix" and text.startswith(target)):
                rows.append(cell.row)
                break
    return rows


# ------------------------------------------------------- finding a line item's row (names, aliases, keywords)

SHORT_FORMS = {"adj": "adjusted", "mang": "management", "manag": "management", "mgmt": "management",
               "mgt": "management", "capex": "capital expenditures", "exp": "expense", "amort": "amortization",
               "dep": "depreciation", "lt": "long term", "st": "short term", "incl": "including",
               "excl": "excluding", "co": "company"}


def _tidy(text) -> str:
    """Lower case, no '(enter as -)' notes, no punctuation, short forms written out, '&' as 'and'."""
    t = str(text or "").lower()
    t = re.sub(r"\((?:enter|input)[^)]*\)", " ", t)
    t = t.replace("d&a", "depreciation and amortization").replace("&", " and ")
    t = re.sub(r"[^a-z0-9%/ ]+", " ", t.replace("-", " "))
    return " ".join(SHORT_FORMS.get(w, w) for w in t.split())


def _row_labels(ws, label_cols=range(1, 6)) -> list:
    """[(row, label)]: the first text in the label columns of each row."""
    out = []
    for row in ws.iter_rows(min_col=1, max_col=max(label_cols)):
        text = next((c.value for c in row if c.column in label_cols and isinstance(c.value, str)
                     and c.value.strip()), None)
        if text:
            out.append((row[0].row, text.strip()))
    return out


def _sections(labels: list) -> list:
    """[(row, section name)]: headings written in capitals, e.g. 'BALANCE SHEET'."""
    return [(r, t.lower()) for r, t in labels
            if t.upper() == t and len(re.findall(r"[A-Za-z]{2,}", t)) >= 2 and len(re.sub(r"[^A-Za-z]", "", t)) >= 8]


def _section_of(row: int, sections: list) -> str:
    name = ""
    for r, t in sections:
        if r > row:
            break
        name = t
    return name


def _excluded(label: str, item: "Item") -> bool:
    raw, tidy = label.lower(), " " + _tidy(label) + " "
    return any((x in raw) if x in ("%", "/") else (" " + x + " ") in tidy for x in item.exclude)


def _find_row(ws, item: "Item", labels: list, sections: list, chosen: Optional[int], cols: dict) -> tuple:
    """(row number or None, how it was found). When several rows fit equally, the one with numbers in the
    most years wins (e.g. a capex row that also has the past years)."""
    if chosen and any(r == chosen for r, _ in labels):
        return chosen, CHOSEN
    for nm, mode in item.names:                       # the usual name, exactly as before
        rows = _label_rows(ws, nm, mode)
        if rows:
            return (rows[0] if item.occurrence == "first" else rows[-1]), EXACT
    use_section = item.section and any(item.section in t for _, t in sections)
    pool = [(r, t) for r, t in labels if not use_section or item.section in _section_of(r, sections)]
    headings = {r for r, _ in sections}
    pool = [(r, t) for r, t in pool if r not in headings]

    def pick(rows):
        if not rows:
            return None
        rows = rows if item.occurrence == "first" else rows[::-1]
        filled = [sum(_num(ws.cell(row=r, column=c).value) is not None for c in cols) for r in rows]
        return rows[filled.index(max(filled))]

    aliases = {_tidy(a) for a in item.aliases}
    hit = pick([r for r, t in pool if _tidy(t) in aliases])
    if hit:
        return hit, CLOSE
    for group in item.keywords:
        hit = pick([r for r, t in pool if set(group) <= set(_tidy(t).split()) and not _excluded(t, item)])
        if hit:
            return hit, CLOSE
    return None, MISSING


def _named_rows(wb) -> dict:
    """{line item key: [rows]} from the hidden names the app puts in the models it builds (model_fit.key_rows).
    Excel keeps them pointing at the same rows when lines are added or moved."""
    out = {}
    for name, d in wb.defined_names.items():
        if not name.lower().startswith(ROW_NAME) or not d.attr_text:
            continue
        rows = [int(r) for r in re.findall(r"!\$?[A-Z]+\$?(\d+)", d.attr_text)]
        if rows and "#REF" not in d.attr_text:
            out[name.lower()[len(ROW_NAME):]] = rows
    return out


def _sheet(wb, name: str, path: str):
    if name not in wb.sheetnames:
        raise ModelFormatError(f"{Path(path).name}: tab '{name}' not found. Tabs present: {wb.sheetnames}")
    return wb[name]


def _year_columns(ws, header_row: int, last_fy: int) -> dict:
    """column number -> period key, for the years and the LTM column near a header row."""
    cols = {}
    for cell in ws[header_row]:
        if _is_year(cell.value):
            y = int(cell.value)
            cols[cell.column] = f"{y}{'A' if y <= last_fy else 'P'}"
    for r in range(header_row, header_row + 4):
        for cell in ws[r]:
            if _norm(cell.value) == "ltm":
                cols[cell.column] = "LTM"
    return cols


# ------------------------------------------------------------------ loader

def load_team_model(source, name: Optional[str] = None, overrides: Optional[dict] = None) -> TeamModel:
    """`source` is a file path, or an uploaded file / bytes buffer (then pass `name`).
    overrides: {line item key: row number} for rows chosen by hand."""
    if isinstance(source, (str, Path)):
        path = str(source)
        name = name or Path(path).name
    else:
        name = name or getattr(source, "name", "uploaded model")
        path = name
    try:
        wb = openpyxl.load_workbook(source, data_only=True)
    except FileNotFoundError:
        raise
    except Exception as e:                    # noqa: BLE001  (damaged, password-protected, or not Excel at all)
        raise ModelFormatError(f"{name} could not be opened as an Excel file. Open it in Excel, save it as .xlsx "
                               "without a password, and upload it again.") from e
    fmi = _sheet(wb, FMI, name)
    out = _sheet(wb, OUT, name)

    # Scenario name and company
    scen_rows = _label_rows(fmi, "Select an operating scenario", "prefix")
    scenario = None
    if scen_rows:
        scenario = next((c.value for c in fmi[scen_rows[0]] if isinstance(c.value, str)
                         and not _norm(c.value).startswith("select")), None)
    if not scenario:
        raise ModelFormatError(f"{name}: could not find the scenario name (label 'Select an operating scenario:').")
    comp_rows = _label_rows(fmi, "Company name", "exact")
    company = next((c.value for c in fmi[comp_rows[0]] if isinstance(c.value, str)
                    and _norm(c.value) != "company name"), "") if comp_rows else ""

    # Which years are actual vs projected
    fy_rows = _label_rows(fmi, "Latest fiscal year end date", "exact")
    if not fy_rows:
        raise ModelFormatError(f"{name}: label 'Latest fiscal year end date' not found in '{FMI}'.")
    fy_val = next((c.value for c in fmi[fy_rows[0]] if isinstance(c.value, (dt.datetime, dt.date))), None)
    if fy_val is None:
        raise ModelFormatError(f"{name}: 'Latest fiscal year end date' has no date next to it.")
    last_fy = fy_val.year

    # Fiscal year header row in Financial model input
    header_rows = _label_rows(fmi, "Fiscal year", "exact")
    if not header_rows:
        raise ModelFormatError(f"{name}: label 'Fiscal year' (the year header row) not found in '{FMI}'.")
    fmi_cols = _year_columns(fmi, header_rows[0], last_fy)
    if not any(v.endswith("P") for v in fmi_cols.values()):
        raise ModelFormatError(f"{name}: no projected years found after {last_fy} in the 'Fiscal year' row.")

    # Output tab header row (the first row that has both years and 'LTM')
    out_cols = None
    for row in out.iter_rows():
        if any(_norm(c.value) == "ltm" for c in row) and any(_is_year(c.value) for c in row):
            out_cols = _year_columns(out, row[0].row, last_fy)
            break
    if out_cols is None:
        raise ModelFormatError(f"{name}: could not find the year/LTM header row in the '{OUT}' tab.")

    sheets = {FMI: (fmi, fmi_cols), OUT: (out, out_cols)}
    lines, warnings, read = {}, [], []
    labels = {FMI: _row_labels(fmi), OUT: _row_labels(out)}
    sections = {FMI: _sections(labels[FMI]), OUT: _sections(labels[OUT])}
    overrides = overrides or {}
    named = _named_rows(wb)
    for key, item in ITEMS.items():
        ws, cols = sheets[item.sheet]
        row, status = _find_row(ws, item, labels[item.sheet], sections[item.sheet], overrides.get(key), cols)
        if key in named and status != CHOSEN:
            row, status = named[key][-1], EXACT
        elif key == "inventories" and "other_current_assets" in named and status != CHOSEN:
            row, status = None, MISSING                          # a model built before: they are in other current assets
        label = dict(labels[item.sheet]).get(row, "") if row else ""
        if key in ("current_debt", "long_term_debt") and status not in (EXACT, CHOSEN) and re.search(r"operating lease", label, re.I):
            row, status, label = None, MISSING, ""           # rent, not debt (Gap has no debt due within a year)
        if row is None and not item.names:               # only a fleet company's model has it: nothing to report
            lines[key] = {}
            continue
        read.append(ReadLine(key, item.title, item.sheet, item.need, status, row, label))
        if named and key not in named and key in ("current_debt", "buybacks", "dividends", "ebitda_addbacks", "sbc") and status != CHOSEN \
                and (row is None or key != "current_debt"):      # a model the app built, for a company with none
            read[-1] = ReadLine(key, item.title, item.sheet, item.need, EXACT, None, "none: zero in every year")
            lines[key] = {pkey: 0.0 for pkey in cols.values()}
            continue
        if row is None:
            if item.need == "core":
                raise ModelFormatError(
                    f"{name}: could not find the '{item.title}' row in the '{item.sheet}' tab (looked for "
                    f"'{item.names[0][0]}' or a similar label). The results cannot run without it: rename that "
                    f"row in the model to '{item.names[0][0]}' and upload it again.")
            if item.need == "main":       # extra rows that are missing are only listed in the read box
                warnings.append(f"No '{item.title}' row found in '{item.sheet}': results that use it show n.a. "
                                "If the model has it, give that row this name and upload it again.")
            lines[key] = {}
            continue
        series = {}
        for col, pkey in cols.items():
            v = _num(ws.cell(row=row, column=col).value)
            if v is None:
                series[pkey] = None
            elif status == EXACT:
                series[pkey] = item.sign * v
            else:
                series[pkey] = abs(v) if item.outflow else item.sign * v if item.sign > 0 else v
        lines[key] = series
        if status == EXACT and key in named:
            lines[key] = {pkey: (item.sign * sum(vals) if (vals := [v for r in named[key] if (v := _num(
                ws.cell(row=r, column=col).value)) is not None]) else None) for col, pkey in cols.items()}

    for key in ("total_current_assets", "total_current_liabilities"):          # (not in the team's template, so never reported missing)
        row = next((r for r, t in labels[FMI] if _norm(t) == key.replace("_", " ")), None)
        if row:
            lines[key] = {pkey: _num(fmi.cell(row=row, column=col).value) for col, pkey in fmi_cols.items()}

    if all(v is None for v in lines["ebitda"].values()):
        raise ModelFormatError(
            f"{name}: the EBITDA row has no values. If the file was saved by a program other than Excel, "
            "open it in Excel and save it once so the formula results are stored.")

    # Ordered periods: actual years, LTM, projected years
    keys = set(fmi_cols.values())
    periods = [Period(k, int(k[:-1]), "A") for k in sorted(k for k in keys if k.endswith("A"))]
    if "LTM" in keys:
        periods.append(Period("LTM", last_fy + 1, "LTM"))
    else:
        warnings.append("No LTM column found in the model.")
    periods += [Period(k, int(k[:-1]), "P") for k in sorted(k for k in keys if k.endswith("P"))]

    output_rows = {}
    for label, required in OUTPUT_CHECK_ROWS.items():
        rows = _label_rows(out, label, "exact")
        if not rows:
            if required:
                raise ModelFormatError(f"{name}: required row '{label}' not found in the '{OUT}' tab.")
            continue
        output_rows[label] = {pk: out.cell(row=rows[0], column=c).value for c, pk in out_cols.items()}

    scalars = {}
    for key, label in SCALAR_SPECS.items():
        rows = _label_rows(fmi, label, "exact")
        if rows:
            row = [c.value for c in fmi[rows[0]]]
            if key.endswith("_date"):
                scalars[key] = next((v for v in row if isinstance(v, (dt.datetime, dt.date))), None)
            else:
                scalars[key] = next((_num(v) for v in row if _num(v) is not None), None)

    model = TeamModel(
        path=path, scenario_name=str(scenario).strip(), company=str(company or "").strip(),
        last_fiscal_year=last_fy, periods=periods, lines=lines,
        adj_tab=_read_adjusted_ebitda_tab(wb, name, last_fy),
        year_end_month=fy_val.month,
        output_rows=output_rows, warnings=warnings, scalars=scalars, read=read,
        row_labels={k: [(r, t) for r, t in v] for k, v in labels.items()},
    )
    _read_output_debt_table(out, model)
    return model


def _read_adjusted_ebitda_tab(wb, name: str, last_fy: int) -> Optional[AdjustedEbitdaTab]:
    if ADJ not in wb.sheetnames:
        return None
    ws = wb[ADJ]
    header = None
    for row in ws.iter_rows():
        if any("% of application" in _norm(c.value) for c in row):
            header = row[0].row
            break
    if header is None:
        raise ModelFormatError(f"{name}: '{ADJ}' tab has no '% of application' header.")

    period_cols, pct_col, credit_col, credit_period = {}, None, None, None
    for cell in ws[header]:
        text = _norm(cell.value)
        if _is_year(cell.value):
            y = int(cell.value)
            period_cols[cell.column] = f"{y}{'A' if y <= last_fy else 'P'}"
        elif "% of application" in text:
            pct_col = cell.column
        elif "credit" in text:
            credit_col = cell.column
            credit_period = "LTM" if "ltm" in text else None
        elif "ltm" in text and "9m" not in text:
            period_cols[cell.column] = "LTM"

    start = _label_rows(ws, "Reported EBITDA", "exact")
    end = next((r for r in (_label_rows(ws, n, "exact") for n in
                            ("Adj EBITDA", "Adj. EBITDA", "Management Adj. EBITDA", "Mang. Adj. EBITDA")) if r), [])
    if not start or not end:
        raise ModelFormatError(f"{name}: '{ADJ}' tab needs a 'Reported EBITDA' row and an 'Adj EBITDA' total row.")
    start, end = start[0], end[0]

    def label_of(r):
        return next((c.value for c in ws[r] if isinstance(c.value, str) and c.column <= 3), None)

    def row_values(r):
        return {pk: _num(ws.cell(row=r, column=c).value) for c, pk in period_cols.items()}

    items = []
    for r in range(start + 1, end):
        label = label_of(r)
        if not label:
            continue
        items.append(AddbackLine(
            name=label.strip(), amounts=row_values(r),
            team_pct=_num(ws.cell(row=r, column=pct_col).value) if pct_col else None,
            credit_value=_num(ws.cell(row=r, column=credit_col).value) if credit_col else None,
        ))

    # (the template also has "Porp of Reported Adj EBITDA to EBITDA": a ratio, not the company's EBITDA in dollars)
    issuer_rows = [r for r in range(end + 1, ws.max_row + 1) if "reported adj" in _norm(label_of(r))
                   and not re.match(r"p(or|ro)p|%|percent|ratio|share of", _norm(label_of(r)))]
    issuer = row_values(issuer_rows[0]) if issuer_rows else {}
    credit_total = _num(ws.cell(row=end, column=credit_col).value) if credit_col else None
    if credit_col is None:          # some models put CREDIT's total in its own row instead of a column
        credit_rows = [r for r in range(end + 1, min(end + 6, ws.max_row + 1))
                       if _norm(label_of(r)).startswith("credit adj")]
        if credit_rows:
            values = row_values(credit_rows[0])
            credit_period = "LTM" if values.get("LTM") is not None else None
            credit_total = values.get("LTM")
    return AdjustedEbitdaTab(
        reported=row_values(start), items=items, team_total=row_values(end),
        credit_period=credit_period,
        credit_total=credit_total,
        issuer_reported=issuer, issuer_label=label_of(issuer_rows[0]).strip() if issuer_rows else "",
    )


def _read_output_debt_table(ws, model: TeamModel) -> None:
    """Reads the small debt table in the Output tab (the one headed 'Instrument')."""
    for row in ws.iter_rows():
        for cell in row:
            if _norm(cell.value) == "instrument":
                col, r = cell.column, cell.row
                title_cell = ws.cell(row=r - 1, column=col).value
                model.output_debt_title = str(title_cell or "")
                rr = r + 1
                while rr <= ws.max_row and ws.cell(row=rr, column=col).value:
                    label = str(ws.cell(row=rr, column=col).value)
                    principal = _num(ws.cell(row=rr, column=col + 1).value)
                    if _norm(label).startswith("total"):
                        model.output_debt_total = principal
                        break
                    model.output_debt_table.append({"name": label, "principal": principal,
                                                    "rate": _num(ws.cell(row=rr, column=col + 2).value)})
                    rr += 1
                return


# --------------------------------------------------- extend to bond maturity

def _tie_free_cash_flow(model: TeamModel, last: str, added: list) -> None:
    """Free cash flow in the added years is worked out from the lines it is made of, when it was in the model's last year."""
    fcf, cfo, cfi, capex = [model.lines.get(k, {}) for k in ("free_cash_flow", "cfo", "cfi", "capex")]
    now, made = fcf.get(last), cfo.get(last)
    if now is None or made is None:
        return
    for other, sign in ((capex, -1.0), (cfi, 1.0)):
        x = other.get(last)
        if x is not None and abs(made + sign * x - now) <= max(1.0, 0.001 * abs(made)):
            for y in added:
                fcf[f"{y}P"] = cfo[f"{y}P"] + sign * other[f"{y}P"]
            return


def _carry_cash(model: TeamModel, last: str, prev: Optional[str], added: list) -> None:
    """Cash in the added years: the year before plus the year's cash flow (what operations, investing, debt, buybacks
    and dividends leave). Growing the balance at its last rate made cash out of nothing. Without the cash flow lines,
    last year's change is repeated."""
    cash, move = model.lines.get("cash", {}), model.lines.get("net_change_cash", {})
    have = cash.get(last)
    if have is None:                                    # no cash row was found: only the change is carried on
        if move.get(last) is not None:
            move.update({f"{y}P": move[last] for y in added})
        return
    step = move.get(last)
    if step is None:
        step = have - cash[prev] if prev and cash.get(prev) is not None else 0.0

    def flows(key):
        fcf, cfo, cfi, bb, dv = [model.lines.get(k, {}).get(key) for k in ("free_cash_flow", "cfo", "cfi", "buybacks",
                                                                           "dividends")]
        made = fcf if fcf is not None else cfo + cfi if None not in (cfo, cfi) else None
        return None if made is None else made - (bb or 0.0) - (dv or 0.0)
    base, before = flows(last), last
    for y in added:
        now, owed, was = flows(f"{y}P"), model.total_debt(f"{y}P"), model.total_debt(before)
        change = step
        if now is not None and base is not None:       # last year's change, moved by what the flows themselves move
            change = step + (now - base)
            if owed is not None and was is not None and prev and None not in (model.total_debt(last), model.total_debt(prev)):
                change += (owed - was) - (model.total_debt(last) - model.total_debt(prev))
        have += change
        cash[f"{y}P"] = have
        if move:
            move[f"{y}P"] = change
        before = f"{y}P"


def extend_to_year(model: TeamModel, target_year: int) -> list:
    """If the model stops before `target_year`, add the missing years by growing
    every line at its last projected year's growth rate. Returns the warnings."""
    projected = model.projected
    if not projected or projected[-1].year >= target_year:
        return []
    last, prev = projected[-1], (projected[-2] if len(projected) > 1 else None)
    added = list(range(last.year + 1, target_year + 1))
    flat_lines = []
    # The debt lines grow together, at total debt's rate: a note moving into the current portion makes that one line jump
    # (Hilton's by half) without the company owing a dollar more.
    debt_last, debt_prev = model.total_debt(last.key), model.total_debt(prev.key) if prev else None
    debt_growth = debt_last / debt_prev - 1.0 if debt_last and debt_prev else 0.0
    for key, series in model.lines.items():
        lv = series.get(last.key)
        pv = series.get(prev.key) if prev else None
        if lv is None:
            continue
        if key in ("current_debt", "long_term_debt", "revolver"):
            growth = debt_growth
        elif pv in (None, 0) or lv / pv < 0:          # (a line that changed sign has no growth rate)
            growth = 0.0
            if lv != 0:
                flat_lines.append(key)
        else:
            growth = lv / pv - 1.0
        v = lv
        if key in ("cash", "net_change_cash"):         # worked out below, from the cash flow
            continue
        # a line growing by more than a quarter (a small profit or cash flow) can't keep that rate: the same dollars are
        # added each year instead. Sabre's free cash flow went 38, 102, 269 when it was compounded.
        step = lv - pv if growth > 0.25 and pv and key not in ("current_debt", "long_term_debt", "revolver") else None
        for y in added:
            v = v + step if step is not None else v * (1.0 + growth)
            series[f"{y}P"] = v
    owed, paid = model.lines.get("interest", {}), model.total_debt(last.key)
    if paid and owed.get(last.key):                    # interest follows the debt, not its own last growth rate: Match
        rate = owed[last.key] / paid                   # Group's grew 10% a year on debt that didn't move
        for y in added:
            if model.total_debt(f"{y}P") is not None:
                owed[f"{y}P"] = rate * model.total_debt(f"{y}P")
    _tie_free_cash_flow(model, last.key, added)
    _carry_cash(model, last.key, prev.key if prev else None, added)
    for y in added:
        model.periods.append(Period(f"{y}P", y, "P", extended=True))
    msg = (f"WARNING: the {model.scenario_name} model ends in {last.year}, before the bond matures in "
           f"{target_year}. The engine added {', '.join(str(y) for y in added)} by growing each line at its "
           f"{last.year} growth rate (the debt lines at total debt's, interest at {last.year}'s rate on that debt; cash follows the cash flow). Treat those years as rough.")
    if flat_lines:
        msg += f" Lines held flat (no prior-year base to grow from): {', '.join(flat_lines)}."
    model.warnings.insert(0, msg)
    return [msg]
