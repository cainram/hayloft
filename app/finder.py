"""Finds an album on YouTube by its name, and compares what turns up.

YouTube is searched while MusicBrainz is asked what the album should hold. Each
candidate is then read, one at a time, and compared with that answer. Only the
newest search is kept, and only until Hayloft restarts.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import quote_plus

import yt_dlp

from . import albums, musicbrainz
from .links import LinkError

log = logging.getLogger("uvicorn.error")

# YouTube Music's own albums have the real recordings, so they go first.
ALBUMS = "https://music.youtube.com/search?q={}#albums"
PLAYLISTS = "https://www.youtube.com/results?search_query={}&sp=EgIQAw%253D%253D"

ASKED = 12  # results to ask each search for
OFFICIAL, FANS = 3, 4  # the most to read of each
SHOWN = 5
PAUSE = 0.5  # seconds between candidates, to go easy on YouTube


@dataclass
class Result:
    """One album or playlist that may be the one."""

    source: str
    title: str = ""
    maker: str = ""  # who made the playlist; empty for YouTube Music's albums
    picture: str = ""
    listing: albums.Listing | None = None
    dropped: bool = False  # can't be read, or is something else
    matches: list[musicbrainz.Match] | None = None  # None until compared

    @property
    def match(self) -> musicbrainz.Match | None:
        return self.matches[0] if self.matches else None

    @property
    def music_videos(self) -> int:
        return sum(track.music_video for track in self.listing.tracks)

    @property
    def unavailable(self) -> int:
        return sum(bool(track.problem) for track in self.listing.tracks)

    @property
    def flaws(self) -> list[str]:
        """What isn't right about it, in a few words each."""

        def some(count: int, one: str, more: str) -> list[str]:
            return [f"{count} {one if count == 1 else more}"] if count else []

        found = some(self.music_videos, "music video", "music videos")
        found += some(self.unavailable, "unavailable", "unavailable")
        if match := self.match:
            found += some(len(match.extra), "extra track", "extra tracks")
            found += some(len(match.other_lengths), "track may be", "tracks may be")
            if match.other_lengths:
                found[-1] += " another version" if len(match.other_lengths) == 1 else " other versions"
            if not match.in_order:
                found.append("different order")
        return found

    @property
    def distance(self) -> int:
        """How far it is from the real album. Smaller is better."""
        away = self.music_videos + self.unavailable
        if match := self.match:
            away += len(match.missing) + len(match.extra) + len(match.other_lengths)
            away += not match.in_order
        return away


@dataclass
class Search:
    artist: str
    album: str
    results: list[Result] = field(default_factory=list)
    searching: bool = True  # YouTube hasn't given its list yet
    reading: bool = True  # candidates are still being read
    asking: bool = True  # MusicBrainz hasn't answered yet
    editions: list[musicbrainz.Edition] = field(default_factory=list)
    unreachable: bool = False  # MusicBrainz is too busy
    problem: str = ""

    @property
    def busy(self) -> bool:
        return self.reading or self.asking

    @property
    def compared(self) -> bool:
        return any(result.match for result in self.results)

    @property
    def shown(self) -> list[Result]:
        """The best ones first, once all are compared.

        Until then they keep their places, so nothing moves under the mouse.
        """
        kept = [result for result in self.results if result.title and not result.dropped]
        if self.busy:
            return kept
        if self.compared:
            kept = [result for result in kept if result.match]
        return sorted(kept, key=lambda result: result.distance)[:SHOWN]


_search: Search | None = None
_comparing = threading.Lock()


def current() -> Search | None:
    return _search


def start(artist: str, album: str) -> Search:
    """Begins a search. One that was still running is given up."""
    global _search
    _search = search = Search(artist.strip(), album.strip())
    log.info("Finding %s - %s", search.artist, search.album)
    for work in (_look_on_youtube, _ask_musicbrainz):
        threading.Thread(target=work, args=(search,), daemon=True).start()
    return search


def open_result(source: str, choice: str) -> albums.Preview:
    """Makes the usual preview, and hands it what MusicBrainz already said."""
    found = albums.read(source, "audio", choice)
    found.back = "/find"
    if _search:
        found.editions = _search.editions
    return found


# --- Behind the page -------------------------------------------------------


def _look_on_youtube(search: Search) -> None:
    try:
        search.results = _candidates(search)
        search.searching = False
        for result in search.results:
            if search is not _search:
                return
            _read(search, result)
            time.sleep(PAUSE)
    except Exception:  # whatever happens, the page must not wait forever
        log.exception("Finding an album failed")
        search.problem = "Something went wrong with this search. Try it again."
    finally:
        search.searching = search.reading = False
        _report(search)


def _ask_musicbrainz(search: Search) -> None:
    try:
        def wanted() -> bool:
            # There may turn out to be nothing to compare.
            return search is _search and (search.reading or bool(search.shown))

        search.editions = musicbrainz.editions(
            search.album, search.artist, wanted
        ) or _by_its_songs(search, wanted)
        for result in search.results:
            _compare(search, result)
    except musicbrainz.Unreachable:
        search.unreachable = bool(search.shown)
    except Exception:
        log.exception("Asking MusicBrainz failed")
        search.unreachable = True
    finally:
        search.asking = False
        _report(search)


def _by_its_songs(search: Search, wanted: Callable[[], bool]) -> list[musicbrainz.Edition]:
    """Looks the album up by the songs of the first candidate instead.

    YouTube sees through a spelling mistake in a name, and MusicBrainz doesn't.
    """
    while search.reading and wanted():
        time.sleep(0.1)
    for result in search.results:
        if result.listing and not result.dropped:
            tracks = result.listing.tracks
            artist = albums.main_artist(tracks)
            matches = musicbrainz.find(result.listing.title, artist, tracks, wanted)
            return [match.edition for match in matches]
    return []


def _candidates(search: Search) -> list[Result]:
    """What YouTube offers, without what is clearly something else."""
    words = f"{search.artist} {search.album}"
    found, failed = [], 0
    for address, most in (
        (ALBUMS.format(quote_plus(words)), OFFICIAL),
        (PLAYLISTS.format(quote_plus(f"{words} full album")), FANS),
    ):
        try:
            entries = _ask_search(address)
        except yt_dlp.utils.YoutubeDLError as error:
            log.warning("YouTube search failed: %s", error)
            failed += 1
            continue
        good = []
        for entry in entries:
            result = Result(source=entry.get("id") or "", title=entry.get("title") or "")
            if pictures := entry.get("thumbnails"):
                result.picture = pictures[0]["url"]
            if not result.source.startswith(("MPREb_", "OLAK5uy_")):
                result.maker = entry.get("channel") or entry.get("uploader") or "someone"
                if not musicbrainz.names_album(result.title, search.album):
                    continue
            if result.source and result.source not in [other.source for other in found + good]:
                good.append(result)
        found += good[:most]
    if failed == 2:
        search.problem = "YouTube couldn't be searched. Try again in a few minutes."
    return found


def _ask_search(address: str) -> list[dict]:
    """One page of search results. Your cookies aren't used for this."""
    settings = {"quiet": True, "no_warnings": True, "logger": log}
    settings |= {"extract_flat": True, "playlistend": ASKED}
    with yt_dlp.YoutubeDL(settings) as ydl:
        info = ydl.extract_info(address, download=False)
        return [entry for entry in info.get("entries") or [] if entry]


def _read(search: Search, result: Result) -> None:
    try:
        listing = albums.listing(result.source, "audio")
    except LinkError:
        result.dropped = True
        return
    if not result.maker:
        # Only now is it known which album this is.
        result.title = listing.title
        result.picture = _small_picture(listing.info) or result.picture
        twice = any(
            other is not result and other.source == listing.source for other in search.results
        )
        result.source = listing.source
        if twice or not musicbrainz.names_album(result.title, search.album):
            result.dropped = True
    result.listing = listing
    _compare(search, result)


def _small_picture(info: dict) -> str:
    pictures = sorted(info.get("thumbnails") or [], key=lambda one: one.get("width") or 0)
    return pictures[0]["url"] if pictures else ""


def _compare(search: Search, result: Result) -> None:
    """Runs once both the tracks and MusicBrainz's answer are there."""
    with _comparing:
        if result.listing and search.editions and result.matches is None:
            result.matches = musicbrainz.best(
                musicbrainz.compare(result.listing.tracks, search.editions)
            )


def _report(search: Search) -> None:
    if search.busy or search is not _search:
        return
    log.info(
        "Found %s for %s - %s: %s. MusicBrainz %s",
        *(len(search.shown), search.artist, search.album),
        "; ".join(
            f"{result.source} "
            + (f"{len(result.match.pairs)} of {len(result.match.edition.songs)}" if result.match else "not compared")
            for result in search.shown
        )
        or "nothing",
        "was too busy" if search.unreachable else f"gave {len(search.editions)} editions",
    )
