"""Works out which YouTube video, album or playlist a pasted link points to."""

import re
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
PLAYLIST_ID = re.compile(r"[A-Za-z0-9_-]{2,100}")
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
}


class LinkError(ValueError):
    """The link can't be used. The message is shown to the user."""


class Link(NamedTuple):
    kind: str  # "video" or "playlist"; an album is a playlist too
    id: str


def read(link: str) -> Link:
    link = link.strip()
    if not link:
        raise LinkError("Paste a YouTube link first.")
    if "://" not in link:
        link = "https://" + link

    try:
        parts = urlsplit(link)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise LinkError("That doesn't look like a YouTube link.") from None

    query = parse_qs(parts.query)
    path = [piece for piece in parts.path.split("/") if piece]

    if host == "youtu.be":
        return _video(path[0] if path else "")
    if host not in YOUTUBE_HOSTS:
        raise LinkError("That doesn't look like a YouTube link.")
    if "v" in query:
        return _video(query["v"][0])
    if len(path) >= 2 and path[0] in {"shorts", "live", "embed"}:
        return _video(path[1])
    if "list" in query:
        return _playlist(query["list"][0])
    if len(path) == 2 and path[0] == "browse":
        # YouTube Music's own address for an album, or for a playlist.
        if path[1].startswith("MPREb_"):
            return _playlist(path[1])
        if path[1].startswith("VL"):
            return _playlist(path[1][2:])
    return _video("")


def _video(found: str) -> Link:
    if not VIDEO_ID.fullmatch(found):
        raise LinkError("That link doesn't point to a YouTube video or playlist.")
    return Link("video", found)


def _playlist(found: str) -> Link:
    if not PLAYLIST_ID.fullmatch(found):
        raise LinkError("That link doesn't point to a YouTube video or playlist.")
    if found.startswith("RD"):
        raise LinkError("That's a YouTube mix, which never ends. Use a playlist or album.")
    return Link("playlist", found)
