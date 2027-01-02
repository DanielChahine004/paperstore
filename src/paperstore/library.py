"""Fetch one paper's PDF: open copies first, then the reader's own library.

One DOI per call. Open copies come from arXiv, PubMed Central (through Europe PMC), Unpaywall and
OpenAlex. The library route opens the DOI through the library's proxy in the signed-in profile
(signin.py) and downloads the publisher's PDF; library visits are at least PAUSE apart. No open copy
is asked twice. A 429 ends the attempt; a host that answers 403 or a bot check is left alone, by the
open routes and the library alike. Addresses taken from services and pages must be public web ones,
the library's PDF must be on the article page's own host, and downloads are capped. A file is handed
back only if it is a PDF with the title on its first page. The config is the user's (config_path()), never the repo's.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import threading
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
from .records import USER_AGENT

PAUSE = signin.Seconds(5.0)
MAX_BYTES, MAX_SECONDS = signin.MAX_BYTES, signin.MAX_SECONDS
REFUSED_STATUS = (403, 429)
FORBIDDEN = (".git", "references.bib")          # no repository or store above the profile
BLOCK_MARKERS = ("captcha", "are you a robot", "access denied", "request rejected", "unusual traffic", "just a moment...")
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

    NO_COPY, PUBLISHER, NOT_THE_PAPER, UNREACHABLE = 76, 77, 78, 79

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
            return self.proxy.replace("{url}", url)
        parts = urlsplit(url)
        # a rewriting proxy's spelling of a hyphen or a port is not known here, so neither is guessed
        if "-" in parts.hostname or parts.port:
            raise SystemExit(f"cannot rewrite {parts.hostname} for the proxy: a host with a hyphen or a port is not handled")
        return urlunsplit(parts._replace(scheme="https", netloc=parts.hostname.replace(".", "-") + "." + self.rewrite))

    @property
    def proxy_suffix(self) -> str:
        """What the proxy appends to the hosts it rewrites."""
        return self.rewrite or (urlsplit(self.proxy).hostname or "").removeprefix("login.")

    @property
    def trusted(self) -> list[str]:
        """The hosts the user named, which need not be public."""
        named = [urlsplit(u).hostname for u in (self.proxy, self.resolver) if u]
        under = [self.rewrite, "." + self.rewrite] if self.rewrite else []
        return [h for h in (*named, *under, *self.login_hosts) if h]

    def at_sign_in(self, url: str) -> bool:
        """Whether url is the proxy's own login address or on a host the config names for signing in."""
        parts = urlsplit(url)
        own = (self.rewrite or urlsplit(self.proxy).hostname, f"login.{self.proxy_suffix}")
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
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise SystemExit(f"{path}: not valid TOML ({e})") from e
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
    for name in ("proxy", "rewrite", "profile", "resolver", "email", "browser_python"):
        if name in data and not isinstance(data[name], str):
            return f"{name} is not a string"
    if "profile" in data and not Path(data["profile"]).expanduser().is_absolute():
        return "profile is not an absolute path (a relative one moves with the folder you are in)"
    if ("proxy" in data) == ("rewrite" in data):
        return ("both proxy and rewrite are set" if "proxy" in data else "neither proxy nor rewrite is set") + ": give one"
    proxy = data.get("proxy")
    if "proxy" in data and not ("{url}" in proxy and proxy.startswith(("https://", "http://"))):
        return 'proxy is not a "https://...{url}" address'
    if "rewrite" in data and not _is_host_name(data["rewrite"]):
        return "rewrite is not a bare host suffix"
    hosts = data.get("login_hosts", [])
    if not isinstance(hosts, list) or not all(map(_is_host_name, hosts)):
        return "login_hosts is not a list of bare host names"
    if "resolver" in data and "{doi}" not in data["resolver"]:
        return "resolver has no {doi}"
    for name in ("proxy", "resolver"):
        try:
            if name in data and not urlsplit(data[name]).hostname:
                return f"{name} has no host"
        except ValueError:
            return f"{name} is not a well-formed address"
    return None


# ---- open copies -----------------------------------------------------------------------------

def _host(url: str) -> str:
    """The only part of an address that is printed: the rest can carry a token."""
    try:
        return urlsplit(url).hostname or "(no host)"
    except ValueError:
        return "(malformed address)"


def _why(error: Exception) -> str:
    """An error as it may be printed: urllib's complaints about an address quote it."""
    return type(error).__name__ if isinstance(error, (ValueError, http.client.HTTPException)) else str(error)


class _Checked(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to an address that may be fetched and whose host has not refused."""

    def __init__(self, refused: Callable[[str], bool]):
        super().__init__()
        self.refused = refused

    def http_error_302(self, req, fp, code, msg, headers):
        """Check the next hop before urllib looks at it."""
        to = urljoin(req.full_url, headers.get("location") or headers.get("uri") or "")
        problem = signin.url_problem(to)
        if not problem and self.refused(to):
            problem = f"{_host(to)} refused earlier, not asked again"
        if problem:
            raise signin.Refused_address(problem)
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def http_get(url: str, refused: Callable[[str], bool] = lambda url: False) -> tuple[int, bytes, str]:
    """(status, body, the address that answered) of an open-access service or file, within the caps;
    OSError if it cannot be had, signin.Refused_address for an address that is not fetched, among
    them a redirect to one `refused` says has refused."""
    done: list = []

    def run() -> None:
        """Fetch, keeping the answer or the error."""
        try:
            done.append(_get(url, refused))
        except BaseException as e:  # noqa: BLE001  raised again by the caller
            done.append(e)

    # a thread, because a server that drips its headers never trips a per-read timeout
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(MAX_SECONDS)
    if not done:
        raise OSError(f"{_host(url)} took longer than {MAX_SECONDS:.0f} s")
    if isinstance(done[0], BaseException):
        raise done[0]
    return done[0]


def _get(url: str, refused: Callable[[str], bool]) -> tuple[int, bytes, str]:
    """http_get without the total time limit on headers."""
    problem = signin.url_problem(url)
    if problem:
        raise signin.Refused_address(problem)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    start, body = time.monotonic(), bytearray()
    try:
        with urllib.request.build_opener(_Checked(refused)).open(req, timeout=60) as r:
            while piece := r.read1(65536):
                body += piece
                if len(body) > MAX_BYTES:
                    raise OSError(f"{_host(url)} sent a file larger than {MAX_BYTES} bytes")
                if time.monotonic() - start > MAX_SECONDS:
                    raise OSError(f"{_host(url)} took longer than {MAX_SECONDS:.0f} s")
            return r.status, bytes(body), r.geturl()
    except urllib.error.HTTPError as e:
        return e.code, e.read(65536), e.url             # a block page says so in its body


def _answered(url: str, status: int) -> None:
    """Stop the whole attempt when told to slow down."""
    if status == 429:
        raise Refused(Refused.PUBLISHER, f"{_host(url)} answered 429 (slow down): stopped, not retried")


def _json(url: str) -> dict | None:
    """The JSON at url, None if the service has no record."""
    status, body, final = http_get(url)
    _answered(final, status)
    if status == 404:
        return None
    if status != 200:
        raise OSError(f"{_host(url)} answered HTTP {status}")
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


def _publisher_name(url: str, cfg: Config) -> str:
    """Whose address url is, the same with or without the proxy's rewriting and a leading www."""
    return _publisher_host(_host(url), cfg.proxy_suffix).removeprefix("www-")


def _spellings(hosts: list[str], cfg: Config) -> list[str]:
    """Each host as it may be asked for: with and without www, directly and rewritten by the proxy."""
    out = []
    for host in hosts:
        if host.endswith("." + cfg.proxy_suffix):               # already the proxy's spelling
            out.append(host)
            continue
        bare = host.removeprefix("www.")
        for h in (bare, "www." + bare):
            out += [h, h.replace(".", "-") + "." + cfg.proxy_suffix]
    return out


def _is_block_page(status: int, body: bytes) -> bool:
    """Whether an open route got a bot check. An article page's own scripts may name one."""
    if body.startswith(b"%PDF-") or status not in (200, 401, 503):
        return False
    html = body.decode("utf-8", "replace")
    return not _Read(html).citation and any(m in html.lower() for m in BLOCK_MARKERS)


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


def _check_answer(url: str, status: int, html: str, cfg: Config, who: str) -> None:
    """What the status and address of a library answer rule out. The status comes first; a lapsed
    sign-in is known only by its address (the proxy's, or a login_hosts one), never by what a page
    holds, so a block page is not taken for it."""
    read = _Read(html)
    article = bool(read.citation or rule_pdf_url(url, cfg.proxy_suffix))     # its scripts may name a bot check
    title = read.title.strip()[:80]
    if status in REFUSED_STATUS:
        raise Refused(Refused.PUBLISHER, f"{who} refused (HTTP {status}, {title!r}); not retried")
    if cfg.at_sign_in(url):
        raise signin.Expired(f"the library sign-in has lapsed (sent to {_host(url)}); run paperstore library-login")
    if not article and any(m in html.lower() for m in BLOCK_MARKERS) or status == 401:
        raise Refused(Refused.PUBLISHER, f"{who} refused (HTTP {status}, {title!r}); not retried")
    if status >= 500:
        raise Refused(Refused.UNREACHABLE, f"{who} failed (HTTP {status})")
    if status == 404:
        raise Refused(Refused.NO_COPY, f"{who} has nothing there (HTTP 404)")


def pdf_url(page: signin.Page, cfg: Config, publisher: str) -> str:
    """The PDF address for a landing page: its citation_pdf_url, else the publisher's rule. It is
    always on the page's own host, so a page cannot send the signed-in browser elsewhere."""
    who = f"{publisher} at {_host(page.url)}"
    _check_answer(page.url, page.status, page.html, cfg, who)
    meta = _Read(page.html).citation.get("citation_pdf_url")
    if not meta:
        rule = rule_pdf_url(page.url, cfg.proxy_suffix)
        if not rule:
            raise Refused(Refused.PUBLISHER, f"no rule for {who}: the page names no citation_pdf_url "
                                             "(if it is your library's sign-in, add the host to login_hosts)")
        return rule

    def refuse(why: str) -> Refused:
        """The refusal of the page's PDF address."""
        return Refused(Refused.PUBLISHER, f"{who} names a PDF that will not be fetched: refused address: {why}")

    try:
        at = urlsplit(page.url)
        url = urljoin(page.url, meta)
        to = urlsplit(url)
        to.port
    except ValueError:
        raise refuse("malformed") from None
    if to.scheme not in ("http", "https") or "\\" in meta or "@" in to.netloc:
        raise refuse("not a plain web address")
    # the same publisher's address with or without the proxy's rewriting, and nothing else
    if _publisher_name(url, cfg) != _publisher_name(page.url, cfg):
        raise refuse(f"{_host(url)} is not the page's host")
    if to.path.rstrip("/").endswith(("/login", "/logout")):
        raise refuse("it is a sign-in or sign-out address")
    # on the page's own host and scheme: one the browser has already checked and reached
    return urlunsplit(to._replace(scheme=at.scheme, netloc=at.netloc))


def _downloaded(got: signin.Download, cfg: Config, publisher: str) -> bytes:
    """The PDF's bytes, or why what came back is not one."""
    if got.status == 200 and got.body.startswith(b"%PDF-"):
        return got.body
    html = "" if got.body.startswith(b"%PDF-") else got.body.decode("utf-8", "replace")
    who = f"{publisher} at {_host(got.url)}"
    _check_answer(got.url, got.status, html, cfg, who)
    raise Refused(Refused.NOT_THE_PAPER, f"{who} sent a page, not a PDF (HTTP {got.status}, "
                                         f"{_Read(html).title.strip()[:80]!r})")


@contextlib.contextmanager
def _paced() -> Iterator[None]:
    """One library visit at a time, each at least PAUSE after the last ended (POSIX only)."""
    import fcntl
    stamp = _data_dir() / "library-stamp"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    with open(stamp, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        try:
            last = float(f.read() or 0)
        except ValueError:
            raise SystemExit(f"{stamp} is damaged (it holds the time of the last library visit): delete it") from None
        wait = min(PAUSE, last + PAUSE - time.time())
        if wait > 0:
            time.sleep(wait)
        try:
            yield
        finally:
            f.seek(0)
            f.truncate()
            f.write(repr(time.time()))


def _browser(cfg: Config) -> signin.Browser:
    """The browser the config names."""
    return signin.PlaywrightBrowser(cfg.browser_python, "browser_python in library.toml")


def _from_library(doi: str, cfg: Config, publisher: str, refused: dict[str, tuple[str, int]]) -> bytes:
    """One request chain through the signed-in profile; `refused` maps the publisher names that have
    refused to the host and status that did."""
    profile = signin.check_profile(cfg.profile, FORBIDDEN)
    start = (cfg.resolver.replace("{doi}", quote(doi, safe="/():;")) if cfg.resolver
             else cfg.through_proxy("https://doi.org/" + quote(doi, safe="/():;")))
    try:
        with _paced(), _browser(cfg).open(profile, cfg.trusted, _spellings([h for h, _ in refused.values()], cfg)) as tab:
            page = tab.load(start)
            name = _publisher_name(page.url, cfg)
            if name in refused:                                # the PDF is on this same host
                raise Refused(Refused.PUBLISHER, f"{publisher} at {_host(page.url)} refused an open copy "
                                                 f"(HTTP {refused[name][1]}): not asked for the PDF")
            url = pdf_url(page, cfg, publisher)
            at = urlsplit(page.url)
            got = tab.get(url, f"{at.scheme}://{at.netloc}/")      # the origin only: a path can carry a token
            return _downloaded(got, cfg, publisher)
    except signin.Refused_address as e:
        raise Refused(Refused.PUBLISHER, f"{publisher}: {e}") from e
    except signin.PageError as e:
        raise Refused(Refused.UNREACHABLE, f"{publisher} could not be reached: {e}") from e


def _identity(data: bytes, entry: Entry, folder: Path) -> tuple[Path, str | None]:
    """data as <key>.pdf in folder, and why it may not be the entry's paper."""
    path = folder / f"{entry.key}.pdf"
    path.write_bytes(data)
    try:
        return path, pdf.identity_problem(path, entry, folder, fetched=True)
    except (RuntimeError, ValueError) as e:              # what pymupdf raises for a broken file
        return path, f"the PDF cannot be read ({e})"


def fetch(entry: Entry, doi: str, cfg: Config, publisher: str, folder: Path,
          say: Callable[[str], None]) -> tuple[Path, str]:
    """(the checked PDF in folder, the route that gave it). Raises Refused, signin.Expired or
    signin.SetupError; `say` hears each route tried."""
    reasons: list[str] = []
    asked: set[str] = set()
    refused: dict[str, tuple[str, int]] = {}     # publisher name: (host, status) of a 403 or bot check

    paged: set[str] = set()                      # publisher names that sent a web page for a PDF

    def has_refused(url: str) -> bool:
        """Whether url's host is not to be asked again: it refused, or sent a web page."""
        return _publisher_name(url, cfg) in refused.keys() | paged
    unreachable = False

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
            raise OSError(f"OpenAlex did not answer: {_why(record[0])}")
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
            if url in asked or has_refused(url):
                missed(route, f"not asked again ({_host(url)})")
                continue
            asked.add(url)
            status, data, final = http_get(url, has_refused)
        except signin.Refused_address as e:
            missed(route, str(e))
            continue
        except (OSError, ValueError, http.client.HTTPException) as e:
            unreachable = True
            missed(route, f"could not be reached ({_why(e)})")
            continue
        _answered(final, status)
        if status == 403 or _is_block_page(status, data):
            refused[_publisher_name(final, cfg)] = (_host(final), status)   # whoever answered in the end
            # at 200 it may be an interstitial as well as a bot check: the library still keeps away
            if status != 200:
                missed(route, f"{_host(final)} refused (HTTP {status})")
                continue
        if status >= 500:
            unreachable = True
        if status == 200 and data.lstrip().startswith(b"<"):          # an article page or an interstitial
            paged.add(_publisher_name(final, cfg))
            missed(route, f"{_host(final)} gave a web page, not a PDF")
            continue
        if status != 200 or not data.startswith(b"%PDF-"):
            missed(route, f"{_host(url)} gave no PDF (HTTP {status})")
            continue
        path, problem = _identity(data, entry, folder)
        if problem:
            missed(route, f"{_host(url)}: {problem}")
            continue
        return path, route
    try:
        data = _from_library(doi, cfg, publisher, refused)
    except Refused as e:
        say(f"tried the library: {e}")
        listed = "; ".join([*reasons, f"library: {e}"])
        if e.code == Refused.NO_COPY and unreachable:
            raise Refused(Refused.UNREACHABLE, "not everything could be reached, so a copy may exist; " + listed) from e
        if e.code == Refused.NO_COPY:
            raise Refused(e.code, "no copy on any route; " + listed) from e
        raise
    except signin.Expired as e:                      # the last line must not hide that no open copy was found
        say(f"tried the library: {e.cause}")
        cause = e.cause.removesuffix("; run paperstore library-login")
        raise signin.Expired(f"no open copy was found ({'; '.join(reasons)}); the library route needs a sign-in, "
                             f"run paperstore library-login: {cause}") from e
    path, problem = _identity(data, entry, folder)
    if problem:
        raise Refused(Refused.NOT_THE_PAPER, f"the library's file is not the paper: {problem}")
    return path, "the library"


# ---- sign-in ---------------------------------------------------------------------------------

def login(cfg: Config, check_only: bool) -> None:
    """Sign in in a window (unless check_only), then prove it; signin.Expired if not signed in."""
    browser = _browser(cfg)
    probe = cfg.through_proxy("https://doi.org/")
    if not check_only:
        profile = signin.make_profile(cfg.profile, FORBIDDEN)
        print(f"sign in to your library in the browser window, then close it "
              f"(it closes itself after {signin.SIGN_IN_TIMEOUT / 60:.0f} minutes)", flush=True)
        with _paced():
            browser.sign_in(profile, probe, signin.SIGN_IN_TIMEOUT)

    def reached_doi_org(page: signin.Page) -> bool:
        """Signed in, the proxy passes the probe through to doi.org, rewritten or not."""
        if page.status in REFUSED_STATUS:
            raise Refused(Refused.PUBLISHER, f"{_host(page.url)} refused (HTTP {page.status}); not retried")
        if page.status == 404 or page.status >= 500:
            raise Refused(Refused.UNREACHABLE, f"{_host(page.url)} failed (HTTP {page.status}): cannot tell "
                                               "whether you are signed in")
        if page.status != 200 or cfg.at_sign_in(page.url):
            return False
        return _is_host(_publisher_host(urlsplit(page.url).hostname or "", cfg.proxy_suffix), "doi.org")

    try:
        with _paced():
            signin.session(browser, cfg.profile, probe, reached_doi_org, cfg.trusted, FORBIDDEN)
    except signin.PageError as e:
        raise Refused(Refused.UNREACHABLE, f"cannot check the sign-in: {e}") from e
    except signin.Expired as e:
        raise signin.Expired(f"{e.cause}; run paperstore library-login") from e
