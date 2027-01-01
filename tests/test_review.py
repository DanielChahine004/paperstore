"""The study view's Review tab against tests/fake_github.py: a supervisor's Overleaf suggestions and
comments (report/review-items-paper.json), decided by the author (report/review-decisions-paper.json).

    uv run pytest tests/test_review.py
"""
import json
import shutil

import pymupdf as fitz
import pytest

pw = pytest.importorskip("playwright.sync_api")

from fake_github import FakeGitHub  # noqa: E402
from test_study import DEMO, STUDY, sources  # noqa: E402

ITEMS = "report/review-items-paper.json"
DECISIONS = "report/review-decisions-paper.json"
LINES = ["Design A reaches 29.2 kcps/MBq in the first set.",
         "The crystal is read out by a dense array of small sensors.",
         "Light spreads before it is detected at the far face."]
OLD = {"action": "decline", "note": "", "at": "2026-12-01T00:00:00.000Z", "by": "someone"}
DONE = {"action": "approve", "note": "", "at": "2026-12-19T00:00:00.000Z", "by": "tester", "done": "2026-12-20"}


def item(i, page, quote, y, kind="suggestion", **extra):
    """y is deliberately not where the words stand: the boxes come from another build than the draft."""
    base = {"id": i, "kind": kind, "by": "Robin Vale", "date": "2026-12-15", "section": "Introduction", "title": i,
            "file": "paper/main.tex", "page": page, "near": False, "quote": quote,
            "boxes": [[0.1, y, 0.8, y + 0.05]] if page else []}
    if kind == "suggestion":
        segs = [["", "The crystal is read out by a "], ["del", "large"], ["ins", "dense"], ["", " array of small sensors."]]
        base.update(change=segs, full=segs)
    else:
        base.update(messages=[{"by": "Robin Vale", "text": "Cite more than our own work."}], anchor="far face")
    return {**base, **extra}


def items():
    long = " ".join(f"w{i}" for i in range(1, 16))   # 15 words each side of the change
    full = [["", long + " "], ["del", "old"], ["ins", "new"], ["", " " + long]]
    return [
        item("s-1", 1, "design a reaches 292 kcpsmbq in the first set", 0.45, change=full, full=full),
        item("s-2", 1, "these words are nowhere on the page", 0.25),
        item("c-3", 1, "light spreads before it is detected", 0.55, "comment",
             draft={"kind": "structural", "plan": ["Cite Maas 2009.", "Rebuild the paper."]}),
        item("s-4", 1, "the crystal is read out by a dense array", 0.35),
        item("s-5", None, "", 0),
    ]


def draft(path):
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    for y, t in zip((60, 120, 180), LINES):
        page.insert_text((40, y), t, fontsize=11)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


@pytest.fixture
def gh(tmp_path):
    shutil.copytree(DEMO, tmp_path / "store")
    main, drafts = tmp_path / "main", tmp_path / "drafts"
    (main / "report").mkdir(parents=True)
    (main / "report" / "sources-paper.json").write_text(json.dumps({**sources(), "facts": {}, "claims": [], "unsourced": []}))
    (main / ITEMS).write_text(json.dumps({"paper": "paper", "built": "2026-12-20", "items": items()}))
    (main / DECISIONS).write_text(json.dumps({"zz-gone": OLD, "s-4": DONE}))
    draft(drafts / "paper" / "draft.pdf")
    g = FakeGitHub(tmp_path / "store")
    g.repos[STUDY] = {"main": main, "drafts": drafts}
    g.start()
    yield g
    g.stop()


@pytest.fixture
def browser():
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_page(browser, gh, width=390, height=844, url=None, touch=False, init=None):
    ctx = browser.new_context(viewport={"width": width, "height": height}, has_touch=touch)
    ctx.add_init_script("localStorage.setItem('ps.token', 'fake')")
    if init:
        ctx.add_init_script(init)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.goto(url or f"{gh.url}?study={STUDY}#/")
    return pg


@pytest.fixture
def page(browser, gh):
    return open_page(browser, gh)


def open_review(page):
    page.locator(".page canvas").first.wait_for(timeout=30000)
    if not page.locator("#panel").is_visible():
        page.locator("button[title*='Facts, claims']").click()
    page.locator("#panel .ptab", has_text="Review").click()
    page.locator("#panel .rv").wait_for(timeout=10000)


def jump(page, k):
    page.locator("#panel .rv-dot").nth(k).click()
    page.wait_for_function(f"() => document.querySelector('#panel .rv-of').textContent.trim() === '{k + 1} of 5'", timeout=5000)


def card(page):
    return page.locator("#panel .rv")


def button(page, name):
    return page.locator("#panel .rv-acts button", has_text=name)


def decisions(gh):
    return json.loads((gh.repos[STUDY]["main"] / DECISIONS).read_text())


def wait_commits(page, gh, n):
    for _ in range(100):
        if len(gh.commits) >= n:
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"{len(gh.commits)} commits, expected {n}")


def test_a_near_item_is_marked_just_above_the_words_that_follow(page, gh):
    data = json.loads((gh.repos[STUDY]["main"] / ITEMS).read_text())
    data["items"][0].update(near=True, quote="light spreads before it is detected")   # line 3, baseline 180 of 300 pt
    (gh.repos[STUDY]["main"] / ITEMS).write_text(json.dumps(data))
    page.reload()
    open_review(page)
    jump(page, 0)
    tint, sheet = page.locator(".rv-tint").bounding_box(), page.locator(".page").first.bounding_box()
    assert 0.55 < (tint["y"] - sheet["y"]) / sheet["height"] < 0.575 and tint["height"] <= 3
    assert "it sat just above the mark" in card(page).inner_text()


def test_an_empty_list_keeps_the_tab(page, gh):
    (gh.repos[STUDY]["main"] / ITEMS).write_text(json.dumps({"paper": "paper", "built": "2026-12-20", "items": []}))
    page.reload()
    page.locator(".page canvas").first.wait_for(timeout=30000)
    page.locator("button[title*='Facts, claims']").click()
    page.locator("#panel .ptab", has_text="Review · 0").click()
    assert "No suggestion or comment is open." in page.locator("#panel").inner_text()
    assert not page.errors


def test_no_items_file_no_tab(page, gh):
    (gh.repos[STUDY]["main"] / ITEMS).unlink()
    page.reload()
    page.locator(".page canvas").first.wait_for(timeout=30000)
    page.locator("button[title*='Facts, claims']").click()
    assert page.locator("#panel .ptab", has_text="Checks").count() == 1
    assert page.locator("#panel .ptab", has_text="Review").count() == 0
    assert page.locator(".rv-tick, .rv-tint, .rv-bar").count() == 0
    assert not page.errors


@pytest.mark.parametrize("name,text", [(ITEMS, '{"paper": "paper"}'), (DECISIONS, "[1]"), (ITEMS, "{")])
def test_a_bad_file_is_named(page, gh, name, text):
    (gh.repos[STUDY]["main"] / name).write_text(text)
    page.reload()
    page.get_by_text("Could not open the study").wait_for(timeout=30000)
    assert name in page.locator("#main").inner_text()


def test_the_count_and_the_card(page, gh):
    open_review(page)
    assert page.locator("#panel .ptab", has_text="Review").inner_text() == "Review · 4", "five items, one decided"
    assert page.locator("#panel .rv-dot").count() == 5
    jump(page, 0)
    text = card(page).inner_text()
    assert "Robin Vale · 15 Dec · Introduction" in text and "suggestion" in text
    before, after = page.locator("#panel .rv-box").nth(0), page.locator("#panel .rv-box").nth(1)
    words = " ".join(f"w{i}" for i in range(1, 16))
    assert before.inner_text().strip() == f"{words} old {words}"
    assert after.inner_text().strip() == f"{words} new {words}"
    assert before.locator(".rv-del").inner_text() == "old" and after.locator(".rv-ins").inner_text() == "new"
    jump(page, 2)
    text = card(page).inner_text()
    assert "Cite more than our own work." in text and "Cite Maas 2009." in text and "comment" in text
    jump(page, 4)
    assert "Not in the PDF (commented out or removed)" in card(page).inner_text()
    assert not page.errors


def test_a_quote_not_on_the_page_gets_no_mark(page, gh):
    open_review(page)
    jump(page, 1)
    assert "Not found on this draft's page 1" in card(page).inner_text()
    assert "1 item not found on this draft" in card(page).inner_text()
    assert page.locator(".rv-tint, .rv-bar").count() == 0
    # ticks: the other undecided items that are on the page (s-1 and c-3); not s-2 (not found), s-4 (decided), s-5 (no page)
    assert sorted(page.locator(".rv-tick").evaluate_all("e => e.map(x => x.dataset.id)")) == ["c-3", "s-1"]
    page.locator(".rv-tick[data-id='s-1']").click()
    page.wait_for_function("() => document.querySelector('#panel .rv-of').textContent.trim() === '1 of 5'", timeout=5000)
    tint, sheet = page.locator(".rv-tint").first.bounding_box(), page.locator(".page").first.bounding_box()
    # the words stand on the baseline 60 of a 300 pt page (11 pt type), so their line begins near 0.17: not at the box's 0.45
    assert 0.16 < (tint["y"] - sheet["y"]) / sheet["height"] < 0.19 and page.locator(".rv-bar").count() == 1
    assert [t for t in page.locator(".rv-tick").evaluate_all("e => e.map(x => x.dataset.id)")] == ["c-3"], "the current item has a bar, not a tick"
    page.wait_for_timeout(800)
    tint, panel = page.locator(".rv-tint").first.bounding_box(), page.locator("#panel").bounding_box()
    assert 50 <= tint["y"] and tint["y"] + tint["height"] <= panel["y"], "in view above the sheet"
    assert not page.errors


def test_a_tap_writes_the_decision_and_keeps_the_rest(page, gh):
    open_review(page)
    jump(page, 0)
    button(page, "Approve").click()
    wait_commits(page, gh, 1)
    d = decisions(gh)
    assert d["zz-gone"] == OLD and d["s-4"] == DONE
    assert set(d) == {"zz-gone", "s-4", "s-1"}
    assert d["s-1"]["action"] == "approve" and d["s-1"]["by"] == "tester" and d["s-1"]["note"] == "" and d["s-1"]["at"].startswith("20")
    assert gh.commits[0][0] == DECISIONS
    page.wait_for_function("() => [...document.querySelectorAll('#panel .ptab')].some(t => t.textContent === 'Review · 3')", timeout=5000)
    assert page.locator("#panel .rv-of").inner_text() == "2 of 5", "on to the next item"
    jump(page, 0)
    assert "Approved" in card(page).inner_text()
    button(page, "Decline").click()   # changed until done: the later tap replaces the earlier
    wait_commits(page, gh, 2)
    assert decisions(gh)["s-1"]["action"] == "decline" and decisions(gh)["s-1"]["note"] == ""
    assert not page.errors


def test_a_comment_needs_a_note(page, gh):
    open_review(page)
    jump(page, 0)
    button(page, "Comment").click()
    page.locator("#panel .rv-acts button", has_text="Save").click()
    page.wait_for_timeout(500)
    assert not gh.commits and page.locator("#panel textarea").count() == 1
    page.locator("#panel textarea").fill("Where was this deleted?")
    page.locator("#panel .rv-acts button", has_text="Save").click()
    wait_commits(page, gh, 1)
    assert decisions(gh)["s-1"]["action"] == "comment" and decisions(gh)["s-1"]["note"] == "Where was this deleted?"
    assert not page.errors


def test_a_done_item_has_no_buttons(page, gh):
    open_review(page)
    jump(page, 3)
    assert "Done on 20 Dec" in card(page).inner_text()
    assert page.locator("#panel .rv-acts button").count() == 0


def test_an_item_done_meanwhile_is_not_overwritten(page, gh):
    open_review(page)
    jump(page, 0)
    (gh.repos[STUDY]["main"] / DECISIONS).write_text(json.dumps({"s-1": DONE}))   # the command-line tool ran
    button(page, "Decline").click()
    page.get_by_text("Not saved", exact=False).wait_for(timeout=5000)
    assert not gh.commits and decisions(gh) == {"s-1": DONE}
    page.wait_for_function("() => document.querySelector('#panel .rv').textContent.includes('Done on 20 Dec')", timeout=5000)


def test_read_only_shows_no_buttons(browser, gh):
    gh.study_push = False
    page = open_page(browser, gh)
    open_review(page)
    jump(page, 0)
    assert "Robin Vale" in card(page).inner_text()
    assert page.locator("#panel .rv-acts button, #panel textarea").count() == 0
    jump(page, 3)
    assert "Done on 20 Dec" in card(page).inner_text()


def test_a_redraw_keeps_the_item_the_scroll_and_the_comment(page, gh):
    make_long(page, gh)
    open_review(page)
    jump(page, 2)
    button(page, "Comment").click()
    page.locator("#panel textarea[aria-label='Your comment']").fill("half a thought")
    y = scroll_mid(page, 150)
    page.wait_for_timeout(9000)   # the first poll records where the branch is
    gh.their_study_edit(STUDY, DECISIONS, lambda d: d.update({"s-1": {**OLD, "action": "approve"}}))
    page.wait_for_function("() => [...document.querySelectorAll('#panel .ptab')].some(t => t.textContent === 'Review · 3')", timeout=25000)
    assert page.locator("#panel .rv-of").inner_text() == "3 of 5"
    assert mid_y(page) == y
    assert page.locator("#panel textarea").input_value() == "half a thought"
    assert not page.errors


WORDS = " ".join(f"v{i}" for i in range(1, 121))


def make_long(page, gh):
    """s-1 and c-3 get text far longer than the panel, with a LaTeX run that has no space to break at."""
    its = items()
    latex = "$" + "\\mathrm{x}" * 40 + "$"
    full = [["", WORDS + " "], ["del", "old"], ["ins", "new"], ["", " " + WORDS + " " + latex]]
    its[0] = item("s-1", 1, "design a reaches 292 kcpsmbq in the first set", 0.45, change=full, full=full)
    its[2] = item("c-3", 1, "light spreads before it is detected", 0.55, "comment",
                  messages=[{"by": "Robin Vale", "text": WORDS}], draft={"kind": "reply", "reply": WORDS})
    (gh.repos[STUDY]["main"] / ITEMS).write_text(json.dumps({"paper": "paper", "built": "2026-12-20", "items": its}))
    page.reload()


def mid_y(page):
    return page.locator("#panel .rv-mid").evaluate("e => e.scrollTop")


def scroll_mid(page, y):
    page.locator("#panel .rv-mid").evaluate("(e, y) => new Promise(r => { e.scrollTop = y; requestAnimationFrame(() => requestAnimationFrame(r)); })", y)
    assert mid_y(page) == y
    return y


def test_a_long_item_shows_all_its_text(page, gh):
    make_long(page, gh)
    open_review(page)
    latex = "$" + "\\mathrm{x}" * 40 + "$"
    for k, wanted in ((0, [f"{WORDS} old {WORDS} {latex}", f"{WORDS} new {WORDS} {latex}", "Tap to reply to Robin"]), (2, [f"Robin Vale {WORDS}", "far face", WORDS])):
        jump(page, k)
        boxes = page.locator("#panel .rv-box")
        assert [t.strip() for t in boxes.all_inner_texts()] == wanted
        assert boxes.evaluate_all("e => e.every(b => b.scrollHeight === b.clientHeight && b.scrollWidth <= b.clientWidth)"), "no box clips"
        assert page.locator("#panel .rv-mid").evaluate("e => e.scrollWidth <= e.clientWidth"), "nothing scrolls sideways"
    assert not page.errors


def test_the_middle_scrolls_under_fixed_buttons(page, gh):
    make_long(page, gh)
    open_review(page)
    jump(page, 0)
    mid = page.locator("#panel .rv-mid")
    assert mid.evaluate("e => e.scrollHeight > e.clientHeight + 100")
    before = button(page, "Approve").bounding_box()
    scroll_mid(page, mid.evaluate("e => e.scrollHeight - e.clientHeight"))
    after = button(page, "Approve").bounding_box()
    assert after == before and after["y"] >= 0 and after["y"] + after["height"] <= 844
    nav = page.locator("#panel .rv-nav").bounding_box()
    assert nav["y"] + nav["height"] <= 844.5
    jump(page, 2)
    assert mid_y(page) == 0, "a new item starts at the top"
    jump(page, 0)
    assert mid_y(page) == 0


def test_a_tap_edits_after_scrolling(page, gh):
    make_long(page, gh)
    open_review(page)
    jump(page, 0)
    mid = page.locator("#panel .rv-mid")
    scroll_mid(page, mid.evaluate("e => e.scrollHeight - e.clientHeight"))
    tap(page, "Edit the text")   # tapped near its end
    box, area = page.locator("#panel .rv-write textarea").bounding_box(), mid.bounding_box()
    assert box["y"] < area["y"] + area["height"] and box["y"] + box["height"] > area["y"], "the box to type in is in view"
    assert page.locator("#panel .rv-write textarea").input_value().startswith("v1 v2 ")
    assert not page.errors


@pytest.mark.parametrize("width,height", [(390, 844), (375, 667), (1280, 800)])
def test_the_buttons_stay_on_screen(browser, gh, width, height):
    edits = json.loads((DEMO / "report" / "edits-paper.json").read_text())
    edits["edits"] = edits["edits"] * 6   # five tabs, with two-figure counts
    (gh.repos[STUDY]["main"] / "report" / "edits-paper.json").write_text(json.dumps(edits))
    page = open_page(browser, gh, width, height)
    open_review(page)
    panel = page.locator("#panel").bounding_box()
    for k in range(3):
        jump(page, k)
        for el in (button(page, "Approve"), button(page, "Comment"), page.locator("#panel .rv-of"), page.locator("#panel .rv-dot").last):
            box = el.bounding_box()
            assert box["y"] >= panel["y"] and box["y"] + box["height"] <= height + 0.5 and box["x"] + box["width"] <= width + 0.5
    assert page.locator("#panel .ptabs").evaluate("e => e.scrollWidth <= e.clientWidth + 1"), "the tab row does not overflow"
    assert page.locator("#panel .ptab").count() == 5


def test_the_demo_shows_the_tab(browser, gh):
    page = open_page(browser, gh, url=f"{gh.url}?demo&study=demo#/")
    open_review(page)
    assert page.locator("#panel .ptab", has_text="Review").inner_text().startswith("Review · ")
    assert page.locator(".rv-tick").count() >= 1
    assert "not found on this draft" not in card(page).inner_text()
    button(page, "Approve").click()
    page.wait_for_function("() => document.querySelector('#panel .rv-of').textContent.trim().startsWith('2 of')", timeout=5000)
    assert not page.errors


def tap(page, name):
    """Tap the box the author may write in: "Edit the text" or "Write a reply"."""
    page.locator(f"#panel .rv-box[aria-label='{name}']").click()


def test_a_tap_on_the_text_edits_it_in_place(page, gh):
    open_review(page)
    jump(page, 1)
    assert button(page, "Edit").count() == 0, "no button stands in for the box"
    tap(page, "Edit the text")
    box = page.locator("#panel .rv-write textarea")
    assert box.input_value() == "The crystal is read out by a dense array of small sensors.", "starts from the text on offer"
    button(page, "Save").click()
    page.locator("#toast", has_text="Nothing changed").wait_for(timeout=5000)
    box.fill("The crystal is read out by a fine array of small sensors.")
    button(page, "Save").click()
    wait_commits(page, gh, 1)
    d = decisions(gh)["s-2"]
    assert (d["action"], d["after"]) == ("edit", "The crystal is read out by a fine array of small sensors.") and "reply" not in d
    assert decisions(gh)["s-4"] == DONE and decisions(gh)["zz-gone"] == OLD
    jump(page, 1)
    text = card(page).inner_text()
    assert "YOUR VERSION" in text.upper() and "fine array" in text and "Your version kept" in text
    assert page.locator("#panel .rv-dot.edit").count() == 1
    tap(page, "Edit the text")
    assert "fine array" in page.locator("#panel .rv-write textarea").input_value(), "an edit starts again from the last one"
    assert not page.errors


def test_the_text_and_the_reply_are_each_edited_by_a_tap(page, gh):
    open_review(page)
    jump(page, 1)
    tap(page, "Edit the text")
    box = page.locator("#panel .rv-write textarea")
    box.fill("The crystal is read out by a fine array of small sensors.")
    tap(page, "Write a reply")
    assert box.count() == 1 and box.input_value() == "", "one box is typed in at a time; a suggestion has no drafted reply"
    assert "fine array" in card(page).inner_text(), "the other box keeps what was typed"
    box.fill("Fine is closer than dense.")
    tap(page, "Edit the text")
    assert "fine array" in box.input_value() and "Fine is closer than dense." in card(page).inner_text()
    button(page, "Save").click()
    wait_commits(page, gh, 1)
    d = decisions(gh)["s-2"]
    assert (d["after"], d["reply"]) == ("The crystal is read out by a fine array of small sensors.", "Fine is closer than dense.")
    jump(page, 1)
    text = card(page).inner_text()
    assert "fine array" in text and "Fine is closer than dense." in text and "YOUR REPLY" in text.upper()
    assert not page.errors


def test_a_reply_alone_leaves_the_suggested_text(page, gh):
    open_review(page)
    jump(page, 1)
    tap(page, "Write a reply")
    page.locator("#panel .rv-write textarea").fill("Agreed, thanks.")
    button(page, "Save").click()
    wait_commits(page, gh, 1)
    d = decisions(gh)["s-2"]
    assert d["reply"] == "Agreed, thanks." and "after" not in d
    assert not page.errors


def test_cancel_drops_what_was_typed(page, gh):
    open_review(page)
    jump(page, 1)
    tap(page, "Edit the text")
    page.locator("#panel .rv-write textarea").fill("Something else.")
    button(page, "Cancel").click()
    assert "Something else." not in card(page).inner_text() and button(page, "Approve").count() == 1
    assert not gh.commits and not page.errors


def test_an_item_with_no_text_takes_a_reply_only(page, gh):
    open_review(page)
    jump(page, 2)   # a comment whose draft is a plan
    assert page.locator("#panel .rv-box[aria-label='Edit the text']").count() == 0
    tap(page, "Write a reply")
    assert page.locator("#panel .rv-write textarea").count() == 1
    assert not page.errors


def test_a_done_or_read_only_item_has_no_box_to_write_in(page, gh):
    open_review(page)
    jump(page, 3)   # done
    assert page.locator("#panel .rv-can").count() == 0
    assert not page.errors


def test_an_edit_saved_in_the_first_form_still_shows(page, gh):
    (gh.repos[STUDY]["main"] / DECISIONS).write_text(json.dumps({"s-2": {"action": "edit", "note": "", "of": "after", "text": "An older wording.", "at": OLD["at"], "by": "tester"}}))
    page.reload()
    open_review(page)
    jump(page, 1)
    assert "An older wording." in card(page).inner_text()
    assert not page.errors


def test_a_reply_saves_where_the_text_on_offer_is_empty(page, gh):
    """A fix that only deletes a sentence leaves nothing after it: that is no reason to refuse the reply."""
    its = items()
    its[2] = item("c-3", 1, "light spreads before it is detected", 0.55, "comment",
                  draft={"kind": "fix", "full": [["del", "Light spreads before it is detected at the far face."]], "reply": ""})
    (gh.repos[STUDY]["main"] / ITEMS).write_text(json.dumps({"paper": "paper", "built": "2026-12-20", "items": its}))
    page.reload()
    open_review(page)
    jump(page, 2)
    assert "nothing: the text is removed" in card(page).inner_text().lower()
    tap(page, "Write a reply")
    page.locator("#panel .rv-write textarea").fill("Agreed, removal is right.")
    button(page, "Save").click()
    wait_commits(page, gh, 1)
    d = decisions(gh)["c-3"]
    assert d["reply"] == "Agreed, removal is right." and "after" not in d
    assert not page.errors


def test_the_authors_version_keeps_its_marks_against_before(page, gh):
    """After an edit is saved, the card still shows what left Before and what the author's version adds."""
    (gh.repos[STUDY]["main"] / DECISIONS).write_text(json.dumps({"s-2": {"action": "edit", "note": "", "after": "The crystal is read out by a fine array of small detectors.", "at": OLD["at"], "by": "tester"}}))
    page.reload()
    open_review(page)
    jump(page, 1)
    parts = page.locator("#panel .rv-part")
    before, mine = parts.nth(0), parts.nth(1)
    assert "YOUR VERSION" in mine.inner_text().upper()
    assert mine.locator(".rv-ins").all_inner_texts() == ["fine", "detectors."], "added against Before, word by word"
    assert before.locator(".rv-del").all_inner_texts() == ["large", "sensors."], "what the author's version drops, not what the supervisor's did"
    assert mine.locator(".rv-del").count() == 0 and before.locator(".rv-ins").count() == 0
    assert not page.errors


def test_an_approval_survives_a_reload(page, gh):
    open_review(page)
    jump(page, 0)
    button(page, "Approve").click()
    wait_commits(page, gh, 1)
    page.reload()
    open_review(page)
    assert page.locator("#panel .ptab", has_text="Review").inner_text() == "Review · 3"
    jump(page, 0)
    assert "Approved" in card(page).inner_text()
    assert page.locator("#panel .rv-dot").nth(0).evaluate("e => e.classList.contains('approve')")
    assert not page.errors


def test_before_and_after_stand_one_under_the_other_in_full(page, gh):
    """In the panel the two texts are stacked at every width, each at the panel's full width: nothing is cut or paired off."""
    open_review(page)
    jump(page, 0)
    before, after, mid = (page.locator(sel).bounding_box() for sel in ("#panel .rv-box >> nth=0", "#panel .rv-box >> nth=1", "#panel .rv-mid"))
    assert after["y"] >= before["y"] + before["height"]
    assert abs(before["width"] - mid["width"]) <= 1 and abs(after["width"] - mid["width"]) <= 1
    assert [t.strip().upper() for t in page.locator("#panel .rv-lbl").all_inner_texts()][:2] == ["BEFORE", "AFTER · TAP TO EDIT"]


def test_a_redraw_keeps_the_focus_and_the_caret_in_the_box_being_typed_in(page, gh):
    make_long(page, gh)
    open_review(page)
    jump(page, 2)
    tap(page, "Write a reply")
    box = page.locator("#panel .rv-write textarea")
    box.fill("half a thought")
    box.evaluate("e => e.setSelectionRange(5, 6)")
    y = mid_y(page)
    page.wait_for_timeout(9000)   # the first poll records where the branch is
    gh.their_study_edit(STUDY, DECISIONS, lambda d: d.update({"s-1": {**OLD, "action": "approve"}}))
    page.wait_for_function("() => [...document.querySelectorAll('#panel .ptab')].some(t => t.textContent === 'Review · 3')", timeout=25000)
    assert box.input_value() == "half a thought"
    assert box.evaluate("e => e === document.activeElement && e.selectionStart === 5 && e.selectionEnd === 6")
    assert mid_y(page) == y
    assert not page.errors


def test_a_deploy_waits_only_while_something_is_written(page, gh):
    """live.js reloads the viewer after a deploy unless window.liveBusy() says the person is in the middle of something."""
    open_review(page)
    busy = lambda: page.evaluate("window.liveBusy()")
    jump(page, 1)
    assert busy() is False
    tap(page, "Write a reply")
    page.locator("#panel .rv-write textarea").fill("half a thought")
    assert busy() is True
    jump(page, 0)
    assert busy() is True, "the draft of another item is still held"
    jump(page, 1)
    button(page, "Cancel").click()
    assert busy() is False
    button(page, "Comment").click()
    page.locator("#panel textarea").fill("a note")
    assert busy() is True
    assert not page.errors


def press_in_view(page, name):
    """Press a box of the middle where it already shows: locator.click() would scroll it into view first."""
    box, area = page.locator(f"#panel .rv-box[aria-label='{name}']").bounding_box(), page.locator("#panel .rv-mid").bounding_box()
    top, bottom = max(box["y"], area["y"]), min(box["y"] + box["height"], area["y"] + area["height"])
    assert bottom - top > 4, f"the {name} box is in view"
    page.mouse.click(box["x"] + box["width"] / 2, (top + bottom) / 2)


def place_after_a_moment(page):
    page.wait_for_timeout(300)
    return mid_y(page)


@pytest.mark.parametrize("y", [150, 250])
def test_the_place_is_kept_when_a_comment_is_begun_and_left(page, gh, y):
    make_long(page, gh)
    open_review(page)
    jump(page, 0)
    scroll_mid(page, y)
    button(page, "Comment").click()
    assert place_after_a_moment(page) == y
    button(page, "Cancel").click()
    assert place_after_a_moment(page) == y
    assert not page.errors


def test_the_place_is_kept_when_the_after_box_is_tapped(page, gh):
    make_long(page, gh)
    open_review(page)
    jump(page, 0)
    scroll_mid(page, 607)
    press_in_view(page, "Edit the text")
    page.locator("#panel .rv-write textarea").wait_for()
    assert place_after_a_moment(page) == 607
    assert not page.errors


def test_the_place_is_kept_when_a_reply_is_begun_at_the_end(page, gh):
    make_long(page, gh)
    open_review(page)
    jump(page, 0)
    end = page.locator("#panel .rv-mid").evaluate("e => e.scrollHeight - e.clientHeight")
    scroll_mid(page, end)
    press_in_view(page, "Write a reply")
    page.locator("#panel .rv-write textarea").wait_for()
    assert place_after_a_moment(page) == end
    assert not page.errors


@pytest.mark.parametrize("left_by", ["dots", "tab", "save-fails", "save-succeeds"])
def test_on_touch_a_box_the_person_left_does_not_take_the_focus_back(browser, gh, left_by):
    """A focus that comes back by itself reopens a phone's keyboard."""
    page = open_page(browser, gh, touch=True)
    open_review(page)
    dot = lambda k: page.locator("#panel .rv-dot").nth(k)
    at = lambda k: page.wait_for_function(f"() => document.querySelector('#panel .rv-of').textContent.trim() === '{k + 1} of 5'", timeout=5000)
    k = 4 if left_by == "save-succeeds" else 1   # the last item stays on the card once saved
    dot(k).tap()
    at(k)
    page.locator("#panel .rv-box[aria-label='Write a reply']").tap()
    box = page.locator("#panel .rv-write textarea")
    box.fill("Agreed, thanks.")
    assert box.evaluate("e => e === document.activeElement")
    page.evaluate("() => { window.refocused = 0; document.addEventListener('focusin', (e) => { if (e.target.tagName === 'TEXTAREA') window.refocused++; }); }")
    if left_by == "dots":
        dot(2).tap()
        at(2)
        dot(1).tap()
        at(1)
    elif left_by == "tab":
        page.locator("#panel .ptab", has_text="Checks").tap()
        page.locator("#panel .checks").wait_for()
        page.locator("#panel .ptab", has_text="Review").tap()
        page.locator("#panel .rv").wait_for()
    else:
        if left_by == "save-fails":
            page.route("**/contents/**", lambda r: r.fulfill(status=500, body="{}") if r.request.method == "PUT" else r.fallback())
        button(page, "Save").tap()
        if left_by == "save-fails":
            page.locator("#toast", has_text="Not saved").wait_for(timeout=5000)
        else:
            wait_commits(page, gh, 1)
    page.wait_for_timeout(500)
    assert page.evaluate("window.refocused") == 0
    assert page.evaluate("document.activeElement.tagName") != "TEXTAREA"
    if left_by != "save-succeeds":
        assert box.input_value() == "Agreed, thanks.", "what was typed is kept"
    assert not page.errors


HOLD = """(() => {   // keeps back the PDF worker's page text while window.hold is set: the poll then waits between reading and redrawing
    const post = Worker.prototype.postMessage;
    window.held = [];
    Worker.prototype.postMessage = function (m, ...rest) {
        if (window.hold && m?.action === "GetTextContent") window.held.push(() => post.call(this, m, ...rest));
        else post.call(this, m, ...rest);
    };
})();"""


def test_save_on_an_item_a_poll_has_just_removed_says_not_saved(browser, gh):
    page = open_page(browser, gh, init=HOLD)
    open_review(page)
    jump(page, 1)
    tap(page, "Write a reply")
    page.locator("#panel .rv-write textarea").fill("Agreed, thanks.")
    page.wait_for_timeout(9000)   # the first poll records where the branch is
    page.evaluate("window.hold = true")
    gh.their_study_edit(STUDY, ITEMS, lambda d: d.update(items=[x for x in d["items"] if x["id"] != "s-2"]))
    page.wait_for_function("() => window.held.length > 0", timeout=25000)   # the list is read, the card not yet redrawn
    button(page, "Save").click()
    page.locator("#toast", has_text="Not saved").wait_for(timeout=5000)
    assert page.locator("#panel .rv-write textarea").input_value() == "Agreed, thanks."
    assert not gh.commits and not page.errors
