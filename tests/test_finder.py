"""Checks finding albums, without YouTube or MusicBrainz. Run in Docker."""

import time
from unittest import mock

import yt_dlp

from app import albums, downloader, finder, musicbrainz, store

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
            (finder, "PAUSE", 0), (finder, "_search", None), (finder, "_choice", "m4a"), (finder, "_added", ""),
            (finder, "_ask_search", self.search),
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

    def test_another_edition_says_so_and_the_standard_goes_first(self):
        group = {"release-group": {"id": "g", "title": "Songs", "first-release-date": "1991-09-24"}}
        self.held["MPREb_other"] = playlist(
            "Album - Songs (Deluxe Edition)", "One", "Two", "Three", "Four", "Five"
        ) | {"id": "OLAK5uy_other"}
        self.editions = [
            musicbrainz._edition(release("One", "Two", "Three", date="1991-09-24") | group),
            musicbrainz._edition(release("One", "Two", "Three", "Four", "Five", name="Songs (Deluxe Edition)", date="2016") | group),
        ]
        found = self.find()
        self.assertEqual(found[0], "OLAK5uy_right")
        self.assertEqual(found[2], "OLAK5uy_other")  # after the fan's standard one
        page = self.web.get("/find").text
        self.assertIn("✓ 5 of 5 tracks · Deluxe edition, 2 more than the original", page)
        self.assertIn("✓ 3 of 3 tracks<", page.replace("\n", "").replace(" <", "<"))
        self.assertEqual(page.count('class="mark fits"'), 3)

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

        def slow(_album, _artist, wanted, _album_id):
            while wanted():
                time.sleep(0.01)
            raise musicbrainz.Unreachable

        with mock.patch.object(musicbrainz, "editions", slow):
            self.assertEqual(self.find(), [])
        self.assertIn("Nothing found", self.web.get("/find").text)

    def open(self, source):
        data = {"source": source, "audio_format": "mp3"}
        answer = self.web.post("/find/preview", data=data, headers=HX)
        page = answer.headers["HX-Redirect"]
        return page, albums.preview(page.split("/")[-1])

    def test_opening_a_match_asks_nobody_anything(self):
        self.find()
        asked = AssertionError("asked again")
        with mock.patch.object(musicbrainz, "_ask", side_effect=asked), \
                mock.patch.object(musicbrainz, "cover", side_effect=asked), \
                mock.patch.object(albums, "_cover", side_effect=asked), \
                mock.patch.object(albums, "_ask_youtube", side_effect=asked):
            page, found = self.open("OLAK5uy_right")
            text = self.web.get(page).text
        self.assertIn("Matches", text)
        self.assertNotIn("load, change", text)  # so no check begins
        self.assertIn('class="button back" href="/find"', text)
        self.assertEqual((found.choice, found.title, found.year), ("mp3", "Songs", "1991"))
        self.assertEqual(found.chosen, 0)

    def test_its_cover_comes_later_and_once(self):
        self.find()
        page, found = self.open("OLAK5uy_right")
        self.assertIn("Getting the cover", self.web.get(page).text)
        with mock.patch.object(albums, "_musicbrainz_cover", return_value=b"front") as cover:
            for _ in range(2):
                self.assertEqual(self.web.get(f"{page}/cover").content, b"front")
            self.assertEqual(cover.call_count, 1)
        page, found = self.open("PL_whole")  # MusicBrainz has none: take YouTube's
        self.assertEqual(self.web.get(f"{page}/cover").content, b"picture")
        with mock.patch.object(albums, "_cover", return_value=None):
            page, found = self.open("PL_short")
            self.assertEqual(self.web.get(f"{page}/cover").status_code, 404)

    def test_youtubes_details_are_fetched_only_when_chosen(self):
        self.find()
        page, found = self.open("OLAK5uy_right")
        text = self.web.post(f"{page}/details", data={"details": -1}, headers=HX).text
        self.assertIn('value="1999"', text)
        self.assertEqual(albums.cover_of(found), b"picture")
        with mock.patch.object(albums, "_look_closer", side_effect=AssertionError("asked twice")):
            for details in (0, -1):
                data = {"details": details, "title": found.title, "artist": found.artist, "year": ""}
                self.web.post(f"{page}/details", data=data, headers=HX)
        self.assertEqual((found.chosen, found.year), (None, ""))

    def test_adding_at_once_still_gets_the_cover(self):
        self.find()
        page, found = self.open("PL_whole")
        with mock.patch.object(downloader, "wake"):
            self.web.post(page, data={"title": "Songs", "artist": "The Band", "year": "1991"}, headers=HX)
        [album] = albums.every()
        self.assertEqual((self.folder / album.folder / "cover.jpg").read_bytes(), b"picture")

    def test_opening_one_that_is_not_matched(self):
        self.editions = []
        self.find()
        with mock.patch.object(albums, "listing", side_effect=AssertionError("read twice")):
            page, found = self.open("OLAK5uy_right")
        self.assertEqual((found.matches, found.year), ([], "1999"))
        self.assertIn("load, change", self.web.get(page).text)

    def test_opening_one_while_it_is_checked(self):
        result = finder.Result("PL_whole", title="Songs", maker="Some Fan")
        finder._search = finder.Search("The Band", "Songs", [result], editions=self.editions)
        page, found = self.open("PL_whole")
        self.assertEqual((found.chosen, found.year), (0, "1991"))

    def test_opening_something_that_is_gone(self):
        self.find()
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


    def test_clear(self):
        self.web.post("/find", data={"artist": "The Band", "album": "Songs", "audio_format": "mp3"}, headers=HX)
        self.assertEqual(self.web.post("/find/clear").status_code, 403)
        answer = self.web.post("/find/clear", headers=HX)
        self.assertEqual(answer.headers["HX-Redirect"], "/find")
        self.assertIsNone(finder.current())
        page = self.web.get("/find").text
        self.assertIn('name="artist" type="text" value=""', page)
        self.assertIn('name="album" type="text" value=""', page)
        self.assertNotIn("The Band", page)
        self.assertIn('value="mp3" checked', page)  # the format stays
        self.assertEqual(self.web.post("/find/clear", headers=HX).status_code, 200)  # also when empty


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

    def test_clear_after_an_artist(self):
        self.post(artist="the band")
        self.assertIn("studio albums by", self.web.get("/find").text)
        self.web.post("/find/clear", headers=HX)
        page = self.web.get("/find").text
        self.assertNotIn("studio albums by", page)
        self.assertNotIn("The Band", page)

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

    def pick(self, **data):
        """Finds an album from the list, opens the best result and downloads it."""
        offers = lambda address: self.offers[address.split("/")[2].split(".")[0]]
        with mock.patch.object(finder, "_ask_search", offers):
            self.post(artist="The Band", artist_id="a1", album="Songs", album_id="g2", **data)
        answer = self.web.post("/find/preview", data={"source": "OLAK5uy_right"} | data, headers=HX)
        with mock.patch.object(downloader, "wake"):
            return self.web.post(answer.headers["HX-Redirect"], headers=HX,
                                 data={"title": "Songs", "artist": "The Band", "year": "1995"})

    def test_after_download_the_list_is_back(self):
        self.post(artist="the band")
        self.calls.clear()
        self.assertEqual(self.pick(audio_format="mp3").headers["HX-Redirect"], "/find")
        page = self.web.get("/find").text
        self.assertIn("2 studio albums", page)
        self.assertIn("<b>Songs</b> was added to the queue", page)
        self.assertIn('value="mp3" checked', page)
        self.assertEqual(self.calls, [])
        self.assertNotIn("was added", self.web.get("/find").text)  # said only once

    def test_what_is_already_there_is_marked(self):
        self.post(artist="the band")
        self.pick()
        page = self.web.get("/find").text
        self.assertIn('id="held-g2">In the queue<', page)  # not its namesake
        self.assertNotIn('id="held-g1"', page)
        self.assertIn('hx-select-oob="#watch,#held-g2"', page)
        [album] = albums.every()
        address = f"/library/albums/{album.id}?back=find"
        self.assertIn(f'href="{address}">Open<', page)
        self.assertNotIn('name="album_id" value="g2"', page)  # so no Find button
        self.assertIn('name="album_id" value="g1"', page)
        answer = self.web.get(address, follow_redirects=False)
        self.assertEqual(answer.headers["location"], "/download")  # nothing in the Loft yet
        self.work()
        self.assertIn('href="/find">← Back', self.web.get(address).text)
        self.assertIn('href="/library">← Back', self.web.get(address.split("?")[0]).text)
        page = self.web.get("/find/results").text
        self.assertIn('id="held-g2">In the Loft<', page)
        self.assertNotIn("every 3s", page)
        [album] = albums.every()
        with store._connect() as db:
            db.execute("UPDATE downloads SET status = 'failed' WHERE number = 2")
            db.execute("UPDATE albums SET album_group = '', artist = 'THE BÁND'")  # an older record
        page = self.web.get("/find/results").text
        self.assertIn('problem" id="held-g2">In the Loft, 2 of 3 tracks<', page)
        self.assertNotIn('id="held-g1"', page)
        albums.delete(albums.get(album.id))
        self.assertNotIn("held-g2", self.web.get("/find/results").text)

    def test_after_download_the_results_are_back(self):
        self.find()
        answer = self.web.post("/find/preview", data={"source": "OLAK5uy_right"}, headers=HX)
        with mock.patch.object(downloader, "wake"):
            answer = self.web.post(answer.headers["HX-Redirect"], data={"title": "Songs"}, headers=HX)
        self.assertEqual(answer.headers["HX-Redirect"], "/find")
        page = self.web.get("/find").text
        self.assertIn("Compared with MusicBrainz", page)
        self.assertEqual(page.count("In the queue"), 1)
