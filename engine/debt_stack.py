"""The company's debt, instrument by instrument, from the XBRL data file (the tagged numbers behind the debt note) of
its latest 10-K, and of a newer 10-Q when there is one: Sabre refinanced most of its 2029 bonds between the two: each bond's or loan's amount, its fixed coupon or its margin over SOFR, and the year it is due. Also the
revolver's SOFR margin.

The model uses it for the interest rate on debt: fixed-rate debt keeps its coupon until it is due, floating-rate
debt pays SOFR plus its margin each year, and debt that comes due is refinanced at today's market yield for the
company's rating (engine/rate_outlook).

Companies tag their debt notes differently. What is read:
- amounts: LongTermDebt, SeniorNotes, DebtInstrumentCarryingAmount, LineOfCredit... for one instrument (an
  XBRL "member" such as A6.25SeniorNotesDue2028Member) at the fiscal year end;
- coupons: DebtInstrumentInterestRateStatedPercentage, else the rate in the instrument's name;
- margins: DebtInstrumentBasisSpreadOnVariableRate1 with the SOFR member (a pricing grid: its middle value);
- due years: DebtInstrumentMaturityDate, else the year in the name ("Due2028", "ExpiringAugust2030"), else the
  year in the 10-K's own label for it (United Rentals: "4 7/8 percent Senior Notes due 2028"), else the one year of
  the 10-K's repayment schedule whose amount left after the dated debt is what the undated loans add up to.
Anything the file doesn't give is left out and said so; the model falls back to last year's rate when the
instruments read cover too little of the balance sheet's debt.
"""
from __future__ import annotations

import html
import itertools
import json
import math
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import sec_statements as ss

AMOUNT_TAGS = ("LongTermDebt", "SeniorNotes", "DebtInstrumentCarryingAmount", "LongTermDebtNoncurrent",
               "SecuredDebt", "UnsecuredDebt", "LineOfCredit", "ConvertibleNotesPayable", "LongTermLineOfCredit",
               "OtherLongTermDebt", "LoansPayable", "SeniorLongTermNotes",
               "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "LongTermDebtAndCapitalLeaseObligations",
               "NotesAndLoansPayable", "NotesPayable", "LongTermNotesPayable", "SecuredLongTermDebt", "UnsecuredLongTermDebt",
               "DebtInstrumentFaceAmount")
CARRIED = ("NotesPayableFairValueDisclosure", "DebtInstrumentFairValue", "LongTermDebtFairValue")   # with "carrying amount" (Mohawk)
# a company's own tag for what is still owed (Cinemark: "SeniorSecuredDebtOutstanding", "FaceValueSeniorNotes")
OWN_AMOUNT = re.compile(r"^LongTermDebtGross\w*$|^(FaceValue|FaceAmount|Principal|Outstanding)\w*(Notes|Debt|Loans?|Borrowings)$|"
                        r"^\w*(Notes|Debt|Loans?)(Outstanding|FaceValue|PrincipalAmount)$")
NOT_OWED = re.compile(r"Repa|Proceeds|Payment|Redeem|Redempt|Repurchase|Fee|Discount|Unamorti|Restricted|Weighted|Increase|Decrease|"
                      r"Issued|Period|Gain|Loss|Converted", re.I)
FLOATING = re.compile(r"term ([a-z] )?loan|termloan|\bterm ([a-z]\d? )?facility|credit facilities|revolv|credit facility|credit agreement|line of credit|\babl\b|securiti[sz]ation|"
                      r"asset.based|receivables? facility|(variable|floating) rate .*notes|commercial paper|tl ?[ab]\b", re.I)
REVOLVER = re.compile(r"revolv|line of credit(?!.*(?:fixed|floating).*\bdue\b)|\babl\b|asset.based", re.I)
#   not Carnival's ship loans: "Line Of Credit Euro Denominated Fixed Due Sep 2037", $10.2bn of them
# members that say what kind of debt, not which instrument
GENERIC = re.compile(r"^(senior ?notes|notes payable|secured debt|unsecured debt|senior debt obligations|"
                     r"line of credit|medium term notes|convertible debt|corporate debt securities|debt|"
                     r"long term debt|loans payable|senior subordinated notes|subordinated debt|bonds|"
                     r"revolving credit facility|bridge loan|commercial paper|letter of credit|"
                     r"standby letters of credit|unsecured debt|secured overnight.*|base rate|prime rate)$", re.I)
# contexts that aren't the instrument's own balance (fair values, issuers, ranges, later events)
SKIP = re.compile(r"^(Debt)?Total(Debt|Installments|Member)|^DebtTotal|FairValue|CarryingReported|EstimateOfFairValue|Minimum|Maximum|"
                  r"SubsequentEvent|Scenario|Level[123]|Consolidat|Eliminat|Restatement|Range", re.I)
ISSUER = re.compile(r"Subsidiar|Guarant|Parent|Issuer", re.I)      # the same debt, by who owes or backs it
ASSETS = re.compile(r"Municipal|Treasur|Governmen|HeldToMaturity|AvailableForSale|NotesReceivable|LoansReceivable", re.I)
SOFR = re.compile(r"SecuredOvernightFinancingRate|Sofr", re.I)
# a margin's own small print, not the margin: the 0.10% SOFR adjustment, floors, the part paid in kind
NOT_MARGIN = re.compile(r"Adjustment|Floor|InterestPaidIn|PaidInKind|FedFunds|ReferenceRate", re.I)
LETTERS = re.compile(r"^(?!.*revolv).*letters? of credit", re.I)     # a bank's guarantee, not money borrowed
SCHEDULE = ("LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",
            "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",
            "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree",
            "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour",
            "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive")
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
    sold: str = ""                    # the day (or month's end) it was sold, "YYYY-MM-DD", when the filing says
    first_coupon: Optional[float] = None    # the coupon it was sold with, when rating cuts have raised it since
    secured: Optional[bool] = None    # what the filing says, when the name doesn't (None: it doesn't say)
    second_lien: bool = False
    due_month: Optional[int] = None   # when the filing tags the day it is due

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
    revolver_size: Optional[float] = None            # $000s: the most its (largest) revolver lets the company borrow
    revolvers: dict = field(default_factory=dict)    # {revolver: (date, size)}
    revolver_secured: Optional[bool] = None          # False when the debt note calls the credit facility unsecured
    revolver_usable: Optional[float] = None          # $000s: drawn + letters of credit + what it says is still available
    leases_in_debt: bool = False                     # the filing says its finance leases are inside its debt lines (XPO)
    term_spread: Optional[float] = None
    notes: list = field(default_factory=list)
    fleet: list = field(default_factory=list)        # the vehicles' own debt: not the company's bonds and loans
    form: str = "10-K"
    stepped: float = 0.0              # $000s of notes whose coupon rises when the credit rating is cut
    annual: object = None             # a 10-Q's list also keeps the 10-K's Stack
    where: tuple = ()                 # (cik, fetch, cache): where it was read from, for past()

    def total(self, keep=lambda i: True) -> float:
        return sum(i.amount for i in self.instruments if keep(i))


ONES = {"Zero": 0, "One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5, "Six": 6, "Seven": 7, "Sevn": 7, "Eight": 8,
        "Nine": 9}
TEENS = {"Ten": 10, "Eleven": 11, "Twelve": 12, "Thirteen": 13, "Fourteen": 14, "Fifteen": 15, "Sixteen": 16,
         "Seventeen": 17, "Eighteen": 18, "Nineteen": 19}
TENS = {"Twenty": 20, "Thirty": 30, "Forty": 40, "Fifty": 50}
_ONE = "(?:" + "|".join(ONES) + ")"
_WHOLE = "(?:" + "|".join([*TEENS, *ONES]) + ")"
_YEAR_WORDS = re.compile(r"(?:TwoThousand(?:And)?|Twenty)(?:(?P<tens>Twenty|Thirty|Forty|Fifty)(?P<one>" + _ONE +
                         r")?|(?P<teen>" + "|".join(TEENS) + r"))(?![a-z])")
_RATE_WORDS = re.compile(r"(?P<whole>" + _WHOLE + r")(?:Point(?P<dec>" + _ONE + r"+)(?:Percent)?(?![a-z])|Percent)")
_OVER = re.compile(r"(?P<whole>" + _WHOLE + r")[Aa]nd(?P<n>" + _ONE + r")Over(?P<d>Two|Four|Eight)Percent")
_NOTE_YEARS = re.compile(r"(20\d\d)(20\d\d)(?!\d)")            # Lumen: "SeniorNotesMaturing20302057" is 2030 to 2057
_EIGHTHS = re.compile(r"(?P<whole>" + _WHOLE + r")Point(?P<n>" + _ONE + r")By(?P<d>Two|Four|Eight)Percent")
_RATE_YEAR = re.compile(r"^(A?)(\d{1,2}(?:\.\d{1,3}|\d{1,3}))(20[2-9]\d)([A-Z][A-Za-z]*?(?:Notes|Debentures|Bonds))(?=Member$|$)")
#                                                      (Cliffs: "A46252029SeniorNotes" is 4.625% due 2029)
_MONTH = r"(January|February|March|April|May|June|July|August|September|October|November|December)"


def in_digits(member: str) -> str:
    """A member's name with its numbers in digits. Some companies spell them out: DaVita's
    "SeniorNotesFourPointSixTwoFivePercentDueTwentyThirtyMember" -> "SeniorNotes4.625PercentDue2030Member". A full
    due date ("DueSeptember302030") keeps its month and year."""
    n = re.sub(r"(?<=Percent)age(?![a-z])", "", re.sub(r"(?<=\d)percent(?=[A-Z]|$)", "Percent", member))
    n = _RATE_YEAR.sub(r"\1\2Percent\4Due\3", n)
    n = re.sub(r"TermaLoan", "TermALoan", n)                              # Ball's typing slip

    def year(m):
        v = 2000 + (TEENS[m["teen"]] if m["teen"] else TENS[m["tens"]] + ONES.get(m["one"] or "Zero", 0))
        return str(v)

    def rate(m):
        w = {**ONES, **TEENS}[m["whole"]]
        dec = "".join(str(ONES[x]) for x in re.findall(_ONE, (m["dec"] or "").replace("Percent", "")))
        return f"{w}.{dec}Percent" if dec else f"{w}Percent"
    n = re.sub(r"[Dd]ue(20\d\d)(\d{1,2}\.\d+Percent)", r"\2Due\1", n)      # Iron Mountain: "due20285.25Percent"
    n = re.sub(r"(?<=[a-z])due(?=20\d\d)", "Due", n)
    n = _EIGHTHS.sub(lambda m: f"{ {**ONES, **TEENS}[m['whole']] + ONES[m['n']] / ONES[m['d']]:g}Percent", n)
    #                                                      (Lamar: "ThreePointFiveByEightPercent" is 3 5/8 = 3.625%)
    n = _OVER.sub(lambda m: f"{ {**ONES, **TEENS}[m['whole']] + ONES[m['n']] / ONES[m['d']]:g}Percent", n)
    #                                                      (Wynn: "FiveAndOneOverEightPercentage" is 5 1/8 = 5.125%)
    n = _RATE_WORDS.sub(rate, n)
    n = _YEAR_WORDS.sub(year, n)
    n = re.sub(r"EffectiveInterestRate[\d.]+Percent", "", n)
    return re.sub(_MONTH + r"\d{1,2}(20\d\d)(?!\d)", r"\1\2", n)


def readable(member: str) -> str:
    """"A6.25SeniorNotesDue2028Member" -> "6.25% Senior Notes Due 2028"."""
    n = re.sub(r"Member$", "", in_digits(member.split(":")[-1]))
    n = re.sub(r"^A(?=\d)", "", n)
    n = re.sub(r"(?<=\d)Percent", "%", n)
    n = re.sub(r"(\d+(?:\.\d+)?)(?=[A-Z])", r"\1 ", n)
    n = re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", n)
    n = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", n)
    n = re.sub(r"(?<![A-Z\d.])(\d+(?:\.\d+)?) (?=[A-Z])(?!%)", lambda m: m.group(1) + ("% " if not re.match(r"\d{4}$", m.group(1)) and
                                                                         float(m.group(1)) < 20 else " "), n)
    n = n.replace("% %", "%").replace(" %", "%")
    return re.sub(r"\s+", " ", n).strip()


def _name(i: "Instrument") -> str:
    """A plain name: the coupon written once at the front, the due year at the end."""
    n = _NOTE_YEARS.sub(lambda m: f"{m.group(1)} to {m.group(2)} " if m.group(2) > m.group(1) else m.group(0),
                        in_digits(i.member))
    n = re.sub(r"(Due|Maturing|Matures|Expires|Expiring)(In)?(?=[A-Z][a-z]|\d)", r"\1", n)
    n = re.sub(r"(Due" + _MONTH[:-1] + r")?)(20\d\d)[\d.]+(?!\d)", r"\1\3", n)     # TransDigm: "Due20294625"
    n = re.sub(r"(Notes|Debentures)\d{3,4}M(?=Due)", r"\1", n)                        # its size, as "2750M"
    n = re.sub(r"^A20\d\d\d{1,2}\.\d+(?=[A-Z])|^[A-Za-z]+Perent(?=[A-Z])", "", n)      # PBF: "A20309.875SeniorNotes"; Avis's typing slip
    n = re.sub(r"(Notes|Debentures)\d{5}(?=Due)", r"\1", n)                          # Sabre: "Notes11250Due2027"
    n = readable(n)
    n = re.sub(r"\b\d{1,2}(?:\.\d+)?%|(?<![\d.])\d{2,4}(?!\d)(?<!20\d\d)(?=\s|%|$)", " ", n)
    n = re.sub(r"%?\b(One|Two|Three)$", r"(\1)", n)
    n = re.sub(r"\b(With|And|Bearing|Interest|Rate)\b(?=.*\bDue\b)|(\bBearing\b|\bRate\b|\s)+$", " ", n)
    n = re.sub(r"\bMaturing ?in\b|\bMaturing\b", "Due", n)
    n = re.sub(r"\s+", " ", re.sub(r"(?<!\d)%", " ", n)).strip(" %")
    n = re.sub(r"\s+(?:At|Of|With|And)$", "", n)          # KB Home: "Senior Notes Due 2027 At" (6.875 percent)
    if i.coupon is not None and not i.floating:
        n = f"{i.coupon * 100:.3f}".rstrip("0").rstrip(".") + "% " + n
    return n


def _name_rate(member: str) -> Optional[float]:
    """The coupon in an instrument's name: 6.25, 6.125Percent, or digits with the decimal point left out
    ("A675" = 6.75%, "SeniorNotes4875Percent" = 4.875%)."""
    n = re.sub(r"Member$", "", in_digits(member.split(":")[-1]))
    n = re.sub(r"(Notes|Debentures)\d{3,4}M(?=Due)", r"\1", n)                  # TransDigm: its size, as "2100M"
    n = re.sub(r"(Due|Maturity|Expiring|Series|Class)[A-Za-z]*\d{4}", "", n)
    n = re.sub(r"^A20[1-4]\d(?=[A-Z])", "", n)                                    # XPO: "A2026TermLoanB", the year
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
    years = _NOTE_YEARS.search(member)
    if years and years.group(2) > years.group(1):         # several bonds in one line: no single year
        return None
    m = re.search(r"(?:[Dd]ue|Maturity|Maturing|Matures|Expiring|Expires)[A-Za-z]*?(?:\d{1,2}(?:\.\d+)?[Pp]ercent"
                  r"[A-Za-z]*?)?(20\d\d)", in_digits(member))           # Transocean: "NotesDue7.45PercentApril2027"
    return int(m.group(1)) if m else None


def _note_year(member: str, fiscal_end: str) -> Optional[int]:
    """The year in a bond's name with no "due" beside it: "2028 Notes", "SeniorNotes2030". Only a later year than the
    filing's: "2026 Notes" in a 2026 filing may be the year they were sold."""
    n = in_digits(member)
    if _NOTE_YEARS.search(n) or FLOATING.search(readable(member)) and not re.search(r"Notes|TermLoan20", n):
        return None
    got = {int(y) for y in re.findall(r"(?:Notes?|Debentures?|Bonds?|TermLoan)(20\d\d)(?!\d)", n) +
           re.findall(r"(?<!\d)(20\d\d)(?:Senior|Unsecured|Secured|Convertible|Exchangeable|Euro|Subordinated)*(?:Notes?|Debentures?|Bonds)", n)}
    got = {y for y in got if y > int(fiscal_end[:4])}
    return got.pop() if len(got) == 1 else None


def _labels(x: str) -> dict:
    """{member: the 10-K's own names for it} from the filing's label file."""
    out = {}
    for m in re.finditer(r'<(?:link:)?label\b([^>]*)>([^<]*)<', x):
        k = re.search(r'xlink:label="(?:lab(?:el)?_)?[A-Za-z][\w-]*?_(\w[\w.\-]*Member)', m.group(1))
        if k:
            out.setdefault(k.group(1), []).append(html.unescape(m.group(2)))
    return out


def _past(due: int, fiscal_end: str) -> bool:
    """Whether debt due in this year was already due at the fiscal year end."""
    return due < int(fiscal_end[:4]) or (due == int(fiscal_end[:4]) and fiscal_end[5:7] == "12")


def _label_due(names: list, fiscal_end: str) -> Optional[int]:
    """The due year in an instrument's labels. An old label ("expiring 2025", since extended) is not used, nor one
    that covers a range of years."""
    got = set()
    for n in names:
        if re.search(r"\b(ranging|through|between|various)\b|20\d\d\s*(-|to|and)\s*20\d\d", n, re.I):
            return None
        got |= {int(y) for y in re.findall(r"\b(?:due|expir\w+|matur\w+)\b[^;()]{0,24}?\b(20\d\d)\b", n, re.I)}
        got |= {int(y) for y in re.findall(r"%\s+(20\d\d)\s+(?:[\w-]+\s+){0,4}?(?:notes|debentures|bonds)\b", n, re.I)}
    got = {y for y in got if not _past(y, fiscal_end)}
    return got.pop() if len(got) == 1 else None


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
        unit = re.search(r'unitRef="([^"]*)"', m.group(3))
        if m.group(2).endswith("BorrowingCapacity") and unit and re.search(r"HKD|AED|EUR|GBP|CAD|CNY|MOP|JPY|AUD", unit.group(1), re.I):
            continue                                         # a facility in another currency (Wynn's in Macau)
        out.append((m.group(2), end, mem, m.group(4).strip()))
    return out


def _revolver_usable(facts: list, fiscal_end: str) -> Optional[float]:
    """What the banks have committed: still available + letters of credit + drawn, at the filing's date. The size tagged can
    be a ceiling the banks haven't agreed to: SM Energy tags $5.0bn, with $2.5bn committed."""
    def of(tag):
        return max(((_num(v) or 0.0) / 1000.0 for t, end, mem, v in facts if t == tag and end == fiscal_end and mem and
                    all(re.search(r"revolv|abl ?facility|line ?of ?credit", m, re.I) for m in mem)), default=None)
    left = of("LineOfCreditFacilityRemainingBorrowingCapacity")
    if not left:
        return None
    return left + (of("LettersOfCreditOutstandingAmount") or 0.0) + max(of("LineOfCredit") or 0.0, of("LongTermLineOfCredit") or 0.0)


PLAIN_REVOLVER = re.compile(r"^(?:us-gaap:)?(RevolvingCreditFacility|LineOfCredit|SecuredDebt|UnsecuredDebt)Member$")


def _revolver_sizes(facts: list, fiscal_end: str) -> dict:
    """{revolver: (date, how much it lets the company borrow, $000s)}, the newest figure for each. A figure on no
    facility by name is used only when there is no other: Goodyear tags all its credit arrangements together, $10.9bn."""
    named, plain = {}, {}
    for tag, end, mem, val in facts:
        joined = " ".join(readable(v.split(":")[-1]) for v in mem)
        if tag in ("LineOfCreditFacilityMaximumBorrowingCapacity", "LineOfCreditFacilityCurrentBorrowingCapacity") and (end or "") <= fiscal_end and \
                (_num(val) or 0) >= 5e6 and \
                re.search(r"revolv|abl facility", joined, re.I) and \
                not re.search(r"term loan|letters? of credit|swing|receivable|subsequent|bridge|vehicle|fleet", joined, re.I):
            own = sorted(v.split(":")[-1] for v in mem if not PLAIN_REVOLVER.search(v))
            into, key = (named, "/".join(own)) if own else (plain, "")
            into[key] = max(into.get(key, ("", 0.0)), (end or "", _num(val) / 1000.0))
    return named or plain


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
        if ASSETS.search(n):
            continue
        if re.search(r"Note|Debenture|Loan|Facilit|Credit|Securiti|Series|Bond|Debt|Revolv|Abl|Paper|Tranche",
                     n, re.I):
            return n
    return None


def _whole_debt(facts: list, fiscal_end: str) -> list:
    """The filing's own totals for all its debt at the year end ($000s): amounts tagged with no member."""
    return sorted({v / 1000.0 for tag, end, mem, val in facts for v in [_num(val)]
                   if tag in ("DebtInstrumentCarryingAmount", "LongTermDebt", "DebtInstrumentFaceAmount",
                              "DebtLongtermAndShorttermCombinedAmount") and end == fiscal_end and not mem and v})


def _carried(facts: list, fiscal_end: str, amounts: dict) -> dict:
    """{member: $000s} for a filing that gives its bonds' amounts only beside their fair values (Caesars: its revolver was
    the only line found, $83mm of $11.8bn) or under tags of its own (Cinemark). Used only when the list so far is under
    half of the debt the filing itself reports, and never past that."""
    whole = max([v / 1000.0 for tag, end, mem, val in facts for v in [_num(val)] if v and end == fiscal_end and
                 (OWN_AMOUNT.match(tag) and not NOT_OWED.search(tag) or
                  tag in ("LongTermDebt", "LongTermDebtFairValue", "DebtInstrumentCarryingAmount", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations",
                          "DebtLongtermAndShorttermCombinedAmount")) and
                 all(re.search(r"CarryingReported", m) for m in mem)] or [0.0])
    have = sum(max(a, 0.0) for _, a in amounts.values())
    if have > 0.5 * whole or not whole:
        return {}
    for own in (False, True):
        out = {}
        for tag, end, mem, val in facts:
            v = _num(val) if end == fiscal_end else None
            if not v or v <= 0:
                continue
            names = [m.split(":")[-1] for m in mem]
            carried = any(re.match(r"CarryingReported", n) for n in names)
            rest = [m for m, n in zip(mem, names) if not re.match(r"CarryingReported", n)]
            if (own and OWN_AMOUNT.match(tag) and not NOT_OWED.search(tag) and not carried) or \
                    (not own and carried and tag in AMOUNT_TAGS + CARRIED):
                ins = _instrument(rest)
                if ins and ins not in amounts:
                    out.setdefault(ins, v / 1000.0)
        if out and 0.5 * whole < have + sum(out.values()) <= 1.15 * whole:
            return out
    return {}


def _reported(facts: list, fiscal_end: str) -> float:
    """The debt the filing itself reports at that date ($000s): its own total, or what is due within a year plus the rest."""
    now = {}
    for tag, end, mem, val in facts:
        if end == fiscal_end and not mem and tag in ("LongTermDebtCurrent", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations",
                                                       "LongTermDebtAndCapitalLeaseObligationsCurrent") and _num(val):
            now[tag] = _num(val) / 1000.0
    parts = max(now.get("LongTermDebtCurrent", 0.0) + now.get("LongTermDebtNoncurrent", 0.0) if "LongTermDebtNoncurrent" in now else 0.0,
                now.get("LongTermDebtAndCapitalLeaseObligations", 0.0) + now.get("LongTermDebtAndCapitalLeaseObligationsCurrent", 0.0))
    return max([parts, *_whole_debt(facts, fiscal_end)])


def _not_owed(facts: list, fiscal_end: str, amounts: dict) -> None:
    """Takes out amounts that are only a size: a revolver's limit tagged as its face amount (HCA: $8bn), and bonds since repaid,
    whose first size is still in a filing that gives what is owed on each of the others (Norwegian Cruise: $4bn of them)."""
    last = AMOUNT_TAGS.index("DebtInstrumentFaceAmount")
    face = [k for k, (rank, _) in amounts.items() if rank % 100 == last]
    limit = {(n.split(":")[-1], _num(val) / 1000.0) for tag, _, mem, val in facts if tag == "LineOfCreditFacilityMaximumBorrowingCapacity"
             and _num(val) for n in mem}
    for k in list(amounts):
        if REVOLVER.search(readable(k)) and amounts[k][1] > 0 and amounts[k][1] % 25000 == 0 and (k in face or (k, amounts[k][1]) in limit):
            del amounts[k]
    face = [k for k in face if k in amounts]
    whole = _reported(facts, fiscal_end)
    have = sum(max(a, 0.0) for _, a in amounts.values())
    if whole and have > 1.1 * whole:                 # Occidental: its term loan is tagged with the 15.0bn borrowed and the 1.3bn left
        for tag, end, mem, val in facts:
            k, v = _instrument(mem), _num(val)
            if k in amounts and end == fiscal_end and tag in AMOUNT_TAGS and v and v > 0 and v / 1000.0 < amounts[k][1] and \
                    any(abs(have - amounts[k][1] + v / 1000.0 - t) <= 0.01 * t for t in _whole_debt(facts, fiscal_end)):
                amounts[k] = (0, v / 1000.0)
                return
    size = sum(amounts[k][1] for k in face)
    if whole and face and len(amounts) - len(face) >= 5 and have > 1.05 * whole and abs(have - size - whole) < 0.5 * abs(have - whole):
        for k in face:
            del amounts[k]


def _fill(facts: list, fiscal_end: str, amounts: dict, coupons: dict) -> dict:
    """{member: $000s} the year-end list is missing, taken only when it then adds up to the filing's own total.
    Cleveland-Cliffs dates three bonds' year-end amounts a year early (their coupons are dated right), and its drawn
    bank facility is tagged only "Revolving Credit Facility", a name that usually means a kind of debt."""
    totals = _whole_debt(facts, fiscal_end) or [t for t in [_reported(facts, fiscal_end)] if t]
    have = sum(max(a, 0.0) for _, a in amounts.values())
    if not totals or any(abs(have - t) <= 0.001 * t for t in totals):
        return {}
    late, loose = {}, {}
    for tag, end, mem, val in facts:
        v = _num(val) if tag in AMOUNT_TAGS else None
        if not v or v <= 0 or any(SKIP.search(m.split(":")[-1]) for m in mem):
            continue
        ins = _instrument(mem)
        if ins is None:
            g = next((m.split(":")[-1] for m in mem if re.match(
                r"(RevolvingCreditFacility|LineOfCredit|SecuredDebt|UnsecuredDebt|SeniorNotes|CommercialPaper)Member$", m.split(":")[-1])),
                None)
            if g and end == fiscal_end and tag in ("LineOfCredit", "LongTermLineOfCredit", "LongTermDebt", "NotesAndLoansPayable",
                                                     "DebtInstrumentCarryingAmount"):
                loose.setdefault(g, set()).add(v / 1000.0)
        elif ins not in amounts and coupons.get(ins, ("",))[0] == fiscal_end:
            late.setdefault(ins, set()).add(v / 1000.0)
    if any(REVOLVER.search(readable(i)) for i in amounts):
        loose = {}                                           # the facility has a name of its own in the list
    names = [*late, *loose]
    if not names or len(names) > 8:
        return {}
    ways = [sorted(late[n]) + [0.0] if n in late else sorted(loose[n]) + [0.0] for n in names]
    if math.prod(len(w) for w in ways) > 20000:
        return {}
    combos = [w for w in itertools.product(*ways) if any(w)]
    hits = [w for w in combos if any(abs(have + sum(w) - t) <= 1.0 for t in totals)]
    if not hits:                                             # Newell's list leaves out $2mm of "other debt"
        hits = [w for w in combos if any(abs(have + sum(w) - t) <= 0.001 * t for t in totals)]
    if not hits and have < 0.9 * max(totals) and len(combos) == 1:       # Charles River: its revolver, and $1mm of leases left out
        hits = [w for w in combos if 0.96 * max(totals) <= have + sum(w) <= 1.01 * max(totals)]
    if len(hits) != 1:                                       # none, or more than one way: don't guess
        return {}
    return {n: v for n, v in zip(names, hits[0]) if v}


def _num(v: str) -> Optional[float]:
    try:
        return float(v)
    except ValueError:
        return None


def _once(items: list) -> tuple:
    """(instruments, those left out): debt tagged under two names is counted once. Builders FirstSource tags each bond
    with and without its month; Performance Food its ABL as "credit agreement" too; United Rentals and TransDigm a
    total next to its parts ("term loans" beside each tranche)."""
    out, dropped = list(items), []

    def near(a, b, tol):
        return abs(a - b) <= tol * max(a, b)

    def known(i):                                     # how much the file says about it
        return (i.coupon is not None or i.spread is not None, i.due is not None, -len(i.member))
    for i in sorted(items, key=known):
        for k in out:
            if k is i or k.floating != i.floating or not near(k.amount, i.amount, 0.001 if i.floating else 0.005):
                continue
            if i.floating and i.amount % 1000 == 0 and _due(i.member) != _due(k.member):
                continue                              # two loans of the same round size
            same_rate = i.coupon == k.coupon if not i.floating else None in (i.spread, k.spread) or i.spread == k.spread
            if same_rate and (i.due == k.due or None in (i.due, k.due)) and known(k) >= known(i) and \
                    (i.coupon is not None or i.floating and not _tranche(i.member)):
                out.remove(i)
                dropped.append(i)
                break
    for i in list(out):                               # a total beside its parts
        if i.floating:
            parts = [k for k in out if k is not i and k.floating]
            if "Credit" not in i.member:
                parts = [k for k in parts if not REVOLVER.search(readable(k.member))]
            total = bool(re.search(r"(TermLoans|CreditFacilities|TermLoanFacilities)(Member)?$", i.member))
        else:
            parts = [k for k in out if k is not i and not k.floating and k.coupon == i.coupon and i.coupon is not None]
            total = i.due is None
        if total and len(parts) > 1 and near(sum(k.amount for k in parts), i.amount, 0.02 if i.floating else 0.003):
            out.remove(i)
            dropped.append(i)
    return out, dropped


def _tranche(member: str) -> bool:
    return bool(re.search(r"Tranche|Loan[A-Z]\d?(Member|Facility|$)|Term[A-Z]\d?Facility|Incremental|Series", member))


def _mixed_up(items: list) -> list:
    """Two bonds whose tags the filer mixed up, told by a stated rate that is another bond's (put right; what was
    done). Wynn's 5 5/8% notes due 2028 and 5 1/8% due 2029 carry each other's names: the rate and the amount belong
    together, so the names are traded back. Macy's 7.375% notes are tagged with its older bond's 7.875%: the rate in
    the name is used."""
    notes = []

    def differs(a, b):
        return a is not None and b is not None and abs(a - b) > 0.0004
    named = {i.member: _name_rate(i.member) for i in items}
    odd = [i for i in items if i.source == "its stated rate" and differs(i.coupon, named[i.member])]
    for i in list(odd):
        if i not in odd:
            continue
        twin = next((k for k in odd if k is not i and not differs(k.coupon, named[i.member])
                     and not differs(i.coupon, named[k.member])), None)
        if twin is not None:
            i.member, twin.member = twin.member, i.member
            i.due, twin.due = twin.due, i.due
            odd.remove(i)
            odd.remove(twin)
            notes.append(f"The 10-K's data has the names of the {i.coupon:.3%} and {twin.coupon:.3%} notes the wrong "
                         "way round: put right by their rates.")
        elif any(k is not i and named[k.member] is not None and not differs(i.coupon, named[k.member])
                 for k in items):
            notes.append(f"The 10-K's data gives another bond's rate ({i.coupon:.3%}) to {_name(i).split('% ', 1)[-1]}: "
                         f"the rate in its name ({named[i.member]:.3%}) is used.")
            i.coupon, i.source = named[i.member], "the rate in its name"
    return notes


_DUE_CELL = re.compile(rf"^(?:{_MONTH}\s+(?:\d{{1,2}},?\s+)?|\d{{1,2}}/(?:\d{{1,2}}/)?)?(20\d\d)$")
_MONEY_CELL = re.compile(r"^\$?\s*([\d,]+(?:\.\d+)?)$")
FLEET_TABLE = re.compile(r"^(?!non).*\b(vehicle|fleet) (debt|programs?)\b", re.I)


@dataclass
class TableRow:
    """One line of the 10-K's debt table that has a maturity date in it."""
    label: str
    due: int
    amount: Optional[float]           # as printed, at the fiscal year end
    rate: Optional[float]
    fleet: bool


def _table_rows(x: str) -> list:
    """The debt note's tables as the 10-K prints them (their HTML is in the data file): every line with a maturity
    date. Lists of separate drawings ("Issuance date ...") are left out."""
    out, seen = [], set()
    for m in re.finditer(r"<[\w-]+:\w*Debt\w*TextBlock\b[^>]*>([^<]*)<", x):
        for table in re.findall(r"<table.*?</table>", html.unescape(m.group(1)), re.S | re.I):
            rows = []
            for r in re.findall(r"<tr.*?</tr>", table, re.S | re.I):
                cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                         for c in re.findall(r"<t[dh].*?</t[dh]>", r, re.S | re.I)]
                rows.append([c for c in cells if c and c not in ("$", "%", ")", "\u20ac", "\u00a3")])
            head = " ".join(c for r in rows[:4] for c in r)
            if not re.search(r"matur|due date", head, re.I) or re.search(r"issuance date|date of issu|tenor", head, re.I):
                continue
            fleet = False
            for r in rows:
                if len(r) == 1 and re.search(r"debt|program", r[0], re.I) and not _DUE_CELL.match(r[0]):
                    if re.match(r"non[- ]", r[0], re.I):
                        fleet = False
                    elif FLEET_TABLE.search(r[0]):
                        fleet = True
                k = [n for n, c in enumerate(r) if n and _DUE_CELL.match(c)]
                if len(k) != 1 or not re.search(r"[A-Za-z]{3}", r[0]):
                    continue
                amount = next((float(a.group(1).replace(",", "")) for a in map(_MONEY_CELL.match, r[k[0] + 1:]) if a),
                              None)
                label = re.sub(r"\s*\((?:\w|\d{1,2})\)", "", r[0]).strip()
                rate = re.search(r"(\d{1,2}\.\d{1,4})\s?%", " ".join([label] + r[1:k[0]]))
                row = TableRow(label, int(_DUE_CELL.match(r[k[0]]).group(2)), amount,
                               float(rate.group(1)) / 100 if rate else None,
                               fleet or bool(re.search(r"\bhvf\b|^vehicle (debt|notes?)", label, re.I)))
                key = (row.label, row.due, row.amount)
                if key not in seen:
                    seen.add(key)
                    out.append(row)
    return out


_FRACTIONS = {"\u215b": .125, "\u00bc": .25, "\u215c": .375, "\u00bd": .5, "\u215d": .625, "\u00be": .75, "\u215e": .875}
_SAID_DUE = re.compile(r"(?<![\d.])(\d{1,2})(?:(\.\d{1,4})| ?([\u215b\u00bc\u215c\u00bd\u215d\u00be\u215e])| (\d)/(\d))?\s?% (?:[\w\-]+ ){0,6}?"
                       r"(?:Notes|Debentures|Bonds)[^.;%]{0,30}? due (?:in )?(?:" + _MONTH + r" )?(?:\d{1,2}, ?)?(20\d\d)(?! ?(?:-|to|through|and) ?20)", re.I)


def _dues_said(st: Stack, x: str) -> None:
    """A bond's due year from the debt note's own words, when its data has only the rate (Lamar: "3 3/4% Senior Notes due 2028").
    Taken only when that rate goes with one year alone."""
    need = [i for i in st.instruments if i.due is None and i.coupon is not None and not i.floating]
    if not need:
        return
    said = {}
    for m in re.finditer(r"<[\w-]+:\w*(?:Debt|Notes|Borrowing|Financing)\w*TextBlock\b[^>]*>([^<]*)<", x):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(m.group(1)))))
        for r in _SAID_DUE.finditer(text):
            rate = int(r.group(1)) + (float(r.group(2)) if r.group(2) else _FRACTIONS[r.group(3)] if r.group(3) else
                                      int(r.group(4)) / int(r.group(5)) if r.group(4) and int(r.group(5)) else 0.0)
            said.setdefault(round(rate, 4), set()).add(int(r.groups()[-1]))
    for i in need:
        years = {y for r, ys in said.items() if abs(r / 100 - i.coupon) < 0.00006 for y in ys if not _past(y, st.fiscal_end)}
        if len(years) == 1 and sum(k.coupon == i.coupon for k in st.instruments) == 1:
            i.due = years.pop()
            if not re.search(rf"\b{i.due}\b", i.name):
                i.name += f" Due {i.due}"


_RANK = re.compile(r"(?<![\d.])(\d{1,2})(?:(\.\d{1,4})| ?([\u215b\u00bc\u215c\u00bd\u215d\u00be\u215e])|[ -](\d)/(\d))?\s?%([^.;%$]{0,110}?)\b(?:Notes|Debentures|Bonds)"
                   r"([^.;%$]{0,40}?) (?:due|maturing)\b[^.;%$]{0,25}?(20\d\d)", re.I)


_BANK = r"(?:revolv\w+|credit (?:facility|agreement)|term loans?)"
_OPEN_BANK = re.compile(r"\bunsecured,? (?:(?!to\b|the\b|and\b|notes\b)[\w$.,-]+ ){0,5}?" + _BANK, re.I)
_SECURED_BANK = re.compile(r"(?<!un)(?<!un-)\bsecured,? (?:[\w$.,-]+ ){0,5}?" + _BANK + r"|(?:credit (?:facility|agreement|facilities)|term loans?|"
                           r"revolver|loans)[^.]{0,120}?(?<!un)\bsecured by|first[- ]lien (?:\w+ ){0,3}(?:term|revolv|credit)|asset[- ]based|"
                           r"borrowing base|\bABL\b", re.I)


def _banks_said(st: Stack, x: str) -> None:
    """Bank loans are nearly always secured in high yield. Not when the debt note says "unsecured revolving credit facility" and
    never speaks of a secured one (Mohawk, Murphy Oil); when it mostly does, only the revolver is taken as unsecured (HCA)."""
    text = " ".join(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(m.group(1))))) for m in re.finditer(
        r"<[\w-]+:\w*(?:Debt|Notes|Borrowing|Financing|Credit)\w*TextBlock\b[^>]*>([^<]*)<", x))
    open_, shut = len(_OPEN_BANK.findall(text)), len(_SECURED_BANK.findall(text))
    if not open_ or shut and (open_ < 3 or open_ < shut):
        return
    st.revolver_secured = False
    for i in st.instruments:
        if i.secured is None and (REVOLVER.search(i.name) or not shut and (i.floating or re.search(r"\bloans?\b|credit (facility|"
                                                                                                r"agreement)", i.name, re.I))):
            i.secured = False


def _ranks_said(st: Stack, facts: list, x: str) -> None:
    """Whether each bond is secured, from the filing: the kind of debt tagged beside it, or the debt note's own words. Gray
    Television's data says "Notes 2029" for its "10.5% senior secured first lien notes due 2029"."""
    tagged = {}
    for _, _, mem, _ in facts:
        kinds = {v.split(":")[-1] for v in mem} & {"SecuredDebtMember", "UnsecuredDebtMember"}
        if len(kinds) == 1:
            ins = _instrument([v for v in mem if v.split(":")[-1] not in kinds])
            if ins:
                tagged.setdefault(ins, set()).update(kinds)
    said = {}
    for m in re.finditer(r"<[\w-]+:\w*(?:Debt|Notes|Borrowing|Financing)\w*TextBlock\b[^>]*>([^<]*)<", x):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(m.group(1)))))
        for r in _RANK.finditer(text):
            rate = int(r.group(1)) + (float(r.group(2)) if r.group(2) else _FRACTIONS[r.group(3)] if r.group(3) else
                                      int(r.group(4)) / int(r.group(5)) if r.group(4) and int(r.group(5)) else 0.0)
            words = f"{r.group(6)} {r.group(7)}"
            kind = "un" if re.search(r"\bunsecured\b", words, re.I) else \
                "second" if re.search(r"\b(second|2nd)[- ](lien|priority)", words, re.I) else \
                "yes" if re.search(r"\bsecured\b|\bfirst[- ](lien|priority)|\bmortgage\b", words, re.I) else ""
            if kind:
                said.setdefault((round(rate, 4), int(r.group(8))), set()).add(kind)
    for i in st.instruments:
        kinds = {k for (rate, due), ks in said.items() if i.coupon is not None and due == i.due and
                 abs(rate / 100 - (i.first_coupon or i.coupon)) < 0.00006 for k in ks}
        if "un" in kinds and len(kinds) > 1:                 # it says both (an exchange, a guarantee): not settled
            kinds = set()
        if kinds:
            i.secured, i.second_lien = kinds != {"un"}, "second" in kinds
        elif len(tagged.get(i.member, ())) == 1:
            i.secured = tagged[i.member] == {"SecuredDebtMember"}
        if i.second_lien and not re.search(r"second|2nd|2L", i.name, re.I):
            i.name += " (second lien)"


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _from_table(st: Stack, rows: list) -> None:
    """Due years from the debt table's own maturity column: the name in the data can be older than the loan's terms
    (Avis's "DueAugust2027" term loan now runs to July 2032). A line is matched by its amount and rate, or by its rate
    alone when only one bond has it; anything unclear is left as it was."""
    def same_rate(i, r):
        return i.coupon is None or r.rate is None or i.floating or abs(i.coupon - r.rate) < 0.0006

    def same_amount(i, r):
        return r.amount is not None and any(abs(r.amount * k - i.amount) <= 0.6 * k for k in (1000.0, 1.0))
    for i in list(st.instruments):
        hits = [r for r in rows if same_amount(i, r) and same_rate(i, r)]
        if not hits and i.coupon is not None and not i.floating and \
                sum(k.coupon == i.coupon for k in st.instruments) == 1:
            hits = [r for r in rows if r.rate is not None and abs(r.rate - i.coupon) < 0.00006]
        if not hits and i.due is None:                        # by its name (Caesars: "CEI Term Loan B", its amount net of costs)
            hits = [r for r in rows if not r.fleet and _plain(r.label) == _plain(readable(i.member))]
        if i.due is not None and not i.floating:              # a year already known needs the rate to match as well
            hits = [r for r in hits if r.rate is not None and i.coupon is not None]
        if len({r.due for r in hits}) != 1:
            continue
        if all(r.fleet for r in hits):
            st.instruments.remove(i)
            st.fleet.append(i)
            continue
        due = hits[0].due
        if i.due != due and not _past(due, st.fiscal_end):
            if i.due is not None:
                st.notes.append(f"{i.name}: due {due} in the 10-K's debt table (its name in the data says {i.due}).")
                i.name = re.sub(rf"\s*\bDue\b(?:\s+[A-Z][a-z]+)?\s+{i.due}\b", f" Due {due}", i.name)
            elif not re.search(r"\b20\d\d\b", i.name):
                i.name += f" Due {due}"
            i.due = due


NOT_DOLLARS = re.compile(r"\b(euros?|sterling|GBP|UK|australian|canadian|yen|swiss)\b", re.I)    # not over SOFR


def _own_margin(st: Stack, facts: list) -> None:
    """A loan's margin tagged on the loan itself, with no index named beside it: taken as over SOFR (the newest one)."""
    for i in st.instruments:
        if not i.floating or i.spread is not None or NOT_DOLLARS.search(i.name):
            continue
        got = [(end or "", _num(val)) for tag, end, mem, val in facts
               if tag == "DebtInstrumentBasisSpreadOnVariableRate1" and i.member in [v.split(":")[-1] for v in mem]
               and not any(OTHER_INDEX.search(v) or re.search(r"Minimum|Maximum|Floor|Adjust", v, re.I) for v in mem)]
        got = [g for g in got if g[1] is not None and 0.005 <= g[1] < 0.15 and g[0] <= st.fiscal_end]
        newest = {v for e, v in got if e == max(g[0] for g in got)} if got else set()
        if len(newest) == 1:
            i.spread, i.source = newest.pop(), "the loan's margin in the 10-K (over SOFR: no other index is named)"


def _fill_from_table(st: Stack, rows: list) -> None:
    """Adds the company's own bonds and loans that only the debt table shows (Hertz tags two of its ten). Only when the
    tagged ones come to clearly less than the table, and one of them is in it to tell thousands from millions."""
    own = [r for r in rows if not r.fleet and r.amount]
    hits = [(i, r, k) for i in st.instruments for r in own for k in (1000.0, 1.0)
            if r.due == i.due and r.due is not None and abs(r.amount * k - i.amount) <= 0.25 * i.amount]
    units = {k for _, _, k in hits}
    if len(units) != 1:
        return
    k, seen = units.pop(), [r for _, r, _ in hits]
    if st.total() > 0.6 * k * sum(r.amount for r in own):
        return
    added = [r for r in own if r not in seen and not _past(r.due, st.fiscal_end)]
    for r in added:
        loan = bool(re.search(r"\b(loan|RCF|revolv\w*|facility)\b", r.label, re.I))
        st.instruments.append(Instrument("table:" + r.label, r.label if re.search(r"\b20\d\d\b", r.label) else
                                         f"{r.label} Due {r.due}", r.amount * k, coupon=None if loan else r.rate,
                                         floating=loan, due=r.due, source="the 10-K's debt table"))
    if added:
        st.notes.append("Not tagged one by one, so read from the 10-K's debt table: " +
                        ", ".join(r.label for r in added) + ".")


FLEET_MEMBER = re.compile(r"vehicle|fleet|rental ?car|\bhvf|repurchase", re.I)


def _drop_subtotals(st: Stack, facts: list) -> None:
    """Takes out lines that are sums of other lines: ones with no rate and no due year whose removal, in one way
    only, makes the list equal the filing's own total for all its debt. NRG tags "Recourse Debt" 21,337mm and
    "Lightning Debt" 1,715mm next to the 26 bonds and loans in them, which doubled its debt."""
    def bare(i):
        return i.coupon is None and i.due is None and (not i.floating or i.spread is None)
    gone = []
    named = [i for i in st.instruments if i.coupon is not None and i.due is not None]
    for i in [i for i in st.instruments if bare(i) and re.search(r"Ranging|Various|Maturing20|Maturity20", in_digits(i.member))
              and re.search(r"Note", i.member)]:
        for k in [k for k in st.instruments if k is not i and bare(k) and k.amount > i.amount and re.search(r"Note", k.member)]:
            if any(abs(i.amount + j.amount - k.amount) <= 0.0005 * k.amount for j in st.instruments if j not in (i, k)):
                st.instruments.remove(k)             # HCA: all its notes 43.70bn = 43.25bn of notes + 0.45bn of debentures
                gone.append(k)
        inside = sum(k.amount for k in named)
        if 0 < inside < 0.5 * i.amount:              # and the few named bonds are inside that line
            i.amount -= inside
            i.name = "Other " + i.name
            named = []
    for i in [i for i in st.instruments if bare(i)]:         # "Tax exempt bonds" beside each tax-exempt bond
        word = re.sub(r"(Bonds?|Notes?|Debt|Loans?)?(Member)?$", "", i.member).lower()
        parts = [k for k in st.instruments if k is not i and len(word) > 5 and word in k.member.lower()]
        if len(parts) > 1 and abs(sum(k.amount for k in parts) - i.amount) <= 0.005 * i.amount:
            st.instruments.remove(i)
            gone.append(i)
    for i in [i for i in st.instruments if i.coupon is None and i.due is None and not REVOLVER.search(readable(i.member))]:
        rest, hit = [k for k in st.instruments if k is not i], False      # the lines printed one after another above it:
        for a in range(len(rest)):                                        # Uniti's "ABS Notes" 839mm is its six ABS notes
            run = 0.0
            for b in range(a, len(rest)):
                if bare(rest[b]):
                    break
                run += rest[b].amount
                if run > 1.001 * i.amount:
                    break
                hit = hit or b - a >= 2 and abs(run - i.amount) <= 0.0005 * i.amount
        if hit:
            st.instruments.remove(i)
            gone.append(i)
    kinds = [i for i in st.instruments if bare(i) and re.search(r"(Fixed|Variable|Floating)Rate\w*Debt|(Debt|Borrowings)\w*(Fixed|Variable|Floating)Rate",
                                                                i.member)]
    others = [i for i in st.instruments if i not in kinds]
    if len(others) > 1 and sum(i.amount for i in others) > 0.6 * sum(i.amount for i in kinds):
        drop = kinds                                         # Goodyear: all its debt again, split by kind of rate
    else:                                                    # Royal Caribbean: its two loans are the variable-rate total, and
        drop = [i for i in kinds if len(others) > 1 and                          # its bonds are only in the fixed-rate one
                abs(sum(k.amount for k in others) - i.amount) <= 0.002 * i.amount]
    if drop:
        for i in drop:
            st.instruments.remove(i)
            gone.append(i)
    whole = sum(i.amount for i in st.instruments)
    totals = [t for t in _whole_debt(facts, st.fiscal_end) if t >= 0.3 * whole]
    odd = [i for i in st.instruments if bare(i)]
    if totals and 0 < len(odd) <= 10 and not any(abs(whole - t) <= 0.002 * t for t in totals):
        ways = [w for n in range(1, len(odd) + 1) for w in itertools.combinations(odd, n)
                if any(abs(whole - sum(i.amount for i in w) - t) <= 0.001 * t for t in totals)]
        if len(ways) == 1:
            for i in ways[0]:
                st.instruments.remove(i)
                gone.append(i)
    if gone:
        st.notes.append("Totals of other lines in the list, so not counted again: " +
                        ", ".join(i.name for i in gone) + ".")


def _company_only(st: Stack, facts: list) -> None:
    """Takes out what isn't one of the company's own bonds or loans: a subtotal of the others (Avis tags "Debt
    Insturments" 6,129mm next to its nine bonds and loans), and debt of its vehicle programs (secured by the cars)."""
    def bare(i):
        return i.coupon is None and not i.floating and i.due is None
    known = [i for i in st.instruments if not bare(i)]
    whole = sum(i.amount for i in known)
    for i in [i for i in st.instruments if bare(i)]:
        if len(known) > 2 and whole <= i.amount <= 1.02 * whole:
            st.instruments.remove(i)
            st.notes.append(f"{i.name} is the total of the others, so it isn't counted.")
    program = any(re.search(r"VehicleProgram|VehicleDebt", tag) or any(re.search(r"VehicleProgram|VehicleDebt", v)
                  for v in mem) for tag, _, mem, _ in facts)
    if not program:
        return
    owned = sum(i.amount for i in known)
    for i in list(st.instruments):
        name = readable(i.member)
        if (bare(i) or re.match(r"HVF", name)) and (FLEET_MEMBER.search(name) or len(known) > 2 and i.amount > 0.1 * owned):
            st.instruments.remove(i)
            st.fleet.append(i)
    if st.fleet:
        st.notes.append("Debt of the vehicle programs, secured by the cars, so left out of the company's own debt: " +
                        ", ".join(i.name for i in st.fleet) + ".")


def _newest(dated: list) -> list:
    """The values of the latest date only: an amended loan's old margin is still in the file."""
    last = max((d for d, _ in dated), default="")
    return [v for d, v in dated if d == last]


def _schedule_dues(st: Stack, schedule: dict) -> None:
    """Due years for loans that have none: the 10-K's repayment schedule, less the debt whose year is known, leaves
    one year with what the loans add up to (Sabre: $833mm left in 2029, four term loans of $846mm that repay 1% a
    year first). Nothing is guessed when no single year fits."""
    undated = {}
    for i in st.instruments:
        if i.due is None and i.floating and not REVOLVER.search(i.name) and re.search(r"term.*loan", i.name, re.I):
            undated.setdefault("ecuriti" in i.name or "eceivab" in i.name, []).append(i)
    left = {y: v - sum(i.amount for i in st.instruments if i.due == y) for y, v in schedule.items()}
    for loans in undated.values():
        total = sum(i.amount for i in loans)
        fits = [y for y, v in left.items() if 0.95 * total <= v <= 1.02 * total]
        if len(fits) == 1:
            for i in loans:
                i.due = fits[0]
            left[fits[0]] -= total
            st.notes.append(f"Due in {fits[0]}, from the 10-K's repayment schedule: " +
                            ", ".join(i.name for i in loans) + ".")


_SOLD_TEXT = re.compile(r"\b(?:On|In) " + _MONTH + r"(?: (\d{1,2}))?,? (20\d\d),? (?:the Company|we|our|[A-Z][\w.&' ]{0,60}?)"
                        r"[^.;%]{0,80}?\b(?:issued|sold|completed)\b(?! a notice)(?:[^%;]{0,160}?)(\d{1,2}\.\d{1,3})% ?"
                        r"[^.;%]{0,120}?\b(?:due|maturing)\b[^.;%\d]{0,24}(?:\d{1,2}, )?(20\d\d)")
_SOLD_ENTERED = re.compile(r"\bOn " + _MONTH + r" (\d{1,2}), (20\d\d), (?:we|the Company) (?:entered into an indenture|issued)[^%]{0,260}?"
                           r"\b(?:issu\w+)\b[^%]{0,80}?(\d{1,2}\.\d{1,3})% (20\d\d) [\w ]{0,20}Notes", re.I)
_WERE_SOLD = re.compile(r"(\d{1,2}\.\d{1,3})% (?:(20\d\d) )?(?:[A-Z][\w-]+ ){0,3}Notes(?: due (20\d\d))? were (?:issued|sold) (?:on|in) " +
                        _MONTH + r"(?: (\d{1,2}))?,? (20\d\d)")
_MONTHS = _MONTH.strip("()").split("|")


def _sale_dates(st: Stack, facts: list, x: str) -> None:
    """The day each bond was sold. A bond's face amount is often tagged on that day and not at a quarter's end (Ball's
    5.50% notes: August 2025); else the filing says so ("In May 2025, we issued $600 million of 8.375% notes due 2032").
    A day less than three years before the bond is due is a buyback or an exchange, not its sale."""
    by = {}
    for tag, end, mem, val in facts:
        if tag != "DebtInstrumentFaceAmount" or not end or end[5:] in ("03-31", "06-30", "09-30", "12-31") or \
                end > st.fiscal_end or not _num(val):
            continue
        ins = _instrument(mem)
        if ins:
            by.setdefault(ins, []).append((end, _num(val) / 1000.0))
    for i in st.instruments:
        days = [d for d, amt in by.get(i.member, []) if amt >= 0.5 * i.amount and i.due and i.due - int(d[:4]) >= 3]
        if days:
            i.sold = min(days)
    missing = [i for i in st.instruments if not i.sold and i.coupon and i.due and not i.floating]
    if not missing:
        return
    said = {}
    for block in re.finditer(r"<[\w-]+:\w*(?:Debt|Borrowing|Note)\w*TextBlock\b[^>]*>([^<]*)<", x):
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(block.group(1)))))
        for m in _SOLD_TEXT.finditer(text):
            month = _MONTHS.index(m.group(1)) + 1
            day = f"{m.group(3)}-{month:02d}-{int(m.group(2) or 28):02d}"
            if day <= st.fiscal_end and int(m.group(5)) - int(m.group(3)) >= 3:
                said.setdefault((round(float(m.group(4)) / 100, 5), int(m.group(5))), []).append(day)
        for m in _SOLD_ENTERED.finditer(text):
            day = f"{m.group(3)}-{_MONTHS.index(m.group(1).capitalize()) + 1:02d}-{int(m.group(2)):02d}"
            said.setdefault((round(float(m.group(4)) / 100, 5), int(m.group(5))), []).append(day)
        for m in _WERE_SOLD.finditer(text):
            rate, due = round(float(m.group(1)) / 100, 5), m.group(2) or m.group(3)
            same = [i for i in missing if round(i.first_coupon or i.coupon, 5) == rate]
            due = int(due) if due else same[0].due if len(same) == 1 else None      # one bond with this coupon
            if due:
                said.setdefault((rate, due), []).append(
                    f"{m.group(6)}-{_MONTHS.index(m.group(4)) + 1:02d}-{int(m.group(5) or 28):02d}")
    for i in missing:
        days = said.get((round(i.first_coupon or i.coupon, 5), i.due))
        if days:
            i.sold = min(days)


MAX_STEP = 0.02                       # the usual most a coupon can rise after rating cuts: 1% for each of two agencies


def _raised_coupons(st: Stack, facts: list, x: str) -> None:
    """Notes whose coupon rises when the rating is cut, once the filing says the rise has reached its limit: today's
    coupon is the first one plus 2.00%, the limit in nearly every such clause (0.25% a notch, four notches, two
    agencies). Newell's 5.375% notes pay 7.375%. Which notes: the only ones that add up to the amount tagged."""
    steps = [(end, _num(v)) for tag, end, mem, v in facts if end and end <= st.fiscal_end and
             int(st.fiscal_end[:4]) - int(end[:4]) <= 1 and re.search(r"SubjectToInterestRateAdjustment$", tag) and _num(v)]
    st.stepped = max(v for e, v in steps if e == max(e for e, _ in steps)) / 1000.0 if steps else 0.0
    if not st.stepped or not re.search(r"reached the maximum[^.]{0,80}(?:bonds|notes|indenture|adjustment)",
                                       re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(x))), re.I):
        return
    bonds = [i for i in st.instruments if i.coupon and not i.floating]
    ways = [w for n in range(1, min(len(bonds), 6) + 1) for w in itertools.combinations(bonds, n)
            if abs(sum(i.amount for i in w) - st.stepped) <= 0.01 * st.stepped] if len(bonds) <= 14 else []
    if len(ways) != 1:
        return
    for i in ways[0]:
        i.first_coupon, i.coupon = i.coupon, i.coupon + MAX_STEP
        i.source = (f"sold at {i.first_coupon:.3%}, plus 2.00%: the filing says rating cuts have raised it to its limit, "
                    "which is nearly always 2.00%. Check it against the bond's page on FINRA or Bloomberg")
    st.notes.append("Raised by rating cuts to their limit (first coupon + 2.00%): " + ", ".join(i.name for i in ways[0]) + ".")


def parse(x: str, fiscal_end: str, acc: str = "", labels: str = "") -> Stack:
    facts = _facts(x)
    said = _labels(labels) if labels else {}
    st = Stack(fiscal_end, acc)
    st.revolvers = _revolver_sizes(facts, fiscal_end)
    st.revolver_size = max((v for _, v in st.revolvers.values()), default=None)
    st.revolver_usable = _revolver_usable(facts, fiscal_end)
    st.leases_in_debt = any(re.match(r"(FinanceLeaseLiability|CapitalLeaseObligations)\w*StatementOfFinancialPosition", tag) and
                            re.search(r"#\w*(Debt|Borrowings)", val) for tag, _, _, val in facts)
    amounts, coupons, spreads, dues, rev_spreads, loan_spreads = {}, {}, {}, {}, [], []
    months = {}                                      # the month each is due, when the day is tagged
    plain, parents, schedule = {}, {}, {}
    # (date, instrument) with a base rate spelled out: "the Fed funds rate + 0.50% or one-month SOFR + 1.00%"
    base_parts = {(end, _instrument(mem)) for tag, end, mem, val in facts
                  if tag.startswith("DebtInstrumentBasisSpread") and "FederalFunds" in " ".join(mem)}
    for tag, end, mem, val in facts:
        names = [v.split(":")[-1] for v in mem]
        if tag in SCHEDULE and not mem and end == fiscal_end and _num(val) is not None:
            schedule[int(fiscal_end[:4]) + 1 + SCHEDULE.index(tag)] = _num(val) / 1000.0
            continue
        if tag in ("DebtInstrumentBasisSpreadOnVariableRate1", "LineOfCreditFacilityInterestRateDuringPeriod"):
            v = _num(val)
            sofr = any(SOFR.search(n) for n in names)
            if v is None or not 0.005 <= v < 0.15 or any(NOT_MARGIN.search(n) for n in names) or (end or "") > fiscal_end:
                continue
            ins = _instrument([n for n in mem if not re.search(r"Minimum|Maximum|Utilization|Level|Tier|Grid|Range",
                                                                  n, re.I)])
            if sofr and (any(OTHER_INDEX.search(n) for n in names) or v == 0.01 and (end, ins) in base_parts):
                continue                              # a piece of the base rate's definition, not the loan's margin
            joined = " ".join(names)
            of_revolver = bool(REVOLVER.search(readable(joined))) and \
                not (re.search(r"TermLoan", joined) and not re.search(r"Revolv", joined))
            if not sofr:                              # Sabre's 10-Q gives each loan's margin without naming SOFR
                if ins and 0.005 <= v <= 0.065 and end == fiscal_end and tag.startswith("DebtInstrument") and \
                        not any(OTHER_INDEX.search(n) for n in names):
                    plain.setdefault(ins, []).append(v)
                    if of_revolver:
                        plain.setdefault("", []).append(v)
                continue
            if ins:
                spreads.setdefault(ins, []).append((end or "", v))
            if of_revolver:
                rev_spreads.append((end or "", v))
            elif re.search(r"TermLoan|Term Loan|TL", joined):
                loan_spreads.append((end or "", v))
            continue
        ins = _instrument(mem)
        if ins is None:
            continue
        if tag == "DebtInstrumentInterestRateStatedPercentage":
            v = _num(val)
            if v is not None and 0 < v < 0.25:
                coupons[ins] = (end or "", v) if end and end >= coupons.get(ins, ("", 0))[0] else coupons.get(ins, (end or "", v))
        elif tag == "DebtInstrumentMaturityDate" and re.match(r"\d{4}", val):
            if (end or "") >= dues.get(ins, ("", 0))[0]:      # a replaced loan's old date is in the file too
                dues[ins] = (end or "", int(val[:4]))
                months[ins] = int(val[5:7]) if re.match(r"\d{4}-\d{2}", val) else None
        elif tag in AMOUNT_TAGS and end == fiscal_end:
            v = _num(val)
            if v is None:
                continue
            rank = AMOUNT_TAGS.index(tag) + (100 if any(ISSUER.search(n) for n in names) else 0)
            if ins not in amounts or rank < amounts[ins][0]:
                amounts[ins] = (rank, v / 1000.0)
                parents[ins] = next((n for n in names if n != ins and re.search(r"Securiti[sz]ation|Receivable", n)), "")
    for ins, v in _carried(facts, fiscal_end, amounts).items():
        amounts[ins] = (0, v)
    spreads = {k: _newest(v) for k, v in spreads.items()}
    for k, v in plain.items():
        if k:
            spreads.setdefault(k, v)
    rev_spreads = _newest(rev_spreads) or plain.get("", [])
    loan_spreads = _newest(loan_spreads)
    _not_owed(facts, fiscal_end, amounts)
    filled = _fill(facts, fiscal_end, amounts, coupons)
    amounts.update({k: (0, v) for k, v in filled.items()})
    gone = []
    for ins, (_, amt) in amounts.items():
        if amt <= 0 or LETTERS.search(readable(ins)):
            continue
        i = Instrument(ins, "", amt, due=dues[ins][1] if ins in dues else _due(ins),
                       due_month=months.get(ins) if ins in dues else None)
        if i.due is not None and _past(i.due, fiscal_end):
            if not FLOATING.search(readable(ins)):       # a bond already repaid: the file still gives its first size
                gone.append(i)                           # (WESCO's 7.125% notes due 2025)
                continue
            i.due = None                                 # a loan whose old date is still in the file
        if i.due is None:
            i.due = _label_due(said.get(ins, []), fiscal_end) or _note_year(ins, fiscal_end)
        own_margin = ins in spreads and FLOATING.search(readable(ins)) and _name_rate(ins) is None
        if ins in coupons and not own_margin:            # a loan's stated rate is today's SOFR + its margin (XPO: 5.19%)
            i.coupon, i.source = coupons[ins][1], "its stated rate"
            if i.coupon <= 0.035 and re.search(r"TermLoan[A-C]?\d?(Facility)?Member$", ins) and not re.search(r"Euro|Yen|Fixed", ins):
                i.floating, i.spread, i.coupon, i.source = True, i.coupon, None, "its margin over SOFR"    # Caesars' 1.25%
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
    st.notes += _mixed_up(st.instruments)
    st.instruments, dropped = _once(st.instruments)
    if gone:
        st.notes.append("Due before the year end, so left out: " + ", ".join(_name(i) for i in gone) + ".")
    if dropped:
        st.notes.append("Tagged twice in the 10-K's data, counted once: " + ", ".join(_name(i) for i in dropped) + ".")
    for i in st.instruments:
        i.name = _name(i)
        if i.member in filled and re.match(r"(SecuredDebt|LineOfCredit)Member$", i.member.split(":")[-1]) and i.coupon is None:
            i.floating = True                        # (PTC: its term loan is only "Secured Debt", drawn on a line of credit)
        if i.member in filled and i.floating and said.get(i.member):       # "ABL Facility", not a kind of debt
            i.name = re.sub(r"\s*\[Member\]$", "", said[i.member][0]) or i.name
        if i.name == "Term Loan" and parents.get(i.member):
            i.name = "Securitization Term Loan" if "ecuriti" in parents[i.member] else "Receivables Term Loan"
    if any(i.member in filled for i in st.instruments):
        st.notes.append("The 10-K's data doesn't date these amounts at the year end, or names them only by kind; with "
                        "them the list adds up to its own debt total: " +
                        ", ".join(i.name for i in st.instruments if i.member in filled) + ".")
    _from_table(st, _table_rows(x))
    _own_margin(st, facts)
    _company_only(st, facts)
    _drop_subtotals(st, facts)
    _fill_from_table(st, _table_rows(x))
    _dues_said(st, x)
    _schedule_dues(st, schedule)
    _raised_coupons(st, facts, x)
    _sale_dates(st, facts, x)
    st.term_spread = statistics.median(loan_spreads) if loan_spreads else None
    if rev_spreads:
        lo, hi = min(rev_spreads), max(rev_spreads)
        st.revolver_spread = statistics.median(rev_spreads)
        st.revolver_why = (f"SOFR + {st.revolver_spread * 100:.2f}%: the revolver's margin in the 10-K" +
                           (f" (its pricing grid runs {lo * 100:.2f}%–{hi * 100:.2f}%: the middle is used)"
                            if hi > lo else ""))
    _parts_of(st)
    _ranks_said(st, facts, x)
    _banks_said(st, x)
    for i in list(st.instruments):                    # KB Home: "Term Loan" $360mm and "Senior Unsecured Term Loan" $359mm
        if i.name in ("Term Loan", "Term Loans", "Term Loan Facility", "Secured Debt", "Unsecured Debt") and any(
                k is not i and "term loan" in k.name.lower() and k.name != i.name and k.amount and
                abs(k.amount - i.amount) <= 0.01 * i.amount for k in st.instruments):
            st.instruments.remove(i)
    for i in st.instruments:                          # floating loans with no margin of their own
        if i.floating and i.spread is None and re.search(r"Term Loan A\b", i.name) and st.term_spread is None and \
                st.revolver_spread:
            i.spread, i.source = st.revolver_spread, "the revolver's margin: a bank's Term Loan A is priced with it"
        if i.floating and i.spread is None:
            own = st.revolver_spread if REVOLVER.search(i.name) else st.term_spread
            if own is not None:
                i.spread, i.source = own, ("the revolver's margin" if REVOLVER.search(i.name) else
                                           "the term loans' margin")
    return st


def _parts_of(st: Stack) -> None:
    """A bond tagged whole and by its parts: the parts' coupon, and only the whole is counted. Churchill Downs' 2028
    notes ("Due2028", 700mm) have the 4.75% only on "Due2028Existing", 500mm, beside "Due2028Additional", 200mm."""
    for i in [i for i in st.instruments if not i.floating]:
        stem = re.sub(r"Member$", "", i.member)
        parts = [k for k in st.instruments if k is not i and k.member.startswith(stem) and k.due == i.due and not k.floating]
        rates = {k.coupon for k in parts if k.coupon is not None}
        if not parts or len(rates) > 1 or (rates and i.coupon is not None and i.coupon not in rates) or \
                abs(sum(k.amount for k in parts) - i.amount) > 0.01 * i.amount:
            continue
        if i.coupon is None and rates:
            i.coupon, i.source = rates.pop(), "the stated rate of its parts"
            i.name = _name(i)
        for k in parts:
            i.sold = i.sold or k.sold
            st.instruments.remove(k)


def read(cik, fetch: bool = True, cache: Path = ss.CACHE) -> Optional[Stack]:
    """The latest 10-K's debt, or that of a newer 10-Q (its .annual is then the 10-K's). None when the data files
    can't be read."""
    cik = int(cik)
    all_ = ss.filings(cik, fetch, cache)
    k = next((x for x in all_ if x.form in ("10-K", "10-KT")), None)
    if k is None:
        return None
    annual = _read_one(cik, k, fetch, cache)
    if annual is not None:
        annual.where = (cik, fetch, cache)
    q = next((x for x in all_ if x.form == "10-Q" and x.period > k.period), None)
    interim = _read_one(cik, q, fetch, cache) if q is not None else None
    if interim is None or not interim.instruments:
        return annual
    bonds = [sum(i.coupon is not None and i.due is not None for i in s.instruments) if s else 0 for s in (interim, annual)]
    if annual and len(interim.instruments) < len(annual.instruments) and \
            (interim.total() < 0.6 * annual.total() or not bonds[0] and bonds[1]):
        return annual                                # Norwegian Cruise's 10-Q names 4 of its 31 bonds and loans
    interim.form, interim.annual, interim.where = "10-Q", annual, (cik, fetch, cache)
    _fill_from_annual(interim, annual)
    return interim


def past(st: Stack, days: list) -> dict:
    """{fiscal year end: that year's own 10-K debt list} for the days asked for; a year that can't be read is left out."""
    if not st.where:
        return {}
    cik, fetch, cache = st.where
    out = {}
    try:
        for k in ss.filings(cik, fetch, cache):
            if k.form in ("10-K", "10-KT") and k.period[:10] in days and k.period[:10] not in out:
                got = _read_one(cik, k, fetch, cache)
                if got is not None and got.instruments:
                    out[k.period[:10]] = got
    except Exception:                                # noqa: BLE001  (SEC did not answer: those years keep "n.a.")
        pass
    return out


def _fill_from_annual(interim: Stack, annual: Optional[Stack]) -> None:
    """What a 10-Q leaves out about a loan it lists (due year, margin), from the 10-K's entry of the same name."""
    said = {i.member: i for i in annual.instruments} if annual else {}
    for i in interim.instruments:
        k = said.get(i.member)
        if k is None or k.floating != i.floating:
            continue
        if i.due is None and k.due is not None and not _past(k.due, interim.fiscal_end):
            i.due = k.due
        if i.floating and i.spread is None and k.spread is not None:
            i.spread, i.source = k.spread, k.source + ", from the 10-K"
        if not i.floating and i.coupon is None and k.coupon is not None:
            i.coupon, i.source = k.coupon, k.source + ", from the 10-K"
        if not i.floating and k.coupon is None and i.coupon is not None and k.due == i.due:      # and the other way round
            k.coupon, k.source, k.name = i.coupon, i.source + ", from the 10-Q", i.name
        if k.first_coupon is not None and i.first_coupon is None and i.coupon == k.first_coupon:
            i.first_coupon, i.coupon, i.source = k.first_coupon, k.coupon, k.source
        if i.secured is None and k.secured is not None:
            i.secured, i.second_lien = k.secured, k.second_lien
            i.name += " (second lien)" if k.second_lien and "second" not in i.name.lower() else ""
        if k.sold and (not i.sold or k.sold < i.sold):
            i.sold = k.sold
    if annual:                                       # NRG's 10-Q gives only the size of a company it bought: 0.6bn, not 4.6bn
        interim.revolver_size = max((v for _, v in {**annual.revolvers, **interim.revolvers}.values()), default=None)
    if annual and interim.revolver_secured is None:
        interim.revolver_secured = annual.revolver_secured
    for i in interim.instruments:
        if i.secured is None and interim.revolver_secured is False and REVOLVER.search(i.name):
            i.secured = False
    if annual and interim.revolver_spread is None:
        interim.revolver_spread, interim.revolver_why = annual.revolver_spread, annual.revolver_why


def instance(cik: int, f, fetch: bool, cache: Path) -> tuple:
    """(the filing's tagged data file, its label file or ""), or (None, "")."""
    folder = cache / str(f.cik or cik) / f.acc
    idx = ss._get(ss.ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name="index.json"), folder / "index.json", fetch)
    if not idx:
        return None, ""
    try:
        names = [i["name"] for i in json.loads(idx)["directory"]["item"]]
    except (ValueError, KeyError):
        return None, ""
    inst = next((n for n in names if n.endswith("_htm.xml")), None) or \
        next((n for n in names if n.endswith(".xml") and not re.search(r"_(cal|def|lab|pre)\.xml$|FilingSummary|"
                                                                        r"MetaLinks", n)), None)
    if not inst:
        return None, ""
    x = ss._get(ss.ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name=inst), folder / inst, fetch)
    if not x:
        return None, ""
    lab = next((n for n in names if n.endswith("_lab.xml")), None)
    labels = ss._get(ss.ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name=lab), folder / lab, fetch) if lab else None
    return x, labels or ""


def _read_one(cik: int, f, fetch: bool, cache: Path) -> Optional[Stack]:
    x, labels = instance(cik, f, fetch, cache)
    return parse(x, f.period, f.acc, labels) if x else None
