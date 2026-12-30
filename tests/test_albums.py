"""Checks albums from preview to zip, without YouTube. Run in Docker."""

import io
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4

from app import albums, cookies, covers, downloader, library, links, main, names, store, tags, trash

HX = {"HX-Request": "true"}


def entry(title, artist="The Band - Topic", duration=61):
    return {"id": f"id-{title}", "title": title, "uploader": artist, "duration": duration}


class Pretend(unittest.TestCase):
    """A Hayloft with a pretend YouTube behind it."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.broken = set()
        for target, name, value in [
            (store, "DATABASE", self.folder / "test.db"),
            (cookies, "COOKIES", self.folder / "cookies.txt"),
            (covers, "FOLDER", self.folder / "covers"),
            (albums, "DOWNLOADS", self.folder),
            (library, "DOWNLOADS", self.folder),
            (trash, "DOWNLOADS", self.folder),
            (downloader, "DOWNLOADS", self.folder),
            (downloader, "UNFINISHED", self.folder / ".unfinished"),
            (downloader, "_download", self.pretend),
            (main, "DOWNLOADS", self.folder),
            (albums, "_ask_youtube", self.youtube),
            (albums, "_cover", lambda *_: b"picture"),
            (albums, "_music_page", lambda _: self.music_page),
            (tags, "write", lambda path, **details: self.tagged.append(details)),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.tagged = []
        self.music_page = ""
        self.page_artists = ["The Band"] * 9
        self.playlist = {
            "title": "Album - Songs: One/Two",
            "entries": [entry("First"), entry("Second", "Guest"), entry("Third?")],
        }
        store.prepare()
        self.web = TestClient(main.app)

    def youtube(self, address, **options):
        if options:
            return self.playlist
        return {"release_year": 1999, "artists": [self.page_artists.pop(0)]}

    def pretend(self, job, folder):
        if job.row["title"] in self.broken:
            raise downloader.Skipped("No good.")
        made = folder / "x.m4a"
        made.write_text("sound")
        return downloader._file_in_album(
            albums.get(job.row["album_id"]), job.row, made, {}
        )

    def work(self):
        """Does what the download worker does, until nothing is waiting."""
        while row := store.take_next():
            downloader._run(downloader.Job(row))

    def add(self, source="OLAK5uy_x", kind="audio", **names):
        found = albums.read(source, kind, "m4a" if kind == "audio" else "1080")
        details = {"title": found.title, "artist": found.artist, "year": found.year}
        return albums.add(found, **details | names)

    def files(self):
        return sorted(
            str(path.relative_to(self.folder))
            for path in self.folder.rglob("*")
            if path.suffix in (".m4a", ".mp4") and ".trash" not in path.parts
        )


class Albums(Pretend):
    def test_reads_an_album(self):
        found = albums.read("OLAK5uy_x", "audio", "m4a")
        self.assertEqual(
            (found.title, found.artist, found.year), ("Songs: One/Two", "The Band", "1999")
        )

    def test_finds_the_artist_when_youtube_names_none(self):
        self.playlist["entries"] = [entry("A", "Release - Topic"), entry("B", "Release - Topic")]
        for pages, artist in [(["X", "X"], "X"), (["X", "Y"], "Various Artists")]:
            self.page_artists = pages
            self.assertEqual(albums.read("OLAK5uy_x", "audio", "m4a").artist, artist)

    def test_a_playlist_made_by_a_fan(self):
        for title, album in [
            ("The Band - Songs (Full Album)", "Songs"),
            ("The Band - SONGS album", "SONGS"),
            ("The Band - The Album", "The Album"),
            ("Album", "Album"),
        ]:
            self.playlist = {
                "title": title,
                "entries": [entry(f"The Band - {name}", "Some Fan") for name in ("One", "Two - Live")]
                + [entry("Intro", "Some Fan")],
            }
            found = albums.read("PLx", "audio", "m4a")
            self.assertEqual((found.title, found.artist), (album, "The Band"))
            self.assertEqual([item.title for item in found.tracks], ["One", "Two - Live", "Intro"])
        video = albums.read("PLx", "video", "1080")
        self.assertEqual(video.tracks[0].title, "The Band - One")

    def test_warns_about_music_videos(self):
        titles = ["One", "Two", "Band - Three [Official Music Video]", "Four (Official Video)", "Official Videos"]
        self.playlist["entries"] = [entry(title) for title in titles]
        for number, item in enumerate(self.playlist["entries"]):
            item["id"] = f"video-id-0{number}"
        self.music_page = "".join(
            f'{{"videoId":"video-id-0{number}","x":{{"musicVideoType":"MUSIC_VIDEO_TYPE_{label}"}}}}'
            for number, label in [(0, "ATV"), (1, "OMV"), (3, "ATV")]
        )
        found = albums.read("OLAK5uy_x", "audio", "m4a")
        self.assertEqual(
            [track.music_video for track in found.tracks], [False, True, True, False, False]
        )
        page = self.web.get(f"/preview/{found.token}").text
        self.assertIn("2 of these 5 tracks are music videos", page)
        self.assertIn("Cancel", page)
        # Nobody needs that warning when they asked for the videos.
        found = albums.read("OLAK5uy_x", "video", "1080")
        self.assertNotIn("music video", self.web.get(f"/preview/{found.token}").text.lower().replace("[official music video]", ""))

    def test_long_playlists_may_hold_more_music_videos(self):
        self.playlist["entries"] = [entry(f"{n} (Music Video)") for n in range(101)]
        found = albums.read("PLx", "audio", "m4a")
        self.assertIn("At least 101 of", self.web.get(f"/preview/{found.token}").text)

    def test_no_warning_without_music_videos(self):
        found = albums.read("OLAK5uy_x", "audio", "m4a")
        self.assertNotIn("Cancel", self.web.get(f"/preview/{found.token}").text)

    def test_a_complete_album(self):
        album = self.add()
        self.work()
        base = "Audio/The Band/Songs： One⧸Two/"
        self.assertEqual(
            self.files(),
            [base + "01 - First.m4a", base + "02 - Second.m4a", base + "03 - Third？.m4a"],
        )
        self.assertTrue(albums.get(album).complete)
        self.assertEqual(albums.unfinished(), [])
        self.assertEqual(self.tagged[1]["artist"], "Guest")
        self.assertEqual(self.tagged[1]["album_artist"], "The Band")
        self.assertEqual(self.tagged[1]["cover"], b"picture")
        self.assertEqual((self.tagged[1]["number"], self.tagged[1]["total"]), (2, 3))

    def test_an_incomplete_album_says_so_until_retried(self):
        self.broken = {"Second"}
        album = self.add()
        self.work()
        for page in ("/downloads", f"/library/albums/{album}"):
            self.assertIn("2. Second: No good.", self.web.get(page).text)
        self.assertIn("Incomplete: 2 of 3 tracks", self.web.get("/library").text)
        self.assertIn("incomplete.zip", self.web.get(f"/library/albums/{album}/zip").headers["content-disposition"])
        # Taken off the Downloads page, it still isn't passed off as complete.
        self.web.delete(f"/albums/{album}/notice", headers=HX)
        self.assertNotIn("Second", self.web.get("/downloads").text)
        self.assertIn("Incomplete: 2 of 3 tracks", self.web.get("/library").text)
        self.broken = set()
        self.web.post(f"/albums/{album}/retry", headers=HX)
        self.work()
        self.assertTrue(albums.get(album).complete)
        self.assertEqual(len(self.files()), 3)

    def test_unavailable_and_hidden_tracks_count_as_missing(self):
        self.playlist["entries"][0] = entry("[Deleted video]", None, None)
        self.playlist["playlist_count"] = 4
        album = self.add()
        self.work()
        album = albums.get(album)
        self.assertEqual(album.count, "2 of 4 tracks")
        self.assertFalse(album.complete)
        self.assertIn("02 - Second", self.files()[0])
        self.assertIn("YouTube is hiding 1", self.web.get("/downloads").text)

    def test_the_final_check_notices_a_lost_file(self):
        album = self.add()
        self.work()
        (self.folder / self.files()[1]).unlink()
        albums.final_check(album)
        self.assertEqual(albums.get(album).count, "2 of 3 tracks")

    def test_stop(self):
        album = self.add()
        downloader.stop_album(album)
        self.assertIsNone(store.take_next())
        self.assertIn("Stopped", self.web.get("/downloads").text)
        self.web.delete(f"/albums/{album}/notice", headers=HX)
        self.assertIsNone(albums.get(album))
        self.assertFalse((self.folder / "Audio/The Band").exists())

    def test_the_same_album_twice_gets_its_own_folder(self):
        self.add(), self.add()
        self.work()
        self.assertEqual(len(self.files()), 6)
        self.assertTrue(any("One⧸Two (2)/01 - First" in name for name in self.files()))

    def test_delete_erases_only_that_album(self):
        first, second = self.add(), self.add(title="Other", artist="Someone")
        self.work()
        self.web.delete(f"/library/albums/{first}", headers=HX)
        self.assertEqual(len(self.files()), 3)
        self.assertFalse((self.folder / "Audio/The Band").exists())
        self.assertTrue(albums.get(second).complete)

    def test_zip(self):
        album = self.add(title="Café")
        self.work()
        answer = self.web.get(f"/library/albums/{album}/zip")
        self.assertIn("The%20Band%20-%20Caf%C3%A9.zip", answer.headers["content-disposition"])
        bundle = zipfile.ZipFile(io.BytesIO(answer.content))
        self.assertIsNone(bundle.testzip())
        self.assertEqual(bundle.namelist()[0], "The Band - Café/01 - First.m4a")

    def test_search_finds_artists_and_tracks(self):
        self.add()
        self.work()
        for words, count in [("band", 1), ("second songs", 1), ("nothing", 0)]:
            self.assertEqual(len(library.search(words)), count, words)

    def test_a_video_playlist(self):
        self.add("PLx", "video", title="Holiday")
        self.work()
        self.assertEqual(self.files()[0], "Video/Holiday/01 - First.m4a")
        self.assertEqual(self.tagged, [])

    def test_awkward_names_stay_inside_the_downloads_folder(self):
        for name in ("..", "/etc", "../../x", " . ", "é" * 300):
            safe = names.safe(name)
            self.assertNotIn("/", safe)
            self.assertNotIn(safe, ("", ".", ".."))
            self.assertLessEqual(len(safe.encode()), 180)

    def test_the_list_follows_the_queue(self):
        def single(status):
            number = store.add("x", "audio", "m4a")
            store.set_title(number, status)
            return number

        store.set_stopped(single("stopped"))
        single("now")
        album = self.add(title="next")
        single("last")
        store.set_stopped(single("stopped later"))
        store.take_next()

        def names():
            return [item["title"] if not isinstance(item, albums.Album) else item.title
                    for item in downloader.listed()]

        self.assertEqual(names(), ["now", "next", "last", "stopped later", "stopped"])
        page = self.web.get("/downloads").text
        places = [page.index(f">{name}<") for name in ("now", "The Band - next (1999)", "last")]
        self.assertEqual(places, sorted(places))
        self.assertEqual((page.count("Downloading…"), page.count("Waiting…")), (1, 2))
        downloader.stop_album(album)
        self.assertEqual(names(), ["now", "last", "stopped later", "next", "stopped"])

    def test_the_whole_way_through_the_pages(self):
        link = {"link": "https://music.youtube.com/playlist?list=OLAK5uy_x", "kind": "audio"}
        page = self.web.post("/downloads", data=link, headers=HX).headers["HX-Redirect"]
        self.assertIn("3 tracks · 3 min · M4A", self.web.get(page).text)
        names = {"title": "T", "artist": "<b>", "year": "99"}
        self.assertIn("four digits", self.web.post(page, data=names, headers=HX).text)
        with mock.patch.object(downloader, "wake"):
            self.web.post(page, data=names | {"year": ""}, headers=HX)
        self.assertEqual(albums.unfinished()[0].full_name, "<b> - T")
        self.assertNotIn("<b> - T", self.web.get("/downloads").text)
        self.assertEqual(str(self.web.get(page).url.path), "/find")  # by way of /

    def test_playing_is_for_finished_audio(self):
        self.broken = {"Second"}
        album = self.add()
        self.work()
        page = self.web.get(f"/library/albums/{album}").text
        self.assertEqual(page.count("data-play="), 2)
        self.assertIn('id="player"', page)
        track = albums.get(album).done[0]["id"]
        part = self.web.get(f"/library/{track}/file", headers={"Range": "bytes=1-2"})
        self.assertEqual((part.status_code, part.content), (206, b"ou"))
        self.assertEqual(part.headers["content-type"], "audio/mp4")

        video = self.add(kind="video")
        self.work()
        self.assertNotIn("data-play=", self.web.get(f"/library/albums/{video}").text)


class RealFiles(unittest.TestCase):
    def test_tags_are_written(self):
        folder = Path(tempfile.mkdtemp())
        details = dict(title="T", artist="A", album="B", album_artist="C",
                       number=2, total=9, year="1999", cover=b"\xff\xd8picture")
        for name in ("a.m4a", "a.mp3"):
            path = folder / name
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", path], check=True)
            tags.write(path, **details)
        song = MP4(folder / "a.m4a")
        self.assertEqual((song["\xa9nam"], song["trkn"]), (["T"], [(2, 9)]))
        self.assertEqual(bytes(song["covr"][0]), details["cover"])
        song = MP3(folder / "a.mp3")
        self.assertEqual((str(song["TPE2"]), str(song["TRCK"])), ("C", "2/9"))
        self.assertEqual(song.tags.getall("APIC")[0].data, details["cover"])
        # The year must use the tag that belongs to ID3 2.3.
        raw = (folder / "a.mp3").read_bytes()
        self.assertIn(b"TYER", raw)
        self.assertNotIn(b"TDRC", raw)
