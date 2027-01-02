"""The EBITDA multiple a company is valued at in a default, by its business.

The multiples are S&P's, from Table 11 (p.37-38) of its recovery criteria; only the one figure for each business is kept
here. Which business a company is in comes from its SEC industry code: that match is this app's own. S&P gives no multiple
for oil and gas producers (valued on reserves), utilities and power (valued on their assets), homebuilders (valued on homes
and land) or wholesalers, so those keep this app's own figures and say so."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

TABLE = "Table 11, p.37-38"
STEP = 0.5          # S&P typically moves a company's multiple by 0.5x or 1.0x for its prospects (para. 85)

# S&P's businesses (a few with the same multiple are joined)
SP = {
    "Aerospace and defense": 5.0, "Agribusiness and commodity foods": 5.0, "Auto makers": 5.5, "Auto suppliers": 5.0,
    "Branded nondurables": 6.0, "Building materials": 5.0, "Business and consumer services": 5.5, "Capital goods": 5.0,
    "Commodity chemicals": 5.0, "Consumer durables": 5.0, "Containers and packaging": 5.0,
    "Engineering and construction": 5.0, "Environmental services": 6.0, "Forest and paper products": 5.0,
    "Health care equipment": 6.0, "Health care services": 5.5, "Leisure and sports": 6.5,
    "Media and entertainment": 6.5, "Metals and mining, downstream": 5.5, "Metals and mining, upstream": 5.0,
    "Midstream energy": 6.5, "Oil and gas drilling, equipment and services": 5.5, "Pharmaceuticals": 6.5,
    "Railroads and package express": 5.5, "Retail and restaurants": 5.0, "Specialty chemicals": 5.5,
    "Technology hardware and semiconductors": 6.0, "Technology software and services": 6.5, "Telecom and cable": 6.0,
    "Transportation, cyclical": 5.0,
}
# no S&P multiple: this app's own figures
OWN = {"Oil and gas producers and refiners": 4.5, "Utilities and power": 6.5, "Homebuilders": 5.5,
       "Wholesale and distribution": 5.0}
UNKNOWN = 5.5       # the business is not known: the middle of S&P's usual 5.0x-6.5x

# SEC industry codes -> business. The first range that holds the code wins.
CODES = [
    (1380, 1389, "Oil and gas drilling, equipment and services"), (3533, 3533, "Oil and gas drilling, equipment and services"),
    (1321, 1321, "Midstream energy"), (4600, 4699, "Midstream energy"), (4922, 4923, "Midstream energy"),
    (1300, 1399, "Oil and gas producers and refiners"), (2900, 2999, "Oil and gas producers and refiners"),
    (1000, 1299, "Metals and mining, upstream"), (1400, 1499, "Metals and mining, upstream"),
    (3300, 3399, "Metals and mining, downstream"),
    (1520, 1531, "Homebuilders"), (1500, 1799, "Engineering and construction"), (8711, 8711, "Engineering and construction"),
    (100, 999, "Agribusiness and commodity foods"), (2010, 2019, "Agribusiness and commodity foods"),
    (2041, 2041, "Agribusiness and commodity foods"), (2046, 2046, "Agribusiness and commodity foods"),
    (2060, 2063, "Agribusiness and commodity foods"),
    (2070, 2079, "Agribusiness and commodity foods"), (2000, 2199, "Branded nondurables"),
    (2830, 2836, "Pharmaceuticals"), (2840, 2844, "Branded nondurables"), (2850, 2859, "Specialty chemicals"),
    (2890, 2899, "Specialty chemicals"), (2800, 2899, "Commodity chemicals"),
    (2650, 2659, "Containers and packaging"), (3220, 3221, "Containers and packaging"), (3411, 3412, "Containers and packaging"),
    (2600, 2699, "Forest and paper products"), (2451, 2452, "Consumer durables"), (2400, 2499, "Building materials"),
    (3200, 3299, "Building materials"),
    (2200, 2399, "Consumer durables"), (2500, 2599, "Consumer durables"), (3100, 3199, "Consumer durables"),
    (3630, 3639, "Consumer durables"), (3651, 3651, "Consumer durables"), (3750, 3751, "Consumer durables"),
    (3900, 3999, "Consumer durables"),
    (2700, 2799, "Media and entertainment"), (4830, 4833, "Media and entertainment"), (7310, 7319, "Media and entertainment"),
    (7800, 7899, "Media and entertainment"), (4800, 4899, "Telecom and cable"),
    (3570, 3579, "Technology hardware and semiconductors"), (3660, 3679, "Technology hardware and semiconductors"),
    (7370, 7379, "Technology software and services"),
    (3720, 3729, "Aerospace and defense"), (3760, 3769, "Aerospace and defense"), (3812, 3812, "Aerospace and defense"),
    (3711, 3711, "Auto makers"), (3710, 3719, "Auto suppliers"), (3011, 3011, "Auto suppliers"),
    (3840, 3851, "Health care equipment"), (8000, 8099, "Health care services"),
    (3000, 3999, "Capital goods"),
    (4010, 4013, "Railroads and package express"), (4215, 4215, "Railroads and package express"),
    (4513, 4513, "Railroads and package express"),
    (4000, 4599, "Transportation, cyclical"), (4700, 4799, "Transportation, cyclical"), (7510, 7519, "Transportation, cyclical"),
    (4950, 4959, "Environmental services"), (4900, 4999, "Utilities and power"),
    (5000, 5199, "Wholesale and distribution"), (5200, 5999, "Retail and restaurants"),
    (7000, 7099, "Leisure and sports"), (7900, 7999, "Leisure and sports"), (7200, 8999, "Business and consumer services"),
]
CRUISE = re.compile(r"\bcruises?\b|\bcarnival\b|\broyal caribbean\b", re.I)     # the SEC files these under water transport

# the app's industry group -> business, when the SEC code is not known (the more cautious one where S&P splits a group)
GROUPS = {
    "Transportation": "Transportation, cyclical", "Industrials and manufacturing": "Capital goods",
    "Chemicals": "Commodity chemicals", "Metals and mining": "Metals and mining, upstream",
    "Oil and gas": "Oil and gas producers and refiners", "Retail and restaurants": "Retail and restaurants",
    "Homebuilding and building materials": "Building materials", "Autos": "Auto suppliers",
    "Paper and packaging": "Containers and packaging", "Food, beverage and agriculture": "Agribusiness and commodity foods",
    "Utilities and power": "Utilities and power", "Technology": "Technology hardware and semiconductors",
    "Aerospace and defense": "Aerospace and defense", "Consumer products": "Consumer durables",
    "Healthcare": "Health care services", "Media and telecom": "Telecom and cable",
    "Leisure, gaming and hotels": "Leisure and sports", "Wholesale and distribution": "Wholesale and distribution",
    "Business services": "Business and consumer services",
}

# companies the SEC files under a business they are mostly not in: (name, business, why)
FIXES = [
    (re.compile(r"\bcleveland.?cliffs\b", re.I), "Metals and mining, downstream",
     "The SEC files it under mining, but it mainly makes steel."),
    (re.compile(r"\blamar\b.*\b(advertising|media)\b|^\s*lamar\s*$", re.I), "Media and entertainment",
     "The SEC files it under real estate, but it sells billboard advertising."),
]


@dataclass
class Multiple:
    value: float
    business: str           # "" when it is not known
    from_sp: bool
    why: str                # one line for the screen


def business(sic=None, company: str = "", industry: Optional[str] = None) -> str:
    fixed = next((b for name, b, _ in FIXES if name.search(company or "")), None)
    if fixed:
        return fixed
    if CRUISE.search(company or ""):
        return "Leisure and sports"
    try:
        code = int(sic)
    except (TypeError, ValueError):
        code = None
    hit = next((b for lo, hi, b in CODES if lo <= code <= hi), None) if code else None
    return hit or GROUPS.get(industry or "", "")


def find(sic=None, company: str = "", industry: Optional[str] = None, chosen: Optional[str] = None) -> Multiple:
    """chosen: the business picked by hand, which wins over the match."""
    picked = chosen in SP or chosen in OWN
    b = chosen if picked else business(sic, company, industry)
    also = " You picked this business." if picked else next(
        (" " + why for name, _, why in FIXES if name.search(company or "")), "")
    if b in SP:
        return Multiple(SP[b], b, True, f"{SP[b]:.1f}x: S&P's multiple for {b.lower()} ({TABLE}).{also}")
    if b in OWN:
        return Multiple(OWN[b], b, False,
                        f"{OWN[b]:.1f}x: this app's own figure. S&P gives no multiple for {b.lower()}.{also}")
    return Multiple(UNKNOWN, "", False, f"{UNKNOWN:.1f}x: the middle of S&P's usual 5.0x-6.5x (business not known).")
