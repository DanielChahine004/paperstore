"""One test or more for each fault the second independent review found (B1 to B5, then the minor ones)."""
import http.client
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fake_library import LOGIN_HOST, PUBLISHER, SUFFIX, FakeTab
from paperstore import bib, library, pdf, signin
from paperstore.cli import main
from test_library import (DOI, NAMED_LOGIN, PAPER, RECORD, REWRITE, a_pdf, configure, home, lib,  # noqa: F401
                          pauses, run, saved, store, web)
from test_library_faults import OTHER, oa, server  # noqa: F401

PUB_META = '<meta name="citation_title" content="t"><meta name="citation_pdf_url" content="{}">'


def answers(web_status: int, body: bytes, final: str) -> tuple:
    """What the fake open-access web gives: status, body and the address that answered."""
    return web_status, body, final


# ---- B1: the address check cannot be spelt around ---------------------------------------------

@pytest.mark.parametrize("url", ["http://127.0.0.%31:{}/b", "http://%6cocalhost:{}/c"])
def test_a_percent_encoded_host_is_refused(url):
    seen = []

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.end_headers()

    s = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        with pytest.raises((OSError, signin.PageError)):
            library.http_get(url.format(s.server_port))
    finally:
        s.shutdown()
        s.server_close()
    assert seen == []


def test_an_unresolvable_name_is_not_public():
    with pytest.raises(OSError):
        signin.url_problem("http://no-such-host.invalid/")


@pytest.mark.parametrize("url", ["http://224.0.0.1/", "http://[64:ff9b::7f00:1]/", "http://[::ffff:127.0.0.1]/",
                                 "https://a\\@example.org/", "https://u@example.org/", "https://[bad/x",
                                 "http://" + "a" * 64 + ".org/", "https://10-0-0-1." + SUFFIX + "/x"])
def test_addresses_that_are_refused(url):
    assert "refused address" in signin.url_problem(url, ["." + SUFFIX])


# ---- B2: an edit made while the PDF is staged is not lost -------------------------------------

@pytest.mark.parametrize("command", ["add", "attach"])
def test_an_edit_while_the_thumbnail_is_cut_is_kept(home, web, store, capsys, monkeypatch, tmp_path, command):
    (tmp_path / "p.pdf").write_bytes(PAPER)
    if command == "attach":
        assert run(store, capsys, "add", DOI)[0] == 0
    refs, real = store / "references.bib", pdf.thumbnail

    def thumbnail(path, out):
        refs.write_text(refs.read_text() + "\n" + OTHER + "\n")
        real(path, out)
    monkeypatch.setattr(pdf, "thumbnail", thumbnail)
    assert run(store, capsys, command, DOI, "--pdf", str(tmp_path / "p.pdf"))[0] == 0
    assert "Zed2000" in refs.read_text() and "Roe2026" in refs.read_text()


def test_an_edit_between_load_and_save_is_refused_and_nothing_filed(home, web, store, capsys, monkeypatch, tmp_path):
    (tmp_path / "p.pdf").write_bytes(PAPER)
    refs, real = store / "references.bib", bib.insert

    def insert(entries, entry):
        refs.write_text(OTHER + "\n")
        return real(entries, entry)
    monkeypatch.setattr(bib, "insert", insert)
    code, _, _ = run(store, capsys, "add", DOI, "--pdf", str(tmp_path / "p.pdf"))
    assert "changed" in str(code) and refs.read_text() == OTHER + "\n"
    assert not (store / "Roe2026.pdf").exists() and not (store / "thumbs" / "Roe2026.jpg").exists()


# ---- B3: a host that refused is left alone ----------------------------------------------------

def test_a_403_from_the_pdf_host_stops_the_library_asking_it(home, lib, web, pauses, store, capsys):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    web["https://api.openalex.org/"] = oa("https://cdn.example.org/oa.pdf")
    web["https://cdn.example.org/oa.pdf"] = answers(403, b"", "https://cdn.example.org/oa.pdf")
    lib.landing = (200, PUB_META.format(f"https://cdn-example-org.{SUFFIX}/paper.pdf"))
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and "/paper.pdf" not in lib.requests


def test_the_host_that_answered_403_after_a_redirect_is_the_one_marked(home, lib, web, pauses, store, capsys):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    web["https://api.openalex.org/"] = oa("https://repo.example.org/oa.pdf")
    web["https://repo.example.org/oa.pdf"] = answers(403, b"", "https://publisher.example.org/oa.pdf")
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and "403" in err and "/paper.pdf" not in lib.requests


def test_http_get_says_which_address_answered(server):
    url, pages = server
    pages["/a"] = (302, {"Location": "/b"}, b"")
    pages["/b"] = (403, {}, b"<title>Access Denied</title>")
    assert library.http_get(url + "/a") == (403, b"<title>Access Denied</title>", url + "/b")


@pytest.mark.parametrize("status", [200, 503])
def test_a_block_page_from_an_open_route_marks_its_host(home, lib, web, pauses, store, capsys, status):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    web["https://api.openalex.org/"] = oa("https://publisher.example.org/oa.pdf")
    web["https://publisher.example.org/oa.pdf"] = answers(status, b"<title>Are you a robot?</title>",
                                                          "https://publisher.example.org/oa.pdf")
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and "/paper.pdf" not in lib.requests


# ---- B4: a page cannot send the signed-in browser to another host -----------------------------

@pytest.mark.parametrize("meta", [
    f"https://evil-com.{SUFFIX}/x.pdf", f"https://10-0-0-1.{SUFFIX}/x.pdf", f"https://login.{SUFFIX}/logout",
    f"https://library-portal.{SUFFIX}/x.pdf", "https://other.example.org/x.pdf", f"https://{LOGIN_HOST}/x.pdf",
    f"https://evil.com\\@{PUBLISHER}/x.pdf", f"https://u@{PUBLISHER}/x.pdf", "https://[bad/x.pdf",
    "https://" + "a" * 64 + ".org/x.pdf", "/logout", f"https://{PUBLISHER}/login?url=http://10.0.0.1/x.pdf",
])
def test_a_pdf_address_off_the_page_host_is_refused(home, lib, web, pauses, store, capsys, meta):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    lib.landing = (200, PUB_META.format(meta))
    code, _, err = run(store, capsys, "add", DOI, "--library")
    assert code == 77 and "refused address" in err and len(lib.requests) == 2      # the DOI and the page only


@pytest.mark.parametrize("page, meta, want", [
    ("https://pub.co.uk/a", "https://evil.co.uk/x.pdf", None),
    ("https://pub.github.io/a", "https://evil.github.io/x.pdf", None),
    ("https://www.pub.example.org/a", "http://pub.example.org/x.pdf", "https://www.pub.example.org/x.pdf"),
])
def test_pdf_host_and_scheme(page, meta, want, monkeypatch):
    monkeypatch.setattr(signin, "is_public", lambda host: True)
    cfg = library.Config(rewrite=SUFFIX, profile=signin.ProfileDir(None))
    landed = signin.Page(page, 200, PUB_META.format(meta))
    if want:
        assert library.pdf_url(landed, cfg, "P") == want
    else:
        with pytest.raises(library.Refused, match="refused address"):
            library.pdf_url(landed, cfg, "P")


# ---- B5 and minor 5, 7: the real browser ------------------------------------------------------

@pytest.fixture
def site():
    """A local site and what was asked of it."""
    pages, seen = {}, []

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(pages.get(self.path, b""))

    s = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_port, pages, seen
    s.shutdown()
    s.server_close()


def real_tab(tmp_path):
    p = signin.ProfileDir(tmp_path / "profile")
    signin.make_profile(p)
    return signin.PlaywrightBrowser().open(p, ["127.0.0.1"])


def test_a_refused_frame_does_not_fail_the_page(tmp_path, site):
    port, pages, seen = site
    pages["/p"] = f'<p>the paper</p><iframe src="http://localhost:{port}/ad"></iframe>'.encode()
    with real_tab(tmp_path) as tab:
        page = tab.load(f"http://127.0.0.1:{port}/p")
    assert "the paper" in page.html and "/ad" not in seen


def test_a_page_cannot_open_a_window(tmp_path, site):
    port, pages, seen = site
    pages["/p"] = f'<script>window.open("http://localhost:{port}/popped")</script><p>x</p>'.encode()
    with real_tab(tmp_path) as tab:
        tab.load(f"http://127.0.0.1:{port}/p")
    assert "/popped" not in seen


def test_an_endless_landing_page_is_cut_off_while_it_loads(tmp_path, monkeypatch):
    class Endless(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            try:
                for _ in range(600):
                    self.wfile.write(b"<p>" + b"x" * 10_000)
                    time.sleep(0.05)
            except OSError:
                pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Endless)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(signin, "MAX_BYTES", 100_000)
    start = time.monotonic()
    try:
        with real_tab(tmp_path) as tab:
            with pytest.raises(signin.PageError, match="larger than"):
                tab.load(f"http://127.0.0.1:{s.server_port}/")
    finally:
        s.shutdown()
        s.server_close()
    assert time.monotonic() - start < 20


# ---- the minor ones ---------------------------------------------------------------------------

def test_a_malformed_proxy_names_the_file(home, web, store, capsys):
    cfg = home / ".config" / "paperstore" / "library.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text('proxy = "https://[bad/{url}"')
    assert "library.toml" in str(run(store, capsys, "add", DOI, "--library")[0])


def test_damaged_preferences_are_named(tmp_path):
    (tmp_path / "p" / "Default").mkdir(parents=True)
    (tmp_path / "p" / "Default" / "Preferences").write_text("{not json")
    with pytest.raises(signin.SetupError, match="Preferences"):
        signin.make_profile(signin.ProfileDir(tmp_path / "p"))


@pytest.mark.parametrize("status", [404, 500, 503])
def test_check_does_not_call_a_broken_proxy_signed_out(home, lib, capsys, monkeypatch, status):
    configure(home, lib, "", REWRITE)
    monkeypatch.setattr(FakeTab, "load", lambda tab, url: signin.Page(url, status, ""))
    assert run(None, capsys, "library-login", "--check")[0] == 79


def test_a_prefix_proxys_login_host_reads_as_lapsed():
    cfg = library.Config(proxy="https://proxy.example.edu/login?url={url}", profile=signin.ProfileDir(None))
    assert cfg.at_sign_in("https://login.proxy.example.edu/login")


def test_dripped_headers_hit_the_total_time(monkeypatch):
    import socket
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def drip():
        conn, _ = listener.accept()
        try:
            for byte in b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 100:
                conn.send(bytes([byte]))
                time.sleep(0.1)
        except OSError:
            pass

    threading.Thread(target=drip, daemon=True).start()
    monkeypatch.setattr(signin, "is_public", lambda host: True)
    monkeypatch.setattr(library, "MAX_SECONDS", 1)
    start = time.monotonic()
    with pytest.raises(OSError, match="longer than"):
        library.http_get(f"http://127.0.0.1:{listener.getsockname()[1]}/")
    assert time.monotonic() - start < 5
    listener.close()


def test_the_referer_is_the_origin_only(home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib, NAMED_LOGIN, REWRITE)
    seen, real = [], FakeTab.get

    def get(tab, url, referer):
        seen.append(referer)
        return real(tab, url, referer)
    monkeypatch.setattr(FakeTab, "get", get)
    assert run(store, capsys, "add", DOI, "--library")[0] == 0
    assert seen == [f"https://{PUBLISHER}/"]


def test_an_invalid_url_is_not_printed(home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib)

    def bad(url, refused=None):
        raise http.client.InvalidURL("URL can't contain control characters. '/x?token=SECRET'")
    monkeypatch.setattr(library, "http_get", bad)
    _, out, err = run(store, capsys, "add", DOI, "--library")
    assert "SECRET" not in out + err


def test_fetch_keeps_records_written_meanwhile(home, web, store, capsys, monkeypatch):
    import json
    from paperstore import records
    assert run(store, capsys, "add", DOI)[0] == 0

    def fetch(doi):
        (store / "records.json").write_text(json.dumps({"10.5555/other": {"title": "kept"}}))
        return dict(RECORD)
    monkeypatch.setattr(records, "fetch", fetch)
    run(store, capsys, "fetch", "--refresh")
    assert "10.5555/other" in json.loads((store / "records.json").read_text())


@pytest.mark.parametrize("text, code", [
    (f"Quite another study\nLiterature\nA. Roe, {RECORD['title']}", 0),       # see below: second page
    (f"Quite another study\ndoi:{DOI}", 78),                                   # the DOI alone is not enough
    (f"{RECORD['title']}\n[1] some footnote\ndoi:{DOI}", 0),
])
def test_a_fetched_file_needs_its_title_on_the_first_page(home, lib, web, pauses, store, capsys, text, code):
    configure(home, lib)
    if code == 0 and text.startswith("Quite"):
        with __import__("pymupdf").open() as doc:
            doc.new_page().insert_text((50, 72), "Quite another study")
            doc.new_page().insert_text((50, 72), text)
            lib.pdf, code = (200, doc.tobytes()), 78
    else:
        lib.pdf = (200, a_pdf(text))
    assert run(store, capsys, "add", DOI, "--library")[0] == code


@pytest.mark.parametrize("old", ['"a" # "b"', '"The {"}quoted{"} one"'])
def test_a_file_field_that_cannot_be_replaced_whole_is_left(home, web, store, capsys, tmp_path, old):
    run(store, capsys, "add", DOI)
    refs = store / "references.bib"
    refs.write_text(refs.read_text().replace("\n}", f",\n  file = {old},\n  note = {{kept}}\n}}"))
    before = refs.read_text()
    (tmp_path / "p.pdf").write_bytes(PAPER)
    code, _, _ = run(store, capsys, "attach", "Roe2026", "--pdf", str(tmp_path / "p.pdf"))
    assert code not in (0, None) and refs.read_text() == before and not (store / "Roe2026.pdf").exists()


def test_running_from_source_without_installing():
    code = ("import importlib.metadata as m\ndef none(name): raise m.PackageNotFoundError(name)\n"
            "m.version = none\nimport paperstore.records as r\nprint(r.USER_AGENT)")
    got = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert got.stdout.startswith("paperstore/"), got.stderr


@pytest.mark.parametrize("key", ["CON", "nul", "com1", "LPT9"])
def test_a_windows_device_name_is_not_a_key(home, web, store, capsys, key):
    assert "--key" in str(run(store, capsys, "add", DOI, "--key", key)[0])
