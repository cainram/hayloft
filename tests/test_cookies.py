"""Checks how cookies are kept. All values are made up. Run in Docker."""

import stat
import tempfile
import unittest
from http.cookiejar import Cookie
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import cookies, downloader, main, store


def chrome(name, value="made-up", domain=".youtube.com"):
    return {
        "domain": domain, "path": "/", "secure": True,
        "expirationDate": 2000000000.5, "name": name, "value": value,
    }


SIGNED_IN = [chrome("LOGIN_INFO"), chrome("SAPISID")]


class Cookies(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.file = folder / "cookies.txt"
        for target, name, value in [
            (store, "DATABASE", folder / "test.db"),
            (cookies, "COOKIES", self.file),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        store.prepare()
        self.web = TestClient(main.app)  # without starting the download worker

    def send(self, sent, key=None):
        key = cookies.secret_key() if key is None else key
        return self.web.post(
            "/api/cookies", json=sent, headers={"Authorization": f"Bearer {key}"}
        )

    def test_the_secret_key_is_required(self):
        for key in ("", "wrong", "é"):
            answer = self.web.post(
                "/api/cookies", json=SIGNED_IN,
                headers={"Authorization": f"Bearer {key}".encode()},
            )
            self.assertEqual(answer.status_code, 401)
        self.assertFalse(self.file.exists())

    def test_keeps_only_youtube_cookies_and_keeps_them_private(self):
        others = [chrome("SID", "g", ".google.com"), chrome("X", "n", "notyoutube.com")]
        answer = self.send(SIGNED_IN + others)
        self.assertEqual(answer.json(), {"message": "Cookies updated"})
        self.assertNotIn("google", self.file.read_text())
        self.assertNotIn("notyoutube", self.file.read_text())
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_refuses_what_it_cannot_use_and_keeps_the_old(self):
        self.send(SIGNED_IN)
        before = self.file.read_text()
        sneaky = SIGNED_IN + [chrome("A", "x\n.google.com\tTRUE")]
        for bad in ([chrome("SAPISID")], [], {}, [1], [{}], sneaky):
            self.assertEqual(self.send(bad).status_code, 422, bad)
        self.assertEqual(self.file.read_text(), before)

    def test_yt_dlp_understands_them(self):
        self.send(SIGNED_IN)
        options = {"quiet": True, "cookiefile": cookies.Borrowed().file}
        with downloader.yt_dlp.YoutubeDL(options) as ydl:
            names = {cookie.name for cookie in ydl.cookiejar}
        self.assertEqual(names, {"LOGIN_INFO", "SAPISID"})

    def test_uploading_a_file(self):
        def upload(content):
            return self.web.post(
                "/settings/cookies", files={"file": content}, headers={"HX-Request": "true"}
            ).text

        self.assertIn("isn&#39;t a cookies.txt", upload(b"hello"))
        self.assertIn("isn&#39;t a cookies.txt", upload(b"\xff\xfe"))
        self.send(SIGNED_IN)
        good = self.file.read_bytes()
        cookies.forget()
        self.assertIn("Cookies updated", upload(good))
        self.assertEqual(self.file.read_bytes(), good)
        # Other tools mark some cookies like this.
        self.assertIn("Cookies updated", upload(good.replace(b".youtube", b"#HttpOnly_.youtube")))
        self.assertEqual(self.file.read_bytes(), good)

    def test_noticing_expired_cookies(self):
        self.send(SIGNED_IN)
        borrowed = cookies.Borrowed()
        self.assertFalse(borrowed.check_expired([mock.Mock(**{"name": "x"}), self.login()]))
        self.assertTrue(borrowed.check_expired([]))
        self.assertTrue(cookies.status()["expired"])
        self.assertIn("cookies have expired", self.web.get("/download").text)
        # The same ones again don't help; fresh ones do.
        self.assertEqual(self.send(SIGNED_IN).status_code, 422)
        self.send([chrome("LOGIN_INFO", "newer"), chrome("SAPISID")])
        self.assertFalse(cookies.status()["expired"])
        # A slow download with the old ones doesn't spoil the fresh ones.
        borrowed.check_expired([])
        self.assertFalse(cookies.status()["expired"])

    def login(self):
        return Cookie(0, "LOGIN_INFO", "x", None, False, ".youtube.com", True, True,
                      "/", True, True, None, False, None, None, {})

    def test_no_cookies_is_not_expired(self):
        self.assertFalse(cookies.Borrowed().check_expired([]))

    def test_pages_never_show_the_cookies(self):
        self.send([chrome("LOGIN_INFO", "PRIVATE-VALUE"), chrome("SAPISID")])
        for page in ("/download", "/library", "/settings", "/settings/cookies"):
            self.assertNotIn("PRIVATE-VALUE", self.web.get(page).text)

    def test_other_websites_cannot_press_buttons(self):
        self.assertEqual(self.web.post("/downloads", data={"kind": "audio"}).status_code, 403)
        self.assertEqual(self.web.delete("/settings/cookies").status_code, 403)
