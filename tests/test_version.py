"""Checks Hayloft's own version. Run in Docker."""

import re

from app.config import VERSION

from .test_albums import Pretend


class Version(Pretend):
    def test_year_month_fix(self):
        self.assertRegex(VERSION, re.compile(r"^\d\d\.(0[1-9]|1[0-2])\.\d+$"))

    def test_settings_shows_it(self):
        self.assertIn(f"Hayloft {VERSION}<", self.web.get("/settings").text)
