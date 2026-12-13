"""Checks searching and deleting. Needs the app's tools: run it in Docker."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import albums, library, store, trash


class Library(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        for target, name, value in [
            (store, "DATABASE", self.folder / "test.db"),
            (trash, "DOWNLOADS", self.folder),
            (albums, "DOWNLOADS", self.folder),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        store.prepare()

    def add(self, title, finish=True):
        download = store.add("x", "audio", "m4a")
        store.take_next()
        store.set_title(download, title)
        if finish:
            (self.folder / f"{download}.m4a").write_text("sound")
            store.set_done(download, f"{download}.m4a", 5)
        return download

    def titles(self, words):
        return [row["title"] for row in library.search(words)]

    def test_search(self):
        self.add("Beyoncé – Halo")
        self.add("100% Pure Love")
        self.add("Halo theme", finish=False)
        self.assertEqual(self.titles("halo BEYONCE"), ["Beyoncé – Halo"])
        self.assertEqual(self.titles("100%"), ["100% Pure Love"])
        self.assertEqual(len(self.titles("  ")), 2)
        self.assertEqual(self.titles("nothing"), [])

    def test_delete_erases_only_that_file(self):
        gone, kept = self.add("One"), self.add("Two")
        trash.add_download(gone)
        self.assertFalse((self.folder / f"{gone}.m4a").exists())
        self.assertTrue((self.folder / f"{kept}.m4a").exists())
        self.assertEqual(self.titles(""), ["Two"])

    def test_delete_works_when_the_file_is_already_gone(self):
        download = self.add("One")
        (self.folder / f"{download}.m4a").unlink()
        trash.add_download(download)
        self.assertIsNone(store.get(download))

    def test_unfinished_downloads_are_safe_from_delete(self):
        working = self.add("One", finish=False)
        trash.add_download(working)
        store.remove(working)
        self.assertIsNotNone(store.get(working))
