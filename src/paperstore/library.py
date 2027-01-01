"""Fetch one paper's PDF: open copies first, then the reader's own library.

One DOI per call. Open copies come from arXiv, PubMed Central (through Europe PMC), Unpaywall and
OpenAlex. The library route opens the DOI through the library's proxy in the signed-in profile
(signin.py) and downloads the publisher's PDF; library fetches are at least PAUSE apart, and a
refusal or block page ends the attempt without a retry. A file is handed back only if it is a PDF
whose first pages show the DOI or title. The config is the user's (config_path()), never the repo's.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import time
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from . import pdf, signin
from .bib import Entry

PAUSE = signin.Seconds(5.0)
BROWSER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
REFUSED_STATUS = (401, 403, 429, 503)
BLOCK_MARKERS = ("captcha", "are you a robot", "access denied", "request rejected", "unusual traffic", "just a moment...")
SIGN_IN_PATH = re.compile(r"/(login|signin|sign-in|sso|saml2?|oauth2?|idp)\b", re.I)
EXAMPLE = '''    proxy = "https://library.example.edu/login?url={url}"   # your library's sign-in prefix
    # or, instead of proxy, for a proxy that rewrites host names:
    # rewrite = "ezproxy.library.example.edu"
    # login_hosts = ["login.lib.example.edu"]   # landing here means the sign-in has lapsed
    # email = "you@example.org"        # your address, sent to Unpaywall, which requires one
    # resolver = "https://.../{doi}"   # opened instead of the proxy's doi.org page
    # profile = "~/.local/share/paperstore/library-profile"
    # browser_python = "/path/to/python/with/playwright"'''


class Refused(Exception):
    """No file: `code` is the exit status, the message one line saying why."""

    NO_COPY, PUBLISHER, NOT_THE_PAPER = 76, 77, 78

    def __init__(self, code: int, cause: str):
        super().__init__(" ".join(cause.split()))
        self.code = code


# ---- config ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Config:
    """library.toml."""

    profile: signin.ProfileDir
    proxy: str | None = None        # a sign-in prefix holding {url}; exactly one of proxy and rewrite
    rewrite: str | None = None      # the suffix of a proxy that serves a-b-org.<suffix> for a.b.org
    login_hosts: tuple[str, ...] = ()
    resolver: str | None = None
    email: str | None = None
    browser_python: str | None = None

    def through_proxy(self, url: str) -> str:
        """url behind the library's sign-in."""
        if self.proxy:
            return self.proxy.format(url=url)
        parts = urlsplit(url)
        # a rewriting proxy's spelling of a hyphen or a port is not known here, so neither is guessed
        if "-" in parts.hostname or parts.port:
            raise SystemExit(f"cannot rewrite {parts.netloc} for the proxy: a host with a hyphen or a port is not handled")
        return urlunsplit(parts._replace(scheme="https", netloc=parts.hostname.replace(".", "-") + "." + self.rewrite))

    @property
    def proxy_suffix(self) -> str:
        """What the proxy appends to the hosts it rewrites."""
        return self.rewrite or (urlsplit(self.proxy).hostname or "").removeprefix("login.")

    def at_sign_in(self, url: str) -> bool:
        """Whether url is the proxy's own login address or on a host the config names for signing in."""
        parts = urlsplit(url)
        own = (self.rewrite, f"login.{self.rewrite}") if self.rewrite else (urlsplit(self.proxy).hostname,)
        return parts.hostname in self.login_hosts or parts.hostname in own and parts.path.rstrip("/").endswith("/login")


def config_path() -> Path:
    """~/.config/paperstore/library.toml (XDG_CONFIG_HOME moves ~/.config)."""
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "paperstore" / "library.toml"


def _data_dir() -> Path:
    """Where the profile and the pause stamp live by default."""
    return Path.home() / ".local" / "share" / "paperstore"


def load_config() -> Config:
    """The user's library, or exit with what to write."""
    path = config_path()
    if not path.exists():
        raise SystemExit(f"--library needs a library: write {path} with\n{EXAMPLE}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    problem = _config_problem(data)
    if problem:
        raise SystemExit(f"{path}: {problem}; it takes\n{EXAMPLE}")
    data["login_hosts"] = tuple(h.lower() for h in data.get("login_hosts", ()))
    if "rewrite" in data:
        data["rewrite"] = data["rewrite"].lower()
    profile = Path(data.pop("profile", _data_dir() / "library-profile")).expanduser()
    return Config(profile=signin.ProfileDir(profile), **data)


def _is_host_name(text: object) -> bool:
    """Whether text is a bare host name: no scheme, port or path."""
    return isinstance(text, str) and bool(re.fullmatch(r"[\w-]+(\.[\w-]+)+", text))


def _config_problem(data: dict) -> str | None:
    """Why library.toml cannot be used, or None."""
    unknown = set(data) - set(Config.__dataclass_fields__)
    if unknown:
        return f"unknown setting(s) {', '.join(sorted(unknown))}"
    if ("proxy" in data) == ("rewrite" in data):
        return ("both proxy and rewrite are set" if "proxy" in data else "neither proxy nor rewrite is set") + ": give one"
    proxy = data.get("proxy")
    if "proxy" in data and not (isinstance(proxy, str) and "{url}" in proxy and proxy.startswith(("https://", "http://"))):
        return 'proxy is not a "https://...{url}" address'
    if "rewrite" in data and not _is_host_name(data["rewrite"]):
        return "rewrite is not a bare host suffix"
    hosts = data.get("login_hosts", [])
    if not isinstance(hosts, list) or not all(map(_is_host_name, hosts)):
        return "login_hosts is not a list of bare host names"
    if "resolver" in data and "{doi}" not in data["resolver"]:
        return "resolver has no {doi}"
    return None


# ---- open copies -----------------------------------------------------------------------------

def http_get(url: str) -> tuple[int, bytes]:
    """(status, body) of an open-access service or file; OSError if it cannot be reached."""
    agent = BROWSER_AGENT if not urlsplit(url).hostname.startswith("api.") else "paperstore/0.1"
    req = urllib.request.Request(url, headers={"User-Agent": agent})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def _json(url: str) -> dict | None:
    """The JSON at url, None if the service has no record."""
    status, body = http_get(url)
    if status == 404:
        return None
    if status != 200:
        raise OSError(f"HTTP {status}")
    return json.loads(body)


def _arxiv(doi: str, cfg: Config, openalex: Callable[[], dict]) -> str | None:
    """arXiv's PDF for an arXiv DOI, or for a copy OpenAlex lists there."""
    m = re.match(r"10\.48550/arxiv\.(.+)", doi, re.I)
    if m:
        return "https://arxiv.org/pdf/" + m.group(1)
    for loc in openalex().get("locations") or []:
        for url in (loc.get("pdf_url"), loc.get("landing_page_url")):
            m = re.match(r"https?://arxiv\.org/(?:abs|pdf)/(.+?)(?:\.pdf)?$", url or "")
            if m:
                return "https://arxiv.org/pdf/" + m.group(1)
    return None


def _pmc(doi: str, cfg: Config, openalex: Callable[[], dict]) -> str | None:
    """The open PDF Europe PMC lists for the DOI."""
    data = _json("https://www.ebi.ac.uk/europepmc/webservices/rest/search?resultType=core&format=json&query="
                 + quote(f'DOI:"{doi}"')) or {}
    for hit in (data.get("resultList") or {}).get("result") or []:
        for f in (hit.get("fullTextUrlList") or {}).get("fullTextUrl") or []:
            if f.get("documentStyle") == "pdf" and f.get("availabilityCode") in ("OA", "F"):
                return f.get("url")
    return None


def _unpaywall(doi: str, cfg: Config, openalex: Callable[[], dict]) -> str | None:
    """Unpaywall's best open PDF."""
    data = _json(f"https://api.unpaywall.org/v2/{quote(doi)}?email={quote(cfg.email)}")
    return ((data or {}).get("best_oa_location") or {}).get("url_for_pdf")


def _openalex(doi: str, cfg: Config, openalex: Callable[[], dict]) -> str | None:
    """OpenAlex's best open PDF."""
    return (openalex().get("best_oa_location") or {}).get("pdf_url")


OPEN_ROUTES = (("arXiv", _arxiv), ("PubMed Central", _pmc), ("Unpaywall", _unpaywall), ("OpenAlex", _openalex))


# ---- the library -----------------------------------------------------------------------------

def _publisher_host(host: str, proxy_suffix: str) -> str:
    """The host with a rewriting proxy's suffix removed and dots as hyphens, as such proxies write them."""
    return host.removesuffix("." + proxy_suffix).replace(".", "-")


def _is_host(host: str, domain: str) -> bool:
    """Whether a _publisher_host is domain or a subdomain of it."""
    d = domain.replace(".", "-")
    return host == d or host.endswith("-" + d)


# (publisher's host, article path, PDF address from the match). AIP has none: its PDF address cannot be
# derived from the article's, so it is reached only through the page's citation_pdf_url.
PUBLISHERS = (
    ("ieeexplore.ieee.org", r"/(?:abstract/)?document/(\d+)/?$", "/stampPDF/getPDF.jsp?tp=&arnumber={0}&ref="),
    ("sciencedirect.com", r"/science/article/(?:abs/)?pii/(\w+)/?$", "/science/article/pii/{0}/pdfft?download=true"),
    ("link.springer.com", r"/(?:article|chapter)/(10\.\d+/.+?)/?$", "/content/pdf/{0}.pdf"),
    ("iopscience.iop.org", r"/article/(10\.\d+/.+?)(?:/meta)?/?$", "/article/{0}/pdf"),
    ("onlinelibrary.wiley.com", r"/doi/(?:full/|abs/|epdf/)?(10\.\d+/.+?)/?$", "/doi/pdfdirect/{0}?download=true"),
)


def rule_pdf_url(url: str, proxy_suffix: str) -> str | None:
    """The PDF address a publisher's rule gives for an article page, or None."""
    parts = urlsplit(url)
    host = _publisher_host(parts.hostname or "", proxy_suffix)
    for domain, path, target in PUBLISHERS:
        m = re.search(path, parts.path)
        if m and _is_host(host, domain):
            return urljoin(url, target.format(*m.groups()))
    return None


class _Read(HTMLParser):
    """A page's citation_* metas, its title, and whether it asks for a password."""

    def __init__(self, html: str):
        super().__init__()
        self.citation: dict[str, str] = {}
        self.title, self.password, self._in_title = "", False, False
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        """Note metas, the title's start and password fields."""
        a = dict(attrs)
        if tag == "meta" and (a.get("name") or "").startswith("citation_"):
            self.citation[a["name"]] = a.get("content") or ""
        elif tag == "input" and (a.get("type") or "").lower() == "password":
            self.password = True
        self._in_title = tag == "title"

    def handle_data(self, data: str) -> None:
        """Collect the title."""
        if self._in_title:
            self.title += data

    def handle_endtag(self, tag: str) -> None:
        """The title ends."""
        self._in_title = False


def _check_signed_in(url: str, read: _Read, article: bool, cfg: Config) -> None:
    """Expired if this is the proxy's or a single sign-on page. An article page may carry a hidden
    sign-in form of its own, so only a known sign-in address overrides being one."""
    parts = urlsplit(url)
    if cfg.at_sign_in(url) or not article and (read.password or SIGN_IN_PATH.search(parts.path)):
        raise signin.Expired(f"the library sign-in has lapsed (sent to {parts.hostname}); run paperstore library-login")


def _blocked(status: int, html: str) -> bool:
    """A refusal status or a bot-check page."""
    low = html.lower()
    return status in REFUSED_STATUS or any(m in low for m in BLOCK_MARKERS)


def pdf_url(page: signin.Page, cfg: Config, publisher: str) -> str:
    """The PDF address for a landing page: its citation_pdf_url, else the publisher's rule."""
    read = _Read(page.html)
    rule = rule_pdf_url(page.url, cfg.proxy_suffix)
    article = bool(read.citation or rule)
    _check_signed_in(page.url, read, article, cfg)
    host = urlsplit(page.url).hostname
    who = f"{publisher} at {host}"
    if page.status == 404:
        raise Refused(Refused.NO_COPY, f"{who} has no such page (HTTP 404)")
    if page.status in REFUSED_STATUS or not article and _blocked(page.status, page.html):
        raise Refused(Refused.PUBLISHER, f"{who} refused the page (HTTP {page.status}, {read.title.strip()!r}); not retried")
    meta = read.citation.get("citation_pdf_url")
    if not meta:
        if not rule:
            raise Refused(Refused.PUBLISHER, f"no rule for {who}: the page names no citation_pdf_url")
        return rule
    url = urljoin(page.url, meta)
    # a rewriting proxy leaves some meta links pointing at the publisher, outside the sign-in
    at, to = urlsplit(page.url), urlsplit(url)
    if at.hostname != to.hostname and _publisher_host(at.hostname, cfg.proxy_suffix) == _publisher_host(to.hostname, cfg.proxy_suffix):
        url = urlunsplit(to._replace(scheme=at.scheme, netloc=at.netloc))
    return url


def _downloaded(got: signin.Download, cfg: Config, publisher: str) -> bytes:
    """The PDF's bytes, or why what came back is not one."""
    if got.body.startswith(b"%PDF-"):
        return got.body
    html = got.body.decode("utf-8", "replace")
    read = _Read(html)
    _check_signed_in(got.url, read, bool(read.citation), cfg)
    who = f"{publisher} at {urlsplit(got.url).hostname}"
    if got.status == 404:
        raise Refused(Refused.NO_COPY, f"{who} has no PDF there (HTTP 404)")
    if _blocked(got.status, "" if read.citation else html):
        raise Refused(Refused.PUBLISHER, f"{who} refused the PDF (HTTP {got.status}, {read.title.strip()!r}); not retried")
    raise Refused(Refused.NOT_THE_PAPER, f"{who} sent a page, not a PDF (HTTP {got.status}, {read.title.strip()!r})")


@contextlib.contextmanager
def _paced() -> Iterator[None]:
    """One library fetch at a time, each at least PAUSE after the last ended (POSIX only)."""
    import fcntl
    stamp = _data_dir() / "library-stamp"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    with open(stamp, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        last = float(f.read() or 0)
        wait = min(PAUSE, last + PAUSE - time.time())
        if wait > 0:
            time.sleep(wait)
        try:
            yield
        finally:
            f.seek(0)
            f.truncate()
            f.write(repr(time.time()))


def _from_library(doi: str, cfg: Config, publisher: str) -> bytes:
    """One request chain through the signed-in profile."""
    if not cfg.profile.is_dir():
        raise signin.Expired("the library has never been signed in to; run paperstore library-login")
    start = (cfg.resolver.format(doi=quote(doi, safe="/():;")) if cfg.resolver
             else cfg.through_proxy("https://doi.org/" + quote(doi, safe="/():;")))
    browser = signin.PlaywrightBrowser(cfg.browser_python)
    try:
        with _paced(), browser.open(cfg.profile) as tab:
            page = tab.load(start)
            got = tab.get(pdf_url(page, cfg, publisher), page.url)
            return _downloaded(got, cfg, publisher)
    except signin.PageError as e:
        raise Refused(Refused.NO_COPY, str(e)) from e


def _identity(data: bytes, entry: Entry, folder: Path) -> tuple[Path, str | None]:
    """data as <key>.pdf in folder, and why it may not be the entry's paper."""
    path = folder / f"{entry.key}.pdf"
    path.write_bytes(data)
    try:
        return path, pdf.identity_problem(path, entry, folder)
    except (RuntimeError, ValueError) as e:              # what pymupdf raises for a broken file
        return path, f"the PDF cannot be read ({e})"


def fetch(entry: Entry, doi: str, cfg: Config, publisher: str, folder: Path,
          say: Callable[[str], None]) -> tuple[Path, str]:
    """(the checked PDF in folder, the route that gave it). Raises Refused or signin.Expired;
    `say` hears each route tried."""
    reasons = []

    def missed(route: str, why: str) -> None:
        """Record and report a route that gave nothing."""
        reasons.append(f"{route}: {why}")
        say(f"tried {route}: {why}")

    record: list = []

    def openalex() -> dict:
        """The DOI's OpenAlex work, asked once; {} if OpenAlex has none."""
        if not record:
            try:
                record.append(_json("https://api.openalex.org/works/https://doi.org/" + quote(doi)) or {})
            except (OSError, ValueError, http.client.HTTPException) as e:
                record.append(e)
        if isinstance(record[0], Exception):
            raise OSError(f"OpenAlex did not answer: {record[0]}")
        return record[0]

    for route, find in OPEN_ROUTES:
        if find is _unpaywall and not cfg.email:
            missed(route, "skipped, no email in library.toml")
            continue
        try:
            url = find(doi, cfg, openalex)
            if not url:
                missed(route, "no open copy listed")
                continue
            status, data = http_get(url)
        except (OSError, ValueError, http.client.HTTPException) as e:
            missed(route, f"failed ({e})")
            continue
        if not data.startswith(b"%PDF-"):
            missed(route, f"{url} gave no PDF (HTTP {status})")
            continue
        path, problem = _identity(data, entry, folder)
        if problem:
            missed(route, f"{url}: {problem}")
            continue
        return path, route
    try:
        data = _from_library(doi, cfg, publisher)
    except Refused as e:
        say(f"tried the library: {e}")
        if e.code == Refused.NO_COPY:
            raise Refused(e.code, "no copy on any route; " + "; ".join([*reasons, f"library: {e}"])) from e
        raise
    path, problem = _identity(data, entry, folder)
    if problem:
        raise Refused(Refused.NOT_THE_PAPER, f"the library's file is not the paper: {problem}")
    return path, "the library"


# ---- sign-in ---------------------------------------------------------------------------------

def login(cfg: Config, check_only: bool) -> None:
    """Sign in in a window (unless check_only), then prove it; signin.Expired if not signed in."""
    browser = signin.PlaywrightBrowser(cfg.browser_python)
    probe = cfg.through_proxy("https://doi.org/")
    if not check_only:
        signin.make_profile(cfg.profile)
        print(f"sign in to your library in the browser window, then close it "
              f"(it closes itself after {signin.SIGN_IN_TIMEOUT / 60:.0f} minutes)", flush=True)
        browser.sign_in(cfg.profile, probe, signin.SIGN_IN_TIMEOUT)

    def reached_doi_org(page: signin.Page) -> bool:
        """Signed in, the proxy passes the probe through to doi.org, rewritten or not."""
        return _is_host(_publisher_host(urlsplit(page.url).hostname or "", cfg.proxy_suffix), "doi.org")

    try:
        signin.session(browser, cfg.profile, probe, reached_doi_org)
    except signin.PageError as e:
        raise SystemExit(f"cannot check the sign-in: {e}") from e
    except signin.Expired as e:
        raise signin.Expired(f"{e.cause}; run paperstore library-login") from e
