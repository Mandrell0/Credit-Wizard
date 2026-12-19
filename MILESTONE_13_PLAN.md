# Milestone 13: the Credit Story tab

Waiting for your approval. Nothing is built yet.

## What you asked for

The credit story gets its own tab in the bond function, **before** "Slides and downloads". It's more detailed than
today's story and easier to read. It has:

- An **investment story** for the bond.
- **BUY / HOLD / SELL**, each with **several stories** (separate lines of argument). Each story has its own bullets,
  and each decision has its **drawbacks**.
- **Recent events** and **anything that could change the credit**.
- The **biggest risks**.

Bullets cover ratios, end markets, customer concentration, revenue, diversification, industry growth, competitive
advantage, advancements (technology, productivity), acquisitions, management incentives and more, but only where
they're part of that story's argument. Use the XPO deck as the reference: the Yellow terminals are a BUY story, and
buybacks and a freight recession are the big risks.

## What the tab looks like (top to bottom)

1. **The investment story** (a short box at the top)
   - What drives this credit: one sentence (e.g. "Deleveraging after the Yellow terminal purchase, with S&P one
     notch from investment grade").
   - The story in 3 to 5 bullets: where the company was, what changed, where leverage is heading, and why the
     bond's price does or doesn't reflect that.
   - Three numbers that matter most, as large figures (e.g. net leverage 2.0x, FCCR 4.6x, liquidity $0.9bn),
     taken from Credit Wizard's own results.

2. **BUY / HOLD / SELL**: three sub-tabs, with the team's call first if they've picked one. Each holds:
   - **2 to 4 stories.** Each one is a card with a headline that makes a point and a one-line summary, e.g. for
     BUY: "Yellow's terminals bought capacity cheaply before freight recovered"; "Mispriced against investment-grade
     peers"; "Deleveraging toward investment grade". Under it are 4 to 6 bullets, each starting with a small coloured
     topic tag (Ratios, End markets, Concentration, Revenue, Diversification, Industry growth, Competitive
     advantage, Advancements, Acquisitions, Management incentives, Liquidity, Covenants, Recovery, Ratings,
     Valuation, Recent event). Every bullet has a number or a named fact, and you can hover to see its source page
     and quote.
   - **Drawbacks of this call**: 3 to 5 bullets on what goes wrong if you take this side. For BUY that would be,
     for example, "buybacks uncapped below 3.5x" and "a freight recession takes leverage to 2.6x".
   - **What would make us change it**: 2 or 3 triggers, like the deck's stop-loss and take-profit lines.

3. **Biggest risks**: a table of 4 to 6 rows with these columns:
   - risk (e.g. debt-funded buybacks, freight recession, sale of Europe with proceeds to shareholders, new LTL
     capacity);
   - what it does to the credit, with a number (leverage peak, EBITDA fall);
   - how likely it is (Low / Medium / High, with the reason);
   - what offsets it (mitigants).

4. **Recent events**: a short timeline from the 10-Qs, 8-Ks, calls and presentations (deals, ratings changes,
   refinancings, buyback authorisations, management changes), each with what it means for bondholders.

5. **What's not checked**: bullets whose figures didn't match their quote, listed so the team can check them.

An **Edit** switch turns any part into text boxes, so the team can change wording. What you edit is what goes on
the slides.

## How it's written

The same free route as the slides: **your own AI chat** writes it from a file the app makes. The app has no
narrative AI of its own, and you chose this route before.

1. Click "Make the credit story file". It holds:
   - the instructions;
   - Credit Wizard's results (leverage, coverage, FCCR, covenant headroom, liquidity, maturities, recovery, fair
     price, the Downside case);
   - the most useful pages of the documents you uploaded (10-K, 10-Qs, 8-Ks, call, presentation, indenture).
2. Send it to your AI and paste its reply back. One part, or two if the documents are long.
3. The app checks every bullet the way it checks the slides: the quote must be on the page it names, the number
   must be in the quote or in Credit Wizard's results, and any worked-out number (a growth rate, a ratio) must have
   its sum shown and redone. Bullets that fail are kept but marked "check this".
4. The instructions tell the AI:
   - Argue each side as its best advocate would, in equal depth.
   - Use more than one story per side.
   - Include drawbacks.
   - Name the risks honestly (debt-funded buybacks, cyclical volume).
   - Use topic tags only where the point is part of the argument.
   - Use recent events from the newest documents first.
   - Take its time.

   The example of depth and format is made up and not about any real company, so no XPO facts leak into
   another company's story.

## What changes in the Slides tab

- The story box moves out of the Slides tab.
- The deck's writing file takes the story from the new tab, so the executive summary, thesis, risks and key event
  slides follow it and use the same numbers. Part 1 of the deck no longer asks the AI for a storyline.
- The speaker notes get the story as today: with the team's call, only that side; otherwise all three.
- If there's no story yet, the Slides tab says "Write the credit story first (the Credit Story tab)" but still
  works without it.
- Deck replies written before this change, which still carry a storyline, keep working and fill the new tab.
- Saved companies keep the story reply, like the deck replies today.

## Steps

a. **Engine:** `engine/credit_story.py`. It makes the file, reads and checks the reply, and holds the story's
   structure (investment story, stories per call with tagged bullets, drawbacks, triggers, risks, events).
b. **The tab:** "Credit story" between "Defaults" and "Slides and downloads", laid out as above, with the Edit
   switch.
c. **The Slides tab:** it uses the story, and the old box goes.
d. **Testing:** I write an XPO reply by hand as the AI would, from the sample documents. It should come out with:
   - Yellow as a BUY story;
   - buybacks and the freight recession as risks;
   - the sale of Europe as a recent event.

   That reply becomes the test sample, and I check it against the XPO deck for depth. Tests run offline, and the
   full suite runs at the end.

## Questions for you

1. **How it's written:** your own AI chat, as for the slides (recommended, free). Or do you want the Anthropic API
   (paid per use, no copy and paste)?
2. **The team's call:** should the tab have a "Our call: BUY / HOLD / SELL" picker at the top (then used by the
   slides), or keep the call where it is in the Slides tab?
