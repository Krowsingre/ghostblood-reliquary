"""Sign-in state belongs to the site that needed it (plan v9 Phase 4, GB-016)."""
from __future__ import annotations

import unittest
from unittest import mock

from ghostblood import site_sessions
from ghostblood.dynamic_media import _page_cookies
from ghostblood.site_login import Outcome, Step, StepKind, run_login
from ghostblood.site_sessions import browser_cookie_args, browser_cookie_source, set_browser_cookie_source


class BrowserScopeTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_browser_cookie_source("")

    def test_only_the_chosen_sites_get_the_browser(self) -> None:
        set_browser_cookie_source("firefox", ["https://www.site.test/p/1"])
        self.assertEqual(browser_cookie_args("https://site.test/v"), ["--cookies-from-browser", "firefox"])
        self.assertEqual(browser_cookie_args("https://m.site.test/v"), ["--cookies-from-browser", "firefox"])
        self.assertEqual(browser_cookie_args("https://other.test/v"), [])
        self.assertEqual(browser_cookie_args(""), [])

    def test_two_sites_can_use_different_browsers_and_clear_separately(self) -> None:
        set_browser_cookie_source("firefox", ["https://a.test/1"])
        set_browser_cookie_source("chrome", ["https://b.test/1"])
        self.assertEqual(browser_cookie_source("https://a.test/x"), "firefox")
        self.assertEqual(browser_cookie_source("https://b.test/x"), "chrome")
        set_browser_cookie_source("", ["https://a.test/1"])
        self.assertEqual(browser_cookie_source("https://a.test/x"), "")
        self.assertEqual(browser_cookie_source("https://b.test/x"), "chrome")

    def test_empty_domain_matches_nothing(self) -> None:
        self.assertFalse(site_sessions._host_matches("site.test", ""))
        self.assertFalse(site_sessions._host_matches("", "site.test"))
        self.assertTrue(site_sessions._host_matches("a.site.test", ".site.test"))


class _Login:
    def __init__(self, steps, cookies):
        self.steps, self._cookies = list(steps), cookies
        self._sleep = lambda _s: None

    def open(self, _url):
        return self.steps.pop(0)

    def inspect(self):
        return self.steps.pop(0) if self.steps else Step(StepKind.UNKNOWN, "", "")

    def cookies(self):
        return self._cookies

    def choose_password_option(self):
        return False

    def close(self):
        pass


class SignedInConfirmationTests(unittest.TestCase):
    signed = Step(StepKind.SIGNED_IN, "Home", "https://site.test/")

    def test_a_spinner_that_turns_into_a_login_form_is_not_signed_in(self) -> None:
        login = _Login([self.signed, Step(StepKind.CAPTCHA, "", "")], [{"name": "sid"}])
        result = run_login("https://site.test/", "u", "p", ask_code=lambda _t: None, login=login)
        self.assertIs(result.outcome, Outcome.CAPTCHA)

    def test_no_cookies_is_not_signed_in(self) -> None:
        login = _Login([self.signed, self.signed], [])
        result = run_login("https://site.test/", "u", "p", ask_code=lambda _t: None, login=login)
        self.assertIsNot(result.outcome, Outcome.SIGNED_IN)

    def test_settled_page_with_cookies_is_signed_in(self) -> None:
        login = _Login([self.signed, self.signed], [{"name": "sid"}])
        result = run_login("https://site.test/", "u", "p", ask_code=lambda _t: None, login=login)
        self.assertIs(result.outcome, Outcome.SIGNED_IN)


class NoCookiesOnCommandLinesTests(unittest.TestCase):
    def test_preview_folds_cookie_header_into_a_file(self) -> None:
        import os
        from ghostblood.preview_stream import PreviewResolver

        resolver = PreviewResolver.__new__(PreviewResolver)
        resolver._cookie_files = []
        resolver.url = "https://site.test/watch"
        args = resolver._context_args({"Cookie": "sid=SECRET", "Referer": "https://site.test/"}, "",
                                      "https://site.test/watch")
        self.assertNotIn("SECRET", " ".join(args))
        self.assertIn("--cookies", args)
        self.assertIn("--add-headers", args)
        path = args[args.index("--cookies") + 1]
        self.assertIn("SECRET", open(path, encoding="utf-8").read())
        for temp in resolver._cookie_files:
            os.unlink(temp)

    def test_page_scan_scopes_cookies_to_the_page(self) -> None:
        cookies = _page_cookies("a=1; b=2", "https://site.test/p?x=1")
        self.assertEqual([c["name"] for c in cookies], ["a", "b"])
        self.assertTrue(all(c["url"] == "https://site.test/" for c in cookies))
        self.assertEqual(_page_cookies("a=1", "file:///x"), [])


if __name__ == "__main__":
    unittest.main()
