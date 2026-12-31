"""Credit Wizard screens: debt and recovery boxes, the bond picker.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# =================================================================== results

def recovery_box() -> None:
    with st.expander("Change the recovery assumptions (S&P method)"):
        debt_inputs(ss.base_bundle, draw=True)


def picked_bond(company: str, opts: list, box: str) -> None:
    key = bonds.find(opts, ss.get(box))
    if key:
        save_bond_choice(company, key)


def show_bond_picker() -> None:
    """'Bond we're analyzing': every bond in the 10-Q (and any bond an indenture names), with warnings when
    the choice is not clear-cut. The choice is remembered for the company."""
    opts, opt = bond_opts, bond_choice.option
    if not opts or opt is None:
        return
    company = base_terms.get("company") or ""
    labels = {o.key: o.label for o in opts}
    saved = load_bond_choices().get(ai.company_key(company) or company) in labels
    if len(opts) > 1:
        st.selectbox("Bond we're analyzing", list(labels), index=list(labels).index(opt.key), format_func=lambda k: labels.get(k, k),
                     key=BOND_KEY, on_change=picked_bond, args=(company, opts, BOND_KEY),
                     help="Every result follows this choice: the title, coupon and maturity, pricing, expected "
                          "loss, refinancing, the slides and the downloads. The bond covenants come from the "
                          "bond's own indenture, when it has been uploaded.")
        if not saved:
            c1, c2 = st.columns([3, 1])
            c1.info(md(f"{company} has {len(opts)} bonds. Pick the one you're pitching; your choice is remembered."))
            if c2.button("Confirm", key="bond_ok", help="This is the right bond: keep it and stop asking."):
                save_bond_choice(company, opt.key)
                st.rerun()
    else:
        st.caption(md(f"Bond we're analyzing: {opt.label}"))
    for w in bond_choice.warnings:
        st.caption(md(w)) if "maturity year" in w else st.warning(md(w))


def _pct_text(v, digits=1) -> str:
    return "n.a." if v is None else f"{v:.{digits}f}%".replace(".0%", "%")


def _times_text(v) -> str:
    try:
        return f"{float(v):.1f}x".replace("-", "−")
    except (TypeError, ValueError):
        return v or "n.a."
