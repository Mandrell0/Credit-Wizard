"""Files the user downloads from VT's subscriptions and uploads to the app (no API key: WRDS and SDC are used through
each person's own login, and their data cannot be fetched by a shared app):

- IBES summary statistics (WRDS > IBES > Summary History, non-EPS: statsum_xepsus): analysts' consensus revenue,
  EBITDA and EBIT by fiscal year, to put next to the model's projections;
- Markit CDS composites (WRDS > Markit > CDS): the company's credit default swap spread, the market's price of its
  default risk;
- SDC Platinum new issues (SDC > New Issues, corporate bonds): yields and spreads of recent comparable bond deals.

Column names differ between exports (WRDS uses short codes, SDC long titles), so each column is found by a list of
names it may carry; the result says which column was used for what, and which ones are missing.
"""
from __future__ import annotations

import io
import re
import statistics
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd


class FileProblem(ValueError):
    """The file cannot be used; the message says why in plain words."""


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def read_table(data: bytes, name: str) -> pd.DataFrame:
    n = name.lower()
    try:
        if n.endswith((".xlsx", ".xls")):
            df = pd.read_excel(io.BytesIO(data))
        else:
            text = data.decode("utf-8-sig", errors="replace")
            sep = "\t" if text.split("\n", 1)[0].count("\t") > text.split("\n", 1)[0].count(",") else ","
            df = pd.read_csv(io.StringIO(text), sep=sep)
    except Exception as e:
        raise FileProblem(f"The file could not be read as a table ({type(e).__name__}). Save it as .csv or .xlsx.")
    df = df.dropna(how="all")
    if df.empty:
        raise FileProblem("The file has no rows.")
    return df


def find(df: pd.DataFrame, names: tuple, contains: tuple = ()) -> Optional[str]:
    """The column whose name is one of `names` (spaces, case and punctuation ignored), else the first whose name
    holds every word of one of `contains`."""
    cols = {_norm(c): c for c in df.columns}
    for n in names:
        if _norm(n) in cols:
            return cols[_norm(n)]
    for words in contains:
        for k, c in cols.items():
            if all(_norm(w) in k for w in words):
                return c
    return None


def _need(df, what: dict) -> dict:
    got = {k: find(df, *v) for k, v in what.items()}
    missing = [k for k, v in got.items() if v is None]
    if missing:
        raise FileProblem("Columns not found: " + ", ".join(missing) + ". The file has: " +
                          ", ".join(map(str, df.columns[:25])) + ".")
    return got


def _num(v) -> Optional[float]:
    try:
        if isinstance(v, str):
            v = v.replace(",", "").replace("%", "").replace("$", "").strip()
        x = float(v)
        return None if x != x else x
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ IBES

IBES_MEASURES = {"SAL": "Revenue", "EBT": "EBITDA", "EBD": "EBITDA", "EBI": "EBIT"}


@dataclass
class Consensus:
    median: float              # $ millions
    mean: Optional[float]
    analysts: Optional[int]
    as_of: str                 # IBES statistical period (the day the consensus was taken)
    low: Optional[float] = None
    high: Optional[float] = None


@dataclass
class IbesFile:
    company: str
    values: dict = field(default_factory=dict)      # {"Revenue": {2027: Consensus}}
    columns: dict = field(default_factory=dict)


def read_ibes(df: pd.DataFrame) -> IbesFile:
    c = _need(df, {"measure": (("measure",), ()),
                   "fiscal period end": (("fpedats", "fiscal period end date", "forecast period end date"),
                                         (("fiscal", "end"), ("period", "end"))),
                   "consensus": (("medest", "median estimate", "meanest", "mean estimate"),
                                 (("median",), ("mean",)))})
    c.update({"mean": find(df, ("meanest", "mean estimate")), "analysts": find(df, ("numest", "number of estimates"),
                                                                            (("num", "est"),)),
              "as of": find(df, ("statpers", "statistical period", "date"), (("stat", "per"),)),
              "low": find(df, ("lowest", "low estimate")), "high": find(df, ("highest", "high estimate")),
              "fiscal period": find(df, ("fiscalp", "fiscal period")),
              "company": find(df, ("cname", "company name", "oftic", "ticker"))})
    out = IbesFile(str(df[c["company"]].dropna().iloc[0]) if c["company"] else "", columns=c)
    best = {}
    for _, r in df.iterrows():
        m = IBES_MEASURES.get(str(r[c["measure"]]).strip().upper())
        if not m:
            continue
        if c["fiscal period"] and str(r[c["fiscal period"]]).strip().upper() not in ("ANN", "", "NAN"):
            continue                                          # annual forecasts only
        end = pd.to_datetime(r[c["fiscal period end"]], errors="coerce")
        med = _num(r[c["consensus"]])
        if pd.isna(end) or med is None:
            continue
        as_of = pd.to_datetime(r[c["as of"]], errors="coerce") if c["as of"] else pd.NaT
        as_of = "" if pd.isna(as_of) else as_of.date().isoformat()
        k = (m, end.year)
        if k not in best or as_of > best[k].as_of:            # the newest consensus for each year
            n = _num(r[c["analysts"]]) if c["analysts"] else None
            best[k] = Consensus(med, _num(r[c["mean"]]) if c["mean"] else None, int(n) if n else None, as_of,
                                _num(r[c["low"]]) if c["low"] else None, _num(r[c["high"]]) if c["high"] else None)
    if not best:
        raise FileProblem("No annual revenue (SAL), EBITDA (EBT) or EBIT (EBI) forecasts in the file. In WRDS, pick "
                          "IBES > Summary History > Summary Statistics (non-EPS), measures SAL, EBT and EBI.")
    for (m, y), v in best.items():
        out.values.setdefault(m, {})[y] = v
    return out


# ------------------------------------------------------------------ Markit CDS

@dataclass
class CdsFile:
    entity: str
    tier: str
    currency: str
    clause: str
    spreads: dict = field(default_factory=dict)     # {"YYYY-MM-DD": 5-year spread in bp}
    recovery: Optional[float] = None                # latest recovery assumption, 0-1
    columns: dict = field(default_factory=dict)

    def latest(self) -> tuple:
        d = max(self.spreads)
        return d, self.spreads[d]


def read_markit(df: pd.DataFrame) -> CdsFile:
    c = _need(df, {"date": (("date", "trade date", "pricing date"), ()),
                   "5-year spread": (("spread5y", "parspread5y", "composite spread 5y", "5y"),
                                     (("spread", "5y"), ("5", "year", "spread")))})
    c.update({"recovery": find(df, ("recovery", "recovery rate", "recovery5y"), (("recovery",),)),
              "tier": find(df, ("tier", "seniority")), "currency": find(df, ("ccy", "currency")),
              "clause": find(df, ("docclause", "doc clause", "restructuring clause")),
              "entity": find(df, ("shortname", "short name", "reference entity", "ticker"))})
    d = df.copy()
    pick = {}
    for col, prefer in (("tier", "SNRFOR"), ("currency", "USD"), ("clause", "XR14")):
        if c[col]:
            vals = d[c[col]].astype(str).str.strip().str.upper()
            choice = prefer if (vals == prefer).any() else vals.value_counts().idxmax()
            d, pick[col] = d[vals == choice], choice           # one contract: the most standard one in the file
    raw = [(pd.to_datetime(r[c["date"]], errors="coerce"), _num(r[c["5-year spread"]])) for _, r in d.iterrows()]
    raw = [(t.date().isoformat(), v) for t, v in raw if not pd.isna(t) and v is not None]
    if not raw:
        raise FileProblem("No dated 5-year spreads in the file.")
    scale = 10000.0 if statistics.median(v for _, v in raw) < 1 else 1.0     # WRDS gives 0.0215 for 215bp
    out = CdsFile(str(d[c["entity"]].dropna().iloc[0]) if c["entity"] else "", pick.get("tier", ""),
                  pick.get("currency", ""), pick.get("clause", ""), {k: v * scale for k, v in raw}, columns=c)
    if c["recovery"]:
        last = d.assign(_t=pd.to_datetime(d[c["date"]], errors="coerce")).sort_values("_t")
        rec = [x for x in (_num(v) for v in last[c["recovery"]]) if x is not None]
        if rec:
            out.recovery = rec[-1] / 100 if rec[-1] > 1 else rec[-1]
    return out


def cds_implied_default(spread_bp: float, recovery: float) -> float:
    """Yearly chance of default the CDS price pays for: spread ÷ (1 − recovery)."""
    return spread_bp / 10000.0 / (1 - recovery)


# ------------------------------------------------------------------ SDC Platinum new issues

@dataclass
class Issue:
    issuer: str
    date: str
    amount_mm: Optional[float]
    coupon: Optional[float]          # %
    maturity: str
    yld: Optional[float]             # offer yield to maturity, %
    spread_bp: Optional[float]       # spread to the Treasury benchmark
    rating: str
    security: str


def read_sdc(df: pd.DataFrame) -> tuple:
    """([Issue], columns used)."""
    c = _need(df, {"issuer": (("issuer", "issuer name", "issuer borrower name", "company name"),
                              (("issuer",), ("borrower",))),
                   "issue date": (("issue date", "dated date", "offer date", "settlement date"),
                                  (("issue", "date"), ("offer", "date")))})
    c.update({"amount": find(df, ("principal amount", "amount", "proceeds"),
                             (("principal", "amt"), ("principal", "amount"), ("amount",), ("proceeds",))),
              "coupon": find(df, ("coupon", "coupon rate"), (("coupon",),)),
              "maturity": find(df, ("maturity", "final maturity", "maturity date"), (("maturity",),)),
              "yield": find(df, ("yield to maturity", "offer ytm", "ytm", "offer yield"),
                            (("yield", "maturity"), ("offer", "yield"), ("ytm",))),
              "spread": find(df, ("spread to benchmark", "spread", "treasury spread"),
                             (("spread", "bench"), ("spread", "treas"), ("spread",))),
              "rating": find(df, ("sp rating", "s&p rating", "standard poors rating"),
                             (("s", "p", "rating"), ("rating",))),
              "security": find(df, ("security type", "type of security", "security description"),
                               (("security",),))})
    out = []
    for _, r in df.iterrows():
        t = pd.to_datetime(r[c["issue date"]], errors="coerce")
        name = str(r[c["issuer"]]).strip()
        if pd.isna(t) or not name or name.lower() == "nan":
            continue
        def txt(k):
            v = r[c[k]] if c[k] else ""
            return "" if pd.isna(v) else str(v).strip()
        m = pd.to_datetime(r[c["maturity"]], errors="coerce") if c["maturity"] else pd.NaT
        out.append(Issue(name, t.date().isoformat(), _num(r[c["amount"]]) if c["amount"] else None,
                         _num(r[c["coupon"]]) if c["coupon"] else None,
                         "" if pd.isna(m) else m.date().isoformat(),
                         _num(r[c["yield"]]) if c["yield"] else None,
                         _num(r[c["spread"]]) if c["spread"] else None, txt("rating"), txt("security")))
    if not out:
        raise FileProblem("No dated bond issues in the file.")
    if not c["yield"] and not c["spread"]:
        raise FileProblem("The file has no yield or spread column: add 'Yield to Maturity' or 'Spread to Benchmark' "
                          "to the SDC report.")
    return sorted(out, key=lambda i: i.date, reverse=True), c


def grade(rating: str) -> str:
    """'BB-' -> 'BB'; 'B+' -> 'B'; 'CCC+' -> 'CCC'; else ''."""
    r = (rating or "").upper().replace("*", "").strip().rstrip("+-")
    for g in ("BBB", "BB", "B", "CCC", "CC", "C"):
        if r == g:
            return "CCC" if g in ("CC", "C") else g
    return ""
