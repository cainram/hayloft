"""The Following page: bands followed, by MusicBrainz's id for them.

When a band is followed, the studio albums it has are recorded as known. Only
albums that turn up after that will count as new.
"""

import logging
from dataclasses import dataclass, field
from datetime import date

from . import finder, musicbrainz, store

log = logging.getLogger("uvicorn.error")


@dataclass
class Band:
    id: str
    name: str
    about: str
    checked_at: str
    latest: musicbrainz.Album | None = None  # the newest one already out
    coming: list[musicbrainz.Album] = field(default_factory=list)  # held until their day


def look_up(name: str) -> list[musicbrainz.Artist]:
    """The artists who may be meant. Remembered with Find's, until a restart."""
    key = name.strip().casefold()
    if key not in finder._artists:
        finder._artists[key] = musicbrainz.artists(name.strip())
    return finder._artists[key]


def follow(artist: musicbrainz.Artist) -> None:
    """Follows a band. Its albums are taken from Find when it listed them already."""
    albums = finder._albums.get(artist.id)
    if albums is None:
        albums = finder._albums[artist.id] = musicbrainz.studio_albums(artist)
    store.follow(
        {"id": artist.id, "name": artist.name, "about": artist.about},
        [{"id": album.id, "title": album.title, "date": album.date or album.year,
          "state": "known"} for album in albums],
    )
    log.info("Following %s (%s), with %s studio albums", artist.name, artist.id, len(albums))


def unfollow(band_id: str) -> None:
    store.unfollow(band_id)
    log.info("No longer following %s", band_id)


def followed() -> set[str]:
    return {row["id"] for row in store.bands()}


def bands() -> list[Band]:
    """Everyone followed, in alphabetical order."""
    today = date.today().isoformat()
    found = {
        row["id"]: Band(row["id"], row["name"], row["about"], row["checked_at"])
        for row in store.bands()
    }
    for row in sorted(store.band_albums(), key=lambda row: row["date"]):
        band = found.get(row["band"])
        album = musicbrainz.Album(row["id"], row["title"], row["date"][:4], row["date"])
        if not band or not row["date"]:
            continue
        if row["state"] == "held":
            band.coming.append(album)
        elif row["date"][: len(today)] <= today[: len(row["date"])]:
            band.latest = album
    return sorted(found.values(), key=lambda band: musicbrainz.sort_name(band.name))
