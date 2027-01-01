"""Changes to the portfolio: buys and sells on top of the holdings, and portfolios saved for next time.

    apply(positions, trades)     -> (held now, lots sold)   sells come out of the oldest purchase first
    prices(points, trades)       -> the price points, with a new bond's trade price as its first price
    share(par, per_100, value)   -> a buy's share of the portfolio after it, in %
    par_for(pct, per_100, value) -> the face value that gives that share
    approved() / may_save(email) -> who can save them (anyone can open them)
    pack(...) / unpack(data)     -> a saved portfolio as a file, and back

Each purchase keeps its own line (its own date and price), so returns stay right. What was sold stays in the past returns up
to the day it was sold. Plain arithmetic, no AI."""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import asdict, dataclass, field, fields, replace
from typing import Optional

from . import bond_math as bm
from . import filing_alerts, keys
from . import portfolio as P

FOLDER = "Portfolios"            # in the private saved-documents folder, beside the companies
TRADED = "trade price"
LOT = 1000.0                     # corporate bonds trade in $1,000 steps


@dataclass
class Trade:
    side: str                                # "buy" or "sell"
    day: dt.date
    key: str                                 # which bond: key_of(position)
    par: float                               # $ face value
    price: float                             # clean price per 100
    label: str = ""
    bond: Optional[P.Position] = None        # a buy of a bond not held yet: its details


@dataclass
class Saved:
    positions: list
    points: list = field(default_factory=list)
    trades: list = field(default_factory=list)
    example: bool = False
    day: str = ""                            # when it was saved
    treasuries: Optional[float] = None       # $ held beside the bonds (None: not given, as in files saved before it was asked)
    cash: Optional[float] = None


def key_of(p: P.Position) -> str:
    """The same bond has the same key: its CUSIP, else its company, name, coupon and maturity."""
    c = (p.cusip or "").upper()[:8]
    return c or "|".join(str(x or "").strip().lower() for x in (p.company, p.bond, p.coupon, p.maturity))


def owned(p: P.Position, day: dt.date) -> bool:
    return p.purchase_date is None or p.purchase_date <= day


def price_on(points: list, key: str, day: dt.date, within: int = 10) -> Optional[float]:
    """The bond's last known price on a past day, at most `within` days old, or None."""
    got = [pt for pt in points if pt.cusip and pt.cusip.upper()[:8] == key and (day - dt.timedelta(days=within)).isoformat() <= pt.day <= day.isoformat()]
    return max(got, key=lambda pt: pt.day).price if got else None


def apply(positions: list, trades: list) -> tuple:
    """(the lots held after every trade, the lots sold, the sheet's sold rows first). A sell of more than was held that day
    sells what was held."""
    now, sold = [p for p in positions if not p.sold_date], [p for p in positions if p.sold_date]
    for t in trades:
        if t.side == "sell":
            left, out = t.par, []
            order = sorted((i for i, p in enumerate(now) if key_of(p) == t.key and p.par and owned(p, t.day)), key=lambda i: now[i].purchase_date or dt.date.min)
            take = {}
            for i in order:
                take[i] = min(left, now[i].par)
                left -= take[i]
            for i, p in enumerate(now):
                if take.get(i):
                    sold.append(replace(p, par=take[i], sold_date=t.day, sold_price=t.price))
                rest = (p.par or 0.0) - take.get(i, 0.0)
                if not take.get(i) or rest > 0.005:
                    out.append(replace(p, par=rest) if take.get(i) else p)
            now = out
            continue
        like = t.bond or next((p for p in now if key_of(p) == t.key), None)
        if like is None:
            continue
        lot = replace(like, par=t.par, purchase_price=t.price, purchase_date=t.day)
        same = next((i for i, p in enumerate(now) if key_of(p) == t.key and p.purchase_date == t.day and p.purchase_price == t.price), None)
        if same is not None:
            now[same] = replace(now[same], par=(now[same].par or 0.0) + t.par)
            continue
        last = max((i for i, p in enumerate(now) if key_of(p) == t.key), default=len(now) - 1)
        now.insert(last + 1, lot)                                          # next to the lots of the same bond
    return now, sold


def prices(points: list, trades: list) -> list:
    """A bond bought new has no price in the sheet: what was paid is its first one."""
    have = {pt.cusip.upper()[:8] for pt in points if pt.cusip}
    new = [bm.PricePoint(t.day.isoformat(), t.price, t.bond.cusip.upper(), None, TRADED) for t in trades
           if t.side == "buy" and t.bond is not None and t.bond.cusip and t.bond.cusip.upper()[:8] not in have]
    return list(points) + new


def accrued(coupon: Optional[float], maturity: Optional[dt.date], today: Optional[dt.date] = None) -> float:
    if coupon is None or maturity is None:
        return 0.0
    day = bm.settlement(today or dt.date.today())
    return bm.accrued(coupon, maturity, day) if maturity > day else 0.0


def share(par: float, per_100: float, value: float) -> float:
    """A buy's share of the portfolio's market value once it is in, in %. per_100: the price with accrued interest."""
    cost = par * per_100 / 100
    return cost / (value + cost) * 100 if cost > 0 else 0.0


def par_for(pct: float, per_100: float, value: float) -> float:
    if not 0 < pct < 100 or per_100 <= 0:
        return 0.0
    return step(value * pct / (100 - pct) / per_100 * 100)


def step(par: float) -> float:
    """To the nearest $1,000, except an amount too small for that."""
    return round(par / LOT) * LOT or round(par, 2)


# ------------------------------------------------------------------------------------------------ saved portfolios

def approved() -> set:
    """The addresses that may save portfolios: the ALERT_OWNER and PORTFOLIO_EMAILS settings (the second can hold several).
    Neither set: nobody. They are kept out of the code, which is public."""
    typed = re.split(r"[,;\s]+", f"{keys.secret('ALERT_OWNER')} {keys.secret('PORTFOLIO_EMAILS')}")
    return {e for e in map(filing_alerts.clean_email, typed) if e}


def may_save(email: str) -> bool:
    return bool(email) and filing_alerts.clean_email(email) in approved()


def file_of(name: str) -> str:
    n = re.sub(r"[^\w .,&'()-]", "_", (name or "").strip()).strip(" .")[:60].strip(" .")
    return f"{n}.json" if n else ""


def _plain(p: P.Position) -> dict:
    d = {f.name: getattr(p, f.name) for f in fields(p)}
    d["credit"] = {k: asdict(v) for k, v in p.credit.items()}
    return {k: v.isoformat() if isinstance(v, dt.date) else v for k, v in d.items() if v not in (None, "", {})}


def _position(d: dict) -> P.Position:
    known = {f.name for f in fields(P.Position)}
    d = {k: v for k, v in d.items() if k in known}
    for k in ("maturity", "purchase_date", "confirmed", "sold_date"):
        if d.get(k):
            d[k] = dt.date.fromisoformat(d[k])
    d["credit"] = {k: P.Figure(**v) for k, v in (d.get("credit") or {}).items()}
    return P.Position(**d)


def pack(positions: list, points: list, trades: list, example: bool = False, today: Optional[dt.date] = None,
         money: tuple = (None, None)) -> bytes:
    """The holdings, their dated prices and every trade since. A "price now" is kept as that day's price, so it never passes for
    a newer one when the portfolio is opened later. money: (Treasuries, cash) in $."""
    today = today or dt.date.today()
    points = list(points)

    def dated(p):
        if p is None or p.price is None or not p.cusip:
            return p
        if not any(pt.day == today.isoformat() and pt.cusip.upper()[:8] == p.cusip[:8] and pt.price == p.price for pt in points):
            points.append(bm.PricePoint(today.isoformat(), p.price, p.cusip, None, P.SHEET))
        return replace(p, price=None)
    rows = [_plain(dated(p)) for p in positions]
    moves = [{"side": t.side, "day": t.day.isoformat(), "key": t.key, "par": t.par, "price": t.price, "label": t.label,
              "bond": _plain(t.bond) if t.bond is not None else None} for t in trades]
    return json.dumps({"saved": today.isoformat(), "example": example, "treasuries": money[0], "cash": money[1], "positions": rows, "trades": moves,
                       "points": [[pt.day, pt.price, pt.cusip, pt.source] for pt in points]}, indent=0).encode("utf-8")


def unpack(data: bytes) -> Saved:
    d = json.loads(data.decode("utf-8"))
    moves = [Trade(t["side"], dt.date.fromisoformat(t["day"]), t["key"], t["par"], t["price"], t.get("label", ""),
                   _position(t["bond"]) if t.get("bond") else None) for t in d.get("trades") or []]
    return Saved([_position(p) for p in d["positions"]], [bm.PricePoint(a, b, c, None, s) for a, b, c, s in d.get("points") or []], moves,
                 bool(d.get("example")), d.get("saved", ""), d.get("treasuries"), d.get("cash"))
