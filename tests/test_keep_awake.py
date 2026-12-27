"""The scheduled visit that keeps the live app awake: it waits for the app itself, and presses the wake-up button."""
import scripts.keep_awake as K


class Page:
    """asleep: how many looks until the app shows after the button is pressed (None: it never does)."""
    def __init__(self, asleep=False, opens=True):
        self.asleep, self.opens, self.clicks, self.frames = asleep, opens, 0, [self]

    def goto(self, *a, **k): pass
    def get_by_text(self, text): return Hit(self.opens and not self.asleep)
    def get_by_role(self, role, name): return Hit(self.asleep, self)


class Hit:
    def __init__(self, there, page=None):
        self.there, self.page, self.first = there, page, self

    def count(self): return int(self.there)

    def click(self):
        self.page.clicks += 1
        self.page.asleep = False


def test_visits():
    assert K.visit(Page(), pause=0) == "awake"
    sleeping = Page(asleep=True)
    assert K.visit(sleeping, pause=0) == "woken" and sleeping.clicks == 1
    assert K.visit(Page(opens=False), wait=0.05, pause=0.01) == ""
