"""One test or more for each fault the third independent review found. Every paper is made up."""
import pymupdf
import pytest

from fake_library import PUBLISHER, SUFFIX
from paperstore import library, pdf, records, signin
from paperstore.store import Store
from test_library import (DOI, NAMED_LOGIN, PAPER, RECORD, REWRITE, a_pdf, configure, home, lib,  # noqa: F401
                          pauses, run, saved, store, web)
from test_library_faults import oa, server  # noqa: F401
from test_library_review2 import answers, site  # noqa: F401

OIL = "Petroleum prices in 3D\nOptics Letters, Erratum list"
LONG = "Timing resolution of invented monolithic crystals with side readout"


def problem(tmp_path, title, *pages):
    """What the check of a fetched file says of these pages (lines of text) against an entry titled so."""
    with pymupdf.open() as doc:
        for text in pages:
            page = doc.new_page()
            font = pymupdf.Font("cjk")                      # holds Latin and Cyrillic
            writer = pymupdf.TextWriter(page.rect)
            for i, line in enumerate(text.split("\n")):
                writer.append((40, 60 + 16 * i), line, font=font, fontsize=8)
            writer.write_text(page)
        path = tmp_path / "x.pdf"
        doc.save(path)
    entry = records.make_entry("Roe2026", {**RECORD, "title": title})
    return pdf.identity_problem(path, entry, tmp_path / "cache", fetched=True)


# ---- blocking: too little to compare is never a pass ------------------------------------------

@pytest.mark.parametrize("title", ["Моделирование 3D кристаллов", "Optics", "Erratum", "3D", "", "∑∫"])
def test_a_paper_on_petroleum_is_not_filed_for_a_thin_title(tmp_path, title):
    assert problem(tmp_path, title, OIL)


@pytest.mark.parametrize("title", ["Optics", "Erratum", "Моделирование 3D кристаллов"])
def test_the_petroleum_paper_is_refused_by_add(home, lib, web, pauses, store, capsys, monkeypatch, title):
    configure(home, lib)
    monkeypatch.setattr(records, "fetch", lambda doi: {**RECORD, "title": title})
    lib.pdf = (200, a_pdf(OIL))
    assert run(store, capsys, "add", DOI, "--library")[0] == 78
    assert saved(store) == {"references.bib": b""}


@pytest.mark.parametrize("title, page", [
    (LONG + ", Part I", LONG + ", Part II\nA. Roe"),
    (LONG, "Comment on " + LONG),
    (LONG, "Comment on\n\"" + LONG + "\""),
    (LONG, "Erratum: " + LONG),
    (LONG, "Correction to: " + LONG),
    (LONG, "Reply to " + LONG),
    (LONG, "Supporting information for: " + LONG),
    (LONG, "Another study\nAbstract\nWe revisit " + LONG + " here."),
    (LONG, LONG[:45] + " and something else entirely"),
    ("Toy crystals", "Toy crystals\nA. Roe"),
])
def test_another_work_that_shows_the_title_is_refused(tmp_path, title, page):
    assert problem(tmp_path, title, page)


@pytest.mark.parametrize("title, pages", [
    (LONG, ["Journal of Toys\n" + LONG + "\nA. Roe\nAbstract\ntext"]),
    (LONG, [LONG.replace("monolithic ", "mono-\nlithic ")]),
    (LONG, [LONG[:45] + " (shortened)\ndoi:" + DOI]),
    ("Toy crystals", ["Toy crystals\ndoi:" + DOI]),
    ("Comment on " + LONG, ["Comment on " + LONG]),
    ("Моделирование световых откликов в кристаллах", ["Моделирование световых откликов\nв кристаллах\nА. Ро"]),
    ("Light yield &lt; 5% in <i>invented</i> crystals", ["Light yield < 5% in invented crystals"]),
    (LONG, ["A repository copy\nPlease cite the published version, doi:" + DOI, LONG + "\nA. Roe"]),
])
def test_the_paper_itself_is_accepted(tmp_path, title, pages):
    assert problem(tmp_path, title, *pages) is None


def test_a_reference_number_above_the_title_is_not_called_a_scan(tmp_path):
    got = problem(tmp_path, LONG, "[1] a note\n" + LONG)
    assert got and "text layer" not in got


@pytest.mark.parametrize("title", ["Optics", "Моделирование 3D кристаллов"])
def test_a_file_given_by_hand_cannot_pass_on_scraps_of_a_title(tmp_path, title):
    path = tmp_path / "x.pdf"
    path.write_bytes(a_pdf(OIL))
    entry = records.make_entry("Roe2026", {**RECORD, "title": title})
    assert pdf.identity_problem(path, entry, tmp_path / "cache")


# ---- minor 1: a refusing host is not reached by a redirect either -----------------------------

def test_http_get_does_not_follow_to_a_refusing_host(server):
    url, pages = server
    pages["/a"] = (302, {"Location": "/b"}, b"")
    with pytest.raises(signin.PageError, match="refused earlier"):
        library.http_get(url + "/a", lambda u: u.endswith("/b"))


def test_the_browser_does_not_follow_to_a_refusing_host(tmp_path, site):
    port, _, seen = site
    p = signin.ProfileDir(tmp_path / "profile")
    signin.make_profile(p)
    with signin.PlaywrightBrowser().open(p, ["127.0.0.1", "localhost"], ["localhost"]) as tab:
        with pytest.raises(signin.Refused_address, match="refused earlier"):
            tab.load(f"http://localhost:{port}/x")
        with pytest.raises(signin.Refused_address, match="refused earlier"):
            tab.get(f"http://localhost:{port}/y", f"http://127.0.0.1:{port}/")
    assert seen == []


def test_the_library_browser_is_told_the_refusing_hosts_and_the_status(home, lib, web, pauses, store, capsys):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    web["https://api.openalex.org/"] = oa("https://publisher.example.org/oa.pdf")
    web["https://publisher.example.org/oa.pdf"] = answers(503, b"<title>Are you a robot?</title>",
                                                          "https://publisher.example.org/oa.pdf")
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and "HTTP 503" in err and "(403)" not in err
    assert {"publisher.example.org", "www.publisher.example.org", PUBLISHER} <= set(lib.browser.refused)


# ---- minor 4: a failed save leaves no file ----------------------------------------------------

@pytest.mark.parametrize("error", [OSError("disk full"), KeyboardInterrupt()])
def test_a_failed_save_undoes_the_filing(home, web, store, capsys, monkeypatch, tmp_path, error):
    (tmp_path / "p.pdf").write_bytes(PAPER)

    def save(self, expect=None):
        raise error
    monkeypatch.setattr(Store, "save", save)
    with pytest.raises(type(error)):
        run(store, capsys, "add", DOI, "--pdf", str(tmp_path / "p.pdf"))
    assert not (store / "Roe2026.pdf").exists() and not (store / "thumbs" / "Roe2026.jpg").exists()


def test_the_docstring_claims_only_what_is_checked():
    assert "frames and" not in signin.Browser.open.__doc__ and "opens no windows" not in signin.Browser.open.__doc__
