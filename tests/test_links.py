"""Checks that pasted links are understood. Run with: python3 -m unittest"""

import unittest

from app.links import LinkError, read

ID = "jNQXAC9IVRw"

GOOD = [
    f"https://www.youtube.com/watch?v={ID}",
    f"  https://youtube.com/watch?v={ID}&list=PL123&index=4  ",
    f"https://music.youtube.com/watch?v={ID}&si=abc",
    f"m.youtube.com/watch?v={ID}",
    f"https://youtu.be/{ID}?t=10",
    f"https://www.youtube.com/shorts/{ID}",
    f"https://www.youtube.com/live/{ID}",
]

PLAYLISTS = {
    "https://www.youtube.com/playlist?list=PL123": "PL123",
    "https://music.youtube.com/playlist?list=OLAK5uy_abc&si=x": "OLAK5uy_abc",
    "https://music.youtube.com/browse/MPREb_abc": "MPREb_abc",
    "https://music.youtube.com/browse/VLPL123": "PL123",
}

BAD = [
    ("", "Paste"),
    ("hello there", "doesn't look like"),
    ("http://[bad", "doesn't look like"),
    (f"https://example.com/watch?v={ID}", "doesn't look like"),
    ("https://www.youtube.com/playlist?list=RDabc", "mix"),
    ("https://www.youtube.com/playlist?list=../x", "doesn't point to"),
    ("https://www.youtube.com/@somebody", "doesn't point to"),
    ("https://youtu.be/short", "doesn't point to"),
]


class Links(unittest.TestCase):
    def test_finds_the_video(self):
        for link in GOOD:
            with self.subTest(link):
                self.assertEqual(read(link), ("video", ID))

    def test_finds_the_playlist(self):
        for link, found in PLAYLISTS.items():
            with self.subTest(link):
                self.assertEqual(read(link), ("playlist", found))

    def test_explains_unusable_links(self):
        for link, reason in BAD:
            with self.subTest(link), self.assertRaisesRegex(LinkError, reason):
                read(link)
