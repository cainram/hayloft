"""Checks finding albums, without YouTube or MusicBrainz. Run in Docker."""

import time
from unittest import mock

import yt_dlp

from app import albums, finder, musicbrainz

from .test_albums import HX, Pretend, entry
from .test_musicbrainz import release


def playlist(title, *songs, seconds=200, maker="The Band - Topic"):
    return {
        "id": f"PL-{title}",
        "title": title,
        "entries": [entry(song, maker, seconds) for song in songs],
        "thumbnails": [{"url": "https://x/large", "width": 900}, {"url": "https://x/small", "width": 90}],
    }


def offer(source, title="", channel="Some Fan"):
    return {"id": source, "title": title, "channel": channel}


class Searching(Pretend):
    def setUp(self):
        super().setUp()
        self.held = {
            "MPREb_right": playlist("Album - Songs", "One", "Two", "Three") | {"id": "OLAK5uy_right"},
            "MPREb_other": playlist("Album - Something Else", "One", "Two", "Three") | {"id": "OLAK5uy_other"},
            "PL_short": playlist("Songs (full album)", "One", "Two"),
            "PL_whole": playlist("The Band - Songs", "One", "Two", "Three"),
            "PL_junk": playlist("songs to sleep to", "Rain", "Wind", "Sea", "Fire"),
        }
        self.offers = {
            "music": [offer("MPREb_other"), offer("MPREb_right")],
            "www": [offer("PL_short", "Songs (full album)"), offer("PL_gone", "Songs"),
                    offer("PL_nothing", "Another thing"), offer("PL_whole", "The Band - Songs"),
                    offer("PL_junk", "songs to sleep to")],
        }
        self.editions = [musicbrainz._edition(release("One", "Two", "Three"))]
        for target, name, value in [
            (finder, "PAUSE", 0), (finder, "_search", None), (finder, "_ask_search", self.search),
            (musicbrainz, "editions", lambda *_: self.ask()), (musicbrainz, "find", lambda *_: []),
            (musicbrainz, "cover", lambda _: None),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self):
        if self.editions is None:
            raise musicbrainz.Unreachable
        return self.editions

    def search(self, address):
        self.assertIn("The+Band+Songs", address)
        offers = self.offers[address.split("/")[2].split(".")[0]]
        if offers is None:
            raise yt_dlp.utils.DownloadError("No.")
        return offers

    def youtube(self, address, **options):
        if not options:
            return super().youtube(address)
        name = address.split("=")[-1].split("/")[-1]
        for source, held in self.held.items():
            if name in (source, held["id"]):
                return held
        raise yt_dlp.utils.DownloadError("The playlist does not exist")

    def find(self):
        self.web.post("/find", data={"artist": "The Band", "album": " Songs "}, headers=HX)
        for _ in range(200):
            if not finder.current().busy:
                break
            time.sleep(0.02)
        self.assertFalse(finder.current().busy)
        return [result.source for result in finder.current().shown]


class Finding(Searching):
    def test_the_best_come_first_and_others_are_left_out(self):
        self.assertEqual(self.find(), ["OLAK5uy_right", "PL_whole", "PL_short"])
        page = self.web.get("/find").text
        self.assertIn("✓ 3 of 3 tracks", page)
        self.assertIn("2 of 3 tracks", page)
        self.assertIn("Playlist by Some Fan", page)
        self.assertEqual([page.count(f'class="mark {kind}"') for kind in ("fits", "differs")], [2, 1])
        self.assertIn("https://x/small", page)
        self.assertNotIn("every 1s", page)

    def test_flaws_count_against_a_playlist(self):
        self.held["MPREb_right"]["entries"][1]["title"] = "Two (Official Video)"
        self.held["PL_whole"]["entries"][2]["duration"] = 300
        self.held["PL_whole"]["entries"].append(entry("Interview", "x", 999))
        self.assertEqual(self.find(), ["OLAK5uy_right", "PL_short", "PL_whole"])
        page = self.web.get("/find").text
        self.assertIn("3 of 3 tracks · 1 music video", page)
        self.assertEqual(page.count('class="mark differs"'), 3)
        self.assertIn("3 of 3 tracks · 1 extra track · 1 track may be another version", page)

    def test_without_musicbrainz(self):
        for self.editions, words in [(None, "too busy"), ([], "Not found on MusicBrainz")]:
            self.assertEqual(self.find(), ["OLAK5uy_right", "PL_short", "PL_whole", "PL_junk"])
            page = self.web.get("/find").text
            self.assertIn(words, page)
            self.assertEqual(page.count('class="mark unknown"'), 4)

    def test_a_misspelled_name_is_found_by_its_songs(self):
        match = musicbrainz.compare(
            albums.listing("MPREb_right", "audio").tracks, self.editions
        )
        self.editions = []
        with mock.patch.object(musicbrainz, "find", return_value=match) as find:
            self.assertEqual(self.find(), ["OLAK5uy_right", "PL_whole", "PL_short"])
        self.assertEqual(find.call_args.args[0], "Songs")
        self.assertIn("✓ 3 of 3 tracks", self.web.get("/find").text)

    def test_when_youtube_fails(self):
        self.offers["music"] = None
        self.assertEqual(self.find(), ["PL_whole", "PL_short"])
        self.offers["www"] = None
        self.assertEqual(self.find(), [])
        self.assertIn("YouTube couldn&#39;t be searched", self.web.get("/find").text)
        self.offers = {"music": [], "www": []}
        self.find()
        self.assertIn("Nothing found", self.web.get("/find").text)

    def test_stops_asking_when_there_is_nothing_to_compare(self):
        self.offers = {"music": [], "www": []}

        def slow(_album, _artist, wanted):
            while wanted():
                time.sleep(0.01)
            raise musicbrainz.Unreachable

        with mock.patch.object(musicbrainz, "editions", slow):
            self.assertEqual(self.find(), [])
        self.assertIn("Nothing found", self.web.get("/find").text)

    def test_opening_one_shows_the_usual_preview(self):
        self.find()
        data = {"source": "OLAK5uy_right", "audio_format": "mp3"}
        with mock.patch.object(musicbrainz, "find", side_effect=AssertionError("asked twice")):
            page = self.web.post("/find/preview", data=data, headers=HX).headers["HX-Redirect"]
            self.web.post(f"{page}/check", headers=HX)
            text = self.web.get(page).text
        self.assertIn("Matches", text)
        self.assertIn('class="button back" href="/find"', text)
        found = albums.preview(page.split("/")[-1])
        self.assertEqual((found.choice, found.title, found.year), ("mp3", "Songs", "1991"))
        for source in ("PL_gone", "no good!"):
            answer = self.web.post("/find/preview", data={"source": source}, headers=HX)
            self.assertNotIn("HX-Redirect", answer.headers)
            self.assertTrue(answer.text)

    def test_a_result_is_marked_while_it_is_checked(self):
        waiting = finder.Result("PL_1", title="Songs", maker="Some Fan")
        read = finder.Result("PL_2", title="Songs", maker="Some Fan")
        read.listing = albums.listing("PL_whole", "audio")
        finder._search = finder.Search("The Band", "Songs", [waiting, read], searching=False)
        self.assertEqual(self.web.get("/find").text.count('class="mark checking"'), 2)

    def test_without_an_artist_nothing_starts(self):
        self.web.post("/find", data={"artist": " ", "album": "Songs"}, headers=HX)
        self.assertIsNone(finder.current())
        self.assertEqual(self.web.get("/find").status_code, 200)


class FindingAnArtist(Searching):
    """With only an artist, their albums are listed."""

    def setUp(self):
        super().setUp()
        self.calls, self.busy = [], False
        self.right = musicbrainz.Artist("a1", "The Band", "from here")
        self.other = musicbrainz.Artist("a2", "Band, The", "tribute")
        self.known = [self.right, self.other]
        self.albums = {"a1": [musicbrainz.Album("g1", "Songs", "1991"), musicbrainz.Album("g2", "Songs", "1995")],
                       "a2": []}
        for target, name, value in [
            (finder, "_artists", {}), (finder, "_albums", {}),
            (musicbrainz, "artists", self.ask_artists), (musicbrainz, "studio_albums", self.ask_albums),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ask_artists(self, name, wanted):
        self.calls.append(name)
        if self.busy:
            raise musicbrainz.Unreachable
        return self.known

    def ask_albums(self, artist, wanted):
        self.calls.append(artist.id)
        return self.albums[artist.id]

    def post(self, **data):
        answer = self.web.post("/find", data=data, headers=HX)
        for _ in range(200):
            if not finder.current().busy:
                break
            time.sleep(0.02)
        self.assertFalse(finder.current().busy)
        return answer

    def test_an_artist_alone_lists_their_albums(self):
        with mock.patch.object(finder, "_ask_search", side_effect=AssertionError("YouTube was asked")):
            self.post(artist=" the band ")
            page = self.web.get("/find").text
            self.assertIn("2 studio albums by <b>The Band</b>, from here", page)
            self.assertLess(page.index("1991"), page.index("1995"))
            self.assertIn("Not this one?", page)
            self.post(artist="the band", artist_id="a2")
            self.assertIn("No studio albums by Band, The", self.web.get("/find").text)

    def test_nothing_is_asked_twice(self):
        for name in ("the band", "The Band", "THE BAND "):
            self.post(artist=name)
        self.assertEqual(self.calls, ["the band", "a1"])
        self.known = []
        for _ in range(2):
            self.post(artist="Nobody")
            self.assertIn("doesn't know this artist", self.web.get("/find").text)
        self.assertEqual(self.calls, ["the band", "a1", "Nobody"])

    def test_picking_an_album_and_going_back(self):
        self.known = [musicbrainz.Artist("a1", "The Bánd", "")]
        self.post(artist="the band")
        self.calls.clear()
        with mock.patch.object(musicbrainz, "editions", return_value=self.editions) as editions, \
                mock.patch.object(finder, "_ask_search", lambda address: self.offers[address.split("/")[2].split(".")[0]]):
            answer = self.post(artist="The Bánd", artist_id="a1", album="Songs", album_id="g2")
        self.assertEqual(answer.headers["HX-Redirect"], "/find")
        self.assertEqual(editions.call_args.args[3], "g2")
        page = self.web.get("/find").text
        self.assertIn("✓ 3 of 3 tracks", page)
        self.assertIn("← All albums by The Bánd", page)
        self.post(artist="The Bánd", artist_id="a1")
        self.assertIn("2 studio albums", self.web.get("/find").text)
        self.assertEqual(self.calls, [])

    def test_when_musicbrainz_is_too_busy(self):
        self.busy = True
        self.post(artist="The Band")
        self.assertIn("too busy", self.web.get("/find").text)
        self.busy = False
        self.post(artist="The Band")
        self.assertIn("2 studio albums", self.web.get("/find").text)
