# Covenant Analysis Tool for CREDIT

## What this project is
A Streamlit web app that automates covenant analysis for CREDIT, Virginia Tech's student-managed fund investing in high yield 144A corporate bonds. Full details are in `proposal.pdf`. Read it before starting any work.

## Files in this folder
- `proposal.pdf`: the full project proposal and goals
- `prototype.xlsx`: the Excel prototype. THIS IS THE SOURCE OF TRUTH for every calculation. The Python code must replicate it exactly.
- `xpo_2031_indenture.pdf`: test document, XPO 7.125% Senior Notes due 2031 indenture
- `xpo_10q_q3_2026.pdf`: test document, XPO 10-Q for Q3 2026
- `team_model.xlsx`: example CREDIT team projection model (if present)

## Tech stack
- Python + Streamlit
- pdfplumber for reading PDFs (always keep page numbers)
- Claude API for extracting covenant terms (JSON output with page citations)
- Pandas for loading Excel and running calculations
- API keys live in a `.env` file. Never hardcode keys. Add `.env` to `.gitignore`.

## Rules for working on this project
1. Build ONE milestone at a time. Do not start the next milestone until the current one works and I confirm it.
2. The Excel prototype is the answer key. Every calculation must match it exactly. Write tests that compare Python output to the prototype's test data.
3. Keep code simple and readable. I am not a programmer, so explain what you built in plain English after each step.
4. Before writing code for a new milestone, explain your plan and wait for my approval.
5. If something is unclear or contradicts the proposal, ask me. Do not guess.
6. Every covenant term extracted by AI must include the page number and the quoted source language.

## Milestones (in order)
1. Calculation engine: replicate the prototype in Python, with tests. No AI, no UI.
2. Results screen: Streamlit page showing color-coded results from manually entered covenant terms.
3. PDF reading: upload screen, pdfplumber text extraction with page numbers.
4. AI extraction: Claude API pulls covenant terms as JSON with page citations.
5. Review screen: editable table of extracted terms with citations and document dates.
6. Advanced: downside case (fixed standard EBITDA decline), maintenance covenant testing, recovery, expected loss vs spread, qualitative protections, export.

## Important design notes
- Test covenants on BOTH the issuer's Covenant EBITDA and CREDIT's own EBITDA to show add-back inflation.
- High yield bond covenants are incurrence-based. Bank credit agreements (revolver, term loan A) may carry quarterly maintenance covenants. The tool must handle both types.
- Do not assume a springing covenant exists. Some issuers (like XPO) have maintenance covenants instead.
- Flag simplified outputs (recovery, debt capacity) as estimates in the UI.
