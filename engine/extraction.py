"""Milestone 4: AI extraction of covenant terms from the uploaded documents.

Free, through each person's own claude.ai account: for each document the app builds one small text file
(the instructions at the top, then the document's relevant sections, each page marked with its document and
PDF page number). The person uploads it to claude.ai and pastes Claude's answer back. Each answer is saved
under the document's fingerprint, so a document is only read once. (Answers saved earlier by the removed API
version still load.)

The answer is converted to the same layout as the hand-entered terms files (fixtures/*_terms.json and
*_capital_structure.json), so the whole Results tab works on it unchanged. Every quote is then checked
against the PDF text. Nothing company-specific lives here: sections are found by general headings and
defined terms used in any indenture, credit agreement or SEC filing.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import cache_files
from . import documents as D
from .categories import BANK as BANK_GROUP, CATEGORIES, PENDING

PROMPT_VERSION = 5            # 2: liability management blockers added; 3: removed again;
                              # 4: the covenant handbook checklist (handbook_terms), J.Crew and Serta included
                              # 5: definitions picked by topic too (e.g. "Consolidated Coverage Ratio" = the FCCR)
FREE, BUTTON = "free", "button"          # BUTTON: answers saved by the API version, removed 2026-11-28
USED_TYPES = ("indenture", "revolver", "term_loan", "10q", "10k")     # documents the AI step reads
BANK_TYPES = ("revolver", "term_loan")


def tokens(text: str) -> int:
    """Rough token count (about 4 characters per token for legal English)."""
    return len(text) // 4


# =================================================================== which documents, under which keys

def document_keys(docs: list) -> dict:
    """{key: Document} for the documents the AI step reads. The key is the document type
    ('indenture', 'revolver', ...), with _2, _3 added when there are two of the same type."""
    out = {}
    for d in docs:
        if d.doc_type not in USED_TYPES:
            continue
        key, n = d.doc_type, 2
        while key in out:
            key, n = f"{d.doc_type}_{n}", n + 1
        out[key] = d
    order = {t: i for i, t in enumerate(USED_TYPES)}
    return dict(sorted(out.items(), key=lambda kv: (order[kv[1].doc_type], kv[0])))


def skipped_documents(docs: list) -> list:
    return [d for d in docs if d.doc_type not in USED_TYPES]


# =================================================================== relevant sections

RATIOS = ["Fixed Charge Coverage Ratio", "Interest Coverage Ratio", "Consolidated Secured Net Leverage Ratio",
          "Consolidated Total Net Leverage Ratio", "Consolidated Net Leverage Ratio",
          "Consolidated First Lien Net Leverage Ratio", "Consolidated Leverage Ratio", "Total Net Leverage Ratio",
          "Secured Net Leverage Ratio", "First Lien Net Leverage Ratio", "Total Leverage Ratio",
          "Secured Leverage Ratio", "Consolidated Secured Leverage Ratio", "Consolidated Total Leverage Ratio"]
BOND_DEFS = RATIOS + ["Fixed Charges", "Cumulative Credit", "Permitted Liens", "Credit Facilities",
                      "Credit Facility", "Investment Grade Rating", "Fall-Away Event", "Covenant Suspension Event",
                      "Suspension Event", "Change of Control", "Permitted Holders", "Consolidated Net Income",
                      "Consolidated EBITDA", "EBITDA", "Permitted Investments", "Unrestricted Subsidiary",
                      "Applicable Premium", "Designated Non-cash Consideration"]
BANK_DEFS = RATIOS + ["Consolidated Total Debt", "Consolidated Secured Debt", "Consolidated Net Debt",
                      "Unrestricted Cash", "Termination Date", "Maturity Date", "Revolving Termination Date",
                      "Fall-Away Event",
                      "Specified Equity Contribution", "Cure Amount", "Liquidity", "Aggregate Commitments",
                      "Revolving Commitment", "Revolving Commitments", "Term Loan Commitment",
                      "Term Loan Commitments", "Commitment", "Commitments", "Applicable Rate", "Applicable Margin",
                      "Qualifying Acquisition", "Material Acquisition", "Change of Control", "Unrestricted Subsidiary",
                      "Excess Cash Flow", "Incremental Cap", "Prepayment Disposition", "Material Intellectual Property"]
# Definitions are also picked by what they are about, whatever the document calls them (SM Energy's FCCR is the
# "Consolidated Coverage Ratio", Gartner's the "Consolidated Fixed Charge Coverage Ratio").
BOND_DEF_WORDS = re.compile(r"coverage ratio|leverage ratio|debt to .*ratio|ebitda|fixed charges|interest expense|"
                            r"net income|permitted liens?$|permitted investments?$|unrestricted subsidiar|"
                            r"change of control|credit facilit|cumulative credit|applicable premium|"
                            r"investment grade|suspension|fall-away|permitted holders|designated non-cash", re.I)
BANK_DEF_WORDS = re.compile(r"coverage ratio|leverage ratio|debt to .*ratio|ebitda|fixed charges|interest expense|"
                            r"net debt|total debt|secured debt|commitments?$|applicable (rate|margin)|maturity date|"
                            r"termination date|change of control|unrestricted subsidiar|excess cash flow|"
                            r"incremental|cure amount|equity contribution|^liquidity$", re.I)
BOND_SECTIONS = (r"incurrence of indebtedness|limitation on indebtedness|indebtedness and|restricted payments|"
                 r"^liens|limitation on liens|asset sales?|asset dispositions?|events? of default|change of control|"
                 r"fall-away|suspension|investment grade|redemption|transactions with affiliates|merge|"
                 r"consolidat|^reports|reports and other information|payment restrictions|with consent of|"
                 r"unrestricted subsidiar")
BANK_SECTIONS = (r"financial covenants?|financial condition covenants?|right to cure|equity cure|cure right|"
                 r"incremental|prepayments?|events? of default|amendments and waivers|amendments, waivers|"
                 r"change of control|unrestricted subsidiar")
NOTE_REDEMPTION = re.compile(r"may redeem (?:the|all|some|up to)[\s\S]{0,1500}?\d{2,3}\.\d{2,3}%", re.I)
FILING_WORDS = re.compile(r"senior (?:secured )?notes due|revolving credit|term loan|debentures|share repurchase|"
                          r"repurchase program|liquidity and capital resources|balance sheets|total debt|"
                          r"finance leases", re.I)

HEADING = re.compile(r"^[ \t]*(?:SECTION|Section)?[ \t]*(\d{1,2}\.\d{1,2})\.?[ \t]+([A-Z][^\n]{2,140})$", re.M)
# "X" means ... / "X" shall mean ... / "X" has the meaning ... / "X": ... (colon style, e.g. JPMorgan forms)
DEFINITION = re.compile(r"[“\"]\s*([A-Z][^”\"\n]{1,80})[”\"](?:(?:,? at any time,)?\s+(?:means|shall mean|has the meaning)"
                        r"|\s*:)")
# A heading followed by its text on the same line: "7.1 Financial Condition Covenant. Permit the ..."
INLINE_HEADING = re.compile(r"^[ \t]*(?:SECTION|Section)?[ \t]*(\d{1,2}\.\d{1,2})\.?[ \t]+([A-Z][^.\n]{2,80})\.[ \t]",
                            re.M)
NOTE_FACE = re.compile(r"promises to pay[\s\S]{0,400}?\bon\s+(?:January|February|March|April|May|June|July|August|"
                       r"September|October|November|December)\s+\d{1,2},\s+\d{4}", re.I)
SMALL_WORDS = {"of", "and", "or", "the", "to", "on", "in", "for", "a", "an", "by", "with", "under", "as", "at"}


def _title_like(text: str) -> bool:
    """A section title (mostly capitalised words), not a sentence that starts with a cross-reference."""
    words = re.findall(r"[A-Za-z][\w\-’']*", text)
    big = [w for w in words if w.lower() not in SMALL_WORDS]
    return bool(big) and sum(w[0].isupper() for w in big) / len(big) >= 0.75 and len(words) <= 18


def _joined(doc) -> tuple:
    text, starts = "", []
    for p in doc.pages:
        starts.append((len(text), p.number))
        text += p.text + "\n"
    return text, starts


def _page_at(starts: list, pos: int) -> int:
    n = starts[0][1]
    for s, num in starts:
        if s > pos:
            break
        n = num
    return n


def relevant_pages(doc) -> dict:
    """{page number: why it was picked}. Cover pages, the covenant sections that matter for this type of
    document (each running to the next section heading) and the key definitions (each running to the next
    definition)."""
    if not doc.pages:
        return {}
    text, starts = _joined(doc)
    keep = {}

    def span(a, b, why, cap):
        first, last = _page_at(starts, a), _page_at(starts, max(a, b - 1))
        for n in range(first, min(last, first + cap - 1) + 1):
            keep.setdefault(n, why)

    for n in (1, 2):
        if doc.page(n):
            keep.setdefault(n, "cover")
    if doc.doc_type in ("10q", "10k"):
        for p in doc.pages:
            if len(FILING_WORDS.findall(p.text)) >= 2:
                keep.setdefault(p.number, "debt, cash and buybacks")
        return dict(sorted(keep.items()))

    bond = doc.doc_type == "indenture"
    if bond:        # the face of the form of note: the only place that gives the exact maturity date
        faces = [p.number for p in doc.pages if NOTE_FACE.search(p.text)]
        for n in faces[:2]:
            keep.setdefault(n, "form of note (exact maturity date)")
        for n in [p.number for p in doc.pages if NOTE_REDEMPTION.search(p.text)][:4]:
            keep.setdefault(n, "redemption (call) prices")
    heads = sorted([m for m in HEADING.finditer(text) if _title_like(m.group(2))] +
                   [m for m in INLINE_HEADING.finditer(text) if _title_like(m.group(2))], key=lambda m: m.start())
    for i, m in enumerate(heads):
        if re.search(BOND_SECTIONS if bond else BANK_SECTIONS, m.group(2), re.I):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            span(m.start(), end, f"Section {m.group(1)} {m.group(2).strip()[:60]}", 10)
    wanted = {t.lower() for t in (BOND_DEFS if bond else BANK_DEFS)}
    words = BOND_DEF_WORDS if bond else BANK_DEF_WORDS
    defs = list(DEFINITION.finditer(text))
    for i, m in enumerate(defs):
        name = m.group(1).strip()
        if name.lower() in wanted or words.search(name):
            end = defs[i + 1].start() if i + 1 < len(defs) else m.end() + 3000
            span(m.start(), end, f"Definition of “{m.group(1).strip()}”", 6)
    return dict(sorted(keep.items()))


@dataclass
class FilePart:
    key: str
    document: object
    pages: list            # page numbers included
    tokens: int
    full_tokens: int
    whole: bool


def page_block(key: str, page) -> str:
    return f'<page document="{key}" number="{page.number}">\n{page.text.strip()}\n</page>\n'


def document_header(key: str, doc) -> str:
    return (f'- document="{key}": {D.TYPE_LABELS.get(doc.doc_type, doc.doc_type)}, file "{doc.name}"'
            f'{", dated " + doc.date if doc.date else ""}, {doc.page_count} pages')


def plan_file(keyed: dict, extra_pages: Optional[dict] = None, whole: Optional[set] = None) -> list:
    """Which pages of each document go in the combined file."""
    extra_pages, whole = extra_pages or {}, whole or set()
    parts = []
    for key, doc in keyed.items():
        full = sum(tokens(p.text) for p in doc.pages)
        if key in whole:
            pages = [p.number for p in doc.pages]
        else:
            pages = sorted(set(relevant_pages(doc)) | {n for n in extra_pages.get(key, []) if doc.page(n)})
        parts.append(FilePart(key, doc, pages, sum(tokens(doc.page(n).text) for n in pages), full, key in whole))
    return parts


def build_file(keyed: dict, extra_pages: Optional[dict] = None, whole: Optional[set] = None) -> tuple:
    """(text of the combined file for claude.ai, the FileParts). Instructions are at the top."""
    parts = plan_file(keyed, extra_pages, whole)
    out = [instructions(FREE), "", "DOCUMENTS IN THIS FILE", ""]
    for fp in parts:
        out.append(document_header(fp.key, fp.document) +
                   (" (all pages included)" if fp.whole else f" ({len(fp.pages)} relevant pages included)"))
    out += ["", "Pages that are not included were left out because they do not contain the covenant sections "
                "or definitions listed above.", "", "=" * 30 + " DOCUMENT TEXT " + "=" * 30, ""]
    for fp in parts:
        for n in fp.pages:
            out.append(page_block(fp.key, fp.document.page(n)))
    return "\n".join(out), parts


# Free plans have smaller limits than the API. Above this the app warns the file may be too big.
FREE_PLAN_WARNING_TOKENS = 120_000
PASTE_MESSAGE = ("Please follow the instructions at the top of the attached file and answer with the JSON "
                 "object only, written directly in your reply (not as an artifact or a file).")
NO_JSON_MESSAGE = ("Please write the whole answer again as one JSON object directly in your reply, not as an "
                   "artifact or a file, with no other text.")


# =================================================================== the answer layout

def _src():
    return {"type": "object", "additionalProperties": False,
            "required": ["document", "page", "section", "quote"],
            "properties": {"document": {"type": "string"}, "page": {"type": "integer"},
                           "section": {"type": "string"}, "quote": {"type": "string"}}}


def _null(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


NUM, NUM_NULL, STR, BOOL = {"type": "number"}, {"type": ["number", "null"]}, {"type": "string"}, {"type": "boolean"}
STR_NULL, BOOL_NULL = {"type": ["string", "null"]}, {"type": ["boolean", "null"]}


def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


COVENANT_IDS = {
    "bank_secured_net_leverage": "bank maintenance test: maximum secured (or first-lien) net leverage",
    "bank_total_net_leverage": "bank maintenance test: maximum total net leverage (include it even if it only "
                               "applies later, e.g. after a fall-away event, with active=false)",
    "bank_interest_coverage": "bank maintenance test: minimum interest coverage",
    "bank_fixed_charge_coverage": "bank maintenance test: minimum fixed charge coverage",
    "bank_springing_test": "a bank test that only applies when the revolver is drawn above a level (kind springing)",
    "bond_ratio_debt_fccr": "indenture ratio-debt incurrence test based on fixed charge coverage",
    "bond_ratio_debt_leverage": "indenture ratio-debt incurrence test based on leverage",
    "bond_liens_secured_leverage": "indenture permission to add secured debt / liens while secured leverage is "
                                   "at or below a level (kind permission)",
    "bond_unlimited_rp": "indenture permission for unlimited restricted payments while total leverage is below a "
                         "level (kind permission)",
    "other_covenant": "any other ratio test or ratio-based permission",
}
BASKET_IDS = {
    "credit_facilities": "indenture debt basket for credit facilities (bank debt)",
    "general_debt": "indenture general debt basket",
    "general_liens": "indenture general lien basket (other secured debt)",
    "general_rp": "indenture general restricted payments basket",
    "jv_unrestricted_investments": "indenture basket for investments in joint ventures / unrestricted subsidiaries",
    "other_basket": "any other basket with a dollar size",
}
DEFINITION_IDS = {
    "fccr_definition": "how the Fixed Charge Coverage Ratio is calculated (indenture)",
    "fixed_charges_definition": "what Fixed Charges include (indenture)",
    "rp_builder": "the restricted payments builder basket (e.g. Cumulative Credit / 50% of net income)",
    "bank_secured_leverage_definition": "how the banks' secured (or first-lien) net leverage ratio is calculated",
    "bank_total_leverage_definition": "how the banks' total net leverage ratio is calculated",
    "interest_coverage_definition": "how the banks' interest coverage ratio is calculated",
    "other_definition": "any other definition that matters for the covenants",
}
OTHER_IDS = {
    "cross_acceleration": "the indenture's cross-default / cross-acceleration event of default and its dollar "
                          "threshold (say which one it is)",
    "change_of_control": "the change of control put (price, and whether a rating event is also needed)",
    "asset_sales": "the asset sale proceeds threshold(s)",
    "fall_away": "covenants that fall away or are suspended at investment grade",
    "springing_maturity": "a loan maturity that moves earlier if other debt is still outstanding",
    "equity_cure": "the banks' equity cure right",
    "other_term": "anything else important for a bondholder",
}

GROUP_OF = {cid: group for cid, _, group, _, _ in CATEGORIES}
HANDBOOK_IDS = {tid: (name, typical, "credit agreement" if GROUP_OF[cid] == BANK_GROUP or tid == "soft_call"
                      else "indenture or credit agreement" if tid == "serta_blocker" else "indenture")
                for cid, tid, name, typical in PENDING}
HANDBOOK_HINTS = {
    "jcrew_blocker": "a rule stopping valuable assets (e.g. material intellectual property) being moved to, or held "
                     "by, unrestricted subsidiaries",
    "serta_blocker": "a rule that loans or notes (or their liens) cannot be subordinated, or the payment waterfall "
                     "changed, without the consent of each affected lender or holder",
    "builder_dings": "which restricted payment baskets reduce the builder basket (and whether the general basket does)",
    "revolver_fully_drawn": "whether unused revolving commitments count as debt in the secured leverage test",
    "ebitda_addbacks": "which cash one-off costs are added back, and whether that is capped",
    "call_schedule": "first call date and the call prices by year (often in the form of note, 'Redemption')",
    "soft_call": "a prepayment premium (e.g. 1%) if term loans are repriced soon after closing",
    "mfn": "a most-favoured-nation clause on the margin of new incremental loans",
}
HANDBOOK_ITEM = _obj({"id": {"type": "string", "enum": list(HANDBOOK_IDS)}, "text": STR,
                      "comparison": {"type": "string", "enum": ["tighter", "standard", "looser", "not_comparable"]},
                      "source": _src()})

COVENANT = _obj({
    "id": {"type": "string", "enum": list(COVENANT_IDS)}, "name": STR, "document": STR,
    "family": {"type": "string", "enum": ["coverage", "secured_leverage", "total_leverage", "gross_leverage"]},
    "direction": {"type": "string", "enum": ["min", "max"]}, "limit": NUM,
    "kind": {"type": "string", "enum": ["maintenance", "incurrence", "permission", "springing"]},
    "frequency": STR_NULL, "active": BOOL, "inactive_reason": STR, "strict": BOOL, "detail": STR,
    "cash_netting_cap": NUM_NULL, "source": _src()})
BASKET = _obj({
    "id": {"type": "string", "enum": list(BASKET_IDS)}, "name": STR, "greater_of_amount": NUM,
    "ebitda_pct": NUM_NULL, "add_on": NUM, "formula_text": STR, "can_be_secured": BOOL, "source": _src()})
DEFINITION_ITEM = _obj({"id": {"type": "string", "enum": list(DEFINITION_IDS)}, "name": STR, "text": STR,
                        "source": _src()})
OTHER = _obj({"id": {"type": "string", "enum": list(OTHER_IDS)}, "name": STR, "amount": NUM_NULL, "text": STR,
              "source": _src()})
BOND = _obj({"name": STR, "short_name": STR, "coupon": NUM, "principal": NUM, "maturity_date": STR,
             "secured": BOOL, "source": _src()})
SCHEDULE = _null(_obj({"years": {"type": "array", "items": _obj({"year": STR, "amount": NUM})}, "after": NUM_NULL,
                       "source": _src()}))
INSTRUMENT = _obj({"name": STR, "principal": NUM, "commitment": NUM_NULL, "maturity_date": STR_NULL,
                   "maturity_year_only": BOOL, "rate_type": {"type": "string", "enum": ["fixed", "floating"]},
                   "rate": NUM_NULL, "sofr_margin": NUM_NULL, "secured": BOOL_NULL, "bank_facility": BOOL,
                   "is_revolver": BOOL, "schedule": SCHEDULE, "source": _src()})
BUYBACKS = _obj({"program_size": NUM_NULL, "cumulative_program": NUM_NULL, "year_to_date": NUM_NULL,
                 "dividend_per_share": NUM_NULL, "source": _src()})
DEBT = _obj({"as_of": STR, "cash": NUM, "cash_source": _src(), "instruments": {"type": "array", "items": INSTRUMENT},
             "buybacks": _null(BUYBACKS)})
SCHEMA = _obj({
    "company": STR,
    "our_bond": _null(BOND),
    "covenants": {"type": "array", "items": COVENANT},
    "baskets": {"type": "array", "items": BASKET},
    "definitions": {"type": "array", "items": DEFINITION_ITEM},
    "other_terms": {"type": "array", "items": OTHER},
    "debt": _null(DEBT),
    "handbook_terms": {"type": "array", "items": HANDBOOK_ITEM},
    "handbook_missing": {"type": "array", "items": {"type": "string", "enum": list(HANDBOOK_IDS)}},
    "not_found": {"type": "array", "items": STR},
})


def _id_list(ids: dict) -> str:
    return "\n".join(f"    - {k}: {v}" for k, v in ids.items())


HANDBOOK_PAGE = re.compile(r"\s*\(p\.[^)]*\)")


def _handbook_list() -> str:
    """One line per checklist term; the handbook's page numbers are dropped (the reader does not have it)."""
    return "\n".join(f"    - {tid} ({where}): {name}{' (' + HANDBOOK_HINTS[tid] + ')' if tid in HANDBOOK_HINTS else ''}."
                     f" Typical: {HANDBOOK_PAGE.sub('', typical)}" for tid, (name, typical, where) in HANDBOOK_IDS.items())


def instructions(mode: str) -> str:
    """The same instructions and answer layout for both versions."""
    text = f"""INSTRUCTIONS FOR THE AI

You are helping a student-managed high yield bond fund analyse the covenants of a company's debt. Read the
document text below. It is split into pages, each marked <page document="KEY" number="N">. Pull out the terms
listed here and answer with one JSON object.

Rules
1. Every item needs a source: the document KEY from the page marker, the page NUMBER from the page marker
   (not the number printed on the page), the section (e.g. "4.03(b)(xii)" or "Definitions: Fixed Charges"),
   and a quote copied word for word from that page. Keep quotes short (5 to 25 words) and pick the words that
   prove the number. To skip words inside a quote, write "..." between the parts. Never paraphrase in a quote.
2. Only report what the text says. If something is not in the text, leave it out and add a short line about it
   to "not_found". Never guess.
3. All dollar amounts are in $ THOUSANDS: $450,000,000 is 450000 and "$1,025 million" is 1025000. SEC filings
   usually show tables "in millions": multiply those by 1000.
4. Percentages and rates are decimals: 7.125% is 0.07125, 75% of EBITDA is 0.75. Ratios are plain numbers:
   3.00:1.00 is 3.0. Dates are YYYY-MM-DD.
5. Write "name", "text", "detail" and "formula_text" in plain English for a student analyst.

What to extract

our_bond: the notes issued under the indenture (name, short_name such as "7.125% 2031 notes", coupon, original
principal, maturity date, secured or not). null if there is no indenture.

covenants: every ratio test and ratio-based permission. family is coverage, secured_leverage (use this for
first-lien leverage too, and say so in detail), total_leverage (total debt minus cash) or gross_leverage (total
debt with no cash taken off: check the debt definition, which often subtracts cash). cash_netting_cap is the
most cash that may be taken off the debt (e.g. "reduced by Unrestricted Cash ... not to exceed $500,000,000" is
500000), null if there is no cap. direction is "min" when the ratio must stay at
or above the limit and "max" when it must stay at or below. kind is "maintenance" (tested every period, a
breach is a default), "incurrence" (only stops new debt or payments), "permission" (something is allowed while
the ratio is on the right side) or "springing" (a bank test that only applies above a usage level). strict is
true when the text says "less than" or "greater than" rather than "not exceed" / "at least". active is false
for a test that does not apply yet, with inactive_reason saying why. Put step-ups (e.g. a higher limit after an
acquisition) in detail. Use these ids:
{_id_list(COVENANT_IDS)}
  The same bank test in two credit agreements is listed once per document; the app merges them.

baskets: the indenture's dollar baskets, written as "the greater of $X and Y% of EBITDA, plus $Z":
greater_of_amount is X, ebitda_pct is Y (null if there is no EBITDA part), add_on is Z (0 if none).
can_be_secured is true when that debt may be secured. Use these ids:
{_id_list(BASKET_IDS)}

definitions: Use these ids:
{_id_list(DEFINITION_IDS)}

other_terms: amount is the dollar threshold if there is one, otherwise null. Use these ids:
{_id_list(OTHER_IDS)}

debt (only from a 10-Q or 10-K; null otherwise): the balance sheet date (as_of), cash and cash equivalents,
and each debt instrument in the debt table at its principal amount (not the carrying value). For a revolver
give principal drawn and commitment (the facility size), with is_revolver true. bank_facility is true for loans
under a credit agreement (revolver, term loans). rate_type is floating for SOFR-based loans; give the current
rate if stated and the SOFR margin if stated. secured is null if the filing does not say. maturity_year_only is
true when only the year is given (then use December 31 of that year). schedule: only for debt with no single
maturity date (finance leases, asset financing, other debt) when the filing has a table of what is due each year
(for example "Maturities of lease liabilities"): each year's amount as the table gives it, after = the one total
it gives for the years after ("Thereafter"), with that table's page and quote; null otherwise. buybacks: the share repurchase program
size, the total bought back under it to date (cumulative_program), the amount bought this year to date
(year_to_date), and the dividend per share (0 if the company pays none).

handbook_terms: the covenant checklist below. For each term that applies to this type of document (shown in
brackets), say what the document says in one or two plain sentences ("text", with the numbers), and compare it
with the typical term given: "tighter" (protects the bondholder more), "standard", "looser" (protects the
bondholder less) or "not_comparable". Each needs a source like every other item. A term can appear once per
document. List the ids of terms that apply to this document but are not in it in "handbook_missing" (for example
no J.Crew blocker). A 10-Q or 10-K has none of these: give two empty lists.
{_handbook_list()}

company: the company's name.
"""
    text += f"""
Answer layout: reply with ONLY the JSON object, no other text, matching this JSON schema exactly (every field
must be present; use null where the schema allows it):
{json.dumps(SCHEMA, separators=(",", ":"))}
The schema above only DESCRIBES the answer. Do not send the schema back: send the extracted terms themselves, an
object that starts like {{"company": "<company name>", "our_bond": {{...}}, "covenants": [{{...}}, ...], ...}}.
"""
    if mode == FREE:
        text += "\nWrite the JSON directly in your reply, not as an artifact, a document or a file.\n"
        text += "If the answer is too long for one reply, stop at a clean point and the user will ask you to continue.\n"
    return text


# =================================================================== checking a pasted answer

class AnswerError(ValueError):
    def __init__(self, problems: list, fix_message: str):
        super().__init__("; ".join(problems))
        self.problems, self.fix_message = problems, fix_message


def _types(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    return {str: "string", list: "array", dict: "object"}.get(type(value), "?")


def _ok_type(value, want) -> bool:
    have = _types(value)
    want = want if isinstance(want, list) else [want]
    return have in want or (have == "integer" and "number" in want) or \
        (have == "number" and "integer" in want and float(value).is_integer())


# Fields added after the first version. An older reply (or saved answer) without them is still fine.
MAY_BE_MISSING = {"cash_netting_cap", "handbook_terms", "handbook_missing", "schedule"}


def validate(value, schema: dict = SCHEMA, where: str = "answer", out: Optional[list] = None) -> list:
    """Plain-English list of the places where the answer does not match the layout."""
    out = [] if out is None else out
    if len(out) >= 15:
        return out
    if "anyOf" in schema:
        if value is None:
            return out
        return validate(value, schema["anyOf"][0], where, out)
    if not _ok_type(value, schema["type"]):
        out.append(f"{where} should be {schema['type'] if isinstance(schema['type'], str) else ' or '.join(schema['type'])}"
                   f", not {_types(value)}")
        return out
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{where} is '{value}', which is not one of: {', '.join(schema['enum'])}")
    if schema.get("type") == "object":
        for k in schema["required"]:
            if k not in value and k in MAY_BE_MISSING:
                continue                    # added later: replies made before it may leave it out (= null)
            if k not in value:
                out.append(f"{where} is missing '{k}'")
            else:
                validate(value[k], schema["properties"][k], f"{where}.{k}", out)
    if schema.get("type") == "array":
        for i, v in enumerate(value):
            label = v.get("id") or v.get("name") if isinstance(v, dict) else None
            validate(v, schema["items"], f"{where}[{i + 1}{' ' + label if label else ''}]", out)
    return out


def _strip(text: str) -> str:
    text = re.sub(r"```(?:json)?", "", text)
    return text.strip()


def _json_part(text: str) -> str:
    a = text.find("{")
    b = text.rfind("}")
    return text[a:b + 1] if a >= 0 and b > a else text


def _is_layout(data: dict) -> bool:
    """True when the pasted JSON is the schema itself ({"type": "object", "properties": {...}}), not an answer."""
    props = data.get("properties")
    return isinstance(props, dict) and "company" in props and isinstance(props["company"], dict) \
        and "type" in props["company"]


def _unwrap(data: dict, depth: int = 0) -> dict:
    """Claude sometimes wraps the answer in one extra name, e.g. {"extraction": {...}}: find the real answer."""
    top = set(SCHEMA["required"])
    if top & set(data) or depth > 3:
        return data
    for v in data.values():
        if isinstance(v, dict):
            inner = _unwrap(v, depth + 1)
            if top & set(inner):
                return inner
    return data


def parse_answer(parts) -> dict:
    """Claude's pasted answer (one text, or several parts if Claude was asked to continue) -> the answer dict.
    Raises AnswerError with plain problems and a message to paste back to Claude."""
    if isinstance(parts, str):
        parts = [parts]
    texts = [_strip(p) for p in parts if p and p.strip()]
    if not texts:
        raise AnswerError(["The answer box is empty."], PASTE_MESSAGE)
    joined = "".join(texts) if len(texts) > 1 else texts[0]
    if "follow the instructions at the top of the attached file" in joined and "{" not in joined:
        raise AnswerError(["This is the message to send to the AI, not its reply. Paste it into your AI chat "
                           "(with the document's file attached), wait for the AI's answer, then copy that "
                           "answer into this box."], PASTE_MESSAGE)
    if "DOCUMENTS IN THIS FILE" in joined or "<page document=" in joined:
        raise AnswerError(["This is the file the app made FOR the AI (step 1), not the AI's answer. Attach that file in "
                           "your AI chat and send the message, then bring back what the AI writes (it starts with "
                           "{): paste it here, or upload it if the AI gave it as a file. If this file is in the "
                           "upload box, remove it there (the x next to its name)."],
                          PASTE_MESSAGE)
    candidates = [_json_part(joined), _json_part("".join(_strip(t) for t in texts)),
                  _json_part("\n".join(texts))]
    data, err = None, None
    for c in candidates:
        try:
            data = json.loads(c)
            break
        except json.JSONDecodeError as e:
            err = e
    if data is None:
        if "{" not in joined:
            raise AnswerError(["The pasted text has no JSON in it. The AI may have put its answer in a panel or a "
                               "file instead of the reply: if so, open it and copy from there, or download the "
                               "file and upload it below the answer box. Otherwise, paste this message to the AI."],
                              NO_JSON_MESSAGE)
        if joined.count("{") > joined.count("}"):
            raise AnswerError(["The answer stops partway through (the AI probably ran out of room)."],
                              "Please continue the JSON exactly where you stopped, with no other text.")
        raise AnswerError([f"The answer is not valid JSON ({err.msg} near character {err.pos})."],
                          "Your answer was not valid JSON. Please send the whole answer again as one JSON object "
                          "only, with no other text.")
    if isinstance(data, list) and len(data) == 1:
        data = data[0]
    if not isinstance(data, dict):
        raise AnswerError(["The answer should be one JSON object { ... }."], PASTE_MESSAGE)
    if _is_layout(data):
        raise AnswerError(["This is the answer layout from the instructions (a description of the sections, like "
                           "\"type\": \"object\"), not the extracted terms. Either the AI sent the layout back "
                           "instead of filling it in, or the pasted text came from the instructions rather than "
                           "the AI's reply."],
                          "You sent back the layout (the JSON schema) instead of an answer that follows it. Please "
                          "read the documents in the attached file and send the extracted terms as one JSON object "
                          "whose top-level keys are " + ", ".join(SCHEMA["required"]) + " (for example "
                          "\"company\": \"<the company name>\" and \"covenants\": [ ... ] filled with the terms you "
                          "found), not the schema, with no other text.")
    data = _unwrap(data)
    top = SCHEMA["required"]
    if not any(k in data for k in top):
        found = ", ".join(f"'{k}'" for k in list(data)[:12]) or "nothing"
        raise AnswerError([f"The answer's top level has {found} instead of the expected sections "
                           f"({', '.join(top)})."],
                          "Your JSON uses different top-level names from the layout in the instructions. Please "
                          "send it again as one JSON object whose top-level keys are exactly: " + ", ".join(top) +
                          ". Use the layout in the instructions, with no other text.")
    problems = validate(data)
    if problems:
        raise AnswerError(problems, "Your JSON does not match the layout in the instructions:\n- " +
                          "\n- ".join(problems) + "\nPlease send the corrected JSON object only.")
    return data


# =================================================================== merging answers (one per document)

def merge(answers: list) -> dict:
    """Combine answers (one per document or per piece of a document) into one."""
    out = {"company": "", "our_bond": None, "bonds": [], "covenants": [], "baskets": [], "definitions": [],
           "other_terms": [], "debt": None, "not_found": [], "handbook_terms": [], "handbook_missing": []}
    # read with the checklist: every answer from an indenture or credit agreement has it (10-Q answers do not count)
    contracts = [a for a in answers if a.get("our_bond") or a.get("covenants") or a.get("baskets")]
    out["handbook_read"] = bool(contracts) and all("handbook_terms" in a for a in contracts)
    for a in answers:
        out["company"] = out["company"] or a.get("company") or ""
        out["our_bond"] = out["our_bond"] or a.get("our_bond")
        for b in a.get("bonds") or ([a["our_bond"]] if a.get("our_bond") else []):   # every indenture's bond
            if not any(x.get("coupon") == b.get("coupon") and x.get("maturity_date") == b.get("maturity_date")
                       for x in out["bonds"]):
                out["bonds"].append(b)
        if a.get("debt") and (not out["debt"] or not out["debt"].get("instruments")):
            out["debt"] = a["debt"]
        for c in a.get("covenants", []):
            same = next((x for x in out["covenants"] if c["id"] != "other_covenant" and x["id"] == c["id"]
                         and abs(x["limit"] - c["limit"]) < 1e-9), None)
            if same is None:
                out["covenants"].append(dict(c))
            elif c["document"] != same["document"]:
                same.setdefault("also_in", [])
                if c["document"] not in same["also_in"]:
                    same["also_in"].append(c["document"])
        for group in ("baskets", "definitions", "other_terms"):
            for item in a.get(group, []):
                if item["id"].startswith("other_") or not any(x["id"] == item["id"] for x in out[group]):
                    out[group].append(dict(item))
        for h in a.get("handbook_terms") or []:
            if not any(x["id"] == h["id"] and x["source"]["document"] == h["source"]["document"]
                       for x in out["handbook_terms"]):
                out["handbook_terms"].append(dict(h))
        out["handbook_missing"] += [m for m in a.get("handbook_missing") or [] if m not in out["handbook_missing"]]
        out["not_found"] += [n for n in a.get("not_found", []) if n not in out["not_found"]]
    found = {h["id"] for h in out["handbook_terms"]}
    out["handbook_missing"] = [m for m in out["handbook_missing"] if m not in found]
    return out


# =================================================================== converting to the terms-file layout

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")[:40] or "item"


def _unique(base: str, used: set) -> str:
    key, n = base, 2
    while key in used:
        key, n = f"{base}_{n}", n + 1
    used.add(key)
    return key


def _money(v) -> str:
    if v is None:
        return "n.a."
    if v == 0:
        return "$0"
    return f"${v / 1000:,.0f}mm" if abs(v) >= 1000 else f"${v:,.0f}k"


def _documents_info(keyed: dict) -> dict:
    return {k: {"file": d.name, "short_name": D.TYPE_LABELS.get(d.doc_type, d.doc_type) +
                (f" ({d.date[:4]})" if d.doc_type in ("10q", "10k") and d.date else ""),
                "label": "the " + D.TYPE_LABELS.get(d.doc_type, d.doc_type).lower().replace(" credit agreement", ""),
                "type": d.doc_type, "date": d.date}
            for k, d in keyed.items()}


def _notes(terms: dict) -> list:
    """Covenant notes, ranked by tier, built only from what was extracted (no company-specific text)."""
    cov = {c["id"]: c for c in terms["covenants"]}
    other = {o["id"]: o for o in terms["other_terms"]}
    notes = []
    tests = [i for i in ("bank_secured_net_leverage", "bank_total_net_leverage", "bank_interest_coverage")
             if i in cov and cov[i]["active"]]
    if tests:
        parts = []
        if "bank_secured_net_leverage" in tests:
            parts.append("secured net leverage of at most {secured_limit} (LTM {ltm_secured_net_leverage})")
        if "bank_total_net_leverage" in tests:
            gross = cov["bank_total_net_leverage"]["family"] == "gross_leverage"
            parts.append(("total leverage (debt ÷ EBITDA, no cash taken off)" if gross else "total net leverage")
                         + " of at most {bank_total_limit} (LTM {ltm_bank_total_leverage})")
        if "bank_interest_coverage" in tests:
            parts.append("interest coverage of at least {icr_limit} (LTM {ltm_interest_coverage})")
        notes.append({"tier": 1, "text": "Bank maintenance tests are the earliest trigger: " + " and ".join(parts) +
                      ", tested every quarter.", "source_ids": tests})
    if "cross_acceleration" in other:
        notes.append({"tier": 1, "text": other["cross_acceleration"]["text"], "source_ids": ["cross_acceleration"]})
    if "bond_unlimited_rp" in cov:
        notes.append({"tier": 1, "text": "Unlimited restricted payments: LTM total net leverage is "
                                         "{ltm_total_net_leverage} vs. the {rp_limit} threshold.",
                      "source_ids": ["bond_unlimited_rp"]})
    if "bond_liens_secured_leverage" in cov:
        ids = ["bond_liens_secured_leverage"] + (["general_liens"] if any(b["id"] == "general_liens"
                                                                          for b in terms["baskets"]) else [])
        notes.append({"tier": 1, "text": "We rank behind about {secured_debt} of secured debt, and the liens test "
                                         "allows more while secured net leverage is at most {liens_limit} "
                                         "(LTM {ltm_secured_net_leverage}). S&P recovery rating on our notes: "
                                         "'{sp_recovery_grade}'.", "source_ids": ids})
    for i, tier in (("fall_away", 2), ("change_of_control", 2), ("springing_maturity", 2), ("asset_sales", 3),
                    ("equity_cure", 3)):
        if i in other:
            notes.append({"tier": tier, "text": other[i]["text"], "source_ids": [i]})
    general = [b for b in ("general_debt", "general_rp", "jv_unrestricted_investments")
               if any(x["id"] == b for x in terms["baskets"])]
    if general:
        names = {"general_debt": "debt {general_debt_basket}", "general_rp": "restricted payments {general_rp_basket}",
                 "jv_unrestricted_investments": "JV / unrestricted subsidiary investments {jv_basket}"}
        notes.append({"tier": 3, "text": "General baskets: " + ", ".join(names[b] for b in general) + " (LTM).",
                      "source_ids": general})
    return notes


def _year_end(date: Optional[str], year_only: bool) -> Optional[str]:
    if not date:
        return None
    m = re.match(r"(\d{4})", date)
    if year_only and m:
        return f"{m.group(1)}-12-31"
    try:
        return dt.date.fromisoformat(date[:10]).isoformat()
    except ValueError:
        return f"{m.group(1)}-12-31" if m else None


def to_bundle(answer: dict, keyed: dict) -> dict:
    """The answer -> {"terms": ..., "capital_structure": ... or None} in the hand-entered files' layout."""
    answer = copy.deepcopy(answer)
    docs = _documents_info(keyed)
    used = set()
    covenants = []
    for c in answer.get("covenants", []):
        c = dict(c)
        c["id"] = _unique(_slug(c["name"]) if c["id"] == "other_covenant" else c["id"], used)
        c["is_our_bond"] = docs.get(c["document"], {}).get("type") == "indenture"
        c.setdefault("also_in", [])
        if c["kind"] == "permission":
            c.setdefault("permission_text", c["name"])
        covenants.append(c)

    def group(items):
        out = []
        for it in items:
            it = dict(it)
            it["id"] = _unique(_slug(it["name"]) if it["id"].startswith("other_") else it["id"], used)
            out.append(it)
        return out
    baskets, definitions, others = (group(answer.get("baskets", [])), group(answer.get("definitions", [])),
                                    group(answer.get("other_terms", [])))
    terms = {"company": answer.get("company") or "Unknown company",
             "units": "All dollar amounts are in $ thousands, to match the team model. Ratios are in x (times).",
             "extracted": True, "documents": docs, "our_bond": answer.get("our_bond"),
             "other_bonds": [x for x in answer.get("bonds") or [] if (x.get("coupon"), x.get("maturity_date")) !=
                             ((answer.get("our_bond") or {}).get("coupon"),
                              (answer.get("our_bond") or {}).get("maturity_date"))],
             "covenants": covenants,
             "baskets": baskets, "basket_usage": {}, "definitions": definitions, "other_terms": others,
             "not_found": answer.get("not_found", []),
             "handbook_terms": answer.get("handbook_terms", []), "handbook_missing": answer.get("handbook_missing", []),
             "handbook_read": answer.get("handbook_read", "handbook_terms" in answer)}
    if any(b["id"] == "general_debt" for b in baskets):
        terms["basket_usage"]["general_debt"] = {
            "used": 0, "source_note": "Assumed unused; filings rarely say which basket each instrument uses."}
    terms["tiered_notes"] = _notes(terms)

    cap = None
    debt = answer.get("debt")
    if debt and debt.get("instruments"):
        bond = answer.get("our_bond") or {}
        ids, instruments = set(), []
        for i in debt["instruments"]:
            maturity = _year_end(i.get("maturity_date"), i.get("maturity_year_only"))
            ours = bool(bond) and i.get("rate") is not None and abs((i.get("rate") or 0) - bond.get("coupon", -1)) \
                < 1e-4 and bool(maturity) and maturity[:4] == str(bond.get("maturity_date", ""))[:4]
            year_only = i.get("maturity_year_only", False)
            if ours and year_only and bond.get("maturity_date"):
                maturity, year_only = _year_end(bond["maturity_date"], False), False   # exact date from the indenture
            instruments.append({
                "id": _unique(_slug(i["name"]), ids), "name": i["name"], "principal": i["principal"],
                "commitment": i.get("commitment") or 0, "is_revolver": i.get("is_revolver", False),
                "maturity_date": maturity, "maturity_year_only": year_only,
                "rate_type": i.get("rate_type", "fixed"), "rate": i.get("rate"), "sofr_margin": i.get("sofr_margin"),
                "secured": i.get("secured"), "basket": "credit_facilities" if i.get("bank_facility") else None,
                "is_our_bond": ours, "source": i["source"],
                "schedule": ({"years": {str(r["year"])[:4]: r["amount"] for r in i["schedule"].get("years") or []
                                        if str(r.get("year", ""))[:4].isdigit() and r.get("amount") is not None},
                              "after": i["schedule"].get("after"), "source": i["schedule"].get("source")}
                             if i.get("schedule") else None)})
        bb = debt.get("buybacks") or {}
        buybacks = {"program_size": bb.get("program_size"), "cumulative_program": bb.get("cumulative_program"),
                    "nine_months": bb.get("year_to_date"), "dividend_per_share": bb.get("dividend_per_share"),
                    "source": bb.get("source")} if bb else {}
        cap = {"company": terms["company"], "as_of": _year_end(debt.get("as_of"), False) or "",
               "units": "$ thousands", "documents": docs, "source": instruments[0]["source"],
               "cash": debt.get("cash") or 0, "cash_source": debt.get("cash_source"),
               "instruments": instruments, "buybacks": buybacks, "extracted": True}
    return {"terms": terms, "capital_structure": cap}


def loadable(bundle: dict) -> list:
    """Problems that stop the engine using these terms (empty list = the Results tab can run on them)."""
    from .terms import TermsError, capital_structure_from_dict, terms_from_dict
    if not bundle["terms"].get("our_bond"):
        return ["No bond (indenture) was found, so the results cannot be calculated. Upload the indenture and "
                "run the extraction again."]
    problems = []          # only gaps nothing can run without; smaller ones are skipped and listed on Results
    try:
        terms_from_dict(bundle["terms"], "extracted terms", problems=[])
    except (TermsError, KeyError, TypeError, ValueError, AttributeError) as e:
        problems.append(f"Covenant terms: {e}")
    if bundle.get("capital_structure"):
        try:
            capital_structure_from_dict(bundle["capital_structure"], problems=[])
        except (TermsError, KeyError, TypeError, ValueError, AttributeError) as e:
            problems.append(f"Debt table: {e}")
    return problems


# =================================================================== quote checks

def check_quotes(bundle: dict, docs: list, saved: Optional[dict] = None) -> dict:
    """Check every quote against the PDFs. A quote found on another page gets its page corrected (the cited
    page is kept as page_cited); a quote found nowhere is marked unverified. Returns counts."""
    info = bundle["terms"]["documents"]
    matched = D.match_documents(info, docs, saved)
    counts = {D.FOUND: 0, "corrected": 0, D.NOT_FOUND: 0, D.NO_DOCUMENT: 0}
    for s in D.collect_sources(bundle):
        doc = matched.get(s.get("document"))
        result, pages = D.check_citation(s.get("quote", ""), s.get("page"), doc)
        if result == D.OTHER_PAGE:
            parts = D._parts(s.get("quote", ""))
            alone = [n for n in pages if D._on(doc.page(n).text, parts)]      # the whole quote on that one page
            s["page_cited"], s["page"], result = s.get("page"), (alone or pages)[0], "corrected"
        s["check"] = result
        counts[result] = counts.get(result, 0) + 1
    return counts


CHECK_TEXT = {D.FOUND: "✓ quote on p.{page}", "corrected": "⚠ cited p.{cited}; quote is on p.{page} (corrected)",
              D.NOT_FOUND: "✗ quote not found: unverified", D.NO_DOCUMENT: "– document not uploaded or read before"}


def check_text(src: dict) -> str:
    return CHECK_TEXT.get(src.get("check"), "").format(page=src.get("page"), cited=src.get("page_cited"))


# =================================================================== rows for the screen

def _ratio(v) -> str:
    return f"{v:.2f}x" if isinstance(v, (int, float)) else "n.a."


def _rate(v: float) -> str:
    """0.07125 -> '7.125%', 0.0494 -> '4.94%'."""
    return f"{v * 100:.3f}".rstrip("0").rstrip(".") + "%"


def covenant_value(c: dict) -> str:
    op = ("<" if c.get("strict") else "≤") if c["direction"] == "max" else (">" if c.get("strict") else "≥")
    text = f"{op} {_ratio(c['limit'])} {c['kind']}"
    if c.get("frequency"):
        text += f", {c['frequency']}"
    return text + ("" if c.get("active", True) else " (not active now)")


def basket_value(b: dict) -> str:
    text = (f"greater of {_money(b['greater_of_amount'])} and {b['ebitda_pct']:.0%} of EBITDA" if b.get("ebitda_pct")
            else _money(b["greater_of_amount"]))                  # one amount alone: no "greater of"
    return text + (f", plus {_money(b['add_on'])}" if b.get("add_on") else "")


def bond_value(b: dict) -> str:
    return (f"{_rate(b['coupon'])} coupon, {_money(b['principal'])}, matures {b['maturity_date']}, "
            f"{'secured' if b.get('secured') else 'unsecured'}")


def instrument_value(i: dict) -> str:
    amt = _money(i["principal"]) + (f" drawn of {_money(i['commitment'])}" if i.get("is_revolver") else "")
    rate = f", {_rate(i['rate'])}" if i.get("rate") is not None else ""
    return f"{amt}{rate}{', matures ' + i['maturity_date'] if i.get('maturity_date') else ''}" \
           f"{', secured' if i.get('secured') else ''}"


@dataclass
class Row:
    group: str
    term: str
    value: str
    source: dict

    @property
    def document(self) -> str:
        return self.source.get("document", "")


def rows(bundle: dict) -> list:
    t, cap = bundle["terms"], bundle.get("capital_structure")
    out = []
    if t.get("our_bond"):
        out.append(Row("Our bond", t["our_bond"]["name"], bond_value(t["our_bond"]), t["our_bond"]["source"]))
    for c in t["covenants"]:
        out.append(Row("Covenants", c["name"], covenant_value(c), c["source"]))
    for b in t["baskets"]:
        out.append(Row("Baskets", b["name"], basket_value(b), b["source"]))
    for o in t["other_terms"]:
        out.append(Row("Other terms", o["name"], (_money(o["amount"]) + ": " if o.get("amount") else "") + o["text"],
                       o["source"]))
    for d in t["definitions"]:
        out.append(Row("Definitions", d.get("name") or d["id"], d["text"], d["source"]))
    for h in t.get("handbook_terms", []):
        out.append(Row("Handbook checklist", HANDBOOK_IDS.get(h["id"], (h["id"],))[0], h["text"], h["source"]))
    if cap:
        for i in cap["instruments"]:
            out.append(Row("Debt (10-Q)", i["name"], instrument_value(i), i["source"]))
        if cap.get("cash_source"):
            out.append(Row("Debt (10-Q)", "Cash", _money(cap["cash"]) + f" at {cap['as_of']}", cap["cash_source"]))
        bb = cap.get("buybacks") or {}
        if bb.get("source"):
            out.append(Row("Debt (10-Q)", "Share buybacks",
                           f"program {_money(bb.get('program_size'))}, {_money(bb.get('cumulative_program'))} to date, "
                           f"{_money(bb.get('nine_months'))} this year", bb["source"]))
    return out


# =================================================================== comparison with saved terms

SAME, DIFFERENT, MISSING, EXTRA = "same", "different", "missing", "extra"
ALIASES = {"tla_springing_maturity": "springing_maturity", "bank_total_net_leverage_after_fall_away":
           "bank_total_net_leverage"}


@dataclass
class Comparison:
    group: str
    term: str
    ai: str
    saved: str
    result: str


def _doc_type(terms: dict, key: str) -> str:
    return (terms.get("documents") or {}).get(key, {}).get("type", key)


def _cov_sig(terms: dict, c: dict) -> tuple:
    bank = _doc_type(terms, c["document"]) in BANK_TYPES
    return c["kind"], c["family"], "bank" if bank else _doc_type(terms, c["document"])


def _close(a, b, tol=1e-6) -> bool:
    if a in (None, 0) and b in (None, 0):
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))


def _from_types(saved: dict, types: set) -> dict:
    """The saved terms that come from these document types only (for a run made from some documents)."""
    st_ = copy.deepcopy(saved["terms"])
    kind = lambda key: _doc_type(st_, key)
    ok = lambda item: kind((item.get("source") or {}).get("document", item.get("document"))) in types
    if st_.get("our_bond") and not ok(st_["our_bond"]):
        st_["our_bond"] = None
    st_["covenants"] = [c for c in st_["covenants"]
                        if any(kind(k) in types for k in [c["document"]] + c.get("also_in", []))]
    for g in ("baskets", "definitions", "other_terms"):
        st_[g] = [x for x in st_.get(g, []) if ok(x)]
    cap = saved.get("capital_structure")
    return {"terms": st_, "capital_structure": cap if cap and ({"10q", "10k"} & types) else None}


def compare(extracted: dict, saved: dict) -> list:
    """Each saved term: is it in the extraction with the same numbers? Plus anything extra the AI found.
    Only the saved terms from the documents the extraction read are compared."""
    types = {d.get("type") for d in extracted["terms"]["documents"].values()}
    saved = _from_types(saved, types)
    et, st_ = extracted["terms"], saved["terms"]
    out = []

    eb, sb = et.get("our_bond"), st_.get("our_bond")
    if sb:
        same = bool(eb) and _close(eb["coupon"], sb["coupon"]) and _close(eb["principal"], sb["principal"]) and \
            eb["maturity_date"] == sb["maturity_date"] and bool(eb.get("secured")) == bool(sb.get("secured"))
        out.append(Comparison("Our bond", sb["name"], bond_value(eb) if eb else "", bond_value(sb),
                              SAME if same else DIFFERENT if eb else MISSING))

    left = list(et["covenants"])
    for c in st_["covenants"]:
        sig = _cov_sig(st_, c)
        same_kind = [x for x in left if _cov_sig(et, x) == sig]
        match = next((x for x in same_kind if _close(x["limit"], c["limit"])), same_kind[0] if same_kind else None)
        if match:
            left.remove(match)
            same = _close(match["limit"], c["limit"]) and match["direction"] == c["direction"] and \
                bool(match.get("active", True)) == bool(c.get("active", True))
            out.append(Comparison("Covenants", c["name"], covenant_value(match), covenant_value(c),
                                  SAME if same else DIFFERENT))
        else:
            out.append(Comparison("Covenants", c["name"], "", covenant_value(c), MISSING))
    out += [Comparison("Covenants", x["name"], covenant_value(x), "", EXTRA) for x in left]

    def by_id(items):
        return {ALIASES.get(i["id"], i["id"]): i for i in items}
    for group, key, value, fields in (("Baskets", "baskets", basket_value, ("greater_of_amount", "ebitda_pct", "add_on")),
                                      ("Other terms", "other_terms", lambda o: _money(o.get("amount")) if o.get("amount")
                                       else "found", ("amount",)),
                                      ("Definitions", "definitions", lambda d: "found", ())):
        e, s = by_id(et.get(key, [])), by_id(st_.get(key, []))
        for i, item in s.items():
            name = item.get("name") or i.replace("_", " ")
            if i not in e:
                out.append(Comparison(group, name, "", value(item), MISSING))
                continue
            same = all(_close(e[i].get(f), item.get(f)) for f in fields if
                       not (group == "Other terms" and (e[i].get(f) is None or item.get(f) is None)))
            out.append(Comparison(group, name, value(e[i]), value(item), SAME if same else DIFFERENT))
        out += [Comparison(group, it.get("name") or i, value(it), "", EXTRA)
                for i, it in e.items() if i not in s and not i.startswith("other")]

    ec, sc = extracted.get("capital_structure"), saved.get("capital_structure")
    if sc:
        def totals(cap):
            ins = cap["instruments"]
            return {"Total debt": sum(i["principal"] for i in ins),
                    "Secured debt": sum(i["principal"] for i in ins if i.get("secured")),
                    "Cash": cap["cash"],
                    "Buybacks to date under the program": (cap.get("buybacks") or {}).get("cumulative_program")}
        s_tot = totals(sc)
        e_tot = totals(ec) if ec else {}
        for k, v in s_tot.items():
            if v is None:
                continue
            ev = e_tot.get(k)
            out.append(Comparison("Debt (10-Q)", k, _money(ev) if ev is not None else "", _money(v),
                                  MISSING if ev is None else SAME if _close(ev, v, 0.005) else DIFFERENT))
    return out


def score(comparisons: list) -> tuple:
    """(matching, out of): extra items do not count."""
    counted = [c for c in comparisons if c.result != EXTRA]
    return sum(c.result == SAME for c in counted), len(counted)


# =================================================================== saving runs

@dataclass
class Run:
    mode: str                     # FREE or BUTTON
    model: str
    created: str
    fingerprints: dict            # document key -> fingerprint
    answer: dict
    send: str = "sections"        # "sections" or "whole" (button only)
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    seconds: float = 0.0
    notes: list = field(default_factory=list)
    prompt_version: int = PROMPT_VERSION

    @property
    def label(self) -> str:
        how = f"Free ({self.reader})" if self.mode == FREE else f"Button ({self.model})"
        cost = f", ${self.cost:.2f}" if self.mode == BUTTON else ""
        return f"{how}, {self.created[:16].replace('T', ' ')}{cost}"

    @property
    def reader(self) -> str:
        """The AI that wrote the answer: readings saved before the choice was added were all Claude."""
        return reader_name(self.model)

    @property
    def run_id(self) -> str:
        return hashlib.sha256(json.dumps([self.mode, self.created, sorted(self.fingerprints.items())])
                              .encode()).hexdigest()[:16]


def fingerprints(keyed: dict) -> dict:
    return {k: d.fingerprint for k, d in keyed.items()}


def save_run(run: Run, folder: Path) -> Path:
    path = Path(folder) / f"{run.run_id}.json"
    cache_files.write(path, json.dumps(run.__dict__, indent=1))
    return path


def load_runs(folder: Path, keyed: Optional[dict] = None) -> list:
    """Saved runs, newest first; when keyed is given, only runs made from these documents (all of them or
    some of them, e.g. a 10-Q-only test run)."""
    folder, out = Path(folder), []
    if not folder.exists():
        return out
    have = set(fingerprints(keyed).values()) if keyed is not None else None
    for p in folder.glob("*.json"):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            run = Run(**raw)
        except (OSError, ValueError, TypeError):
            continue
        if have is None or (run.fingerprints and set(run.fingerprints.values()) <= have):
            out.append(run)
    return sorted(out, key=lambda r: r.created, reverse=True)


def rekey(run: Run, keyed: dict) -> dict:
    """The run's answer with document keys renamed to the current keys (matched by fingerprint)."""
    by_fp = {fp: k for k, fp in fingerprints(keyed).items()}
    rename = {k: by_fp.get(fp, k) for k, fp in run.fingerprints.items()}
    if all(a == b for a, b in rename.items()):
        return run.answer
    text = json.dumps(run.answer)
    for old, new in rename.items():
        text = text.replace(f'"document": "{old}"', f'"document": "{new}"')
    return json.loads(text)


def run_documents(run: Run, keyed: dict) -> dict:
    """The current documents this run was made from."""
    fps = set(run.fingerprints.values())
    return {k: d for k, d in keyed.items() if d.fingerprint in fps}


def result_from(answer: dict, keyed: dict, docs: list) -> dict:
    """Everything the screen shows for one answer: the bundle (with quote checks) and its problems.
    The answer is merged first, so a bank test listed once per credit agreement becomes one test."""
    bundle = to_bundle(merge([answer]), keyed)
    counts = check_quotes(bundle, docs)
    return {"bundle": bundle, "counts": counts, "problems": loadable(bundle)}


# The AI chats a document can be read with (free route). Claude is preferred; the app checks every reply the same
# way whichever AI wrote it.
AI_CHOICES = ("Claude", "ChatGPT", "Gemini", "Microsoft Copilot", "Other")


def reader_name(model: str) -> str:
    return "Claude" if model in ("", "claude.ai") or (model or "").startswith("claude-") else model


def free_run(answer: dict, keyed: dict, reader: str = "Claude") -> Run:
    return Run(FREE, reader, dt.datetime.now().isoformat(timespec="seconds"), fingerprints(keyed), answer)


# =================================================================== one document at a time, grouped by company
# Each document is read on its own with the same instructions (one small claude.ai file). Each answer is saved under that document's fingerprint, so a document is
# only ever read once. The answers are then grouped by the company name Claude read from each document.

COMPANY_SUFFIXES = {"inc", "incorporated", "corp", "corporation", "co", "company", "llc", "lp", "ltd", "limited",
                    "plc", "the", "holdings", "holding", "group", "sa", "nv", "ag"}


def company_key(name: str) -> str:
    """'XPO, Inc.' and 'XPO Inc' -> 'xpo'. Used to put documents of the same company together."""
    words = re.findall(r"[a-z0-9&]+", (name or "").lower())
    return " ".join(w for w in words if w not in COMPANY_SUFFIXES) or (name or "").strip().lower()


def same_company(a: str, b: str) -> bool:
    """Same company when the names match after dropping Inc./Corp./..., or one name starts with the other
    ('XPO' and 'XPO Logistics')."""
    wa, wb = company_key(a).split(), company_key(b).split()
    if not wa or not wb:
        return False
    n = min(len(wa), len(wb))
    return wa[:n] == wb[:n]


# Each document is read on its own, so its "not found" list also names terms that belong in another kind of
# document ("no indenture is included", "no bank maintenance tests in this indenture"). When that other document
# has been read, those are not gaps.
_ELSEWHERE = {
    "indenture": re.compile(r"no indenture|not an indenture|our_bond is null|no bond\b|indenture[- ]style|"
                            r"indenture (covenants|baskets|ratio)", re.I),
    "bank": re.compile(r"no credit agreement|indenture only|bank maintenance|bank (leverage|covenant)|"
                       r"credit agreement (feature|terms)|\(bank agreement feature\)|no bank", re.I),
    "10q": re.compile(r"debt table|cash balance|buybacks? (information|are|is)|not a 10-?[QK]|"
                      r"not (applicable|available)[^.]*10-?[QK]", re.I),
}


def real_gaps(not_found: list, doc_types: set) -> tuple:
    """(the AI's "not found" notes that are real gaps, how many were left out because another document that was
    read covers them)."""
    covered = set()
    if "indenture" in doc_types:
        covered.add("indenture")
    if doc_types & set(BANK_TYPES):
        covered.add("bank")
    if doc_types & {"10q", "10k"}:
        covered.add("10q")
    keep = [n for n in not_found if not any(_ELSEWHERE[k].search(str(n)) for k in covered)]
    return keep, len(not_found) - len(keep)


def document_file(doc) -> str:
    """The claude.ai file for ONE document: the instructions, then that document's relevant pages."""
    return build_file({doc.doc_type: doc})[0]


def document_tokens(doc) -> int:
    return sum(tokens(doc.page(n).text) for n in relevant_pages(doc)) + tokens(instructions(FREE))


def saved_document_run(folder: Path, doc) -> Optional[Run]:
    """The newest saved answer made from this document alone (free or button)."""
    runs = [r for r in load_runs(folder) if list(r.fingerprints.values()) == [doc.fingerprint]]
    return runs[0] if runs else None


def free_document_run(answer: dict, doc, reader: str = "Claude") -> Run:
    return free_run(answer, {doc.doc_type: doc}, reader)


@dataclass
class Company:
    name: str
    docs: list = field(default_factory=list)       # Documents read for this company
    runs: list = field(default_factory=list)       # the saved Run for each, same order

    @property
    def key(self) -> str:
        return company_key(self.name)


def group_companies(docs: list, folder: Path, again=frozenset()) -> tuple:
    """(companies read so far, documents not read yet). Only indentures, credit agreements, 10-Qs and
    10-Ks are read; other files are ignored here. Documents whose fingerprint is in again are to be read
    again (their saved answer is kept until the new one is saved)."""
    companies, unread = [], []
    for d in docs:
        if d.doc_type not in USED_TYPES:
            continue
        run = saved_document_run(folder, d)
        if run is None or d.fingerprint in again:
            unread.append(d)            # to read (again): a saved reading is still used until the new one is saved
        if run is None:
            continue
        name = (run.answer.get("company") or "").strip() or "Unnamed company"
        home = next((c for c in companies if same_company(c.name, name)), None)
        if home is None:
            home = Company(name)
            companies.append(home)
        elif len(name) < len(home.name) and company_key(name):
            home.name = name                        # keep the shortest full name ("XPO, Inc.")
        home.docs.append(d)
        home.runs.append(run)
    return companies, unread


def company_result(company: Company, docs: list) -> dict:
    """The bundle for one company (all its documents' answers combined), with quote checks and problems."""
    keyed = document_keys(company.docs)
    answers = [rekey(r, keyed) for r in company.runs]
    result = result_from(merge(answers), keyed, docs)
    result["keyed"] = keyed
    result["cost"] = sum(r.cost for r in company.runs)
    result["modes"] = sorted({r.mode for r in company.runs})
    result["prompt_versions"] = {d.doc_type: r.prompt_version for d, r in zip(company.docs, company.runs)}
    return result

