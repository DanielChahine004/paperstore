"""A local stand-in for a library proxy and the publisher pages behind it, and the Browser
protocol's test double, which talks to it over plain HTTP. Everything here is invented."""
import contextlib
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urljoin, urlsplit

from paperstore import signin

SUFFIX = "ezproxy.library.example.edu"         # a host-rewriting proxy's suffix
LOGIN_HOST = "login.lib.example.edu"           # where it sends a lapsed session: not under the suffix
PUBLISHER = "publisher-example-org." + SUFFIX
LOGIN_PAGE = '<html><title>Sign in</title><form><input name="u"><input type="password" name="p"></form></html>'


class FakeLibrary:
    """`signed_in` stands for the profile's session; `landing` and `pdf` are what the publisher serves."""

    def __init__(self):
        self.signed_in = True
        self.login_page = LOGIN_PAGE
        self.landing = (200, '<html><meta name="citation_title" content="t">'
                             '<meta name="citation_pdf_url" content="/paper.pdf"></html>')
        self.pdf = (200, b"")
        self.requests = []
        self.redirect = None                   # where /doi/ sends when its status is a redirect
        lib = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, status, body, **headers):
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body if isinstance(body, bytes) else body.encode())

            def do_GET(self):
                lib.requests.append(self.path)
                path = urlsplit(self.path).path
                host = self.headers.get("Host", "").split(":")[0]
                if host == LOGIN_HOST:
                    return self.send(200, lib.login_page)
                if host.endswith("." + SUFFIX):              # the rewriting proxy
                    if not lib.signed_in:
                        return self.send(302, "", Location=f"https://{LOGIN_HOST}/app/start")
                    if path == "/":
                        return self.send(200, "<html>doi.org</html>")
                    if host == "doi-org." + SUFFIX:
                        return self.send(302, "", Location=f"https://{PUBLISHER}/doi{path}")
                if path == "/login":
                    if not lib.signed_in:
                        return self.send(200, LOGIN_PAGE)
                    target = parse_qs(urlsplit(self.path).query)["url"][0]
                    if target != "https://doi.org/":        # a DOI: on to the "publisher", which is here
                        target = target.replace("https://doi.org/", lib.url + "/doi/")
                    return self.send(302, "", Location=target)
                if path.startswith("/doi/"):
                    extra = {"Location": lib.redirect} if lib.redirect else {}
                    return self.send(*lib.landing, **extra)
                if path == "/paper.pdf":
                    return self.send(*lib.pdf)
                self.send(404, "none")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hand every redirect back to _get."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get(library: FakeLibrary, url: str) -> tuple[int, str, bytes]:
    """(status, final address, body). Addresses under example.edu are served by the fake, under their own
    Host name; a redirect anywhere else off this machine ends the chain there."""
    opener = urllib.request.build_opener(_NoRedirect)
    for _ in range(10):
        parts = urlsplit(url)
        headers, target = {}, url
        if parts.hostname.endswith(".example.edu"):
            headers = {"Host": parts.hostname}
            target = library.url + parts.path + ("?" + parts.query if parts.query else "")
        elif parts.hostname != "127.0.0.1":
            return 200, url, b""
        try:
            with opener.open(urllib.request.Request(target, headers=headers), timeout=10) as r:
                return r.status, url, r.read()
        except urllib.error.URLError as e:
            if not isinstance(e, urllib.error.HTTPError):
                raise signin.PageError(str(e.reason)) from e        # as the real browser reports it
            if e.code not in (301, 302):
                return e.code, url, e.read()
            url = urljoin(url, e.headers["Location"])
    raise AssertionError("redirect loop")


class FakeTab:
    """The Tab double."""

    def __init__(self, library: FakeLibrary):
        self.library = library

    def load(self, url):
        status, final, body = _get(self.library, url)
        return signin.Page(final, status, body.decode("utf-8", "replace"))

    def get(self, url, referer):
        status, final, body = _get(self.library, url)
        return signin.Download(final, status, body)


class FakeBrowser:
    """`person_signs_in` is what the person does in the window."""

    def __init__(self, library, person_signs_in=True):
        self.library, self.person_signs_in, self.windows, self.refused = library, person_signs_in, [], []

    def sign_in(self, profile, url, timeout_s):
        self.windows.append((url, timeout_s))
        self.library.signed_in = self.person_signs_in
        return True

    @contextlib.contextmanager
    def open(self, profile, trusted=(), refused=()):
        self.refused = list(refused)
        yield FakeTab(self.library)
