"""Checks updating yt-dlp, without fetching it. Run in Docker."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import downloader, main, store, updates

HX = {"HX-Request": "true"}


class Updates(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.path = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), self.path))
        for target, name, value in [
            (store, "DATABASE", self.folder / "test.db"),
            (updates, "VERSIONS", self.folder / "yt-dlp"),
            (updates, "_state", updates._State()),
            (updates, "_newest", lambda: "9999.1.1"),
            (updates, "_run", self.run_command),
            (updates, "current", lambda: "2020.01.01"),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.commands, self.broken = [], False
        store.prepare()

    def run_command(self, *command, trial=""):
        self.commands.append(command)
        if trial and self.broken:
            raise subprocess.CalledProcessError(1, "python", stderr="ImportError")

    def kept(self):
        return sorted(path.name for path in updates.VERSIONS.glob("*"))

    def test_a_new_version_is_tried_and_kept(self):
        updates.update()
        self.assertEqual(self.kept(), ["9999.1.1"])
        self.assertTrue(updates.status()["ready"])
        self.assertFalse(updates.due())  # nobody asked, so wait for a quiet time
        updates.update_now()
        self.assertTrue(updates.due())

    def test_a_broken_version_is_thrown_away(self):
        self.broken = True
        updates.update()
        self.assertEqual(self.kept(), [])
        self.assertFalse(updates.status()["ready"])
        self.assertIn("kept this one", updates.status()["problem"])

    def test_nothing_happens_when_already_newest(self):
        with mock.patch.object(updates, "_newest", lambda: "2020.1.1"):
            updates.update()
        self.assertEqual(self.commands, [])
        self.assertIn("This is the newest", TestClient(main.app).get("/settings").text)

    def test_no_internet(self):
        with mock.patch.object(updates, "_newest", mock.Mock(side_effect=OSError)):
            updates.update()
        self.assertIn("couldn&#39;t be fetched", TestClient(main.app).get("/settings").text)

    def test_the_newest_is_chosen_at_the_start(self):
        for name in ("2000.1.1", "9999.1.1", "9998.12.31", ".trial"):
            (updates.VERSIONS / name).mkdir(parents=True)
        updates.use_newest()
        self.assertEqual(sys.path[0], str(updates.VERSIONS / "9999.1.1"))
        self.assertEqual(self.kept(), ["9999.1.1"])

    def test_an_older_one_never_replaces_the_built_in(self):
        (updates.VERSIONS / "2000.1.1").mkdir(parents=True)
        updates.use_newest()
        self.assertEqual(sys.path, self.path)
        self.assertEqual(self.kept(), [])

    def test_an_open_settings_page_is_not_someone_using_hayloft(self):
        client = TestClient(main.app)
        for page, counts in [("/settings/cookies", False), ("/settings/yt-dlp", False), ("/settings", True)]:
            with mock.patch.object(updates.Activity, "last", 0):
                client.get(page)
                self.assertEqual(updates.Activity.last != 0, counts, page)

    def test_the_restart_comes_between_downloads(self):
        store.add("x", "audio", "m4a")
        updates._state.ready = updates._state.asked = True
        with mock.patch.object(updates, "restart") as restart:
            downloader._work()
        restart.assert_called_once()
        self.assertFalse(store.idle())  # still waiting, for after the restart

    def test_only_quiet_when_nobody_is_around(self):
        TestClient(main.app).get("/library")
        self.assertFalse(updates.Activity.quiet())
        with mock.patch.object(updates.Activity, "last", -10_000):
            self.assertTrue(updates.Activity.quiet())
            with mock.patch.object(updates.Activity, "open", 1):
                self.assertFalse(updates.Activity.quiet())


