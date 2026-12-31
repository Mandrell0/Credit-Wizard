"""How each industry's revenue is really made: two numbers for volume and two for price, for every large segment.

    size    How big is it?                       (trucks, beds, stores)
    busy    How busy is it?                      (miles per truck, occupancy, sales per community)
    charge  What does it charge?                 (price per ton, rate per day)
    lift    What lifts or lowers that price?     (fuel surcharge, insurer mix, incentives)

    pick(name, about, lines, industry, sic) -> Playbook      the one that fits a segment (one company can use several)
    attach(history, industry, sic, live)                     the market volume behind each segment, for engine/deep_build.py

The market series only stand in where a company publishes nothing. Their yearly averages are saved in defaults/market_volume.json.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

SAVED = Path(__file__).resolve().parent.parent / "defaults" / "market_volume.json"
SLOTS = ("size", "busy", "charge", "lift")
QUESTION = {"size": "How big is it?", "busy": "How busy is it?", "charge": "What does it charge?", "lift": "What lifts or lowers that price?"}

VOLUME = {                       # FRED series of a market's volume, monthly: never dollars
    "PAYEMS": "jobs", "INDPRO": "industrial output", "IPMAN": "manufacturing output", "TRUCKD11": "truck tonnage",
    "RAILFRTCARLOADSD11": "rail carloads", "AIRRPMTSID11": "air passenger miles", "USLAH": "leisure and hospitality jobs",
    "CES6562000101": "health care jobs", "USCONS": "construction jobs", "HOUST": "housing starts", "RRSFS": "retail sales after inflation",
    "IPG322S": "paper output", "IPG325S": "chemical output", "IPG331S": "steel and metal output", "IPG211S": "oil and gas output",
    "IPUTIL": "power and gas output", "IPG334S": "electronics output", "IPG3364S": "aerospace output", "IPG3361T3S": "vehicle and parts output",
    "IPG333S": "machinery output", "IPG311A2S": "food and drink output", "IPCONGD": "consumer goods output", "USPBS": "business services jobs",
}
GENERAL_VOLUME = "PAYEMS"


@dataclass(frozen=True)
class Playbook:
    key: str
    name: str
    words: str                   # what the segment's name, description or lines say
    size: str
    busy: str
    charge: str
    lift: str
    trap: str                    # the usual mistake
    market: str                  # its market's volume (VOLUME)
    sic: tuple = ()
    price: str = ""              # its prices (price_index.SERIES); "" = the company's industry's

    def slot(self, s: str) -> str:
        return getattr(self, s)


P = Playbook
BOOKS = [
    P("hazwaste", "Hazardous waste and industrial services", r"hazardous|incinerat|environmental services|emergency response|industrial cleaning|used oil|re-?refin",
      "incinerator capacity in tons, billable people, branches, parts washers in service", "incinerator utilization in %, landfill tons, gallons sold, turnarounds",
      "the change in average incineration price (adjusted for mix), landfill price per ton, price per gallon", "waste mix, project and emergency work, base oil prices, fuel recovery fees",
      "utilization with and without a new incinerator are two numbers: use the same one in every year", "INDPRO"),
    P("waste", "Solid waste and recycling", r"solid waste|collection.{0,30}(disposal|landfill)|landfill|recycling|trash",
      "customers, trucks, landfill sites", "tons, or volume growth in %", "core price, in %", "yield less core price, fuel and environmental fees, recycled commodity prices",
      "core price is before lost customers and mix; yield is after them", "PAYEMS", (4953,)),
    P("ltl", "Less-than-truckload freight", r"less-than-truckload|\bltl\b", "shipments per day", "weight per shipment", "revenue per hundredweight before fuel",
      "fuel surcharge as % of revenue", "yield with and without fuel are two numbers", "TRUCKD11", (4213,)),
    P("truckload", "Truckload freight", r"(?<!than-)(?<!than )truckload|dry van|flatbed|refrigerated (?:freight|carrier)|tractors?\b", "average tractors (trucks)", "loaded miles per tractor, or total miles per tractor",
      "revenue per loaded mile before fuel", "fuel surcharge as % of revenue", "revenue per tractor already holds miles and price: do not use it with either", "TRUCKD11", (4213,)),
    P("logistics", "Freight brokerage and logistics", r"brokerage|logistics|freight forward|contract logistics|intermodal|last mile", "loads or shipments", "loads per working day or per customer, warehouse space in use",
      "revenue per load", "fuel, and the spot against contract share", "gross revenue holds what the carrier is paid", "TRUCKD11", (4731,)),
    P("rail", "Railroads", r"railroad|railway|rail network|carload", "carloads and units", "length of haul or revenue ton-miles per carload", "revenue per carload before fuel", "fuel surcharge as % of revenue",
      "intermodal units earn far less than carloads: mix moves the average", "RAILFRTCARLOADSD11", (4011, 4013)),
    P("airline", "Airlines", r"airline|passenger air|available seat", "available seat miles", "load factor in %", "yield per passenger mile", "baggage, loyalty and other revenue as % of revenue",
      "revenue per seat mile already holds the load factor", "AIRRPMTSID11", (4512,)),
    P("shipping", "Shipping", r"vessel|tanker|dry bulk|container ship|charter", "average vessels or operating days", "fleet utilization in %", "time charter equivalent rate per day", "share of days on fixed contracts, voyage costs passed on",
      "the time charter rate is after voyage costs; revenue is before them", "INDPRO", (4412,)),
    P("cruise", "Cruise lines", r"cruise|passenger cruise days|capacity days", "Capacity Days", "occupancy in %", "passenger ticket revenue per passenger cruise day", "onboard revenue per passenger cruise day (style add)",
      "net yield is after commissions and air fares: use gross numbers with gross revenue", "USLAH"),
    P("racing", "Horse racing and racing machines", r"historical rac|pari-?mutuel|horse rac|race ?track|\bderby\b", "historical racing machines or race days", "amount bet per machine per day, or handle", "share kept by the house in %",
      "new sites still ramping up, ticket and sponsorship prices", "machines opened late in the year count for part of it: use the average", "USLAH", (7948,)),
    P("casino", "Casinos and hotels", r"casino|gaming|slot|hotel|resort|lodging|rooms?\b", "average slot machines, tables or rooms", "slot handle and table drop, or occupancy in %", "win per unit per day, or average daily rate", "promotions, and food, rooms and other spending as % of revenue",
      "win per unit per day already holds the amount bet: use it with units only", "USLAH", (7011, 7990)),
    P("leisure", "Theme parks, fitness and live events", r"theme park|amusement|fitness|ski |entertainment venue|live event|timeshare|vacation|golf", "parks, clubs, venues or members", "attendance, visits or tours", "admission per visitor or dues per member", "spending inside per visitor",
      "season-pass visits lower the price per visit without lowering sales", "USLAH", (7996, 7997)),
    P("dialysis", "Dialysis", r"dialysis", "treatment days in the year, or centers", "treatments per day", "average patient service revenue per treatment", "insurer mix, drugs included in the rate", "more treatment days in a year is size, not busier centers", "CES6562000101", (8090,)),
    P("behavioral", "Behavioral health and senior care", r"behavioral|psychiatric|substance|senior living|skilled nursing|patient days|residents", "licensed beds or units", "patient days, or occupancy in %", "revenue per patient day", "state payments, insurer mix",
      "same-facility growth leaves out new beds", "CES6562000101", (8051, 8093)),
    P("hospital", "Hospitals and clinics", r"hospital|admission|surger|physician|clinic|outpatient|urgent care|ambulatory", "facilities or licensed beds", "equivalent (adjusted) admissions, surgeries or visits", "revenue per equivalent admission", "severity (case mix), insurer mix, state payments",
      "same-facility numbers leave out hospitals bought and sold", "CES6562000101", (8060, 8062, 8011, 8071)),
    P("meddrug", "Drugs, devices and lab supplies", r"pharma|drug|generic|biosimilar|medical device|implant|diagnostic|laborator|life science|bioproduction", "installed systems, products sold or customers", "procedures, prescriptions or volume growth in %", "price change in %",
      "new products, price erosion of old ones, currency", "sales of a new product are volume, not price", "CES6562000101", (2834, 2835, 2836, 3841, 3842, 3845)),
    P("rental", "Equipment rental and vehicle leasing", r"rental|original equipment cost|\boec\b|leasing|rent-a-car", "average fleet at original cost (OEC), or average vehicles", "time utilization in %, or change in equipment on rent in %", "change in rental rates in %, or revenue per day", "mix, delivery and fuel fees; dollar utilization",
      "dollar utilization holds both rate and time utilization: do not use it with either", "USCONS", (7350, 7359, 7514)),
    P("homebuild", "Homebuilding", r"homebuild|home closings|homes delivered|selling communities|homes?\s+sold", "average selling communities", "homes closed, or net orders per community per month", "average selling price of homes closed", "incentives as % of price (style off)",
      "orders are not closings: revenue comes from closings", "HOUST", (1531,)),
    P("materials", "Cement, stone and building materials", r"cement|aggregates|ready-?mix|wallboard|asphalt|concrete|insulation|roofing|building materials", "plants or capacity in tons", "tons or square feet sold", "average net selling price per ton or per thousand square feet", "freight, product mix",
      "gross price holds freight, net price does not", "USCONS", (3241, 3270, 1400, 3290)),
    P("distribution", "Distribution", r"distribut|wholesale|branches|selling days", "branches or selling days", "volume growth in %, or sales per day", "price inflation in %", "commodity prices, product mix", "organic growth is volume and price together: it is neither", "INDPRO", (5000, 5030, 5040, 5051, 5060, 5070, 5080, 5090, 5110, 5122, 5140, 5160)),
    P("packaging", "Packaging and paper", r"packag|paperboard|corrugated|containerboard|\bcans?\b|glass container|folding carton|pulp|tissue", "capacity or mills, in tons or units", "tons, units or volume growth in %", "price change in %", "new products, material costs passed on, product mix",
      "open-market paperboard and finished packaging have different prices", "IPG322S", (2600, 2611, 2621, 2631, 2650, 2670, 3411, 3221)),
    P("chemicals", "Chemicals", r"chemical|polymer|resin|acetyl|titanium dioxide|chlor|coating|adhesive|fertilizer", "capacity in tons", "volume growth in %, or tons sold", "price change in %", "currency, product mix, raw material pass-through", "volume, price, currency and 'portfolio' are separate columns of one table", "IPG325S", (2800, 2810, 2820, 2821, 2851, 2860, 2870, 2890)),
    P("metals", "Steel, aluminum and mining", r"steel|aluminum|copper|\bmines?\b|mining|\bcoal\b|iron ore|\bore\b|ounces", "capacity or mines, in tons", "tons or pounds shipped", "average selling or conversion price per ton", "metal cost passed through, surcharges, product mix",
      "the average selling price holds the metal; the conversion price does not", "IPG331S", (1000, 1040, 1220, 3310, 3312, 3330, 3334, 3350)),
    P("upstream", "Oil and gas producers", r"exploration and production|\bboe\b|mboe|crude oil|net wells|drilling program|oil, gas|permian|basin", "net producing wells, or wells turned to sales", "production per day", "benchmark price (WTI, Henry Hub)", "realized price less the benchmark, hedges, share of oil in production",
      "realized price before and after hedges are two numbers", "IPG211S", (1311,)),
    P("oilservice", "Oilfield services", r"oilfield|drilling rigs?|pressure pumping|completion services|frac", "rigs or crews", "utilization in %, or operating days", "revenue per operating day", "contract against spot, materials passed on", "the rig count of the market is not the company's", "IPG211S", (1381, 1389)),
    P("midstream", "Pipelines and processing", r"pipeline|midstream|gathering|throughput|terminal|natural gas processing", "connected wells, miles of pipe or capacity", "throughput per day", "fee per unit", "minimum volume payments, inflation clauses, commodity sales", "revenue can hold the product bought and sold on: fees are the business", "IPG211S", (4610, 4922, 4923)),
    P("refining", "Refining and fuel", r"refin(?:ing|ery)|gasoline|fuel distribution|convenience", "refining capacity per day, or stations", "utilization in %, or gallons per station", "price per barrel or gallon", "crack spread, product mix", "sales follow oil prices; profit follows the margin per gallon", "IPG211S", (2911, 5172)),
    P("power", "Power and utilities", r"electric|megawatt|\bmwh\b|\bgwh\b|\btwh\b|utility customers|retail electricity|natural gas distribution|water utility", "customers, or capacity in megawatts", "electricity or gas sold per customer, or output", "average rate per kWh", "capacity payments, rate cases, fuel passed through", "mild weather moves use per customer for one year only", "IPUTIL", (4911, 4931, 4941, 4991, 4924)),
    P("telecom", "Cable and telecom", r"broadband|cable|wireless|fiber|video customers|passings|telephone|satellite", "homes passed or customer relationships", "share of homes passed that subscribe, or subscribers", "monthly revenue per customer (ARPU)", "mobile lines, promotions, video customers lost", "a customer with three products is one relationship and three units", "PAYEMS", (4812, 4813, 4841, 4899)),
    P("media", "Television, radio and outdoor advertising", r"broadcast|television|radio|advertis|billboard|outdoor|publishing|retransmission", "stations, displays or subscribers", "occupancy, ad demand growth in %", "rate per subscriber or per display", "political advertising as % of revenue, digital share", "political money comes in even years only", "PAYEMS", (4832, 4833, 7310, 7311, 2711)),
    P("software", "Software", r"software|cloud|subscription|maintenance and support|licen[sc]e|saas|platform", "customers or seats", "renewal rate in %, bookings growth in %", "price increase in %", "move to the cloud, added products (net retention less renewal rate)", "net retention holds renewals, price and added products together", "PAYEMS", (7371, 7372, 7373, 7374)),
    P("processing", "Fund administration and payments", r"fund administration|assets under|payment|transaction processing|transfer agen|merchant|cards?\b", "accounts, clients or assets served", "transactions, retention in %", "fee per account or per transaction, price increase in %", "asset prices, added services", "assets served rise with the stock market as well as with new clients", "PAYEMS", (7389, 6200, 6282)),
    P("services", "Contract, food and staffing services", r"food services?|facilit(?:y|ies) (?:services|management)|staffing|security (?:services|officers)|uniform|outsourc|janitorial|consulting", "clients or billable people", "client retention in %, net new business in %", "price increase in %", "base business volume, one-off events", "an extra (53rd) week adds about 2% to a year", "USPBS", (5812, 7363, 7381, 7340, 8742, 7200)),
    P("autoparts", "Auto parts", r"light vehicle|\boem\b.{0,40}vehicle|driveline|seating|axle|automotive|aftermarket parts|tires?\b", "vehicles built by its customers", "content per vehicle, or new business (backlog) in %", "price change in %", "material and tariff costs recovered, currency, mix", "recoveries raise sales and leave no profit", "IPG3361T3S", (3711, 3714, 3010, 3011, 5531)),
    P("vehicles", "Buses, trucks and vehicles", r"\bbus(?:es)?\b|trucks?\b|trailers?\b|recreational vehicle|motorcycle|boats?\b|units (?:sold|booked|delivered)", "order backlog in units, or dealers", "units sold", "average selling price per unit", "mix (electric against diesel), tariffs, parts as % of sales", "units booked as sales are not orders", "IPG3361T3S", (3713, 3715, 3716, 3730, 3751)),
    P("aerospace", "Aerospace and defense", r"aircraft|aerospace|defen[sc]e|avionics|shipbuilding|missile", "aircraft in service or built, funded backlog", "build rates, flight hours, volume growth in %", "price change in %", "aftermarket share of sales, contract mix", "build rates of Boeing and Airbus are not the supplier's shipments", "IPG3364S", (3720, 3721, 3724, 3728, 3760, 3812)),
    P("industrial", "Industrial equipment and instruments", r"machinery|instruments?|pumps?|valves?|compressor|electronic|motors?\b|automation|engineered|components|industrial", "backlog, orders or installed base", "volume growth in %", "price change in %", "aftermarket share, currency, product mix", "organic growth is volume and price together: it is neither", "IPG333S", (3400, 3490, 3500, 3510, 3560, 3569, 3590, 3600, 3820, 3823, 3825, 3829, 3990)),
    P("food", "Food and drink", r"food|beverage|snack|cereal|poultry|meat|potato|dairy|grocery|egg|pet food|refrigerated", "households, distribution or plants", "pounds or cases sold, or volume growth in %", "price (price/mix) change in %", "product mix, promotions, commodity costs passed on", "price/mix is often one number: put it under charge and leave lift empty", "IPG311A2S", (2000, 2011, 2013, 2015, 2020, 2030, 2033, 2040, 2050, 2060, 2080, 2086, 2090, 5411)),
    P("consumer", "Consumer products", r"consumer|household|personal care|beauty|apparel|footwear|toys?\b|batter|appliance|furniture|brands", "stores that carry it, distribution gains in %", "volume growth in %", "price change in %", "mix, promotions, currency", "core sales growth is volume and price together", "IPCONGD", (2840, 2844, 2300, 2510, 3021, 3630, 3690, 3942, 3944)),
    P("restaurant", "Restaurants and stores", r"restaurants?|stores?\b|comparable sales|same-store|franchis|retail", "average restaurants or stores", "traffic (transactions) growth in %", "average ticket or check, growth in %", "menu price less mix, digital orders", "franchise stores pay a royalty: their sales are not the company's revenue", "RRSFS", (5200, 5211, 5300, 5311, 5331, 5400, 5600, 5700, 5810, 5812, 5900, 5940)),
]
PRICES = {
    "hazwaste": "PCU562111562111", "waste": "PCU562111562111", "ltl": "PCU4841224841221", "truckload": "PCU484484", "logistics":
    "PCU488510488510", "rail": "PCU482482", "airline": "PCU481481", "shipping": "PCU483483", "cruise": "CUSR0000SEHB", "racing":
    "PCU721120721120", "casino": "PCU721120721120", "leisure": "PCU713110713110", "dialysis": "CUSR0000SAM2", "behavioral":
    "PCU622210622210", "hospital": "PCU622622", "meddrug": "PCU32543254", "rental": "PCU5324125324121", "homebuild": "CSUSHPISA",
    "materials": "WPU132", "distribution": "WPU571", "packaging": "WPU091", "chemicals": "WPU06", "metals": "WPU101", "upstream":
    "WPU0561", "oilservice": "PCU213112213112", "midstream": "PCU486110486110", "refining": "WPU057", "power": "WPU0543",
    "telecom": "PCU517311517311", "media": "PCU515120515120", "software": "PCU5112105112105", "processing": "PCU5239205239201",
    "services": "CES0500000003", "autoparts": "WPU1412", "vehicles": "WPU1413", "aerospace": "WPU142", "industrial": "WPU114",
    "food": "WPU02", "consumer": "WPU12", "restaurant": "CUSR0000SEFV"}
BOOKS = [replace(b, price=PRICES.get(b.key, "")) for b in BOOKS]
GENERAL = P("general", "General", r"$^", "customers, sites, units in service or capacity", "activity for each of them: units, visits, utilization, volume growth in %", "price per unit, or price change in %",
            "mix, surcharges, added products, currency", "organic growth is volume and price together: it is neither", GENERAL_VOLUME)
BY_KEY = {b.key: b for b in [*BOOKS, GENERAL]}


def _hits(b: Playbook, text: str) -> int:
    return len({m.group(0).lower() for m in re.finditer(b.words, text or "", re.I)})


def pick(name: str, about: str = "", lines: str = "", sic=None) -> Playbook:
    """The playbook that fits a segment: its name counts most, then what it does and what it sells; the company's own SIC code settles
    a tie and decides when the words say nothing."""
    try:
        code = int(sic)
    except (TypeError, ValueError):
        code = 0

    def own(b):
        return 1.5 if code in b.sic else 1.0 if any(code // 10 == s // 10 for s in b.sic) else 0.0
    best = max(BOOKS, key=lambda b: (3 * _hits(b, name) + 1.5 * min(3, _hits(b, about)) + min(3, _hits(b, lines)) + 2.5 * own(b)))
    score = 3 * _hits(best, name) + 1.5 * min(3, _hits(best, about)) + min(3, _hits(best, lines)) + 2.5 * own(best)
    return best if score >= 2 else GENERAL


def menu() -> str:
    return "; ".join(f"{b.key} = {b.name}" for b in [*BOOKS, GENERAL])


def words(b: Playbook) -> re.Pattern:
    """What marks a page that gives this industry's numbers."""
    terms = set()
    for s in SLOTS:
        for part in re.split(r",| or |;|\(|\)", b.slot(s)):
            part = re.sub(r"\b(in %|average|growth|change|the|as|of revenue|per)\b|%", " ", part)
            part = re.sub(r"\s+", " ", part).strip()
            if len(part) >= 5:
                terms.add(r"\s+".join(map(re.escape, part.split())))
    terms |= {r"volume", r"pric(?:e|ing)", r"utili[sz]ation", r"organic"}
    return re.compile("|".join(sorted(terms, key=len, reverse=True)), re.I)


@dataclass
class Market:
    sid: str
    label: str
    values: dict

    @property
    def url(self) -> str:
        return f"https://fred.stlouisfed.org/series/{self.sid}"


def _saved() -> dict:
    try:
        return json.loads(SAVED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def book_for(h, seg: str, piece: str = "", sic=None) -> Playbook:
    from . import segments as S
    said = (getattr(h, "playbooks", None) or {}).get((S._key(seg), S._key(piece)))
    if said in BY_KEY:
        return BY_KEY[said]
    about = next((t for k, t in (getattr(h, "descriptions", None) or {}).items() if S._key(k) == S._key(seg)), "")
    mine = " ".join(x.item for x in h.lines if S._key(x.segment) == S._key(seg) and x.kind in ("revenue_part", "measure"))
    return pick(f"{piece} {seg}" if piece else seg, about, mine, sic if sic is not None else getattr(h, "sic", None))


def market(h, seg: str, piece: str = "") -> Optional[Market]:
    """The market's volume behind a segment, by year."""
    got = _saved()
    for sid in (book_for(h, seg, piece).market, GENERAL_VOLUME):
        vals = {int(y): v for y, v in (got.get(sid) or {}).items()}
        if vals and h.years and h.years[-1] in vals:
            return Market(sid, VOLUME[sid], vals)
    return None


def prices(h, seg: str, piece: str = ""):
    """The market's prices behind a segment: the index picked for it when the 10-K was read, else its playbook's, else its industry's."""
    from . import price_index, segments as S
    picked = getattr(h, "price_index", None) or {}
    if not any(k in picked for k in ((S._key(seg), S._key(piece)), (S._key(seg), ""))):
        sid = book_for(h, seg, piece).price
        vals = {int(y): v for y, v in (price_index._saved().get(sid) or {}).items()}
        if vals and h.years and h.years[-1] in vals:
            return price_index.Index(sid, price_index.SERIES[sid], vals)
    return price_index.of(h, seg, piece)
