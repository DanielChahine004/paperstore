"""A private browser profile that a person signs in to once, and that is then driven without a window.

No password, code or cookie value is typed, read, stored or printed here: the person signs in in a
plain browser window (the Playwright Chromium started as a program on the profile, with no automation
switch, because sign-in pages refuse an automated browser), and the session stays in the profile folder.
The folder is therefore a credential: mode 700, never in a repository, a store or a backup.

Nothing here knows about papers; another tool can use it (ProfileDir, make_profile, Browser,
PlaywrightBrowser, session, Expired, url_problem). The browser library is optional: Playwright, in the Python given
to PlaywrightBrowser (default: this one).
"""
from __future__ import annotations

import base64
import contextlib
import inspect
import ipaddress
import json
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, ContextManager, Iterator, NewType, Protocol, Sequence
from urllib.parse import urlsplit

ProfileDir = NewType("ProfileDir", Path)
Seconds = NewType("Seconds", float)

SIGN_IN_TIMEOUT = Seconds(600.0)
DRIVER_SECONDS = Seconds(300.0)        # the longest the driver is waited on for one answer
MAX_BYTES = 150_000_000                # the largest file taken from anywhere
MAX_SECONDS = Seconds(180.0)           # the longest one download may take in all
INSTALL = "pip install playwright && playwright install chromium"


class SetupError(Exception):
    """The browser or the profile cannot be used; the message names the cause."""


class PageError(Exception):
    """A page did not load or a download failed (network, not a refusal by the site)."""


class Refused_address(PageError):
    """An address that will not be fetched."""


class Expired(Exception):
    """The profile is not signed in; `cause` says what showed it, and a command should exit with EXIT."""

    EXIT = 75

    def __init__(self, cause: str):
        super().__init__(cause)
        self.cause = cause


@dataclass(frozen=True)
class Page:
    """A loaded page: the address it ended at, its HTTP status and its HTML."""

    url: str
    status: int
    html: str


@dataclass(frozen=True)
class Download:
    """The bytes at an address, with the address they came from and the HTTP status."""

    url: str
    status: int
    body: bytes


@dataclass(frozen=True)
class Session:
    """Proof that the profile is signed in: the host the check ended at (an address can carry a token)."""

    host: str


class Tab(Protocol):
    """One browser session on a profile."""

    def load(self, url: str) -> Page:
        """Open url, follow its redirects and return where it ended."""

    def get(self, url: str, referer: str) -> Download:
        """Download url with the session's cookies."""


class Browser(Protocol):
    """What the library code asks of a browser."""

    def sign_in(self, profile: ProfileDir, url: str, timeout_s: Seconds) -> bool:
        """Show a window at url and wait until it is closed; False if it had to be closed at the timeout."""

    def open(self, profile: ProfileDir, trusted: Sequence[str] = (),
             refused: Sequence[str] = ()) -> ContextManager[Tab]:
        """A session without a window on the profile. The page it loads or downloads, and each redirect
        of it, go only to public web addresses and to the `trusted` hosts (a name, or .suffix), and
        never to a `refused` host (one that has already refused). Nothing else a page does is reliably
        checked: a cross-site or nested frame, a window opened by a link or form, its images, scripts
        and requests can reach other addresses (window.open is switched off)."""


def is_public(host: str) -> bool:
    """False if host is, or resolves to, an address that is not a public unicast one; OSError if it
    does not resolve."""
    import ipaddress
    import socket
    for found in socket.getaddrinfo(host, None):
        ip = ipaddress.ip_address(found[4][0].split("%")[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip.version == 6 and ip in ipaddress.ip_network("64:ff9b::/96"):      # NAT64: judge the IPv4 behind it
            ip = ipaddress.ip_address(int(ip) & 0xffffffff)
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def url_problem(url: str, trusted=()):
    """Why url, taken from a page or a service, will not be fetched, or None; OSError if its host
    does not resolve. The host must be spelt plainly: nothing here decodes it as a fetcher might."""
    import re
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(url)
        parts.port
    except ValueError:
        return "refused address: malformed"
    host = (parts.hostname or "").rstrip(".")
    if parts.scheme not in ("http", "https") or not host:
        return f"refused address: {parts.scheme or 'no'} scheme, only http and https are fetched"
    if "\\" in url.split("?")[0] or "@" in parts.netloc:       # browsers and Python read these differently
        return "refused address: a backslash or a user name in the address"
    plain = r"[0-9a-f:.]+" if ":" in host else r"[a-z0-9_-]{1,63}(\.[a-z0-9_-]{1,63})*"
    if not re.fullmatch(plain, host):
        return "refused address: not a plain host name"
    for t in trusted:
        if host == t:
            return None
        if t.startswith(".") and host.endswith(t):
            label = host[:-len(t)]
            if label == "localhost" or re.fullmatch(r"\d+(-\d+){3}", label):
                return f"refused address: {host} is a local or numeric address through the proxy"
            return None
    if not is_public(host):
        return f"refused address: {host} is not a public host"
    return None


def make_profile(profile: ProfileDir, forbidden: Sequence[str] = (".git",)) -> ProfileDir:
    """Create the profile folder, readable by its owner alone and set to keep session cookies between
    launches; returns its resolved path. `forbidden` names what no folder above it may hold."""
    profile = _outside(profile, forbidden)
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(profile, 0o700)
    # Chromium drops session cookies when it closes unless it is to restore the last session,
    # and a library proxy's sign-in is a session cookie.
    prefs = profile / "Default" / "Preferences"
    try:
        data = json.loads(prefs.read_text(encoding="utf-8")) if prefs.exists() else {}
        data.setdefault("session", {})["restore_on_startup"] = 1
    except (ValueError, AttributeError, TypeError) as e:
        raise SetupError(f"{prefs} is damaged: delete it and sign in again") from e
    prefs.parent.mkdir(mode=0o700, exist_ok=True)
    prefs.write_text(json.dumps(data), encoding="utf-8")
    return profile


def check_profile(profile: ProfileDir, forbidden: Sequence[str] = (".git",)) -> ProfileDir:
    """The resolved profile, if it is still where a credential may be and private; before every use."""
    profile = _outside(profile, forbidden)
    if not profile.is_dir():
        raise Expired("not signed in (no profile yet)")
    if profile.stat().st_mode & 0o077:
        raise SetupError(f"the profile {profile} is a credential that others can read: chmod 700 it")
    return profile


def _outside(profile: ProfileDir, forbidden: Sequence[str]) -> ProfileDir:
    """profile with links and relative parts resolved, refused under a folder holding a forbidden name."""
    real = ProfileDir(Path(profile).resolve())
    for folder in (real, *real.parents):
        for marker in forbidden:
            if (folder / marker).exists():
                raise SetupError(f"the profile {real} is a credential and {folder} holds {marker}: put it elsewhere")
    return real


def session(browser: Browser, profile: ProfileDir, url: str, signed_in: Callable[[Page], bool],
            trusted: Sequence[str] = (), forbidden: Sequence[str] = (".git",)) -> Session:
    """Load url on the profile; the Session if signed_in accepts the page, else Expired."""
    profile = check_profile(profile, forbidden)
    with browser.open(profile, [*trusted, urlsplit(url).hostname]) as tab:
        page = tab.load(url)
    host = urlsplit(page.url).hostname or ""
    if not signed_in(page):
        raise Expired(f"not signed in (the check ended at {host}, HTTP {page.status})")
    return Session(host)


# ---- the real browser ------------------------------------------------------------------------

# Run by the browser Python: one JSON command per line in, one JSON answer per line out. Each page or
# file is taken by a navigation whose every request is paused (DevTools Fetch), so each redirect's
# address is checked and a file is read in pieces against the caps.
_SCRIPT = r"""
import sys, json, base64, re, time
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, Error
profile = sys.argv[1]

def host_only(text):
    return re.sub(r"[a-z]+://([^/\s\"'?#;]+)\S*", r"\1", text)

with sync_playwright() as p:
    if profile == "--executable":
        print(json.dumps(p.chromium.executable_path))
        sys.exit(0)
    c = p.chromium.launch_persistent_context(profile, headless=True, channel="chromium")
    c.add_init_script("window.open = () => null")     # a new window's requests would not be checked
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        a = json.loads(line)
        pg = c.new_page()
        cdp = c.new_cdp_session(pg)
        seen, got = [], {}
        main = cdp.send("Page.getFrameTree")["frameTree"]["frame"]["id"]

        def fail(rid, reason):
            try:
                cdp.send("Fetch.failRequest", {"requestId": rid, "errorReason": reason})
            except Error:
                pass                          # the request is already gone

        def paused(e):
            rid, url, mine = e["requestId"], e["request"]["url"], e["frameId"] == main
            status = e.get("responseStatusCode")
            try:
                if status is None and "responseErrorReason" not in e:
                    try:
                        host = urlsplit(url).hostname
                        problem = ("refused address: %s refused earlier, not asked again" % host
                                   if host in a["refused"] else url_problem(url, a["trusted"]))
                    except OSError:
                        if mine:
                            got["failed"] = "a host name did not resolve"
                        return fail(rid, "NameNotResolved")
                    if problem:
                        if mine:              # a refused frame (an advertisement) is only left out
                            got["refused"] = problem
                        return fail(rid, "BlockedByClient")
                elif a["op"] == "get" and mine and status is not None and not 300 <= status < 400:
                    stream = cdp.send("Fetch.takeResponseBodyAsStream", {"requestId": rid})["stream"]
                    body, start = bytearray(), time.monotonic()
                    while True:
                        piece = cdp.send("IO.read", {"handle": stream, "size": 65536})
                        data = piece["data"]
                        body += base64.b64decode(data) if piece.get("base64Encoded") else data.encode()
                        if len(body) > a["max_bytes"]:
                            got["failed"] = "the file is larger than %d bytes" % a["max_bytes"]
                            break
                        if time.monotonic() - start > a["max_seconds"]:
                            got["failed"] = "the download took longer than %d s" % a["max_seconds"]
                            break
                        if piece["eof"]:
                            got["file"] = {"url": url, "status": status, "body": base64.b64encode(body).decode()}
                            break
                    return fail(rid, "Aborted")
                cdp.send("Fetch.continueRequest", {"requestId": rid})
            except Exception as err:          # nothing a page does may end the driver
                got.setdefault("failed", type(err).__name__)
                fail(rid, "Failed")

        def received(e):
            taken[0] += e["dataLength"]
            if taken[0] > a["max_bytes"] and "failed" not in got:
                got["failed"] = "the page is larger than %d bytes" % a["max_bytes"]
                try:
                    pg.close()                # stopping the load alone leaves goto waiting for it
                except Error:
                    pass

        taken = [0]
        if a["op"] == "load":
            cdp.on("Network.dataReceived", received)
            cdp.send("Network.enable")
        cdp.on("Fetch.requestPaused", paused)
        stages = ["Request", "Response"] if a["op"] == "get" else ["Request"]
        cdp.send("Fetch.enable", {"patterns": [{"resourceType": "Document", "requestStage": s} for s in stages]})
        pg.on("response", lambda r: seen.append(r.status) if r.request.is_navigation_request() and r.frame == pg.main_frame else None)
        failed = None
        try:
            pg.goto(a["url"], wait_until="load", timeout=a["max_seconds"] * 1000, referer=a.get("referer"))
            if a["op"] == "load":
                try:                                  # script and meta-refresh redirects
                    pg.wait_for_load_state("networkidle", timeout=15000)
                except Error:
                    pass                              # a page that never goes quiet is read as it is
        except Error as err:
            failed = str(err).splitlines()[0]
        try:
            if "refused" in got:
                out = {"error": got["refused"], "refused": True}
            elif "file" in got:
                out = got["file"]
            elif "failed" in got or failed or a["op"] == "get":
                out = {"error": host_only(got.get("failed") or failed or "no file came")}
            else:
                html = pg.content()
                out = {"url": pg.url, "status": seen[-1], "html": html}
                if len(html) > a["max_bytes"]:
                    out = {"error": "the page is larger than %d bytes" % a["max_bytes"]}
        except Exception as err:
            out = {"error": host_only((str(err) or type(err).__name__).splitlines()[0])}
        pg.close()
        print(json.dumps(out), flush=True)
    c.close()
"""
DRIVER = inspect.getsource(is_public) + inspect.getsource(url_problem) + _SCRIPT


class _DriverTab:
    """A Tab that asks the running DRIVER."""

    def __init__(self, ask: Callable[[dict], dict]):
        self._ask = ask

    def load(self, url: str) -> Page:
        """Open url in the driver."""
        return Page(**self._ask({"op": "load", "url": url}))

    def get(self, url: str, referer: str) -> Download:
        """Download url through the driver."""
        out = self._ask({"op": "get", "url": url, "referer": referer})
        return Download(out["url"], out["status"], base64.b64decode(out["body"]))


class PlaywrightBrowser:
    """The Playwright Chromium, driven from `python` (default: this one). `python_setting` says, in an
    error, where the caller's user names that Python."""

    def __init__(self, python: str | None = None, python_setting: str = "the caller's Python setting"):
        self.python, self.python_setting = python or sys.executable, python_setting

    def _check_python(self) -> None:
        """SetupError unless the browser Python runs and has Playwright."""
        try:
            has = subprocess.run([self.python, "-c", "import playwright"], capture_output=True, timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError) as e:
            raise SetupError(f"cannot run the browser Python {self.python}: {type(e).__name__}") from e
        if not has:
            raise SetupError(f"no Playwright in {self.python}: {INSTALL} "
                             f"(or name a Python that has it: {self.python_setting})")

    def sign_in(self, profile: ProfileDir, url: str, timeout_s: Seconds) -> bool:
        """Start the browser as a plain program at url and wait for its window to close."""
        self._check_python()
        found = subprocess.run([self.python, "-c", DRIVER, "--executable"], capture_output=True, text=True, timeout=60)
        if found.returncode != 0:
            raise SetupError(f"cannot find the browser: {found.stderr.strip()[-300:]} ({INSTALL})")
        exe = json.loads(found.stdout)
        if not Path(exe).exists():
            raise SetupError(f"no browser at {exe}: {INSTALL}")
        env = dict(os.environ)
        if not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
            if not Path("/tmp/.X11-unix/X0").exists():
                raise SetupError("no display for the sign-in window: set DISPLAY (or WAYLAND_DISPLAY)")
            env["DISPLAY"] = ":0"
            print("paperstore: DISPLAY is not set; using the local display :0", file=sys.stderr)
        # --password-store=basic: the same cookie encryption as the automated sessions that follow
        proc = subprocess.Popen([exe, f"--user-data-dir={profile}", "--password-store=basic", "--no-first-run",
                                 "--no-default-browser-check", url],
                                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            code = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return False
        finally:
            if proc.poll() is None:
                proc.terminate()                    # Chromium saves its cookies on SIGTERM
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        if code != 0:
            raise SetupError(f"the browser window could not open (exit {code}); is a display reachable, "
                             "and is another window open on the profile?")
        return True

    @contextlib.contextmanager
    def open(self, profile: ProfileDir, trusted: Sequence[str] = (), refused: Sequence[str] = ()) -> Iterator[Tab]:
        """A headless session on the profile, closed on leaving."""
        self._check_python()
        with tempfile.TemporaryFile("w+") as errors:
            proc = subprocess.Popen([self.python, "-c", DRIVER, str(profile)], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8")
            lines: queue.Queue[str] = queue.Queue()

            def read() -> None:
                """Queue the driver's lines, and an empty one when it ends."""
                for line in proc.stdout:
                    lines.put(line)
                lines.put("")

            threading.Thread(target=read, daemon=True).start()

            def answer() -> dict:
                """The driver's next line; SetupError if it died or stayed silent."""
                try:
                    line = lines.get(timeout=DRIVER_SECONDS)
                except queue.Empty:
                    proc.kill()
                    raise SetupError(f"the browser gave no answer in {DRIVER_SECONDS:.0f} s") from None
                if not line:
                    proc.wait()
                    errors.seek(0)
                    raise SetupError("the browser could not be started (is another window open on the profile?): "
                                     + " | ".join(errors.read().strip().splitlines()[-6:])[-600:])
                return json.loads(line)

            def ask(command: dict) -> dict:
                """Send one command with the limits; PageError if the page or download failed."""
                proc.stdin.write(json.dumps({**command, "trusted": list(trusted), "refused": list(refused), "max_bytes": MAX_BYTES,
                                             "max_seconds": MAX_SECONDS}) + "\n")
                proc.stdin.flush()
                out = answer()
                if "error" in out:
                    raise (Refused_address if out.get("refused") else PageError)(out["error"])
                return out

            try:
                answer()
                yield _DriverTab(ask)
            finally:
                with contextlib.suppress(BrokenPipeError):
                    proc.stdin.close()
                try:
                    proc.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
