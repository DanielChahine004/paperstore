"""The review card on its own (docs/review-card.js), mounted by docs/review-card-demo.html with made-up
data: what a host other than the viewer relies on. The viewer's own use of it is tests/test_review.py.

    uv run pytest tests/test_review_card.py
"""
import re
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")

DOCS = Path(__file__).resolve().parents[1] / "docs"
CARD = DOCS / "review-card.js"
DEMO = (DOCS / "review-card-demo.html").as_uri()


@pytest.fixture(scope="module")
def browser() -> "pw.Browser":
    """One headless Chromium for the file."""
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_demo(browser: "pw.Browser", item: str = "a", width: int = 390, height: int = 844) -> "pw.Page":
    """The demo page on one of its items, at a screen size in CSS pixels; page errors and requests are collected on it."""
    ctx = browser.new_context(viewport={"width": width, "height": height})
    pg = ctx.new_page()
    pg.errors, pg.asked = [], []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("request", lambda r: pg.asked.append(r.url))
    pg.goto(f"{DEMO}?item={item}")
    pg.locator(".rv .rv-of").wait_for(timeout=10000)
    return pg


@pytest.fixture
def page(browser: "pw.Browser") -> "pw.Page":
    """The demo page on a 390 px phone."""
    return open_demo(browser)


def go(page: "pw.Page", k: int) -> None:
    """Tap the dot of item k (from 0) and wait until the card shows it."""
    page.locator(".rv-dot").nth(k).click()
    page.wait_for_function(f"() => document.querySelector('.rv-of').textContent.trim() === '{k + 1} of 3'", timeout=5000)


def button(page: "pw.Page", name: str) -> "pw.Locator":
    """The card's button with this label."""
    return page.locator(".rv-acts button", has_text=name)


def labels(page: "pw.Page") -> list[str]:
    """The labels above the card's boxes, as shown (upper case)."""
    return [t.strip().upper() for t in page.locator(".rv-lbl").all_inner_texts()]


def calls(page: "pw.Page") -> list[list]:
    """Every call the card made to the demo's host so far: [function name, arguments...]."""
    return page.evaluate("demo.calls")


def no_sideways(page: "pw.Page") -> bool:
    """True when neither the page nor any element of the card is wider than its box."""
    return page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth
        && [...document.querySelectorAll('.rv, .rv *')].every(e => e.scrollWidth <= e.clientWidth + 1 || getComputedStyle(e).display === 'inline')""")


# ---- what the file is -----------------------------------------------------------------------------

def test_the_file_reaches_for_nothing_and_names_no_one():
    """Display and input only: nothing in the file can fetch, post or store, and it names no host."""
    text = CARD.read_text()
    for word in ("fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "localStorage", "sessionStorage", "indexedDB",
                 ".cookie", "http://", "https://", "url(", "@import", "@font-face", "<img", "new Image"):
        assert word not in text, f"review-card.js holds {word!r}"
    for name in ("paperstore", "paper store", "overleaf", "github", "pull request", "dashboard", "study"):
        assert name not in text.lower(), f"review-card.js names {name!r}"
    assert not re.search(r"^\s*(import|export)\b", text, re.M), "one plain script: a page or a module can load it"


def test_the_version_line_can_be_pinned():
    text = CARD.read_text()
    line = re.findall(r"^ \* review-card version: (\d+\.\d+\.\d+)$", text, re.M)
    assert len(line) == 1, "one version line in the header comment"
    assert re.search(rf'^const VERSION = "{re.escape(line[0])}";$', text, re.M), "the header's version is the one the card reports"


def test_every_style_sits_under_the_one_prefix(page):
    bad = page.evaluate("""() => {
        const out = [], walk = (rules) => { for (const r of rules) {
            if (r.cssRules && r.cssRules.length && !r.selectorText) walk(r.cssRules);
            else if (r.selectorText) for (const s of r.selectorText.split(',')) if (!/^(\\.rv|:where\\(\\.rv\\))(?![\\w-])/.test(s.trim())) out.push(s.trim());
        } };
        walk(document.getElementById('rv-card-styles').sheet.cssRules);
        return out;
    }""")
    assert bad == [], "a selector that could touch the host's page"
    assert page.evaluate("document.querySelectorAll('#rv-card-styles').length") == 1
    assert page.evaluate("ReviewCard.version") == re.search(r"review-card version: (\S+)", CARD.read_text()).group(1)


def test_the_page_asks_for_nothing_outside(page):
    go(page, 1)
    page.locator(".rv-fold summary").click()
    button(page, "Approve").click()
    assert all(u.startswith("file:") and u.split("?")[0].endswith(("review-card-demo.html", "review-card.js")) for u in page.asked), page.asked
    assert page.evaluate("localStorage.length + sessionStorage.length + document.cookie.length") == 0
    assert not page.errors


# ---- the three kinds of a review of changes, as options of one card --------------------------------

def test_words_to_the_person_get_an_empty_box_and_never_a_draft(page):
    assert labels(page) == ["ROBIN WROTE", "IN SHORT", "YOUR REPLY, IN YOUR OWN WORDS"]
    boxes = page.locator(".rv-box")
    assert "worth learning to spot" in boxes.nth(0).inner_text(), "the other person's words in full"
    assert boxes.nth(2).inner_text().strip() == "Tap to write your reply. Nothing is drafted for you."
    boxes.nth(2).click()
    box = page.locator(".rv-write textarea")
    assert box.input_value() == "" and box.evaluate("e => e === document.activeElement")
    button(page, "Use my reply").click()   # needs a reply: the host says no, and the box stays
    assert page.locator(".rv-write textarea").count() == 1 and page.evaluate("demo.D.a") is None
    box.fill("Thanks, I see it now.")
    button(page, "Use my reply").click()
    assert page.evaluate("demo.D.a") == {"action": "approve", "text": "Thanks, I see it now."}
    assert page.locator(".rv-box").nth(2).inner_text().strip() == "Thanks, I see it now." and page.locator("textarea").count() == 0
    button(page, "No reply needed").click()
    assert calls(page)[-1] == ["decide", "a", "no_reply"]
    assert not page.errors


def test_a_requested_change_shows_comment_before_and_after_and_the_drafted_reply(page):
    go(page, 1)
    assert labels(page)[:3] == ["ROBIN ASKED", "BEFORE", "AFTER"]
    before, after = (page.locator(".rv-row").first.locator(".rv-box").nth(k).bounding_box() for k in (0, 1))
    assert abs(before["y"] - after["y"]) < 1 and after["x"] >= before["x"] + before["width"], "Before and After side by side at 390 px"
    assert abs(before["height"] - after["height"]) < 1
    code = page.locator(".rv-fold .rv-box")
    assert not code.first.is_visible(), "the code is behind one tap"
    page.locator(".rv-fold summary").click()
    assert code.count() == 2 and "is_painted" in code.nth(1).inner_text()
    reply = page.locator(".rv-box.rv-can")
    assert reply.inner_text().strip().startswith("Done: the check is gone") and reply.inner_text().strip().endswith("Posted by an assistant for the author")
    assert no_sideways(page)
    assert not page.errors


def test_our_own_change_shows_why_and_the_text(page):
    go(page, 2)
    assert labels(page) == ["WHY", "NEW LINE IN THE DESCRIPTION · TAP TO EDIT"]
    assert "Painted metal surfaces used to load" in page.locator(".rv-box").first.inner_text()
    assert page.locator(".rv-title").inner_text() == "Tell users that painted metal is now refused"
    assert not page.errors


def test_the_footer_is_shown_and_cannot_be_edited(page):
    go(page, 2)
    page.locator(".rv-box.rv-can").click()
    box = page.locator(".rv-write textarea")
    assert "Posted by an assistant" not in box.input_value(), "the footer is not part of the text to edit"
    assert page.locator(".rv-write .rv-foot").inner_text() == "Posted by an assistant for the author"
    box.fill("The model now refuses paint on metal.")
    button(page, "Save").click()
    assert calls(page)[-1] == ["edit", "c", {"text": "The model now refuses paint on metal."}]
    shown = page.locator(".rv-box.rv-can")
    assert shown.locator(".rv-foot").inner_text() == "Posted by an assistant for the author", "the footer stays on an edited draft"
    assert shown.locator(".rv-ins").count() >= 1, "the person's version is marked against the draft, word by word"
    assert "YOUR VERSION" in " ".join(labels(page))
    assert not page.errors


def test_an_empty_text_is_passed_on_and_says_so(page):
    go(page, 2)
    page.locator(".rv-box.rv-can").click()
    page.locator(".rv-write textarea").fill("   ")
    button(page, "Save").click()
    assert calls(page)[-1] == ["edit", "c", {"text": ""}], "trimmed, and not refused by the card"
    assert page.locator(".rv-box.rv-can.rv-none").inner_text().strip().startswith("Nothing: this text is not posted")
    assert not page.errors


# ---- every choice goes through the host's functions -------------------------------------------------

def test_a_button_tells_the_host(page):
    go(page, 1)
    button(page, "Approve").click()
    assert calls(page)[-2:] == [["go", "b"], ["decide", "b", "approve"]]
    assert page.locator(".rv-of").inner_text() == "3 of 3", "the demo's host moves on; the card only shows what it is handed"
    assert page.locator(".rv-dot").nth(1).evaluate("e => e.classList.contains('approve')")
    page.locator(".rv-step[aria-label='Previous item']").click()
    assert calls(page)[-1] == ["go", "b"] and "Approved" in page.locator(".rv-state").inner_text()


def test_asking_for_a_change_needs_a_note(page):
    go(page, 1)
    button(page, "Ask for a change").click()
    note = page.locator(".rv textarea")
    assert note.count() == 1 and note.evaluate("e => e === document.activeElement")
    assert page.locator(".rv-can").count() == 0, "no box invites a tap while the note is written"
    n = len(calls(page))
    button(page, "Save").click()
    assert len(calls(page)) == n and "Say what should change" in page.locator(".rv-state").inner_text(), "no say(): the card shows the message itself"
    note.fill("Name the helper differently.")
    assert page.locator(".rv-state").count() == 0 or "Say what" not in page.locator(".rv-state").first.inner_text()
    button(page, "Save").click()
    assert calls(page)[-1] == ["ask", "b", "Name the helper differently.", "change"]
    assert "Name the helper differently." in page.locator(".rv-mid").inner_text() and page.locator(".rv textarea").count() == 0
    assert page.locator(".rv-dot.change").count() == 1
    assert not page.errors


def test_cancel_drops_what_was_typed_and_tells_no_one(page):
    go(page, 2)
    n = len(calls(page))
    page.locator(".rv-box.rv-can").click()
    page.locator(".rv-write textarea").fill("Something else.")
    button(page, "Cancel").click()
    assert len(calls(page)) == n and "Something else." not in page.locator(".rv").inner_text() and button(page, "Approve").count() == 1


def test_a_refusal_or_a_failure_keeps_what_was_typed(page):
    """edit() answering false, or a promise that rejects, leaves the box and its words; the buttons wait meanwhile."""
    page.evaluate("""() => { window.gate = {}; const c = ReviewCard.create({ on: { edit: () => new Promise((ok, no) => Object.assign(gate, { ok, no })) } });
        c.update({ steps: [], item: { id: 'z', parts: [{ label: 'Text', text: 'one', edit: { key: 't', value: 'one' } }] } });
        document.getElementById('host').replaceChildren(c.el); window.c = c; window.addEventListener('unhandledrejection', (e) => { window.seen = String(e.reason); e.preventDefault(); }); }""")
    page.locator(".rv-box.rv-can").click()
    page.locator(".rv-write textarea").fill("two")
    button(page, "Save").click()
    assert page.locator(".rv-acts button:disabled").count() == 2 and "Saving" in page.locator(".rv-acts").inner_text()
    page.evaluate("gate.no(new Error('the server said no'))")
    page.wait_for_function("() => !document.querySelector('.rv-acts button:disabled')")
    assert page.locator(".rv-write textarea").input_value() == "two" and page.evaluate("c.mode('z')") == "boxes"
    assert "the server said no" in page.evaluate("window.seen"), "the failure is not swallowed"
    button(page, "Save").click()
    page.evaluate("gate.ok(false)")
    page.wait_for_function("() => !document.querySelector('.rv-acts button:disabled')")
    assert page.locator(".rv-write textarea").input_value() == "two"
    button(page, "Save").click()
    page.evaluate("gate.ok()")
    page.wait_for_function("() => !document.querySelector('.rv textarea')")
    assert page.evaluate("c.mode('z')") == ""


# ---- a host that redraws every few seconds -----------------------------------------------------------

def typing(page: "pw.Page") -> None:
    """In the middle of a long reply on the second item, scrolled, caret in the middle of the words."""
    go(page, 1)
    page.locator(".rv-fold summary").click()
    page.locator(".rv-box.rv-can").click()
    box = page.locator(".rv-write textarea")
    box.fill("half a thought, not yet finished")
    box.evaluate("e => e.setSelectionRange(5, 9)")
    page.locator(".rv-mid").evaluate("e => new Promise(r => { e.scrollTop = 120; requestAnimationFrame(() => requestAnimationFrame(r)); })")
    assert page.locator(".rv-mid").evaluate("e => e.scrollTop") == 120
    page.evaluate("() => { for (const e of document.querySelectorAll('.rv, .rv *')) e.seen = true; }")


def where(page: "pw.Page") -> dict:
    """What a redraw must keep: the typed words, the focus, the caret, the middle's scroll and the open fold."""
    return page.evaluate("""() => { const t = document.querySelector('.rv-write textarea'); return { value: t.value, focus: t === document.activeElement,
        caret: [t.selectionStart, t.selectionEnd], y: document.querySelector('.rv-mid').scrollTop, open: document.querySelector('.rv-fold').open }; }""")


HERE = {"value": "half a thought, not yet finished", "focus": True, "caret": [5, 9], "y": 120, "open": True}


def test_the_same_data_again_touches_nothing(page):
    typing(page)
    page.evaluate("() => { demo.render(); demo.render(); }")
    page.wait_for_timeout(2500)   # and the demo's own redraw, every two seconds
    assert page.evaluate("[...document.querySelectorAll('.rv, .rv *')].every(e => e.seen)"), "no element was built again"
    assert where(page) == HERE
    assert not page.errors


def test_a_host_that_takes_the_card_off_and_puts_it_back(page):
    typing(page)
    page.evaluate("demo.remount()")
    page.wait_for_timeout(100)
    assert where(page) == HERE, "the words, the focus, the caret, the scroll and the open fold"
    assert not page.errors


def test_other_data_changing_keeps_the_typing(page):
    typing(page)
    page.evaluate("() => { demo.D.c = { action: 'approve' }; demo.render(); }")   # someone decided another item meanwhile
    assert page.locator(".rv-dot.approve").count() == 1
    assert where(page) == HERE
    page.evaluate("() => { demo.ITEMS[1].comment += ' And rename it.'; demo.render(); }")   # this item's own text changed under the typing
    assert "And rename it." in page.locator(".rv-mid").inner_text()
    page.wait_for_timeout(100)
    assert where(page) == HERE
    assert not page.errors


@pytest.mark.parametrize("width,height", [(390, 844), (320, 568), (1280, 800)])
def test_nothing_scrolls_sideways(browser, width, height):
    page = open_demo(browser, width=width, height=height)
    for k in range(3):
        go(page, k)
        for fold in page.locator(".rv-fold summary").all():
            fold.click()
        assert no_sideways(page), f"item {k + 1} at {width} px"
        nav = page.locator(".rv-nav").bounding_box()
        assert nav["y"] + nav["height"] <= height + 0.5, "the buttons and the dots stay on screen; the middle scrolls"
        page.locator(".rv-box.rv-can").click()
        assert no_sideways(page), f"item {k + 1} at {width} px, writing"
        button(page, "Cancel").click()
    go(page, 1)
    if width >= 900:
        a, b = (page.locator(".rv-fold .rv-box").nth(k).bounding_box() for k in (0, 1))
        assert abs(a["y"] - b["y"]) < 1, "with room, the code stands side by side"
    else:
        a, b = (page.locator(".rv-fold .rv-box").nth(k).bounding_box() for k in (0, 1))
        assert b["y"] >= a["y"] + a["height"], "on a phone, the code after stands under the code before"
    assert not page.errors
