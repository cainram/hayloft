"""The Trash: things deleted from the Loft, with their files.

It may fill a share of the free disk space. Beyond that, the oldest are erased.

Their records leave the ordinary tables, so nothing else needs to know about
them. Their files wait in a hidden folder inside the downloads folder.
"""

import json
import logging
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path

from . import albums, names, store
from .config import DOWNLOADS

SHARE = 60  # percent of the space that would be free if the Trash were empty

log = logging.getLogger("uvicorn.error")
_lock = threading.Lock()


@dataclass
class Entry:
    id: int
    deleted_at: str
    item: object  # an Album, or the record of a single download
    size: int


def _place(entry_id: int) -> Path:
    return DOWNLOADS / ".trash" / str(entry_id)


def entries() -> list[Entry]:
    """What is in the Trash, newest first."""
    found = []
    for row in store.trash():
        downloads = json.loads(row["downloads"])
        if row["album"]:
            item = albums.Album(json.loads(row["album"]), downloads)
            size = item.size
        else:
            item = downloads[0]
            size = item["size"]
        found.append(Entry(row["id"], row["deleted_at"], item, size))
    return found


# --- Into the Trash --------------------------------------------------------


def add_download(download_id: int) -> None:
    row = store.get(download_id)
    if row is None or row["status"] != "done":
        return
    if (DOWNLOADS / row["path"]).is_file():
        _add([row["path"]], download_id=download_id)
    else:
        store.remove(download_id)  # already taken elsewhere: nothing to keep


def add_album(album: albums.Album) -> None:
    """Keeps the finished tracks and the cover."""
    paths = [track["path"] for track in album.done]
    if not any((DOWNLOADS / path).is_file() for path in paths):
        return albums.delete(album)
    _add([*paths, f"{album.folder}/{albums.COVER}"], album_id=album.id)
    albums.tidy(DOWNLOADS / album.folder)


def _add(paths: list[str], **which) -> None:
    with _lock:
        entry_id = store.move_to_trash(**which)
        if entry_id is None:
            return  # deleted twice at once
        log.info("Moved to the Trash as %s: %s", entry_id, paths[0])
        for path in paths:
            _move(DOWNLOADS / path, _place(entry_id) / path)
    thin()


def _move(here: Path, there: Path) -> None:
    if here.is_file():
        there.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(here, there)


# --- Keeping it small enough -----------------------------------------------


def limit(held: int) -> int:
    """How many bytes the Trash may fill, given how many it holds now."""
    return (shutil.disk_usage(DOWNLOADS).free + held) * SHARE // 100


def thin() -> None:
    """Erases the oldest entries until the rest fit.

    The downloads worker calls this too, because the disk also fills up without
    anything being deleted.
    """
    with _lock:
        kept = entries()
        if not kept:
            return
        held = sum(entry.size for entry in kept)
        allowed = limit(held)
        while kept and held > allowed:
            oldest = kept.pop()
            log.info("The Trash holds %s bytes and may hold %s", held, allowed)
            _erase(oldest.id)
            held -= oldest.size


# --- Out of the Trash ------------------------------------------------------


def put_back(entry_id: int) -> None:
    """Returns an entry to the Loft, under a free name if its own is taken."""
    with _lock:
        row = next((row for row in store.trash() if row["id"] == entry_id), None)
        if row is None:
            return
        album = json.loads(row["album"]) if row["album"] else None
        downloads = json.loads(row["downloads"])
        held = _place(entry_id)
        if album:
            before = album["folder"]
            album["folder"] = albums.free_folder(Path(before))
            cover = f"{{}}/{albums.COVER}".format
            _move(held / cover(before), DOWNLOADS / cover(album["folder"]))
        for download in downloads:
            if not download["path"]:
                continue  # a missing track
            old = Path(download["path"])
            folder = DOWNLOADS / (album["folder"] if album else old.parent)
            new = names.free_path(folder, old.name)
            _move(held / old, new)
            download["path"] = str(new.relative_to(DOWNLOADS))
        store.take_from_trash(entry_id, album, downloads)
        log.info("Put back from the Trash: %s", entry_id)
        shutil.rmtree(held, ignore_errors=True)
    if album:
        albums.final_check(album["id"])


def erase(entry_id: int) -> None:
    """Erases one entry for good."""
    with _lock:
        _erase(entry_id)


def empty() -> None:
    with _lock:
        for row in store.trash():
            _erase(row["id"])


def _erase(entry_id: int) -> None:
    """Gone for good."""
    log.info("Erased from the Trash: %s", entry_id)
    store.forget_trash(entry_id)
    shutil.rmtree(_place(entry_id), ignore_errors=True)
