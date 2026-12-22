"""The agreements attached to an 8-K: found from SEC's list, cut to the passages that matter, and quoted with their
exhibit and page. No network: the filings are made up."""
import json

from engine import agreements as ag
from engine import eightk
from engine import sec_filings as sf

def fill(n):
    """A page of filler no other page repeats (repeated lines are taken for page headers and dropped)."""
    word = "".join(chr(97 + int(d)) for d in str(n))
    return " ".join(f"The parties agree to general provision {word} set out in this part." for _ in range(50))


PAGES = [(1, "Exhibit 10.1\nExecution Version\nCREDIT AGREEMENT\ndated as of December 1, 2026\namong ACME FREIGHT, INC."),
         (2, "TABLE OF CONTENTS\n" + "\n".join(f"Section 7.{i} Liens {i + 40}" for i in range(1, 20)))]
PAGES += [(n, fill(n)) for n in range(3, 40)]
PAGES[29] = (30, fill(30) + "\n“Maturity Date” means December 1, 2031.\n" + fill(301))
PAGES[34] = (35, fill(35) + "\nSECTION 7.02.\u2003Limitation on\nLiens. The Borrower shall not create any Lien except up to "
                        "$250 million.\n" + fill(351))                                              # all made up


def test_key_passages_are_found_word_for_word_within_the_budget():
    got = ag.excerpts(PAGES, 12000)
    assert ag.title(PAGES) == "CREDIT AGREEMENT"
    whole, text = dict(PAGES), dict(got)
    assert "Maturity Date” means December 1, 2031" in text[30] and "$250 million" in text[35]
    assert 2 not in text                                                       # not the table of contents
    assert sum(len(t) for t in text.values()) <= 12000
    assert all(x.strip() in whole[n] for n, t in got for x in t.split(ag.GAP))
    assert ag.excerpts(PAGES[:1], 12000) == PAGES[:1]                          # a short one comes whole


def test_pay_agreements_are_told_apart():
    assert ag.is_pay([(1, "EMPLOYMENT AGREEMENT\nbetween Acme and its new CFO")])
    assert ag.is_pay([(1, "Dear Jane:\nThis letter agreement sets out your employment and base salary.")])
    assert ag.title([(1, "This letter agreement (the “Agreement”) is made\nEACH OF THE GUARANTORS")]) == ""
    assert not ag.is_pay(PAGES) and not ag.is_pay([(1, "INDENTURE\n6.75% Senior Notes due 2031")])


HEAD = "".join(f"&lt;DOCUMENT&gt;\n&lt;TYPE&gt;{t}\n&lt;SEQUENCE&gt;1\n&lt;FILENAME&gt;{n}\n" for t, n in [
    ("8-K", "acme8k.htm"), ("EX-10.10", "pay.htm"), ("EX-10.2", "revolver.htm"), ("EX-4.1", "bad.htm"),
    ("EX-99.1", "acme_ex99.htm"), ("EX-101.SCH", "acme.xsd"), ("GRAPHIC", "logo.jpg")])


def _html(pages):
    return ("<html><body>" + "<hr style='page-break-after:always'>".join(
        "".join(f"<p>{x}</p>" for x in t.split("\n")) for t in pages) + "</body></html>").encode("utf-8")


def sec(url):
    name = url.rsplit("/", 1)[-1]
    if name.endswith("index-headers.html"):
        return HEAD.encode()
    if name == "index.json":
        return json.dumps({"directory": {"item": []}}).encode()
    if name == "acme8k.htm":
        return _html(["Item 1.01 Material agreement. The Company signed a new credit agreement, Exhibit 10.2."])
    if name == "revolver.htm":
        return _html([t for _, t in PAGES])
    if name == "pay.htm":
        return _html(["EMPLOYMENT AGREEMENT with the new chief financial officer of the Company"])
    raise sf.SecError("SEC did not answer.")


def _entry(tmp_path):
    from test_eightk import entry
    e = entry()
    e.pages = []
    return eightk.read_pages(e, cache=tmp_path, download=sec)


def test_agreements_come_from_secs_list_in_number_order(tmp_path):
    f = _entry(tmp_path).filing
    assert sf.agreements(1234, f, cache=tmp_path, download=sec) == [
        ("4.1", "bad.htm"), ("10.2", "revolver.htm"), ("10.10", "pay.htm")]


def test_an_8k_is_read_with_its_agreement_and_says_what_is_left_out(tmp_path):
    e = _entry(tmp_path)
    assert not e.problem and len(e.agreements) == 1 and e.agreements[0].startswith("Exhibit 10.2, CREDIT AGREEMENT (key")
    assert any(x.startswith("Exhibit 4.1: could not be read") for x in e.left_out)      # never stops the 8-K
    assert any("Exhibit 10.10: about pay" in x for x in e.left_out)
    text = eightk.ai_files([e])[0]
    assert "(Exhibit 10.2, p. 35)" in text and "$250 million" in text and "Not in this file: Exhibit 4.1" in text


def test_a_quote_from_an_agreement_names_its_exhibit_and_page(tmp_path):
    from test_eightk import reply
    e = _entry(tmp_path)
    page = next(n for n, w in e.where.items() if w == "Exhibit 10.2, p. 30")
    pt = [{"point": "Matures after our bond", "quote": "“Maturity Date” means December 1, 2031", "page": page}]
    g = eightk.read_replies(reply(what_changed=pt, our_bond=[], numbers=[]), [e])[0][e.key]
    assert g.changed[0].source == "Exhibit 10.2, p. 30" and g.agreements == 1 and not eightk.outdated(e, g)
    assert eightk.from_json(eightk.to_json(e, g), e) == g
    old = json.loads(eightk.to_json(e, g))
    del old["agreements"], old["changed"][0]["where"]                          # a grade kept before this existed
    back = eightk.from_json(json.dumps(old).encode(), e)
    assert back.grade == 9 and eightk.outdated(e, back)
