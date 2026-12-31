"""Checks Download all, without YouTube or MusicBrainz. Run in Docker."""

import queue
import threading
import time
from unittest import mock

import yt_dlp

from app import albums, download_all, finder, following, musicbrainz, store

from .test_albums import HX, Pretend, entry

ARTIST = musicbrainz.Artist("a1", "The Band", "from here")
SONGS = ("One", "Two", "Three")


def edition(album, *songs, title="", date="1991-09-24", status="Official", lengths=True):
    """A release of an invented album, the way MusicBrainz sends it."""
    return musicbrainz._edition({
        "id": f"{album}-{title or 'plain'}-{len(songs)}", "title": title or album, "status": status,
        "date": date, "track-count": len(songs),
        "artist-credit": [{"name": "The Band", "artist": {"id": "a1", "name": "The Band"}}],
        "release-group": {"id": album, "title": album, "first-release-date": "1991-09-24"},
        "media": [{"format": "CD", "tracks": [
            {"title": song, "length": 61_000 if lengths else None, "recording": {}} for song in songs
        ]}],
    })


def listing(name, *songs, maker="The Band - Topic", **more):
    return {"id": name, "title": f"Album - {name}", "entries": [entry(song, maker) for song in songs]} | more


class Running(Pretend):
    def setUp(self):
        super().setUp()
        self.albums: list[musicbrainz.Album] = []
        self.editions: dict[str, list | None] = {}
        self.offers: dict[tuple[str, str], list | None] = {}
        self.lists: dict[str, dict] = {}
        self.searched: list[str] = []
        for target, name, value in [
            (finder, "PAUSE", 0), (finder, "_search", None), (finder, "_artists", {}), (finder, "_albums", {}),
            (finder, "_ask_search", self.search),
            (musicbrainz, "artists", lambda *_: [ARTIST]),
            (musicbrainz, "studio_albums", lambda *_: self.albums),
            (musicbrainz, "editions", self.ask),
            (musicbrainz, "cover", lambda _: None),
            (following, "_waiting", queue.Queue()),
            (download_all, "_kept", download_all.OrderedDict()),
            (download_all, "_failed", 0),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    # --- The pretend world ---

    def album(self, title, year="1991", date="", editions=None, music=(), fans=()):
        """An album of The Band's, and what MusicBrainz and YouTube have of it."""
        self.albums.append(musicbrainz.Album(title, title, year, date or year))
        self.editions[title] = [edition(title, *SONGS)] if editions is None else editions
        self.offers[(title, "music")] = [{"id": f"MPREb_{one['id']}", "title": one["title"]} for one in music]
        self.offers[(title, "www")] = [
            {"id": f"PL{one['id']}", "title": f"The Band - {title}", "channel": "Some Fan"} for one in fans
        ]
        for one in music:
            self.lists[f"MPREb_{one['id']}"] = one | {"id": f"OLAK5uy_{one['id']}", "title": f"Album - {title}"}
        for one in fans:
            self.lists[f"PL{one['id']}"] = one | {"id": f"PL{one['id']}", "title": f"The Band - {title}"}

    def ask(self, title, artist, wanted=None, album=""):
        self.assertEqual(album, title)  # by its id, never by name
        found = self.editions[album]
        if found is None:
            raise musicbrainz.Unreachable
        return found

    def search(self, address):
        site = address.split("/")[2].split(".")[0]
        self.searched.append(site)
        for (title, where), found in self.offers.items():
            if where == site and finder.quote_plus(f"The Band {title}") in address:
                if found is None:
                    raise yt_dlp.utils.DownloadError("No.")
                return found
        return []

    def youtube(self, address, **options):
        if not options:
            return super().youtube(address)
        name = address.split("=")[-1].split("/")[-1]
        if name in self.lists:
            return self.lists[name]
        raise yt_dlp.utils.DownloadError("The playlist does not exist")

    # --- Using it ---

    def show_artist(self):
        self.web.post("/find", data={"artist": "The Band"}, headers=HX)
        for _ in range(200):
            if not finder.current().busy:
                break
            time.sleep(0.02)
        return self.web.get("/find").text

    def start(self, audio_format="m4a"):
        self.show_artist()
        return self.web.post(
            "/find/all", data={"artist_id": "a1", "audio_format": audio_format}, headers=HX
        ).text

    def go(self):
        while download_all.step():
            pass

    def rows(self):
        return {row["album"]: row for row in store.run_albums()}

    def queued(self):
        return sorted(album.title for album in albums.every())


class Queuing(Running):
    def test_a_perfect_standard_match_is_queued(self):
        self.album("Songs", music=[listing("songs", *SONGS)])
        page = self.start("mp3")
        self.assertIn("Waiting to be checked…", page)
        self.assertIn("Stop", page)
        self.assertIn('hx-trigger="every 2s"', page)
        self.go()
        self.assertEqual(self.queued(), ["Songs"])
        [album] = albums.every()
        self.assertEqual((album.album_group, store.get_album(album.id)["choice"]), ("Songs", "mp3"))
        self.assertEqual(following._waiting.get_nowait().id, "a1")  # its band is followed
        self.assertEqual(self.searched, ["music"])  # no fans looked for
        self.assertEqual(self.rows()["Songs"]["state"], "queued")
        page = self.web.get("/find").text
        self.assertIn('class="mark fits"', page)
        self.assertIn('id="held-Songs">In the queue<', page)
        self.assertNotIn(">Download all<", page)  # nothing left to do
        self.assertNotIn(">Dismiss<", page)
        self.assertNotIn('hx-trigger="every 2s"', page)

    def test_every_reason(self):
        standard = edition("Deluxe Only", *SONGS)
        deluxe = edition("Deluxe Only", *SONGS, "Four", "Five", title="Deluxe Only (Deluxe Edition)", date="2015")
        self.album("Deluxe Only", editions=[standard, deluxe], music=[listing("dx", *SONGS, "Four", "Five")])
        both = [edition("Both", *SONGS), edition("Both", *SONGS, "Four", "Five", title="Both (Deluxe)", date="2015")]
        self.album("Both", editions=both, music=[listing("both-dx", *SONGS, "Four", "Five"), listing("both", *SONGS)])
        self.album("Fans", fans=[listing("fans", *SONGS, maker="Some Fan")])
        self.album("Flawed", music=[listing("flawed", "One", "Two")])
        self.album("Nothing")
        self.album("No List", editions=[edition("No List")])
        self.album("Hidden", music=[listing("hidden", *SONGS, playlist_count=4)])
        unknown = listing("unknown", *SONGS)
        unknown["entries"][1]["duration"] = None
        self.album("Unknown", music=[unknown])
        self.album("Bootleg", editions=[edition("Bootleg", *SONGS, status="Bootleg")], music=[listing("boot", *SONGS)])
        self.album("Undated", editions=[edition("Undated", *SONGS, date="")], music=[listing("undated", *SONGS)])
        shorter = [edition("Shorter", *SONGS, "Four"), edition("Shorter", *SONGS, date="2014")]
        self.album("Shorter", editions=shorter, music=[listing("short", *SONGS)])
        self.start()
        self.go()
        rows = self.rows()
        self.assertEqual(self.queued(), ["Both"])  # and nothing else by mistake
        said = {album: (row["state"], row["reason"] or row["note"]) for album, row in rows.items()}
        self.assertEqual(said, {
            "Deluxe Only": ("review", "Only a deluxe edition was found: 5 tracks, and the original has 3"),
            "Both": ("queued", "A deluxe edition is also available: 5 tracks"),
            "Fans": ("review", "Only a fan's playlist matches"),
            "Flawed": ("review", "Closest has 2 of 3 tracks"),
            "Nothing": ("review", "Nothing found on YouTube"),
            "No List": ("review", "MusicBrainz has no track list to compare"),
            "Hidden": ("review", "YouTube hides 1 of its tracks"),
            "Unknown": ("review", "A track's length is unknown, so it can't be compared"),
            "Bootleg": ("review", "It matches only an unofficial edition"),
            "Undated": ("review", "MusicBrainz doesn't say when its editions came out"),
            "Shorter": ("review", "Only a shorter edition was found: 3 tracks, and the original has 4"),
        })
        page = self.web.get("/find").text
        self.assertEqual(page.count('class="mark differs"'), 10)
        self.assertIn("<b>Needs your review</b> · Only a fan&#39;s playlist matches", page)
        self.assertIn("A deluxe edition is also available: 5 tracks", page)
        self.assertEqual(page.count(">Dismiss<"), 11)  # the reviews, and the note

    def test_the_standard_is_queued_whichever_comes_first(self):
        both = [edition("Both", *SONGS), edition("Both", *SONGS, "Four", title="Both (Deluxe)", date="2015")]
        self.album("Both", editions=both, music=[listing("both", *SONGS), listing("both-dx", *SONGS, "Four")])
        self.start()
        self.go()
        [album] = albums.every()
        self.assertEqual(store.get_album(album.id)["total"], 3)
        self.assertEqual(self.rows()["Both"]["note"], "A deluxe edition is also available: 4 tracks")

    def test_a_perfect_fan_playlist_is_never_queued(self):
        self.album("Fans", music=[listing("flawed", "One", "Two")], fans=[listing("fans", *SONGS, maker="Some Fan")])
        self.start()
        self.go()
        self.assertEqual(self.queued(), [])
        self.assertEqual(self.rows()["Fans"]["reason"], "Only a fan's playlist matches")

    def test_left_out_albums(self):
        self.album("Songs", music=[listing("songs", *SONGS)])
        self.album("Coming", year="2999", date="2999-03-01")
        self.album("Had", music=[listing("had", *SONGS)])
        page = self.show_artist()
        self.assertIn(">Download all<", page)
        self.web.post("/find", data={"artist": "The Band", "artist_id": "a1", "album": "Had", "album_id": "Had"}, headers=HX)
        for _ in range(200):
            if not finder.current().busy:
                break
            time.sleep(0.02)
        answer = self.web.post("/find/preview", data={"source": "OLAK5uy_had"}, headers=HX)
        with mock.patch.object(albums, "cover_of", lambda _: None):
            self.web.post(answer.headers["HX-Redirect"], data={"title": "Had"}, headers=HX)
        self.start()
        self.assertEqual(list(self.rows()), ["Songs"])


class CouldntCheck(Running):
    def test_a_busy_musicbrainz_is_tried_once_more(self):
        self.album("Busy")
        self.editions["Busy"] = None
        self.start()
        self.go()
        row = self.rows()["Busy"]
        self.assertEqual((row["state"], row["reason"], row["tries"]), ("unchecked", "MusicBrainz was too busy", 2))
        self.assertEqual(self.searched, [])
        page = self.web.get("/find").text
        self.assertIn("<b>Couldn't check</b> · MusicBrainz was too busy", page)
        self.assertIn('class="mark unknown"', page)
        self.assertIn(">Try again<", page)
        self.assertNotIn("Nothing found", page)
        self.editions["Busy"] = [edition("Busy", *SONGS)]
        self.offers[("Busy", "music")] = [{"id": "MPREb_busy", "title": "Busy"}]
        self.lists["MPREb_busy"] = listing("busy", *SONGS) | {"id": "OLAK5uy_busy"}
        self.web.post("/find/all/Busy/again", headers=HX)
        self.go()
        self.assertEqual(self.queued(), ["Busy"])

    def test_youtube_failing_twice_running_stops_the_run(self):
        for title in ("First", "Second", "Third", "Fourth"):
            self.album(title)
            self.offers[(title, "music")] = None
        self.start()
        self.go()
        said = {album: (row["state"], row["reason"]) for album, row in self.rows().items()}
        self.assertEqual(set(said.values()), {("unchecked", "YouTube couldn't be searched")})
        self.assertLessEqual(self.searched.count("music"), 4)  # not knocking on and on
        self.assertNotIn("Nothing found", self.web.get("/find").text)

    def test_a_playlist_youtube_couldnt_read(self):
        self.album("Unread")
        self.offers[("Unread", "music")] = [{"id": "MPREb_gone", "title": "Unread"}]
        with mock.patch.object(albums, "_playlist_problem", lambda _: "YouTube couldn't be read. Try again."):
            self.start()
            self.go()
        self.assertEqual(self.rows()["Unread"]["reason"], "YouTube couldn't be read")


class TheRun(Running):
    def setUp(self):
        super().setUp()
        for title in ("First", "Second", "Third"):
            self.album(title, music=[listing(title.lower(), *SONGS)])

    def test_stop(self):
        self.start()
        download_all.step()
        page = self.web.post("/find/all/stop", data={"artist_id": "a1"}, headers=HX).text
        self.assertEqual(list(self.rows()), ["First"])
        self.assertFalse(download_all.running())
        self.go()
        self.assertEqual(self.queued(), ["First"])
        self.assertIn(">Download all<", page)
        self.assertEqual(page.count('class="button main" type="submit">Find<'), 2)

    def test_a_second_artist_goes_after(self):
        self.start()
        other = musicbrainz.Artist("a2", "Other Band", "")
        download_all.start(other, [musicbrainz.Album("Late", "Late", "2001", "2001")], "m4a")
        self.assertEqual([row["album"] for row in store.run_albums()], ["First", "Second", "Third", "Late"])

    def test_clear_and_leaving_the_page_dont_stop_it(self):
        self.start()
        self.web.post("/find/clear", headers=HX)
        self.web.get("/download")
        self.assertTrue(download_all.running())
        self.go()
        self.assertEqual(self.queued(), ["First", "Second", "Third"])

    def test_it_waits_while_find_asks_youtube(self):
        self.start()
        with finder.turn:
            worker = threading.Thread(target=download_all.step)
            worker.start()
            time.sleep(0.2)
            self.assertEqual(self.searched, [])
        worker.join(5)
        self.assertEqual(self.searched, ["music"])

    def test_a_restart_carries_on_and_queues_nothing_twice(self):
        self.start()
        self.go()
        with store._connect() as db:
            db.execute("UPDATE run_albums SET state = 'queueing' WHERE album = 'First'")
            db.execute("UPDATE run_albums SET state = 'checking' WHERE album = 'Second'")
            db.execute("DELETE FROM albums WHERE album_group = 'Second'")
        store.prepare()
        self.assertEqual({k: row["state"] for k, row in self.rows().items()},
                         {"First": "queued", "Second": "waiting", "Third": "queued"})
        self.go()
        self.assertEqual(sorted(self.queued()), ["First", "Second", "Third"])

    def test_the_page_follows_the_run_without_swapping_what_hasnt_changed(self):
        self.start()
        page = self.web.get("/find/results?running=1").text
        self.assertIn('id="all-actions-unchanged"', page)
        self.assertIn('#album-First,#album-Second,#album-Third', page)
        download_all.step()
        page = self.web.get("/find/results?running=1").text
        self.assertNotIn("#album-First", page)
        self.go()
        page = self.web.get("/find/results?running=1").text
        self.assertIn('id="all-actions"', page)
        self.assertNotIn("every 2s", page)

    def test_the_update_waits_for_a_run(self):
        self.start()
        self.assertTrue(download_all.running())
        self.go()
        self.assertFalse(download_all.running())


class Reviews(Running):
    def setUp(self):
        super().setUp()
        self.album("Flawed", music=[listing("flawed", "One", "Two")])
        self.album("Nothing")
        self.start()
        self.go()

    def test_dismiss(self):
        self.assertEqual(download_all.count(), 2)
        page = self.web.delete("/find/all/Nothing", headers=HX).text
        self.assertEqual(download_all.count(), 1)
        self.assertNotIn("Nothing found", page)
        self.assertIn(">Download all<", page)  # it can be gone through again

    def test_queuing_it_from_its_search_clears_it(self):
        self.web.post("/find", data={"artist": "The Band", "artist_id": "a1", "album": "Flawed", "album_id": "Flawed"}, headers=HX)
        for _ in range(200):
            if not finder.current().busy:
                break
            time.sleep(0.02)
        answer = self.web.post("/find/preview", data={"source": "OLAK5uy_flawed"}, headers=HX)
        with mock.patch.object(albums, "cover_of", lambda _: None):
            self.web.post(answer.headers["HX-Redirect"], data={"title": "Flawed"}, headers=HX)
        self.assertEqual(list(self.rows()), ["Nothing"])
        self.assertEqual(download_all.count(), 1)


class GettingBack(Running):
    def setUp(self):
        super().setUp()
        self.album("Songs", music=[listing("songs", *SONGS)])
        self.album("Flawed", music=[listing("flawed", "One", "Two")], fans=[listing("fan", "One", "Two", maker="Some Fan")])
        self.album("Nothing")
        self.start()
        self.go()

    def test_the_number_beside_find_counts_only_reviews(self):
        page = self.web.get("/download").text
        self.assertIn('id="find-count" class="badge" aria-label="2 albums need your review">2<', page)
        page = self.web.delete("/find/all/Nothing", headers=HX).text
        self.assertIn('id="find-count" class="badge" aria-label="1 albums need your review" hx-swap-oob="true">1<', page)
        self.web.delete("/find/all/Flawed", headers=HX)
        self.assertIn('aria-label="0 albums need your review"></span>', self.web.get("/download").text)

    def test_a_line_leads_back_to_the_reviews(self):
        page = self.web.get("/find").text
        self.assertNotIn("need your review.", page)  # the list is showing
        self.web.post("/find/clear", headers=HX)
        page = self.web.get("/find").text
        self.assertIn("2 albums by <b>The Band</b> need your review.", page)
        self.assertIn(">Show albums<", page)
        answer = self.web.post("/find", data={"artist": "The Band", "artist_id": "a1"}, headers=HX)
        self.assertEqual(answer.headers["HX-Redirect"], "/find")
        self.assertNotIn("need your review.", self.web.get("/find").text)
        self.web.delete("/find/all/Nothing", headers=HX)
        self.web.post("/find/clear", headers=HX)
        self.assertIn("1 album by <b>The Band</b> needs your review.", self.web.get("/find").text)

    def test_find_shows_what_the_run_read_without_asking_again(self):
        asked = len(self.searched)
        with mock.patch.object(albums, "_ask_youtube", side_effect=AssertionError("asked YouTube")):
            self.web.post("/find", data={"artist": "The Band", "artist_id": "a1", "album": "Flawed", "album_id": "Flawed"}, headers=HX)
            page = self.web.get("/find").text
        self.assertEqual(len(self.searched), asked)
        self.assertIn("Compared with MusicBrainz", page)
        self.assertIn("2 of 3 tracks", page)
        self.assertIn("Playlist by Some Fan", page)
        self.assertIn("← All albums by The Band", page)
        answer = self.web.post("/find/preview", data={"source": "OLAK5uy_flawed"}, headers=HX)
        with mock.patch.object(albums, "cover_of", lambda _: None):
            self.web.post(answer.headers["HX-Redirect"], data={"title": "Flawed"}, headers=HX)
        self.assertEqual(download_all.count(), 1)
        self.assertIsNone(download_all.kept("Flawed"))

    def test_after_a_restart_find_searches_as_normal(self):
        download_all._kept.clear()
        asked = len(self.searched)
        self.web.post("/find", data={"artist": "The Band", "artist_id": "a1", "album": "Flawed", "album_id": "Flawed"}, headers=HX)
        for _ in range(200):
            if not finder.current().busy:
                break
            time.sleep(0.02)
        self.assertGreater(len(self.searched), asked)

    def test_only_the_last_few_are_kept(self):
        for number in range(download_all.KEPT + 2):
            self.album(f"More {number}")
        self.start()
        self.go()
        self.assertEqual(len(download_all._kept), download_all.KEPT)
        self.assertIsNone(download_all.kept("Flawed"))
