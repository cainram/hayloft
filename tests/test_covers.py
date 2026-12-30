"""Checks keeping the Following page's covers on the server, with a pretend
Cover Art Archive and never the real internet. Run in Docker."""

import email.message
import os
import time
import urllib.error
from unittest import mock

from app import covers, finder, following, musicbrainz

from .test_albums import Pretend

JPEG = b"\xff\xd8\xff\xe0" + b"jpeg" * 20
PNG = b"\x89PNG\r\n\x1a\n" + b"png" * 20


def album_id(number: int) -> str:
    return f"{number:08x}-beef-4000-8000-00000000cafe"


PAPER, COPPER, GLASS, BARE, SLOW, JUNK, SHARED = (album_id(number) for number in range(1, 8))


class Covers(Pretend):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.archive = {
            PAPER: JPEG, COPPER: JPEG, GLASS: PNG, SHARED: JPEG,
            BARE: 404, SLOW: TimeoutError, JUNK: b"<html>Busy</html>",
        }
        self.bands = {
            "a1": musicbrainz.Artist("a1", "The Tin Sparrows", ""),
            "a2": musicbrainz.Artist("a2", "Velvet Orchard", ""),
            "a3": musicbrainz.Artist("a3", "Quiet Harbour", ""),
        }
        self.albums = {
            "a1": [musicbrainz.Album(PAPER, "Paper Lanterns", "1994", "1994-05-02")],
            "a2": [musicbrainz.Album(BARE, "Unseen", "2001", "2001")],
            "a3": [musicbrainz.Album(SLOW, "Long Wait", "2010", "2010")],
        }
        for target, name, value in [
            (finder, "_artists", {}), (finder, "_albums", {}),
            (musicbrainz, "_open", self.open),
            (musicbrainz, "studio_albums", lambda artist, wanted=None, night=False: self.albums[artist.id]),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def open(self, address):
        wanted = address.split("/")[-2]
        self.asked.append(wanted)
        answer = self.archive[wanted]
        if answer == 404:
            raise urllib.error.HTTPError(address, 404, "Not Found", email.message.Message(), None)
        if answer is TimeoutError:
            raise TimeoutError("timed out")
        return answer

    def follow(self, *band_ids):
        for band_id in band_ids:
            following.follow(self.bands[band_id])

    def keep(self):
        return covers.keep(following.covers_needed(), pause=0)

    def files(self):
        return sorted(os.listdir(covers.FOLDER))

    def test_fetched_once(self):
        self.follow("a1")
        self.assertFalse(self.keep())
        self.assertEqual(self.asked, [PAPER])
        self.assertEqual(self.files(), [f"{PAPER}.jpg"])
        self.assertFalse(self.keep())
        self.assertEqual(self.asked, [PAPER])

    def test_no_cover_is_asked_again_after_a_month(self):
        self.follow("a2")
        self.assertFalse(self.keep())
        self.assertEqual(self.files(), [f"{BARE}.none"])
        self.keep()
        self.assertEqual(self.asked, [BARE])
        month_ago = time.time() - covers.MONTH - 60
        os.utime(covers.FOLDER / f"{BARE}.none", (month_ago, month_ago))
        self.keep()
        self.assertEqual(self.asked, [BARE, BARE])
        self.archive[BARE] = JPEG  # one was added since
        os.utime(covers.FOLDER / f"{BARE}.none", (month_ago, month_ago))
        self.keep()
        self.assertEqual(self.files(), [f"{BARE}.jpg"])

    def test_no_answer_is_not_no_cover(self):
        self.albums["a2"] = [musicbrainz.Album(JUNK, "Odd Reply", "2005", "2005")]
        self.follow("a3", "a2", "a1")
        self.assertTrue(self.keep())  # tried again later
        self.assertEqual(self.files(), [f"{PAPER}.jpg"])  # one failure doesn't stop the rest
        self.assertEqual(sorted(self.asked), sorted([PAPER, SLOW, JUNK]))
        self.archive[SLOW] = JPEG
        self.keep()
        self.assertIn(f"{SLOW}.jpg", self.files())

    def test_a_new_latest_album(self):
        self.follow("a1")
        self.keep()
        self.albums["a1"] = [*self.albums["a1"], musicbrainz.Album(COPPER, "Copper Birds", "2020", "2020-01-01")]
        self.assertTrue(following.check(self.bands["a1"]))
        following.dismiss("a1", COPPER)
        self.keep()
        self.assertEqual(self.files(), [f"{COPPER}.jpg"])  # the old one's file is gone

    def test_unfollowing(self):
        self.albums["a2"] = [musicbrainz.Album(SHARED, "Together", "2015", "2015")]
        self.albums["a1"] = [*self.albums["a1"], *self.albums["a2"]]
        self.follow("a1", "a2")
        self.keep()
        self.assertEqual(self.files(), [f"{SHARED}.jpg"])
        following.unfollow("a1")
        self.keep()
        self.assertEqual(self.files(), [f"{SHARED}.jpg"])  # the other band still shows it
        following.unfollow("a2")
        self.keep()
        self.assertEqual(self.files(), [])

    def test_a_restart_in_the_middle(self):
        self.follow("a1")
        covers.FOLDER.mkdir()
        (covers.FOLDER / f"{PAPER}.part").write_bytes(JPEG[:5])
        self.keep()
        self.assertEqual(self.files(), [f"{PAPER}.jpg"])

    def test_the_page(self):
        self.albums["a3"] = [musicbrainz.Album(GLASS, "Glass Coast", "2012", "2012")]
        self.albums["a1"] = [musicbrainz.Album(SLOW, "Long Wait", "2010", "2010")]
        self.albums["a2"] = [musicbrainz.Album(BARE, "Unseen", "2001", "2001")]
        self.follow("a1", "a2", "a3")
        page = self.web.get("/following").text
        self.assertIn(f"coverartarchive.org/release-group/{GLASS}/", page)  # before saving
        self.keep()
        page = self.web.get("/following").text
        self.assertIn(f'src="/following/covers/{GLASS}"', page)
        self.assertNotIn(f"coverartarchive.org/release-group/{GLASS}/", page)
        self.assertNotIn(BARE, page)  # only the gray square
        self.assertIn(f"coverartarchive.org/release-group/{SLOW}/", page)  # not fetched yet

    def test_the_address(self):
        self.follow("a1")
        self.albums["a3"] = [musicbrainz.Album(GLASS, "Glass Coast", "2012", "2012")]
        self.follow("a3")
        self.keep()
        answer = self.web.get(f"/following/covers/{PAPER}")
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.content, JPEG)
        self.assertEqual(answer.headers["content-type"], "image/jpeg")
        self.assertIn("max-age=604800", answer.headers["cache-control"])
        self.assertEqual(self.web.get(f"/following/covers/{GLASS}").headers["content-type"], "image/png")
        (self.folder / "secret.jpg").write_bytes(JPEG)
        for wrong in (album_id(99), "not-an-id", PAPER.upper(), "..%2Fsecret", "..%2F..%2Fsecret.jpg"):
            self.assertEqual(self.web.get(f"/following/covers/{wrong}").status_code, 404, wrong)

    def test_following_alone_fetches_nothing(self):
        self.follow("a1", "a2")
        following.unfollow("a2")
        self.assertEqual(self.asked, [])
        self.assertFalse(covers.FOLDER.exists())
