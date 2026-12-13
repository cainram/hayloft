"""Checks the queue without touching YouTube. Needs yt-dlp: run it in Docker."""

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app import downloader, store
from app.progress import Progress


class Queue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.hold = threading.Event()
        cls.started = []

        def pretend(job, folder):
            cls.started.append(job.id)
            while not cls.hold.is_set():
                job.check()
                time.sleep(0.01)
            if job.row["video_id"] == "bad":
                raise downloader.Skipped("No good.")
            made = cls.folder / f"{job.id}.m4a"
            made.write_text("sound")
            return made

        for target, name, value in [
            (store, "DATABASE", cls.folder / "test.db"),
            (downloader, "DOWNLOADS", cls.folder),
            (downloader, "UNFINISHED", cls.folder / ".unfinished"),
            (downloader, "_download", pretend),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            cls.addClassCleanup(patch.stop)
        store.prepare()
        downloader.prepare()

    def setUp(self):
        self.hold.clear()
        self.started.clear()

    def add(self, video="good"):
        download = store.add(video, "audio", "m4a")
        downloader.wake()
        return download

    def wait_for(self, download, status):
        for _ in range(300):
            if store.get(download)["status"] == status:
                return
            time.sleep(0.01)
        self.fail(f"{download} is {store.get(download)['status']}, not {status}")

    def test_one_at_a_time_in_order(self):
        first, second = self.add(), self.add()
        self.wait_for(first, "working")
        time.sleep(0.1)
        self.assertEqual(store.get(second)["status"], "waiting")
        self.hold.set()
        self.wait_for(second, "done")
        self.assertEqual(self.started, [first, second])

    def test_stop_then_retry(self):
        working, waiting = self.add(), self.add()
        self.wait_for(working, "working")
        downloader.stop(waiting)
        downloader.stop(working)
        # Straight away, while the worker may still be letting go of it.
        store.retry(working)
        downloader.wake()
        self.hold.set()
        self.wait_for(working, "done")
        self.assertEqual(store.get(waiting)["status"], "stopped")
        self.assertNotIn(waiting, self.started)

    def test_a_failure_does_not_block_the_next(self):
        self.hold.set()
        bad, good = self.add("bad"), self.add()
        self.wait_for(good, "done")
        self.assertEqual(store.get(bad)["error"], "No good.")

    def test_finished_downloads_cannot_be_stopped_or_retried(self):
        self.hold.set()
        done = self.add()
        self.wait_for(done, "done")
        downloader.stop(done)
        store.retry(done)
        self.assertEqual(store.get(done)["status"], "done")

    def test_restart_puts_unfinished_back_in_the_queue(self):
        download = self.add()
        self.wait_for(download, "working")
        store.prepare()
        self.assertEqual(store.get(download)["status"], "waiting")
        self.hold.set()
        downloader.stop(download)


class OnePercentage(unittest.TestCase):
    def test_picture_and_sound_share_one_bar(self):
        progress = Progress()
        progress.expect(
            [{"format_id": "v", "filesize": 900}, {"format_id": "a", "filesize": 100}]
        )
        seen = []
        for part, received, total in [("v", 450, 900), ("v", 900, 900), ("a", 50, 100)]:
            progress.update(
                {
                    "status": "downloading",
                    "info_dict": {"format_id": part},
                    "downloaded_bytes": received,
                    "total_bytes": total,
                }
            )
            seen.append(progress.percent)
        self.assertEqual(seen, [45, 90, 95])
