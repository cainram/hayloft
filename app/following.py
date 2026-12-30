"""The Following page: bands followed, by MusicBrainz's id for them.

When a band is followed, the studio albums it has are recorded as known. Only
albums that turn up after that become notifications. Once a night, at a random
minute in the small hours, each band's albums are asked for again.
"""

import logging
import queue
import random
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import covers, finder, musicbrainz, store, time_zone

log = logging.getLogger("uvicorn.error")

NIGHT = (1, 5)  # the check starts between 1 and 5 in the morning, in Hayloft's time zone
AGAIN = 3600  # seconds before a band that got no answer is tried again
RETRIES = 3  # times a night
SILENT_NIGHTS = 3  # nights without any answer before the page says so

LAST_NIGHT = "following_last_night"  # the date of the last check that ran
SILENT = "following_silent_nights"
AUTOMATIC = "follow_on_download"  # "off" when turned off in Settings; on until then
CAUGHT_UP = "follow_on_download_caught_up"  # the bands already in the Loft were followed

_waiting: "queue.Queue[musicbrainz.Artist]" = queue.Queue()  # to follow, one at a time

_checking = threading.Event()


@dataclass
class Band:
    id: str
    name: str
    about: str
    checked_at: str
    latest: musicbrainz.Album | None = None  # the newest one already out
    coming: list[musicbrainz.Album] = field(default_factory=list)  # held until their day


@dataclass
class Notification:
    band: str  # its id
    band_name: str
    album: musicbrainz.Album

    @property
    def kind(self) -> str:
        """new, listed (older, newly added to MusicBrainz) or undated."""
        if not self.album.date:
            return "undated"
        year_ago = (date.today() - timedelta(days=365)).isoformat()
        return "new" if self.album.date >= year_ago[: len(self.album.date)] else "listed"


# --- Following and unfollowing ---------------------------------------------


def look_up(name: str) -> list[musicbrainz.Artist]:
    """The artists who may be meant. Remembered with Find's, until a restart."""
    key = name.strip().casefold()
    if key not in finder._artists:
        finder._artists[key] = musicbrainz.artists(name.strip())
    return finder._artists[key]


def follow(artist: musicbrainz.Artist, patient: bool = False) -> None:
    """Follows a band. Its albums are taken from Find when it listed them already.

    The albums it has now are known. One that isn't out yet is held until its day.
    """
    albums = finder._albums.get(artist.id)
    if albums is None:
        albums = finder._albums[artist.id] = musicbrainz.studio_albums(artist, night=patient)
    store.follow(
        {"id": artist.id, "name": artist.name, "about": artist.about},
        [{"id": album.id, "title": album.title, "date": _date(album),
          "state": "held" if _coming(_date(album)) else "known"} for album in albums],
    )
    log.info("Following %s (%s), with %s studio albums", artist.name, artist.id, len(albums))
    covers.wake()


# --- Following bands whose albums are downloaded ----------------------------


def automatic() -> bool:
    return store.get_setting(AUTOMATIC) != "off"


def set_automatic(on: bool) -> None:
    store.set_setting(AUTOMATIC, None if on else "off")
    log.info("Following bands on download: %s", "on" if on else "off")
    if on:
        catch_up()


def downloaded(preview) -> None:
    """An album went in the queue. With MusicBrainz's details, its band is followed.

    Never a band that was unfollowed, and never Various Artists.
    """
    if not automatic() or preview.chosen is None:
        return
    band = preview.matches[preview.chosen].edition.band
    if band and band.id not in followed() | store.unfollowed():
        _waiting.put(band)


def catch_up() -> None:
    """Follows, once, the bands of the albums already in the Loft."""
    if automatic() and store.get_setting(CAUGHT_UP) is None:
        threading.Thread(target=_catch_up, name="catching up", daemon=True).start()


def _catch_up() -> None:
    seen = set()
    for row in store.albums():
        name = row["artist"].casefold()
        if row["kind"] != "audio" or not row["release"] or name in seen:
            continue
        seen.add(name)
        try:
            band = musicbrainz.band_of_release(row["release"])
        except musicbrainz.Unreachable:
            log.warning("Couldn't ask who made %s - %s", row["artist"], row["title"])
            continue
        if band and band.id not in followed() | store.unfollowed():
            _waiting.put(band)
    store.set_setting(CAUGHT_UP, "yes")


def _follow_waiting() -> None:
    while True:
        _follow_one(_waiting.get())


def _follow_one(band: musicbrainz.Artist) -> None:
    if band.id not in followed() | store.unfollowed() and automatic():
        try:
            follow(band, patient=True)
        except musicbrainz.Unreachable:
            log.warning("Couldn't follow %s: MusicBrainz gave no answer", band.name)
        except Exception:
            log.exception("Following %s failed", band.name)


def unfollow(band_id: str) -> None:
    store.unfollow(band_id)
    log.info("No longer following %s", band_id)
    covers.wake()


def followed() -> set[str]:
    return {row["id"] for row in store.bands()}


def dismiss(band_id: str, album_id: str) -> None:
    store.set_album_state(band_id, album_id, "known")
    covers.wake()


def queued(search) -> None:
    """An album found from its notification went in the queue: that's done."""
    if search and getattr(search, "notification", False):
        dismiss(search.artist_id, search.album_id)


# --- What the page shows -----------------------------------------------------


def bands() -> list[Band]:
    """Everyone followed, in alphabetical order."""
    found = {
        row["id"]: Band(row["id"], row["name"], row["about"], row["checked_at"])
        for row in store.bands()
    }
    for row in sorted(store.band_albums(), key=lambda row: row["date"]):
        band = found.get(row["band"])
        if not band or not row["date"]:
            continue
        if row["state"] == "held":
            band.coming.append(_album(row))
        elif not _coming(row["date"]):
            band.latest = _album(row)
    return sorted(found.values(), key=lambda band: musicbrainz.sort_name(band.name))


def notifications() -> list[Notification]:
    """New albums first, then the others, newest first."""
    found = [Notification(row["band"], row["band_name"], _album(row)) for row in store.new_albums()]
    found.sort(key=lambda one: one.album.date, reverse=True)
    found.sort(key=lambda one: one.kind != "new")
    return found


def covers_needed() -> set[str]:
    """The albums whose covers the page shows: each band's latest, and the new ones."""
    needed = {band.latest.id for band in bands() if band.latest}
    return needed | {one.album.id for one in notifications()}


def count() -> int:
    return store.count_new_albums()


def silent() -> bool:
    """Whether no band could be checked for several nights running."""
    return int(store.get_setting(SILENT) or 0) >= SILENT_NIGHTS


# --- The nightly check -------------------------------------------------------


def checking() -> bool:
    return _checking.is_set()


def start() -> None:
    threading.Thread(target=_every_night, name="following", daemon=True).start()
    threading.Thread(target=_follow_waiting, name="following on download", daemon=True).start()
    covers.start(covers_needed)
    catch_up()


def _every_night() -> None:
    planned, moment = None, datetime.max
    while True:
        # A new time zone, or a check that ran, means a new moment.
        if planned != (time_zone.zone(), store.get_setting(LAST_NIGHT)):
            planned, moment = (time_zone.zone(), store.get_setting(LAST_NIGHT)), _tonight()
        if datetime.now() >= moment:
            if store.get_setting(LAST_NIGHT) == date.today().isoformat():
                planned = None  # it ran today already, such as before the time zone changed
            else:
                store.set_setting(LAST_NIGHT, date.today().isoformat())
                try:
                    check_all()
                except Exception:  # whatever happens, try again the next night
                    log.exception("The nightly check of followed bands failed")
        time.sleep(60)


def _tonight() -> datetime:
    """A random moment in the small hours, never on the hour: tonight's, or the next."""
    now = datetime.now()
    start = now.replace(hour=NIGHT[0], minute=0, second=0, microsecond=0)
    if store.get_setting(LAST_NIGHT) == now.date().isoformat() or now.hour >= NIGHT[1]:
        start += timedelta(days=1)
    moment = start + timedelta(seconds=random.randrange(60, (NIGHT[1] - NIGHT[0]) * 3600, 7))
    if moment.minute == 0:
        moment += timedelta(minutes=random.randint(7, 53))
    return max(moment, now + timedelta(minutes=1))


def check_all(pause: float = AGAIN) -> None:
    """Checks every band followed, trying those without an answer again later."""
    _checking.set()
    try:
        _release_held()
        waiting = [musicbrainz.Artist(row["id"], row["name"], row["about"]) for row in store.bands()]
        if not waiting:
            return
        log.info("Checking %s followed bands on MusicBrainz", len(waiting))
        answered = 0
        for round in range(RETRIES + 1):
            if round:
                log.info("Trying %s bands again, that got no answer", len(waiting))
                time.sleep(pause)
            missed = []
            for band in waiting:
                if band.id not in followed():
                    continue  # unfollowed meanwhile
                if check(band):
                    answered += 1
                else:
                    missed.append(band)
            waiting = missed
            if not waiting:
                break
        store.set_setting(SILENT, None if answered else str(int(store.get_setting(SILENT) or 0) + 1))
        log.info(
            "Checked %s followed bands. %s got no answer tonight. New albums waiting: %s",
            answered, len(waiting), count(),
        )
    finally:
        _checking.clear()
        covers.wake()


def check(band: musicbrainz.Artist) -> bool:
    """Compares a band's albums with what is known. False if there was no answer.

    Nothing is ever treated as gone, and nothing changes without a whole answer.
    """
    try:
        albums = musicbrainz.studio_albums(band, night=True)
    except musicbrainz.Unreachable:
        log.warning("No answer from MusicBrainz for %s, a band followed", band.name)
        return False
    known = {row["id"]: row for row in store.band_albums() if row["band"] == band.id}
    for album in albums:
        when, held = _date(album), _coming(_date(album))
        row = known.get(album.id)
        if row:
            if (row["title"], row["date"]) != (album.title, when):
                state = row["state"]
                if state == "held" and not held:
                    state = "new"  # its day came sooner than planned
                store.keep_album(band.id, _record(album, state))
            continue
        same = next(
            (other for other in known.values() if musicbrainz.same_name(other["title"], album.title)),
            None,
        )
        if same:  # MusicBrainz merged two entries, or replaced one
            state = same["state"]
            store.keep_album(band.id, _record(album, state), replacing=same["id"])
            known.pop(same["id"])
            log.info("%s: %s is the same album under a new id", band.name, album.title)
            continue
        state = "held" if held else "new"
        store.keep_album(band.id, _record(album, state))
        log.info(
            "%s: %s %s", band.name, album.title,
            f"is coming on {when}, held until then" if held else f"is new ({when or 'no date'})",
        )
    store.band_checked(band.id)
    finder._albums[band.id] = albums  # Find's list is fresher too
    return True


def _release_held() -> None:
    """Albums held until their day become notifications on it."""
    for row in store.band_albums():
        if row["state"] == "held" and not _coming(row["date"]):
            store.set_album_state(row["band"], row["id"], "new")
            log.info("%s is out today: a notification for band %s", row["title"], row["band"])


# --- Small helpers -------------------------------------------------------------


def _date(album: musicbrainz.Album) -> str:
    return album.date or album.year


def _coming(when: str) -> bool:
    """Whether a date, maybe only a year or a month, is still to come."""
    today = date.today().isoformat()
    return bool(when) and when > today[: len(when)]


def _album(row) -> musicbrainz.Album:
    return musicbrainz.Album(row["id"], row["title"], row["date"][:4], row["date"])


def _record(album: musicbrainz.Album, state: str) -> dict:
    return {"id": album.id, "title": album.title, "date": _date(album), "state": state}
