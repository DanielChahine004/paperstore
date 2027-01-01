"""The profile folder, the session check and the real browser (against a local server only)."""
import json

import pytest

from fake_library import FakeBrowser, FakeLibrary
from paperstore import signin


@pytest.fixture
def lib():
    f = FakeLibrary()
    yield f
    f.stop()


def test_profile_is_private(tmp_path):
    p = signin.ProfileDir(tmp_path / "a" / "profile")
    signin.make_profile(p)
    assert p.stat().st_mode & 0o777 == 0o700
    prefs = json.loads((p / "Default" / "Preferences").read_text())
    assert prefs["session"]["restore_on_startup"] == 1       # keeps session cookies between launches


@pytest.mark.parametrize("marker", [".git", "references.bib"])
def test_profile_in_a_repo_or_store_is_refused(tmp_path, marker):
    (tmp_path / marker).write_text("")
    with pytest.raises(signin.SetupError, match="profile"):
        signin.make_profile(signin.ProfileDir(tmp_path / "x" / "profile"), forbidden=(marker,))


def test_session_check(tmp_path, lib):
    p = signin.ProfileDir(tmp_path / "profile")
    signin.make_profile(p)
    url = lib.url + "/login?url=https://doi.org/"
    signed_in = lambda page: page.url == "https://doi.org/"
    assert signin.session(FakeBrowser(lib), p, url, signed_in).host == "doi.org"
    lib.signed_in = False
    with pytest.raises(signin.Expired) as ex:
        signin.session(FakeBrowser(lib), p, url, signed_in)
    assert ex.value.EXIT == 75


def test_no_profile_is_expired(tmp_path, lib):
    with pytest.raises(signin.Expired):
        signin.session(FakeBrowser(lib), signin.ProfileDir(tmp_path / "none"), lib.url, lambda page: True)


# ---- the real PlaywrightBrowser, headless, against the local server ---------------------------

def test_real_browser_loads_and_downloads(tmp_path, lib):
    p = signin.ProfileDir(tmp_path / "profile")
    signin.make_profile(p)
    lib.pdf = (200, b"%PDF-1.4 bytes\x00\xff")
    with signin.PlaywrightBrowser().open(p, ["127.0.0.1"]) as tab:
        page = tab.load(lib.url + "/login?url=https://doi.org/10.5555/x")
        got = tab.get(lib.url + "/paper.pdf", page.url)
    assert page.url == lib.url + "/doi/10.5555/x" and page.status == 200 and "citation_pdf_url" in page.html
    assert got.status == 200 and got.body == b"%PDF-1.4 bytes\x00\xff"


def test_real_browser_says_why_a_page_did_not_load(tmp_path):
    p = signin.ProfileDir(tmp_path / "profile")
    signin.make_profile(p)
    with signin.PlaywrightBrowser().open(p, ["127.0.0.1"]) as tab:
        with pytest.raises(signin.PageError) as ex:
            tab.load("http://127.0.0.1:1/;jsessionid=SECRET")
    assert "SECRET" not in str(ex.value)


def test_real_browser_checks_every_hop_and_caps_the_file(tmp_path, lib, monkeypatch):
    p = signin.ProfileDir(tmp_path / "profile")
    signin.make_profile(p)
    other = lib.url.replace("127.0.0.1", "localhost")          # a loopback name nobody trusted
    lib.landing = (302, "")
    lib.redirect = other + "/paper.pdf"
    lib.pdf = (200, b"%PDF-" + b"0" * 200_000)
    monkeypatch.setattr(signin, "MAX_BYTES", 1000)
    with signin.PlaywrightBrowser().open(p, ["127.0.0.1"]) as tab:
        for take in (lambda: tab.load(lib.url + "/doi/x"), lambda: tab.get(lib.url + "/doi/x", lib.url)):
            with pytest.raises(signin.Refused_address):
                take()
        with pytest.raises(signin.PageError, match="larger than"):
            tab.get(lib.url + "/paper.pdf", lib.url)
    assert lib.requests.count("/paper.pdf") == 1               # the refused hops never left


def test_missing_browser_python_is_named(tmp_path):
    with pytest.raises(signin.SetupError, match="no-such-python"):
        with signin.PlaywrightBrowser(str(tmp_path / "no-such-python")).open(signin.ProfileDir(tmp_path)):
            pass
