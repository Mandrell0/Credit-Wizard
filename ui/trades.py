"""Credit Wizard screens: changing the portfolio (Manage the Portfolio, top right) and saved portfolios (left column). A change is
a buy or a sell kept on top of the holdings (engine/portfolio_trades.py), so every tab is worked out from the changed portfolio.

Run by app.py in its own namespace, in order (see ui/__init__.py). This file only defines things."""
from __future__ import annotations

from engine import portfolio_trades as pt_trades

NO_PORTFOLIO = "None"
TR_NEW = "A bond not in the portfolio"


# ------------------------------------------------------------------------------------------------ the changes
def tr_apply(positions: list, points: list) -> tuple:
    """(positions, points) after the saved and the unsaved trades. Another portfolio opened: the unsaved ones go."""
    if ss.get("tr_base") != ss.get("pf_base_id"):
        ss["tr_base"], ss["tr_new"] = ss.get("pf_base_id"), []
        pa_start(*(ss.get("tr_money") or ()))
    trades = list(ss.get("tr_saved") or []) + list(ss.get("tr_new") or [])
    now, ss["pf_sold"] = pt_trades.apply(positions, trades)
    ss["tr_points"] = pt_trades.prices(points, trades)
    return now, ss["tr_points"]


def tr_groups(valued: list, day=None) -> dict:
    """{bond's key: {"label", "par", "price", "p"}} of the bonds held, each once however many times it was bought. day: only what
    was bought by then."""
    out = {}
    for v in valued:
        if not v.p.par or (day and not pt_trades.owned(v.p, day)):
            continue
        g = out.setdefault(pt_trades.key_of(v.p), {"label": v.p.label, "par": 0.0, "price": v.price, "p": v.p})
        g["par"] += v.p.par
    return out


@st.fragment
def tr_bar(valued: list) -> None:
    """Top of Manage the Portfolio: Change Portfolio on the right; once something changed, what changed, Save New Portfolio and
    Discard Changes."""
    new = ss.get("tr_new") or []
    if ss.get("tr_msg"):
        st.success(md(ss.pop("tr_msg")))
    with st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
        if new:
            st.markdown(md(f"**{len(new)} unsaved change{'s' if len(new) != 1 else ''}**"), width="content")
            if st.button("Save New Portfolio", key="tr_save", type="primary"):
                tr_save_dialog()
            if st.button("Discard Changes", key="tr_discard"):
                ss["tr_new"] = []
                st.rerun()                                       # the whole page, not just this row
        if st.button("Change Portfolio", key="tr_change", icon=":material/swap_horiz:"):
            tr_pick_side("")
            tr_dialog(valued)
    for t in new:
        st.caption(md(f"{'Bought' if t.side == 'buy' else 'Sold'} **{t.label}**: {_money(t.par)} face value at {t.price:g}"
                      + ("" if t.day == dt.date.today() else f" on {t.day}")))
    if ss.pop("tr_open", None):                                  # tests: every click there runs the whole page, which closes a pop-up
        tr_dialog(valued)


@st.dialog("Change the Portfolio")
def tr_dialog(valued: list) -> None:
    """First buy or sell, then the bond and how much. Both steps in one pop-up: it never waits for the page behind it."""
    if ss.get("tr_side"):
        tr_form(ss["tr_side"], valued)
        return
    st.write("Do you want to buy or sell?")
    a, b = st.columns(2)
    for col, side in ((a, "buy"), (b, "sell")):
        col.button(side.title(), key=f"tr_{side}", type="primary", width="stretch", on_click=tr_pick_side, args=(side,))


def tr_pick_side(side: str) -> None:
    for k in [k for k in ss if str(k).startswith("tr_in_")]:
        del ss[k]
    ss["tr_side"] = side


def _tr_day() -> dt.date:
    return ss.get("tr_in_day") or dt.date.today()


def _tr_per_100() -> float:
    b = ss["tr_basis"]
    cpn, mat = (ss.get("tr_in_coupon"), ss.get("tr_in_maturity")) if b["new"] else (b["coupon"], b["maturity"])
    price = ss.get("tr_in_price")
    return price + pt_trades.accrued(cpn, mat, _tr_day()) if price else 0.0


def _tr_from_par() -> None:
    """The amount changed: the percent follows."""
    b, par = ss["tr_basis"], ss.get("tr_in_par") or 0.0
    pct = par / b["held"] * 100 if b["side"] == "sell" and b["held"] else pt_trades.share(par, _tr_per_100(), b["value"])
    ss["tr_in_pct"] = min(round(pct, 2), b["most"])


def _tr_from_pct() -> None:
    """The percent changed: the amount follows, to the nearest $1,000."""
    b, pct = ss["tr_basis"], ss.get("tr_in_pct") or 0.0
    if b["side"] == "sell":
        ss["tr_in_par"] = b["held"] if pct >= 100 else min(b["held"], pt_trades.step(b["held"] * pct / 100))
    else:
        ss["tr_in_par"] = pt_trades.par_for(pct, _tr_per_100(), b["value"])


def _tr_other_bond(prices: dict) -> None:
    """Another bond or another day: its price then (today's, or the last one known on a past day), and the amount starts again."""
    key, day = ss.get("tr_in_bond"), _tr_day()
    ss["tr_in_par"], ss["tr_in_pct"] = 0.0, 0.0
    ss["tr_in_price"] = prices.get(key) if day >= dt.date.today() else pt_trades.price_on(ss.get("tr_points") or [], key, day)


def tr_form(side: str, valued: list) -> None:
    st.markdown(f"**{side.title()} a bond**")
    groups = tr_groups(valued)
    names = list(groups) + ([TR_NEW] if side == "buy" else [])
    if not names:
        st.info("There is nothing to sell.")
        return
    prices = {k: g["price"] for k, g in groups.items()}
    if ss.get("tr_in_bond") not in names:
        ss["tr_in_bond"] = names[0]
        _tr_other_bond(prices)
    pick = st.selectbox("Bond", names, key="tr_in_bond", format_func=lambda k: groups[k]["label"] if k in groups else k,
                        on_change=_tr_other_bond, args=(prices,))
    ss.setdefault("tr_in_day", dt.date.today())
    st.date_input("Trade date", key="tr_in_day", min_value=dt.date(2000, 1, 1), max_value=dt.date.today(), on_change=_tr_other_bond, args=(prices,))
    if side == "sell":
        groups = {**groups, pick: tr_groups(valued, _tr_day()).get(pick) or {**groups[pick], "par": 0.0}}
        if not groups[pick]["par"]:
            st.caption("We did not hold it yet on that day.")
    g, new = groups.get(pick), pick == TR_NEW
    ss["tr_basis"] = {"side": side, "new": new, "held": g["par"] if g else 0.0, "value": sum(v.market_value or 0.0 for v in valued),
                      "coupon": g["p"].coupon if g else None, "maturity": g["p"].maturity if g else None,
                      "most": 100.0 if side == "sell" else 99.0}
    b, bond, missing = ss["tr_basis"], None, []
    if new:
        bond, missing = _tr_new_bond()
    price = st.number_input("Price", min_value=1.0, max_value=300.0, value=None, step=0.25, key="tr_in_price", on_change=_tr_from_par,
                            help="Per 100 of face value, without accrued interest.")
    c1, c2 = st.columns(2)
    c1.number_input("Percent of the position" if side == "sell" else "Percent of the portfolio", min_value=0.0, max_value=b["most"], step=5.0,
                    key="tr_in_pct", format="%.2f", on_change=_tr_from_pct, disabled=side == "buy" and not (price and b["value"]),
                    help="How much of what we hold to sell." if side == "sell" else "This buy's share of the portfolio's value once it is in.")
    c2.number_input("Amount ($ face value)", min_value=0.0, max_value=b["held"] if side == "sell" else None, step=25000.0, key="tr_in_par",
                    format="%.0f", on_change=_tr_from_par)
    par = ss.get("tr_in_par") or 0.0
    if par and price:
        cash = par * _tr_per_100() / 100
        st.caption(md(f"You {'receive' if side == 'sell' else 'pay'} about **{_money(cash)}** with accrued interest."
                      + (f" {_money(b['held'] - par)} of {_money(b['held'])} is left." if side == "sell" else "")))
    if missing:
        st.caption(md(f"Still to fill in: {', '.join(missing)}."))
    if st.button("Update Portfolio", key="tr_go", type="primary", width="stretch", disabled=bool(missing) or not par or not price):
        if bond is not None:
            old = groups.get(pt_trades.key_of(bond))                       # typed in, but held already: the sheet's details are used
            bond = None if old else bond
            pick, label = (pt_trades.key_of(old["p"]), old["label"]) if old else (pt_trades.key_of(bond), bond.label)
        else:
            label = g["label"]
        ss["tr_new"] = list(ss.get("tr_new") or []) + [pt_trades.Trade(side, _tr_day(), pick, par, price, label, bond)]
        st.rerun()


def _tr_new_bond() -> tuple:
    """(the bond typed in or None, what is still missing)."""
    a, b = st.columns(2)
    company = a.text_input("Company", key="tr_in_company").strip()
    ticker = b.text_input("Ticker", key="tr_in_ticker").strip().upper()
    coupon = a.number_input("Coupon (%)", min_value=0.0, max_value=25.0, value=None, step=0.125, format="%.3f", key="tr_in_coupon",
                            on_change=_tr_from_par)
    maturity = b.date_input("Maturity", value=None, min_value=_tr_day() + dt.timedelta(days=7), max_value=dt.date(2100, 12, 31),
                            key="tr_in_maturity", on_change=_tr_from_par)
    cusip = a.text_input("CUSIP", key="tr_in_cusip", help="Without it, the returns over time leave this bond out.").strip().upper()
    rating = b.text_input("Rating", key="tr_in_rating", placeholder="e.g. BB").strip().upper()
    industry = a.text_input("Industry", key="tr_in_industry").strip()
    calls = b.text_input("Call schedule", key="tr_in_calls", placeholder="2027 103.250%; 2028 100%").strip()
    missing = [w for w, ok in (("company", company), ("coupon", coupon is not None), ("maturity", maturity)) if not ok]
    if cusip and not re.fullmatch(r"[0-9A-Z]{8,9}", cusip):
        missing.append("a CUSIP of 9 letters and numbers")
    if missing:
        return None, missing
    return pf.Position(company, ticker, cusip, f"{coupon:.3f}% notes due {maturity.year}", coupon, maturity, rating=rating, industry=industry,
                       calls=calls), []


# ------------------------------------------------------------------------------------------------ saved portfolios
@st.cache_data(ttl=60, show_spinner=False)
def _tr_names(version: int, key: str) -> list:
    return [n.removesuffix(".json") for n in saved_store().names(pt_trades.FOLDER, saved_docs.READINGS) if n.endswith(".json")]


@st.cache_data(show_spinner=False, ttl=60, max_entries=20)
def _tr_file(name: str, version: int, key: str) -> bytes:
    return saved_store().read(pt_trades.FOLDER, saved_docs.READINGS, f"{name}.json")


def _tr_at() -> tuple:
    return ss.get("portfolio_version", 0), saved_docs.store_key(SAVED_DIR)


def tr_allowed() -> bool:
    """Anyone can open a saved portfolio; saving one takes an approved address, confirmed by its code."""
    return pt_trades.may_save(ss.get("al_who", ""))


def tr_lock(at: str) -> bool:
    """True when this person may save portfolios; else the sign-in, or why saving is locked."""
    if tr_allowed():
        return True
    if not (falerts.can_send() and pt_trades.approved()):
        st.caption("🔒 Saving is locked until the app's secrets say who may save (ALERT_OWNER, PORTFOLIO_EMAILS) and can email codes "
                   "(ALERT_EMAIL, ALERT_PASSWORD).")
    elif ss.get("al_who"):
        st.caption(md(f"🔒 {ss['al_who']} is not approved to save portfolios."))
        st.button("Use another email", key=f"{at}_leave", on_click=alerts_leave)
    else:
        st.caption("🔒 Approved emails only.")
        alerts_sign_in(at, narrow=True)
    return False


def tr_saved_names() -> list:
    try:
        return _tr_names(*_tr_at())
    except Exception:                     # noqa: BLE001  (see saved_store): Saved Companies says what is wrong
        return []


def tr_load():
    """The saved portfolio picked on the left, or None."""
    ss["tr_money"] = None
    if ss.get("saved_portfolio_next"):                       # saved a moment ago: picked by itself
        ss["saved_portfolio"] = ss.pop("saved_portfolio_next")
    name = ss.get("saved_portfolio")
    if not name or name == NO_PORTFOLIO:
        return None
    try:
        data = _tr_file(name, *_tr_at())
        got = pt_trades.unpack(data)
    except Exception as e:                # noqa: BLE001  (see saved_store)
        st.warning(md(f"The saved portfolio {name} could not be opened ({type(e).__name__})."))
        return None
    ss["tr_prices_to"] = max((pt.day for pt in got.points), default=got.day)
    ss["pf_base_id"] = ("saved", name, docs_engine.fingerprint(data))
    ss["tr_money"] = (got.treasuries, got.cash)
    return got


def tr_unpick() -> None:
    """A sheet uploaded or the example ticked after a saved portfolio was picked: the newer choice is used."""
    if ss.get("pf_sheet") is not None or ss.get("pf_example"):
        ss["saved_portfolio"] = NO_PORTFOLIO


def tr_save(name: str) -> str:
    """Saves the portfolio on screen under this name and picks it. Returns what went wrong, or ""."""
    if not tr_allowed():
        return "Only approved emails can save portfolios."
    file, base = pt_trades.file_of(name), ss.get("pf_base")
    if not file:
        return "Type a name first."
    if file.lower() == f"{NO_PORTFOLIO.lower()}.json":
        return "Pick another name."
    if not base:
        return "Open a portfolio first."
    trades = list(ss.get("tr_saved") or []) + list(ss.get("tr_new") or [])
    try:
        saved_store().save(pt_trades.FOLDER, [(saved_docs.READINGS, file, pt_trades.pack(base["positions"], base["points"], trades, base["example"], money=pa_money()))])
    except Exception as e:                # noqa: BLE001  (see saved_store)
        return f"The portfolio was not saved: {e}"
    ss["portfolio_version"] = ss.get("portfolio_version", 0) + 1
    _tr_names.clear()                                        # other open pages see it at once too
    _tr_file.clear()
    ss["saved_portfolio_next"] = file.removesuffix(".json")
    ss["tr_msg"] = f"Saved as {ss['saved_portfolio_next']}."
    return ""


def _tr_name_box(key: str) -> str:
    picked = ss.get("saved_portfolio")
    if key not in ss and picked and picked != NO_PORTFOLIO:
        ss[key] = picked
    name = st.text_input("Portfolio name", key=key, placeholder="e.g. CREDIT Fund")
    if pt_trades.file_of(name).removesuffix(".json").lower() in [n.lower() for n in tr_saved_names()]:
        st.caption(md(f"Replaces the saved {name.strip()}. Type another name to keep both."))
    return name


@st.dialog("Save New Portfolio")
def tr_save_dialog() -> None:
    if not tr_lock("trd"):
        return
    name = _tr_name_box("tr_name")
    if st.button("Save", key="tr_save_go", type="primary", width="stretch"):
        problem = tr_save(name)
        if problem:
            st.error(md(problem))
        else:
            st.rerun()


def tr_saved_box() -> None:
    """Left column: open a saved portfolio (anyone), or save the one on screen (approved addresses)."""
    st.header("Saved Portfolios")
    names = [NO_PORTFOLIO] + tr_saved_names()
    if ss.get("saved_portfolio") not in names:
        ss["saved_portfolio"] = NO_PORTFOLIO
    st.selectbox("Load a saved portfolio", names, key="saved_portfolio")
    if ss["saved_portfolio"] != NO_PORTFOLIO:
        st.caption(f"Prices up to {ss.get('tr_prices_to', '')}.")
    with st.expander("Save this portfolio for next time"):
        if not tr_lock("trs"):
            return
        name = _tr_name_box("tr_name_left")
        if st.button("Save", key="tr_save_left", type="primary"):
            problem = tr_save(name)
            if problem:
                st.error(md(problem))
            else:
                st.rerun()
        st.caption(f"Saved {saved_store().where}. Anyone using the app can open it.")
        st.button("Sign out", key="trs_out", on_click=alerts_leave)
