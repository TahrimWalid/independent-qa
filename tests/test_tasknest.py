"""The demo app must keep exactly its six planted bugs, and --clean must have none of them."""
import http.cookiejar
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from conftest import ROOT

APP = ROOT / "assets" / "tasknest.py"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(params=["seeded", "clean"])
def app(request):
    port = free_port()
    args = [sys.executable, str(APP), "--port", str(port)] + (["--clean"] if request.param == "clean" else [])
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env={"QA_USER_EMAIL": "qa@example.test", "QA_USER_PASSWORD": "TaskNest-pass-1"})
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/", timeout=1)
            break
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.05)
    yield request.param, base
    proc.terminate()
    proc.wait(timeout=5)


class Client:
    def __init__(self, base):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                                  NoRedirect())

    def req(self, path, data=None):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        try:
            r = self.opener.open(self.base + path, data=body, timeout=10)
            return r.status, r.read().decode(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), dict(e.headers)

    def signup(self, name, email, pw="password-123"):
        return self.req("/signup", {"name": name, "email": email, "password": pw})


def test_planted_bugs_present_only_when_seeded(app):
    mode, base = app
    seeded = mode == "seeded"

    # (1) empty name -> Profile 500
    a = Client(base)
    assert a.signup("", "empty@example.test")[0] in (303, 400)
    if seeded:
        assert a.req("/profile")[0] == 500
    else:
        assert a.signup("", "empty@example.test")[0] == 400

    # (2) logged-out export of everyone's tasks
    status, body, _ = Client(base).req("/tasks/export")
    if seeded:
        assert status == 200 and "qa@example.test" in body
    else:
        assert status == 303

    # (3) Create button hidden on narrow screens
    u = Client(base)
    assert u.req("/login", {"email": "qa@example.test", "password": "TaskNest-pass-1"})[0] == 303
    page = u.req("/dashboard")[1]
    assert ("display:none" in page) == seeded

    # (4) count stale after delete
    u.req("/tasks", {"title": "temp"})
    page = u.req("/dashboard")[1]
    tid = page.split('action="/tasks/')[-1].split("/delete")[0]
    u.req(f"/tasks/{tid}/delete", {})
    assert ("You have 3 tasks" in u.req("/dashboard")[1]) == seeded

    # (5) too-long title clears the input
    status, page, _ = u.req("/tasks", {"title": "x" * 81})
    assert status == 400 and "too long" in page
    assert ('value="' + "x" * 81 + '"' in page) == (not seeded)

    # (6) cross-account delete
    b = Client(base)
    b.signup("Bea", "bea@example.test")
    b.req("/tasks", {"title": "bea's task"})
    victim = b.req("/dashboard")[1].split('action="/tasks/')[-1].split("/delete")[0]
    u.req(f"/tasks/{victim}/delete", {})
    assert ("bea&#x27;s task" in b.req("/dashboard")[1]) == (not seeded)


def test_clean_build_basics(app):
    mode, base = app
    c = Client(base)
    assert c.req("/login", {"email": "qa@example.test", "password": "wrong"})[0] == 401
    status, _, headers = c.req("/login", {"email": "qa@example.test", "password": "TaskNest-pass-1"})
    assert status == 303 and "HttpOnly" in headers["Set-Cookie"]
    assert c.req("/dashboard")[2].get("X-Content-Type-Options") == "nosniff"
    assert c.signup("X", "not-an-email")[0] == 400
    c.req("/tasks", {"title": "=HYPERLINK(\"http://x\")"})
    csv = c.req("/tasks/export")[1]
    assert "\"'=HYPERLINK" in csv
    c.req("/logout", {})
    assert c.req("/dashboard")[0] == 303
