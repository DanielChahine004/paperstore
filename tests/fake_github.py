"""A fake GitHub for testing the viewer in a real browser, with no sign-in.

Serves docs/ at / (with a config.js pointing the viewer at this server) and enough of
the REST API under /api for the viewer: /user, /repos/<o>/<r>, and contents GET/PUT on a
folder laid out as a paper store. Like GitHub it sends an ETag and lets browsers cache
contents for 60 s, but it sends no `Vary: Accept`, so a browser cache that ignores the
Accept header (as a phone's did) is the default here. That is the case that broke saves.

    uv run python tests/fake_github.py [store-folder]   # then open the printed URL
"""
import base64
import hashlib
import json
import re
import shutil
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

DOCS = Path(__file__).resolve().parents[1] / "docs"
REPO = "test/store"


def _put(f, data: bytes) -> None:
    """Write a file so a reader never sees it empty or half written: a temporary file beside it, then a rename."""
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(f)


def sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class FakeGitHub:
    def __init__(self, store):
        self.store = Path(store)
        self.commits = []   # (path, message) of each accepted PUT
        self.polls = 0      # device-flow polls; the second one is approved
        self.push = True    # False: a read-only collaborator
        self.conflicts = 0  # this many PUTs answer 409, as if someone else saved first
        self.signed_out = False   # every API call answers 401
        self.repos = {}     # other readable repositories: {"owner/name": {branch: folder}}
        self.others = []    # files someone else changed, one per commit of theirs (their_edit)
        self.reads = []     # (repo, ref, path) read from those
        self.study_push = True   # False: a read-only collaborator on those
        self.moves = {}      # repo -> files someone else changed on its main branch (their_study_edit)
        self.lock = threading.Lock()
        fake = self

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(DOCS), **k)

            def log_message(self, *a):
                pass

            def send(self, code, body=b"", ctype="application/json", headers=()):
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def api(self):
                u = urlsplit(self.path)
                return u.path[len("/api"):] if u.path.startswith("/api/") else None

            def do_GET(self):
                if urlsplit(self.path).path == "/config.js":
                    base = f"http://{self.headers['Host']}"
                    cfg = {"repo": REPO, "branch": "main", "auth": base + "/auth", "demo": "demo/", "api": base + "/api"}
                    return self.send(200, f"window.PAPERSTORE = {json.dumps(cfg)};".encode(), "text/javascript")
                p = self.api()
                if p is None:
                    return super().do_GET()
                if fake.signed_out or not self.headers.get("Authorization", "").startswith("Bearer "):
                    return self.send(401, {"message": "Requires authentication"})
                if p == "/user":
                    return self.send(200, {"login": "tester"})
                if p == f"/repos/{REPO}/commits/main":   # how an open page asks whether the branch has moved
                    return self.send(200, f"{len(fake.others):040x}".encode(), "text/plain")
                m = re.fullmatch(rf"/repos/{REPO}/compare/([0-9a-f]+)\.\.\.([0-9a-f]+)", p)
                if m:
                    return self.send(200, {"files": [{"filename": f} for f in fake.others[int(m[1], 16):int(m[2], 16)]]})
                m = re.fullmatch(r"/repos/([^/]+/[^/]+)/commits/main", p)
                if m and m[1] in fake.repos:
                    return self.send(200, f"{len(fake.moves.get(m[1], [])):040x}".encode(), "text/plain")
                m = re.fullmatch(r"/repos/([^/]+/[^/]+)/compare/([0-9a-f]+)\.\.\.([0-9a-f]+)", p)
                if m and m[1] in fake.repos:
                    return self.send(200, {"files": [{"filename": f} for f in fake.moves.get(m[1], [])[int(m[2], 16):int(m[3], 16)]]})
                m = re.fullmatch(r"/repos/([^/]+/[^/]+)(?:/contents/(.*))?", p)
                repo = m and m.group(1)
                if repo == REPO and m.group(2) is None:
                    return self.send(200, {"full_name": REPO, "permissions": {"push": fake.push, "admin": False}})
                if repo in fake.repos and m.group(2) is None:
                    return self.send(200, {"full_name": repo, "permissions": {"push": fake.study_push, "admin": False}})
                if not m or m.group(2) is None:
                    return self.send(404, {"message": "Not Found"})
                rel = unquote(m.group(2))
                if repo == REPO:
                    root = fake.store
                else:   # another repository: a folder per branch, a commit's ref reading the main one
                    ref = (parse_qs(urlsplit(self.path).query).get("ref") or ["main"])[0]
                    branches = fake.repos.get(repo, {})
                    root = branches.get(ref) or (branches.get("main") if re.fullmatch(r"[0-9a-f]{7,40}", ref) else None)
                    if root is None:
                        return self.send(404, {"message": "Not Found"})
                    fake.reads.append((repo, ref, rel))
                f = Path(root) / rel
                if f.is_dir():
                    return self.send(200, [{"name": c.name, "path": f"{rel}/{c.name}", "type": "dir" if c.is_dir() else "file"} for c in sorted(f.iterdir())])
                if not f.is_file():
                    return self.send(404, {"message": "Not Found"})
                with fake.lock:
                    data = f.read_bytes()
                etag = f'"{sha(data)}{"r" if "raw" in self.headers.get("Accept", "") else "j"}"'
                if self.headers.get("If-None-Match") == etag:
                    return self.send(304, headers=[("ETag", etag)])
                cache = [("ETag", etag), ("Cache-Control", "private, max-age=60, s-maxage=60")]
                if "raw" in self.headers.get("Accept", ""):
                    return self.send(200, data, "application/octet-stream", cache)
                return self.send(200, {"name": f.name, "path": rel, "sha": sha(data), "size": len(data), "type": "file",
                                       "encoding": "base64", "content": base64.encodebytes(data).decode()}, headers=cache)

            def do_POST(self):   # the sign-in helper's device flow (worker/worker.js)
                path = urlsplit(self.path).path
                if path == "/auth/device":
                    return self.send(200, {"device_code": "dev123", "user_code": "ABCD-1234", "verification_uri": "https://github.com/login/device",
                                           "interval": 1, "expires_in": 900})
                if path == "/auth/device/poll":
                    fake.polls += 1
                    if fake.polls < 2:
                        return self.send(200, {"error": "authorization_pending"})
                    return self.send(200, {"access_token": "fake-device-token", "refresh_token": "r", "expires_in": 28800})
                return self.send(404, {"message": "Not Found"})

            def do_PUT(self):
                p = self.api()
                m = p and re.fullmatch(r"/repos/([^/]+/[^/]+)/contents/(.*)", p)
                if not m or (m[1] != REPO and not (m[1] in fake.repos and fake.study_push)):
                    return self.send(404, {"message": "Not Found"})
                root = fake.store if m[1] == REPO else Path(fake.repos[m[1]]["main"])
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                f = root / unquote(m[2])
                with fake.lock:
                    if fake.conflicts:
                        fake.conflicts -= 1
                        return self.send(409, {"message": "is at another sha"})
                    current = sha(f.read_bytes()) if f.exists() else None
                    if body.get("sha") != current:
                        return self.send(409 if current else 422, {"message": "sha does not match"})
                    data = base64.b64decode(body["content"])
                    f.parent.mkdir(parents=True, exist_ok=True)
                    _put(f, data)
                    fake.commits.append((str(f.relative_to(root)).replace("\\", "/"), body["message"]))
                return self.send(200, {"content": {"sha": sha(data)}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def their_edit(self, rel, change):
        """Someone else's commit: change(data) edits the JSON file `rel` in place."""
        f = self.store / rel
        with self.lock:
            data = json.loads(f.read_text(encoding="utf-8"))
            change(data)
            _put(f, json.dumps(data).encode("utf-8"))
            self.others.append(rel)

    def their_study_edit(self, repo, rel, change):
        """Someone else's commit on another repository's main: change(data) edits the JSON file `rel`."""
        f = Path(self.repos[repo]["main"]) / rel
        with self.lock:
            data = json.loads(f.read_text(encoding="utf-8"))
            change(data)
            _put(f, json.dumps(data).encode("utf-8"))
            self.moves.setdefault(repo, []).append(rel)

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.server.shutdown()


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else DOCS / "demo"
    tmp = Path(tempfile.mkdtemp()) / "store"
    shutil.copytree(src, tmp)
    g = FakeGitHub(tmp).start()
    print(f"{g.url}  (store copy: {tmp}; any token works, set localStorage ps.token)")
    threading.Event().wait()
