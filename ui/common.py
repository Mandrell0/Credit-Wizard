"""The shared pieces of the screen: colours, words explained on hover, the CSS, small helpers, the table, card and
section helpers, what each section records for the slides and the Excel download, and running each section safely.

Runs inside app.py's page (app.py lists the files in the order they run): every file uses the names the
files before it set up, as when everything was one file."""
from __future__ import annotations


# Cell colours: (background, text). Text colour is fixed so cells stay readable in dark mode.
PALETTE = {
    "red": ("#f5c6cb", "#721c24"),
    "yellow": ("#ffeeba", "#6b5200"),
    "green": ("#c3e6cb", "#155724"),
    "grey": ("#c6cacf", "#2b2f33"),          # Altman grey zone (as the CREDIT guide shades it)
    "n.a.": ("#e2e3e5", "#383d41"),
    "Available": ("#bee5eb", "#0c5460"),
    "Not available": ("#d6d8db", "#1b1e21"),
}


SHORT = {CREDIT: "Your Adj. EBITDA", SUGGESTED: "Suggested Adj. EBITDA", ISSUER: "Issuer Adj. EBITDA",
         REPORTED: "Reported EBITDA"}


BASIS_ORDER = [CREDIT, SUGGESTED, ISSUER, REPORTED]


FORMULA = {"secured_leverage": "(Secured debt − cash) ÷ {e}",
           "total_leverage": "(Total debt − cash) ÷ {e}",
           "gross_leverage": "Total debt ÷ {e}",
           "coverage": "{e} ÷ interest expense"}


MODE_SHORT = {FLOATING: "Floating-rate debt only", ALL_DEBT: "All debt"}


# Plain-English definitions shown when hovering over an underlined word.
GLOSSARY = {
    "EBITDA": "Earnings before interest, taxes, depreciation and amortization: a rough measure of the cash "
              "profit the business makes before paying lenders and the tax man.",
    "Adj. EBITDA": "EBITDA after 'add-backs': one-off costs added back so the number shows the normal, "
                   "ongoing business.",
    "add-backs": "Costs added back to EBITDA because they are seen as one-off (e.g. restructuring). "
                 "Companies like to add back a lot; you decide how much to accept.",
    "add-back": "A cost added back to EBITDA because it is seen as one-off (e.g. restructuring).",
    "FCCR": "Fixed charge coverage ratio: how many times earnings cover the fixed costs of debt (mainly "
            "interest). Higher is safer.",
    "fixed charges": "Mainly interest expense (plus preferred dividends, which this company does not have).",
    "indenture": "The legal contract for a bond. It holds the bond's covenants.",
    "covenants": "Promises the company makes to its lenders, e.g. to keep a ratio under a limit.",
    "covenant": "A promise the company makes to its lenders, e.g. to keep a ratio under a limit.",
    "maintenance test": "A covenant checked every quarter whether or not the company does anything. "
                        "Failing it is a default.",
    "incurrence test": "A covenant checked only when the company wants to do something (borrow, pay a "
                       "dividend). Failing it just blocks that action; it is not a default.",
    "net leverage": "(Debt − cash) ÷ EBITDA: how many years of earnings it would take to repay the debt. "
                    "Lower is safer.",
    "basket": "A fixed allowance in the documents: an amount the company may borrow or pay out no matter "
              "what its ratios are.",
    "baskets": "Fixed allowances in the documents: amounts the company may borrow or pay out no matter what "
               "its ratios are.",
    "restricted payments": "Cash paid out to shareholders: dividends and share buybacks.",
    "liens test": "The bond's limit on secured debt. Secured lenders get paid before us in a default.",
    "secured debt": "Debt backed by the company's assets. In a default it is repaid before unsecured "
                    "bonds like ours.",
    "cross-acceleration": "Our bond only becomes due early if another lender actually demands early "
                          "repayment, not merely because another covenant was broken.",
    "fall away": "The covenants stop applying once the company becomes investment grade.",
    "investment grade": "A credit rating of BBB- or higher: the safest tier of borrowers.",
    "revolver": "A revolving credit facility: a bank credit line the company can draw, repay and draw again.",
    "springing maturity": "A loan whose due date moves earlier if a condition is not met (here, if another "
                          "bond is still large shortly before it matures).",
    "LTM": "Last twelve months: the most recent four quarters added together.",
    "recovery": "How much of the bond we would get back if the company defaulted, as % of face value.",
    "priority claims": "Claims paid before all lenders in bankruptcy, e.g. some leases, taxes and admin costs.",
    "enterprise value": "What the whole business would be worth if sold, which is what creditors share in a "
                        "default.",
    "SOFR": "The benchmark short-term US interest rate that floating-rate loans are priced off.",
    "basis points": "Hundredths of a percent: 100bp = 1%.",
    "yield to worst": "The lowest yield a bond can give, assuming the company calls it at the worst time "
                      "for the holder.",
    "expected loss": "Chance of default × the share we would lose if it happens. A yearly cost of holding "
                     "the bond.",
    "expected yield": "What the bond pays us minus the expected loss.",
    "DRSK": "Bloomberg's default risk model: the chance the company defaults in the next year.",
    "ratio debt": "New debt the bond allows as long as the FCCR stays above its limit after borrowing.",
    "cushion": "How far EBITDA could fall before the covenant is broken.",
    "liquidity": "Cash on hand plus what the company can still draw on its revolver.",
    "default": "When a company breaks its loan terms or misses a payment; lenders can then demand repayment.",
}


LOGO = ROOT / "assets" / "wizard.png"


ICON = ROOT / "assets" / "wizard_icon.png"


ss = st.session_state


CSS = """
<style>
[class*="st-key-exp_hidden"] {display:none}
/* Things for you to do: a soft gold (results keep green / yellow / red for pass, close, fail) */
.todo {background:#FFF3C4; border-left:4px solid #E0A800; border-radius:6px; padding:8px 12px; margin:0 0 12px 0;
       color:#4A3B00}
.todo a {color:#4A3B00; font-weight:700}
/* Every section: a numbered maroon title band (numbers start at 1 in each tab), the section in its own box */
[role="tabpanel"] {counter-reset: cwsec}
[role="tabpanel"] [data-testid="stHeading"] h3 {counter-increment: cwsec; background:#861F41; color:#fff;
    padding:.45rem .9rem; border-radius:6px; font-size:1.4rem; line-height:1.35; margin:.1rem 0 .35rem 0}
[role="tabpanel"] [data-testid="stHeading"] h3::before {content: counter(cwsec); display:inline-flex;
    align-items:center; justify-content:center; width:1.7rem; height:1.7rem; margin-right:.7rem; border-radius:50%;
    background:#F2C230; color:#5C1530; font-size:1rem; font-weight:700; vertical-align:.1rem}
[role="tabpanel"] [data-testid="stHeading"] h3 a {color:#fff}
/* a section's title bar runs the full width of its box, with the Sources box inside it on the right */
div[class*="st-key-sechead_"] {background:#861F41; border-radius:6px; margin:.1rem 0 .35rem 0; padding-right:.6rem}
div[class*="st-key-sechead_"] [data-testid="stHeading"] h3 {margin:0; background:none; padding:.45rem 0 .45rem .9rem;
    overflow-wrap:anywhere}
/* Streamlit pulls each heading's bottom up by 1rem: inside a title bar that would push the title out of the bar */
div[class*="st-key-sechead_"] [data-testid="stHeading"] [data-testid="stMarkdownContainer"] {margin-bottom:0}
div[class*="st-key-sechead_"] [data-testid="stHeading"] .stMarkdownBadge {white-space:nowrap; vertical-align:.2rem}
div[class*="st-key-sechead_"] [data-testid="stColumn"]:last-child [data-testid="stVerticalBlock"] {align-items:flex-end}
div[class*="st-key-sechead_"] [data-testid="stPopover"] button {background:#F2C230; color:#3D0E21;
    border:1px solid #F2C230; font-weight:600}
div[class*="st-key-sechead_"] [data-testid="stPopover"] button:hover {background:#FFD95A; border-color:#FFD95A;
    color:#3D0E21}
div[class*="st-key-sechead_"] [data-testid="stPopover"] button p {color:#3D0E21}
/* One look (maroon for structure and buttons, gold for accents and things to do) */
[data-testid="stHeading"] h1 {border-bottom:3px solid #F2C230; padding-bottom:.15rem; display:inline-block}
[data-testid="stMainBlockContainer"], .block-container {padding-top:2.6rem !important}
header[data-testid="stHeader"] {height:2.25rem !important; min-height:2.25rem !important; background:#F7F3EE !important}
header[data-testid="stHeader"] [data-testid="stToolbar"] {top:0; right:.5rem; height:2.25rem; align-items:center}
header[data-testid="stHeader"] button {transform:scale(.85)}
.st-key-cw_head [data-testid="stHorizontalBlock"] {justify-content:center; gap:.6rem}
.st-key-cw_head [data-testid="stColumn"] {flex:0 0 auto !important; width:auto !important; min-width:0 !important}
section[data-testid="stSidebar"] {background-color:#F7F3EE}
/* Streamlit's thin line down the left column's edge: none beside the top bar, where the two light bars join */
[data-testid="stSidebarResizeHandle"] {-webkit-mask-image:linear-gradient(to bottom, transparent 2.25rem, #000 2.25rem);
    mask-image:linear-gradient(to bottom, transparent 2.25rem, #000 2.25rem)}
section[data-testid="stSidebar"] h2 {color:#861F41; border-left:4px solid #F2C230; padding-left:.55rem}
.ct th {background:#F6EDF0; border-bottom:2px solid #861F41 !important; color:#3D0E21}
.card {border-top:3px solid #F2C230 !important; box-shadow:0 1px 3px rgba(0,0,0,.06)}
[data-testid="stDownloadButton"] button {background:#861F41; color:#fff; border-color:#861F41}
[data-testid="stDownloadButton"] button:hover {background:#6E1935; color:#fff; border-color:#6E1935}
[data-testid="stDownloadButton"] button p {color:#fff}
[data-testid="stBaseButton-secondary"] {border-color:rgba(134,31,65,.55); color:#861F41}
[data-testid="stBaseButton-secondary"]:hover {border-color:#861F41; color:#861F41; background:#F6EDF0}
[data-testid="stVerticalBlockBorderWrapper"] {border-radius:10px}
/* Sub-headings (a section inside a category box, a heading inside a drop-down): plain maroon text, no bar, no
   number; only the main sections of a tab get the maroon bar */
div[class*="st-key-cat_"] div[class*="st-key-sechead_"] {background:none; padding-right:0}
div[class*="st-key-cat_"] [data-testid="stHeading"] h3,
[data-testid="stExpander"] [data-testid="stHeading"] h3 {counter-increment:none; background:none; color:#861F41;
    padding:.2rem 0; font-size:1.2rem}
div[class*="st-key-cat_"] [data-testid="stHeading"] h3::before,
[data-testid="stExpander"] [data-testid="stHeading"] h3::before {content:none}
div[class*="st-key-cat_"] [data-testid="stHeading"] h3 a,
[data-testid="stExpander"] [data-testid="stHeading"] h3 a {color:#861F41}
.st-key-tab_script {display:none}
.st-key-model_tab_script {display:none}
a.tablink {font-weight:600; text-decoration:none; color:#861F41; white-space:nowrap}
a.tablink:hover {text-decoration:underline}
.anchor {position:relative; top:-8.5rem; height:0; width:0}
.wait {position:fixed; top:45%; left:50%; transform:translate(-50%,-50%); z-index:999990; max-width:460px;
       display:flex; align-items:center; gap:14px; padding:18px 22px; border-radius:10px; font-weight:600;
       background:#fff; color:#262730; border:1px solid rgba(134,31,65,.35); box-shadow:0 8px 30px rgba(0,0,0,.18)}
.wait .wheel {width:28px; height:28px; flex:none; border-radius:50%; border:3px solid rgba(242,194,48,.35);
       border-top-color:#861F41; animation:wheel .9s linear infinite}
.wait small {display:block; font-weight:400; opacity:.75}
@keyframes wheel {to {transform:rotate(360deg)}}
ul.findings {margin:4px 0 2px 0; padding-left:0; list-style:none}
ul.findings li {margin:0 0 7px 0; line-height:1.45}
ul.findings .dot {display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:8px;
        vertical-align:middle; border:1px solid rgba(0,0,0,.15)}
a.more {font-size:.85rem; white-space:nowrap}
/* the tab bar stays pinned right under the light maroon top bar (2.25rem tall) while scrolling */
.st-key-main_tabs, .st-key-model_tabs {scroll-margin-top:2.25rem}
.st-key-main_tabs [role="tablist"], .st-key-model_tabs [role="tablist"] {position:sticky; top:2.25rem;
        z-index:990; background-color:white; padding-top:4px}
.st-key-main_tabs [role="tabpanel"] [role="tablist"], .st-key-model_tabs [role="tabpanel"] [role="tablist"]
        {position:static; z-index:auto; padding-top:0}   /* tabs inside a tab (BUY/HOLD/SELL) scroll with the page */
.ct {width:100%; border-collapse:collapse; font-size:0.86rem; margin:2px 0 6px 0}
.ct th {text-align:right; padding:5px 8px; border-bottom:2px solid rgba(128,128,128,.45); font-weight:600;
        white-space:nowrap}
.ct td {text-align:right; padding:5px 8px; border-bottom:1px solid rgba(128,128,128,.22); white-space:nowrap;
        vertical-align:top}
.ct th:first-child, .ct td:first-child {text-align:left}
.ct td.lab {white-space:normal; min-width:230px; max-width:320px}
.ct tr.slim td.lab {min-width:0}
.ct td.left, .ct th.left {text-align:left; white-space:normal}
.ct tr.total td {font-weight:700; border-top:2px solid rgba(128,128,128,.45)}
.ct tr.dim td {opacity:.6}
.ct tr.wrap td {white-space:normal; font-size:.78rem; max-width:150px}
.ct tr.indent td:first-child {padding-left:22px}
.ct .pc {width:62px; font-size:.78rem; opacity:.55}
.ct .st {font-weight:600}
.ct .df {background:rgba(100,140,200,.10)}
.ct .why {text-align:left; white-space:normal; font-size:.8rem; opacity:.85; min-width:260px}
/* tables shrink a step when their box is narrow, so they always sit inside it */
[data-testid=stMarkdownContainer]:has(> table.ct) {container-type:inline-size}
@container (max-width:1240px) {table.ct {font-size:.8rem} table.ct td, table.ct th {padding:4px 5px}
    table.ct td.lab {min-width:170px} table.ct .why {min-width:200px}}
@container (max-width:1000px) {table.ct {font-size:.74rem} table.ct td, table.ct th {padding:3px 4px}
    table.ct td.lab {min-width:140px} table.ct .why {min-width:160px}}
@container (max-width:800px) {table.ct {font-size:.7rem} table.ct td, table.ct th {padding:3px 3px}
    table.ct td.lab {min-width:120px}}
@container (max-width:640px) {table.ct {display:block; overflow-x:auto}}
.fx {display:block; font-size:.74rem; opacity:.6; font-weight:400; margin-top:1px}
.ct td .fx {white-space:normal}
.tip {position:relative; cursor:help}
.tip .tt {visibility:hidden; opacity:0; transition:opacity .12s; position:absolute; z-index:9999; top:100%;
          left:0; margin-top:4px; width:max-content; max-width:330px; background:#1f2430; color:#f4f6fa;
          padding:7px 10px; border-radius:6px; font-size:.78rem; font-weight:400; line-height:1.4;
          white-space:normal; text-align:left; box-shadow:0 4px 14px rgba(0,0,0,.25)}
.tip:hover .tt {visibility:visible; opacity:1}
/* the box being hovered sits above everything after it (the next section's title no longer covers it) */
[data-testid="stVerticalBlock"] > :has(.tip:hover), [data-testid="stLayoutWrapper"]:has(.tip:hover),
.card:has(.tip:hover) {position:relative; z-index:1000}
.tip.r .tt {left:auto; right:0}
.arw {display:inline-block; font-size:.85rem; opacity:.55; padding:0 6px; margin-left:2px; color:#4a6fa5}
.g {border-bottom:1px dotted currentColor}
.note {font-size:.9rem; line-height:1.5; margin:0 0 8px 0}
.note.small {font-size:.82rem; color:rgba(49,51,63,.8)}
.covh {margin:14px 0 0 0; font-size:.98rem}
.alerts {border:1px solid rgba(128,128,128,.35); border-radius:8px; padding:10px 14px; margin:4px 0 14px 0}
.alerts h4 {font-size:.85rem; margin:8px 0 2px 0; padding:0; letter-spacing:.02em; text-transform:uppercase}
.alerts ul {margin:0 0 4px 0; padding-left:20px; font-size:.86rem}
.alerts .e h4 {color:#c0392b} .alerts .w h4 {color:#b7791f} .alerts .i h4 {color:#4a6fa5}
.alerts .sub {font-size:.78rem; opacity:.75; margin:0 0 4px 0}
.alertrow {display:flex; flex-wrap:wrap; gap:12px; margin:4px 0 14px 0}
.alertrow .alerts {flex:1 1 360px; margin:0}
.docs {font-size:.84rem; margin:0 0 4px 0}
.pagebox {white-space:pre-wrap; font-family:ui-monospace,Consolas,monospace; font-size:.8rem; line-height:1.4;
          max-height:560px; overflow-y:auto; border:1px solid rgba(128,128,128,.35); border-radius:6px;
          padding:10px 12px; margin:4px 0 6px 0}
.docs .dh {font-size:.72rem; text-transform:uppercase; letter-spacing:.04em; opacity:.7; margin:6px 0 2px 0}
.docs ul {list-style:none; margin:0; padding:0}
.docs li {margin:1px 0; cursor:help}
.docs .mk {display:inline-block; width:1.2em; font-weight:700}
.docs .have .mk {color:#2e8540} .docs .miss {opacity:.7} .docs .miss .mk {color:#888}
.cards {display:flex; gap:14px; flex-wrap:wrap; align-items:stretch; margin:4px 0 12px 0}
.card {border-radius:8px; padding:10px 14px; min-width:150px}
.card .cl {font-size:.78rem; color:rgba(49,51,63,.7)}
.card .cv {font-size:1.5rem; font-weight:600; line-height:1.3}
.card .cs {font-size:.76rem; opacity:.65}
.card.rep {border:1px dashed rgba(128,128,128,.6); background:rgba(128,128,128,.08); opacity:.85}
.grp {border:1px solid rgba(128,128,128,.35); border-radius:10px; padding:6px 8px 4px 8px}
.grp .gl {font-size:.74rem; text-transform:uppercase; letter-spacing:.04em; opacity:.6; padding:0 6px}
.grp .row {display:flex; gap:10px; flex-wrap:wrap}
.card.main {background:#F6EDF0; border:1px solid rgba(134,31,65,.45)}
.card.plain {background:rgba(128,128,128,.05)}
.chip {padding:2px 8px; border-radius:4px; margin-right:4px; font-size:.8rem}
.ct.findings td, .ct.findings th {vertical-align:top; text-align:left !important; white-space:normal}
.ct.findings {table-layout:fixed}
.ct.findings td, .ct.findings td.lab, .ct.findings td.wrap {min-width:0; max-width:none; overflow-wrap:break-word}
.ct.findings th:nth-child(1) {width:20%} .ct.findings th:nth-child(2) {width:12%}
.ct.findings th:nth-child(3) {width:9%} .ct.findings th:nth-child(4) {width:31%}
.ct.findings th:nth-child(5) {width:28%}
.ct.verdicts th:nth-child(1) {width:22%} .ct.verdicts th:nth-child(2) {width:10%}
.ct.verdicts th:nth-child(3) {width:14%} .ct.verdicts th:nth-child(4) {width:30%}
.ct.verdicts th:nth-child(5) {width:24%}
.ct.splits th:nth-child(1) {width:22%} .ct.splits th:nth-child(2) {width:14%}
.ct.splits th:nth-child(3) {width:22%} .ct.splits th:nth-child(4) {width:14%}
.ct.splits th:nth-child(5) {width:28%}
.ct.layout {width:100%} .ct.layout td {white-space:normal}
.ct.layout th:nth-child(1) {width:30%} .ct.layout td.num {white-space:nowrap; width:7%}
.ct.layout tr.keep td {background:rgba(46,160,67,.13)}
.ct.layout tr.keep td:first-child {font-weight:600}
.ct.layout tr.into td {background:rgba(230,160,40,.09); font-size:.92em}
.ct.layout tr.into td:first-child {padding-left:30px}
.ct.layout tr.into td:first-child::before {content:"+ "; opacity:.6}
.ct.layout tr.gone td {background:rgba(128,128,128,.10); opacity:.75}
.ct.layout td.why, .ct.layout td.mdl {text-align:left} .ct.layout td.why {width:24%} .ct.layout td.mdl {width:25%}
.ct.layout td.mdl .small {display:block; opacity:.65; font-size:.85em}
.chip {display:inline-block; padding:1px 8px; border-radius:4px; margin-right:10px; font-size:.85em}
.chip.keep {background:rgba(46,160,67,.18)} .chip.into {background:rgba(230,160,40,.16)}
.chip.gone {background:rgba(128,128,128,.16)}
.ct.howto {width:100%} .ct.howto td, .ct.howto th {white-space:normal; text-align:left}
.ct.howto th:nth-child(1) {width:22%} .ct.howto th:nth-child(2), .ct.howto th:nth-child(3) {width:25%}
.ct.howto td {vertical-align:top}
.ct.howto td.way .wd {display:block; font-size:.8em; opacity:.7; margin-top:2px}
.ct.howto td.rec {background:rgba(46,160,67,.13)}
.ct.howto .recb {display:inline-block; font-size:.68em; font-weight:700; letter-spacing:.3px; color:#1a7f37;
  border:1px solid rgba(46,160,67,.6); border-radius:9px; padding:0 6px; margin-left:6px; vertical-align:1px}
.ct.howto td.one {opacity:.55; font-style:italic}
.ct.howto td.mdl .ok {color:#1a7f37; font-weight:700}
.wyh {font-weight:600; margin:.6em 0 .1em} ul.wy {margin:0 0 .4em; font-size:.9em} ul.wy li {margin:.1em 0}
.gchk .ok {color:#1a7f37; font-weight:600} .gchk .bad {color:#c62828; font-weight:600}
.ct.howto td.mdl .small {display:block; font-size:.8em; opacity:.7; margin-top:2px}
.ct.build {width:100%} .ct.build td.lab {min-width:260px}
.ct.build th.proj, .ct.build td.proj {background:rgba(128,128,128,.06)}
.ct.build tr.input td.proj {background:rgba(70,140,220,.14)}
.ct.build tr.input td.proj.chg {font-weight:700; box-shadow:inset 0 -2px 0 rgba(230,120,30,.8)}
.ct.build tr.total td {font-weight:700; border-top:2px solid rgba(128,128,128,.45)}
.ct.build tr.sub td {font-weight:600}
.ct.build tr.growth td {font-size:.85em; opacity:.7; font-style:italic}
.ct.build tr.calc td.lab {padding-left:16px}
.ct.build .nt {display:block; font-size:.74rem; opacity:.6}
</style>
"""


# =============================================================== small helpers

def md(text) -> str:
    """Make text safe for st.markdown ($ would otherwise start a math formula)."""
    return str(text).replace("$", "\\$")


def esc(text) -> str:
    """Make text safe inside HTML ($ written as an entity so it is never read as math)."""
    return html.escape(str(text), quote=True).replace("$", "&#36;")


def clean(v):
    """Turn pandas blanks (NaN / NaT) into None."""
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if v is pd.NaT:
        return None
    return v


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_") or "item"


def to_mm(v):
    v = clean(v)
    return None if v is None else v / 1000.0


def from_mm(v):
    v = clean(v)
    return None if v is None else float(v) * 1000.0


def to_pct(v):
    v = clean(v)
    return None if v is None else round(v * 100.0, 6)


def from_pct(v):
    v = clean(v)
    return None if v is None else float(v) / 100.0


def iso(v):
    v = clean(v)
    if v is None:
        return None
    if isinstance(v, (dt.datetime, pd.Timestamp)):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v)[:10]


def as_date(s):
    return dt.date.fromisoformat(s) if s else None


# ------------------------------------------------------------- hover tips

def tip(inner_html: str, tip_text: str, right: bool = False, cls: str = "") -> str:
    """Wrap some HTML so hovering shows tip_text."""
    if not tip_text:
        return inner_html
    return (f"<span class='tip{' r' if right else ''}{' ' + cls if cls else ''}'>{inner_html}"
            f"<span class='tt'>{esc(tip_text)}</span></span>")


_GLOSS_KEYS = sorted(GLOSSARY, key=len, reverse=True)


def gloss(text_html: str) -> str:
    """Underline the first use of each hard word in a block and show its definition on hover.
    Only touches the text between HTML tags, never the tags themselves."""
    seen = set()
    lookup = {k.lower(): k for k in GLOSSARY}

    def sub(m):
        key = lookup[m.group(1).lower()]
        root = key.lower().rstrip("s")
        if root in seen:
            return m.group(0)
        seen.add(root)
        return tip(m.group(0), GLOSSARY[key], cls="g")

    parts = re.split(r"(<[^>]+>)", text_html)     # callers pass plain text or simple <b> tags
    for i, part in enumerate(parts):
        if not part.startswith("<"):
            parts[i] = _GLOSS_RE.sub(sub, part)
    return "".join(parts)


def note(text: str, small: bool = False, bold: bool = False) -> None:
    """A paragraph of plain text with the glossary applied."""
    body = gloss(esc(text))
    if bold:
        body = f"<b>{body}</b>"
    st.markdown(f"<div class='note{' small' if small else ''}'>{body}</div>", unsafe_allow_html=True)


def bullets(items: list, bold_flags: list = None) -> None:
    lis = []
    for j, t in enumerate(items):
        b = gloss(esc(t))
        if bold_flags and bold_flags[j]:
            b = f"<b>{b}</b>"
        lis.append(f"<li>{b}</li>")
    st.markdown(f"<ul class='note'>{''.join(lis)}</ul>", unsafe_allow_html=True)


# =================================================================== display

def colour_css(color: str) -> str:
    if color not in PALETTE:
        return ""
    bg, fg = PALETTE[color]
    return f"background-color:{bg};color:{fg}"


def C(text, color: str = "", hover: str = "", under: str = "") -> dict:
    """One table cell: shown text, colour name, an optional hover tip and an optional small line underneath."""
    return {"text": text, "color": color, "tip": hover, "under": under}


def _cell(v) -> dict:
    if v is None:
        return C("")
    if isinstance(v, dict):
        return v
    if hasattr(v, "display"):
        return C(v.display, v.color)
    if isinstance(v, tuple):
        return C(*v)
    return C(str(v))


def R(label: str, cells: list, formula: str = "", hover: str = "", cls: str = "", href: str = "") -> dict:
    """One table row: name, cells, a small formula line under the name, and a hover tip on the ▸ arrow.
    href: the name is a link (e.g. '#cat-debt' jumps to that box)."""
    return {"label": label, "cells": cells, "formula": formula, "hover": hover, "cls": cls, "href": href}


# Every table drawn is also recorded here (with its section title and sheet) for the Excel download.
DECK_CHARTS: dict = {}       # the app's own charts for the full deck (deck_full.APP_CHARTS)


EXPORT = {"sheet": "Results", "title": "", "tab": "", "tables": [], "cards": [], "notes": {}, "charts": {}}


GRAPH_SLOTS = {}        # section title -> the empty space under its visible table, where its graph goes


HIDDEN = {"on": False}  # True while the other scenarios are drawn (hidden, only for the downloads)


def comment(lines) -> None:
    """Slide commentary for the section being drawn (sheet and title as recorded for the export): a list of
    bullets, or {"per_row": [...]} for one bullet beside each table row."""
    if lines:
        EXPORT["notes"][f"{EXPORT['sheet']} | {EXPORT['title'] or 'Results'}"] =             dict(lines) if isinstance(lines, dict) else list(lines)


def flush_cards() -> None:
    """Number cards drawn so far become one small table (label, value, note) in the export."""
    if EXPORT["cards"]:
        rows, EXPORT["cards"] = EXPORT["cards"], []
        record(["Value", "Note"], rows, "")


def record(columns: list, rows: list, first: str, **slide) -> None:
    """slide: how the table goes on a slide (slide=False leaves it off; slide_drop=[columns];
    formulas=True writes each row's formula under its name; rows_per_slide=n)."""
    EXPORT["tables"].append({
        "sheet": EXPORT["sheet"], "title": EXPORT["title"], "tab": EXPORT["tab"], "first": first,
        "columns": [str(c) for c in columns],
        "rows": [{"label": r["label"], "formula": r["formula"], "cls": r["cls"],
                  "cells": [{k: _cell(c)[k] for k in ("text", "color", "under")} for c in r["cells"]]}
                 for r in rows], **slide})


def table(columns: list, rows: list, first: str = "", col_cls: list = None, col_tips: list = None, **slide) -> None:
    """Draw an HTML table. Hover tips work on row names (the ▸ arrow), on cells and on column headings
    (col_tips: one tip per column, "" for none)."""
    flush_cards()
    record(columns, rows, first, **slide)
    col_cls = col_cls or [""] * len(columns)
    col_tips = col_tips or [""] * len(columns)
    n_cols = len(columns)
    head = f"<th>{esc(first)}</th>" + "".join(
        f"<th class='{c}'>{tip(esc(h), t, right=j >= n_cols - 3) if t else esc(h)}</th>"
        for j, (h, c, t) in enumerate(zip(columns, col_cls, col_tips)))
    body = []
    n = len(columns)
    for r in rows:
        name = f"<b>{esc(r['label'])}</b>" if "total" in r["cls"] else esc(r["label"])
        if r.get("href"):
            name = f"<a href='{r['href']}' target='_self'>{name}</a>"
        if r["hover"]:
            name += tip("<span class='arw'>▸</span>", r["hover"])
        if r["formula"]:
            name += f"<span class='fx'>{esc(r['formula'])}</span>"
        tds = [f"<td class='lab'>{name}</td>"]
        for j, raw in enumerate(r["cells"]):
            c = _cell(raw)
            inner = esc(c["text"])
            if c.get("under"):
                inner += f"<span class='fx'>{esc(c['under'])}</span>"
            if c["tip"]:
                inner = tip(inner, c["tip"], right=j >= n - 3)
            style = colour_css(c["color"])
            tds.append(f"<td class='{col_cls[j]}' style='{style}'>{inner}</td>")
        body.append(f"<tr class='{r['cls']}'>{''.join(tds)}</tr>")
    st.markdown(f"<table class='ct'><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>",
                unsafe_allow_html=True)
    if not HIDDEN["on"] and not first and EXPORT["title"] not in GRAPH_SLOTS:
        GRAPH_SLOTS[EXPORT["title"]] = st.container()


WRDS_TYPES = ["csv", "xlsx", "xls"]


def card(label: str, value: str, sub: str = "", kind: str = "plain", explain: str = "") -> str:
    """One number card. `explain` shows on hovering the ⓘ next to the label."""
    EXPORT["cards"].append(R(label, [C(value), C(sub)]))
    lab = esc(label) + (tip("<span class='arw'>ⓘ</span>", explain) if explain else "")
    return (f"<div class='card {kind}'><div class='cl'>{lab}</div><div class='cv'>{esc(value)}</div>"
            f"<div class='cs'>{esc(sub)}</div></div>")


def cards(*items: str) -> None:
    flush_cards()
    st.markdown(f"<div class='cards'>{''.join(items)}</div>", unsafe_allow_html=True)


SECTION_NO = [0]        # a key for each section's title bar


def section(title: str, explanations: list, estimate: bool = False, intro: str = "") -> None:
    """Section heading with a 'Sources' box in its top-right corner (only when there are sources)."""
    seen, srcs = set(), []
    for e in explanations:
        for s in (getattr(e, "sources", None) or []):
            t = s.to_text()
            if t not in seen:
                seen.add(t)
                srcs.append(s)
    flush_cards()
    EXPORT["title"] = title
    SECTION_NO[0] += 1
    with st.container(key=f"sechead_{SECTION_NO[0]}"):
        left, right = st.columns([6, 1], vertical_alignment="center")
        left.subheader(title + ("  :orange-badge[ESTIMATE]" if estimate else ""))
        if srcs:
            with right.popover("Sources", help="Document, PDF page, section and quote"):
                for s in srcs:
                    page = f", p.{s.page}" if s.page else ""
                    st.markdown(md(f"**{s.document}{page}** · {s.section}"))
                    st.caption(md(f"“{s.quote}”"))
    if intro:
        note(intro)


def sub(a, b):
    return None if a is None or b is None else a - b


def run_section(title: str, fn, *args, box: bool = True, **kwargs):
    """Draw one part of the results in its own box. If it fails (usually a blank input), say so in plain English
    where it would have been, note it for the summary at the top, and let the rest of the page carry on.
    box=False: the part draws into a slot placed elsewhere, so no box here."""
    try:
        if box:
            with st.container(border=True):
                return fn(*args, **kwargs)
        return fn(*args, **kwargs)
    except ScriptControlException:
        raise                                   # st.stop() and reruns are not failures
    except Exception as e:                      # noqa: BLE001
        HIDDEN["on"] = False
        why = plain_reason(e)
        SECTION_PROBLEMS.append(f"{title} could not be shown: {why}.")
        st.warning(md(f"**{title}** could not be shown: {why}. The rest of the results still ran; see "
                      "\"What's missing\" at the top."))
        with st.expander("Technical detail (for fixing the app)"):
            st.code("".join(traceback.format_exception(type(e), e, e.__traceback__))[-2500:])
        return None


def show_missing(slot, result) -> None:
    """One box at the top listing everything that is missing or did not work, grouped, in plain English."""
    def uniq(items):
        out = []
        for x in items:
            if x and x not in out:
                out.append(x)
        return out
    scen = []
    for s in result.scenarios:
        for pr in s.problems:
            scen.append(f"{s.name}: {pr}" if len(result.scenarios) > 1 else pr)
    groups = [("Sections that could not be shown", uniq(SECTION_PROBLEMS)),
              ("Parts of the analysis that were skipped", uniq(result.problems + scen)),
              ("Gaps in the terms and debt table", uniq(LOAD_PROBLEMS)),
              ("Not found in the documents or models", uniq(result.open_items))]
    total = sum(len(g) for _, g in groups)
    if not total:
        return
    with slot.expander(f"What's missing or didn't work ({total})", expanded=False, icon="⚠️"):
        st.caption("The app ran with the information it has. Each line says what is missing and what it affects.")
        for title, items in groups:
            if items:
                st.markdown(f"**{title}**\n" + "\n".join(f"- {esc(x)}" for x in items))


OTHER_TABS: list = []      # the tabs after Home, once drawn


def stop_results() -> None:
    review_box()
    for tab in OTHER_TABS:      # the results could not run: say where to look
        with tab:
            st.info("The results appear here once the steps on the Home tab (and the yellow \"Read your "
                    "documents first\" tab, if there is one) are done.")
    end_wait()
    st.stop()


TAB_SCRIPT = """
<script>
// Keeps the main tab bar pinned with the page's own background colour, and jumps to the top of a tab when it
// is picked while the page is scrolled down.
const doc = window.parent.document;
function setup() {
  const bar = doc.querySelector('.st-key-main_tabs [role="tablist"]');
  if (!bar) return;
  const app = doc.querySelector('.stApp');
  if (app) bar.style.backgroundColor = getComputedStyle(app).backgroundColor;
  if (bar.dataset.cwTop) return;
  bar.dataset.cwTop = '1';
  bar.addEventListener('click', (e) => {
    if (!e.target.closest('[role="tab"]')) return;
    const box = doc.querySelector('.st-key-main_tabs');
    const header = doc.querySelector('[data-testid="stHeader"]');
    const off = header ? header.getBoundingClientRect().height : 60;
    if (box && box.getBoundingClientRect().top < off) box.scrollIntoView({block: 'start'});
  });
}
// The reminder's link opens the yellow first tab. Streamlit can replace this frame on a rerun, which stops the old
// frame's handler, so each new copy takes the old handler off and puts its own on.
function readFirst() {
  if (doc.cwReadFirst) doc.removeEventListener('click', doc.cwReadFirst, true);
  doc.cwReadFirst = (e) => {
    const a = e.target.closest && e.target.closest('a[href="#read-first"]');
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    const tab = doc.querySelector('.st-key-main_tabs [role="tab"]');
    if (tab) { tab.click(); doc.querySelector('.st-key-main_tabs').scrollIntoView({block: 'start'}); }
  };
  doc.addEventListener('click', doc.cwReadFirst, true);
}
setup();
readFirst();
setInterval(setup, 1000);
</script>
"""


def read_first_label(n: int) -> str:
    return f"Read your documents first ({n})"


def main_tabs(unread: int = 0) -> list:
    """The six tabs (Home first), plus a yellow "Read your documents first" tab in front while documents wait to be
    read (it opens first). The tab bar stays pinned under the top bar while scrolling (CSS below plus TAB_SCRIPT)."""
    if unread:
        st.markdown("<style>.st-key-main_tabs [role='tab']:first-of-type {background:#FFE08A; color:#4A3B00; "
                    "border-radius:6px 6px 0 0; padding:0 .8rem; font-weight:700}"
                    ".st-key-main_tabs [role='tab']:first-of-type p {font-weight:700}</style>",
                    unsafe_allow_html=True)
    with st.container(key="main_tabs"):
        tabs = st.tabs(([read_first_label(unread)] if unread else []) + TAB_NAMES)
    with st.container(key="tab_script"):
        st.iframe(TAB_SCRIPT, height=1)
    return tabs
