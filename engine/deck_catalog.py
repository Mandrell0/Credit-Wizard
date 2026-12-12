"""What each slide of the two formats is for, and who fills it (Milestone 11).

fill:
  title       the title slide: company, bond, recommendation, deal team, date
  ai          written by the AI for the company (from its documents and the app's numbers), each fact with a source
  app         the app's numbers (model, Credit Wizard results, Revenue and Cost builds, bond terms), words by the AI
  user        left for the team: the slide's boxes and tables, empty, in the same style
  screenshot  a box the size of the original picture, to paste a screenshot (model output pages, Bloomberg)
  divider     the Appendix divider
cw: the Credit Wizard results this slide holds (the export's sections), or "" for none.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SlideSpec:
    no: int                  # the slide's number in the format file
    key: str                 # what it is, the same key in both formats where the topic is the same
    title: str               # its title in the original deck
    fill: str
    cw: str = ""
    note: str = ""


TITLE, AI, APP, USER, SHOT, DIVIDER = "title", "ai", "app", "user", "screenshot", "divider"

FORMAT1 = [
    SlideSpec(1, "title", "XPO, Inc. 7.125% Senior Notes due 2031", TITLE),
    SlideSpec(2, "exec_summary", "Executive Summary", APP, "terms",
              "Key terms table from the bond terms; the recommendation box and why the bond trades where it does."),
    SlideSpec(3, "thesis", "Investment Thesis", AI, note="Four numbered reasons, each with its proof points."),
    SlideSpec(4, "business", "XPO: A Top-Four U.S. LTL Carrier with a European Unit", APP, "history",
              "What the company does, revenue and EBITDA by year (10-Ks), customers, revenue by segment."),
    SlideSpec(5, "margin_drivers", "Pricing and Productivity Lift Margins", AI,
              note="What drives the margin: an EBITDA bridge and the reasons."),
    SlideSpec(6, "risks", "Risks and Mitigants", AI, "downside",
              note="Risks, mitigants, and the stress test from the model's downside case."),
    SlideSpec(7, "industry_structure", "Industry: A Consolidated Market with Barriers to Entry", AI,
              note="Industry structure and the company's place in it."),
    SlideSpec(8, "industry_cycle", "Industry: Cyclical Volume, Sticky Pricing", AI,
              note="How the industry moves with the economy; two charts of market data to fill."),
    SlideSpec(9, "market_factors", "Truckload tightening helps LTL; new capacity is the risk", AI,
              note="Tailwinds and risks now, and the effect on the company."),
    SlideSpec(10, "key_event", "Yellow Bankruptcy and Acquisition", AI,
              note="The company's key event (an acquisition, merger, spin-off, or what may happen next)."),
    SlideSpec(11, "key_event_financing", "Financing the Yellow Acquisition", AI,
              note="How the key event was paid for and what it did to leverage and ratings."),
    SlideSpec(12, "capital_structure", "Capital Structure", APP, "capital structure"),
    SlideSpec(13, "management", "Key Management", AI, note="Leaders, their background, ownership. Photos to paste."),
    SlideSpec(14, "management_execution", "Management Execution and Financial Policy", APP, "guidance",
              "Capital allocation, creditors, and guidance against what was delivered."),
    SlideSpec(15, "covenants", "Key Covenants", APP, "covenants"),
    SlideSpec(16, "ebitda", "Adjusted EBITDA", APP, "ebitda"),
    SlideSpec(17, "segments", "Segment Analysis", APP, "revenue build",
              "The Revenue build by segment (table) and what drives each segment."),
    SlideSpec(18, "output_base", "Output Base", SHOT, "model base",
              "The model's output page to paste; the commentary and ratio tiles from the model."),
    SlideSpec(19, "downside", "What is a Downside?", APP, "downside",
              "The downside case's assumptions and base vs downside EBITDA."),
    SlideSpec(20, "output_downside", "Output Downside", SHOT, "model downside",
              "The model's downside output page to paste; the commentary and tiles from the model."),
    SlideSpec(21, "mispricing", "The Bond is currently pricing the Deleveraging", USER,
              note="Mispricing and fair spread: for the team."),
    SlideSpec(22, "peers", "Operating and Credit KPIs vs. LTL Peers", USER, note="Peer comparison: for the team."),
    SlideSpec(23, "relative_value", "Relative Value: Moving Towards Investment Grade", USER,
              note="Relative value screenshot and commentary: the whole slide is for the team."),
    SlideSpec(24, "liquidity", "Liquidity Covers the 2028 Maturity", APP, "liquidity",
              "Maturities, liquidity and refinancing; the Bloomberg DDIS picture to paste."),
    SlideSpec(25, "expected_loss", "Expected Loss + Altman Z", APP, "expected loss",
              "Expected loss (PD from Bloomberg DRSK to fill) and the Altman Z-score."),
    SlideSpec(26, "scorecard", "Scorecard", USER, note="Moody's scorecard: factors and weights laid out, scores empty."),
    SlideSpec(27, "appendix", "Appendix", DIVIDER),
    SlideSpec(28, "appendix_bs", "Appendix A | Balance Sheet", SHOT, note="The model's balance sheet to paste."),
    SlideSpec(29, "appendix_is", "Appendix B | Income Statement", SHOT, note="The model's income statement to paste."),
    SlideSpec(30, "appendix_segment_build", "Appendix C | LTL Segment Build", APP, "revenue build",
              "One slide per segment: the Revenue build table."),
    SlideSpec(31, "appendix_segment_build_2", "Appendix D | European Segment Build", APP, "revenue build",
              "Second segment (the same style as Appendix C)."),
    SlideSpec(32, "appendix_cost_build", "Appendix E | Cost Segment Build", APP, "cost build",
              "The Cost build table."),
    SlideSpec(33, "appendix_yas", "Appendix F | Spread + Call Schedule (YAS)", SHOT,
              note="Bloomberg YAS to paste; its commentary for the team."),
    SlideSpec(34, "appendix_snapshot", "Appendix G | Financial Snapshot and Use of Cash", APP, "history",
              "Leverage, coverage and cash flow by year, and where the cash goes."),
    SlideSpec(35, "appendix_chart_1", "Appendix H | Damage Claim Trends", SHOT,
              note="A chart from the company's own presentation that backs the thesis (the AI suggests which)."),
    SlideSpec(36, "appendix_chart_2", "Appendix I | Less Outsourcing from Third-Party Carriers", SHOT,
              note="As Appendix H."),
    SlideSpec(37, "appendix_chart_3", "Appendix J | Price per Hundredweight is Improving", SHOT, note="As Appendix H."),
]

FORMAT2 = [
    SlideSpec(1, "title", "SM Energy 6.75% Senior Notes due 2029", TITLE),
    SlideSpec(2, "exec_summary", "Executive Summary", APP, "terms",
              "Recommendation, four numbered reasons, and the Summary of Key Terms from the bond terms."),
    SlideSpec(3, "business", "Business Overview", AI, "history",
              "About, segments, the key event; Market Data and Value Snapshots (market numbers to fill)."),
    SlideSpec(4, "history", "Business History", AI, note="Timeline of the company's milestones."),
    SlideSpec(5, "operations", "Operations Overview", APP, "revenue build",
              "Segment overview (volume, price, revenue, share) from the Revenue build; operations."),
    SlideSpec(6, "footprint", "Combined Operating Footprint", AI, note="Where the company operates; the map to paste."),
    SlideSpec(7, "risks", "Key Credit Risks", AI, "downside", "Four risks, each with its mitigant."),
    SlideSpec(8, "covenants", "Key Covenants", APP, "covenants", "Four covenant boxes from the covenant results."),
    SlideSpec(9, "key_event", "Cost Synergy Overview", AI,
              note="The company's key event (an acquisition, merger, spin-off, or what may happen next)."),
    SlideSpec(10, "market", "Global Market Overview", AI, note="The markets that drive revenue; two charts to fill."),
    SlideSpec(11, "macro", "Macro Environment", AI, note="Macro causes and their effect on the company."),
    SlideSpec(12, "industry", "Industry Overview", AI, note="Industry commentary and the company's position."),
    SlideSpec(13, "share_price", "Share Price Performance Since 2019", USER,
              note="Share price chart and table: market data for the team."),
    SlideSpec(14, "management", "Management Team", AI, note="Leaders and their background. Photos to paste."),
    SlideSpec(15, "management_quality", "Management Quality", AI, "guidance",
              note="Capital allocation, M&A, pay, ownership, debt paydown, each with evidence."),
    SlideSpec(16, "guidance", "Production Guidance vs. Actual", APP, "guidance",
              "Guidance against what was delivered (the guidance documents and 10-Ks)."),
    SlideSpec(17, "scorecard", "Score Card", USER,
              note="Moody's scorecard and the mispricing: factors and weights laid out, ratings empty."),
    SlideSpec(18, "ebitda", "Adjusted EBITDA", APP, "ebitda"),
    SlideSpec(19, "capital_structure", "Pro Forma Capitalization Table", APP, "capital structure"),
    SlideSpec(20, "price_outlook", "Historical & Future Pricing Outlook", APP, "revenue build",
              "The price of each segment's volume, history and projection (the Revenue build)."),
    SlideSpec(21, "segment_revenue", "Segmented Revenue Outlook (Oil)", APP, "revenue build",
              "One slide per segment: volume, price and revenue by year from the Revenue build."),
    SlideSpec(22, "segment_revenue_2", "Segmented Revenue Outlook (Natural Gas)", APP, "revenue build",
              "Second segment (the same style)."),
    SlideSpec(23, "segment_revenue_3", "Segmented Revenue Outlook (NGL)", APP, "revenue build",
              "Third segment (the same style)."),
    SlideSpec(24, "hedging", "Commodity Hedging Summary", AI,
              note="The company's main exposure and how it is managed (re-aimed when it has no commodities)."),
    SlideSpec(25, "hedging_adjustment", "2026-2027P Oil Hedging Adjustment", SHOT,
              note="A model page to paste, with the takeaways."),
    SlideSpec(26, "output_base", "Financial Model – Base Case", SHOT, "model base",
              "The model's base case page to paste; the commentary from the model."),
    SlideSpec(27, "output_downside", "Financial Model – Weak Case", SHOT, "model downside",
              "The model's weak case page to paste; the commentary from the model."),
    SlideSpec(28, "ratios", "Ratio Analysis: Pre-Merger to Post", APP, "history",
              "Leverage, coverage and debt to equity by year."),
    SlideSpec(29, "peers", "Comparable Company Analysis", USER, note="Peer comparison: for the team."),
    SlideSpec(30, "expected_loss", "Expected Loss & Yield", APP, "expected loss",
              "Expected loss (PD from Bloomberg DRSK to fill) and yield."),
    SlideSpec(31, "liquidity", "Debt Maturity Schedule", APP, "liquidity", "Maturities by year and takeaways."),
    SlideSpec(32, "relative_value", "Relative Value", USER,
              note="Relative value screenshot and commentary: the whole slide is for the team."),
    SlideSpec(33, "appendix_yas", "YAS", SHOT, note="Bloomberg YAS to paste; its commentary for the team."),
    SlideSpec(34, "appendix", "Appendix", DIVIDER),
    SlideSpec(35, "appendix_bs", "Appendix: Balance Sheet", SHOT, note="The model's balance sheet to paste."),
    SlideSpec(36, "appendix_is", "Appendix: Income Statement", SHOT, note="The model's income statement to paste."),
]

CATALOG = {"1": FORMAT1, "2": FORMAT2}


def spec(fmt: str, key: str) -> SlideSpec:
    return next(s for s in CATALOG[fmt] if s.key == key)
