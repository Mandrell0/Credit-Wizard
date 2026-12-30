"""Email alerts: new SEC filings of the companies in the portfolio, sent to the people who asked for them.

    Person                                -> one person's choices: industries and kinds of document (none = any)
    kinds_of(form, items)                 -> which kinds of document a filing is
    due(person, filings, companies, sent) -> the filings this person has not been told about
    letter(filings)                       -> (subject, plain text, HTML) of one email
    send(to, subject, text, html)         -> sends it from the ALERT_EMAIL account
    is_owner(email)                       -> True for the one person who chooses the portfolio (the ALERT_OWNER setting)
    newest(companies)                     -> their latest filings, for the owner's test email
    run(store)                            -> one check: SEC for every company, then one email a person (scripts/send_alerts.py)

Kept in the private saved-documents folder, never in this public repository: one small file a person, the companies followed,
and which filings each person was sent. Uses only Python's own library, so the scheduled check starts at once."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import smtplib
import ssl
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from email.message import EmailMessage
from typing import Callable, Optional

from . import keys, saved_docs

FOLDER = "Filing alerts"
KIND = saved_docs.READINGS                 # never listed as a saved company
COMPANIES, SENT, SOURCE = "companies.json", "sent.json", "portfolio.json"
INDUSTRIES = ["Industrials", "Energy", "Healthcare", "Consumer", "TMT"]
_INDUSTRY = [("Healthcare", r"health|pharma|hospital|medical|biotech|life science"),
             ("Energy", r"energy|oil|gas|midstream|pipeline|utilit|power|drill"),
             ("TMT", r"\btmt\b|tech|software|semiconductor|media|telecom|communicat|internet|cable|data cent"),
             ("Consumer", r"consumer|retail|food|beverage|restaurant|leisure|gaming|lodging|hotel|casino|apparel|household|grocery"),
             ("Industrials", r"industr|transport|freight|truck|airline|rail|shipping|logistic|aerospace|defense|machin|manufactur|"
                             r"building|construct|chemical|metal|mining|material|paper|packag|steel|auto|services")]
ANNUAL, QUARTERLY, EARNINGS, DEBT, NEWS, LATE = ("Annual report (10-K)", "Quarterly report (10-Q)", "Earnings release", "Agreements, debt and defaults",
                                                 "Other company news (8-K)", "Late filing notice")
DOCUMENTS = [ANNUAL, QUARTERLY, EARNINGS, DEBT, NEWS, LATE]
DEBT_ITEMS = {"1.01", "1.02", "1.03", "2.03", "2.04"}
NOT_NEWS = DEBT_ITEMS | {"2.02", "9.01"}     # 9.01 only lists the attached exhibits
DAYS = 7                                    # how far back each check looks, so a missed check loses nothing
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
HOST, PORT = "smtp.gmail.com", 465


class AlertError(Exception):
    pass


@dataclass
class Person:
    email: str
    industries: list = field(default_factory=list)     # none = any industry
    documents: list = field(default_factory=list)      # none = any document
    since: str = ""                                    # nothing filed before this moment is sent (UTC)


@dataclass
class Filing:
    company: str
    cik: int
    acc: str
    form: str
    items: str
    filed: str
    accepted: str                                      # "2026-10-29T10:45:38.000Z"
    url: str


def now_text(now: Optional[dt.datetime] = None) -> str:
    return (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S")


# ------------------------------------------------------------------------------------------------ choices

def clean_email(text: str) -> str:
    """The address in lower case, or "" when it isn't one."""
    t = (text or "").strip()
    return t.lower() if EMAIL.fullmatch(t) else ""


def person_file(email: str) -> str:
    return f"person_{hashlib.sha256(email.encode()).hexdigest()[:24]}.json"


def industry_of(text: str) -> str:
    """One of the five industries for what the holdings sheet says, or "" when none fits."""
    t = (text or "").strip()
    return next((i for i in INDUSTRIES if i.lower() == t.lower()), "") or next(
        (name for name, pat in _INDUSTRY if re.search(pat, t, re.I)), "")


def kinds_of(form: str, items: str = "") -> list:
    """Which kinds of document a filing is (an 8-K can be two), or [] for one nobody asks about."""
    f = form.upper().removesuffix("/A")
    if f.startswith("NT "):
        return [LATE]
    if f in ("10-K", "10-KT", "20-F", "40-F"):
        return [ANNUAL]
    if f in ("10-Q", "10-QT"):
        return [QUARTERLY]
    if f == "6-K":
        return [NEWS]
    if f != "8-K":
        return []
    got = {x.strip() for x in items.split(",") if x.strip()}
    out = [EARNINGS] if "2.02" in got else []
    out += [DEBT] if got & DEBT_ITEMS else []
    return out + ([NEWS] if got - NOT_NEWS or not out else [])


def _json(store, name: str, missing):
    if name not in store.names(FOLDER, KIND):
        return missing
    return json.loads(store.read(FOLDER, KIND, name).decode("utf-8"))


def _save(store, name: str, data) -> None:
    store.save(FOLDER, [(KIND, name, json.dumps(data, indent=1).encode("utf-8"))])


def load_person(store, email: str) -> Optional[Person]:
    got = _json(store, person_file(email), {})
    return Person(**got) if got.get("email") else None


def save_person(store, p: Person, now: Optional[dt.datetime] = None) -> None:
    """Keeps the choices. Only what is filed from now on is sent (an hour back, for a filing between two checks)."""
    p.since = now_text((now or dt.datetime.now(dt.timezone.utc)) - dt.timedelta(hours=1))
    _save(store, person_file(p.email), asdict(p))


def stop(store, email: str) -> None:
    """No more alerts: the file is emptied, the address with it."""
    _save(store, person_file(email), {})


def people(store) -> list:
    out = []
    for name in store.names(FOLDER, KIND):
        if name.startswith("person_"):
            got = json.loads(store.read(FOLDER, KIND, name).decode("utf-8"))
            if got.get("email"):
                out.append(Person(**got))
    return out


def companies(store) -> list:
    return _json(store, COMPANIES, [])


def is_owner(email: str) -> bool:
    """Only the address in the ALERT_OWNER setting chooses the portfolio. Not set: nobody does. The address is kept out of the code,
    which is public."""
    owner = clean_email(keys.secret("ALERT_OWNER"))
    return bool(owner) and owner == clean_email(email)


def source(store) -> dict:
    """{"name", "when"} of the portfolio followed now, or {}."""
    return _json(store, SOURCE, {})


def follow(store, rows: list, now: Optional[dt.datetime] = None, name: str = "") -> None:
    """The companies to follow: [{"company", "ticker", "cik", "industry"}]. No position sizes are kept. One followed already
    keeps its start; a new one starts now."""
    before = {c["cik"]: c.get("added", "") for c in companies(store)}
    _save(store, COMPANIES, [{**r, "added": before.get(r["cik"]) or now_text(now)} for r in rows])
    _save(store, SOURCE, {"name": name, "when": now_text(now)})


# ------------------------------------------------------------------------------------------------ SEC

def _get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=keys.agent(url)), timeout=30) as r:
        return r.read()


def filings(company: dict, since: str, get: Callable[[str], bytes] = _get) -> list:
    """The company's filings since a day ("2026-12-20") that are one of the kinds above."""
    r = json.loads(get(SUBMISSIONS.format(cik=int(company["cik"]))))["filings"]["recent"]
    out = []
    for form, acc, filed, accepted, items, main in zip(r["form"], r["accessionNumber"], r["filingDate"], r["acceptanceDateTime"], r["items"],
                                                       r["primaryDocument"]):
        if filed >= since and kinds_of(form, items):
            folder = f"https://www.sec.gov/Archives/edgar/data/{int(company['cik'])}/{acc.replace('-', '')}/"
            out.append(Filing(company["company"], int(company["cik"]), acc, form, items, filed, accepted, folder + (main or "")))
    return out


def newest(followed: list, most: int = 5, now: Optional[dt.datetime] = None, get: Callable[[str], bytes] = _get, pause: float = 0.15) -> list:
    """The latest filing of the first few companies, for a test email."""
    since, out = ((now or dt.datetime.now(dt.timezone.utc)) - dt.timedelta(days=200)).date().isoformat(), []
    for c in followed:
        if len(out) >= most:
            break
        try:
            out += sorted(filings(c, since, get), key=lambda f: f.accepted, reverse=True)[:1]
        except Exception:                                    # noqa: BLE001  (one company SEC can't give never stops the rest)
            pass
        time.sleep(pause)
    return out


def due(p: Person, found: list, followed: list, sent: list) -> list:
    """What this person asked for and has not been sent, newest first."""
    by = {int(c["cik"]): c for c in followed}
    out = []
    for f in found:
        c = by.get(f.cik)
        if c is None or f.acc in sent or f.accepted[:19] < max(p.since, c.get("added", "")):
            continue
        if p.industries and c.get("industry") not in p.industries:
            continue
        if p.documents and not set(kinds_of(f.form, f.items)) & set(p.documents):
            continue
        out.append(f)
    return sorted(out, key=lambda f: f.accepted, reverse=True)


# ------------------------------------------------------------------------------------------------ the email

def _what(f: Filing) -> str:
    kinds = " and ".join(k if n == 0 else k[0].lower() + k[1:] for n, k in enumerate(kinds_of(f.form, f.items)))
    return kinds if f.form in kinds else f"{kinds} ({f.form})"


STOP = "To change or stop these emails: Credit Wizard, Monitor a Position, Schedule of Quarterly Releases."


def letter(found: list) -> tuple:
    names = list(dict.fromkeys(f.company for f in found))
    subject = (f"{names[0]}: {_what(found[0])}" if len(found) == 1 else
               f"{len(found)} new filings: {', '.join(names[:3])}" + (f" and {len(names) - 3} more" if len(names) > 3 else ""))
    text = "\n\n".join(f"{f.company}: {_what(f)}, filed {f.filed}\n{f.url}" for f in found) + f"\n\n{STOP}\n"
    cell = "padding:8px 12px;border-bottom:1px solid #e5e0e2;text-align:left"
    rows = "".join(f"<tr><td style='{cell}'><b>{html.escape(f.company)}</b></td><td style='{cell}'><a href='{html.escape(f.url, quote=True)}' "
                   f"style='color:#861F41'>{html.escape(_what(f))}</a></td><td style='{cell}'>{f.filed}</td></tr>" for f in found)
    body = (f"<div style='font-family:Arial,sans-serif;color:#262730'><h2 style='color:#861F41;margin:0 0 12px'>New filings</h2>"
            f"<table style='border-collapse:collapse'>{rows}</table><p style='color:#6f6f6f;font-size:12px'>{STOP}</p></div>")
    return subject, text, body


def can_send() -> bool:
    return bool(keys.secret("ALERT_EMAIL") and keys.secret("ALERT_PASSWORD"))


def send(to: str, subject: str, text: str, body: str = "") -> None:
    """One email, to one person, from the ALERT_EMAIL account. Errors never name the address or the password."""
    sender, password = keys.secret("ALERT_EMAIL"), re.sub(r"\s+", "", keys.secret("ALERT_PASSWORD"))
    if not (sender and password):
        raise AlertError("Email is not set up yet.")
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = f"Credit Wizard <{sender}>", to, re.sub(r"\s+", " ", subject)[:180]
    m.set_content(text)
    if body:
        m.add_alternative(body, subtype="html")
    try:
        with smtplib.SMTP_SSL(keys.secret("ALERT_SMTP") or HOST, PORT, timeout=30, context=ssl.create_default_context()) as s:
            s.login(sender, password)
            s.send_message(m)
    except smtplib.SMTPAuthenticationError:
        raise AlertError("The email account did not accept ALERT_EMAIL and ALERT_PASSWORD. Gmail needs an app password.") from None
    except smtplib.SMTPRecipientsRefused:
        raise AlertError("That address was refused.") from None
    except (smtplib.SMTPException, OSError) as e:
        raise AlertError(f"The email could not be sent ({type(e).__name__}).") from None


# ------------------------------------------------------------------------------------------------ one check

def run(store, now: Optional[dt.datetime] = None, get: Callable[[str], bytes] = _get, mail: Callable = send, pause: float = 0.15) -> dict:
    """Checks SEC and sends each person one email with everything new. A person whose email fails is tried again at the next
    check; nobody gets the same filing twice. Returns counts only: the log of the scheduled check is public."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = {"people": 0, "companies": 0, "not read": 0, "emails": 0, "failed": 0}
    everyone, followed = people(store), companies(store)
    out["people"], out["companies"] = len(everyone), len(followed)
    if not everyone or not followed:
        return out
    since, found = (now - dt.timedelta(days=DAYS)).date().isoformat(), []
    for c in followed:
        try:
            found += filings(c, since, get)
        except Exception:                                    # noqa: BLE001  (one company SEC can't give never stops the rest)
            out["not read"] += 1
        time.sleep(pause)
    sent, changed = _json(store, SENT, {}), False
    try:
        for p in everyone:
            who = person_file(p.email)
            new = due(p, found, followed, sent.get(who, []))
            if not new:
                continue
            try:
                mail(p.email, *letter(new))
            except AlertError:
                out["failed"] += 1
                continue
            out["emails"] += 1
            sent[who], changed = ([f.acc for f in new] + sent.get(who, []))[:300], True
    finally:
        if changed:
            _save(store, SENT, sent)
    return out
