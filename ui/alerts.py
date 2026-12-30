"""Credit Wizard screens: the Email Alerts box under the Schedule of Quarterly Releases. A person types their email, confirms it with a code sent to
it, and picks the industries and documents they want. The engine is engine/filing_alerts.py; the emails go out from a scheduled
check (.github/workflows/filing-alerts.yml), so they arrive with the app closed.

Run by app.py in its own namespace, in order (see ui/__init__.py). This file only defines things."""
from __future__ import annotations

import secrets as _secrets
import time

from engine import filing_alerts as falerts

ALERTS_EXAMPLE, ALERTS_OWN = "example portfolio", "holdings sheet"
CODE_MINUTES = 15
CODE_TRIES = 5
CODES_AN_HOUR = 5              # to one address; and across everyone ten times that, so the app can't be used to flood people


@st.cache_resource
def alerts_sent_codes() -> list:
    """[(when, address)] of the codes sent lately, across every visit."""
    return []


def alerts_code(email: str) -> str:
    """Sends a new code to the address; returns what went wrong, or ""."""
    log, now = alerts_sent_codes(), time.time()
    log[:] = [x for x in log if now - x[0] < 3600]
    if len([x for x in log if x[1] == email]) >= CODES_AN_HOUR or len(log) >= 10 * CODES_AN_HOUR:
        return "Too many codes were sent in the last hour. Try again later."
    code = f"{_secrets.randbelow(10 ** 6):06d}"
    log.append((now, email))
    try:
        falerts.send(email, f"{code} is your Credit Wizard code", f"Your Credit Wizard code is {code}. It works for {CODE_MINUTES} minutes.\n\n"
                                                                 "If you did not ask for it, ignore this email.\n")
    except falerts.AlertError as e:
        return str(e)
    ss["al_code"] = {"email": email, "code": code, "until": now + CODE_MINUTES * 60, "tries": 0}
    return ""


def alerts_ask(at: str = "al") -> None:
    ss.pop("al_problem", None)
    ss.pop("al_done", None)
    ss["al_where"] = at
    email = falerts.clean_email(ss.get(f"{at}_email", ""))
    problem = alerts_code(email) if email else "That is not an email address."
    if problem:
        ss["al_problem"] = problem


def alerts_confirm(at: str = "al") -> None:
    ss.pop("al_problem", None)
    got = ss.get("al_code") or {}
    if not got or time.time() > got["until"] or got["tries"] >= CODE_TRIES:
        ss.pop("al_code", None)
        ss["al_problem"] = "That code no longer works. Ask for a new one."
    elif not _secrets.compare_digest(re.sub(r"\D", "", ss.get(f"{at}_typed", "")), got["code"]):
        got["tries"] += 1
        ss["al_problem"] = "That is not the code."
    else:
        ss["al_who"] = got["email"]
        ss.pop("al_code", None)
        for k in ("al_industries", "al_documents"):
            ss.pop(k, None)


def alerts_leave() -> None:
    for k in ("al_who", "al_where", "al_state", "al_code", "al_problem", "al_done", "al_industries", "al_documents"):
        ss.pop(k, None)


def alerts_companies(positions: list) -> tuple:
    """([{company, ticker, cik, industry}], [names SEC does not have]) for the portfolio that is open."""
    rows, missing, names = {}, [], sec_company_list()
    if not names:
        raise sec_filings.SecError(SEC_DOWN)
    for p in positions:
        hit = sec_facts.match(p.ticker, p.company, names)
        if hit is None:
            missing.append(p.company)
        else:
            rows.setdefault(int(hit[2]), {"company": p.company, "ticker": hit[0], "cik": int(hit[2]), "industry": falerts.industry_of(p.industry)})
    return list(rows.values()), list(dict.fromkeys(missing))


def alerts_follow(positions: list, name: str) -> None:
    """Changes the companies for everyone who gets alerts: the owner only (checked here too, not just by hiding the buttons)."""
    ss.pop("al_done", None)
    ss.pop("al_problem", None)
    if not falerts.is_owner(ss.get("al_who", "")):
        ss["al_problem"] = "Only the owner can change the portfolio."
        return
    try:
        rows, missing = alerts_companies(positions)
        if not rows:
            raise sec_filings.SecError("None of these companies was found on SEC EDGAR.")
        falerts.follow(saved_store(), rows, name=name)
    except Exception as e:                                   # noqa: BLE001  (see saved_store)
        ss["al_problem"] = str(e)
        return
    ss.pop("al_state", None)
    ss["al_done"] = f"Alerts now follow the {name}: {len(rows)} companies." + (f" Not found on SEC EDGAR: {', '.join(missing)}." if missing else "")


def alerts_follow_example() -> None:
    alerts_follow(pf.read_sheet(pf.example_sheet(), pf.EXAMPLE_SHEET.name)[0], ALERTS_EXAMPLE)


def alerts_test(followed: list) -> None:
    """One email to the owner with the latest filing of a few companies. It does not count as sent."""
    ss.pop("al_done", None)
    ss.pop("al_problem", None)
    who = ss.get("al_who", "")
    if not falerts.is_owner(who):
        ss["al_problem"] = "Only the owner can send a test."
        return
    found = falerts.newest(followed)
    if not found:
        ss["al_problem"] = "SEC gave no filings just now. Try again in a minute."
        return
    subject, text, body = falerts.letter(found)
    try:
        falerts.send(who, f"Test: {subject}", text, body)
    except falerts.AlertError as e:
        ss["al_problem"] = str(e)
        return
    ss["al_done"] = f"Test email sent to {who}."


def alerts_save() -> None:
    ss.pop("al_done", None)
    ss.pop("al_problem", None)
    try:
        falerts.save_person(saved_store(), falerts.Person(ss["al_who"], list(ss.get("al_industries") or []), list(ss.get("al_documents") or [])))
    except Exception as e:                                   # noqa: BLE001
        ss["al_problem"] = str(e)
        return
    ss.pop("al_state", None)
    ss["al_done"] = f"Saved. New filings go to {ss['al_who']}."


def alerts_stop() -> None:
    who = ss.get("al_who")
    try:
        falerts.stop(saved_store(), who)
    except Exception as e:                                   # noqa: BLE001
        ss["al_problem"] = str(e)
        return
    alerts_leave()
    ss["al_done"] = f"Stopped. {who} gets no more emails."


def alerts_messages(at: str = "al") -> None:
    if ss.get("al_where", "al") != at:                       # said where the person is signing in, not in every box
        return
    if ss.get("al_problem"):
        st.warning(md(ss["al_problem"]))
    if ss.get("al_done"):
        st.success(md(ss["al_done"]))


def alerts_sign_in(at: str = "al", narrow: bool = False) -> None:
    """An email and the code sent to it. Also the lock of the saved portfolios (ui/trades.py): `at` names the box, narrow stacks it."""
    if narrow:
        st.text_input("Your email", key=f"{at}_email", placeholder="name@example.com")
        st.button("Email me a code", key=f"{at}_ask", type="primary", on_click=alerts_ask, args=(at,), width="stretch")
        if ss.get("al_code") and ss.get("al_where") == at:
            st.text_input("The code in that email", key=f"{at}_typed", max_chars=12)
            st.button("Confirm", key=f"{at}_confirm", type="primary", on_click=alerts_confirm, args=(at,), width="stretch")
        alerts_messages(at)
        return
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    c1.text_input("Your email", key="al_email", placeholder="name@example.com")
    c2.button("Email me a code", key="al_ask", type="primary", on_click=alerts_ask, width="stretch")
    if ss.get("al_code") and ss.get("al_where", "al") == at:
        c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
        c1.text_input("The code in that email", key="al_typed", max_chars=12)
        c2.button("Confirm", key="al_confirm", type="primary", on_click=alerts_confirm, width="stretch")


def alerts_choices(positions: list) -> None:
    try:
        if "al_state" not in ss:                             # read once, not at every click
            store = saved_store()
            ss["al_state"] = falerts.load_person(store, ss["al_who"]), falerts.companies(store), falerts.source(store)
        mine, followed, source = ss["al_state"]
    except Exception as e:                                   # noqa: BLE001
        st.error(md(f"Your alerts could not be read: {e}"))
        return
    ss.setdefault("al_industries", mine.industries if mine else [])
    ss.setdefault("al_documents", mine.documents if mine else [])
    c1, c2 = st.columns(2)
    c1.multiselect("Industries", falerts.INDUSTRIES, key="al_industries", placeholder="Any industry")
    c2.multiselect("Documents", falerts.DOCUMENTS, key="al_documents", placeholder="Any document")
    c1, c2, c3 = st.columns(3)
    c1.button("Save my alerts", key="al_save", type="primary", on_click=alerts_save, width="stretch")
    if mine:
        c2.button("Stop my alerts", key="al_stop", on_click=alerts_stop, width="stretch")
    c3.button("Use another email", key="al_leave", on_click=alerts_leave, width="stretch")
    if followed:
        with st.expander(f"Companies followed ({len(followed)})"):
            for name in falerts.INDUSTRIES + [""]:
                got = sorted(c["company"] for c in followed if c.get("industry", "") == name)
                if got:
                    st.markdown(md(f"**{name or 'Sent only with Any industry'}:** {', '.join(got)}"))
    else:
        st.caption("The portfolio to follow has not been chosen yet. Emails start once it is.")
    if falerts.is_owner(ss["al_who"]):
        alerts_owner(positions, followed, source)


def alerts_owner(positions: list, followed: list, source: dict) -> None:
    """The owner's box: which portfolio everyone's alerts follow, and a test email. Nobody else sees it."""
    with st.container(border=True):
        now = f"{source.get('name') or 'chosen earlier'} ({len(followed)} companies)" if followed else "none yet"
        st.markdown(md(f"**Portfolio the alerts follow:** {now}"))
        st.caption("Only you see this box. A change applies to everyone who gets alerts.")
        own = bool(positions) and not ss.get("pf_using_example")
        c1, c2, c3 = st.columns(3)
        c1.button("Use the example", key="al_example", on_click=alerts_follow_example, width="stretch",
                  disabled=source.get("name") == ALERTS_EXAMPLE and bool(followed))
        c2.button("Use my holdings", key="al_follow", on_click=alerts_follow, args=(positions, ALERTS_OWN), width="stretch",
                  disabled=not own, help=None if own else "Upload your holdings sheet on the left first.")
        c3.button("Send me a test email", key="al_test", on_click=alerts_test, args=(followed,), width="stretch", disabled=not followed)


def pf_alerts(positions: list) -> None:
    """Email Alerts, under the release dates."""
    st.markdown("### Email Alerts")
    if not falerts.can_send():
        st.info("Email alerts are not switched on yet: the app needs an email account to send from.")
        return
    st.caption("An email when a company in the portfolio files something new with SEC.")
    if ss.get("al_who"):
        st.markdown(f"<b>{esc(ss['al_who'])}</b>", unsafe_allow_html=True)
        alerts_choices(positions)
    else:
        alerts_sign_in()
    alerts_messages()
