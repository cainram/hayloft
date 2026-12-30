"""Small copies of the covers on the Following page, kept on the server.

The page would otherwise ask the Cover Art Archive for every cover, every time,
through several slow redirects. Here each cover is fetched once, in the
background, and kept in the data folder by MusicBrainz's id for the album:
<id>.jpg for a cover, and an empty <id>.none for an album the archive has no
cover for, asked about again after a month. A cover not saved yet is still
shown from the archive, so nothing looks worse meanwhile.

Which covers are needed is worked out afresh each time, and what isn't needed
any more is removed. That covers unfollowing, dismissing and albums MusicBrainz
merged, with no special cases.
"""

import http.client
import logging
import os
import re
import threading
import time
import urllib.error
from collections.abc import Callable
from pathlib import Path

from . import musicbrainz
from .config import DATA

log = logging.getLogger("uvicorn.error")

FOLDER = DATA / "covers"
SIZE = "front-250"  # as the page always showed them
PAUSE = 1.0  # seconds between two covers: one at a time, never many at once
AGAIN = 3600  # seconds before covers that got no answer are tried again
MONTH = 30 * 24 * 3600  # seconds before an album without a cover is asked about again
ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

_wake = threading.Event()


def start(needed: Callable[[], set[str]]) -> None:
    """Keeps the covers in step with what the page shows, in the background."""
    threading.Thread(target=_keep, args=(needed,), name="covers", daemon=True).start()
    wake()


def wake() -> None:
    """Something on the Following page changed: look again what is needed."""
    _wake.set()


def _keep(needed: Callable[[], set[str]]) -> None:
    missed = False
    while True:
        _wake.wait(AGAIN if missed else None)
        _wake.clear()
        try:
            missed = keep(needed())
        except Exception:  # whatever happens, try again later
            log.exception("Saving the Following page's covers failed")
            missed = True


def keep(wanted: set[str], pause: float = PAUSE) -> bool:
    """Fetches the covers missing from wanted, and removes those not in it.

    True if some got no answer, so they are tried again later.
    """
    FOLDER.mkdir(parents=True, exist_ok=True)
    for entry in os.scandir(FOLDER):
        album_id, _, ending = entry.name.partition(".")
        if album_id not in wanted or ending not in ("jpg", "none"):
            Path(entry.path).unlink(missing_ok=True)  # also what a restart cut short
    have = saved()
    missing = [
        album_id for album_id in sorted(wanted)
        if ID.fullmatch(album_id)
        and (album_id not in have or have[album_id] == "none" and _due(album_id))
    ]
    missed = 0
    for number, album_id in enumerate(missing):
        if number:
            time.sleep(pause)
        if fetch(album_id) is None:
            missed += 1
    if missing:
        log.info("Fetched %s covers for the Following page. %s got no answer", len(missing), missed)
    return bool(missed)


def fetch(album_id: str) -> bool | None:
    """Fetches one cover. True if saved, False if there is none, None if no answer."""
    address = f"{musicbrainz.COVERS}/release-group/{album_id}/{SIZE}"
    try:
        picture = musicbrainz._open(address)
    except urllib.error.HTTPError as error:
        if error.code == 404:  # only this means there is no cover
            _path(album_id, "none").write_bytes(b"")  # its date says when to ask again
            return False
        log.info("No answer from the Cover Art Archive for %s: %s", album_id, error)
        return None
    except (OSError, ValueError, http.client.HTTPException) as error:
        log.info("No answer from the Cover Art Archive for %s: %s", album_id, error)
        return None
    if not _kind(picture):
        log.info("The Cover Art Archive sent something that isn't a picture for %s", album_id)
        return None
    part = _path(album_id, "part")
    part.write_bytes(picture)
    part.replace(_path(album_id, "jpg"))  # whole files only
    _path(album_id, "none").unlink(missing_ok=True)
    return True


def saved() -> dict[str, str]:
    """What the folder holds: "saved" or "none" for each album id. One look."""
    found: dict[str, str] = {}
    try:
        names = os.listdir(FOLDER)
    except FileNotFoundError:
        return found
    for name in names:
        album_id, _, ending = name.partition(".")
        if ending == "jpg":
            found[album_id] = "saved"
        elif ending == "none":
            found.setdefault(album_id, "none")
    return found


def picture(album_id: str) -> tuple[bytes, str] | None:
    """A saved cover and its type, for the page. None for anything else."""
    if not ID.fullmatch(album_id):
        return None
    try:
        data = _path(album_id, "jpg").read_bytes()
    except OSError:
        return None
    kind = _kind(data)
    return (data, kind) if kind else None


def _kind(data: bytes) -> str:
    """The picture's type, from its first bytes. The archive sends JPEG, sometimes PNG."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return ""


def _due(album_id: str) -> bool:
    try:
        return time.time() - _path(album_id, "none").stat().st_mtime >= MONTH
    except OSError:
        return True


def _path(album_id: str, ending: str) -> Path:
    return FOLDER / f"{album_id}.{ending}"
