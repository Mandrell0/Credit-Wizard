"""Sample pitch decks for the deck-to-report tests: made here with python-pptx and reportlab, for a made-up company
("Acme Freight"), so no real company's wording can leak into the code."""

import io

from pptx import Presentation
from pptx.util import Inches, Pt

SLIDES = [
    ("Acme Freight, Inc. 6.875% Senior Notes due 2030", [
        "Credit Pitch: Recommendation: BUY",
        "Analysts: Jane Doe, Raj Patel",
        "Industry: Trucking and logistics",
        "Scorecard rating: Ba3",
    ], None, ""),
    ("Executive Summary", [
        "Strong free cash flow: FCF of $410mm covers interest 3.2 times",
        "Deleveraging path: net leverage falls from 3.1x to 2.4x by 2028",
        "Asset coverage: owned terminals worth $2.1bn sit behind the secured debt",
    ], None, ""),
    ("Bond Terms", [], [
        ["Term", "Detail"],
        ["Ranking", "Senior unsecured"],
        ["Coupon", "6.875%"],
        ["Amount outstanding", "$500mm"],
        ["Maturity", "06/15/2030"],
        ["Call schedule", "Non-call until 06/15/2027, then 103.4"],
        ["Price", "98.50"],
        ["YTW", "7.21%"],
        ["OAS", "+285 bps"],
        ["Ratings", "Moody's B1 / S&P BB-"],
    ], ""),
    ("Company Overview", [
        "Acme Freight is the fourth largest less-than-truckload carrier in North America with 290 terminals.",
        "It moves about 70,000 shipments a day for 25,000 customers.",
        "Revenue of $5.2bn in 2025",
    ], None, ""),
    ("Revenue Breakdown", [
        "North American LTL is 78% of revenue and is priced on yearly contracts.",
        "Truckload brokerage is 22% of revenue and swings with spot rates.",
    ], None, ""),
    ("Industry Overview", [
        "LTL is a concentrated market where the top five carriers hold about 60% share.",
        "Industrial volumes have been soft since 2023, but pricing has held up.",
    ], None, ""),
    ("Management Team", [
        "CEO Pat Smith has led the company since 2019 and owns 1.2% of the shares.",
        "CFO Lee Wong came from a peer carrier in 2021.",
    ], None, ""),
    ("Capital Allocation", [
        "Management targets net leverage of 2.0x to 2.5x before restarting buybacks.",
        "Capex runs at 12% of revenue to modernise the fleet and terminals.",
    ], None, ""),
    ("Peer Comparison", [
        "Operating ratio of 84% beats the peer average of 88%.",
        "Leverage is higher than the two largest peers, which sit near 1.0x.",
    ], None, ""),
    ("Projections and FCCR", [], [
        ["Metric", "2025A", "2026E", "2027E", "2028E"],
        ["FCCR - Base", "2.90x", "3.10x", "3.40x", "3.70x"],
        ["FCCR - Downside", "2.90x", "2.10x", "1.80x", "1.95x"],
        ["Net leverage - Base", "3.10x", "2.90x", "2.60x", "2.40x"],
        ["Net leverage - Downside", "3.10x", "3.80x", "4.20x", "4.00x"],
    ], ""),
    ("Outlook", [
        "We expect revenue to grow 3% a year to 2030 with margins steady near 16%.",
        "Free cash flow should stay above $350mm a year in our base case.",
    ], None, ""),
    ("Recovery and Expected Loss", [
        "Recovery estimate: 45% for the senior unsecured notes",
        "Probability of default: 1.5% a year",
        "Expected loss: 0.8% a year",
    ], None, ""),
    ("Key Risks and Mitigants", [], [
        ["Risk", "Likelihood", "Impact", "Mitigant"],
        ["Freight recession", "Medium", "Volumes fall 10% and EBITDA drops by $300mm", "Variable cost base and pricing discipline"],
        ["Debt-funded acquisition", "Low", "Leverage could rise above 4.0x", "Management's public 2.5x leverage target"],
        ["Labor costs", "High", "Driver wages rise faster than prices", "Yearly contract repricing"],
    ], ""),
    ("Recent Events", [
        "March 2026: Acme refinanced its 2027 term loan, pushing the next maturity out to 2029.",
        "August 2026: Acme bought 12 terminals from a bankrupt rival for $180mm in cash.",
    ], None, "These events matter because they reduce near-term refinancing risk."),
]


def make_pptx(slides=SLIDES) -> bytes:
    prs = Presentation()
    layout = prs.slide_layouts[5]                   # title only
    for title, bullets, table, notes in slides:
        s = prs.slides.add_slide(layout)
        s.shapes.title.text = title
        if bullets:
            box = s.shapes.add_textbox(Inches(0.5), Inches(1.5), Inches(9), Inches(4)).text_frame
            box.text = bullets[0]
            for b in bullets[1:]:
                box.add_paragraph().text = b
        if table:
            shape = s.shapes.add_table(len(table), len(table[0]), Inches(0.5), Inches(1.5), Inches(9), Inches(4))
            for i, row in enumerate(table):
                for j, v in enumerate(row):
                    shape.table.cell(i, j).text = v
        if notes:
            s.notes_slide.notes_text_frame.text = notes
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def make_pdf(slides=SLIDES) -> bytes:
    """The same deck as a PDF, one page per slide, the way PowerPoint's 'Save as PDF' lays tables out (cells side by
    side on one line)."""
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=landscape(letter))
    w, h = landscape(letter)
    for title, bullets, table, _notes in slides:
        c.setFont("Helvetica-Bold", 20)
        c.drawString(40, h - 60, title)
        c.setFont("Helvetica", 11)
        y = h - 100
        for b in bullets:
            c.drawString(50, y, "• " + b)
            y -= 18
        if table:
            c.setFont("Helvetica", 9)
            widths = [max(len(r[j]) for r in table) * 4.6 + 24 for j in range(len(table[0]))]
            for row in table:
                x = 50
                for v, wd in zip(row, widths):
                    c.drawString(x, y, v)
                    x += wd
                y -= 16
        c.setFont("Helvetica", 8)
        c.drawString(40, 20, "CREDIT | Virginia Tech")
        c.showPage()
    c.save()
    return buf.getvalue()
