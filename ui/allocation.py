"""Credit Wizard screens: the Portfolio Allocation tab of Monitor a Position (Milestone 21): the most the fund may hold of
each thing, then the market, the rating tranches and the industries, each with a button that gets today's numbers and sets a target.
The limits are in engine/allocation.py, the scores and targets in engine/market_read.py and engine/industry_read.py, the web research in
engine/market_research.py.

Run by app.py in its own namespace, in order (see ui/__init__.py). This file only defines things."""
from __future__ import annotations

import dataclasses

from engine import allocation as pa_engine
from engine import industry_read as pa_ir
from engine import industry_spread as pa_is
from engine import market_read as pa_mr
from engine import market_research as pa_web_engine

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
    for kind in PA_KINDS:
        pa_section(kind, s)


# ------------------------------------------------------------------------------------------------ the three researched sections
PA_KINDS = {"market": ("Current Market", "Research the market"), "tranches": ("Tranches", "Research the tranches"),
            "industries": ("Industries", "Research the industries")}
PA_SCORE = {-2: "red", -1: "yellow", 0: "", 1: "green", 2: "green"}


def pa_curve(data: dict, day) -> dict:
    """{years: Treasury yield in %} on that day."""
    got = {y: pa_mr.At(data[sid], day).now() for y, sid in pa_ir.CURVE.items() if sid in data}
    return {y: v[1] for y, v in got.items() if v}


def pa_research(kind: str) -> None:
    """The button: today's numbers, kept in the session as {"when", signals...}."""
    today, bar = dt.date.today(), st.progress(0.0, "Getting today's numbers")
    try:
        if kind != "industries":
            data = pa_mr.load(pa_mr.MARKET_IDS, today, tick=bar.progress)
            got = {"market": pa_mr.market(data, today), "tranches": pa_mr.tranches(data, today), "missing": [i for i in pa_mr.MARKET_IDS if i not in data]}
        else:
            data = pa_mr.load(pa_ir.IDS, today, tick=lambda x: bar.progress(x * .4, "Getting today's numbers"))
            year, now, before = pa_ir.periods(today)
            books = pa_ir.companies(year, now, before, tick=lambda x: bar.progress(.4 + x * .3, "Reading every company's debts at SEC"))
            bar.progress(.75, "Working out what each industry's bonds pay")
            spreads = pa_is.read(lambda day: pa_curve(data, day))
            got = {"activity": pa_ir.activity(data, today), "debts": pa_ir.debt_signals(books, year, pa_ir.past()), "spreads": spreads,
                   "missing": [i for i in pa_ir.IDS if i not in data] + ([] if books else ["SEC's company figures"]) + ([] if spreads else ["industry spreads"])}
    finally:
        bar.empty()
    ss[f"pa_got_{kind}"] = {**got, "when": today.isoformat()}


def pa_web(kind: str) -> dict:
    """{subject: [Signal]} from the AI's reply, once its quotes were looked up."""
    return pa_web_engine.signals(kind, ss.get(f"pa_items_{kind}") or [])


def pa_bullets(signals: list) -> None:
    groups = {}
    for s in signals:
        groups.setdefault(s.group, []).append(s)
    for g, rows in groups.items():
        lines = []
        for s in rows:
            src = f" ([source]({s.source}))" if s.source.startswith("https://") and not re.search(r"[\s()<>\[\]]", s.source) else ""
            lines.append(f"- {md(s.happening)} **For us:** {md(s.impact)}{src}" + ("" if s.checked else " *(Not checked, so not counted.)*"))
        st.markdown(f"**{md(g)}**\n" + "\n".join(lines))


def pa_how(signals: list, key: str) -> None:
    """Every measure with its score; the cut-offs on hover."""
    with st.expander("How the target was set"):
        rows = []
        for g in dict.fromkeys(s.group for s in signals if s.checked):
            mine = [s for s in signals if s.group == g and s.checked]
            rows.append(R(g, [C(f"{sum(s.score for s in mine) / len(mine):+.1f}"), ""], cls="total"))
            rows += [R(s.name, [C(f"{s.score:+d}" if s.score else "0", PA_SCORE[s.score], hover=s.cuts), C(s.date)]) for s in mine]
        table(["Score", "Date"], rows, first="", slide=False, look="fit",
              col_tips=["From -2 (be careful) to +2 (take more), by fixed cut-offs: hover a score to see them"])


def pa_targets(target: dict, limits: dict, held: dict) -> None:
    """The targets beside the maximums and what is held now (shares as 0-1; None when not known)."""
    rows = []
    for n, t in target.items():
        h = held.get(n)
        gap = None if h is None else t - h * 100
        rows.append(R(n, [C(f"{t}%"), C(f"{limits[n]:.0%}"), C("n.a." if h is None else f"{h:.1%}"),
                          C("n.a." if gap is None else "On target" if abs(gap) < 1 else f"{'Add' if gap > 0 else 'Cut'} {abs(gap):.0f} point{'' if round(abs(gap)) == 1 else 's'}")]))
    table(["Target now", "Maximum", "We hold now", "To reach it"], rows, first="", slide=False, look="fit")
    st.caption("An estimate to discuss, from fixed rules. Not investment advice.")


def pa_web_box(kind: str, facts: list) -> None:
    """The free research: a file for the person's own AI, its reply, and what its quotes were worth."""
    items = ss.get(f"pa_items_{kind}") or []
    with st.expander("Add web research" + (f" ({sum(i.found for i in items)} of {len(items)} findings checked)" if items else "")):
        st.markdown(AI_LINE)
        ai_choice(f"pa_{kind}")
        download("Download the file", pa_web_engine.research_file(kind, facts), file_name=f"{kind}_research.txt", mime="text/plain", key=f"pa_dl_{kind}",
                 type="primary", what=f"{kind} research file for your AI", ai=True)
        st.code(pa_web_engine.MESSAGE, language=None, wrap_lines=True)
        reply = st.text_area("Paste the AI's reply here, then press Ctrl + Enter", key=f"pa_reply_{kind}", height=120)
        if (reply or "").strip() and ss.get(f"pa_read_{kind}") != reply:
            ss[f"pa_read_{kind}"] = reply
            try:
                found = pa_web_engine.read(kind, reply)
            except pa_web_engine.ReplyError as e:
                st.error(md(str(e)))
                return
            with st.spinner("Opening each page and looking for its quote"):
                ss[f"pa_items_{kind}"] = pa_web_engine.check(found)
            st.rerun()
        bad = [i for i in items if not i.found]
        if bad:
            st.markdown("**Shown but not counted**\n" + "\n".join(f"- {md(i.subject)}, {md(i.happening)} ({md(i.why)})" for i in bad))


def pa_section(kind: str, s) -> None:
    title, button = PA_KINDS[kind]
    st.divider()
    st.markdown(f"#### {title}")
    if st.button(button, key=f"pa_go_{kind}", type="primary"):
        pa_research(kind)
    got = ss.get(f"pa_got_{kind}")
    if not got:
        return
    st.caption(f"Numbers from {got['when']}." + (md(f" Not available today, so left out: {', '.join(got['missing'])}.") if got["missing"] else ""))
    held = {r.name: r.held for sec in pa_engine.check(s, *pa_money()) for r in sec.rows}
    web = pa_web(kind)
    if kind == "industries":
        pa_industries(got, web, held)
        return
    if kind == "market":
        signals = got["market"] + [x for v in web.values() for x in v]
        target, limits, known = pa_mr.mix_target(signals), pa_engine.MIX_MAX, [x for x in signals if x.checked]
    else:
        signals = got["tranches"] + [x for v in web.values() for x in v]
        target, limits, known = pa_mr.tranche_target(got["market"], signals), pa_engine.TRANCHE_MAX, [x for x in got["market"] + signals if x.checked]
    if not known:
        st.warning("FRED gave no numbers, so there is no target. Try again in a minute.")
        return
    pa_targets(target, limits, held)
    pa_bullets(signals)
    pa_how(signals, kind)
    if kind == "tranches":
        st.caption("The economy, credit stress and interest rate scores from Current Market count here too.")
    pa_web_box(kind, [x.happening for x in got[kind]])


def pa_industries(got: dict, web: dict, held: dict) -> None:
    sp, typed = got["spreads"], {i: ss.get(f"pa_sp_{i}") for i in pa_engine.INDUSTRIES}
    if sum(bool(v) for v in typed.values()) >= 3:
        pay = pa_ir.spread_signals(typed, dt.date.today().isoformat())
    else:
        pay = pa_ir.spread_signals(sp.now, sp.day.isoformat(), sp.url, sp.before) if sp else {}
    past = pa_ir.default_signals()
    signals = {i: got["activity"].get(i, []) + past.get(i, []) + got["debts"].get(i, []) + pay.get(i, []) + web.get(i, []) for i in pa_engine.INDUSTRIES}
    if not any(signals.values()):
        st.warning("Neither FRED nor SEC answered, so there is no target. Try again in a minute.")
        return
    pa_targets(pa_ir.target(signals), dict.fromkeys(pa_engine.INDUSTRIES, pa_engine.INDUSTRY_MAX), held)
    for i, mine in signals.items():
        avg = pa_mr.average(mine)
        words, colour = pa_ir.verdict(avg)
        dot = {"green": "🟢", "yellow": "🟠", "red": "🔴"}.get(colour, "⚪")
        with st.expander(f"{dot} {i}: {words}"):
            pa_bullets(mine)
    pa_how([dataclasses.replace(x, group=f"{i}: {x.group}") for i, v in signals.items() for x in v], "industries")
    with st.expander("Newer spreads (optional)"):
        st.caption("In % over Treasuries, for example from Bloomberg. Used instead of the fund report once three are filled in. Never saved.")
        for col, i in zip(st.columns(len(pa_engine.INDUSTRIES)), pa_engine.INDUSTRIES):
            col.number_input(i, min_value=0.0, max_value=40.0, value=None, step=0.1, key=f"pa_sp_{i}")
    pa_web_box("industries", [f"{i}: {x.happening}" for i in signals for x in got["activity"].get(i, []) + got["debts"].get(i, []) + pay.get(i, [])])
