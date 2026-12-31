"""Checks the comparison with MusicBrainz, without asking it. Run in Docker."""

import io
import unittest
import urllib.error
from unittest import mock

from app import albums, downloader, musicbrainz, store
from tests import test_albums

HX = test_albums.HX


def track(number, title, duration=200, problem=None):
    return albums.Track(number, f"id{number}", title, "Band", duration, problem)


def tracks(*titles):
    return [track(number, title) for number, title in enumerate(titles, 1)]


def release(*titles, name="Songs", group="g", **details):
    """A release the way MusicBrainz sends it."""
    songs = [
        {"title": title, "length": 200_400, "recording": {},
         "artist-credit": [{"name": "A", "joinphrase": " & "}, {"name": "B"}]}
        for title in titles
    ]
    return {
        "id": f"{name}-{len(titles)}", "title": name, "status": "Official",
        "date": "2011-01-01", "track-count": len(titles),
        "artist-credit": [{"name": "Band"}],
        "release-group": {"id": group, "first-release-date": "1991-09-24"},
        "media": [{"format": "CD", "tracks": songs}],
    } | details


def matches(playlist, *releases):
    editions = [musicbrainz._edition(item) for item in releases]
    return musicbrainz.best(musicbrainz.compare(playlist, editions))


class Comparing(unittest.TestCase):
    def test_small_differences_in_writing_are_ignored(self):
        playlist = tracks(
            "Joga", "They're Here (Remastered 2011)", "Band - Go (Official Video)", "End, Pt. 2"
        )
        [match] = matches(playlist, release("Jóga", "They’re Here", "Go", "End, Part 2"))
        self.assertTrue(match.perfect)
        self.assertEqual(match.edition.year, "1991")

    def test_names_the_differences(self):
        [match] = matches(
            tracks("One", "Three", "Two", "Four", "Live Jam"),
            release("One", "Two", "Three", "Four", "Five"),
        )
        self.assertFalse(match.perfect)
        self.assertFalse(match.in_order)
        self.assertEqual([(place, song.title) for place, song in match.missing], [(5, "Five")])
        self.assertEqual([item.title for item in match.extra], ["Live Jam"])

    def test_notices_another_version(self):
        playlist = tracks("One", "Two", "Three")
        playlist[1].duration = 260
        [match] = matches(playlist, release("One", "Two", "Three"))
        self.assertEqual(match.other_lengths[0][0].title, "Two")

    def test_numbered_parts_are_not_mixed_up(self):
        playlist = tracks("Vol 2", "Vol 1", "End")
        [match] = matches(playlist, release("Vol 1", "Vol 2", "End"))
        self.assertEqual(match.pairs, {0: 1, 1: 0, 2: 2})

    def test_picks_the_edition_with_the_same_tracks(self):
        short = release("One", "Two", "Three")
        deluxe = release("One", "Two", "Three", "Bonus")
        for titles in (("One", "Two", "Three"), ("One", "Two", "Three", "Bonus")):
            [match] = matches(tracks(*titles), short, deluxe)
            self.assertEqual(len(match.edition.songs), len(titles))

    def test_offers_a_choice_only_when_editions_really_differ(self):
        playlist = tracks("One", "Two", "Three")
        japan = release("One", "Two", "Three", "Tokyo", name="Japan")
        britain = release("One", "Two", "Three", "London", name="Britain")
        self.assertEqual(len(matches(playlist, japan, britain, britain)), 2)

    def test_another_album_is_no_match(self):
        playlist = tracks("One", "Two", "Three")
        for other in (release("Uno", "Dos", "Tres"), release(*"One Two Three 4 5 6 7".split())):
            for song in other["media"][0]["tracks"]:
                song["length"] = 90_000
            self.assertEqual(matches(playlist, other), [])

    def test_a_deleted_video_is_recognised_by_its_place(self):
        playlist = tracks("One", "[Deleted video]", "Three")
        playlist[1].problem, playlist[1].duration = "Gone.", None
        [match] = matches(playlist, release("One", "Two", "Three"))
        self.assertTrue(match.perfect)

    def test_another_alphabet_goes_by_place_and_length(self):
        playlist = tracks("One", "Two", "Three")
        [match] = matches(playlist, release("One", "二", "Three"))
        self.assertTrue(match.perfect)
        [match] = matches(tracks("One", "Two", "Three", "Four"), release("One", "Two", "Three", "Else"))
        self.assertEqual(len(match.pairs), 3)

    def test_searches_again_with_less(self):
        self.assertEqual(
            list(musicbrainz._queries("RAINFALL album", "Harper's Kite", 13)),
            [
                'release:"RAINFALL album" AND artist:"Harper\'s Kite"',
                'release:"RAINFALL album" AND tracks:13',
                'release:(rainfall album) AND artist:"Harper\'s Kite"',
                'artist:"Harper\'s Kite" AND tracks:13',
            ],
        )

    def test_a_hidden_song_at_the_end(self):
        [match] = matches(tracks("One", "Two", "End"), release("One", "Two", "End / [A Hidden Song]"))
        self.assertTrue(match.perfect)

    def test_bonus_dvds_are_ignored(self):
        item = release("One", "Two")
        item["media"].append({"format": "DVD-Video", "tracks": item["media"][0]["tracks"]})
        self.assertEqual(len(musicbrainz._edition(item).songs), 2)


def edition(count, date, title="Songs", note="", first="1994-07-05", group="g"):
    """An edition of the invented album Songs, with that many tracks."""
    return musicbrainz._edition(release(
        *(f"Song {number}" for number in range(1, count + 1)), name=title, date=date,
        disambiguation=note, **{"release-group": {"id": group, "title": "Songs", "first-release-date": first}},
    ))


class Editions(unittest.TestCase):
    def kind(self, chosen, *others, title=""):
        found = musicbrainz.kind(chosen, [chosen, *others], title)
        return found and (found.name, found.original)

    def test_an_edition_keeps_its_own_date(self):
        found = edition(12, "2019-05-31")
        self.assertEqual((found.date, found.year, found.album), ("2019-05-31", "1994", "Songs"))

    def test_any_edition_of_the_first_year_is_standard(self):
        # The first day had editions with a hidden track split off, and a bonus track.
        first = [edition(16, "1994-07-05"), edition(17, "1994-07-05"), edition(18, "1994")]
        for one in first:
            self.assertEqual(self.kind(one, *first), ("standard", 16))

    def test_a_date_with_only_the_year_is_still_that_year(self):
        cassette, cd = edition(11, "1994"), edition(12, "1994-07-05")
        self.assertEqual(self.kind(cd, cassette), ("standard", 11))

    def test_later_editions_with_more_or_fewer_tracks(self):
        original = edition(19, "1994-07-05")
        longer, shorter = edition(21, "2000"), edition(17, "2014-08-19", note="remastered")
        self.assertEqual(self.kind(longer, original), ("longer", 19))
        self.assertEqual(self.kind(shorter, original), ("shorter", 19))
        self.assertEqual(musicbrainz.kind(longer, [original, longer]).words, "Longer edition, 2 more than the original")
        self.assertEqual(musicbrainz.kind(shorter, [original, shorter]).words, "Shorter edition, 2 fewer than the original")

    def test_a_later_edition_with_as_many_tracks_is_standard(self):
        self.assertEqual(self.kind(edition(10, ""), edition(10, "1994-07-05")), ("standard", 10))
        # As many as any edition of the first year: here a cassette had one track less.
        first = [edition(11, "1994"), edition(12, "1994-07-05")]
        self.assertEqual(self.kind(edition(12, "2008-10-28"), *first), ("standard", 11))
        self.assertEqual(self.kind(edition(13, "2008-10-28"), *first), ("longer", 12))
        self.assertEqual(self.kind(edition(10, "2008-10-28"), *first), ("shorter", 11))

    def test_a_deluxe_edition(self):
        original = edition(10, "1994-07-05")
        deluxe = edition(24, "2019", title="Songs (25th Anniversary Deluxe Edition)")
        self.assertEqual(self.kind(deluxe, original), ("deluxe", 10))
        self.assertEqual(musicbrainz.kind(deluxe, [original, deluxe]).words, "Deluxe edition, 14 more than the original")
        # A deluxe edition the same day isn't the original either.
        same_day = edition(14, "1994-07-05", note="deluxe")
        self.assertEqual(self.kind(same_day, original), ("deluxe", 10))
        # YouTube's title can say so too.
        self.assertEqual(self.kind(edition(14, "2019"), original, title="Songs (Deluxe)"), ("deluxe", 10))
        self.assertEqual(self.kind(edition(14, "2019"), original, title="Songs"), ("longer", 10))

    def test_an_album_called_deluxe(self):
        def called(count, date, title):
            found = edition(count, date, title=title)
            found.album = "Deluxe"
            return found
        original = called(12, "1994-07-05", "Deluxe")
        self.assertEqual(self.kind(original, called(11, "1994", "Deluxe")), ("standard", 11))
        self.assertEqual(self.kind(called(16, "2019", "Deluxe (Deluxe Edition)"), original), ("deluxe", 12))

    def test_without_the_first_year_the_earliest_known_counts(self):
        self.assertEqual(self.kind(edition(12, "1997"), edition(13, "2005")), ("standard", 12))

    def test_unofficial_and_other_albums_dont_count(self):
        bootleg = edition(9, "1994-07-05")
        bootleg.official = False
        elsewhere = edition(8, "1994-07-05", group="other")
        self.assertEqual(self.kind(edition(10, "1994-07-05"), bootleg, elsewhere), ("standard", 10))

    def test_without_any_dates_nobody_can_tell(self):
        self.assertIsNone(self.kind(edition(10, ""), edition(12, "")))


class Asking(unittest.TestCase):
    def setUp(self):
        self.now, self.asked, self.answers = 100.0, [], []
        for target, name, value in [
            (musicbrainz.time, "monotonic", lambda: self.now),
            (musicbrainz.time, "sleep", self.sleep),
            (musicbrainz, "_open", self.open),
            (musicbrainz, "_last", 0.0),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def sleep(self, seconds):
        self.now += seconds

    def open(self, address):
        self.asked.append(self.now)
        answer = self.answers.pop(0) if self.answers else b"{}"
        if isinstance(answer, int):
            raise urllib.error.HTTPError(address, answer, "", {}, io.BytesIO())
        return answer

    def test_never_more_than_one_request_per_second(self):
        self.answers = [503, 503, b"{}"]
        for _ in range(4):
            musicbrainz._ask(lambda: True, query="x")
        gaps = [later - sooner for sooner, later in zip(self.asked, self.asked[1:])]
        self.assertEqual(len(self.asked), 6)
        self.assertTrue(all(gap >= 1 for gap in gaps), gaps)

    def test_gives_up_when_it_stays_busy(self):
        self.answers = [503] * 50
        with self.assertRaises(musicbrainz.Unreachable):
            musicbrainz._ask(lambda: True, query="x")
        self.assertEqual(len(self.asked), musicbrainz.TRIES)

    def test_a_check_ends_in_time_or_when_no_longer_wanted(self):
        self.answers = [503] * 50
        with mock.patch.object(musicbrainz, "TRIES", 50):
            with self.assertRaises(musicbrainz.Unreachable):
                musicbrainz.find("Songs", "Band", tracks("One"))
            self.assertLess(self.now, 100 + musicbrainz.PATIENCE + 30)
            self.asked.clear()
            with self.assertRaises(musicbrainz.Unreachable):
                musicbrainz.find("Songs", "Band", tracks("One"), wanted=lambda: False)
        self.assertEqual(self.asked, [])

    def test_an_artist_and_their_albums(self):
        self.answers = [
            b'{"artists": [{"id": "a1", "name": "Band", "score": 100, "disambiguation": "from here"},'
            b' {"id": "a2", "name": "Bond", "score": 40}]}',
            b'{"release-groups": [{"id": "g2", "title": "B", "first-release-date": "1995-01"},'
            b' {"id": "g3", "title": "C"}, {"id": "g1", "title": "A", "first-release-date": "1991"}]}',
        ]
        [band] = musicbrainz.artists("Band")
        self.assertEqual((band.id, band.about), ("a1", "from here"))
        self.assertEqual([(album.title, album.year) for album in musicbrainz.studio_albums(band)],
                         [("A", "1991"), ("B", "1995"), ("C", "")])
        self.assertEqual(len(self.asked), 2)

    def test_searches_safely_for_awkward_names(self):
        [first, *_] = musicbrainz._queries('Say "Hi" (Deluxe) [Full Album]', "AC/DC", 9)
        self.assertEqual(first, r'release:"Say \"Hi\"" AND artist:"AC/DC"')


class OnThePage(test_albums.Pretend):
    """The album's whole way again, now with MusicBrainz's details."""

    def setUp(self):
        super().setUp()
        self.release = release("Second", "First!", "Third?", "Fourth")
        for song in self.release["media"][0]["tracks"]:
            song["length"] = 61_000
        for name, value in [("_ask", self.ask), ("cover", lambda edition: None)]:
            patch = mock.patch.object(musicbrainz, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, go_on, **question):
        if self.release is None:
            raise musicbrainz.Unreachable
        return {"releases": [self.release], "release-count": 1}

    def open_preview(self):
        self.found = albums.read("OLAK5uy_x", "audio", "m4a")
        self.page = f"/preview/{self.found.token}"
        self.names = {"title": "Songs", "artist": "Band", "year": "1999"}

    def post(self, address, **data):
        return self.web.post(self.page + address, data=self.names | data, headers=HX).text

    def test_the_differences_are_shown(self):
        self.open_preview()
        text = self.post("/check")
        self.assertIn("3 of 4 tracks", text)
        self.assertIn("The order is different.", text)
        self.assertIn('id="download"', text)  # the whole page, not just the check
        self.assertIn("Not in this playlist: 4. Fourth", text)

    def test_musicbrainz_details_and_back(self):
        self.open_preview()
        self.assertIn('value="1991"', self.post("/check"))
        self.assertEqual([item.title for item in self.found.tracks],
                         ["Second", "First!", "Third?", "Fourth"])
        self.assertEqual(self.found.tracks[0].artist, "A & B")
        self.assertEqual(albums.cover_of(self.found), b"picture")
        self.assertIn('value="1999"', self.post("/details", details=-1))
        self.assertEqual([item.title for item in self.found.tracks], ["First", "Second", "Third?"])
        self.post("/check")  # a late check doesn't undo that choice
        self.assertIsNone(self.found.chosen)
        self.assertIn('value="1991"', self.post("/details", details=0))

    def test_skip(self):
        self.open_preview()

        def skipped_meanwhile(go_on, **question):
            self.assertIn("Check again", self.post("/skip"))
            return self.ask(go_on, **question)

        with mock.patch.object(musicbrainz, "_ask", skipped_meanwhile):
            self.post("/check")
        self.assertIsNone(self.found.chosen)
        self.assertEqual([item.title for item in self.found.tracks], ["First", "Second", "Third?"])
        self.assertIn('value="1991"', self.post("/check"))

    def test_a_song_youtube_lacks_leaves_the_album_incomplete(self):
        self.open_preview()
        self.post("/check")
        with mock.patch.object(downloader, "wake"):
            self.post("", year="1991")
        self.work()
        [album] = albums.every()
        self.assertEqual(album.count, "3 of 4 tracks")
        self.assertIn("01 - Second.m4a", self.files()[0])
        self.assertEqual(self.tagged[0]["artist"], "A & B")
        page = self.web.get("/downloads").text
        self.assertIn("4. Fourth: This isn&#39;t in YouTube&#39;s playlist.", page)
        self.assertNotIn("Retry missing", page)
        store.retry_album(album.id)
        self.assertIsNone(store.take_next())

    def test_says_when_it_could_not_check(self):
        self.release = None
        self.open_preview()
        self.assertIn("Check again", self.post("/check"))

    def test_says_when_nothing_is_found(self):
        self.release = release("Other", "Things", "Here")
        self.open_preview()
        text = self.post("/check")
        self.assertIn("Not found on MusicBrainz", text)
        self.assertNotIn("Closest", text)
        self.assertNotIn("Check again", text)



class ByName(unittest.TestCase):
    def ask(self, go_on, **question):
        self.asked.append(question)
        if "query" in question:
            return {"releases": self.found}
        pages = self.pages[question["release-group"]]
        if question["offset"] and self.breaks:
            raise musicbrainz.Unreachable
        return {"release-count": 5, "releases": pages[question["offset"]:][:2]}

    def setUp(self):
        self.asked, self.breaks = [], False
        single = release("Songs", group="single")
        single["release-group"]["primary-type"] = "Single"
        album = release("One", "Two", group="album")
        album["release-group"]["primary-type"] = "Album"
        self.found = [single, release("X", name="Nothing Like It", group="no"), album]
        self.pages = {"album": [album] * 5, "single": [single]}
        patch = mock.patch.object(musicbrainz, "_ask", self.ask)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_album_goes_before_a_single_of_the_same_name(self):
        found = musicbrainz.editions("Songs", "Band")
        self.assertEqual([len(edition.songs) for edition in found], [2] * 5)
        self.assertEqual([question.get("release-group") for question in self.asked],
                         [None, "album", "album", "album"])

    def test_several_albums_with_the_same_name(self):
        twin = release("Red", "Blue", "Green", group="twin")
        twin["release-group"]["primary-type"] = "Album"
        self.found.append(twin)
        self.pages["twin"] = [twin]
        found = musicbrainz.editions("Songs", "Band")
        self.assertEqual([len(edition.songs) for edition in found], [2, 2, 3])

    def test_part_of_an_answer_will_do(self):
        self.breaks = True
        self.assertEqual(len(musicbrainz.editions("Songs", "Band")), 2)

    def test_nothing_like_it(self):
        self.assertEqual(musicbrainz.editions("Zebra", "Band"), [])
        self.assertEqual(len(self.asked), 2)

    def test_a_known_album_needs_no_search(self):
        self.assertEqual(len(musicbrainz.editions("Songs", "Band", album="single")), 1)
        self.assertEqual([question.get("release-group") for question in self.asked][0], "single")

    def test_names_an_album(self):
        for title, album, answer in [
            ("The Band - Sóngs of the Sea (Full Album)", "Songs of the Sea", True),
            ("songs of the see", "Songs of the Sea", True),
            ("Live in Town", "Songs of the Sea", False),
            ("Volume 2", "Volume 1", False),
            ("", "Songs", False),
        ]:
            self.assertEqual(musicbrainz.names_album(title, album), answer, title)
