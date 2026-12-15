"""Checks choosing Hayloft's time zone. Run in Docker."""

import os
import time
from datetime import datetime, timezone

from app import following, time_zone

from .test_albums import HX, Pretend


class TimeZone(Pretend):
    def tearDown(self):
        os.environ.pop("TZ", None)  # back to the computer's own, for the other tests
        time.tzset()

    def test_central_time_until_chosen(self):
        time_zone.apply()
        self.assertEqual(time_zone.zone(), "America/Chicago")
        page = self.web.get("/settings").text
        self.assertIn('<option value="America/Chicago" selected>America/Chicago</option>', page)
        self.assertIn('<option value="Asia/Ho_Chi_Minh">Asia/Ho Chi Minh</option>', page)
        self.assertIn("there now", page)

    def test_choosing_one_changes_every_clock(self):
        answer = self.web.post("/settings/time-zone", data={"zone": "Asia/Tokyo"}, headers=HX).text
        self.assertIn('value="Asia/Tokyo" selected', answer)
        self.assertEqual(time.strftime("%z"), "+0900")
        utc = datetime.now(timezone.utc).hour
        self.assertEqual(datetime.now().hour, (utc + 9) % 24)
        self.assertEqual(following._tonight().hour in range(1, 5), True)

    def test_nonsense_is_ignored(self):
        time_zone.choose("Europe/Paris")
        self.web.post("/settings/time-zone", data={"zone": "Mars/Olympus"}, headers=HX)
        self.assertEqual(time_zone.zone(), "Europe/Paris")
