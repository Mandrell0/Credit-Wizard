"""Credit Wizard screens: the Portfolio Allocation tab of Monitor a Position (Milestone 21). Step 1: the most the fund may hold of
each thing, beside what it holds now. The limits and the checks are in engine/allocation.py.

Run by app.py in its own namespace, in order (see ui/__init__.py). This file only defines things."""
from __future__ import annotations

from engine import allocation as pa_engine

PA_MONEY = {"pa_treasuries": "Treasuries ($)", "pa_cash": "Cash ($)"}
PA_WORDS = {"over": "red", "near": "yellow", "ok": "green"}


def pa_money() -> tuple:
    """(Treasuries, cash) in $, as typed in; None for one not given. Kept when the person leaves this function and comes back."""
    kept = ss.get("pa_kept") or {}
    return tuple(ss.get(k, kept.get(k)) for k in PA_MONEY)


def pa_other():
    """Treasuries plus cash in $, or None until both are given."""
    got = pa_money()
    return None if None in got else sum(got)


def pa_start(treasuries=None, cash=None) -> None:
    """Another portfolio was opened: its own Treasuries and cash, or none."""
    ss["pa_kept"] = dict(zip(PA_MONEY, (treasuries, cash)))
    ss.update(ss["pa_kept"])


def pa_inputs() -> tuple:
    kept = ss.get("pa_kept") or {}
    for col, (key, label) in zip(st.columns(4), PA_MONEY.items()):
        if key not in ss:
            ss[key] = kept.get(key)
        col.number_input(label, min_value=0.0, step=10000.0, format="%.0f", key=key, placeholder="$",
                         help="What the fund holds today. Type 0 if none. Buying or selling a bond in the app does not change it. "
                              "Saved with the portfolio.")
    ss["pa_kept"] = {k: ss.get(k) for k in PA_MONEY}
    return pa_money()


def pa_row(r, known: bool) -> dict:
    share = lambda x: "n.a." if x is None else f"{x:.1%}"                                                      # noqa: E731
    limit = "No limit" if r.limit is None else "Not allowed" if not r.limit else f"{r.limit:.0%}"
    if not known:
        return R(r.name, [C(limit)])
    room = "n.a." if r.room is None else f"Over by {share(-r.room)}" if r.status == "over" else share(max(r.room, 0.0))
    return R(r.name, [C(limit), C(share(r.held), PA_WORDS.get(r.status, ""), hover=r.note), C(room)])


def pa_limits(s) -> None:
    """Our Maximums: one table, each limit beside what is held now (when a portfolio is open)."""
    st.markdown("#### Our Maximums")
    treasuries, cash = pa_inputs() if s is not None else (None, None)
    rows = []
    for sec in pa_engine.check(s, treasuries, cash):
        rows.append(R(f"{sec.title} (share of the {sec.of})", [""] * (3 if s is not None else 1), cls="total"))
        rows += [pa_row(r, s is not None) for r in sec.rows]
    table(["Maximum"] + (["We hold now", "Room left"] if s is not None else []), rows, first="", slide=False, look="fit",
          col_tips=["The most we may hold: a cautious starting choice for a new fund, not a target"])
    if s is not None and pa_other() is None:
        st.caption("Type in Treasuries and cash to check the first group.")
    for m in (s.missing if s is not None else []):
        st.caption(md(f"Left out: {m}."))


def pa_tab(positions: list, points: list) -> None:
    s = pf.summary(pf.value(positions, pf_latest(points), sources=ss.get("pf_sources")), pa_other()) if positions else None
    pa_limits(s)
