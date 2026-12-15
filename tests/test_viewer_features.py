"""Every viewer feature in a headless phone-sized browser against tests/fake_github.py.

    uv run pytest tests/test_viewer_features.py
"""
import pytest

pw = pytest.importorskip("playwright.sync_api")

from test_viewer import KEY, click_status, gh, notes, open_claim, page, unchecked  # noqa: E402,F401  (fixtures too)


def wait_for(page, cond, ms=10000):
    for _ in range(ms // 100):
        if cond():
            return True
        page.wait_for_timeout(100)
    return cond()


def test_library_search_and_claims_filter(page, gh):
    page.goto(gh.url)
    page.locator(".card").first.wait_for(timeout=30000)
    page.locator(".search input").fill("no such paper anywhere")
    assert wait_for(page, lambda: page.locator(".card").count() == 0)
    page.locator(".search input").fill("monte carlo")
    assert wait_for(page, lambda: page.locator(".card").count() == 1)
    page.goto(gh.url + "#/claims")
    rows = page.locator("#main .claim")   # on a phone the claims page is cards, not a table
    rows.first.wait_for(timeout=30000)
    assert rows.count() == len(notes(gh))
    page.locator(".filters select").nth(1).select_option("verified")
    verified = sum(1 for n in notes(gh).values() if n.get("status") == "verified")
    assert wait_for(page, lambda: rows.count() == verified)
    assert not page.errors


def test_find_in_paper(page, gh):
    open_claim(page, gh, unchecked(gh))
    page.get_by_role("button", name="Find in paper").click()
    box = page.get_by_placeholder("Find in paper")
    box.fill("sensitivity")
    box.press("Enter")
    assert wait_for(page, lambda: "/" in page.locator(".findbox .n").inner_text())
    assert wait_for(page, lambda: page.locator(".findhit").count() > 0)
    assert not page.errors


SELECT = """(re) => {
    const s = [...document.querySelectorAll(".page[data-n='1'] .textLayer span")].find((x) => new RegExp(re).test(x.textContent));
    const r = document.createRange(); r.selectNodeContents(s);
    getSelection().removeAllRanges(); getSelection().addRange(r);
    return s.textContent; }"""


def test_new_claim_from_selected_text(page, gh):
    open_claim(page, gh, unchecked(gh))
    page.locator(".page[data-n='1'] .textLayer span").first.wait_for(timeout=30000)
    page.evaluate(SELECT, "NECR peaks were")
    page.locator("#pop button", has_text="Claim").click()
    page.locator("#composer textarea").fill("a note from the test")
    page.locator("#composer button", has_text="Save").click()
    assert wait_for(page, lambda: len(gh.commits) == 1)
    new = [n for n in notes(gh).values() if n.get("note") == "a note from the test"]
    assert len(new) == 1 and new[0]["kind"] == "quote" and "NECR peaks were" in new[0]["quote"]["exact"]
    assert wait_for(page, lambda: page.locator(f".claim[data-id='{new[0]['id']}']").count() == 1)   # shows in the panel
    assert not page.errors


def test_box_a_figure(page, gh):
    open_claim(page, gh, unchecked(gh))
    page.get_by_role("button", name="Box a figure or table (B)").click()
    b = page.locator(".page[data-n='1']").bounding_box()
    top = max(b["y"], 60) + 20   # page 1 may be scrolled partly above the bar
    page.mouse.move(b["x"] + 40, top)
    page.mouse.down()
    page.mouse.move(b["x"] + 160, top + 80, steps=5)
    page.mouse.up()
    page.locator("#composer textarea").fill("a box from the test")
    page.locator("#composer button", has_text="Save").click()
    assert wait_for(page, lambda: len(gh.commits) == 1)
    new = [n for n in notes(gh).values() if n.get("note") == "a box from the test"]
    assert len(new) == 1 and new[0]["kind"] == "area" and new[0]["page"] == 1
    x0, y0, x1, y1 = new[0]["rects"][0]
    assert 0 < x0 < x1 < 1 and 0 < y0 < y1 < 1
    assert not page.errors


def test_edit_note_and_tags(page, gh):
    nid = unchecked(gh)
    open_claim(page, gh, nid)
    card = page.locator(f".claim[data-id='{nid}']")
    card.get_by_role("button", name="Edit note and tags").click()
    card.locator("textarea").fill("edited by the test")
    card.locator(".edit input").fill("one two")
    card.locator(".edit button", has_text="Save").click()
    assert wait_for(page, lambda: notes(gh)[nid].get("note") == "edited by the test")
    assert notes(gh)[nid]["tags"] == ["one", "two"]
    assert wait_for(page, lambda: "edited by the test" in page.locator(f".claim[data-id='{nid}'] .note").inner_text())
    assert not page.errors


def test_delete_claim(page, gh):
    nid = unchecked(gh)
    open_claim(page, gh, nid)
    page.once("dialog", lambda d: d.accept())
    page.locator(f".claim[data-id='{nid}']").get_by_role("button", name="Delete").click()
    assert wait_for(page, lambda: nid not in notes(gh))
    assert wait_for(page, lambda: page.locator(f".claim[data-id='{nid}']").count() == 0)
    assert not page.errors


def test_copy_link(page, gh):
    nid = unchecked(gh)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=gh.url.rstrip("/"))
    open_claim(page, gh, nid)
    page.locator(f".claim[data-id='{nid}']").get_by_role("button", name="Copy a link to this claim").click()
    assert wait_for(page, lambda: page.evaluate("navigator.clipboard.readText()").endswith(f"#/{KEY}/{nid}"))


def test_save_retries_when_someone_else_saved_first(page, gh):
    nid = unchecked(gh)
    open_claim(page, gh, nid)
    gh.conflicts = 1
    click_status(page, nid, "Disputed")
    assert wait_for(page, lambda: notes(gh)[nid].get("status") == "disputed")
    assert gh.conflicts == 0 and len(gh.commits) == 1
    assert not page.errors


def test_read_only_collaborator_sees_no_edit_controls(page, gh):
    gh.push = False
    nid = unchecked(gh)
    page.goto(f"{gh.url}#/{KEY}/{nid}")
    page.locator(f".claim[data-id='{nid}']").wait_for(timeout=30000)
    assert page.locator(".seg[aria-label=Status]").count() == 0
    assert page.get_by_role("button", name="Box a figure or table (B)").count() == 0
    assert page.locator(f".claim[data-id='{nid}']").get_by_role("button", name="Copy a link to this claim").count() == 1


def test_signed_out_shows_sign_in(page, gh):
    gh.signed_out = True
    page.goto(gh.url)
    page.get_by_text("Sign in with a code").wait_for(timeout=30000)
    assert page.evaluate("localStorage.getItem('ps.token')") is None


def test_demo_opens_without_sign_in(gh):
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(gh.url + "?demo#/")
        pg.locator(".card").first.wait_for(timeout=30000)
        assert pg.locator(".card").count() == 1
        b.close()


def test_phone_panel_closes_and_reopens(page, gh):
    open_claim(page, gh, unchecked(gh))
    page.locator("#panel").get_by_role("button", name="Close").click()
    assert page.locator("#panel").is_hidden()
    page.get_by_role("button", name="Claims and details").click()
    assert page.locator("#panel").is_visible()


def test_theme_button_cycles_and_is_remembered(page, gh):
    page.goto(gh.url)
    page.locator(".card").first.wait_for(timeout=30000)
    root = lambda: page.evaluate("[document.documentElement.dataset.theme || '', document.documentElement.dataset.pages || '']")
    bg = lambda: page.evaluate("getComputedStyle(document.body).backgroundColor")
    light_bg = bg()
    assert root() == ["", ""]
    seen = []
    for _ in range(4):
        page.locator(".themebtn").click()
        seen.append(root())
    assert seen == [["dark", ""], ["dark", "original"], ["light", ""], ["", ""]]
    page.locator(".themebtn").click()   # dark, then reload: kept, and set before the app runs
    dark_bg = bg()
    page.reload()
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.locator(".card").first.wait_for(timeout=30000)
    assert bg() == dark_bg != light_bg


def test_dark_mode_dims_pages_and_quotes_read_as_quotes(gh):
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(color_scheme="dark", viewport={"width": 390, "height": 844})
        ctx.add_init_script("localStorage.setItem('ps.token', 'fake')")
        pg = ctx.new_page()
        pg.goto(f"{gh.url}#/{KEY}/{next(iter(notes(gh)))}")
        pg.locator(".page canvas").first.wait_for(timeout=30000)
        assert "invert" in pg.evaluate("getComputedStyle(document.querySelector('.page canvas')).filter")
        q = pg.locator(".claim:not(.area) blockquote").first
        q.wait_for(timeout=30000)
        assert q.evaluate("(e) => getComputedStyle(e).fontStyle") == "italic"
        assert q.evaluate("(e) => getComputedStyle(e, '::before').content") == '"“"'
        assert pg.locator(".claim .note").first.evaluate("(e) => getComputedStyle(e, '::before').content") == '"Note"'
        b.close()


def test_quote_link_opens_page_and_highlights_it(page, gh):
    # #/<Key>/p<page>/<quote>: a link from elsewhere (the explainer videos' sources), across a line-end hyphen
    q = "the University of Pennsylvania, resulted in the first TB-PET systems"
    page.goto(f"{gh.url}#/{KEY}/p2/" + __import__("urllib.parse").parse.quote(q, safe=""))
    assert wait_for(page, lambda: page.locator(".page[data-n='2'] .hl.quote").count() >= 2, 30000)
    box = page.locator(".page[data-n='2'] .hl.quote").first.bounding_box()
    assert box and box["width"] > 20 and box["height"] > 5
    assert page.evaluate("Math.abs(document.querySelector(\".page[data-n='2'] .hl.quote\").getBoundingClientRect().top) < innerHeight")
    page.goto(f"{gh.url}#/{KEY}/p3/" + __import__("urllib.parse").parse.quote(q, safe=""))
    assert wait_for(page, lambda: page.locator(".hl.quote").count() == 0)
    assert not page.errors


def test_quote_link_survives_sign_in(page, gh):
    # a signed-out reader is sent to GitHub with the route as `then`; the helper returns #token=...&then=<route>
    from urllib.parse import quote, urlencode
    q = "the University of Pennsylvania, resulted in the first TB-PET systems"
    route = f"/{KEY}/p2/" + quote(q, safe="")
    page.goto(f"{gh.url}#" + urlencode({"token": "t", "refresh": "", "expires_in": "0", "then": route}))
    assert wait_for(page, lambda: page.locator(".page[data-n='2'] .hl.quote").count() >= 2, 30000)
    assert page.evaluate("location.hash") == "#" + route
    assert not page.errors


def desktop(gh):
    """A desktop-sized page: (playwright, browser, page)."""
    p = pw.sync_playwright().start()
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_init_script("localStorage.setItem('ps.token', 'fake')")
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    return p, browser, pg


def page_width(page):
    return page.evaluate("document.querySelector('#sheet .page:not(.skeleton)').getBoundingClientRect().width")


def open_paper(page, gh):
    page.goto(f"{gh.url}#/{KEY}")
    page.locator(".page canvas").first.wait_for(timeout=30000)


def test_a_paper_opens_as_wide_as_the_screen(page, gh):
    open_paper(page, gh)
    assert abs(page_width(page) - (390 - 4)) < 1                      # a phone: the whole width
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    assert not page.errors


def test_on_a_desktop_the_pages_take_the_room_beside_the_panel(gh):
    p, browser, pg = desktop(gh)
    try:
        open_paper(pg, gh)
        assert abs(page_width(pg) - (1280 - 380 - 48)) < 1
        pg.locator("button[aria-label^='Claims and details']").click()
        assert wait_for(pg, lambda: abs(page_width(pg) - (1280 - 48)) < 1)   # the panel closed: the pages take its room
        assert not pg.errors
    finally:
        browser.close(); p.stop()


def test_zoom_buttons_keys_and_fit(gh):
    p, browser, pg = desktop(gh)
    try:
        open_paper(pg, gh)
        fit = page_width(pg)
        pg.locator("button[aria-label^='Zoom in']").click()
        assert wait_for(pg, lambda: abs(page_width(pg) - fit * 1.15) < 2)
        pg.keyboard.press("-")
        pg.keyboard.press("-")
        assert wait_for(pg, lambda: abs(page_width(pg) - fit / 1.15) < 2)
        pg.keyboard.press("0")                                        # back to the width of the screen
        assert wait_for(pg, lambda: abs(page_width(pg) - fit) < 1)
        pg.keyboard.press("0")                                        # from there, the whole page on the screen
        assert wait_for(pg, lambda: pg.evaluate("document.querySelector('#sheet .page').getBoundingClientRect().height") <= 800 - 52)
        pg.locator(".page canvas").first.wait_for(timeout=10000)      # and drawn again at that size
        pg.reload()                                                   # a zoom is for one reading: the paper opens at the width again
        pg.locator(".page canvas").first.wait_for(timeout=30000)
        assert abs(page_width(pg) - fit) < 1
        assert not pg.errors
    finally:
        browser.close(); p.stop()


def test_a_paper_reopens_where_it_was_left(page, gh):
    open_paper(page, gh)
    page.evaluate("scrollTo(0, document.querySelector('.page[data-n=\"5\"]').offsetTop + 100)")
    assert wait_for(page, lambda: (page.evaluate("localStorage.getItem('ps.pos')") or "").find("[5,") > 0)
    page.goto(gh.url + "#/")
    page.locator(".card").first.wait_for(timeout=30000)
    open_paper(page, gh)
    assert wait_for(page, lambda: abs(page.evaluate("scrollY - document.querySelector('.page[data-n=\"5\"]').offsetTop") - 100) < 80)
    nid = unchecked(gh)                                               # a link to a claim still goes to the claim
    open_claim(page, gh, nid)
    target = notes(gh)[nid]["page"]
    assert wait_for(page, lambda: page.evaluate("document.querySelector('.hl.sel')?.closest('.page').dataset.n") == str(target))
    assert not page.errors


def test_far_pages_give_their_drawing_back(page, gh):
    open_paper(page, gh)
    page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    assert wait_for(page, lambda: page.evaluate("!document.querySelector('.page[data-n=\"1\"] canvas') && !!document.querySelector('.page:last-child canvas')"))
    page.evaluate("scrollTo(0, 0)")
    page.locator(".page[data-n='1'] canvas").wait_for(timeout=10000)   # and it is drawn again on return
    assert not page.errors


def test_the_papers_own_links_and_outline(gh):
    p, browser, pg = desktop(gh)
    try:
        open_paper(pg, gh)
        pg.locator(".plink").first.wait_for(state="attached", timeout=10000)
        link = pg.locator(".plink:not([href])").first
        link.scroll_into_view_if_needed()
        y = pg.evaluate("scrollY")
        link.click()                                                  # a citation: to its reference, with a way back
        pg.locator("#backto").wait_for(timeout=5000)
        assert wait_for(pg, lambda: pg.evaluate("scrollY") > y + 500)
        pg.locator("#backto").click()
        assert wait_for(pg, lambda: abs(pg.evaluate("scrollY") - y) < 5)
        pg.locator("#panel .ptab", has_text="Contents").click()
        pg.locator("#panel button.toc", has_text="References").click()   # a section in the PDF's outline
        assert wait_for(pg, lambda: pg.evaluate("scrollY") > y + 2000)
        assert not pg.errors
    finally:
        browser.close(); p.stop()


# ---- someone else's edit arriving while this page is in use ----

NOTES = f"annotations/{KEY}.json"


def arrives(page, gh, nid, text):
    """Someone else sets the note of claim nid; the page is asked to look now rather than in 8 s."""
    page.wait_for_function("performance.getEntriesByType('resource').some((r) => r.name.endsWith('/commits/main'))")
    page.wait_for_timeout(300)

    def change(d):
        next(n for n in d["annotations"] if n["id"] == nid)["note"] = text
    gh.their_edit(NOTES, change)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


def test_a_note_being_typed_survives_someone_elses_edit(page, gh):
    nid = unchecked(gh)
    other = next(i for i in notes(gh) if i != nid)
    open_claim(page, gh, nid)
    card = page.locator(f".claim[data-id='{nid}']")
    card.get_by_role("button", name="Edit note and tags").click()
    box = card.locator("textarea")
    box.fill("half a though")
    arrives(page, gh, other, "their note")
    page.locator(f".claim[data-id='{other}'] .note", has_text="their note").wait_for(timeout=20000)
    assert box.input_value() == "half a though"
    page.keyboard.type("t")                                           # still focused, the caret where it was
    assert box.input_value() == "half a thought"
    assert page.evaluate("liveBusy()")                                # and a new version of the viewer waits for it
    card.locator(".edit button", has_text="Save").click()
    assert wait_for(page, lambda: notes(gh)[nid].get("note") == "half a thought")
    assert notes(gh)[other]["note"] == "their note"
    assert page.locator(".edit").count() == 0
    assert not page.errors


@pytest.mark.parametrize("where", ["library", "claims"])
def test_the_search_box_keeps_its_focus_when_someone_else_edits(page, gh, where):
    page.goto(f"{gh.url}#/{where}")
    page.locator(".card, #main .claim").first.wait_for(timeout=30000)
    q = page.locator(".search input")
    q.click()
    page.keyboard.type("e")
    page.evaluate("document.querySelector('.search').dataset.old = 1")
    arrives(page, gh, unchecked(gh), "their note")
    page.wait_for_function("!document.querySelector('.search').dataset.old", timeout=20000)   # redrawn
    page.keyboard.type("n")
    assert q.input_value() == "en"
    assert not page.errors


def test_the_claims_page_names_each_status(page, gh):
    page.goto(gh.url + "#/claims")
    page.locator("#main .claim").first.wait_for(timeout=30000)
    for nid, n in notes(gh).items():
        assert page.locator(f"#main .claim[data-id='{nid}'] .st").inner_text().lower() == (n.get("status") or "unchecked")
    assert not page.errors
