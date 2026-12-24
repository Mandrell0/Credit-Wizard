"""Dark mode and the Credit Wizard wordmark (run right after common.py).

Dark mode is the app's own: a toggle at the top right of the page (kept in the address as ?theme=dark, so a reload or
a shared link keeps it). Streamlit's own theme stays light (.streamlit/config.toml sets base = "light"), and DARK_CSS
below recolours everything Streamlit and the app draw: the page, the left column, boxes, tabs, inputs, drop-downs,
alerts, the app's HTML tables and cards. Altair charts get dark axes and labels through cw_chart(); Streamlit's
data tables (drawn on a canvas, out of CSS's reach) are shown with their colours flipped. Pictures (logos, the report
previews) keep their own colours, so a page preview still looks like the printed page.

The wordmark is HTML and SVG: "Credit Wizard", large, in a moving maroon-and-gold gradient (the app's colours), a wizard hat hanging off the top of the
final d, sparkles around it and a magic stream under it. Sizes are in em, so it scales with the screen, and the font
is one every computer has (Palatino or Georgia), so the hat lands on the d everywhere."""
from __future__ import annotations

import streamlit as st

DARK_PARAM = "theme"

# ---------------------------------------------------------------------------------------------- the dark palette
DK_BG = "#151217"          # the page
DK_PANEL = "#1D1920"       # the left column, the top bar, sticky bars
DK_SURFACE = "#241F28"     # boxes, inputs, cards
DK_RAISED = "#2D2733"      # hover, selected options
DK_BORDER = "#3D3543"
DK_TEXT = "#EDE7EF"
DK_MUTED = "#B9AEBC"
DK_ACCENT = "#E58AAB"      # maroon, lifted so it reads on the dark page
DK_GOLD = "#F2C230"


def _ensure_dark_state() -> bool:
    """The toggle's value: the address first (?theme=dark), then what the visitor chose before in this session."""
    if "dark_mode" not in st.session_state:
        try:
            st.session_state["dark_mode"] = st.query_params.get(DARK_PARAM) == "dark"
        except Exception:                                  # noqa: BLE001  (no browser in tests)
            st.session_state["dark_mode"] = False
    return bool(st.session_state["dark_mode"])


def is_dark() -> bool:
    return bool(st.session_state.get("dark_mode"))


def _remember_choice() -> None:
    """Keep the choice in the address, so a reload or a shared link opens the same way."""
    try:
        if st.session_state.get("dark_mode"):
            st.query_params[DARK_PARAM] = "dark"
        elif DARK_PARAM in st.query_params:
            del st.query_params[DARK_PARAM]
    except Exception:                                      # noqa: BLE001
        pass


def cw_chart(chart, **kwargs):
    """st.altair_chart with axes, legends, titles and labels that read on the page in either mode."""
    if is_dark():
        try:
            chart = (chart.configure(background="transparent")
                     .configure_axis(labelColor=DK_MUTED, titleColor=DK_MUTED, gridColor=DK_BORDER,
                                     domainColor="#5C5262", tickColor="#5C5262")
                     .configure_legend(labelColor=DK_TEXT, titleColor=DK_MUTED)
                     .configure_title(color=DK_TEXT, subtitleColor=DK_MUTED)
                     .configure_header(labelColor=DK_TEXT, titleColor=DK_TEXT)
                     .configure_text(color=DK_TEXT)
                     .configure_view(stroke=DK_BORDER))
        except Exception:                                  # noqa: BLE001  (a chart that can't take a config: as is)
            pass
    return st.altair_chart(chart, **kwargs)


DARK_CSS = f"""
<style>
/* ---- the page, the top bar, the left column ---- */
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stBottom"] > div
    {{background:{DK_BG} !important; color:{DK_TEXT}}}
header[data-testid="stHeader"] {{background:{DK_PANEL} !important; border-bottom:1px solid {DK_BORDER}}}
header[data-testid="stHeader"] button, header[data-testid="stHeader"] svg, header[data-testid="stHeader"] span
    {{color:{DK_MUTED} !important; fill:currentColor}}
section[data-testid="stSidebar"], section[data-testid="stSidebar"] > div {{background-color:{DK_PANEL} !important}}
section[data-testid="stSidebar"] h2 {{color:{DK_ACCENT}}}
[data-testid="stSidebarHeader"] {{background:{DK_PANEL} !important; box-shadow:-24px 0 0 {DK_PANEL}, 24px 0 0 {DK_PANEL} !important}}
[data-testid="stSidebarResizeHandle"] {{background:{DK_BORDER}}}
/* ---- text ---- */
.stApp, .stApp p, .stApp li, .stApp label, .stApp h1, .stApp h2, .stApp h4, .stApp h5, .stApp h6,
[data-testid="stMarkdownContainer"], [data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p,
[data-testid="stText"], [data-testid="stMetricValue"], [data-testid="stMetricLabel"] {{color:{DK_TEXT}}}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, [data-testid="stCaptionContainer"] strong,
[data-testid="stCaptionContainer"] li, .stApp small {{color:{DK_MUTED} !important}}
[data-testid="stCaptionContainer"] {{opacity:1 !important}}      /* Streamlit fades captions: too faint on dark */
.stApp a {{color:#F3B4CA}}
.stApp a:hover {{color:{DK_GOLD}}}
.stApp hr {{border-color:{DK_BORDER}}}
/* ---- boxes, tabs, expanders ---- */
[data-testid="stVerticalBlock"], [data-testid="stLayoutWrapper"], [data-testid="stVerticalBlockBorderWrapper"]
    {{border-color:{DK_BORDER} !important}}
[data-testid="stExpander"] details {{background:{DK_SURFACE}; border-color:{DK_BORDER} !important}}
[data-testid="stExpander"] summary {{background:{DK_SURFACE} !important}}      /* Streamlit paints it near-white */
[data-testid="stExpander"] summary, [data-testid="stExpander"] summary p {{color:{DK_TEXT} !important}}
[data-testid="stExpander"] summary:hover {{background:{DK_RAISED} !important}}
[data-testid="stExpander"] summary:hover, [data-testid="stExpander"] summary:hover p {{color:{DK_GOLD} !important}}
[data-testid="stExpander"] [data-testid="stHeading"] h3, div[class*="st-key-cat_"] [data-testid="stHeading"] h3,
[data-testid="stExpander"] [data-testid="stHeading"] h3 a, div[class*="st-key-cat_"] [data-testid="stHeading"] h3 a
    {{color:{DK_ACCENT}}}
[data-baseweb="tab-list"] button p, [data-testid="stTab"] p {{color:{DK_MUTED}}}
[data-baseweb="tab-list"] button[aria-selected="true"] p, [data-testid="stTab"][aria-selected="true"] p
    {{color:{DK_TEXT}; font-weight:600}}
[data-baseweb="tab-border"] {{background:{DK_BORDER} !important}}
.st-key-main_tabs [role="tablist"], .st-key-model_tabs [role="tablist"] {{background-color:{DK_BG} !important}}
.st-key-model_tabs [role="tab"]::before {{color:{DK_GOLD} !important}}
/* ---- inputs, drop-downs, uploads, buttons ---- */
[data-baseweb="input"], [data-baseweb="input"] > div, [data-baseweb="base-input"], [data-baseweb="textarea"],
[data-baseweb="select"] > div, [data-testid="stNumberInputContainer"], [data-testid="stDateInputField"],
[data-testid="stTextInputRootElement"], [data-testid="stTextAreaRootElement"]
    {{background-color:{DK_SURFACE} !important; border-color:{DK_BORDER} !important; color:{DK_TEXT} !important}}
.stApp input, .stApp textarea, [data-baseweb="select"] div, [data-baseweb="select"] span
    {{color:{DK_TEXT} !important; -webkit-text-fill-color:{DK_TEXT}; caret-color:{DK_GOLD}}}
.stApp input::placeholder, .stApp textarea::placeholder {{color:#8C8190 !important; -webkit-text-fill-color:#8C8190}}
[data-testid="stNumberInputStepUp"], [data-testid="stNumberInputStepDown"]
    {{background:{DK_RAISED} !important; color:{DK_TEXT} !important}}
[data-testid="stNumberInputStepUp"] svg, [data-testid="stNumberInputStepDown"] svg {{color:{DK_MUTED} !important;
    opacity:1}}
[data-baseweb="popover"] ul, [data-baseweb="popover"] [role="listbox"], [data-baseweb="menu"],
[data-testid="stSelectboxVirtualDropdown"] {{background:{DK_SURFACE} !important; color:{DK_TEXT}}}
[data-baseweb="popover"] li, [data-baseweb="popover"] [role="option"] {{color:{DK_TEXT} !important;
    background:transparent}}
[data-baseweb="popover"] li:hover, [data-baseweb="popover"] [role="option"]:hover,
[data-baseweb="popover"] [aria-selected="true"] {{background:{DK_RAISED} !important}}
[data-baseweb="tag"] {{background:{DK_RAISED} !important; color:{DK_TEXT} !important}}
[data-testid="stFileUploaderDropzone"] {{background:{DK_SURFACE} !important; border:1px dashed #5A5060 !important}}
[data-testid="stFileChip"] {{background:{DK_BG} !important}}
[data-testid="stFileUploaderDropzoneInstructions"] *, [data-testid="stFileChip"] *,
[data-testid="stFileUploaderFile"] * {{color:{DK_MUTED} !important}}
[data-testid="stBaseButton-secondary"], [data-testid="stBaseButton-tertiary"]
    {{background:{DK_SURFACE} !important; color:#F3B4CA !important; border-color:#6A4A58 !important}}
[data-testid="stBaseButton-secondary"] p {{color:#F3B4CA !important}}
[data-testid="stBaseButton-secondary"]:hover {{background:{DK_RAISED} !important; border-color:{DK_ACCENT} !important;
    color:{DK_GOLD} !important}}
[data-testid="stPopoverBody"], [data-testid="stDialog"] [role="dialog"], [data-baseweb="popover"] > div
    {{background:{DK_SURFACE} !important; color:{DK_TEXT} !important; border-color:{DK_BORDER} !important}}
[data-baseweb="tooltip"] > div, [data-testid="stTooltipContent"] {{background:#0E0C10 !important;
    color:{DK_TEXT} !important}}
[data-testid="stCode"] pre, [data-testid="stCode"] code, .stApp pre, .stApp code
    {{background:#100E12 !important; color:#E9DDEB !important}}
[data-testid="stCheckbox"] label span, [data-testid="stRadio"] label div:first-child {{border-color:#6A5E70}}
/* ---- the same pieces as Streamlit 1.67 draws them (react-aria parts: found by role and test id, since their class
   names change with every version). tests/test_theme.py checks each one still has its dark colours ---- */
[data-testid="stSelectbox"] [role="group"], [data-testid="stMultiSelect"] [role="group"]
    {{background-color:{DK_SURFACE} !important; border-color:{DK_BORDER} !important; color:{DK_TEXT} !important}}
[data-testid="stMultiSelectTagsContainer"] [role="group"] {{background:transparent !important}}
[data-testid="stSelectbox"] [role="group"]:focus-within, [data-testid="stMultiSelect"] [role="group"]:focus-within,
[data-testid="stDateInputField"]:focus-within {{border-color:{DK_ACCENT} !important}}
[data-testid="stSelectbox"] button, [data-testid="stMultiSelect"] button, [data-testid="stDateInput"] button
    {{background:transparent !important; color:{DK_MUTED} !important}}
[data-testid="stMultiSelect"] [data-tag] {{background:#5A2438 !important; color:{DK_TEXT} !important}}
[data-testid="stMultiSelect"] [data-tag] * {{color:{DK_TEXT} !important}}
[role="listbox"], [data-testid="stSelectboxVirtualDropdown"], [data-testid="stMultiSelectDropdown"],
.react-aria-Popover {{background:{DK_SURFACE} !important; color:{DK_TEXT} !important; border-color:{DK_BORDER} !important}}
[role="listbox"] [role="option"], [role="listbox"] [role="option"] * {{color:{DK_TEXT} !important}}
[role="listbox"] [role="option"]:hover, [role="listbox"] [role="option"][data-focused="true"],
[role="listbox"] [role="option"][aria-selected="true"], [role="listbox"] [role="option"]:hover > div,
[role="listbox"] [role="option"][data-focused="true"] > div, [role="listbox"] [role="option"][aria-selected="true"] > div
    {{background:{DK_RAISED} !important}}
[data-testid="stDateInputField"] span, [data-testid="stDateInputField"] [role="spinbutton"],
[data-testid="stDateInputField"] svg {{color:{DK_TEXT} !important}}
[data-testid="stDateInputCalendar"] {{background:{DK_SURFACE} !important; border:1px solid {DK_BORDER}}}
[data-testid="stDateInputCalendar"] * {{color:{DK_TEXT} !important}}
[data-testid="stDateInputCalendar"] [data-outside-month] {{opacity:.55}}
[data-testid="stDateInputCalendar"] [role="button"]:hover, [data-testid="stDateInputCalendar"] button:hover
    {{background:#4A2435 !important}}
.stApp input:disabled, .stApp textarea:disabled, .stApp input[data-disabled], .stApp textarea[data-disabled]
    {{color:{DK_MUTED} !important; -webkit-text-fill-color:{DK_MUTED}; opacity:1 !important}}
[data-testid="stSlider"] input, [data-testid="stSlider"] output {{background:transparent !important}}
[data-testid="stCheckbox"]:not([data-selected="true"]) label > div:not([data-testid])
    {{background-color:{DK_RAISED} !important; border-color:#8C8190 !important}}
[data-testid="stTooltipIcon"] svg, [data-testid="stSidebarCollapseButton"] [data-testid="stIconMaterial"],
[data-testid="stSidebarCollapseButton"] button, [data-testid="stExpandSidebarButton"] *
    {{color:{DK_MUTED} !important}}
[data-testid="stTabsScrollLeft"] {{background:linear-gradient(to left, transparent, {DK_BG} 40%) !important}}
[data-testid="stTabsScrollRight"] {{background:linear-gradient(to right, transparent, {DK_BG} 40%) !important}}
[data-testid="stTabsScrollLeft"] *, [data-testid="stTabsScrollRight"] * {{color:{DK_MUTED} !important}}
[data-testid="stTooltipIcon"] svg {{stroke:{DK_MUTED} !important}}
[data-testid="stPopoverButton"], [data-testid="stBaseLinkButton-secondary"], [data-testid="stBaseButton-secondaryFormSubmit"],
[data-testid="stButtonGroup"] button
    {{background-color:{DK_SURFACE} !important; color:#F3B4CA !important; border-color:#6A4A58 !important}}
[data-testid="stPopoverButton"] *, [data-testid="stBaseLinkButton-secondary"] *,
[data-testid="stBaseButton-secondaryFormSubmit"] *, [data-testid="stButtonGroup"] button * {{color:#F3B4CA !important}}
[data-testid="stPopoverButton"]:hover, [data-testid="stBaseLinkButton-secondary"]:hover,
[data-testid="stBaseButton-secondaryFormSubmit"]:hover, [data-testid="stButtonGroup"] button:hover
    {{background-color:{DK_RAISED} !important; border-color:{DK_ACCENT} !important}}
[data-testid="stButtonGroup"] button[data-selected="true"], [data-testid="stButtonGroup"] button[aria-checked="true"],
[data-testid="stButtonGroup"] button[aria-pressed="true"] {{background-color:#5A2438 !important}}
div[class*="st-key-sechead_"] [data-testid="stPopoverButton"] {{background:{DK_GOLD} !important;
    border-color:{DK_GOLD} !important}}
div[class*="st-key-sechead_"] [data-testid="stPopoverButton"] * {{color:#3D0E21 !important}}
[data-testid="stBaseButton-secondary"]:disabled, [data-testid="stBaseButton-secondary"]:disabled p,
[data-testid="stBaseButton-primary"]:disabled p {{color:{DK_MUTED} !important}}
[data-testid="stMetricDelta"] {{background:{DK_RAISED} !important}}
[data-testid="stMetricDelta"] * {{color:{DK_TEXT} !important}}
[data-testid="stProgressBarTrack"] {{background:{DK_RAISED} !important}}
[data-testid="stJson"] {{filter:invert(.88) hue-rotate(180deg)}}
.stApp [data-testid="stMarkdownContainer"] .stMarkdownColoredText {{filter:brightness(1.6)}}
[data-testid="stCode"], [data-testid="stCode"] > div {{background:#100E12 !important}}
[data-testid="stToast"] {{background:{DK_RAISED} !important; color:{DK_TEXT} !important}}
[data-testid="stToast"] * {{color:{DK_TEXT} !important}}
/* ---- alerts: a dark tint of each colour, light text ---- */
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"])
    {{background:rgba(70,130,220,.16) !important; color:#CFE0F7 !important}}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"])
    {{background:rgba(46,160,67,.17) !important; color:#BFE8C8 !important}}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"])
    {{background:rgba(242,194,48,.14) !important; color:#F6E2A2 !important}}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"])
    {{background:rgba(225,75,75,.17) !important; color:#F7C0C0 !important}}
[data-testid="stAlertContainer"] p, [data-testid="stAlertContainer"] li, [data-testid="stAlertContainer"] strong
    {{color:inherit !important}}
/* ---- Streamlit's data tables: drawn on a canvas, so their colours are flipped ---- */
[data-testid="stDataFrame"] {{filter:invert(.88) hue-rotate(180deg); border-radius:6px}}
/* ---- the app's own pieces ---- */
.stApp .st-key-function [data-testid="stRadioGroup"] > div {{background:{DK_SURFACE}; border-color:{DK_BORDER}}}
.stApp .st-key-function [data-testid="stRadioGroup"] > div:hover {{border-color:{DK_ACCENT}}}
.stApp .st-key-function [data-testid="stRadioGroup"] > div[data-selected="true"] {{background:#3A1E2B;
    border-color:{DK_ACCENT}; box-shadow:inset 0 0 0 1px {DK_ACCENT}}}
.stApp .st-key-function [data-testid="stRadioOption"] p {{color:{DK_TEXT}}}
.stApp .st-key-function [data-testid="stRadioCaption"] p {{color:{DK_MUTED}}}
.stApp .st-key-function [data-testid="stRadioGroup"] > div::before {{background:#3A1E2B}}
.stApp .st-key-function [data-testid="stRadioGroup"] > div::after {{background:{DK_ACCENT}}}
.stApp .st-key-function [data-testid="stRadioGroup"] > div[data-selected="true"]::before {{background:#861F41}}
.stApp .ct th {{background:#2E1A24 !important; color:#F4E3EA; border-bottom-color:{DK_ACCENT} !important}}
.stApp .ct td, .stApp .ct th {{border-color:rgba(255,255,255,.10)}}
.stApp .card {{box-shadow:0 1px 3px rgba(0,0,0,.4)}}
.stApp .card .cl, .stApp .note.small {{color:{DK_MUTED}}}
.stApp .card.main {{background:#33202A; border-color:rgba(229,138,171,.45)}}
.stApp .wait {{background:{DK_SURFACE}; color:{DK_TEXT}; border-color:{DK_BORDER}}}
.stApp .arw {{color:#8FB3E8}}
.stApp a.tablink {{color:#F3B4CA}}
.stApp .todo {{background:rgba(242,194,48,.14); border-left-color:{DK_GOLD}; color:#F6E2A2}}
.stApp .todo a {{color:{DK_GOLD}}}
.stApp .ct.howto .recb, .stApp .ct.howto td.mdl .ok, .stApp .gchk .ok {{color:#7FD493; border-color:rgba(127,212,147,.6)}}
.stApp .gchk .bad {{color:#F28B82}}
.stApp .alerts .e h4 {{color:#F28B82}} .stApp .alerts .w h4 {{color:#F2C230}} .stApp .alerts .i h4 {{color:#8FB3E8}}
.stApp .docs .have .mk {{color:#7FD493}}
/* the credit story */
.stApp .cs-driver {{background:#2A2216; color:#F4E7C8; border-left-color:#C8A13A}}
.stApp .cs-card {{background:{DK_SURFACE}; border-color:{DK_BORDER}}}
.stApp .cs-title, .stApp .cs-when, .stApp .sl-head {{color:{DK_ACCENT}}}
.stApp .cs-sum, .stApp .sl-sub, .stApp [style*="rgb(91, 80, 72)"] {{color:#CDBFC4 !important}}
.stApp .sl-cols, .stApp .cs-src {{color:#A99CA6}}
.stApp .sl-head {{border-bottom-color:{DK_BORDER}}}
.stApp .cs-down {{background:#33201F; border-color:#5E3632}}
.stApp .cs-change {{background:#2F2817; border-color:#5A4C27}}
.stApp .cs-risk td {{border-bottom-color:{DK_BORDER}}}
.stApp .cs-check {{color:#F2A65A}}
/* pictures keep their own colours */
.stApp img, [data-testid="stImage"] {{filter:none}}
</style>
"""
# Pop-ups (the Sources box, dialogs) are drawn outside the page's own element: every ".stApp something" rule covers them too
DARK_CSS = DARK_CSS.replace(".stApp ", ':is(.stApp, [data-testid="stPopoverBody"], [role="dialog"]) ')

THEME_CSS = """
<style>
/* the dark mode switch: its own slim row above the title, at the right, so it never covers the title */
.st-key-cw_theme {align-items:flex-end; margin-bottom:-1.1rem}
.st-key-cw_theme [data-testid="stWidgetLabel"] p {font-size:.85rem; white-space:nowrap}
.st-key-cw_theme [data-testid="stElementContainer"] {width:auto !important}
/* the left column's two buttons (twice as wide, and Streamlit's own arrow, which hides it) stay at its top right however far
   down it is scrolled: the column itself is what "fixed" is measured from */
section[data-testid="stSidebar"]:not([data-collapsed="true"]) {contain:layout}
[data-testid="stSidebarHeader"] {position:sticky; top:0; z-index:6; box-shadow:-24px 0 0 #F7F3EE, 24px 0 0 #F7F3EE;
    background:#F7F3EE}
[data-testid="stLayoutWrapper"]:has(> .st-key-cw_widen), .st-key-cw_widen {position:fixed; top:.8rem; right:3.1rem;
    width:auto !important; min-width:0; height:auto; z-index:7}
[data-testid="stLayoutWrapper"]:has(> .st-key-cw_widen) .st-key-cw_widen {position:static}
.st-key-cw_widen button {border:none !important; background:transparent !important; padding:.2rem .35rem;
    min-height:0; color:#861F41}
.st-key-cw_widen button [data-testid="stIconMaterial"] {font-size:1.35rem; width:auto; height:auto}
.st-key-cw_widen button:hover {background:rgba(134,31,65,.12) !important}
[data-testid="stSidebarUserContent"] {position:relative}
[data-testid="stSidebarUserContent"] [data-testid="stLayoutWrapper"]:first-child:has(.st-key-cw_widen)
    {margin-bottom:-1rem}                                             /* no empty gap where the button was made */
[data-testid="stSidebarCollapseButton"] {visibility:visible !important}
/* ---- the wordmark ---- */
.cw-brand {position:relative; display:inline-block; padding:.62em .7em .3em .25em; line-height:.98;
    font-size:clamp(2.9rem, 8.2vw, 5.6rem); text-align:center}
.cw-word {position:relative; z-index:2; font-family:"Palatino Linotype", Palatino, "Book Antiqua", Georgia,
    "Noto Serif", "DejaVu Serif", serif; font-weight:700; letter-spacing:-.005em; white-space:nowrap;
    background:linear-gradient(100deg, #3D0E21 0%, #861F41 18%, #B23A63 34%, #D9A92A 52%, #F5CF4E 62%,
    #C2557C 80%, #5E142D 100%);
    background-size:240% 100%; -webkit-background-clip:text; background-clip:text; color:transparent;
    -webkit-text-fill-color:transparent; animation:cw-sheen 7s ease-in-out infinite alternate;
    filter:drop-shadow(0 1px 0 rgba(255,255,255,.65)) drop-shadow(0 3px 8px rgba(134,31,65,.22))}
.cw-d {position:relative}               /* the gradient moves through the d with the rest of the word */
.cw-hat {position:absolute; width:.86em; height:.86em; left:.18em; top:-.66em; transform-origin:30% 88%;
    animation:cw-sway 4.5s ease-in-out infinite; overflow:visible;
    filter:drop-shadow(0 2px 2px rgba(61,14,33,.28))}
.cw-stream {position:absolute; z-index:1; left:-.1em; right:-.3em; bottom:-.05em; width:calc(100% + .4em);
    height:.95em; overflow:visible; pointer-events:none}
.cw-stream .flow {stroke-dasharray:6 10; animation:cw-flow 3.2s linear infinite}
.cw-spark {position:absolute; z-index:3; width:.3em; height:.3em; pointer-events:none;
    animation:cw-twinkle 3s ease-in-out infinite}
.cw-spark path {fill:#E9B92E}
.cw-spark.pk path {fill:#C2557C}
.cw-spark.s1 {left:-.05em; top:.1em; animation-delay:.2s}
.cw-spark.s2 {left:38%; top:-.05em; width:.2em; height:.2em; animation-delay:1.1s}
.cw-spark.s3 {right:-.15em; top:-.55em; width:.24em; height:.24em; animation-delay:1.9s}
.cw-spark.s4 {right:.15em; bottom:.05em; width:.18em; height:.18em; animation-delay:.6s}
.cw-spark.s5 {left:22%; bottom:-.12em; width:.16em; height:.16em; animation-delay:2.4s}
@keyframes cw-sheen {from {background-position:0% 50%} to {background-position:100% 50%}}
@keyframes cw-sway {0%, 100% {transform:rotate(20deg)} 50% {transform:rotate(28deg)}}
@keyframes cw-flow {to {stroke-dashoffset:-32}}
@keyframes cw-twinkle {0%, 100% {opacity:.25; transform:scale(.6) rotate(0)} 50% {opacity:1; transform:scale(1) rotate(25deg)}}
@media (prefers-reduced-motion:reduce) {.cw-word, .cw-hat, .cw-stream .flow, .cw-spark {animation:none}}
/* dark mode: a lighter gradient, a glow instead of a shadow */
.cw-dark .cw-word {background-image:linear-gradient(100deg, #E58AAB 0%, #F3B4CA 18%, #FBE3EC 34%, #F2C230 52%,
    #FFE08A 62%, #F3B4CA 80%, #D96C93 100%); filter:drop-shadow(0 0 12px rgba(229,138,171,.30))}
.cw-dark .cw-spark.pk path {fill:#F3B4CA}
.cw-dark .cw-stream {filter:brightness(1.2)}
.cw-dark .cw-hat {filter:drop-shadow(0 0 6px rgba(229,138,171,.45))}
</style>
"""

_SPARK = ("<svg class='cw-spark {cls}' viewBox='0 0 24 24' aria-hidden='true'><path d='M12 0C13 8 16 11 24 12C16 13 "
          "13 16 12 24C11 16 8 13 0 12C8 11 11 8 12 0Z'/></svg>")

# A wizard hat whose brim sits on top of the d and whose cone flops over to the right, the tip curling down.
_HAT = ("<svg class='cw-hat' viewBox='0 0 100 100' aria-hidden='true'>"
        "<defs><linearGradient id='cwHatCone' x1='0' y1='0' x2='1' y2='1'>"
        "<stop offset='0' stop-color='#B23A63'/><stop offset='1' stop-color='#5E142D'/></linearGradient>"
        "<linearGradient id='cwHatBrim' x1='0' y1='0' x2='0' y2='1'>"
        "<stop offset='0' stop-color='#861F41'/><stop offset='1' stop-color='#3D0E21'/></linearGradient></defs>"
        "<path d='M20 82 C28 62 36 40 52 24 C60 16 72 10 84 13 C92 15 96 22 93 30 C91 36 84 37 82 32 "
        "C80 28 84 25 86 27 C84 21 76 21 70 25 C60 33 58 50 62 66 C64 73 68 78 72 82 Z' "
        "fill='url(#cwHatCone)' stroke='#2B0917' stroke-width='1.6' stroke-linejoin='round'/>"
        "<path d='M22 76 C36 70 54 70 70 76 L72 82 C56 77 38 77 20 82 Z' fill='#E9B92E' stroke='#9C7414' "
        "stroke-width='1'/>"
        "<ellipse cx='46' cy='84' rx='42' ry='8' fill='url(#cwHatBrim)' stroke='#2B0917' stroke-width='1.6'/>"
        "<path d='M50 44C50.8 49 52.5 50.5 57 51C52.5 51.6 50.8 53 50 58C49.2 53 47.6 51.6 43 51C47.6 50.5 49.2 49 "
        "50 44Z' fill='#FFE08A'/>"
        "<circle cx='66' cy='40' r='1.8' fill='#FFE08A'/><circle cx='40' cy='64' r='1.4' fill='#FFE08A'/></svg>")

# The magic stream: two swoops under the word, from the left up towards the hat, in maroon to gold.
_STREAM = ("<svg class='cw-stream' viewBox='0 0 600 100' preserveAspectRatio='none' aria-hidden='true'>"
           "<defs><linearGradient id='cwStream' x1='0' y1='0' x2='1' y2='0'>"
           "<stop offset='0' stop-color='#5E142D' stop-opacity='0'/><stop offset='.25' stop-color='#A32E55' "
           "stop-opacity='.8'/><stop offset='.75' stop-color='#E3B030' stop-opacity='.9'/>"
           "<stop offset='1' stop-color='#F2C230' stop-opacity='.2'/></linearGradient></defs>"
           "<path d='M4 80 C150 104 330 100 470 88 C530 82 575 62 598 24' fill='none' stroke='url(#cwStream)' "
           "stroke-width='3.2' stroke-linecap='round'/>"
           "<path class='flow' d='M30 94 C170 110 340 104 480 94 C540 88 580 72 600 40' fill='none' "
           "stroke='url(#cwStream)' stroke-width='1.6' stroke-linecap='round'/>"
           "<circle cx='560' cy='66' r='2.6' fill='#F2C230' opacity='.85'/>"
           "<circle cx='585' cy='44' r='1.8' fill='#F2C230' opacity='.7'/>"
           "<circle cx='300' cy='88' r='1.6' fill='#C8A13A' opacity='.6'/></svg>")


def brand_html(dark: bool = False) -> str:
    """The wordmark, one line of HTML (Streamlit's markdown would read indented lines as code)."""
    sparks = "".join(_SPARK.format(cls=c) for c in ("s1", "s2 pk", "s3", "s4 pk", "s5"))
    return (f"<div class='cw-wrap{' cw-dark' if dark else ''}' style='text-align:center'>"
            "<div class='cw-brand' role='heading' aria-level='1' aria-label='Credit Wizard'>"
            f"{_STREAM}{sparks}"
            f"<span class='cw-word' aria-hidden='true'>Credit Wizar<span class='cw-d'>d{_HAT}</span></span>"
            "</div>"
            "</div>")


# Twice the normal width (300 to 600 pixels), on a screen wide enough to leave room for the page; a phone's left column
# already fills the screen.
WIDE_CSS = """<style>
@media (min-width:768px) {section[data-testid="stSidebar"]:not([data-collapsed="true"]) {
    width:min(600px, 70vw) !important; min-width:min(600px, 70vw) !important; max-width:none !important}
    body:has([data-testid="stSidebar"]:not([data-collapsed="true"])) .cw-brand {      /* the title fits what is left */
    font-size:clamp(1.7rem, calc((100vw - min(600px, 70vw)) * .1), 5.6rem)}}
</style>"""


def _flip_width() -> None:
    st.session_state["cw_wide"] = not st.session_state.get("cw_wide")


@st.fragment
def widen_button() -> None:
    """Top right of the left column: makes it twice as wide, and back. A fragment, so only this button runs again and
    the page behind it doesn't reload."""
    wide = bool(st.session_state.get("cw_wide"))
    with st.container(key="cw_widen"):
        st.button(":material/keyboard_tab_rtl:" if wide else ":material/keyboard_double_arrow_right:",
                  key="cw_widen_btn", type="tertiary", on_click=_flip_width,
                  help="Back to the normal width" if wide else "Make this column twice as wide")
        if wide:
            st.markdown(WIDE_CSS, unsafe_allow_html=True)


_ensure_dark_state()
st.markdown(THEME_CSS, unsafe_allow_html=True)
if is_dark():
    st.markdown(DARK_CSS, unsafe_allow_html=True)
with st.sidebar:
    widen_button()
