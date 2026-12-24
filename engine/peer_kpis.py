"""Extra lines for the competitor table, found without AI.

Two parts:
  * each industry's own cost lines (salaries and wages, fuel, purchased transportation, rent...) as % of revenue,
    from the company's XBRL-tagged 10-K and 10-Q numbers on SEC EDGAR. These tags are saved in their own folder
    (data/sec_facts_kpi), so the model's saved numbers (data/sec_facts, trimmed to model_build.KEEP_TAGS) are not
    touched. Many companies tag these costs under their own names (e.g. "xpo:SalariesWagesAndEmployeeBenefits"),
    so the company's own tags are read too, matched by their words. A line no tag gives shows n/m.
  * the industry's operating KPIs (tonnage per day, load factor, same-store sales...) read straight from the text
    of the company's earnings release and 10-Q: the KPI's words are found in a table row or a sentence and the
    number beside them is taken, with the line kept as the quote. What is not found goes to the AI route.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Optional

from . import model_build as mb
from . import sec_facts as sf

CACHE = Path(__file__).resolve().parent.parent / "data" / "sec_facts_kpi"
STANDARD = ("us-gaap", "ifrs-full", "dei")
WORDS_VERSION = "~words-v1"          # raise when the words below change, so the saved copies are fetched again

# key -> (label, standard tags in order, words that find the company's own tag, hover)
COST_LINES = {
    "labor_pct": (
        "Salaries, wages and benefits % of revenue",
        ["LaborAndRelatedExpense", "SalariesAndWages", "SalariesWagesAndOfficersCompensation"],
        r"salar|wage|payroll|laborandrelated|employeecompensation|compensationandbenefits|employeebenefits",
        "Salaries, wages and benefits ÷ revenue. Usually the biggest cost and the hardest to cut quickly. Lower is "
        "better for a bondholder; read it with purchased services, which can replace own staff. Not ranked."),
    "fuel_pct": (
        "Fuel % of revenue", ["FuelCosts"], r"fuel",
        "Fuel ÷ revenue. Lower is better for a bondholder: less exposure to oil prices, unless surcharges pass "
        "them on to customers. Not ranked."),
    "purchased_transport_pct": (
        "Purchased transportation % of revenue", [], r"purchasedtransport|transportationpurchased",
        "Paid to outside carriers ÷ revenue. A flexible cost that falls with volume (good in a downturn), but it "
        "earns a thinner margin than the company's own fleet. Not ranked."),
    "insurance_claims_pct": (
        "Insurance and claims % of revenue", ["OperatingInsuranceAndClaimsCostsProduction"],
        r"insuranceandclaims|claimsandinsurance|claimsexpense",
        "Insurance premiums and accident or cargo claims ÷ revenue. Lower is better for a bondholder: fewer "
        "accidents and smaller legal risks. Not ranked."),
    "rent_pct": (
        "Rent and lease costs % of revenue", ["LeaseAndRentalExpense", "OperatingLeasesRentExpenseNet"],
        r"rentexpense|rentsand|rentand|rentals?expense|occupancy",
        "Rent and lease costs ÷ revenue. Lower is better for a bondholder: leases are debt-like fixed charges "
        "that the net debt line leaves out. Not ranked."),
    "cogs_pct": (
        "Cost of sales % of revenue", ["CostOfGoodsAndServicesSold"], r"costofgoodsandservicessold",
        "Cost of sales ÷ revenue (1 - gross margin). Lower is better for a bondholder: more room before costs "
        "eat into the cash that pays interest. Not ranked."),
    "sga_tagged_pct": (
        "SG&A % of revenue (as tagged)", ["SellingGeneralAndAdministrativeExpense"], r"sellinggeneralandadmin",
        "Selling, general and administrative costs as the company tags them ÷ revenue. Lower is better for a "
        "bondholder: a leaner overhead. Not ranked."),
    "rnd_tagged_pct": (
        "R&D % of revenue (as tagged)", ["ResearchAndDevelopmentExpense"], r"researchanddevelopment",
        "Research and development ÷ revenue. Not ranked: needed to stay competitive, but it is cash not available "
        "for debt."),
}
# words that mark a tag as something other than a cost for the period (a balance, a price, a tax...)
NOT_A_COST = re.compile(r"revenue|receivable|payable|accrued|liabilit|asset|prepaid|sharebased|stockbased|incometax|taxbenefit|"
                        r"capitaliz|deferred|percent|surcharge|hedg|derivative|reserve|inventor|per(?:share|gallon|"
                        r"unit)|gallon|price|increase|decrease|change|policy|textblock", re.I)

TRANSPORT_COSTS = ["labor_pct", "fuel_pct", "purchased_transport_pct", "insurance_claims_pct", "rent_pct"]
INDUSTRY_COSTS = {
    **{g: TRANSPORT_COSTS for g in ("Trucking and logistics", "Railroads", "Shipping", "Ground transport services",
                                    "Transportation", "Car rental and leasing")},
    "Airlines": ["fuel_pct", "labor_pct", "rent_pct"],
    "Retail and restaurants": ["labor_pct", "rent_pct"],
    "Leisure, gaming and hotels": ["labor_pct", "rent_pct"],
    "Healthcare": ["labor_pct", "rent_pct"],
    "Business services": ["labor_pct", "rent_pct"],
    "Media and telecom": ["labor_pct"],
    "Oil and gas": ["cogs_pct", "sga_tagged_pct"],
    "Metals and mining": ["cogs_pct", "sga_tagged_pct"],
    "Utilities and power": ["cogs_pct", "labor_pct"],
    "Chemicals": ["sga_tagged_pct", "rnd_tagged_pct"],
    "Industrials and manufacturing": ["rnd_tagged_pct", "labor_pct"],
}
DEFAULT_COSTS = ["labor_pct"]


def cost_lines(industry: Optional[str]) -> list:
    """[(key, label, kind, better)]: the industry's cost lines, each % of revenue. Not ranked: a cost's share
    depends on the business model (own fleet or outside carriers, owned or rented stores)."""
    return [(k, COST_LINES[k][0], "pct", "") for k in INDUSTRY_COSTS.get(industry or "", DEFAULT_COSTS)]


# ------------------------------------------------------------------------------------------------ fetching the tags

class _Keep(frozenset):
    """The tags to save: the standard ones listed above, and any tag whose name has a cost line's words (that is
    how the company's own tags are kept: their names are not known in advance). sec_facts.load trims the feed with
    `tag in keep` and remembers `sorted(keep)`, which is the standard tags and WORDS_VERSION."""
    def __contains__(self, tag) -> bool:
        return frozenset.__contains__(self, tag) or _words_match(str(tag)) is not None


def _words_match(tag: str) -> Optional[str]:
    """The cost line whose words are in this tag's name, or None (also for tags that are not a cost)."""
    if NOT_A_COST.search(tag):
        return None
    return next((k for k, (_, _, words, _) in COST_LINES.items() if re.search(words, tag, re.I)), None)


KEEP = _Keep({t for _, tags, _, _ in COST_LINES.values() for t in tags} | {WORDS_VERSION})


def add_company_tags(facts: sf.Facts, raw: dict) -> sf.Facts:
    """Add the company's own tags (namespaces other than us-gaap, ifrs-full and dei) to facts, named
    'namespace:Tag', in dollars only. sec_facts.Facts reads the standard namespaces only."""
    for ns, tags in (raw.get("facts") or {}).items():
        if ns in STANDARD:
            continue
        for tag, v in (tags or {}).items():
            xs = (v.get("units") or {}).get("USD") or []
            got = [x for x in xs if x.get("form") in sf.FORMS]
            if got:
                facts._f.setdefault(f"{ns}:{tag}", []).extend(got)
    return facts


def load_facts(cik, fetch: bool = True, cache: Path = CACHE) -> tuple:
    """(Facts or None, message): the cost tags for this company, with its own tags added. Saved in their own
    folder, once a day at most (sec_facts.load)."""
    facts, msg = sf.load(cik, fetch=fetch, cache=cache, keep=KEEP)
    if facts is None:
        return None, msg
    try:
        saved = json.loads(sf._cache_file(int(cik), cache).read_text(encoding="utf-8"))
        add_company_tags(facts, saved.get("raw") or {})
    except (OSError, ValueError, TypeError):
        pass                                                 # the standard tags still work
    return facts, msg


# ------------------------------------------------------------------------------------------------ the cost lines

def _when(b) -> tuple:
    """(fiscal year start, fiscal year end, quarter or None): the same period peers.figures shows, so each cost is
    divided by the revenue of the same months."""
    fy_end = b.years[-1]
    fy_start = (dt.date.fromisoformat(fy_end) - dt.timedelta(days=364)).isoformat()
    ltm = b.hist.get("revenue", {}).get(mb.LTM) is not None and b.ltm_end != fy_end
    quarter = (b.ltm_end, (dt.date.fromisoformat(fy_end) + dt.timedelta(days=1)).isoformat()) if ltm else None
    return fy_start, fy_end, quarter


def _company_tags(facts: sf.Facts, key: str) -> list:
    return [t for t in facts._f if ":" in t and _words_match(t.split(":", 1)[1]) == key]


def cost_values(b, facts: Optional[sf.Facts], revenue_mm: Optional[float], industry: Optional[str]) -> dict:
    """{key: (share of revenue or None, where it came from)} for the industry's cost lines. A standard tag is
    used first; otherwise the company's own tag with the line's words (the largest, which is the total when the
    company also tags its parts)."""
    out = {}
    fy_start, fy_end, quarter = _when(b)
    for key, *_ in cost_lines(industry):
        if facts is None or not revenue_mm:
            out[key] = (None, "")
            continue
        _, tags, _, _ = COST_LINES[key]
        got = next((v for v in (facts.ltm([t], fy_start, fy_end, quarter) for t in tags if facts.has(t)) if v),
                   None)
        if got is None:
            found = [v for v in (facts.ltm([t], fy_start, fy_end, quarter) for t in _company_tags(facts, key)) if v]
            got = max(found, key=lambda v: abs(v.value)) if found else None
        if got is None or got.value <= 0:
            out[key] = (None, "")
        else:
            out[key] = (got.value / 1e6 / revenue_mm, f"${got.value / 1e6:,.0f}mm: {got.source()}")
    return out


def add_costs(fig, b, facts: Optional[sf.Facts], industry: Optional[str]):
    """Put the industry's cost lines into a peers.Figures (values and the cell hovers). Returns fig."""
    for key, (value, source) in cost_values(b, facts, fig.values.get("revenue"), industry).items():
        fig.values[key] = value
        if source:
            fig.details[key] = source
    return fig


# ------------------------------------------------------------------------------------------------ operating KPIs

# the words that pick the right line when a KPI is reported more than one way (key -> (prefer, avoid))
CHOOSE = {
    "yield": (r"exclud\w* fuel|ex[- ]fuel", r"includ\w* fuel"),
    "yield_main": (r"hundredweight|cwt", r""),           # yield is revenue per hundredweight, not per shipment or load
    "adj_operating_ratio": (r"adjusted", r""),
    "casm_ex": (r"ex[- ]?fuel|excluding fuel", r""),
}
_NUM = re.compile(r"(?<![\w.])(\()?(-)?\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\)?\s*(?:\|\s*(?=%))?(%|percent\b|K\b|"
                  r"thousand\b|million\b|billion\b)?", re.I)
_CHANGE = re.compile(r"(?:up|down|increase[sd]?|decrease[sd]?|improve[sd]?|improvement|declined?|grew|rose|fell|"
                     r"change[sd]?|compared|versus|vs\.?|from|by)(?:\s+(?:of|by))?(?:\s+(?:approximately|about|"
                     r"nearly|almost|over|more than))?\W*$", re.I)
_SKIP_LINE = re.compile(r"calculated as|defined as|we believe|reconciliation|excludes the adjustment|"
                        r"^\W{0,3}(?:\(?\d\)\s*)?(?:includes|excludes|represents|refers to)\b", re.I)
# a segment's bullet or heading ("• Intermodal — Revenue grew...", "Truckload Segment"): its numbers are not the
# company's
_SEGMENT_LINE = re.compile(r"^[^\w$(]{0,4}[A-Z][\w&/,.' ]{0,40}?\s[—–]\s|^[^\w]{0,4}(?:[A-Z][\w&/-]* ){1,4}[Ss]egment\b")
# a change verb between the KPI's words and its number ("Revenue per load grew 15.2%"): the number is a change
_CHANGE_VERB = re.compile(r"\b(?:grew|grow(?:ing)?|increas(?:e[sd]?|ing)|decreas(?:e[sd]?|ing)|improv(?:e[sd]?|ing)|"
                          r"declin(?:e[sd]?|ing)|rose|rising|fell|falling|up|down|higher|lower|expand(?:ed|ing)|"
                          r"contract(?:ed|ing))\b", re.I)
# KPIs that are money or counts: never a % (a % beside them is a growth rate)
NOT_PCT = {"yield", "tonnage_per_day", "shipments_per_day", "weight_per_shipment", "carloads", "revenue_per_unit",
           "train_speed", "asm", "rasm", "casm_ex", "tce", "fleet", "rpd", "depreciation_per_unit", "stores",
           "average_ticket", "production", "realized_price", "lifting_cost", "reserves", "cash_cost", "rate_base",
           "customers", "generation", "subscribers", "arpu", "arr", "rpo", "admissions", "revpar", "adr", "closings",
           "asp", "orders", "backlog", "units", "deliveries"}
# words a "per day" KPI's line must have: without them the number is a period total ("LTL shipments | 2,351")
# a page headed by its segments ("Segment Financial Performance", "Segment Operating Statistics"): each table on it
# is one business line, not the company
_SEGMENT_PAGE = re.compile(r"^\W*(?:[A-Z][\w&/-]* ){0,4}segments?\b[\w ()]{0,40}$", re.I)
_PER_DAY = re.compile(r"per (?:work)?day|/\s*(?:work)?day|/d\b|daily|a day\b", re.I)
_NEAR = 90                    # the KPI's number must be this close after its words, in the same sentence
_NUMBER_ONLY = re.compile(r"^[\s$|(]*-?\d[\d,]*(?:\.\d+)?[\s)|]*(?:%|K)?[\s|]*$", re.I)
_SCALE = {"k": 1e3, "thousand": 1e3, "million": 1e6, "billion": 1e9}
_ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_MONTH = (r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},"
          r"\s+\d{4}")


_QUARTER_WEEKS = r"thirteen|twelve|sixteen|fourteen"
_LONGER_WEEKS = r"twenty-four|twenty-six|twenty-eight|thirty-six|thirty-nine|forty|fifty-two|fifty-three"


def find_period(text: str) -> str:
    """The latest period the text mentions ('' if none): see _period."""
    return _period(text)[1]


def _not_yet(period: str, filed: str) -> bool:
    """A calendar quarter still to end when the filing was made ("Q1 2027" in a November 2026 release)."""
    m = re.fullmatch(r"Q([1-4]) (\d{4})", period)
    return bool(m and filed) and f"{m.group(2)}-{int(m.group(1)) * 3:02d}-28" > filed


def _period(text: str, filed: str = "") -> tuple:
    """(rank, period) for the latest period the text mentions: 'Q3 2026', 'three months ended September 30, 2026', 'thirteen weeks
    ended September 26, 2026', 'FY 2025' ... ((0, '') if none). rank is 3 for a quarter, 2 for a year, 1 for
    year-to-date. The latest year wins; within it a quarter comes before
    the full year, and that before year-to-date ('nine months ended'), as a page headed "For the Quarters and Nine
    Months Ended" shows the quarter first; then the first mention."""
    hits = []                                                   # (rank, place, period)
    for m in re.finditer(r"\b(first|second|third|fourth)[- ]quarter(?:\s+of)?(?:\s+fiscal)?(?:\s+year)?\s+(\d{4})",
                         text, re.I):
        hits.append((3, m.start(), f"Q{_ORD[m.group(1).lower()]} {m.group(2)}"))
    for m in re.finditer(r"\bQ([1-4])\s*(?:FY)?\s*'?(\d{4})\b", text):
        hits.append((3, m.start(), f"Q{m.group(1)} {m.group(2)}"))
    for m in re.finditer(r"\b(three|six|nine|twelve) months ended\s+(" + _MONTH + ")", text, re.I):
        n = m.group(1).lower()
        hits.append(({"three": 3, "twelve": 2}.get(n, 1), m.start(), f"{n} months ended {m.group(2)}"))
    for m in re.finditer(r"\b(" + _QUARTER_WEEKS + "|" + _LONGER_WEEKS + r") weeks ended\s+(" + _MONTH + ")", text,
                         re.I):
        n = m.group(1).lower()
        hits.append((3 if re.fullmatch(_QUARTER_WEEKS, n) else 2 if n.startswith("fifty") else 1, m.start(),
                     f"{n} weeks ended {m.group(2)}"))
    for m in re.finditer(r"\bquarter(?:s|ly period)?(?:\s+and\s+[\w-]+\s+(?:months|weeks))?\s+ended\s+(" + _MONTH +
                         ")", text, re.I):
        hits.append((3, m.start(), f"quarter ended {m.group(1)}"))
    for m in re.finditer(r"\b(?:fiscal )?(?:full )?year ended\s+(" + _MONTH + ")", text, re.I):
        hits.append((2, m.start(), f"FY {m.group(1)[-4:]}"))
    # an outlook for a later quarter is not the period reported, unless it is the one the text is about (a company whose
    # fiscal year runs ahead of the calendar)
    count = lambda p: sum(1 for h in hits if h[2] == p)
    most = max((count(h[2]) for h in hits if h[2].startswith("Q") and not _not_yet(h[2], filed)), default=0)
    hits = [h for h in hits if not (_not_yet(h[2], filed) and count(h[2]) < most)]
    if not hits:
        return 0, ""
    rank, _, period = max(hits, key=lambda h: (h[2][-4:], h[0], -h[1]))
    return rank, re.sub(r"\s+", " ", period)


def _numbers(s: str) -> list:
    """[(value, unit, start)] of the numbers in s, leaving out footnote marks like (1), years and changes
    ('up 4.4%', '260 basis points')."""
    s = re.sub(r"\$\s*\|\s*", lambda m: "$".ljust(len(m.group(0))), s)      # same length: places stay right
    out = []
    change_end = None                                           # where the last change number ended
    for m in _NUM.finditer(s):
        paren, minus, whole, dec, unit = m.groups()
        raw = whole + (dec or "")
        after = s[m.end():m.end() + 30].lower()
        if paren and not dec and len(whole) == 1 and ")" in m.group(0):
            continue                                            # a footnote mark
        if not dec and "," not in whole and len(whole) == 4 and 1990 <= int(whole) <= 2100 and not unit:
            continue                                            # a year
        joined = change_end is not None and re.fullmatch(r"\W{0,3}(?:or|and)?\W{0,3}", s[change_end:m.start()])
        if re.match(r"(?:\s*[-–]\s*\d[\d,.]*)?\s*(?:\|\s*)?(?:%|percent(?:age points?)?)?\s*(?:basis points|bps|bp\b|increase|decrease|"
                    r"higher|lower|improvement|decline|growth|change|year[- ]over[- ]year)", after) \
                or _CHANGE.search(s[max(0, m.start() - 24):m.start()]) or joined:
            change_end = m.end()                                # "grew 15.2%, or 5.5% excluding fuel": both changes
            continue                                            # a change, not the KPI itself
        value = float(raw.replace(",", "")) * (-1 if paren and ")" in m.group(0) or minus else 1)
        u = (unit or "").lower()
        if u in _SCALE:
            value, u = value * _SCALE[u], ""
        elif u == "percent":
            u = "%"
        if u != "%" and "$" in m.group(0):
            u = "$"
        out.append((value, u, m.start()))
    return out


def _alternatives(words: str) -> list:
    """The words split at their top-level '|' ('a|b (?:c|d)' -> ['a', 'b (?:c|d)'])."""
    out, depth, cur = [], 0, ""
    for ch in words:
        depth += (ch == "(") - (ch == ")")
        if ch == "|" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return out + [cur]


def _words_pattern(words: str) -> str:
    """The KPI's words as a pattern: a word must not start inside another word ('tons' is not in 'Rostons'), but
    words that start with a sign ('/cwt') may follow letters ('revenue/cwt.')."""
    alts = _alternatives(words)
    plain = [a for a in alts if a[:1].isalpha() or a[:1] in "(\\"]
    signs = [a for a in alts if a not in plain]
    return "|".join(([rf"(?<![A-Za-z])(?:{'|'.join(plain)})"] if plain else []) + signs)


def _usable(nums: list, line_rest: str, key: str, label: str) -> list:
    """The numbers that can be this KPI: near its words and in the same sentence, with no change verb between
    ('grew 15.2%'), and not a % for a KPI in money or units."""
    out = []
    for value, unit, start in nums:
        between = line_rest[:start]
        if start > _NEAR or re.search(r"[.;]\s+[A-Z(]", between):
            continue
        if _CHANGE_VERB.search(between) and not re.search(r"\b(?:to|was|were|of|at|reached)\W*$", between, re.I):
            continue                                            # "grew 15.2%, or 5.5%"; "increased 1.5% to 84.6%" is kept
        if unit == "%" and key in NOT_PCT:
            continue
        out.append((value, unit, start))
    return out


def _candidates(lines: list, words: str, key: str, label: str = "") -> list:
    """[(score, line number, value, unit, quote)] for each line that names the KPI and has its number (on the line
    after the KPI's words, or on the number-only lines right below it, as SEC's text gives table cells)."""
    prefer, avoid = CHOOSE.get(key, ("", ""))
    per_day = re.search(r"per day|/day", label, re.I) is not None
    pattern = _words_pattern(words)
    out = []
    for i, line in enumerate(lines):
        m = re.search(pattern, line, re.I)
        if not m or _SKIP_LINE.search(line) or _SEGMENT_LINE.search(line) or len(line) > 400:
            continue
        if per_day and not _PER_DAY.search(line):
            continue                                            # a period total, not a daily figure
        # "Adjusted Operating Ratio 1" / "... Ratio 1 | 80.1%": a footnote mark after the words, not the number
        rest = re.sub(r"(?<=[A-Za-z)])\s+\d(?=\s*(?:\||$))", lambda f: " " * len(f.group(0)), line)[m.end():]
        nums = _usable(_numbers(rest), rest, key, label)
        quote = line
        if not nums and len(line) <= 100:                      # a table's label: its cells are the lines below
            below = []
            for nxt in lines[i + 1:i + 4]:
                if not _NUMBER_ONLY.match(nxt):
                    break
                below.append(nxt)
            nums = next((n for n in (_usable(_numbers(x), "", key, label) for x in below) if n), [])
            if nums:
                quote = f"{line} | {below[0]}"
        if not nums:
            continue
        value, unit, _ = nums[0]
        if key == "production" and abs(value) < 10_000:         # "433 MBoe/d" is 433 thousand barrels a day
            if re.search(r"\bMMBoe", line, re.I):
                value *= 1e6
            elif re.search(r"\bMBoe", line, re.I):
                value *= 1e3
        main = CHOOSE.get(key + "_main", ("", ""))[0]
        score = (2 if m.start() < 3 else 0) + (3 if prefer and re.search(prefer, line, re.I) else 0) \
            - (3 if avoid and re.search(avoid, line, re.I) else 0) + (2 if main and re.search(main, line, re.I) else 0)
        out.append((score, i, value, unit, quote))
    return out


def _read(text: str, kpis: list) -> dict:
    """{key: (value, unit, quote)} for the kpis [(key, label, words)] this text reports."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if any(_SEGMENT_PAGE.match(ln) for ln in lines[:3]):
        return {}
    found = {}
    for key, label, words in kpis:
        got = _candidates(lines, words, key, label)
        if got:
            score, _, value, unit, quote = max(got, key=lambda c: (c[0], -c[1]))
            found[key] = (value, unit, quote)
    return found


def read_operating_kpis(text: str, industry: Optional[str]) -> dict:
    """{kpi key: (value, period, quote)} for the industry's operating KPIs (peers.OPERATING_KPIS) that this
    earnings release or 10-Q text reports. value is the number as printed ('52.2K' is 52,200; 79.9% is 79.9);
    quote is the table row or sentence it came from. KPIs not in the result were not found: see missing()."""
    from . import peers
    period = find_period(text)
    return {k: (v, period, q) for k, (v, _, q) in _read(text, peers.operating_kpis(industry)).items()}


def missing(found: dict, industry: Optional[str]) -> list:
    """[(key, label, words)]: the industry's KPIs not found automatically, for the AI route."""
    from . import peers
    return [k for k in peers.operating_kpis(industry) if k[0] not in found]


def auto_readings(filings: list, industry: Optional[str]) -> tuple:
    """([peers.Kpi], [(key, label, words) not found]) from the company's latest filings (peers.latest_filings:
    the earnings release first). Each KPI is taken from the first filing that reports it; its quote is the line it
    came from, with the filing and page, so it shows on hover like the AI's."""
    from . import peers
    kpis = peers.operating_kpis(industry)
    labels = {k: label for k, label, _ in kpis}
    got = {}
    for f in filings:
        filed = (re.search(r"filed (\d{4}-\d\d-\d\d)", f.what or "") or ["", ""])[1]
        filing_rank, filing_period = _period("\n".join(f.pages[:5]), filed)   # the cover can follow pages of XBRL codes
        for n, page in enumerate(f.pages, start=1):
            readings = _read(page, [k for k in kpis if k[0] not in got])
            # the filing's period, unless the page is headed by another kind (a year-to-date table in a 10-Q)
            page_rank, page_period = _period(page, filed) if readings else (0, "")
            period = page_period if page_rank and page_rank != filing_rank else filing_period
            for key, (value, unit, quote) in readings.items():
                got[key] = peers.Kpi(key, labels[key], value, unit, period, "", "", "Total",
                                     [{"page": n, "quote": quote, "check": "found automatically", "from": f.what}],
                                     True)
    found = [got[k] for k, *_ in kpis if k in got]
    return found, [k for k in kpis if k[0] not in got]
