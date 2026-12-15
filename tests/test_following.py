"""Checks following bands, without MusicBrainz. Run in Docker."""

import email.message
import time
import urllib.error
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from app import finder, following, main, musicbrainz, store

from .test_albums import HX, Pretend

LATER = (date.today() + timedelta(days=60)).isoformat()
RECENT = (date.today() - timedelta(days=30)).isoformat()
TODAY = date.today().isoformat()


class Bands(Pretend):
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

    def ask_albums(self, artist, wanted=None, night=False):
        self.calls.append(artist.id)
        if artist.id == "busy":
            raise musicbrainz.Unreachable
        return self.albums[artist.id]

    def follow(self, artist):
        data = {"band_id": artist.id, "name": artist.name, "about": artist.about}
        return self.web.post("/following", data=data, headers=HX)


class Following(Bands):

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
        self.assertIn("Coming", page)  # announced already, so held until its day
        self.assertIn("Night Ferry", page)
        found = self.web.post("/following/search", data={"name": "Tin Sparrows"}, headers=HX).text
        self.assertEqual(found.count(">Follow<"), 1)
        self.assertIn('<span class="detail">Following</span>', found)
        self.assertEqual(self.calls, ["tin sparrows", "a1"])  # the name was asked only once
        self.assertEqual(sorted(row["state"] for row in store.band_albums()), ["held", "known", "known"])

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


class TheNightlyCheck(Bands):
    def setUp(self):
        super().setUp()
        self.follow(self.tin)
        self.calls.clear()

    def night(self, *new):
        self.albums["a1"] = self.albums["a1"] + list(new)
        following.check_all(pause=0)

    def test_only_what_appears_later_is_notified(self):
        self.night()
        self.assertEqual(store.count_new_albums(), 0)
        self.night(musicbrainz.Album("g4", "Static Garden", RECENT[:4], RECENT),
                   musicbrainz.Album("g5", "Low Tide Radio", "1997", "1997-06"),
                   musicbrainz.Album("g6", "Small Hours", "", ""))
        page = self.web.get("/following").text
        self.assertIn('id="following-count" class="badge" aria-label="3 new albums">3<', page)
        self.assertIn(f"New album, out {main.long_date(RECENT, always_year=True)}.", page)
        self.assertIn("Released in 1997. It was only just added to MusicBrainz", page)
        self.assertIn("Release date unknown.", page)
        places = [page.index(f'<p class="title">{name}</p>') for name in ("Static Garden", "Low Tide Radio", "Small Hours")]
        self.assertEqual(places, sorted(places))  # the new one first
        self.night()
        self.assertEqual(store.count_new_albums(), 3)  # and nothing twice

    def test_held_until_its_day(self):
        self.night(musicbrainz.Album("g4", "Static Garden", LATER[:4], LATER))
        self.assertEqual(store.count_new_albums(), 0)
        self.assertIn("Coming", self.web.get("/following").text)
        self.albums["a1"] = [album if album.id != "g4" else musicbrainz.Album("g4", "Static Garden", TODAY[:4], TODAY)
                             for album in self.albums["a1"]]
        following.check_all(pause=0)  # its date was moved to today
        self.assertEqual(store.count_new_albums(), 1)
        with store._connect() as db:  # and one that was held from the start comes out
            db.execute("UPDATE band_albums SET date = ? WHERE id = 'g3'", (TODAY,))
        with mock.patch.object(musicbrainz, "studio_albums", side_effect=musicbrainz.Unreachable):
            following.check_all(pause=0)
        self.assertEqual(store.count_new_albums(), 2)

    def test_merged_entries_stay_quiet(self):
        self.albums["a1"] = [musicbrainz.Album("g7", "PAPER LANTERNS", "1994", "1994-05-02")] + self.albums["a1"][1:]
        following.check_all(pause=0)
        self.assertEqual(store.count_new_albums(), 0)
        self.assertEqual(sorted(row["id"] for row in store.band_albums()), ["g2", "g3", "g7"])

    def test_without_an_answer_nothing_changes(self):
        answers = iter([musicbrainz.Unreachable, musicbrainz.Unreachable])

        def sometimes(artist, wanted=None, night=False):
            self.assertTrue(night)
            error = next(answers, None)
            if error:
                raise error
            return self.albums["a1"] + [musicbrainz.Album("g4", "Static Garden", RECENT[:4], RECENT)]

        before = store.bands()[0]["checked_at"]
        with mock.patch.object(musicbrainz, "studio_albums", sometimes):
            following.check_all(pause=0)  # the third try that night answers
        self.assertEqual(store.count_new_albums(), 1)
        with mock.patch.object(musicbrainz, "studio_albums", side_effect=musicbrainz.Unreachable) as asked:
            for _ in range(3):
                self.assertNotIn("hasn't answered", self.web.get("/following").text)
                following.check_all(pause=0)
        self.assertEqual(asked.call_count, 12)  # four times a night
        self.assertIn("hasn't answered for three nights", self.web.get("/following").text)
        self.assertEqual(len(store.band_albums()), 4)  # nothing treated as gone
        following.check_all(pause=0)
        self.assertNotIn("hasn't answered", self.web.get("/following").text)
        self.assertGreaterEqual(store.bands()[0]["checked_at"], before)

    def test_dismiss_and_find(self):
        self.night(musicbrainz.Album("g4", "Static Garden", RECENT[:4], RECENT),
                   musicbrainz.Album("g5", "Low Tide Radio", "1997", "1997"))
        answer = self.web.delete("/following/a1/g5", headers=HX).text
        self.assertNotIn("Low Tide Radio", answer)
        self.assertIn('id="following-count" class="badge" aria-label="1 new albums" hx-swap-oob="true">1<', answer)
        with mock.patch.object(finder, "start") as start:
            answer = self.web.post("/following/a1/g4/find", headers=HX)
        self.assertEqual(answer.headers["HX-Redirect"], "/find")
        start.assert_called_once_with("The Tin Sparrows", "Static Garden", "g4", "a1", notification=True)
        following.queued(finder.Search("The Tin Sparrows", "Static Garden", album_id="g4", artist_id="a1",
                                       notification=True))
        self.assertEqual(store.count_new_albums(), 0)
        self.assertIn('class="badge" aria-label="0 new albums"><', self.web.get("/following").text)
        self.assertNotIn("New albums", self.web.get("/following").text)

    def test_unfollow_takes_its_notifications(self):
        self.night(musicbrainz.Album("g4", "Static Garden", RECENT[:4], RECENT))
        answer = self.web.delete("/following/a1", headers=HX).text
        self.assertNotIn("Static Garden", answer)
        self.assertEqual(store.count_new_albums(), 0)

    def test_the_moment_is_random_in_the_small_hours(self):
        for _ in range(200):
            moment = following._tonight()
            self.assertTrue(1 <= moment.hour < 5, moment)
            self.assertNotEqual(moment.minute, 0)
            self.assertGreater(moment, datetime.now())


class PatientAtNight(Pretend):
    def busy(self, wait="30"):
        headers = email.message.Message()
        headers["Retry-After"] = wait
        return urllib.error.HTTPError("https://x", 503, "busy", headers, None)

    def test_waits_as_long_as_musicbrainz_asks(self):
        slept = []
        answers = iter([self.busy("30"), self.busy("2"), b'{"count": 0}'])

        def answer(address):
            one = next(answers)
            if isinstance(one, Exception):
                raise one
            return one

        with mock.patch.object(musicbrainz, "_open", answer), \
                mock.patch.object(musicbrainz.time, "sleep", slept.append):
            musicbrainz._ask(lambda: True, "release-group", night=True, query="x")
        self.assertIn(30, slept)  # as asked
        self.assertIn(15, slept)  # longer each time, even when asked for less

    def test_a_timeout_is_tried_again_only_at_night(self):
        for night, tries in ((True, musicbrainz.NIGHT_TRIES), (False, 1)):
            with mock.patch.object(musicbrainz, "_open", side_effect=TimeoutError) as asked, \
                    mock.patch.object(musicbrainz.time, "sleep"):
                with self.assertRaises(musicbrainz.Unreachable):
                    musicbrainz._ask(lambda: True, night=night, query="x")
            self.assertEqual(asked.call_count, tries)


class FollowingFromFind(Bands):
    def test_follow_beside_the_artists_albums(self):
        self.web.post("/find", data={"artist": "tin sparrows"}, headers=HX)
        for _ in range(200):
            if not finder.current().busy:
                break
            time.sleep(0.02)
        page = self.web.get("/find").text
        self.assertIn('name="band_id" value="a1"', page)
        self.calls.clear()
        data = {"band_id": "a1", "name": "The Tin Sparrows", "about": "", "stay": "yes"}
        answer = self.web.post("/following", data=data, headers=HX)
        self.assertEqual(answer.text, '<span class="detail following">Following</span>')
        self.assertEqual(self.calls, [])  # Find knew its albums already
        self.assertEqual(len(store.band_albums()), 3)
        page = self.web.get("/find").text
        self.assertIn('<span class="detail following">Following</span>', page)
        self.assertNotIn('name="band_id"', page)

    def test_too_busy_says_so_in_place(self):
        data = {"band_id": "busy", "name": "Busy Band", "about": "", "stay": "yes"}
        self.assertIn('class="problem"', self.web.post("/following", data=data, headers=HX).text)


class TheSchedule(Bands):
    def nights(self, minutes):
        """Runs the night loop for a while, with a pretend clock."""
        clock = [datetime(2027, 3, 9, 22, 0)]
        ran = []

        class Pretend(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock[0]

        class Day(date):
            @classmethod
            def today(cls):
                return clock[0].date()

        def sleep(seconds):
            clock[0] += timedelta(seconds=seconds)
            if clock[0] > start + timedelta(minutes=minutes):
                raise StopIteration

        start = clock[0]
        settings = {following.LAST_NIGHT: store.get_setting(following.LAST_NIGHT)}
        with mock.patch.object(following.store, "get_setting", settings.get), \
                mock.patch.object(following.store, "set_setting", settings.__setitem__), \
                mock.patch.object(following.time_zone, "zone", lambda: "America/Chicago"), \
                mock.patch.object(following, "datetime", Pretend), mock.patch.object(following, "date", Day), \
                mock.patch.object(following.time, "sleep", sleep), \
                mock.patch.object(following, "check_all", lambda: ran.append(clock[0])):
            with self.assertRaises(StopIteration):
                following._every_night()
        return ran

    def test_once_a_night_in_the_small_hours(self):
        ran = self.nights(3 * 24 * 60)
        self.assertEqual([moment.date().isoformat() for moment in ran], ["2027-03-10", "2027-03-11", "2027-03-12"])
        self.assertTrue(all(1 <= moment.hour < 5 for moment in ran), ran)

    def test_not_twice_when_tonight_already_ran(self):
        store.set_setting(following.LAST_NIGHT, "2027-03-10")  # as before a change of time zone
        ran = self.nights(2 * 24 * 60)
        self.assertEqual([moment.date().isoformat() for moment in ran], ["2027-03-11"])
        self.assertTrue(1 <= ran[0].hour < 5, ran)



class FollowingOnDownload(Bands):
    """Albums downloaded with MusicBrainz's details follow their band."""

    def setUp(self):
        super().setUp()
        self.release = release_by(self.tin)
        while not following._waiting.empty():
            following._waiting.get_nowait()

    def queue(self, chosen=0, band=None):
        edition = musicbrainz._edition(release_by(band or self.tin))
        found = SimpleNamespace(chosen=chosen, matches=[SimpleNamespace(edition=edition)], search=None)
        following.downloaded(found)
        while not following._waiting.empty():
            following._follow_one(following._waiting.get_nowait())

    def test_on_by_default(self):
        self.assertIn('name="on" value="yes" checked', self.web.get("/settings").text)
        self.queue()
        self.assertEqual(following.followed(), {"a1"})
        self.assertEqual(len(store.band_albums()), 3)

    def test_not_without_musicbrainz_details_or_for_various_artists(self):
        self.queue(chosen=None)
        self.queue(band=musicbrainz.Artist(musicbrainz.VARIOUS, "Various Artists", ""))
        self.assertEqual(following.followed(), set())

    def test_an_unfollowed_band_stays_unfollowed(self):
        self.queue()
        self.web.delete("/following/a1", headers=HX)
        self.queue()
        self.assertEqual(following.followed(), set())
        self.follow(self.tin)  # unless followed on purpose
        self.web.delete("/following/a1", headers=HX)
        self.follow(self.tin)
        self.assertEqual(following.followed(), {"a1"})

    def test_turned_off(self):
        self.web.post("/settings/following", data={}, headers=HX)
        self.assertNotIn('value="yes" checked', self.web.get("/settings").text)
        self.queue()
        self.assertEqual(following.followed(), set())
        self.web.post("/settings/following", data={"on": "yes"}, headers=HX)
        self.assertTrue(following.automatic())

    def test_the_bands_already_in_the_loft_once(self):
        for title, release in (("Paper Lanterns", "r1"), ("Copper Birds", "r2"), ("Songs", "")):
            store.add_album(tracks=[], source="s", kind="audio", choice="m4a", title=title,
                            artist="The Tin Sparrows", year="", folder=title, total=1, release=release)
        with mock.patch.object(musicbrainz, "band_of_release", return_value=self.tin) as asked:
            following._catch_up()
            while not following._waiting.empty():
                following._follow_one(following._waiting.get_nowait())
            following.catch_up()
        self.assertEqual(asked.call_count, 1)  # one question for the band, and only once
        self.assertEqual(following.followed(), {"a1"})


def release_by(artist):
    return {"id": "r1", "title": "Songs", "status": "Official", "media": [],
            "release-group": {"id": "g1", "first-release-date": "1991"},
            "artist-credit": [{"name": artist.name, "joinphrase": "",
                               "artist": {"id": artist.id, "name": artist.name, "disambiguation": artist.about}}]}
