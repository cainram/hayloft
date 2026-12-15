"""Checks the Welcome page. Needs the app's tools: run it in Docker."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import main, store, welcome

HX = {"HX-Request": "true"}


class Welcome(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        patch = mock.patch.object(store, "DATABASE", folder / "test.db")
        patch.start()
        self.addCleanup(patch.stop)
        self.client = TestClient(main.app, follow_redirects=False)

    def test_only_a_new_install_is_new(self):
        self.assertTrue(store.prepare())
        self.assertFalse(store.prepare())
        self.assertEqual(welcome.cards(), [])
        self.assertNotIn("/welcome", self.client.get("/download").text)
        self.assertEqual(self.client.get("/").headers["location"], "/find")

    def test_hayloft_opens_on_it_only_once(self):
        store.prepare()
        welcome.begin()
        self.client.get("/library")  # how the installer checks that Hayloft runs
        self.assertEqual(self.client.get("/").headers["location"], "/welcome")
        self.assertEqual(self.client.get("/welcome").text.count(">Got it</button>"), 4)
        page = self.client.get("/welcome").text
        self.assertLess(page.index("Welcome to Hayloft"), page.index(">Got it</button>"))
        self.assertIn("See these cards again", page)
        page = self.client.get("/download")
        self.assertEqual(page.status_code, 200)
        self.assertIn(">0/4<", page.text)
        self.assertEqual(self.client.get("/").headers["location"], "/find")  # only once

    def test_clearing_the_cards_and_starting_again(self):
        store.prepare()
        welcome.begin()
        self.assertIn(">1/4<", self.client.post("/welcome/pages", headers=HX).text)
        self.assertIn(">1/4<", self.client.post("/welcome/pages", headers=HX).text)
        self.assertIn(">1/4<", self.client.post("/welcome/nonsense", headers=HX).text)
        self.assertEqual(welcome.cards(), ["cookies", "musicbrainz", "following"])
        self.client.post("/welcome/cookies", headers=HX)
        self.client.post("/welcome/following", headers=HX)
        last = self.client.post("/welcome/musicbrainz", headers=HX)
        self.assertEqual(last.headers["hx-redirect"], "/")
        self.assertEqual(self.client.get("/welcome").headers["location"], "/")
        self.assertNotIn("/welcome", self.client.get("/library").text)

        again = self.client.post("/settings/welcome", headers=HX)
        self.assertEqual(again.headers["hx-redirect"], "/welcome")
        self.assertEqual(len(welcome.cards()), 4)

    def test_an_older_install_sees_the_new_card_once(self):
        store.prepare()  # cleared the first three long ago
        welcome.offer_later_cards()
        self.assertEqual(welcome.cards(), ["following"])
        page = self.client.get("/library").text
        self.assertIn(">3/4<", page)
        self.assertEqual(self.client.get("/").headers["location"], "/find")  # not opened on it
        page = self.client.get("/welcome").text
        self.assertIn("Follow your favorite bands", page)
        self.assertIn("Hayloft follows its band by itself", page)
        self.assertEqual(self.client.post("/welcome/following", headers=HX).headers["hx-redirect"], "/")
        welcome.offer_later_cards()  # the next restart
        self.assertEqual(welcome.cards(), [])
        welcome.begin()  # and a new install sees it with the others, only once
        welcome.offer_later_cards()
        self.assertEqual(len(welcome.cards()), 4)

    def test_the_order_of_the_menu(self):
        store.prepare()
        welcome.begin()
        page = self.client.get("/library").text
        places = [page.index(f'<a href="{link}"') for link in ("/welcome", "/find", "/download", "/library")]
        self.assertEqual(places, sorted(places))
