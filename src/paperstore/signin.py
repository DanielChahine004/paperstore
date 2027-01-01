"""A private browser profile that a person signs in to once, and that is then driven without a window.

No password, code or cookie value is typed, read, stored or printed here: the person signs in in a
plain browser window (the Playwright Chromium started as a program on the profile, with no automation
switch, because sign-in pages refuse an automated browser), and the session stays in the profile folder.
The folder is therefore a credential: mode 700, never in a repository, a store or a backup.

Nothing here knows about papers; another tool can use it (ProfileDir, make_profile, Browser,
PlaywrightBrowser, session, Expired). The browser library is optional: Playwright, in the Python given
to PlaywrightBrowser (default: this one).
"""
from __future__ import annotations

import base64
import contextlib
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, ContextManager, Iterator, NewType, Protocol

ProfileDir = NewType("ProfileDir", Path)
Seconds = NewType("Seconds", float)

SIGN_IN_TIMEOUT = Seconds(600.0)
INSTALL = "pip install playwright && playwright install chromium"


class SetupError(Exception):
    """The browser or the profile cannot be used; the message names the cause."""


class PageError(Exception):
    """A page did not load or a download failed (network, not a refusal by the site)."""


class Expired(SystemExit):
    """The profile is not signed in. Left uncaught it exits with EXIT; `cause` says what showed it."""

    EXIT = 75

    def __init__(self, cause: str):
        super().__init__(self.EXIT)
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
    """Proof that the profile is signed in: the address the check ended at."""

    url: str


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

    def open(self, profile: ProfileDir) -> ContextManager[Tab]:
        """A session without a window on the profile."""


def make_profile(profile: ProfileDir) -> None:
    """The profile folder, readable by its owner alone, set to keep session cookies between launches."""
    for folder in (profile, *profile.parents):
        for marker in (".git", "references.bib"):
            if (folder / marker).exists():
                raise SetupError(f"the profile {profile} is a credential and {folder} holds {marker}: "
                                 "put it outside every repository and store")
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(profile, 0o700)
    # Chromium drops session cookies when it closes unless it is to restore the last session,
    # and a library proxy's sign-in is a session cookie.
    prefs = profile / "Default" / "Preferences"
    data = json.loads(prefs.read_text(encoding="utf-8")) if prefs.exists() else {}
    data.setdefault("session", {})["restore_on_startup"] = 1
    prefs.parent.mkdir(mode=0o700, exist_ok=True)
    prefs.write_text(json.dumps(data), encoding="utf-8")


def session(browser: Browser, profile: ProfileDir, url: str, signed_in: Callable[[Page], bool]) -> Session:
    """Load url on the profile; the Session if signed_in accepts the page, else Expired."""
    if not profile.is_dir():
        raise Expired("not signed in (no profile yet)")
    with browser.open(profile) as tab:
        page = tab.load(url)
    if not signed_in(page):
        raise Expired(f"not signed in (the check ended at {page.url.split('?')[0]})")
    return Session(page.url)


# ---- the real browser ------------------------------------------------------------------------

# Run by the browser Python: one JSON command per line in, one JSON answer per line out.
DRIVER = r"""
import sys, json, base64
from playwright.sync_api import sync_playwright, Error
profile = sys.argv[1]
with sync_playwright() as p:
    if profile == "--executable":
        print(json.dumps(p.chromium.executable_path))
        sys.exit(0)
    b = p.chromium.launch(channel="chromium")
    agent = b.new_page().evaluate("navigator.userAgent").replace("HeadlessChrome", "Chrome")
    b.close()
    c = p.chromium.launch_persistent_context(profile, headless=True, channel="chromium", user_agent=agent)
    pg = c.new_page()
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        a = json.loads(line)
        try:
            if a["op"] == "load":
                seen = []
                pg.on("response", lambda r: seen.append(r) if r.request.is_navigation_request() and r.frame == pg.main_frame else None)
                pg.goto(a["url"], wait_until="load", timeout=60000)
                try:                                  # script and meta-refresh redirects
                    pg.wait_for_load_state("networkidle", timeout=15000)
                except Error:
                    pass                              # a page that never goes quiet is read as it is
                out = {"url": pg.url, "status": seen[-1].status, "html": pg.content()}
            else:
                r = c.request.get(a["url"], headers={"Referer": a["referer"]}, timeout=120000)
                out = {"url": r.url, "status": r.status, "body": base64.b64encode(r.body()).decode()}
        except Error as e:
            out = {"error": str(e).splitlines()[0]}
        print(json.dumps(out), flush=True)
    c.close()
"""


class _DriverTab:
    """A Tab that asks the running DRIVER."""

    def __init__(self, ask: Callable[[dict], dict]):
        self._ask = ask

    def load(self, url: str) -> Page:
        """Open url in the driver's page."""
        return Page(**self._ask({"op": "load", "url": url}))

    def get(self, url: str, referer: str) -> Download:
        """Download url through the driver's context."""
        out = self._ask({"op": "get", "url": url, "referer": referer})
        return Download(out["url"], out["status"], base64.b64decode(out["body"]))


class PlaywrightBrowser:
    """The Playwright Chromium, driven from `python` (default: this one)."""

    def __init__(self, python: str | None = None):
        self.python = python or sys.executable

    def _check_python(self) -> None:
        """SetupError unless the browser Python runs and has Playwright."""
        try:
            has = subprocess.run([self.python, "-c", "import playwright"], capture_output=True, timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError) as e:
            raise SetupError(f"cannot run the browser Python {self.python}: {type(e).__name__}") from e
        if not has:
            raise SetupError(f"no Playwright in {self.python}: {INSTALL} (or name a Python that has it, "
                             "browser_python in library.toml)")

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
    def open(self, profile: ProfileDir) -> Iterator[Tab]:
        """A headless session on the profile, closed on leaving."""
        self._check_python()
        with tempfile.TemporaryFile("w+") as errors:
            proc = subprocess.Popen([self.python, "-c", DRIVER, str(profile)], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=errors, text=True, encoding="utf-8")

            def answer() -> dict:
                """The driver's next line; SetupError with its stderr if it died."""
                line = proc.stdout.readline()
                if not line:
                    proc.wait()
                    errors.seek(0)
                    raise SetupError("the browser could not be started (is another window open on the profile?): "
                                     + " | ".join(errors.read().strip().splitlines()[-6:])[-600:])
                return json.loads(line)

            def ask(command: dict) -> dict:
                """Send one command; PageError if the page or download failed."""
                proc.stdin.write(json.dumps(command) + "\n")
                proc.stdin.flush()
                out = answer()
                if "error" in out:
                    raise PageError(out["error"])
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
