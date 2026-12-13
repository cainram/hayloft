"""Checks the log. Needs the app's tools: run it in Docker."""

import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import logs

ACCESS = '%s - "%s %s HTTP/%s" %d'


class Logs(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()) / "logs"
        patch = mock.patch.object(logs, "FOLDER", self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        self.loggers = [logging.getLogger(f"uvicorn.{name}") for name in ("error", "access")]
        for logger in self.loggers:
            self.addCleanup(logger.setLevel, logger.level)
            self.addCleanup(setattr, logger, "handlers", list(logger.handlers))
            logger.setLevel(logging.INFO)

    def written(self):
        return (self.folder / "hayloft.log").read_text()

    def test_what_is_kept(self):
        logs.start()
        error, access = self.loggers
        error.info("Something happened")
        access.info(ACCESS, "192.0.2.7:5", "GET", "/library", "1.1", 200)
        access.info(ACCESS, "192.0.2.7:5", "GET", "/lost", "1.1", 404)
        access.info(ACCESS, "192.0.2.7:5", "DELETE", "/library/1?q=private", "1.1", 200)
        lines = self.written().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertRegex(lines[0], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\dZ INFO +Something happened$")
        self.assertIn("GET /lost gave 404", lines[1])
        self.assertIn("DELETE /library/1 gave 200", lines[2])
        self.assertNotIn("192.0.2.7", self.written())

    def test_old_logs_are_dropped(self):
        with mock.patch.multiple(logs, SIZE=200, OLDER=2):
            logs.start()
            for number in range(50):
                self.loggers[0].info("Line %s", number)
        self.assertEqual(len(list(self.folder.iterdir())), 3)
        self.assertIn("Line 49", self.written())

    def test_hayloft_runs_without_a_log(self):
        self.folder.write_text("in the way")
        logs.start()
