"""Finding finished downloads."""

import unicodedata

from pathlib import Path

from . import albums, names, store
from .config import DOWNLOADS

RECENT = 8  # how many the Download page shows


def _plain(text: str) -> str:
    """Lower case and without accents, so "beyonce" finds "Beyoncé"."""
    split = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in split if not unicodedata.combining(letter))


def search(words: str) -> list:
    """Albums and single files that contain every word, in any order.

    Newest first. An album is also found by its artist and its tracks.
    """
    wanted = _plain(words).split()

    def matches(*texts) -> bool:
        text = _plain(" ".join(text or "" for text in texts))
        return all(word in text for word in wanted)

    found = [row for row in store.library() if matches(row["title"])]
    found += [
        album
        for album in albums.finished()
        if matches(album.title, album.artist, *(track["title"] for track in album.done))
    ]
    return sorted(found, key=_added, reverse=True)


def _added(item) -> str:
    return item.created_at if isinstance(item, albums.Album) else item["created_at"]


def recent() -> list:
    """The last few to finish, for the Download page. Newest first.

    Incomplete albums that the page still lists are left out.
    """
    found = list(store.library())
    found += [
        album for album in albums.finished() if album.complete or album.dismissed
    ]
    return sorted(found, key=_finished, reverse=True)[:RECENT]


def _finished(item) -> str:
    tracks = item.done if isinstance(item, albums.Album) else [item]
    return max(track["finished_at"] or track["created_at"] for track in tracks)


def chosen(picked: list[str]) -> tuple[list[albums.Album], list]:
    """The albums and single downloads that were checked in the Loft.

    Each is picked as "album-3" or "single-5". What is gone is left out.
    """
    return (
        [album for album in albums.finished() if f"album-{album.id}" in picked],
        [row for row in store.library() if f"single-{row['id']}" in picked],
    )


def _bands_name(bands: list[str]) -> str:
    """What a zip of these bands is called: one or two by name, or the two
    shortest and "more". Always the same name for the same bands."""
    if len(bands) > 2:
        shortest = sorted(bands, key=lambda band: (len(band), band.casefold()))
        return f"{shortest[0]}, {shortest[1]}, more"
    return ", ".join(sorted(bands, key=str.casefold))


def bundle(picked: list[str]) -> tuple[str, list[tuple[Path, str]]]:
    """Several downloads in one zip: its name, and its files with their places.

    Albums go in Artist/Album, and playlists in a folder of their own, the way
    music and video programs like it.
    """
    files: list[tuple[Path, str]] = []
    bands: dict[str, str] = {}
    taken = set()

    def free(place: str, ending: str = "") -> str:
        """The same name twice becomes (2), also where capitals don't count."""
        name, number = place + ending, 2
        while name.casefold() in taken:
            name = f"{place} ({number}){ending}"
            number += 1
        taken.add(name.casefold())
        return name

    whole, singles = chosen(picked)
    for album in whole:
        folder = names.safe(album.title)
        if album.artist:
            folder = f"{names.safe(album.artist)}/{folder}"
            bands.setdefault(album.artist.casefold(), album.artist)
        files += albums.files(album, free(folder))
    for row in singles:
        path = DOWNLOADS / row["path"]
        files.append((path, free(path.stem, path.suffix)))

    files = [(path, place) for path, place in files if path.is_file()]
    name = names.safe(_bands_name(list(bands.values()))) if bands else "Hayloft"
    # The Loft says which are incomplete before this is downloaded, so the name doesn't.
    return f"{name}.zip", files


def incomplete(picked: list[str]) -> list[albums.Album]:
    """The incomplete albums among those checked, for Review. Newest first."""
    whole, _ = chosen(picked)
    return sorted((album for album in whole if not album.complete), key=_added, reverse=True)
