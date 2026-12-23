import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from ghostblood.hidden_browser import find_browser
from ghostblood.site_login import Outcome, StepKind, classify, run_login

HOME = "<html><head><title>Home</title></head><body><h1>Welcome back</h1><p>You are in.</p></body></html>"


def page(body, title="Sign in"):
    return f"<html><head><title>{title}</title></head><body>{body}</body></html>".encode()


class FakeSite(BaseHTTPRequestHandler):
    approved_after = 0
    started = {}

    def log_message(self, *args):
        pass

    def _send(self, body, status=200, cookie=None, location=None):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/a/login":
            self._send(page('<h1>Log in</h1><form method=post action=/a/login>'
                            '<input name=email type=text placeholder="Email">'
                            '<input name=pass type=password placeholder="Password">'
                            '<button type=submit>Log in</button></form>'))
        elif path == "/b/login":
            # Single page app: Next stays disabled until the field really receives input.
            self._send(page('<h1>Welcome</h1><div id=app><input id=who name=identifier placeholder="Email or phone">'
                            '<button id=next disabled>Next</button></div>'
                            '<script>const w=document.getElementById("who"),n=document.getElementById("next");'
                            'w.addEventListener("input",()=>{n.disabled=!w.value});'
                            'n.addEventListener("click",()=>{location.href="/b/password?u="+encodeURIComponent(w.value)});</script>'))
        elif path == "/b/password":
            self._send(page('<h1>Enter your password</h1><form method=post action=/b/password>'
                            '<input name=pw type=password placeholder="Password"><button type=submit>Next</button></form>'))
        elif path == "/b/code":
            self._send(page('<h1>Enter the 6-digit code</h1><form method=post action=/b/code>'
                            '<input name=otp autocomplete="one-time-code" maxlength=6><button type=submit>Verify</button></form>'))
        elif path == "/c/login":
            self._send(page('<h1>Approve on your phone</h1><p>We sent a notification to your phone. Waiting for approval.</p>'
                            '<script>setInterval(async()=>{const r=await fetch("/c/status");'
                            'if((await r.text())=="yes")location.href="/home"},700)</script>'))
        elif path == "/c/status":
            import time
            first = FakeSite.started.setdefault("c", time.monotonic())
            self._send(b"yes" if time.monotonic() - first > 2.5 else b"no", cookie=None)
        elif path == "/d/login":
            self._send(page('<h1>Are you a robot?</h1><div class="g-recaptcha" data-sitekey="x" style="width:300px;height:80px">check</div>'))
        elif path == "/e/login":
            self._send(page('<h1>Use your passkey</h1><p>Touch your fingerprint sensor or security key.</p>'
                            '<a href="/a/login" role=button>Use password instead</a>'))
        elif path == "/home":
            self._send(page(HOME.split("<body>")[1].split("</body>")[0], "Home"), cookie="sid=SESSION; Path=/")
        else:
            self._send(b"missing", 404)

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0))
        data = parse_qs(self.rfile.read(length).decode())
        if path == "/a/login":
            if data.get("email") == ["me@example.com"] and data.get("pass") == ["hunter2"]:
                self._send(b"", 303, cookie="sid=SESSION; Path=/", location="/home")
            else:
                self._send(page('<h1>Log in</h1><p>Incorrect password</p><form method=post action=/a/login>'
                                '<input name=email type=text placeholder="Email">'
                                '<input name=pass type=password placeholder="Password">'
                                '<button type=submit>Log in</button></form>'))
        elif path == "/b/password":
            self._send(b"", 303, location="/b/code")
        elif path == "/b/code":
            if data.get("otp") == ["123456"]:
                self._send(b"", 303, cookie="sid=SESSION; Path=/", location="/home")
            else:
                self._send(b"", 303, location="/b/code")


class ClassifyTests(unittest.TestCase):
    def test_screens_are_told_apart(self):
        def p(inputs, body="", captcha=False, url="https://x.test/login", heading=""):
            return {"inputs": inputs, "body": body, "captcha": captcha, "url": url, "heading": heading}

        pw = {"type": "password", "name": "p", "domid": "", "ac": "", "label": "", "maxlength": 0, "inputmode": ""}
        mail = {"type": "text", "name": "email", "domid": "", "ac": "", "label": "Email", "maxlength": 0, "inputmode": ""}
        otp = {"type": "text", "name": "otp", "domid": "", "ac": "one-time-code", "label": "", "maxlength": 6, "inputmode": ""}
        self.assertIs(classify(p([mail, pw])).kind, StepKind.BOTH)
        self.assertIs(classify(p([pw])).kind, StepKind.PASSWORD)
        self.assertIs(classify(p([mail])).kind, StepKind.USERNAME)
        self.assertIs(classify(p([otp])).kind, StepKind.CODE)
        self.assertIs(classify(p([], captcha=True)).kind, StepKind.CAPTCHA)
        self.assertIs(classify(p([], body="Approve this sign-in on your phone")).kind, StepKind.APPROVAL)
        self.assertIs(classify(p([], body="Use your passkey or fingerprint")).kind, StepKind.PASSKEY)
        self.assertIs(classify(p([], url="https://x.test/home")).kind, StepKind.SIGNED_IN)


@unittest.skipUnless(find_browser(), "needs Edge or Chrome")
class HiddenSignInTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            os.environ["GHOSTBLOOD_BROWSER_NO_SANDBOX"] = "1"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeSite)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def _run(self, path, username="me@example.com", password="hunter2", code="123456", **kw):
        asked = []

        def ask(text):
            asked.append(text)
            return code

        result = run_login(self.base + path, username, password, ask_code=ask, **kw)
        return result, asked

    def test_one_screen_login_returns_the_session_cookie(self):
        result, _ = self._run("/a/login")
        self.assertIs(result.outcome, Outcome.SIGNED_IN, result.message)
        self.assertIn("sid", {c["name"] for c in result.cookies})

    def test_wrong_password_is_reported_once_and_not_retried(self):
        result, _ = self._run("/a/login", password="nope")
        self.assertIs(result.outcome, Outcome.WRONG_CREDENTIALS)

    def test_username_then_password_then_code(self):
        result, asked = self._run("/b/login")
        self.assertIs(result.outcome, Outcome.SIGNED_IN, result.message)
        self.assertEqual(len(asked), 1)

    def test_approval_on_phone_is_waited_for(self):
        FakeSite.started.clear()
        result, _ = self._run("/c/login", approval_seconds=30)
        self.assertIs(result.outcome, Outcome.SIGNED_IN, result.message)

    def test_captcha_stops_with_a_clear_outcome(self):
        result, _ = self._run("/d/login")
        self.assertIs(result.outcome, Outcome.CAPTCHA)

    def test_passkey_screen_falls_back_to_password(self):
        result, _ = self._run("/e/login")
        self.assertIs(result.outcome, Outcome.SIGNED_IN, result.message)


class PlayerSite(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if urlparse(self.path).path == "/player":
            body = page("<script>setTimeout(()=>fetch('/api/master.m3u8').catch(()=>{}),300);</script>"
                        "<video src='/clip.mp4'></video>", title="Player")
        else:
            body = b""
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(find_browser(), "needs Edge or Chrome")
class HiddenBrowserDiscoveryTests(unittest.TestCase):
    def test_page_scan_reports_runtime_requests_and_media_elements(self):
        from ghostblood.dynamic_media import discover_dynamic_media

        server = ThreadingHTTPServer(("127.0.0.1", 0), PlayerSite)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        os.environ.setdefault("GHOSTBLOOD_BROWSER_NO_SANDBOX", "1")
        found = discover_dynamic_media(f"http://127.0.0.1:{server.server_port}/player", {}, 12000)
        urls = {c.url.rsplit("/", 1)[-1] for c in found}
        self.assertIn("master.m3u8", urls)
        self.assertIn("clip.mp4", urls)


class HumanTypingAndWarningTests(unittest.TestCase):
    def test_warnings_and_locks_are_recognised_but_normal_pages_are_not(self) -> None:
        for text in (
            "Your account has been temporarily locked",
            "We detected suspicious activity on your account",
            "Too many attempts. Try again later.",
            "This account was suspended for violating our community standards",
            "We suspect automated behavior on your account",
        ):
            step = classify({"url": "https://x.test/checkpoint", "heading": text, "body": "", "inputs": [], "buttons": []})
            self.assertIs(step.kind, StepKind.WARNING, text)
        normal = {"url": "https://x.test/login", "heading": "Log in", "body": "Welcome back. Sign in to continue.",
                  "inputs": [{"type": "text", "name": "email", "domid": "", "ac": "", "label": "Email", "maxlength": 0, "inputmode": ""},
                             {"type": "password", "name": "pass", "domid": "", "ac": "", "label": "Password", "maxlength": 0, "inputmode": ""}],
                  "buttons": []}
        self.assertIs(classify(normal).kind, StepKind.BOTH)

    def test_typing_is_one_character_at_a_time_with_uneven_pauses(self) -> None:
        import random

        from ghostblood.site_login import SiteLogin

        class Fake:
            def __init__(self):
                self.typed = []

            def insert_text(self, text):
                self.typed.append(text)

        fake, pauses = Fake(), []
        login = SiteLogin(fake, sleep=pauses.append, rng=random.Random(1))
        login._type("hunter2-secret")
        self.assertEqual("".join(fake.typed), "hunter2-secret")
        self.assertEqual(len(fake.typed), len("hunter2-secret"))
        self.assertGreaterEqual(len(pauses), len(fake.typed))
        self.assertGreater(len(set(round(p, 3) for p in pauses)), 5)  # uneven
        self.assertTrue(all(0.04 <= p <= 0.6 for p in pauses))
        # turned off (tests, scripts): one insert, no waiting
        fake2, pauses2 = Fake(), []
        quick = SiteLogin(fake2, human=False, sleep=pauses2.append)
        quick._type("abc")
        self.assertEqual(fake2.typed, ["abc"])
        self.assertEqual(pauses2, [])

    def test_a_warning_page_stops_the_sign_in_at_once(self) -> None:
        from ghostblood.site_login import SiteLogin, Step

        class Warned(SiteLogin):
            def __init__(self):
                self.calls = 0
                self.human = False

            def open(self, source_url):
                return Step(StepKind.WARNING, "Your account has been temporarily locked", "https://x.test", "Your account has been temporarily locked")

            def submit(self, *a, **k):
                self.calls += 1
                raise AssertionError("nothing may be submitted after a warning")

            def close(self):
                pass

        result = run_login("https://x.test/a", "me", "pw", ask_code=lambda _h: None, login=Warned())
        self.assertIs(result.outcome, Outcome.LOCKED)
        self.assertIn("locked", result.message)


class CookieBrowserOrderTests(unittest.TestCase):
    """GB-017: the default browser comes first; the card preselects that one."""

    def _found(self, installed, default):
        import sys
        from unittest import mock

        from ghostblood import site_login

        programs = {program for program, name in site_login._DESKTOP_BROWSERS if name in installed}
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch("shutil.which", side_effect=lambda p: f"/usr/bin/{p}" if p in programs else None), \
                mock.patch.object(site_login, "default_browser", return_value=default):
            return site_login.installed_cookie_browsers()

    def test_no_browsers(self):
        self.assertEqual(self._found(set(), ""), [])

    def test_default_browser_comes_first(self):
        self.assertEqual(self._found({"chrome", "firefox"}, "firefox"), ["firefox", "chrome"])

    def test_unknown_default_keeps_the_found_order(self):
        self.assertEqual(self._found({"chrome", "firefox"}, "safari"), ["chrome", "firefox"])


if __name__ == "__main__":
    unittest.main()
