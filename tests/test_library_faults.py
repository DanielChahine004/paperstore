"""One test or more for each fault an independent review found in the first library fetch."""
import json
import os
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fake_library import LOGIN_HOST, SUFFIX, FakeTab
from paperstore import bib, library, signin
from paperstore.cli import main
from test_library import (DOI, NAMED_LOGIN, PAPER, RECORD, REWRITE, a_pdf, configure, home, lib,  # noqa: F401
                          pauses, run, saved, store, web)

OTHER = "@article{Zed2000,\n  title = {Added while fetching},\n  date = {2000}\n}"


def during_the_fetch(monkeypatch, act):
    """Call act while the library is answering the PDF request."""
    real = FakeTab.get

    def get(tab, url, referer):
        act()
        return real(tab, url, referer)
    monkeypatch.setattr(FakeTab, "get", get)


# ---- 1: an edit made while a fetch runs survives ----------------------------------------------

@pytest.mark.parametrize("command", ["add", "attach"])
def test_bib_edited_during_a_fetch_is_kept(home, lib, web, pauses, store, capsys, monkeypatch, command):
    configure(home, lib)
    if command == "attach":
        assert run(store, capsys, "add", DOI)[0] == 0
    refs = store / "references.bib"
    during_the_fetch(monkeypatch, lambda: refs.write_text(refs.read_text() + "\n" + OTHER + "\n"))
    assert run(store, capsys, command, DOI, "--library")[0] == 0
    text = refs.read_text()
    assert "Zed2000" in text and "Roe2026" in text


def test_a_key_taken_during_a_fetch_is_not_reused(home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib)
    refs = store / "references.bib"

    def take():
        refs.write_text("@article{Roe2026,\n  title = {Another},\n  date = {2026}\n}\n")
    during_the_fetch(monkeypatch, take)
    assert run(store, capsys, "add", DOI, "--library")[0] == 0
    assert sorted(e.key for e in bib.parse(refs.read_text())[1]) == ["Roe2026", "Roe2026a"]


# ---- 2: keys and destinations -----------------------------------------------------------------

@pytest.mark.parametrize("key", ["Taken", "taken", "../esc", "a/b", ".hidden", "a b"])
def test_a_bad_or_taken_key_is_refused(home, lib, web, pauses, store, capsys, key):
    configure(home, lib)
    (store / "references.bib").write_text("@article{Taken,\n  title = {T},\n  date = {2000}\n}\n")
    (store / "Taken.pdf").write_bytes(b"%PDF- the other paper")
    before = saved(store)
    code, _, _ = run(store, capsys, "add", DOI, "--library", "--key", key)
    assert code not in (0, None)
    assert saved(store) == before and not (store.parent / "esc.pdf").exists()


def test_a_pdf_with_no_entry_is_not_replaced(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    (store / "Roe2026.pdf").write_bytes(b"%PDF- somebody else's")
    code, _, _ = run(store, capsys, "add", DOI, "--library")
    assert code not in (0, None) and (store / "Roe2026.pdf").read_bytes() == b"%PDF- somebody else's"


# ---- 3: where the profile is, on every use ----------------------------------------------------

@pytest.mark.parametrize("command", [["add", DOI, "--library"], ["library-login", "--check"]])
@pytest.mark.parametrize("where", ["in the store", "through a symlink", "relative", "open to others"])
def test_an_unsafe_profile_is_refused_on_every_use(home, lib, web, pauses, store, capsys, monkeypatch, command, where):
    profile = store / "profile"
    profile.mkdir(mode=0o700)
    if where == "through a symlink":
        (home / "link").symlink_to(profile)
        named = home / "link"
    elif where == "relative":
        monkeypatch.chdir(store)
        named = "profile"
    elif where == "open to others":
        profile = named = home / "open-profile"
        profile.mkdir()
        os.chmod(profile, 0o755)
    else:
        named = profile
    configure(home, lib, f'profile = "{named}"\n')
    code, _, err = run(store if command[0] == "add" else None, capsys, *command)
    assert code not in (0, 75, None) and "profile" in str(code) + err
    assert lib.requests == []


# ---- 4: a lapsed sign-in is known by its address, after the status ---------------------------

PASSWORD = '<html><title>Publisher</title><input type="password"></html>'


@pytest.mark.parametrize("status, want", [(403, 77), (500, 79), (404, 76), (200, 77)])
def test_a_publisher_page_with_a_password_field_is_not_a_lapsed_sign_in(home, lib, web, pauses, store, capsys,
                                                                        status, want):
    configure(home, lib)
    lib.landing = (status, PASSWORD)
    assert run(store, capsys, "add", DOI, "--library")[0] == want


def test_an_unnamed_sign_in_host_says_how_to_name_it(home, lib, web, pauses, store, capsys):
    configure(home, lib, "", REWRITE)
    lib.signed_in = False
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and LOGIN_HOST in err and "login_hosts" in err


# ---- 5: an outage is not "no copy" ------------------------------------------------------------

def test_an_unreachable_service_is_not_no_copy(home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib)
    lib.landing = (404, "gone")

    def down(url, refused=None):
        raise OSError("network is unreachable")
    monkeypatch.setattr(library, "http_get", down)
    assert run(store, capsys, "add", DOI, "--library")[0] == 79


def test_an_unreachable_proxy_is_79(home, lib, web, pauses, store, capsys):
    configure(home, lib, form='proxy = "http://127.0.0.1:1/login?url={url}"')
    assert run(store, capsys, "add", DOI, "--library")[0] == 79


# ---- 6: refusals stop, nothing is asked twice, and paperstore says who it is ------------------

def oa(url):
    return (200, json.dumps({"best_oa_location": {"pdf_url": url},
                             "locations": [{"pdf_url": url}]}).encode())


def recording(web, monkeypatch):
    asked, answer = [], library.http_get

    def get(url, refused=None):
        asked.append(url)
        return answer(url)
    monkeypatch.setattr(library, "http_get", get)
    return asked


def test_429_stops_everything(home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib)
    web["https://api.openalex.org/"] = oa("https://arxiv.org/pdf/1.2")
    web["https://arxiv.org/pdf/1.2"] = (429, b"")
    asked = recording(web, monkeypatch)
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and "429" in err and "arxiv.org" in err
    assert asked.count("https://arxiv.org/pdf/1.2") == 1 and lib.requests == []


def test_no_address_is_asked_twice_and_a_403_host_is_left_alone(home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib)
    web["https://api.openalex.org/"] = oa("https://arxiv.org/pdf/1.2")
    web["https://arxiv.org/pdf/1.2"] = (403, b"")
    asked = recording(web, monkeypatch)
    assert run(store, capsys, "add", DOI, "--library")[0] == 0        # the library is another host
    assert asked.count("https://arxiv.org/pdf/1.2") == 1


def test_a_403_from_the_publisher_stops_the_library_pdf_request(home, lib, web, pauses, store, capsys):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    web["https://api.openalex.org/"] = oa("https://publisher.example.org/oa.pdf")
    web["https://publisher.example.org/oa.pdf"] = (403, b"")
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and "403" in err and "/paper.pdf" not in lib.requests


@pytest.mark.parametrize("status, want", [(429, 77), (403, 77)])
def test_a_refused_sign_in_check_is_not_a_lapsed_sign_in(home, lib, capsys, monkeypatch, status, want):
    configure(home, lib, "", REWRITE)
    monkeypatch.setattr(FakeTab, "load", lambda tab, url: signin.Page(url, status, ""))
    assert run(None, capsys, "library-login", "--check")[0] == want


def test_user_agent_names_paperstore(monkeypatch):
    seen = []

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append(self.headers["User-Agent"])
            self.send_response(200)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(signin, "is_public", lambda host: True, raising=False)
    try:
        library.http_get(f"http://127.0.0.1:{server.server_port}/")
    finally:
        server.shutdown()
        server.server_close()
    assert seen[0].startswith("paperstore/") and "Mozilla" not in seen[0]


# ---- 7, 8: caps and addresses, for open copies ------------------------------------------------

@pytest.fixture
def server(monkeypatch):
    """A local server standing for a public one: path -> (status, headers, body)."""
    pages = {}

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            status, headers, body = pages[self.path]
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(signin, "is_public", lambda host: host == "127.0.0.1", raising=False)
    yield f"http://127.0.0.1:{s.server_port}", pages
    s.shutdown()
    s.server_close()


def test_an_oversized_answer_is_cut_off(server, monkeypatch):
    url, pages = server
    monkeypatch.setattr(library, "MAX_BYTES", 1000, raising=False)
    pages["/big"] = (200, {}, b"%PDF-" + b"0" * 100_000)
    with pytest.raises(OSError, match="larger than"):
        library.http_get(url + "/big")


def test_a_slow_answer_is_cut_off(server, monkeypatch):
    url, pages = server
    monkeypatch.setattr(library, "MAX_SECONDS", 0, raising=False)
    pages["/slow"] = (200, {}, b"%PDF-" + b"0" * 100_000)
    with pytest.raises(OSError, match="longer than"):
        library.http_get(url + "/slow")


@pytest.mark.parametrize("target", ["file:///etc/hostname", "ftp://127.0.0.1/x", "http://10.0.0.1/x", "http://localhost:9/x"])
def test_only_public_web_addresses_are_fetched_even_after_a_redirect(server, target):
    url, pages = server
    pages["/hop"] = (302, {"Location": target}, b"")
    for asked in (target, url + "/hop"):
        with pytest.raises((OSError, signin.PageError), match="refused address"):
            library.http_get(asked)


@pytest.mark.parametrize("meta", ["http://10.1.2.3/x.pdf", "file:///etc/hostname", "https://elsewhere.example.org/x.pdf"])
def test_a_page_cannot_send_the_signed_in_profile_elsewhere(home, lib, web, pauses, store, capsys, meta):
    configure(home, lib)
    lib.landing = (200, f'<meta name="citation_pdf_url" content="{meta}">')
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and "refused address" in err
    assert lib.requests == [r for r in lib.requests if not r.endswith("x.pdf")]


# ---- 9: a broken PDF leaves nothing behind ----------------------------------------------------

def test_a_broken_pdf_does_not_block_the_entry(home, web, store, capsys, tmp_path):
    run(store, capsys, "add", DOI)
    (tmp_path / "junk.pdf").write_bytes(b"%PDF-1.4 junk")
    for extra in ([], ["--force"]):
        code, _, _ = run(store, capsys, "attach", "Roe2026", "--pdf", str(tmp_path / "junk.pdf"), *extra)
        assert code not in (0, None) and not (store / "Roe2026.pdf").exists()
    (tmp_path / "good.pdf").write_bytes(PAPER)
    assert run(store, capsys, "attach", "Roe2026", "--pdf", str(tmp_path / "good.pdf"))[0] == 0


def test_a_rejected_file_already_in_place_is_not_deleted(home, web, store, capsys):
    run(store, capsys, "add", DOI)
    (store / "Roe2026.pdf").write_bytes(a_pdf("Some other work"))
    code, _, _ = run(store, capsys, "attach", "Roe2026", "--pdf", str(store / "Roe2026.pdf"))
    assert code not in (0, None) and (store / "Roe2026.pdf").exists()


# ---- 10: citing the paper is not being it -----------------------------------------------------

@pytest.mark.parametrize("text", [
    f"Quite another study\nReferences\nA. Roe, {RECORD['title']}, doi:{DOI}",
    f"Quite another study\n7. REFERENCES\ndoi:{DOI}",
    f"Quite another study\n[1] A. Roe, {RECORD['title']}, doi:{DOI}",
])
def test_a_fetched_paper_that_only_cites_the_doi_is_refused(home, lib, web, pauses, store, capsys, text):
    configure(home, lib)
    lib.pdf = (200, a_pdf(text))
    assert run(store, capsys, "add", DOI, "--library")[0] == 78


# ---- 11: addresses are reported by host only --------------------------------------------------

def test_no_address_beyond_its_host_is_printed(home, lib, web, pauses, store, capsys):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    web["https://api.openalex.org/"] = oa("https://repo.example.org/a;jsessionid=SECRET1#access_token=SECRET2")
    lib.signed_in, lib.login_page = False, "<html></html>"
    outputs = []
    for argv in (["add", DOI, "--library"], ["library-login", "--check"]):
        _, out, err = run(store if argv[0] == "add" else None, capsys, *argv)
        outputs.append(out + err)
    assert "SECRET" not in "".join(outputs) and "/app/start" not in "".join(outputs)


def test_session_keeps_the_host_only(tmp_path, lib):
    p = signin.ProfileDir(tmp_path / "profile")
    signin.make_profile(p)
    got = signin.session(lib.browser, p, lib.url + "/login?url=https://doi.org/", lambda page: True)
    assert got == signin.Session("doi.org")


# ---- 12: attach changes the file field or says it did not -------------------------------------

@pytest.mark.parametrize("old", ["{old/{R}oe.pdf}", '"old/Roe.pdf"', "{}"])
def test_attach_replaces_any_form_of_the_file_field(home, web, store, capsys, tmp_path, old):
    run(store, capsys, "add", DOI)
    refs = store / "references.bib"
    refs.write_text(refs.read_text().replace("\n}", f",\n  file = {old}\n}}"))
    (tmp_path / "good.pdf").write_bytes(PAPER)
    assert run(store, capsys, "attach", "Roe2026", "--pdf", str(tmp_path / "good.pdf"))[0] == 0
    (e,) = bib.parse(refs.read_text())[1]
    assert e.fields["file"] == "Roe2026.pdf" and e.raw.count("file") == 1


# ---- 13: bad settings name the file -----------------------------------------------------------

@pytest.mark.parametrize("text", [
    'proxy = "https://l.example.edu/{b}?url={url}"\nemail = 3', "proxy = 3", 'rewrite = "a.example.edu"\nresolver = 3',
    'rewrite = "a.example.edu"\nprofile = 3', 'rewrite = "a.example.edu"\nbrowser_python = []', "proxy = = x",
])
def test_bad_settings_name_the_file(home, web, store, capsys, text):
    cfg = home / ".config" / "paperstore" / "library.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(text)
    code, _, _ = run(store, capsys, "add", DOI, "--library")
    assert "library.toml" in str(code)


def test_braces_in_the_proxy_are_literal():
    cfg = library.Config(proxy="https://l.example.edu/{b}?url={url}", profile=signin.ProfileDir(None))
    assert cfg.through_proxy("https://doi.org/") == "https://l.example.edu/{b}?url=https://doi.org/"


def test_a_damaged_stamp_names_the_file(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    (home / ".local" / "share" / "paperstore" / "library-stamp").write_text("soon")
    code, _, _ = run(store, capsys, "add", DOI, "--library")
    assert "library-stamp" in str(code)


# ---- 14: signin as a shared module ------------------------------------------------------------

def test_signin_knows_nothing_of_papers(tmp_path):
    (tmp_path / "references.bib").write_text("")
    signin.make_profile(signin.ProfileDir(tmp_path / "profile"))       # the markers are the caller's
    with pytest.raises(signin.SetupError):
        signin.make_profile(signin.ProfileDir(tmp_path / "profile2"), forbidden=("references.bib",))
    source = open(signin.__file__).read()
    assert "library.toml" not in source and "references.bib" not in source
    assert issubclass(signin.Expired, Exception)


def test_a_silent_driver_is_given_up_on(tmp_path, monkeypatch):
    silent = tmp_path / "python"
    silent.write_text('#!/bin/sh\ncase "$2" in "import playwright") exit 0;; esac\nexec sleep 30\n')
    silent.chmod(0o700)
    monkeypatch.setattr(signin, "DRIVER_SECONDS", 1, raising=False)
    p = signin.ProfileDir(tmp_path / "profile")
    signin.make_profile(p)
    import time
    start = time.monotonic()
    with pytest.raises((signin.SetupError, signin.PageError)):
        with signin.PlaywrightBrowser(str(silent)).open(p):
            pass
    assert time.monotonic() - start < 20


# ---- 15: sign-in and check are paced too ------------------------------------------------------

def test_login_and_check_are_paced(home, lib, pauses, capsys):
    configure(home, lib)
    run(None, capsys, "library-login", "--check")
    assert pauses == []
    run(None, capsys, "library-login", "--check")
    assert len(pauses) == 1
    run(None, capsys, "library-login")
    assert len(pauses) == 3                             # the window, then the check after it
