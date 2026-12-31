"""Finds an album on YouTube by its name, and compares what turns up.

With only an artist, it lists their studio albums instead, so that one can be
picked. That asks MusicBrainz twice and YouTube nothing.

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
OTHERS = 4  # namesakes to offer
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
    unread: bool = False  # YouTube gave no answer for it, which says nothing either way
    matches: list[musicbrainz.Match] | None = None  # None until compared
    kind: musicbrainz.Kind | None = None  # which edition it is, once compared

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
    def other_edition(self) -> str:
        """Such as "Deluxe edition, 14 more than the original". Not a flaw."""
        return self.kind.words if self.kind and self.kind.name != "standard" else ""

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
    album_id: str = ""  # MusicBrainz's, when the album was picked from a list
    artist_id: str = ""  # whose list that was
    notification: bool = False  # started from one on the Following page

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
        # Of two that match as well, the standard edition goes first.
        return sorted(kept, key=lambda result: (result.distance, bool(result.other_edition)))[:SHOWN]


@dataclass
class Artist:
    """What is shown when only an artist was given: their albums."""

    artist: str  # as it was typed
    album: str = ""
    known: musicbrainz.Artist | None = None
    others: list[musicbrainz.Artist] = field(default_factory=list)
    albums: list[musicbrainz.Album] = field(default_factory=list)
    busy: bool = True
    unreachable: bool = False


_search: Search | Artist | None = None
# What MusicBrainz said about artists, to never ask the same thing twice.
_artists: dict[str, list[musicbrainz.Artist]] = {}
_albums: dict[str, list[musicbrainz.Album]] = {}
_comparing = threading.Lock()
# YouTube is asked one thing at a time: Find's search, or one of Download all's.
turn = threading.Lock()
_choice = "m4a"  # the format last used here, kept while going through a list
_added = ""  # the album that was just queued, until the page has said so


def current() -> Search | Artist | None:
    return _search


def choice() -> str:
    return _choice


def remember_choice(choice: str) -> None:
    global _choice
    _choice = choice


def added(preview: albums.Preview, title: str) -> None:
    """After an album is queued, gets the page ready for the next one.

    If it was picked from an artist's list, that list is shown again.
    """
    global _added
    _added = title
    search = preview.search
    if search is _search and isinstance(search, Search) and search.artist_id:
        start_artist(search.artist, search.artist_id)


def just_added() -> str:
    """The album that was just queued. Says it only once."""
    global _added
    title, _added = _added, ""
    return title


def held() -> dict[str, albums.Album]:
    """What Hayloft already has of the things on the page, by their ids there."""
    mine = [album for album in albums.every() if album.kind == "audio" and album.where]
    # With several copies, show what is coming first, then a complete one.
    mine.sort(key=lambda album: (not album.pending, not album.complete))
    found = {}
    if isinstance(_search, Artist) and _search.known:
        found = holding(_search.albums, _search.known.name, mine)
    elif isinstance(_search, Search):
        for album in reversed(mine):
            found[album.source] = album
        shown = {result.source for result in _search.shown}
        found = {source: album for source, album in found.items() if source in shown}
    return found


def holding(
    wanted: list[musicbrainz.Album], artist: str, mine: list[albums.Album] | None = None
) -> dict[str, albums.Album]:
    """Which of an artist's albums Hayloft already has, by MusicBrainz's ids."""
    if mine is None:
        mine = [album for album in albums.every() if album.kind == "audio" and album.where]
        mine.sort(key=lambda album: (not album.pending, not album.complete))
    found = {}
    for one in wanted:
        for album in mine:
            if _is_it(album, one, artist):
                found[one.id] = album
                break
    return found


def _is_it(album: albums.Album, wanted: musicbrainz.Album, artist: str) -> bool:
    if album.album_group:
        return album.album_group == wanted.id
    # Added before that id was kept, or without a match: go by the names.
    return (
        musicbrainz.same_name(album.title, wanted.title)
        and musicbrainz.same_name(album.artist, artist)
        and (not album.year or not wanted.year or album.year == wanted.year)
    )


def clear() -> None:
    """Forgets the search, for a clean Find page. One still running stops asking."""
    global _search
    _search = None
    log.info("Find was cleared")


def show(search: Search) -> None:
    """Shows a search that was already done, such as one of Download all's."""
    global _search
    _search = search
    log.info("Showing what was found already for %s - %s", search.artist, search.album)


def start_artist(name: str, artist_id: str = "") -> Artist:
    """Begins listing an artist's albums. The id picks one of several namesakes."""
    global _search
    _search = search = Artist(name.strip())
    if search.artist.casefold() in _artists and _list_albums(search, artist_id, ask=False):
        return search  # all of it was known already
    threading.Thread(target=_ask_for_albums, args=(search, artist_id), daemon=True).start()
    return search


def start(
    artist: str, album: str, album_id: str = "", artist_id: str = "", notification: bool = False
) -> Search:
    """Begins a search. One that was still running is given up."""
    global _search
    _search = search = Search(
        artist.strip(), album.strip(), album_id=album_id, artist_id=artist_id,
        notification=notification,
    )
    log.info("Finding %s - %s", search.artist, search.album)
    for work in (_look_on_youtube, _ask_musicbrainz):
        threading.Thread(target=work, args=(search,), daemon=True).start()
    return search


def open_result(source: str, choice: str) -> albums.Preview:
    """Makes the usual preview from what the search already learned."""
    results = _search.results if isinstance(_search, Search) else []
    known = next((one for one in results if one.source == source), None)
    if known and known.listing and known.matches:
        found = albums.open_matched(known.listing, choice, known.matches)
    else:
        found = albums.read(source, "audio", choice, known.listing if known else None)
        if known:  # opened while it was still being checked
            found.matches = musicbrainz.best(
                musicbrainz.compare(found.tracks, _search.editions)
            )
            if found.matches:
                albums.use(found, 0)
    found.back, found.search = "/find", _search
    if known:
        found.group = _search.album_id
    return found


# --- Behind the page -------------------------------------------------------


def _ask_for_albums(search: Artist, artist_id: str) -> None:
    def wanted() -> bool:
        return search is _search

    try:
        name = search.artist.casefold()
        if name not in _artists:
            _artists[name] = musicbrainz.artists(search.artist, wanted)
        _list_albums(search, artist_id, wanted=wanted)
    except musicbrainz.Unreachable:
        search.unreachable = True
    except Exception:  # whatever happens, the page must not wait forever
        log.exception("Listing an artist's albums failed")
        search.unreachable = True
    finally:
        search.busy = False
        if search is _search:
            log.info(
                "Albums by %s: %s",
                search.known.name if search.known else search.artist,
                "MusicBrainz was too busy" if search.unreachable else len(search.albums),
            )


def _list_albums(
    search: Artist, artist_id: str, ask: bool = True, wanted: Callable[[], bool] = lambda: True
) -> bool:
    """Fills in the albums. Without asking, only if they are known already."""
    known = _artists[search.artist.casefold()]
    chosen = next((artist for artist in known if artist.id == artist_id), known[0] if known else None)
    if chosen and chosen.id not in _albums:
        if not ask:
            return False
        _albums[chosen.id] = musicbrainz.studio_albums(chosen, wanted)
    search.known = chosen
    search.others = [artist for artist in known if artist != chosen][:OTHERS]
    search.albums = _albums[chosen.id] if chosen else []
    if chosen:  # coming back by the real name must not ask again
        _artists.setdefault(chosen.name.casefold(), [chosen, *(one for one in known if one != chosen)])
    search.busy = False
    return True


def _look_on_youtube(search: Search) -> None:
    try:
        with turn:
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
            search.album, search.artist, wanted, search.album_id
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
    found, failed = [], 0
    for fans in (False, True):
        try:
            found += offers(search, fans, found)
        except yt_dlp.utils.YoutubeDLError as error:
            log.warning("YouTube search failed: %s", error)
            failed += 1
    if failed == 2:
        search.problem = "YouTube couldn't be searched. Try again in a few minutes."
    return found


def offers(search: Search, fans: bool, found: list[Result]) -> list[Result]:
    """What one search offers: YouTube Music's albums, or fans' playlists.

    Leaves out what is clearly something else, and what was found already.
    Raises YoutubeDLError if YouTube can't be searched.
    """
    words = f"{search.artist} {search.album}"
    if fans:
        address, most = PLAYLISTS.format(quote_plus(f"{words} full album")), FANS
    else:
        address, most = ALBUMS.format(quote_plus(words)), OFFICIAL
    good = []
    for entry in _ask_search(address):
        result = Result(source=entry.get("id") or "", title=entry.get("title") or "")
        if pictures := entry.get("thumbnails"):
            result.picture = pictures[0]["url"]
        if not result.source.startswith(("MPREb_", "OLAK5uy_")):
            result.maker = entry.get("channel") or entry.get("uploader") or "someone"
            if not musicbrainz.names_album(result.title, search.album):
                continue
        if result.source and result.source not in [other.source for other in found + good]:
            good.append(result)
    return good[:most]


def _ask_search(address: str) -> list[dict]:
    """One page of search results. Your cookies aren't used for this."""
    settings = {"quiet": True, "no_warnings": True, "logger": log}
    settings |= {"extract_flat": True, "playlistend": ASKED}
    with yt_dlp.YoutubeDL(settings) as ydl:
        info = ydl.extract_info(address, download=False)
        return [entry for entry in info.get("entries") or [] if entry]


def read(search: Search, result: Result) -> None:
    """Reads one candidate and compares it, if MusicBrainz has answered."""
    _read(search, result)


def _read(search: Search, result: Result) -> None:
    try:
        listing = albums.listing(result.source, "audio")
    except LinkError as error:
        result.dropped = True
        result.unread = "couldn't be read" in str(error)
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
            every = musicbrainz.compare(result.listing.tracks, search.editions)
            result.matches = musicbrainz.best(every)
            result.kind = _kind(result, every, search.editions)


def _kind(
    result: Result, every: list[musicbrainz.Match], editions: list[musicbrainz.Edition]
) -> musicbrainz.Kind | None:
    """Which edition it is. If it fits a standard one as well as another, standard."""
    if not (match := result.match):
        return None
    alike = [one for one in every if one.fit == match.fit and one.layout == match.layout]
    kinds = [musicbrainz.kind(one.edition, editions, result.title) for one in [match, *alike]]
    known = [one for one in kinds if one]
    return next((one for one in known if one.name == "standard"), known[0] if known else None)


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
