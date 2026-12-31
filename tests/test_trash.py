"""Checks the Trash and recent downloads. Needs the app's tools: run it in Docker."""

from unittest import mock

from app import albums, downloader, library, store, trash

from .test_albums import HX, Pretend


class Trash(Pretend):
    def single(self, title="Song"):
        download = store.add("x", "audio", "m4a")
        store.take_next()
        store.set_title(download, title)
        path = self.folder / "Audio" / f"{title}.m4a"
        path.parent.mkdir(exist_ok=True)
        path.write_text(title)
        store.set_done(download, f"Audio/{title}.m4a", len(title))
        return download

    def on_disk(self):
        return sorted(
            str(path.relative_to(self.folder))
            for path in self.folder.rglob("*")
            if path.is_file() and path.suffix in (".m4a", ".jpg")
        )

    def titles(self):
        return [item["title"] for item in library.search("")]

    def put_back(self):
        entry = trash.entries()[0].id
        return self.web.post(f"/settings/trash/{entry}/put-back", headers=HX).text

    def test_a_single_download_there_and_back(self):
        song = self.single()
        before = dict(store.get(song))
        self.assertNotIn("Song", self.web.delete(f"/library/{song}", headers=HX).text)
        self.assertEqual(self.on_disk(), [".trash/1/Audio/Song.m4a"])
        self.assertEqual(self.web.get(f"/library/{song}/file").status_code, 404)
        self.assertIn("Song", self.web.get("/settings/trash").text)
        self.assertIn("<p>1 item.</p>", self.web.get("/settings").text)

        self.assertIn("The Trash is empty", self.put_back())
        self.assertEqual(dict(store.get(song)), before)
        self.assertEqual(self.web.get(f"/library/{song}/file").text, "Song")

    def test_put_back_never_overwrites(self):
        self.web.delete(f"/library/{self.single()}", headers=HX)
        (self.folder / "Audio/Song.m4a").write_text("another")
        self.put_back()
        self.assertEqual(self.on_disk(), ["Audio/Song (2).m4a", "Audio/Song.m4a"])
        self.assertEqual((self.folder / "Audio/Song.m4a").read_text(), "another")

    def test_an_album_there_and_back(self):
        album = self.add()
        self.work()
        before = self.on_disk()
        self.web.delete(f"/library/albums/{album}", headers=HX)
        self.assertIsNone(albums.get(album))
        self.assertFalse((self.folder / "Audio/The Band").exists())
        self.assertIn("3 tracks", self.web.get("/settings/trash").text)
        self.put_back()
        self.assertEqual(self.on_disk(), before)
        self.assertTrue(albums.get(album).complete)
        self.assertTrue(albums.get(album).cover)

    def test_an_album_whose_folder_was_taken_meanwhile(self):
        album = self.add()
        self.work()
        self.web.delete(f"/library/albums/{album}", headers=HX)
        again = self.add()
        self.work()
        self.put_back()
        self.assertTrue(albums.get(album).folder.endswith("(2)"))
        for number in (album, again):
            albums.final_check(number)
            self.assertTrue(albums.get(number).complete)
        self.assertEqual(len(self.on_disk()), 8)

    def test_an_incomplete_album_stays_incomplete(self):
        self.broken = {"Second"}
        album = self.add()
        self.work()
        self.web.delete(f"/library/albums/{album}", headers=HX)
        self.put_back()
        self.assertEqual(albums.get(album).count, "2 of 3 tracks")
        self.assertTrue(albums.get(album).retryable)

    def trashed(self):
        return [entry.item["title"] for entry in trash.entries()]

    def disk(self, size):
        """Pretends the disk has this much room besides what the Trash holds."""

        def usage(_):
            held = sum(entry.size for entry in trash.entries())
            return mock.Mock(free=size - held)

        patch = mock.patch.object(trash.shutil, "disk_usage", usage)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_oldest_go_when_the_trash_is_over_its_share(self):
        self.disk(50)  # so the Trash may hold 30: five songs of 6
        for number in range(7):
            self.web.delete(f"/library/{self.single(f'Song {number}')}", headers=HX)
        self.assertEqual(self.trashed(), [f"Song {number}" for number in (6, 5, 4, 3, 2)])
        self.assertEqual(len(self.on_disk()), 5)

    def test_it_shrinks_when_the_disk_fills_up(self):
        self.disk(1000)
        for number in range(7):
            self.web.delete(f"/library/{self.single(f'Song {number}')}", headers=HX)
        self.assertEqual(len(self.trashed()), 7)
        self.disk(25)  # room for two
        trash.thin()
        self.assertEqual(self.trashed(), ["Song 6", "Song 5"])
        self.disk(0)
        trash.thin()
        self.assertEqual((self.trashed(), self.on_disk()), ([], []))

    def test_trouble_with_the_trash_never_stops_downloads(self):
        song = store.add("x", "audio", "m4a")
        with (
            mock.patch.object(trash, "thin", side_effect=OSError),
            mock.patch.object(downloader, "_run", side_effect=SystemExit) as run,
            self.assertRaises(SystemExit),  # the only way out of the endless loop
        ):
            downloader._work()
        self.assertEqual(run.call_args.args[0].id, song)

    def test_erasing_just_one(self):
        for title in ("One", "Two", "Three"):
            self.web.delete(f"/library/{self.single(title)}", headers=HX)
        page = self.web.delete(f"/settings/trash/{trash.entries()[1].id}", headers=HX)
        self.assertNotIn("Two", page.text)
        self.assertEqual(self.trashed(), ["Three", "One"])
        self.assertEqual(len(self.on_disk()), 2)

    def test_empty_trash(self):
        kept = self.single("Kept")
        self.web.delete(f"/library/{self.single('Gone')}", headers=HX)
        self.assertIn("The Trash is empty", self.web.delete("/settings/trash", headers=HX).text)
        self.assertEqual(self.on_disk(), ["Audio/Kept.m4a"])
        self.assertIsNotNone(store.get(kept))

    def test_a_file_already_taken_elsewhere_leaves_nothing_behind(self):
        song = self.single()
        (self.folder / "Audio/Song.m4a").unlink()
        self.web.delete(f"/library/{song}", headers=HX)
        self.assertEqual((self.titles(), trash.entries()), ([], []))

    def test_recent_downloads(self):
        self.assertNotIn("Recent downloads", self.web.get("/download").text)
        self.assertNotIn("Currently downloading", self.web.get("/download").text)
        songs = [self.single(f"Song {number}") for number in range(1, 10)]
        with store._connect() as db:  # finished at different times
            db.execute("UPDATE downloads SET finished_at = '2026-01-0' || id")

        def recent():
            return [row["title"].removeprefix("Song ") for row in library.recent()]

        self.assertEqual("".join(recent()), "98765432")
        with store._connect() as db:  # an old one that was retried just now
            db.execute("UPDATE downloads SET finished_at = '2026-02-01' WHERE id = ?", songs[:1])
        self.assertEqual("".join(recent()), "19876543")
        page = self.web.get("/download").text
        self.assertIn("Recent downloads", page)
        self.assertNotIn("Currently downloading", page)  # only when something is
        store.add("waiting1", "video", "1080")
        page = self.web.get("/download").text
        self.assertLess(page.index("Currently downloading"), page.index("youtu.be/waiting1"))
        self.assertLess(page.index("youtu.be/waiting1"), page.index("Recent downloads"))

    def test_an_incomplete_album_is_not_listed_twice(self):
        self.broken = {"Second"}
        album = self.add()
        self.work()
        self.assertEqual(library.recent(), [])
        store.dismiss_album(album)
        self.assertEqual(len(library.recent()), 1)
