"""Credit Wizard screens: debt and recovery boxes, the bond picker.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""
from __future__ import annotations

# =================================================================== results

def debt_box(open_: bool = False) -> None:
    with st.expander("Change the debt table (from the 10-Q)", expanded=False):
        debt_inputs(ss.base_bundle, "debt")


def recovery_box() -> None:
    with st.expander("Change the recovery assumptions (S&P method)"):
        debt_inputs(ss.base_bundle, "recovery")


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
        st.selectbox("Bond we're analyzing", list(labels.values()), index=list(labels).index(opt.key),
                     key=BOND_KEY, on_change=lambda: save_bond_choice(company, BOND_BY_LABEL[ss[BOND_KEY]]),
                     help="Every result follows this choice: the title, coupon and maturity, pricing, expected "
                          "loss, refinancing, the slides and the downloads. The bond covenants come from the "
                          "bond's own indenture, when it has been uploaded.")
        if not saved:
            c1, c2 = st.columns([4, 1])
            c1.info(md(f"The 10-Q lists {len(opts)} bonds. The app picked {opt.label.split(' · ')[0]} because "
                       f"{'its indenture was uploaded' if opt.indenture_bond else 'it was the first one'}. Pick "
                       "the bond you're pitching; your choice is remembered."))
            if c2.button("Confirm", key="bond_ok", help="This is the right bond: keep it and stop asking."):
                save_bond_choice(company, opt.key)
                st.rerun()
    else:
        st.caption(md(f"Bond we're analyzing: {opt.label}"))
    for w in bond_choice.warnings:
        st.warning(md(w))


def _pct_text(v, digits=1) -> str:
    return "n.a." if v is None else f"{v:.{digits}f}%".replace(".0%", "%")


def _times_text(v) -> str:
    try:
        return f"{float(v):.1f}x".replace("-", "−")
    except (TypeError, ValueError):
        return v or "n.a."
