"""The viewer's study mode (?study=owner/repo) against tests/fake_github.py: a study repository
with report/sources-paper.json on main and the draft PDF on its drafts branch.

    uv run --with pytest --with playwright pytest tests/test_study.py
"""
import json
import shutil
from pathlib import Path

import pymupdf as fitz
import pytest

pw = pytest.importorskip("playwright.sync_api")

from fake_github import FakeGitHub  # noqa: E402

DEMO = Path(__file__).resolve().parents[1] / "docs" / "demo"
STUDY = "test/study"
SHEET = "https://github.com/test/study/blob/main/report/sources-paper.md"
VIEWER = "https://example.github.io/paperstore/"
FACTS = '''from step3_outputs.sources import Facts
F = Facts()
@F
def sensitivity():
    r = load("run.json")
    return {"design A sensitivity": num(r["a"])}


@F
def other():
    return {}
'''


def sources():
    return {
        "paper": "paper", "repo": "https://github.com/test/study", "draft": "paper/draft.pdf",
        "facts": {
            "design A sensitivity": {"value": "29.2", "slug": "design-a-sensitivity",
                                     "code": {"path": "step3_outputs/facts.py", "line": 3, "commit": "abc1234"},
                                     "reads": [{"path": "results/run.json", "line": None, "commit": "abc1234"}],
                                     "used": ["paper/main.tex:12"]},
        },
        "claims": [
            {"file": "paper/main.tex", "line": 20, "star": False, "refs": ["AbiAkl2023/25e2c6"], "said": [29.2],
             "sentence": "Design A reaches \\fact{design A sensitivity}\\,kcps/MBq \\claim{AbiAkl2023/25e2c6}."},
            {"file": "paper/main.tex", "line": 24, "star": False, "refs": ["AbiAkl2023/4dd4a4"], "said": [99.0],
             "sentence": "Design B reaches 99\\,kcps/MBq \\claim{AbiAkl2023/4dd4a4}."},
        ],
        "unsourced": [{"file": "paper/main.tex", "line": 30, "sentence": "The slab is 15\\,mm thick."}],
        "problems": [],
    }


def draft(path):
    """A two-line draft whose numbers link as the study template's draft build links them."""
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 60), "Design A reaches 29.2 kcps/MBq >", fontsize=14)
    page.insert_text((40, 120), "Design B reaches 99 kcps/MBq >", fontsize=14)
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(160, 46, 196, 64), "uri": SHEET + "#design-a-sensitivity"})
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(268, 46, 280, 64), "uri": VIEWER + "#/AbiAkl2023/25e2c6"})
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(250, 106, 262, 124), "uri": VIEWER + "#/AbiAkl2023/4dd4a4"})
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


@pytest.fixture
def gh(tmp_path):
    shutil.copytree(DEMO, tmp_path / "store")
    main, drafts = tmp_path / "main", tmp_path / "drafts"
    (main / "report").mkdir(parents=True)
    (main / "report" / "sources-paper.json").write_text(json.dumps(sources()))
    shutil.copy(DEMO / "report" / "edits-paper.json", main / "report" / "edits-paper.json")   # the demo's edits by an invented person
    (main / "step3_outputs").mkdir()
    (main / "step3_outputs" / "facts.py").write_text(FACTS)
    (main / "results").mkdir()
    (main / "results" / "run.json").write_text('{"a": 29.2, "b": 106.8}')
    draft(drafts / "paper" / "draft.pdf")
    g = FakeGitHub(tmp_path / "store")
    g.repos[STUDY] = {"main": main, "drafts": drafts}
    g.start()
    yield g
    g.stop()


@pytest.fixture
def page(gh):
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.add_init_script("localStorage.setItem('ps.token', 'fake')")
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.errors = errors
        yield pg
        browser.close()


def test_a_fact_opens_its_code_and_files(page, gh):
    page.goto(f"{gh.url}?study={STUDY}#/")
    link = page.locator(".srclink.k-fact")
    link.wait_for(timeout=30000)
    link.click()
    card = page.locator("#panel .src.fact.sel")
    assert "design A sensitivity" in card.inner_text() and "29.2" in card.inner_text()
    code = card.locator("pre.peek").first
    page.wait_for_function("() => document.querySelector('#panel pre.peek')?.textContent.includes('def sensitivity')", timeout=10000)
    assert "def other" not in code.inner_text(), "the function, not the rest of the file"
    assert any(r == (STUDY, "abc1234", "step3_outputs/facts.py") for r in gh.reads), "read at the commit that made the number"
    card.get_by_role("button", name="show").click()
    page.wait_for_function("() => [...document.querySelectorAll('#panel pre.peek')].some(p => p.textContent.includes('106.8'))", timeout=10000)
    assert "#/fact/design%20A%20sensitivity" in page.url
    assert not page.errors


def test_claims_are_checked_against_the_store_as_it_is(page, gh):
    page.goto(f"{gh.url}?study={STUDY}#/")
    page.locator(".srclink.k-claim").first.wait_for(timeout=30000)
    assert page.locator(".srclink.k-claim.verified").count() == 1
    assert page.locator(".srclink.k-claim.bad").count() == 1, "99 in the sentence, 106.8 in the paper"
    assert page.locator(".srchl.verified").count() == 1 and page.locator(".srchl.bad").count() == 1, "each claimed sentence highlighted in the text"
    box = page.locator(".srchl.verified").bounding_box()
    assert box["width"] > 150, "the whole sentence, not just the mark"
    page.locator(".srclink.k-claim.verified").click()
    card = page.locator("#panel .src.claimuse.sel")
    assert "The sensitivity of design A" in card.inner_text()
    assert "as the paper does" in card.inner_text()
    page.locator("#panel .ptab", has_text="Checks").click()
    checks = page.locator("#panel .checks").inner_text()
    assert "1 problem" in checks and "the paper says 106.8" in checks
    assert "The slab is 15 mm thick." in checks
    assert not page.errors


def test_open_a_claimed_passage_and_come_back(page, gh):
    page.goto(f"{gh.url}?study={STUDY}#/claim/AbiAkl2023/25e2c6")
    card = page.locator("#panel .src.claimuse.sel")
    card.wait_for(timeout=30000)
    card.locator("a", has_text="open").click()
    page.locator(".hl.sel").first.wait_for(timeout=30000)   # the paper, at the passage
    page.get_by_role("button", name="Back to the manuscript").click()
    page.locator(".srclink.k-fact").wait_for(timeout=10000)
    assert page.locator("#bar .tab.on").inner_text() == "Manuscript"
    assert not page.errors


def test_fits_a_phone(gh):
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 375, "height": 812})
        ctx.add_init_script("localStorage.setItem('ps.token', 'fake')")
        pg = ctx.new_page()
        pg.goto(f"{gh.url}?study={STUDY}#/")
        pg.locator(".srclink.k-fact").wait_for(timeout=30000)
        assert pg.evaluate("document.documentElement.scrollWidth") <= 375
        pg.locator(".srclink.k-fact").click()
        assert pg.locator("#panel .src.fact.sel").is_visible()
        browser.close()


def test_a_repository_with_several_papers_picks_one(page, gh):
    main = gh.repos[STUDY]["main"]
    second = {**sources(), "paper": "paper2", "title": "The timing cost of scattering: a joint position--time bound",
              "draft": "paper2/draft.pdf", "facts": {}, "claims": [], "unsourced": []}
    (main / "report" / "sources-paper2.json").write_text(json.dumps(second))
    (main / "report" / "sources-paper.json").write_text(json.dumps({**sources(), "title": "Depth from scattering"}))
    page.goto(f"{gh.url}?study={STUDY}#/")
    pick = page.get_by_label("Which paper")
    pick.wait_for(timeout=30000)
    assert pick.locator("option").all_inner_texts() == ["paper: Depth from scattering", "paper2: The timing cost of scattering: a joint position–time bound"]
    pick.select_option("paper2")
    page.wait_for_url("**paper=paper2**")
    page.get_by_text("No draft PDF of paper2 yet").wait_for(timeout=30000)
    assert page.get_by_label("Which paper").input_value() == "paper2"
    assert not page.errors


def test_no_draft_yet_still_lists_the_sources(page, gh):
    del gh.repos[STUDY]["drafts"]
    page.goto(f"{gh.url}?study={STUDY}#/")
    page.get_by_text("No draft PDF of paper yet").wait_for(timeout=30000)
    assert "design A sensitivity" in page.locator("#panel").inner_text()
    assert not page.errors


def test_a_repository_it_cannot_read_says_how_to_allow_it(page, gh):
    page.goto(f"{gh.url}?study=test/elsewhere#/")
    page.get_by_text("Could not open the study").wait_for(timeout=30000)
    assert page.get_by_role("link", name="add the repository to the app").count() == 1
    page.get_by_role("link", name="Open the library instead").click()
    page.locator(".card").first.wait_for(timeout=10000)
    assert not page.errors


def test_a_sentence_edited_on_overleaf_is_marked_and_listed(page, gh):
    page.goto(f"{gh.url}?study={STUDY}#/")
    mark = page.locator(".edmark")
    mark.first.wait_for(state="attached", timeout=30000)
    page.locator(".srchl.bad").first.wait_for(timeout=30000)   # the claim B sentence: the edited one
    assert mark.count() == 1, "one sentence marked: one bar"
    m, b, a = mark.bounding_box(), page.locator(".srchl.bad").bounding_box(), page.locator(".srchl.verified").bounding_box()
    assert m["width"] <= 4.5 and m["x"] + m["width"] <= min(a["x"], b["x"]), "a thin bar left of the text, never over words"
    assert abs(m["y"] - b["y"]) < 4 and abs(m["y"] + m["height"] - (b["y"] + b["height"])) < 4, "beside the Design B line, not Design A"
    assert page.locator(".edext").count() == 0, "nothing tinted until asked"
    mark.click()
    page.locator(".edext").first.wait_for(timeout=5000)
    e = page.locator(".edext").first.bounding_box()
    assert abs(e["x"] - b["x"]) < 3 and e["width"] > 150, "a tap tints the sentence's own extent"
    page.mouse.click(900, 600)
    page.wait_for_function("() => document.querySelectorAll('.edext').length === 0", timeout=5000)
    assert "Robin Vale" in mark.get_attribute("title") and "2026-11-17" in mark.get_attribute("title")
    page.locator("#panel .ptab", has_text="Edits").click()
    group = page.locator("#panel .edgroup")
    assert group.count() == 1 and "Robin Vale" in group.inner_text() and "1 sentence" in group.inner_text()
    assert "Design B reaches 99 kcps/MBq." in group.locator(".edcard").first.inner_text()
    changed = group.locator("details")
    assert "1 since changed" in changed.locator("summary").inner_text()
    assert "single boule" in changed.text_content() and "2026-11-03" in changed.text_content()
    page.get_by_label("Show the marks in the draft").uncheck()
    assert page.locator(".edmark").count() == 0
    page.get_by_label("Show the marks in the draft").check()
    assert page.locator(".edmark").count() == 1
    assert not page.errors


def test_the_edit_mark_survives_a_redraw_and_fits_a_phone(gh):
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 375, "height": 812})
        ctx.add_init_script("localStorage.setItem('ps.token', 'fake')")
        pg = ctx.new_page()
        pg.goto(f"{gh.url}?study={STUDY}#/")
        pg.locator(".edmark").wait_for(state="attached", timeout=30000)
        pg.locator(".srclink.k-fact").click()   # draws the links again
        assert pg.locator(".edmark").count() == 1
        assert pg.evaluate("document.documentElement.scrollWidth") <= 375
        m, page_box = pg.locator(".edmark").bounding_box(), pg.locator(".page").first.bounding_box()
        assert m["x"] >= page_box["x"] and m["x"] + m["width"] <= pg.locator(".srchl.verified").bounding_box()["x"], "inside the page margin at 375 px"
        pg.mouse.click(m["x"] + m["width"] / 2 + 5, m["y"] + m["height"] / 2)   # beside the 3 px bar: the wider hit area
        pg.locator(".edext").first.wait_for(timeout=5000)
        browser.close()


def test_a_study_without_edits_shows_no_tab(page, gh):
    (gh.repos[STUDY]["main"] / "report" / "edits-paper.json").unlink()
    page.goto(f"{gh.url}?study={STUDY}#/")
    page.locator(".srclink.k-fact").wait_for(timeout=30000)
    assert page.locator("#panel .ptab", has_text="Edits").count() == 0
    assert page.locator(".edmark").count() == 0
    assert not page.errors


@pytest.mark.parametrize("width", [1280, 375])
def test_all_four_tabs_fit_inside_the_panel(gh, width):
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 812})
        ctx.add_init_script("localStorage.setItem('ps.token', 'fake')")
        pg = ctx.new_page()
        pg.goto(f"{gh.url}?study={STUDY}#/")
        pg.locator(".edmark").wait_for(state="attached", timeout=30000)
        if width < 760:
            pg.locator("button[title*='Facts, claims']").click()
        tab = pg.locator("#panel .ptab", has_text="Edits")
        tab.wait_for()
        t, panel = tab.bounding_box(), pg.locator("#panel").bounding_box()
        assert t["x"] + t["width"] <= panel["x"] + panel["width"] + 0.5, f"Edits tab ends at {t['x'] + t['width']}, panel at {panel['x'] + panel['width']}"
        assert pg.locator("#panel .ptab", has_text="Edits").inner_text().replace("\n", " ") == "Edits · 2", "the count is not cut off"
        assert pg.locator("#panel .ptabs").evaluate("e => e.scrollWidth <= e.clientWidth + 1"), "the tab row does not overflow"
        browser.close()


def test_a_sentence_over_a_page_break_is_marked_on_both_pages_and_a_look_alike_is_not(page, gh):
    doc = fitz.open()
    doc.new_page(width=400, height=300)
    doc.new_page(width=400, height=300)
    p1, p2 = doc[0], doc[1]
    p1.insert_text((40, 60), "Design B reaches 99 kcps/MBq in a different setting.", fontsize=11)   # begins as the edited sentence does
    p1.insert_text((40, 280), "Design B reaches 99 kcps/MBq and then keeps rising", fontsize=11)
    p2.insert_text((40, 40), "steadily across the page break, as measured.", fontsize=11)
    doc.save(gh.repos[STUDY]["drafts"] / "paper" / "draft.pdf")
    edits = json.loads((gh.repos[STUDY]["main"] / "report" / "edits-paper.json").read_text())
    edits["edits"][0].update(sentence="Design B reaches 99 kcps/MBq and then keeps rising steadily across the page break, as measured.",
                             tex="Design B reaches 99\\,kcps/MBq and then keeps rising steadily across the page break, as measured.")
    (gh.repos[STUDY]["main"] / "report" / "edits-paper.json").write_text(json.dumps(edits))
    page.goto(f"{gh.url}?study={STUDY}#/")
    page.locator(".edmark").first.wait_for(state="attached", timeout=30000)
    page.wait_for_timeout(1500)
    pages = page.eval_on_selector_all(".edmark", "e => e.map(m => m.closest('.page').dataset.n)")
    assert sorted(pages) == ["1", "2"], f"one line on each page, none under the look-alike on page 1 (got {pages})"
    top = page.locator(".page[data-n='1'] .edmark").bounding_box()["y"] - page.locator(".page[data-n='1']").bounding_box()["y"]
    assert top > 200, "page 1's mark is at the foot, not under the look-alike at the top"
    assert not page.errors


def test_a_sentence_that_only_begins_like_one_in_the_draft_is_not_marked(page, gh):
    edits = json.loads((gh.repos[STUDY]["main"] / "report" / "edits-paper.json").read_text())
    edits["edits"][0].update(sentence="Design B reaches a plateau that is never exceeded elsewhere.",
                             tex="Design B reaches a plateau that is never exceeded elsewhere.")
    (gh.repos[STUDY]["main"] / "report" / "edits-paper.json").write_text(json.dumps(edits))
    page.goto(f"{gh.url}?study={STUDY}#/")
    page.locator(".srclink.k-fact").wait_for(timeout=30000)
    page.wait_for_timeout(1000)
    assert page.locator(".edmark").count() == 0, "the draft has no such sentence, only one with the same first words"
    assert not page.errors


def _contrast(png):
    """WCAG contrast between the text and the background inside a screenshot of a few words:
    the background is the commonest pixel, the text the pixel farthest from it in luminance."""
    pix = fitz.Pixmap(png)
    s, n = pix.samples, pix.n
    lum = lambda c: sum(w * (((v / 255) / 12.92) if v / 255 <= 0.03928 else (((v / 255) + 0.055) / 1.055) ** 2.4) for w, v in zip((0.2126, 0.7152, 0.0722), c))
    from collections import Counter
    px = [tuple(s[i:i + 3]) for i in range(0, len(s), n)]
    bg = Counter(px).most_common(1)[0][0]
    lb = lum(bg)
    far = max(px, key=lambda c: abs(lum(c) - lb))
    hi, lo = max(lb, lum(far)), min(lb, lum(far))
    return (hi + 0.05) / (lo + 0.05)


MARKS = {   # every state a mark can show, the worst case last: a fact inside a verified, a disputed, an unchecked claim
    "claim unchecked": ["srchl"], "claim verified": ["srchl verified"], "claim disputed": ["srchl bad"],
    "fact": ["srclink k-fact"], "fact in unchecked claim": ["srchl", "srclink k-fact"],
    "fact in verified claim": ["srchl verified", "srclink k-fact"], "fact in disputed claim": ["srchl bad", "srclink k-fact"],
    "fact selected": ["srclink k-fact sel"], "claim selected": ["srchl sel"],
}


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_mark_leaves_the_words_readable(gh, theme):
    """Text against the fill under a mark, measured on the rendered page, at least 4.5:1 for each state in both themes."""
    low = {}
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 900}, color_scheme=theme)
        ctx.add_init_script(f"localStorage.setItem('ps.token', 'fake'); localStorage.setItem('ps.theme', '{theme}')")
        pg = ctx.new_page()
        pg.goto(f"{gh.url}?study={STUDY}#/")
        pg.locator(".srclink.k-fact").wait_for(timeout=30000)
        pg.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
        pg.add_style_tag(content=".srclink, .srchl, .edmark { display: none !important } .probe { display: block !important }")
        pg.wait_for_timeout(500)
        box = pg.locator(".page").first.bounding_box()
        for name, classes in MARKS.items():
            pg.evaluate("""([classes]) => { document.querySelectorAll('.probe').forEach(x => x.remove());
                for (const c of classes) { const d = document.createElement('div'); d.className = c + ' probe';
                    d.style.cssText = 'left:6%;top:15%;width:50%;height:11%'; document.querySelector('.page').append(d); } }""", [classes])
            png = pg.screenshot(clip={"x": box["x"] + box["width"] * 0.06, "y": box["y"] + box["height"] * 0.15, "width": box["width"] * 0.5, "height": box["height"] * 0.11})
            r = _contrast(png)
            if r < 4.5:
                low[name] = round(r, 2)
        browser.close()
    assert not low, f"{theme} theme: below 4.5:1: {low}"


def test_sentences_that_follow_each_other_by_one_person_make_one_bar(page, gh):
    doc = fitz.open()
    doc.new_page(width=400, height=300)
    pg = doc[0]
    for y, t in ((60, "Design A reaches 29.2 kcps/MBq in the first set."), (73, "Design B reaches 99 kcps/MBq in the second set."), (160, "The third sentence stands alone down here.")):
        pg.insert_text((40, y), t, fontsize=11)
    doc.save(gh.repos[STUDY]["drafts"] / "paper" / "draft.pdf")
    other = {"by": "Sam Ortiz", "date": "2026-11-20", "commit": "aaaaaaa", "file": "paper/main.tex", "line": 40, "intact": True}
    sent = ["Design A reaches 29.2 kcps/MBq in the first set.", "Design B reaches 99 kcps/MBq in the second set.", "The third sentence stands alone down here."]
    edits = {"paper": "paper", "remote": "overleaf", "head": "abc", "own": [], "authors": [
        {"name": "Robin Vale", "own": False, "commits": 2, "last": "2026-11-17"}, {"name": "Sam Ortiz", "own": False, "commits": 1, "last": "2026-11-20"}],
        "edits": [{**other, "by": "Robin Vale", "sentence": sent[0], "tex": sent[0]}, {**other, "by": "Robin Vale", "sentence": sent[1], "tex": sent[1]},
                  {**other, "sentence": sent[2], "tex": sent[2]}]}
    (gh.repos[STUDY]["main"] / "report" / "edits-paper.json").write_text(json.dumps(edits))
    page.goto(f"{gh.url}?study={STUDY}#/")
    page.locator(".edmark").first.wait_for(state="attached", timeout=30000)
    page.wait_for_timeout(1000)
    bars = page.locator(".edmark")
    assert bars.count() == 2, "Robin's two neighbouring sentences are one bar, Sam's sentence another"
    assert sorted(bars.evaluate_all("e => e.map(m => m.dataset.eds)")) == ["0,1", "2"]
    a, b = bars.nth(0).bounding_box(), bars.nth(1).bounding_box()
    assert a["height"] > 20 and a["y"] < b["y"]
