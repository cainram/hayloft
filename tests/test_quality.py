"""Checks the quality shown in the list. Needs yt-dlp, so run it in Docker."""

import unittest

from app.downloader import quality_name


class Quality(unittest.TestCase):
    def test_names_the_picture_size(self):
        for width, height, name in [
            (1280, 720, "720p"),
            (3840, 2160, "2160p"),
            (320, 240, "240p"),
            (1080, 1920, "1080p"),  # upright
            (1920, 800, "1080p"),  # wide film
            (None, None, None),
        ]:
            with self.subTest(f"{width}x{height}"):
                self.assertEqual(quality_name(width, height), name)
