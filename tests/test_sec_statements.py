"""Reading the 10-K statement pages: labels, and how each line adds into the totals."""
from engine import sec_statements as ss
from engine import statements as T


def test_labels_lose_share_counts_and_par_values():
    assert ss.clean("Treasury stock, at cost, 174,812,044 and 155,430,884 common shares") == "Treasury stock, at cost"
    assert ss.clean("Common Stock—$0.50 par value; 1,000 shares authorized") == "Common Stock"
    assert ss.clean("Preferred stock, $0.01 par value, no shares issued and outstanding") == "Preferred stock"
    assert ss.clean("Senior notes due 2029") == "Senior notes due 2029"


def _ln(item, role, vals, order):
    return T.Line(T.IS, item, role, dict(zip((2024, 2025), vals)), order=order)


def test_a_partial_total_inside_the_expenses_does_not_break_the_signs():
    """Hertz: two interest lines and their own total sit inside 'Total expenses', before any other subtotal."""
    lines = [_ln("Revenues", "revenue", (100, 120), 0),
             _ln("Direct operating", "operating_cost", (50, 60), 1),
             _ln("SG&A", "operating_cost", (10, 12), 2),
             _ln("Vehicle", "interest", (5, 6), 3),
             _ln("Non-vehicle", "interest", (3, 4), 4),
             _ln("Total interest expense, net", "subtotal", (8, 10), 5),
             _ln("Total expenses", "subtotal", (68, 82), 6),
             _ln("Income before income taxes", "subtotal", (32, 38), 7),
             _ln("Income tax provision", "tax", (8, 9), 8),
             _ln("Net income", "subtotal", (24, 29), 9)]
    signs = ss._signs(lines)
    for y, ni in ((2024, 24), (2025, 29)):
        total = sum(signs[x.item] * x.values[y] for x in lines if x.role != "subtotal")
        assert abs(total - ni) < 1e-9, (y, signs)
