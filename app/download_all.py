"""Download all: goes through an artist's albums, and queues the sure ones.

One album at a time, oldest first. MusicBrainz is asked for the album's
editions by its id, then YouTube Music is searched and its albums are read.
Only a perfect match of the standard edition, on one of YouTube Music's own
albums, is queued by itself. The others wait for the owner's review, each saying
why. Fans' playlists are searched only when nothing can be queued, and are
never queued by themselves.

What it goes through is kept in the database, so a restart carries on.
"""

import datetime
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

import yt_dlp

from . import albums, downloader, finder, following, musicbrainz, store

log = logging.getLogger("uvicorn.error")

KEPT = 5  # searches kept to show on Find; each holds whole YouTube Music pages
GIVE_UP = 2  # albums running that YouTube couldn't be searched for
NO_SEARCH = "YouTube couldn't be searched"
ACTIVE = ("waiting", "checking", "queueing")

_wake = threading.Event()
_checking = threading.Event()
_kept: "OrderedDict[str, finder.Search]" = OrderedDict()
_failed = 0  # albums running that YouTube couldn't be searched for


@dataclass
class Outcome:
    state: str  # queued, review or unchecked
    reason: str = ""
    note: str = ""


# --- What the pages ask ------------------------------------------------------


def start(artist: musicbrainz.Artist, wanted: list[musicbrainz.Album], choice: str) -> int:
    """Lines up the artist's albums that are still to do. Says how many."""
    left = to_do(artist, wanted)
    store.run_add(artist.id, artist.name, [(one.id, one.title, one.date) for one in left], choice)
    for one in left:
        _kept.pop(one.id, None)
    log.info("Download all: %s albums by %s, as %s", len(left), artist.name, choice)
    _wake.set()
    return len(left)


def to_do(artist: musicbrainz.Artist, wanted: list[musicbrainz.Album]) -> list[musicbrainz.Album]:
    """The albums a run would go through.

    Not those Hayloft has already, in the queue or the Loft, complete or not;
    not those that aren't out yet; and not those it went through already, unless
    they were queued and are gone again.
    """
    held = finder.holding(wanted, artist.name)
    done = {row["album"] for row in store.run_albums(artist.id) if row["state"] != "queued"}
    today = datetime.date.today().isoformat()
    return [
        one for one in wanted
        if one.id not in held and one.id not in done and (not one.date or one.date <= today)
    ]


def albums_of(artist_id: str) -> dict[str, dict]:
    """What a run made of each of an artist's albums, by MusicBrainz's id."""
    return {row["album"]: dict(row) for row in store.run_albums(artist_id)}


def running(artist_id: str | None = None) -> bool:
    """Whether albums are still to be checked: an artist's, or anyone's."""
    if artist_id is None and _checking.is_set():
        return True
    return any(row["state"] in ACTIVE for row in store.run_albums(artist_id))


def stop(artist_id: str) -> None:
    """Ends the checking. What is queued stays queued."""
    store.run_stop(artist_id)
    log.info("Download all was stopped")


def dismiss(album: str) -> None:
    """Clears the note, and the album is back to a plain Find."""
    store.run_forget(album)
    _kept.pop(album, None)


def try_again(album: str) -> None:
    if store.run_set(album, "waiting", tries=0):
        _wake.set()


def queued_by_hand(album: str) -> None:
    """An album was queued from its search, so its review is done."""
    row = store.run_album(album)
    if row and row["state"] != "queued":
        dismiss(album)


def kept(album: str) -> "finder.Search | None":
    """What the run read for an album, to show on Find without asking again."""
    return _kept.get(album)


def reviews() -> list[dict]:
    """The artists with albums waiting for review, and how many."""
    return [dict(row) for row in store.run_reviews()]


def count() -> int:
    return sum(one["waiting"] for one in reviews())


# --- Behind the page ---------------------------------------------------------


def begin() -> None:
    threading.Thread(target=_work, name="download all", daemon=True).start()


def _work() -> None:
    while True:
        if not step():
            _wake.wait()
            _wake.clear()


def step() -> bool:
    """Checks the album whose turn it is. False if there is none."""
    global _failed
    row = store.run_next()
    if row is None:
        _failed = 0
        return bool(store.run_again())  # those without an answer get one more try
    _checking.set()
    try:
        outcome = _check(row)
    except Exception:  # one album must not stop the others
        log.exception("Download all couldn't check %s - %s", row["artist"], row["title"])
        outcome = Outcome("unchecked", "Something went wrong")
    finally:
        _checking.clear()
    if outcome is None:
        store.run_forget(row["album"])
        return True
    tries = row["tries"] + 1 if outcome.state == "unchecked" else 0
    store.run_set(row["album"], outcome.state, outcome.reason, outcome.note, tries)
    log.info(
        "Download all: %s - %s: %s",
        row["artist"], row["title"],
        " · ".join(part for part in (outcome.state, outcome.reason, outcome.note) if part),
    )
    _failed = _failed + 1 if outcome.reason == NO_SEARCH else 0
    if _failed >= GIVE_UP:
        log.warning("Download all stops: YouTube couldn't be searched twice running")
        store.run_give_up(NO_SEARCH)
        _failed = 0
    return True


def _check(row) -> Outcome | None:
    """What to do with one album. None if it needs nothing any more."""
    wanted = musicbrainz.Album(row["album"], row["title"], row["date"][:4], row["date"])
    if finder.holding([wanted], row["artist"]):
        return None  # queued by hand meanwhile
    search = finder.Search(
        row["artist"], row["title"], album_id=row["album"], artist_id=row["artist_id"]
    )
    try:
        search.editions = musicbrainz.editions(row["title"], row["artist"], album=row["album"])
    except musicbrainz.Unreachable:
        return Outcome("unchecked", "MusicBrainz was too busy")
    finally:
        search.asking = False
    if not any(edition.songs for edition in search.editions):
        return Outcome("review", "MusicBrainz has no track list to compare")

    try:
        official = _asking_youtube(lambda: finder.offers(search, False, []))
    except yt_dlp.utils.YoutubeDLError as error:
        log.warning("YouTube search failed: %s", error)
        return Outcome("unchecked", NO_SEARCH)
    search.results, search.searching = official, False
    for result in official:
        _asking_youtube(lambda result=result: finder.read(search, result))

    for result in official:
        if match := _sure(result, search.editions):
            note = _also(official, result)
            if note:
                _keep(search)
            if not store.run_set(row["album"], "queueing", note=note):
                return None  # stopped meanwhile
            _queue(result, match, row)
            return Outcome("queued", note=note)

    # Nothing can be queued, so the owner will look: see what fans have too.
    fans = None
    try:
        fans = _asking_youtube(lambda: finder.offers(search, True, official))
    except yt_dlp.utils.YoutubeDLError as error:
        log.warning("YouTube search failed: %s", error)
    search.results = official + (fans or [])
    for result in fans or []:
        _asking_youtube(lambda result=result: finder.read(search, result))
    _keep(search)
    return _why(search, official, fans)


def _asking_youtube(work):
    """One request to YouTube, never at the same time as Find's, then a pause."""
    with finder.turn:
        try:
            return work()
        finally:
            time.sleep(finder.PAUSE)


def _green(result: finder.Result) -> bool:
    """Find's green check."""
    match = result.match
    return bool(result.listing and not result.dropped and match and match.perfect and not result.flaws)


def _sure(result: finder.Result, editions: list[musicbrainz.Edition]) -> musicbrainz.Match | None:
    """The match that lets an album be queued by itself, if there is one.

    One of YouTube Music's own albums, with Find's green check, every length
    known on both sides, nothing hidden by YouTube, and an official standard
    edition.
    """
    if result.maker or not _green(result) or _hidden(result) or _unknown_length(result.listing.tracks):
        return None
    for match in musicbrainz.compare(result.listing.tracks, editions):
        edition = match.edition
        if match.perfect and edition.official and not _unknown_length(edition.songs):
            kind = musicbrainz.kind(edition, editions, result.title)
            if kind and kind.name == "standard":
                return match
    return None


def _hidden(result: finder.Result) -> int:
    return result.listing.total - len(result.listing.tracks)


def _unknown_length(tracks: list) -> bool:
    return not all(track.duration for track in tracks)


def _also(official: list[finder.Result], queued: finder.Result) -> str:
    """Says if YouTube Music has a deluxe or longer edition too."""
    for result in official:
        kind = result.kind
        if result is not queued and _green(result) and kind and kind.name in ("deluxe", "longer"):
            return f"A {kind.name} edition is also available: {kind.tracks} tracks"
    return ""


def _queue(result: finder.Result, match: musicbrainz.Match, row) -> None:
    """Queues it exactly as the Download button would, and follows its band."""
    preview = albums.open_matched(result.listing, row["choice"], [match])
    preview.group = row["album"]
    albums.add(preview, preview.title, preview.artist, preview.year)
    downloader.wake()
    following.downloaded(preview)


def _why(search: finder.Search, official: list, fans: list | None) -> Outcome:
    """Why an album wasn't queued: the first reason that applies."""
    green = [result for result in official if _green(result)]
    standard = [result for result in green if not result.kind or result.kind.name == "standard"]
    if green and not standard:
        kind = green[0].kind
        return Outcome(
            "review",
            f"Only a {kind.name} edition was found: {kind.tracks} tracks, and the original has {kind.original}",
        )
    if any(_green(result) for result in fans or []):
        return Outcome("review", "Only a fan's playlist matches")
    if standard:  # Find's green check, but not sure enough
        return Outcome("review", _not_sure(standard[0], search.editions))
    compared = [result for result in search.results if result.listing and not result.dropped and result.match]
    if compared:
        closest = min(compared, key=lambda result: result.distance)
        match = closest.match
        words = [f"{len(match.pairs)} of {len(match.edition.songs)} tracks", *closest.flaws]
        return Outcome("review", "Closest has " + " · ".join(words))
    if any(result.unread for result in search.results):
        return Outcome("unchecked", "YouTube couldn't be read")
    if fans is None:
        return Outcome("unchecked", NO_SEARCH)
    if any(result.listing and not result.dropped for result in search.results):
        return Outcome("review", "Nothing on YouTube matches it")
    return Outcome("review", "Nothing found on YouTube")


def _not_sure(result: finder.Result, editions: list[musicbrainz.Edition]) -> str:
    """What keeps a match with Find's green check from being queued by itself."""
    perfect = [match for match in musicbrainz.compare(result.listing.tracks, editions) if match.perfect]
    if not any(match.edition.official for match in perfect):
        return "It matches only an unofficial edition"
    if not result.kind:
        return "MusicBrainz doesn't say when its editions came out"
    if hidden := _hidden(result):
        return f"YouTube hides {hidden} of its tracks"
    return "A track's length is unknown, so it can't be compared"


def _keep(search: finder.Search) -> None:
    """Keeps the last few, so Find can show them. Older ones are let go."""
    search.searching = search.reading = search.asking = False
    _kept[search.album_id] = search
    _kept.move_to_end(search.album_id)
    while len(_kept) > KEPT:
        _kept.popitem(last=False)
