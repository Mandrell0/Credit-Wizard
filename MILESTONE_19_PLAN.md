# Milestone 19 plan: fewer paste rounds, position monitoring, call check, bond prices, tidier code

Asked for: point 2 (fewer AI copy-and-paste rounds), point 3 (a position-management feature that watches the
bond after we buy it), point 4 (check the deck agrees with the call), point 5 (bond prices without Bloomberg),
point 6 (break up `app.py`). Testing with more companies is left for later, as asked.

## Order (and why)
1. **Part F, splitting `app.py`, first**, before Duet starts Milestone 18. Milestone 18 also edits `app.py`; if the
   split comes after, every Milestone 18 change has to be moved by hand. Done first, Duet starts from the new
   layout and the handoff file is updated to name the new files. (This holds the Duet branch back about a day.)
2. Then parts A–E, in that order. They add new code mostly in new files, so they clash little with Milestone 18.

---

## Part F. Split `app.py` (point 6)
`app.py` is 8,700 lines. It becomes a short start file plus one file per part of the app, in a new `ui/` folder:

| New file | What moves there |
|---|---|
| `ui/common.py` | the table helpers (`R`, `C`, `table`, `note`, `bullets`, `section`, `tip`, `md`, `esc`), `EXPORT`, `comment`, colours |
| `ui/documents.py` | uploads, PDF reading, the free-route paste boxes |
| `ui/model_function.py` | "Analyze and improve the model" (with the analysts' forecasts) |
| `ui/results.py` | covenant results, headroom, debt capacity, liquidity, recovery |
| `ui/builds.py` | revenue and cost builds, guidance |
| `ui/competitors.py` | the competitor table and KPIs |
| `ui/defaults.py` | the Defaults tab |
| `ui/slides.py` | the Slides tab, standard approach, deck writing |
| `ui/story.py` | the Credit story tab |
| `ui/positions.py` | new: part B |

- **Nothing you see changes.** Same screens, same buttons, same keys, so saved work still loads.
- Each moved function is moved, not rewritten. A check run before and after compares every screen's text in
  the test suite: it must be identical.
- Tests: the full suite must pass unchanged. Then the slow app tests are split so one tab can be tested alone
  (e.g. only the Slides tests in about 2 minutes instead of the whole 18).

## Part A. One paste round per company (point 2)
Today a full pitch can need up to 10 separate trips to your AI chat: 10-K segments, documents, look-back, guidance,
competitor KPIs, summaries, slide wishes, deck writing (several parts) and the story.

- **New "One AI file" box at the top of the documents step.** One button makes one file that asks for everything
  the app still needs at that point (the 10-K segment answers, guidance, documents not yet read, competitor KPIs
  not found automatically), each in its own labelled block with the same rules as today (page and quote for every
  fact).
- **One paste box takes the whole reply.** The app splits it by block and fills each existing box, then shows a
  checklist: ✅ filled, ⚠️ missing or unreadable (with the per-box route still there for just that piece).
- **Slides and story: one file for both.** The deck writing parts and the credit story are asked together in one
  file, and one reply fills both.
- **Big files:** if the combined file is too long for one chat, the app splits it into as few parts as possible
  (it says how many, e.g. "2 parts"), never one per box.
- The old per-box routes stay, for redoing one piece.
- Nothing calls the Anthropic API: still your own AI chat (free route).
- Tests: the combined file holds every pending block; a pasted combined reply fills each box; a reply with one
  block missing fills the rest and flags that one.

## Part B. Position monitoring (point 3)
A new function next to the bond and model functions: **"Monitor a position"**.

- **Save a position** from the bond function ("Save as a holding"): company, CUSIP, bond, the call, fair value,
  YTW and price at purchase, and the numbers at the pitch: covenant headroom, FCCR, leverage, debt room, liquidity,
  recovery, secured debt, rating. Saved to `data/positions/` and downloadable as a file, so the team can pass it
  around and load it on Streamlit Cloud.
- **Check for changes** (one button per holding, or "check all"):
  - new 10-Q, 10-K and 8-K filings on SEC EDGAR since the last check (with links), and 8-K items that matter for
    bondholders flagged by their item number: new debt (2.03), asset sales (2.01), ratings or defaults (2.04),
    leadership changes (5.02);
  - the latest quarter's numbers from SEC (already pulled for the model), rerun through the same calculations:
    headroom, FCCR, leverage, debt room, liquidity, recovery;
  - the bond's latest price and yield (part D), against purchase.
- **What changed table:** pitch vs now for each figure, coloured, with a plain reading ("Leverage rose from 2.1x to
  2.6x: worse for us").
- **Alerts** (red at the top):
  - covenant headroom under 25%;
  - FCCR down more than 0.5x, or under 2.0x;
  - leverage up more than 0.5x;
  - new secured debt (the priming risk), from the balance sheet or an 8-K 2.03;
  - liquidity below the next 2 years of maturities;
  - price down more than 5 points since purchase;
  - a rating cut.
- **Thesis check:** the original call and its top 3 reasons, each marked "still holds" / "weaker" / "broken" from
  the figures above, and a suggested action: keep, review, or consider selling. Suggestion only; the team decides.
- It reads the same free sources as the rest of the app; no AI is needed for the check itself.
- Tests: saving and loading a holding; a later quarter with more debt raises the right alerts; an 8-K 2.03 is
  flagged; nothing changed shows "no change".

## Part C. Does the deck agree with the call? (point 4)
- After the deck is built, the app counts the takeaways it wrote: each bullet is already marked good or bad for
  bondholders (Milestone 16), plus Risk / Mitigant from Milestone 18 when that is merged.
- **A score:** e.g. "18 bullets for, 7 against: fits a BUY".
- **Warnings**, shown above the download button and in the findings file:
  - BUY with most bullets against, or SELL with most bullets for: "Your deck argues the other way";
  - the slides pulling hardest the other way, listed by name;
  - the fair value and YTW that contradict the call (e.g. BUY but the bond yields less than fair value);
  - HOLD: shown as balanced or leaning, with no warning.
- It never changes your call or the slides: it only warns.
- Tests: a BUY with mostly risk bullets warns and names the slides; a matching deck doesn't.

## Part D. Bond prices without Bloomberg (point 5)
What exists for free (checked today):
- FINRA's **public Query API** gives free "Public" credentials, and its catalog lists some corporate bond (TRACE)
  datasets as free. But live trade-by-trade prices with CUSIPs appear to need a paid licence, and the free academic
  file is 36 months late. Which current dataset the free key can read must be checked with a real key.
- FINRA's public bond pages show recent trades by CUSIP, but there is no free API for them, and reading the web
  page automatically may break their terms, so the app will not scrape it.

Plan:
1. **Step 1, check:** you make a free FINRA developer account and put the key in `.env` / Streamlit secrets
   (`FINRA_CLIENT_ID`, `FINRA_CLIENT_SECRET`). I can't create the account for you. I then test what a CUSIP lookup
   returns.
2. **If the free key gives recent trades:** the app fills price, YTW and spread from the latest TRACE trades (last
   trade, and the size-weighted price of the last 5 days), works out yield from price itself (the app already has
   the coupon, maturity and call schedule), and shows the trade date so stale prices are obvious. Bloomberg
   numbers you type in always win.
3. **If it doesn't:** a **price file upload** (a CSV from Bloomberg, TRACE through WRDS, which VT already uses, or a
   broker sheet: CUSIP, date, price), plus **yield from price**: type only the price and the app works out YTW
   and spread itself. That still removes most of the Bloomberg typing.
4. Either way, part B uses the same price source.
- Tests: yield from price matches a known bond; a saved FINRA reply fills the boxes; typed values win.

## Part E. Smaller items
- The Milestone 18 handoff file is updated to point at the new `ui/` files after part F.
- Memory notes updated.

## Done means
- All five parts are built, with tests passing and the full suite passing.
- Committed and pushed to the `milestone-18` branch (never master).
- Plain-English summary for you.

## Decisions (the user approved this plan by handing it to Duet)
1. **Order:** Milestone 19 part F (split `app.py`) first, then Milestone 18, then Milestone 19 parts A–E.
2. **Part D:** no FINRA account exists yet. Build the "if it doesn't" route (price file upload and yield from
   price) now. Write the FINRA lookup so it switches on only when `FINRA_CLIENT_ID` and `FINRA_CLIENT_SECRET` are set,
   and tell the user how to make the free account. Never create an account for them.
3. **Push:** to the `milestone-18` branch only, never to master. The user merges it.
