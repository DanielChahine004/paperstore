"""What the first real run showed: a download stamp with the reader's address in a filed PDF, a 75
that hid that no open copy existed, and a web page where a PDF was expected. Every paper and address
is made up (the addresses are from the ranges kept for documentation)."""
import json
import shutil

import pymupdf
import pytest

from paperstore import library
from test_library import DOI, PAPER, configure, home, lib, pauses, run, saved, store, web  # noqa: F401
from test_library_faults import oa
from test_library_review2 import answers

TITLE = "An invented study of toy crystals"
IPV4, IPV6 = "203.0.113.7", "2001:db8::7:1"


def paper(*footers):
    """The paper with one page per footer, the footer printed at the foot of its page."""
    with pymupdf.open() as doc:
        for i, footer in enumerate(footers):
            page = doc.new_page()
            if not i:
                page.insert_text((50, 72), TITLE, fontsize=16)
                page.insert_text((50, 100), f"doi:{DOI}", fontsize=9)
            if footer:
                page.insert_text((50, 780), footer, fontsize=7)
        return doc.tobytes()


STAMP = f"This content was downloaded from IP address {IPV4} on 02/01/2027 at 10:11:12"


def listed(store, capsys):
    capsys.readouterr()
    code, out, err = run(store, capsys, "check", "--fetched")
    assert code == 0, err
    return out


# ---- 1: the download stamp --------------------------------------------------------------------

def test_a_fetched_stamp_is_warned_of_recorded_and_listed(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    data = paper(STAMP)
    lib.pdf = (200, data)
    code, out, err = run(store, capsys, "add", DOI, "--library")
    assert code == 0, err
    assert err.splitlines() == ["WARNING: page 1 of Roe2026.pdf carries a download stamp with an IP address: "
                                "look before you share or push this store"]
    assert IPV4 not in out + err
    assert (store / "Roe2026.pdf").read_bytes() == data                  # the PDF is not edited
    bib = (store / "references.bib").read_text()
    assert "stamp = {ip-address}" in bib and "pdf_from = {library" in bib and IPV4 not in bib
    assert "download stamp with an IP address" in listed(store, capsys)
    assert run(store, capsys, "seen", "Roe2026")[0] == 0                 # looked at, it still carries it
    assert "download stamp with an IP address" in listed(store, capsys)


@pytest.mark.parametrize("footers, pages", [
    (("", "", f"Downloaded by {IPV6} on 2 January"), "page 3"),
    (("Downloaded from toy.example.org by IP: withheld", ""), "page 1"),
    ((STAMP, "", STAMP), "pages 1 and 3"),
])
def test_a_stamp_in_a_file_given_by_hand(home, web, store, capsys, tmp_path, footers, pages):
    (tmp_path / "p.pdf").write_bytes(paper(*footers))
    code, out, err = run(store, capsys, "add", DOI, "--pdf", str(tmp_path / "p.pdf"))
    assert code == 0, err
    assert err.startswith(f"WARNING: {pages} of Roe2026.pdf carries") and err.count("\n") == 1
    assert IPV4 not in out + err and IPV6 not in out + err
    assert "stamp = {ip-address}" in (store / "references.bib").read_text()
    assert "Roe2026" in listed(store, capsys)


@pytest.mark.parametrize("footers", [
    (f"Our server is at {IPV4}",),
    ("Downloaded from https://toy.example.org/paper on 2 January at 10:11:12",),
    ("Software 1.2.3 was downloaded; tip of the crystal",),
    ("", STAMP, ""),                                                     # neither first nor last page
])
def test_no_stamp_no_warning(home, web, store, capsys, tmp_path, footers):
    (tmp_path / "p.pdf").write_bytes(paper(*footers))
    code, _, err = run(store, capsys, "add", DOI, "--pdf", str(tmp_path / "p.pdf"))
    assert (code, err) == (0, "")
    assert "stamp" not in (store / "references.bib").read_text()


def test_a_clean_file_attached_later_clears_the_stamp(home, web, store, capsys, tmp_path):
    (tmp_path / "p.pdf").write_bytes(paper(STAMP))
    assert run(store, capsys, "add", DOI, "--pdf", str(tmp_path / "p.pdf"))[0] == 0
    (store / "Roe2026.pdf").unlink()
    (tmp_path / "q.pdf").write_bytes(PAPER)
    assert run(store, capsys, "attach", "Roe2026", "--pdf", str(tmp_path / "q.pdf"))[0] == 0
    assert "download stamp" not in listed(store, capsys)


# ---- 2: the last line says both facts ---------------------------------------------------------

@pytest.mark.parametrize("profile", [False, True], ids=["no profile", "lapsed"])
def test_75_says_first_that_no_open_copy_was_found(home, lib, web, pauses, store, capsys, profile):
    configure(home, lib)
    if not profile:
        shutil.rmtree(home / ".local" / "share" / "paperstore" / "library-profile")
    lib.signed_in = False
    web["https://api.openalex.org/"] = oa("https://publisher.example.org/oa.pdf")
    web["https://publisher.example.org/oa.pdf"] = answers(403, b"", "https://publisher.example.org/oa.pdf")
    code, _, err = run(store, capsys, "add", DOI, "--library")
    last = err.splitlines()[-1]
    assert code == 75 and saved(store) == {"references.bib": b""}
    assert last.startswith("no open copy was found (")
    assert "publisher.example.org refused (HTTP 403)" in last and "oa.pdf" not in last      # hosts only
    assert last.index("publisher.example.org") < last.index("the library route needs a sign-in")
    assert "paperstore library-login" in last


# ---- 3: a web page where a PDF was expected ---------------------------------------------------

INTERSTITIAL = b"<html><head><script src='/captcha.js'></script></head><body>Preparing your download</body></html>"


def test_a_web_page_is_no_copy_and_its_host_is_left_alone(home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib)
    lib.landing = (404, "gone")
    hit = {"resultList": {"result": [{"fullTextUrlList": {"fullTextUrl": [
        {"documentStyle": "pdf", "availabilityCode": "OA", "url": "https://europe.example.org/render"}]}}]}}
    web["https://www.ebi.ac.uk/"] = (200, json.dumps(hit).encode())
    web["https://europe.example.org/render"] = answers(200, INTERSTITIAL, "https://central.example.org/page")
    web["https://api.openalex.org/"] = oa("https://central.example.org/other.pdf")
    asked, get = [], library.http_get
    monkeypatch.setattr(library, "http_get", lambda url, refused=None: asked.append(url) or get(url, refused))
    code, out, err = run(store, capsys, "add", DOI, "--library")
    assert "central.example.org gave a web page, not a PDF" in out
    assert code == 76 and "no copy on any route" in err
    assert "central.example.org refused" not in out + err and "not the paper" not in out + err
    assert not [u for u in asked if u.startswith("https://central.example.org/")]


# ---- 4: a 403 names its host and status -------------------------------------------------------

def test_a_403_names_the_host_and_status(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    lib.landing = (404, "gone")
    web["https://api.openalex.org/"] = oa("https://meetings.example.org/oa.pdf")
    web["https://meetings.example.org/oa.pdf"] = answers(403, b"", "https://meetings.example.org/oa.pdf")
    _, out, err = run(store, capsys, "add", DOI, "--library")
    assert "meetings.example.org refused (HTTP 403)" in out and "meetings.example.org refused (HTTP 403)" in err
