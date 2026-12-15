"""Checks following bands, without MusicBrainz. Run in Docker."""

from datetime import date, timedelta
from unittest import mock

from app import finder, following, musicbrainz, store

from .test_albums import HX, Pretend

LATER = (date.today() + timedelta(days=60)).isoformat()


class Following(Pretend):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.tin = musicbrainz.Artist("a1", "The Tin Sparrows", "indie band from Portland")
        self.namesake = musicbrainz.Artist("a2", "Tin Sparrow", "UK folk singer")
        self.albums = {
            "a1": [musicbrainz.Album("g1", "Paper Lanterns", "1994", "1994-05-02"),
                   musicbrainz.Album("g2", "Copper Birds", "2003", "2003"),
                   musicbrainz.Album("g3", "Night Ferry", LATER[:4], LATER)],
            "a2": [],
        }
        for target, name, value in [
            (finder, "_artists", {}), (finder, "_albums", {}),
            (musicbrainz, "artists", self.ask_artists),
            (musicbrainz, "studio_albums", self.ask_albums),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ask_artists(self, name, wanted=None):
        self.calls.append(name)
        return [self.tin, self.namesake]

    def ask_albums(self, artist, wanted=None):
        self.calls.append(artist.id)
        if artist.id == "busy":
            raise musicbrainz.Unreachable
        return self.albums[artist.id]

    def follow(self, artist):
        data = {"band_id": artist.id, "name": artist.name, "about": artist.about}
        return self.web.post("/following", data=data, headers=HX)

    def test_searching_and_following(self):
        self.assertIn("You don't follow any bands yet", self.web.get("/following").text)
        found = self.web.post("/following/search", data={"name": " tin sparrows "}, headers=HX).text
        self.assertIn("indie band from Portland", found)
        self.assertIn("UK folk singer", found)
        self.assertEqual(found.count(">Follow<"), 2)
        self.assertEqual(self.follow(self.tin).headers["HX-Redirect"], "/following")
        page = self.web.get("/following").text
        self.assertIn("The Tin Sparrows", page)
        self.assertIn("Latest: Copper Birds, 2003", page)  # not the one still to come
        self.assertIn("release-group/g2/front-250", page)
        self.assertNotIn("Coming", page)  # it was already listed: known, not held
        found = self.web.post("/following/search", data={"name": "Tin Sparrows"}, headers=HX).text
        self.assertEqual(found.count(">Follow<"), 1)
        self.assertIn('<span class="detail">Following</span>', found)
        self.assertEqual(self.calls, ["tin sparrows", "a1"])  # the name was asked only once
        self.assertEqual({row["state"] for row in store.band_albums()}, {"known"})

    def test_albums_already_listed_on_find_are_not_asked_again(self):
        finder._albums["a1"] = self.albums["a1"]
        self.follow(self.tin)
        self.assertEqual(self.calls, [])

    def test_bands_go_in_alphabetical_order(self):
        for artist in (musicbrainz.Artist("a3", "Ärmchen", ""), self.tin, self.namesake):
            self.albums.setdefault(artist.id, [])
            self.follow(artist)
        page = self.web.get("/following").text
        places = [page.index(f'<p class="title">{name}</p>') for name in ("Ärmchen", "Tin Sparrow", "The Tin Sparrows")]
        self.assertEqual(places, sorted(places))
        self.assertIn("No studio albums yet", page)

    def test_unfollow_forgets_everything(self):
        self.follow(self.tin)
        self.follow(self.namesake)
        page = self.web.delete("/following/a1", headers=HX).text
        self.assertNotIn("The Tin Sparrows", page)
        self.assertIn("Tin Sparrow", page)
        self.assertEqual(store.band_albums(), [])
        self.follow(self.tin)  # and following again is easy
        self.assertEqual(len(store.band_albums()), 3)

    def test_when_musicbrainz_is_too_busy(self):
        answer = self.follow(musicbrainz.Artist("busy", "Busy Band", ""))
        self.assertIn("too busy", answer.text)
        self.assertNotIn("HX-Redirect", answer.headers)
        self.assertEqual(store.bands(), [])
        with mock.patch.object(musicbrainz, "artists", side_effect=musicbrainz.Unreachable):
            self.assertIn("too busy", self.web.post("/following/search", data={"name": "x"}, headers=HX).text)

    def test_in_the_menu(self):
        self.assertIn('<a href="/following"', self.web.get("/find").text)
        self.assertIn('aria-current="page">Following', self.web.get("/following").text)


class LongLists(Pretend):
    def test_a_long_list_is_read_to_the_end(self):
        pages = [{"count": 150, "release-groups": [{"id": f"g{n}", "title": f"Album {n}"} for n in range(100)]},
                 {"count": 150, "release-groups": [{"id": f"g{n}", "title": f"Album {n}",
                                                    "first-release-date": "2001-02-03"} for n in range(100, 150)]}]
        artist = musicbrainz.Artist("a1", "The Tin Sparrows", "")
        with mock.patch.object(musicbrainz, "_ask", side_effect=pages) as ask:
            found = musicbrainz.studio_albums(artist)
        self.assertEqual(len(found), 150)
        self.assertEqual([call.kwargs["offset"] for call in ask.call_args_list], [0, 100])
        self.assertEqual((found[0].date, found[0].year), ("2001-02-03", "2001"))
