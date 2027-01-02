"""add --library, attach and library-login, with a fake library server and a fake browser: no
network, and every paper here is invented."""
import json
import pathlib
import socket
import subprocess
import time
import urllib.request

import pymupdf
import pytest

from fake_library import LOGIN_HOST, LOGIN_PAGE, SUFFIX, FakeBrowser, FakeLibrary, FakeTab
from paperstore import library, records, signin
from paperstore.cli import main

DOI = "10.5555/made.up.9"
RECORD = {"type": "journal-article", "title": "An invented study of toy crystals", "DOI": DOI,
          "publisher": "Invented Press", "issued": {"date-parts": [[2026]]}, "author": [{"family": "Roe", "given": "A."}]}


def a_pdf(text):
    """A one-page paper whose first line is its title, in larger type than the rest."""
    title, _, rest = text.partition("\n")
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 72), title, fontsize=16)
        if rest:
            page.insert_text((50, 100), rest, fontsize=9)
        return doc.tobytes()


PAPER = a_pdf(f"An invented study of toy crystals\ndoi:{DOI}")


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return home


@pytest.fixture
def lib(monkeypatch):
    f = FakeLibrary()
    f.pdf = (200, PAPER)
    f.browser = FakeBrowser(f)
    monkeypatch.setattr(signin, "PlaywrightBrowser", lambda *a: f.browser)
    yield f
    f.stop()


@pytest.fixture
def web(monkeypatch):
    """The open-access services: url prefix -> (status, body); anything else is 404."""
    pages = {}

    def get(url, refused=None):
        for prefix, answer in pages.items():
            if url.startswith(prefix):
                return answer if len(answer) == 3 else (*answer, url)
        return 404, b"", url
    monkeypatch.setattr(library, "http_get", get)
    monkeypatch.setattr(records, "fetch", lambda doi: dict(RECORD))
    return pages


@pytest.fixture
def pauses(monkeypatch):
    slept = []
    monkeypatch.setattr(time, "sleep", slept.append)
    return slept


def configure(home, lib, extra="", form=None):
    cfg = home / ".config" / "paperstore" / "library.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text((form or f'proxy = "{lib.url}/login?url={{url}}"') + "\n" + extra, encoding="utf-8")
    signin.make_profile(signin.ProfileDir(home / ".local" / "share" / "paperstore" / "library-profile"))


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "store"
    root.mkdir()
    (root / "references.bib").write_text("", encoding="utf-8")
    return root


def run(store, capsys, *argv):
    """(exit code, stdout, stderr)."""
    try:
        main(["--store", str(store), *argv] if store else list(argv))
        code = 0
    except SystemExit as ex:
        code = ex.code
    got = capsys.readouterr()
    return code, got.out, got.err


def saved(store):
    """Everything in the store apart from the local cache."""
    return {p.relative_to(store).as_posix(): p.read_bytes() for p in store.rglob("*")
            if p.is_file() and ".paperstore" not in p.parts}


def test_open_copy_is_found_first(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    web["https://api.openalex.org/"] = (200, json.dumps(
        {"best_oa_location": {"pdf_url": "https://repo.example.org/oa.pdf"}, "locations": []}).encode())
    web["https://repo.example.org/oa.pdf"] = (200, PAPER)
    code, out, err = run(store, capsys, "add", DOI, "--library")
    assert code == 0, err
    assert "via OpenAlex" in out and "tried arXiv" in out and "tried PubMed Central" in out and "tried Unpaywall" in out
    assert (store / "Roe2026.pdf").read_bytes() == PAPER
    assert lib.requests == []                               # the library was not needed


def test_arxiv_and_pmc_copies(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    web["https://api.openalex.org/"] = (200, json.dumps(
        {"locations": [{"landing_page_url": "http://arxiv.org/abs/2601.00001"}]}).encode())
    web["https://arxiv.org/pdf/2601.00001"] = (200, PAPER)
    code, out, _ = run(store, capsys, "add", DOI, "--library")
    assert code == 0 and "via arXiv" in out


def test_pmc_copy(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    web["https://www.ebi.ac.uk/europepmc/"] = (200, json.dumps({"resultList": {"result": [{"fullTextUrlList": {"fullTextUrl": [
        {"documentStyle": "pdf", "availabilityCode": "OA", "url": "https://europepmc.example.org/a.pdf"}]}}]}}).encode())
    web["https://europepmc.example.org/a.pdf"] = (200, PAPER)
    code, out, _ = run(store, capsys, "add", DOI, "--library")
    assert code == 0 and "via PubMed Central" in out


def test_unpaywall_needs_an_email(home, lib, web, pauses, store, capsys):
    web["https://api.unpaywall.org/v2/"] = (200, json.dumps(
        {"best_oa_location": {"url_for_pdf": "https://repo.example.org/u.pdf"}}).encode())
    web["https://repo.example.org/u.pdf"] = (200, PAPER)
    configure(home, lib)
    lib.signed_in = False
    code, out, _ = run(store, capsys, "add", DOI, "--library")
    assert code == 75 and "tried Unpaywall: skipped, no email" in out
    configure(home, lib, 'email = "someone@example.org"\n')
    code, out, _ = run(store, capsys, "add", DOI, "--library")
    assert code == 0 and "via Unpaywall" in out


def test_library_route_files_a_pdf(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    code, out, err = run(store, capsys, "add", DOI, "--library")
    assert code == 0, err
    assert "via the library" in out
    assert (store / "Roe2026.pdf").read_bytes() == PAPER
    assert "file = {Roe2026.pdf}" in (store / "references.bib").read_text()
    assert (store / "thumbs" / "Roe2026.jpg").exists()


@pytest.mark.parametrize("change, code, cause", [
    (dict(signed_in=False), 75, "library-login"),
    (dict(pdf=(200, LOGIN_PAGE.encode())), 78, "not a PDF"),
    (dict(pdf=(200, b"<html>an abstract</html>")), 78, "not a PDF"),
    (dict(pdf=(200, b"%PDF-1.4 broken")), 78, "cannot be read"),
    (dict(pdf=(200, a_pdf("Some other work entirely"))), 78, "is not its title"),
    (dict(landing=(200, '<html><meta name="citation_title" content="t"></html>')), 77, "no rule"),
    (dict(landing=(200, "<html><p>welcome</p></html>")), 77, "Invented Press"),
    (dict(landing=(403, "<html>Forbidden</html>")), 77, "Invented Press"),
    (dict(landing=(200, "<html><title>Request Rejected</title></html>")), 77, "Invented Press"),
    (dict(pdf=(429, b"<html>slow down</html>")), 77, "Invented Press"),
    (dict(pdf=(200, b"<html><h1>Are you a robot?</h1></html>")), 77, "Invented Press"),
    (dict(landing=(404, "gone")), 76, "no copy on any route"),
    (dict(pdf=(404, b"gone")), 76, "no copy on any route"),
])
def test_refusals_save_nothing(home, lib, web, pauses, store, capsys, change, code, cause):
    configure(home, lib)
    for k, v in change.items():
        setattr(lib, k, v)
    before = saved(store)
    got, out, err = run(store, capsys, "add", DOI, "--library")
    assert (got, cause in err) == (code, True), err
    assert err.count("\n") == (2 if code == 78 else 1)                    # 78 adds the way out
    assert code != 78 or err.splitlines()[1] == f"if you have the paper: paperstore add {DOI} --pdf FILE"
    assert saved(store) == before
    assert sum(r.startswith("/paper.pdf") for r in lib.requests) <= 1        # no retry


def test_76_lists_every_route(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    lib.landing = (404, "gone")
    _, _, err = run(store, capsys, "add", DOI, "--library")
    for route in ("arXiv", "PubMed Central", "Unpaywall", "OpenAlex", "library"):
        assert route + ":" in err


def test_library_without_config_is_refused(home, web, store, capsys):
    code, _, _ = run(store, capsys, "add", DOI, "--library")
    assert "library.toml" in str(code) and 'proxy = "https://library.example.edu/login?url={url}"' in str(code)
    assert saved(store) == {"references.bib": b""}


@pytest.mark.parametrize("text", ['proxy = "https://library.example.edu/login"', "", 'proxxy = "x"',
                                  'proxy = "https://l.example.edu/login?url={url}"\nprofil = "x"'])
def test_bad_config_is_refused(home, web, store, capsys, text):
    cfg = home / ".config" / "paperstore" / "library.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(text)
    code, _, _ = run(store, capsys, "add", DOI, "--library")
    assert "library.toml" in str(code)


@pytest.mark.parametrize("extra", [["--force"], ["--pdf", "x.pdf"]])
def test_library_takes_no_force_or_pdf(home, lib, web, store, capsys, extra):
    configure(home, lib)
    code, _, _ = run(store, capsys, "add", DOI, "--library", *extra)
    assert "--library" in str(code) and saved(store) == {"references.bib": b""}


def test_resolver_replaces_the_start_page(home, lib, web, pauses, store, capsys):
    configure(home, lib, f'resolver = "{lib.url}/doi/via-resolver/{{doi}}"\n')
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 0, err
    assert lib.requests[0] == "/doi/via-resolver/" + DOI


def test_library_fetches_are_paused(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    lib.signed_in = False
    run(store, capsys, "add", DOI, "--library")
    assert pauses == []
    run(store, capsys, "add", DOI, "--library")
    assert len(pauses) == 1 and 4 < pauses[0] <= 5


def test_attach_fills_an_entry_and_refuses_a_second_pdf(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    assert run(store, capsys, "add", DOI)[0] == 0
    code, out, err = run(store, capsys, "attach", DOI, "--library")
    assert code == 0, err
    assert (store / "Roe2026.pdf").read_bytes() == PAPER
    bib = (store / "references.bib").read_text()
    assert bib.count("file = {Roe2026.pdf}") == 1 and bib.count("@article") == 1
    code, _, _ = run(store, capsys, "attach", "Roe2026", "--library")
    assert "already has a PDF" in str(code)


def test_attach_takes_a_file(home, web, store, capsys, tmp_path):
    run(store, capsys, "add", DOI)
    (tmp_path / "wrong.pdf").write_bytes(a_pdf("Some other work"))
    code, _, _ = run(store, capsys, "attach", "Roe2026", "--pdf", str(tmp_path / "wrong.pdf"))
    assert "neither" in str(code) and not (store / "Roe2026.pdf").exists()
    (tmp_path / "right.pdf").write_bytes(PAPER)
    assert run(store, capsys, "attach", "Roe2026", "--pdf", str(tmp_path / "right.pdf"))[0] == 0
    assert (store / "Roe2026.pdf").read_bytes() == PAPER


def test_library_login(home, lib, capsys):
    configure(home, lib)
    lib.signed_in = False
    code, _, err = run(None, capsys, "library-login", "--check")
    assert code == 75 and "library-login" in err and lib.browser.windows == []
    code, out, _ = run(None, capsys, "library-login")
    assert code == 0 and "signed in" in out
    assert lib.browser.windows == [(f"{lib.url}/login?url=https://doi.org/", 600)]
    assert run(None, capsys, "library-login", "--check")[0] == 0


def test_library_login_when_nobody_signs_in(home, lib, capsys):
    configure(home, lib)
    lib.signed_in = False
    lib.browser.person_signs_in = False
    assert run(None, capsys, "library-login")[0] == 75


@pytest.mark.parametrize("url, want", [
    # the publishers' own PDF addresses, on the direct host and on a rewritten proxy host
    ("https://ieeexplore.ieee.org/document/123456", "https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=123456&ref="),
    ("https://ieeexplore-ieee-org.ezproxy.library.example.edu/abstract/document/7/",
     "https://ieeexplore-ieee-org.ezproxy.library.example.edu/stampPDF/getPDF.jsp?tp=&arnumber=7&ref="),
    ("https://www.sciencedirect.com/science/article/abs/pii/S0000000000000001",
     "https://www.sciencedirect.com/science/article/pii/S0000000000000001/pdfft?download=true"),
    ("https://link.springer.com/article/10.5555/s1-2", "https://link.springer.com/content/pdf/10.5555/s1-2.pdf"),
    ("https://iopscience.iop.org/article/10.5555/1361-6560/abc123/meta",
     "https://iopscience.iop.org/article/10.5555/1361-6560/abc123/pdf"),
    ("https://onlinelibrary.wiley.com/doi/full/10.5555/mp.1", "https://onlinelibrary.wiley.com/doi/pdfdirect/10.5555/mp.1?download=true"),
    ("https://aapm-onlinelibrary-wiley-com.ezproxy.library.example.edu/doi/10.5555/mp.1",
     "https://aapm-onlinelibrary-wiley-com.ezproxy.library.example.edu/doi/pdfdirect/10.5555/mp.1?download=true"),
    ("https://pubs.aip.org/aip/jap/article/1/2/3/4", None),             # AIP: only its citation_pdf_url
    ("https://ieeexplore.ieee.org.evil.example/document/1", None),
    ("https://elsewhere.example.org/document/1", None),
])
def test_publisher_rules(url, want):
    assert library.rule_pdf_url(url, SUFFIX) == want


def test_unrewritten_meta_link_goes_through_the_proxy():
    page = signin.Page("https://link-springer-com.ezproxy.library.example.edu/article/10.5555/a", 200,
                       '<meta name="citation_pdf_url" content="https://link.springer.com/content/pdf/10.5555/a.pdf">')
    assert library.pdf_url(page, a_config(proxy=f"https://login.{SUFFIX}/login?url={{url}}"), "Invented Press") == \
        "https://link-springer-com.ezproxy.library.example.edu/content/pdf/10.5555/a.pdf"


# ---- a host-rewriting proxy -------------------------------------------------------------------

REWRITE = f'rewrite = "{SUFFIX}"'
NAMED_LOGIN = f'login_hosts = ["{LOGIN_HOST}"]\n'
SSO_PAGE = "<html><title>Welcome</title><p>choose your account</p></html>"   # no password field, no telling path


def a_config(**settings):
    """A Config with a made-up profile."""
    return library.Config(profile=signin.ProfileDir(pathlib.Path("p")), **settings)


@pytest.mark.parametrize("url, want", [
    ("https://doi.org/10.5555/a(1)", f"https://doi-org.{SUFFIX}/10.5555/a(1)"),
    ("http://ieeexplore.ieee.org/stamp/x.jsp?a=1&b=2", f"https://ieeexplore-ieee-org.{SUFFIX}/stamp/x.jsp?a=1&b=2"),
    ("https://doi.org/", f"https://doi-org.{SUFFIX}/"),
])
def test_rewrite_puts_the_host_under_the_suffix(url, want):
    assert a_config(rewrite=SUFFIX).through_proxy(url) == want


@pytest.mark.parametrize("url", ["https://my-publisher.example.org/a", "https://publisher.example.org:8443/a"])
def test_a_host_the_rewrite_cannot_express_is_refused_not_guessed(url):
    with pytest.raises(SystemExit, match="publisher.example.org"):
        a_config(rewrite=SUFFIX).through_proxy(url)


@pytest.mark.parametrize("text, cause", [
    (f'proxy = "https://l.example.edu/login?url={{url}}"\nrewrite = "{SUFFIX}"', "both proxy and rewrite"),
    ("email = 'a@example.org'", "neither proxy nor rewrite"),
    (f'rewrite = "https://{SUFFIX}/"', "rewrite is"),
    ('rewrite = ""', "rewrite is"),
    (f'rewrite = "{SUFFIX}"\nlogin_hosts = "{LOGIN_HOST}"', "login_hosts is"),
    (f'rewrite = "{SUFFIX}"\nlogin_hosts = ["https://{LOGIN_HOST}/x"]', "login_hosts is"),
])
def test_proxy_forms_that_are_refused(home, web, store, capsys, text, cause):
    cfg = home / ".config" / "paperstore" / "library.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(text)
    code, _, _ = run(store, capsys, "add", DOI, "--library")
    assert "library.toml" in str(code) and cause in str(code)


def test_rewrite_route_files_a_pdf(home, lib, web, pauses, store, capsys):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    # a meta link left pointing at the publisher goes back under the suffix (the fake serves it only there)
    lib.landing = (200, '<meta name="citation_title" content="t">'
                        '<meta name="citation_pdf_url" content="https://publisher.example.org/paper.pdf">')
    code, out, err = run(store, capsys, "add", DOI, "--library")
    assert code == 0, err
    assert "via the library" in out and (store / "Roe2026.pdf").read_bytes() == PAPER
    assert lib.requests == ["/" + DOI, "/doi/" + DOI, "/paper.pdf"]


@pytest.mark.parametrize("extra, page, code", [
    (NAMED_LOGIN, SSO_PAGE, 75),
    (NAMED_LOGIN, '<meta name="citation_title" content="sign in">', 75),       # a named host beats an article look
    ("", LOGIN_PAGE, 77),                                                     # unnamed: not taken for lapsed
    ("", SSO_PAGE, 77),
])
def test_rewrite_lapsed_sign_in(home, lib, web, pauses, store, capsys, extra, page, code):
    configure(home, lib, extra, REWRITE)
    lib.signed_in, lib.login_page = False, page
    got, _, err = run(store, capsys, "add", DOI, "--library")
    assert (got, LOGIN_HOST in err) == (code, True), err
    assert saved(store) == {"references.bib": b""}
    assert run(None, capsys, "library-login", "--check")[0] == 75


def test_a_session_that_lapses_before_the_pdf(home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    lib.login_page, real = SSO_PAGE, FakeTab.get

    def get(tab, url, referer):
        lib.signed_in = False
        return real(tab, url, referer)
    monkeypatch.setattr(FakeTab, "get", get)
    assert run(store, capsys, "add", DOI, "--library")[0] == 75


def test_rewrite_library_login(home, lib, capsys):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    lib.signed_in = False
    code, out, _ = run(None, capsys, "library-login")
    assert code == 0 and "signed in" in out
    assert lib.browser.windows == [(f"https://doi-org.{SUFFIX}/", 600)]
    assert run(None, capsys, "library-login", "--check")[0] == 0


# ---- --help and unknown options act on nothing ------------------------------------------------

class Acted(BaseException):
    pass


@pytest.fixture
def tripwires(monkeypatch):
    def trip(name):
        def acted(*a, **k):
            raise Acted(name)
        return acted
    for owner, name in ((subprocess, "Popen"), (socket, "getaddrinfo"), (socket.socket, "connect"),
                        (urllib.request, "urlopen"), (pathlib.Path, "write_text"), (pathlib.Path, "write_bytes"),
                        (pathlib.Path, "mkdir"), (signin, "PlaywrightBrowser"), (library, "load_config")):
        monkeypatch.setattr(owner, name, trip(name))


@pytest.mark.parametrize("option, status", [("--help", 0), ("--bogus", 2), ("--lib", 2)])
@pytest.mark.parametrize("command", [["add", DOI, "--library"], ["attach", "Roe2026", "--library"], ["library-login"]])
def test_help_and_unknown_options_act_on_nothing(tripwires, capsys, command, option, status):
    with pytest.raises(SystemExit) as ex:
        main([*command, option])
    assert ex.value.code == status
