"""The company's debt, instrument by instrument, from its latest 10-K's XBRL data file (the tagged numbers behind the
debt note): each bond's or loan's amount, its fixed coupon or its margin over SOFR, and the year it is due. Also the
revolver's SOFR margin.

The model uses it for the interest rate on debt: fixed-rate debt keeps its coupon until it is due, floating-rate
debt pays SOFR plus its margin each year, and debt that comes due is refinanced at today's market yield for the
company's rating (engine/rate_outlook).

Companies tag their debt notes differently. What is read:
- amounts: LongTermDebt, SeniorNotes, DebtInstrumentCarryingAmount, LineOfCredit... for one instrument (an
  XBRL "member" such as A6.25SeniorNotesDue2028Member) at the fiscal year end;
- coupons: DebtInstrumentInterestRateStatedPercentage, else the rate in the instrument's name;
- margins: DebtInstrumentBasisSpreadOnVariableRate1 with the SOFR member (a pricing grid: its middle value);
- due years: DebtInstrumentMaturityDate, else the year in the name ("Due2028", "ExpiringAugust2030").
Anything the file doesn't give is left out and said so; the model falls back to last year's rate when the
instruments read cover too little of the balance sheet's debt.
"""
from __future__ import annotations

import json
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import sec_statements as ss

AMOUNT_TAGS = ("LongTermDebt", "SeniorNotes", "DebtInstrumentCarryingAmount", "LongTermDebtNoncurrent",
               "SecuredDebt", "UnsecuredDebt", "LineOfCredit", "ConvertibleNotesPayable", "LongTermLineOfCredit",
               "OtherLongTermDebt", "LoansPayable", "SeniorLongTermNotes", "DebtInstrumentFaceAmount")
FLOATING = re.compile(r"term ?loan|revolv|credit facility|credit agreement|line of credit|\babl\b|securiti[sz]ation|"
                      r"asset.based|receivables? facility|commercial paper|tl ?[ab]\b", re.I)
REVOLVER = re.compile(r"revolv|line of credit|\babl\b|asset.based", re.I)
# members that say what kind of debt, not which instrument
GENERIC = re.compile(r"^(senior ?notes|notes payable|secured debt|unsecured debt|senior debt obligations|"
                     r"line of credit|medium term notes|convertible debt|corporate debt securities|debt|"
                     r"long term debt|loans payable|senior subordinated notes|subordinated debt|bonds|"
                     r"revolving credit facility|bridge loan|commercial paper|letter of credit|"
                     r"standby letters of credit|unsecured debt|secured overnight.*|base rate|prime rate)$", re.I)
# contexts that aren't the instrument's own balance (fair values, issuers, ranges, later events)
SKIP = re.compile(r"FairValue|CarryingReported|EstimateOfFairValue|Minimum|Maximum|"
                  r"SubsequentEvent|Scenario|Level[123]|Consolidat|Eliminat|Restatement|Range", re.I)
ISSUER = re.compile(r"Subsidiar|Guarant|Parent|Issuer", re.I)      # the same debt, by who owes or backs it
SOFR = re.compile(r"SecuredOvernightFinancingRate|Sofr", re.I)
OTHER_INDEX = re.compile(r"BaseRate|PrimeRate|FederalFunds|Corra|Canadian|Euribor|Sonia|Libor|Eurocurrency", re.I)


@dataclass
class Instrument:
    member: str
    name: str
    amount: float                     # $000s at the fiscal year end
    coupon: Optional[float] = None    # fixed rate, decimal
    spread: Optional[float] = None    # margin over SOFR, decimal (floating-rate debt)
    floating: bool = False
    due: Optional[int] = None
    source: str = ""                  # what was read for the rate

    @property
    def rate_known(self) -> bool:
        return self.coupon is not None or (self.floating and self.spread is not None)


@dataclass
class Stack:
    fiscal_end: str
    filing: str                       # the 10-K's accession number
    instruments: list = field(default_factory=list)
    revolver_spread: Optional[float] = None
    revolver_why: str = ""
    term_spread: Optional[float] = None
    notes: list = field(default_factory=list)

    def total(self, keep=lambda i: True) -> float:
        return sum(i.amount for i in self.instruments if keep(i))


def readable(member: str) -> str:
    """"A6.25SeniorNotesDue2028Member" -> "6.25% Senior Notes Due 2028"."""
    n = re.sub(r"Member$", "", member.split(":")[-1])
    n = re.sub(r"^A(?=\d)", "", n)
    n = re.sub(r"(?<=\d)Percent", "%", n)
    n = re.sub(r"(\d+(?:\.\d+)?)(?=[A-Z])", r"\1 ", n)
    n = re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", n)
    n = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", n)
    n = re.sub(r"(\d+(?:\.\d+)?) (?=[A-Z])(?!%)", lambda m: m.group(1) + ("% " if not re.match(r"\d{4}$", m.group(1)) and
                                                                         float(m.group(1)) < 20 else " "), n)
    n = n.replace("% %", "%").replace(" %", "%")
    return re.sub(r"\s+", " ", n).strip()


def _name(i: "Instrument") -> str:
    """A plain name: the coupon written once at the front, the due year at the end."""
    n = readable(i.member)
    n = re.sub(r"\b\d{1,2}(?:\.\d+)?%|(?<![\d.])\d{2,4}(?!\d)(?<!20\d\d)(?=\s|%|$)", " ", n)
    n = re.sub(r"%?(One|Two|Three)\b", r"(\1)", n)
    n = re.sub(r"\s+", " ", n).strip(" %")
    if i.coupon is not None and not i.floating:
        n = f"{i.coupon * 100:.3f}".rstrip("0").rstrip(".") + "% " + n
    return n


def _name_rate(member: str) -> Optional[float]:
    """The coupon in an instrument's name: 6.25, 6.125Percent, or digits with the decimal point left out
    ("A675" = 6.75%, "SeniorNotes4875Percent" = 4.875%)."""
    n = re.sub(r"Member$", "", member.split(":")[-1])
    n = re.sub(r"(Due|Maturity|Expiring|Series|Class)[A-Za-z]*\d{4}", "", n)
    m = re.search(r"(\d{1,2}\.\d{1,4})(?:Percent)?", n)
    if m:
        v = float(m.group(1))
        return v / 100 if 0 < v < 20 else None
    m = re.search(r"(?:^A|Notes|Debentures|Rate)(\d{2,4})(?=Percent|Senior|Notes|Debentures|Due|[A-Z]|$)", n) or \
        re.search(r"(\d)Percent", n)
    if not m:
        return None
    d = m.group(1)
    v = float(d) if len(d) == 1 else int(d[0]) + int(d[1:]) / 10 ** len(d[1:])
    return v / 100 if 0 < v < 20 else None


def _due(member: str) -> Optional[int]:
    m = re.search(r"(?:Due|Maturity|Matures|Expiring|Expires)[A-Za-z]*?(20\d\d)", member)
    return int(m.group(1)) if m else None


def _facts(x: str) -> tuple:
    ctx = {}
    for m in re.finditer(r'<(?:xbrli:)?context id="([^"]+)"\s*>(.*?)</(?:xbrli:)?context>', x, re.S):
        body = m.group(2)
        mem = [v.strip() for v in re.findall(r'dimension="[^"]+"\s*>([^<]+)<', body)]
        end = (re.search(r"<(?:xbrli:)?(?:instant|endDate)>([^<]+)<", body) or [None, None])[1]
        ctx[m.group(1)] = (end, mem)
    out = []
    for m in re.finditer(r"<([\w-]+):(\w+)\b([^>]*)>([^<]*)<", x):
        c = re.search(r'contextRef="([^"]+)"', m.group(3))
        if not c or c.group(1) not in ctx:
            continue
        end, mem = ctx[c.group(1)]
        out.append((m.group(2), end, mem, m.group(4).strip()))
    return out


def _instrument(mem: list) -> Optional[str]:
    names = [v.split(":")[-1] for v in mem]
    if any(SKIP.search(n) for n in names):
        return None
    for n in names:
        plain = readable(n)
        if SOFR.search(n) or OTHER_INDEX.search(n):
            continue
        if GENERIC.match(plain) or GENERIC.match(re.sub(r"Member$", "", n)):
            continue
        if re.search(r"Note|Debenture|Loan|Facilit|Credit|Securiti|Series|Bond|Debt|Revolv|Abl|Paper|Tranche",
                     n, re.I):
            return n
    return None


def _num(v: str) -> Optional[float]:
    try:
        return float(v)
    except ValueError:
        return None


def parse(x: str, fiscal_end: str, acc: str = "") -> Stack:
    facts = _facts(x)
    st = Stack(fiscal_end, acc)
    amounts, coupons, spreads, dues, rev_spreads, loan_spreads = {}, {}, {}, {}, [], []
    for tag, end, mem, val in facts:
        names = [v.split(":")[-1] for v in mem]
        if tag in ("DebtInstrumentBasisSpreadOnVariableRate1", "LineOfCreditFacilityInterestRateDuringPeriod") and \
                any(SOFR.search(n) for n in names):
            v = _num(val)
            if v is None or not 0 < v < 0.15:
                continue
            ins = _instrument([n for n in mem if not re.search(r"Minimum|Maximum|Utilization|Level|Tier|Grid|Range",
                                                                  n, re.I)])
            joined = " ".join(names)
            if ins:
                spreads.setdefault(ins, []).append(v)
            if REVOLVER.search(readable(joined)):
                rev_spreads.append(v)
            elif re.search(r"TermLoan|Term Loan|TL", joined):
                loan_spreads.append(v)
            continue
        ins = _instrument(mem)
        if ins is None:
            continue
        if tag == "DebtInstrumentInterestRateStatedPercentage":
            v = _num(val)
            if v is not None and 0 < v < 0.25:
                coupons[ins] = (end or "", v) if end and end >= coupons.get(ins, ("", 0))[0] else coupons.get(ins, (end or "", v))
        elif tag == "DebtInstrumentMaturityDate" and re.match(r"\d{4}", val):
            dues[ins] = int(val[:4])
        elif tag in AMOUNT_TAGS and end == fiscal_end:
            v = _num(val)
            if v is None:
                continue
            rank = AMOUNT_TAGS.index(tag) + (100 if any(ISSUER.search(n) for n in names) else 0)
            if ins not in amounts or rank < amounts[ins][0]:
                amounts[ins] = (rank, v / 1000.0)
    for ins, (_, amt) in amounts.items():
        if amt <= 0:
            continue
        i = Instrument(ins, "", amt, due=dues.get(ins) or _due(ins))
        if ins in coupons:
            i.coupon, i.source = coupons[ins][1], "its stated rate"
        elif ins in spreads:
            i.floating, i.spread = True, statistics.median(spreads[ins])
            i.source = "its margin over SOFR"
        elif FLOATING.search(readable(ins)):
            i.floating = True
        else:
            r = _name_rate(ins)
            if r is not None:
                i.coupon, i.source = r, "the rate in its name"
        st.instruments.append(i)
    for i in st.instruments:
        i.name = _name(i)
    st.term_spread = statistics.median(loan_spreads) if loan_spreads else None
    if rev_spreads:
        lo, hi = min(rev_spreads), max(rev_spreads)
        st.revolver_spread = statistics.median(rev_spreads)
        st.revolver_why = (f"SOFR + {st.revolver_spread * 100:.2f}%: the revolver's margin in the 10-K" +
                           (f" (its pricing grid runs {lo * 100:.2f}%–{hi * 100:.2f}%: the middle is used)"
                            if hi > lo else ""))
    for i in st.instruments:                          # floating loans with no margin of their own
        if i.floating and i.spread is None:
            own = st.revolver_spread if REVOLVER.search(i.name) else st.term_spread
            if own is not None:
                i.spread, i.source = own, ("the revolver's margin" if REVOLVER.search(i.name) else
                                           "the term loans' margin")
    return st


def read(cik, fetch: bool = True, cache: Path = ss.CACHE) -> Optional[Stack]:
    """The latest 10-K's debt, or None when its data file can't be read."""
    cik = int(cik)
    f = next((x for x in ss.filings(cik, fetch, cache) if x.form in ("10-K", "10-KT")), None)
    if f is None:
        return None
    folder = cache / str(cik) / f.acc
    idx = ss._get(ss.ARCHIVE.format(cik=cik, acc=f.acc, name="index.json"), folder / "index.json", fetch)
    if not idx:
        return None
    try:
        names = [i["name"] for i in json.loads(idx)["directory"]["item"]]
    except (ValueError, KeyError):
        return None
    inst = next((n for n in names if n.endswith("_htm.xml")), None) or \
        next((n for n in names if n.endswith(".xml") and not re.search(r"_(cal|def|lab|pre)\.xml$|FilingSummary|"
                                                                        r"MetaLinks", n)), None)
    if not inst:
        return None
    x = ss._get(ss.ARCHIVE.format(cik=cik, acc=f.acc, name=inst), folder / inst, fetch)
    if not x:
        return None
    return parse(x, f.period, f.acc)
