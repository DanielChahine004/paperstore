"""A local stand-in for a library proxy and the publisher pages behind it, and the Browser
protocol's test double, which talks to it over plain HTTP. Everything here is invented."""
import contextlib
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from paperstore import signin

LOGIN_PAGE = '<html><title>Sign in</title><form><input name="u"><input type="password" name="p"></form></html>'


class FakeLibrary:
    """`signed_in` stands for the profile's session; `landing` and `pdf` are what the publisher serves."""

    def __init__(self):
        self.signed_in = True
        self.landing = (200, '<html><meta name="citation_title" content="t">'
                             '<meta name="citation_pdf_url" content="/paper.pdf"></html>')
        self.pdf = (200, b"")
        self.requests = []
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
                if path == "/login":
                    if not lib.signed_in:
                        return self.send(200, LOGIN_PAGE)
                    target = parse_qs(urlsplit(self.path).query)["url"][0]
                    if target != "https://doi.org/":        # a DOI: on to the "publisher", which is here
                        target = target.replace("https://doi.org/", lib.url + "/doi/")
                    return self.send(302, "", Location=target)
                if path.startswith("/doi/"):
                    return self.send(*lib.landing)
                if path == "/paper.pdf":
                    return self.send(*lib.pdf)
                self.send(404, "none")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class _StayLocal(urllib.request.HTTPRedirectHandler):
    """Follow redirects within this machine only; one that leaves it ends the chain there."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).hostname != "127.0.0.1":
            raise urllib.error.HTTPError(newurl, 200, "left the machine", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url: str) -> tuple[int, str, bytes]:
    """(status, final address, body)."""
    try:
        with urllib.request.build_opener(_StayLocal).open(url, timeout=10) as r:
            return r.status, r.geturl(), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.geturl(), e.read()


class FakeTab:
    def load(self, url):
        status, final, body = _get(url)
        return signin.Page(final, status, body.decode("utf-8", "replace"))

    def get(self, url, referer):
        status, final, body = _get(url)
        return signin.Download(final, status, body)


class FakeBrowser:
    """`person_signs_in` is what the person does in the window."""

    def __init__(self, library, person_signs_in=True):
        self.library, self.person_signs_in, self.windows = library, person_signs_in, []

    def sign_in(self, profile, url, timeout_s):
        self.windows.append((url, timeout_s))
        self.library.signed_in = self.person_signs_in
        return True

    @contextlib.contextmanager
    def open(self, profile):
        yield FakeTab()
