"""Albums and playlists: the preview, the folder, the count and the zip.

A playlist saved as audio is treated as an album. Saved as video, it is a
folder of numbered videos.
"""

import logging
import re
import secrets
import subprocess
import threading
import time
import zipfile
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

import yt_dlp
from yt_dlp.networking import Request

from . import cookies, musicbrainz, names, store
from .config import DOWNLOADS
from .links import LinkError

log = logging.getLogger("uvicorn.error")

VARIOUS = "Various Artists"
COVER = "cover.jpg"

# YouTube Music only shows its pages to something that looks like a browser.
BROWSER = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    " (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
)

# How YouTube's playlists name videos that are gone.
GONE = {
    "[Private video]": "This video is private.",
    "[Deleted video]": "This video has been deleted.",
}
MUSIC_VIDEO = re.compile(
    r"\b(music video|official ((hd|hq|4k) )?video|videoclip)\b", re.IGNORECASE
)
ABSENT = "This isn't in YouTube's playlist."


# --- Preview ---------------------------------------------------------------


@dataclass
class Track:
    number: int
    video_id: str
    title: str
    artist: str
    duration: int | None
    problem: str | None
    music_video: bool = False  # its sound may differ from the album's


@dataclass
class Listing:
    """What YouTube says is in a playlist."""

    source: str  # the playlist's own name on YouTube
    title: str
    tracks: list[Track]
    total: int  # more than the tracks listed, if YouTube hides some
    is_album: bool  # one of YouTube Music's own
    info: dict
    page: str  # its YouTube Music page


@dataclass
class Preview:
    """What a link holds. Nothing is downloaded or saved yet."""

    source: str
    kind: str
    choice: str
    title: str
    artist: str
    year: str
    cover: bytes | None
    tracks: list[Track]
    total: int  # more than the tracks listed, if YouTube hides some
    matches: list[musicbrainz.Match] = field(default_factory=list)
    checks: int = 0  # how many were started; only the newest one counts
    # Which match supplies the details. None means YouTube does.
    chosen: int | None = None
    # YouTube's own details, kept while MusicBrainz's are used.
    original: "Preview | None" = None
    back: str = "/"  # the page it was opened from
    search: object = None  # the one on the Find page that it came from
    group: str = ""  # MusicBrainz's id for the album, if it was picked from a list
    late: bool = False  # the cover still has to be fetched, see cover_of()
    # What Find read. YouTube wasn't asked for the cover then, and for one of its
    # own albums not for the artist and year either.
    skimmed: Listing | None = None
    nameless: bool = False
    fetching: threading.Lock = field(default_factory=threading.Lock)
    token: str = field(default_factory=lambda: secrets.token_urlsafe(12))

    @property
    def available(self) -> int:
        return sum(not track.problem for track in self.tracks)

    @property
    def music_videos(self) -> int:
        return sum(track.music_video for track in self.tracks)

    @property
    def minutes(self) -> int:
        return round(sum(track.duration or 0 for track in self.tracks) / 60)


# The last few previews, waiting for Download to be pressed.
_previews: OrderedDict[str, Preview] = OrderedDict()


def preview(token: str) -> Preview | None:
    return _previews.get(token)


def listing(source: str, kind: str) -> Listing:
    """Reads a playlist's names and tracks, and nothing more."""
    is_album = source.startswith(("OLAK5uy_", "MPREb_"))
    if source.startswith("MPREb_"):
        address = f"https://music.youtube.com/browse/{source}"
    else:
        site = "music" if is_album else "www"
        address = f"https://{site}.youtube.com/playlist?list={source}"

    try:
        info = _ask_youtube(address, extract_flat="in_playlist")
        entries = [entry for entry in info.get("entries") or [] if entry]
    except yt_dlp.utils.YoutubeDLError as error:
        log.warning("Couldn't read playlist: %s", error)
        raise LinkError(_playlist_problem(error)) from None
    if not entries:
        raise LinkError("That playlist is empty.")

    tracks = [
        Track(
            number=number,
            video_id=entry["id"],
            title=entry.get("title") or "Untitled",
            artist=_artist(entry),
            duration=int(entry["duration"]) if entry.get("duration") else None,
            problem=GONE.get(entry.get("title")),
        )
        for number, entry in enumerate(entries, 1)
    ]
    playlist = info.get("id") or source
    page = _music_page(playlist) if kind == "audio" else ""
    title = info.get("title") or "Untitled"
    if is_album:
        title = re.sub(r"^(Album|Single|EP) - ", "", title)
    elif kind == "audio" and (maker := _artist_in_titles(tracks)):
        title = _fan_made(tracks, title, maker)
    if kind == "audio":
        _mark_music_videos(tracks, page)
    total = max(len(tracks), info.get("playlist_count") or 0)
    return Listing(playlist, title, tracks, total, is_album, info, page)


def read(source: str, kind: str, choice: str, held: Listing | None = None) -> Preview:
    """Reads a playlist from YouTube without downloading it.

    The listing is given if it was read already.
    """
    held = held or listing(source, kind)
    tracks = held.tracks
    artist, year = main_artist(tracks), ""
    if held.is_album:
        artist, year = _look_closer(tracks, artist)
    found = Preview(
        source=source,
        kind=kind,
        choice=choice,
        title=held.title,
        artist=artist,
        year=year,
        cover=_cover(held.info, held.page if held.is_album else "") if kind == "audio" else None,
        tracks=tracks,
        total=held.total,
    )
    log.info(
        "Playlist %s read: %s - %s, %s of %s tracks, %s unavailable, %s music videos",
        *(source, found.artist, found.title, len(tracks), found.total),
        sum(bool(track.problem) for track in tracks),
        found.music_videos,
    )
    return _keep(found)


def open_matched(held: Listing, choice: str, matches: list[musicbrainz.Match]) -> Preview:
    """A preview of what Find read and matched. Asks nobody anything."""
    found = Preview(
        source=held.source,
        kind="audio",
        choice=choice,
        title=held.title,
        artist=main_artist(held.tracks),
        year="",
        cover=None,
        tracks=held.tracks,
        total=held.total,
        matches=list(matches),
        skimmed=held,
        nameless=held.is_album,
    )
    use(found, 0)
    log.info("Opened %s as %s - %s, matched already", held.source, found.artist, found.title)
    return _keep(found)


def _keep(found: Preview) -> Preview:
    _previews[found.token] = found
    while len(_previews) > 20:
        _previews.popitem(last=False)
    return found


def check(found: Preview, title: str, artist: str, year: str) -> None:
    """Looks the album up on MusicBrainz, under the names as corrected.

    If it's there, MusicBrainz's details are used.
    """
    found.title, found.artist, found.year = title.strip() or found.title, artist.strip(), year
    found.checks += 1
    mine = found.checks

    def wanted() -> bool:
        return found.checks == mine

    start = time.monotonic()
    matches = musicbrainz.find(found.title, found.artist, found.tracks, wanted)
    if wanted():
        log.info(
            "MusicBrainz answered in %.0f s for %s - %s: %s",
            *(time.monotonic() - start, found.artist, found.title),
            ", ".join(
                f"{len(match.pairs)} of {len(match.edition.songs)} tracks"
                f" on release {match.edition.id}"
                for match in matches
            )
            or "no match",
        )
        found.matches = matches
        if matches:
            use(found, 0)


def skip_check(found: Preview) -> None:
    """Ends a running check, and leaves YouTube's details in place."""
    found.checks += 1
    if found.chosen is None:
        found.matches = []


def use(found: Preview, choice: int | None) -> None:
    """Takes the details from one of the matches, or from YouTube again.

    The cover comes later, so that nobody has to wait for it.
    """
    original = found.original or replace(found)
    if choice is None:
        if original.nameless:
            original.artist, original.year = _look_closer(original.tracks, original.artist)
            original.nameless = found.nameless = False
        details, tracks = original, original.tracks
    else:
        details = found.matches[choice].edition
        tracks = _in_album_order(found.matches[choice])
    found.title, found.artist, found.year = details.title, details.artist, details.year
    found.tracks, found.total = tracks, max(len(tracks), original.total)
    found.chosen, found.original = choice, None if choice is None else original
    found.cover = original.cover if choice is None else None
    found.late = found.cover is None


def cover_of(found: Preview) -> bytes | None:
    """The preview's cover, fetched the first time it's needed."""
    with found.fetching:
        if not found.late:
            return found.cover
        choice, original = found.chosen, found.original or found
        cover = None if choice is None else _musicbrainz_cover(found.matches[choice].edition)
        if not cover and original.skimmed and not original.cover:
            held = original.skimmed
            original.cover = _cover(held.info, held.page if held.is_album else "")
        cover = cover or original.cover
        if found.chosen == choice:  # and not switched meanwhile
            found.cover, found.late = cover, False
        return cover


def _in_album_order(match: musicbrainz.Match) -> list[Track]:
    """The edition's songs in order, then any that only the playlist has.

    Songs that the playlist lacks keep their place, so the album is never
    passed off as complete.
    """
    tracks = []
    for place, song in enumerate(match.edition.songs):
        if place in match.pairs:
            track = replace(
                match.tracks[match.pairs[place]], title=song.title, artist=song.artist
            )
        else:
            track = Track(0, "", song.title, song.artist, song.duration, ABSENT)
        tracks.append(track)
    return [
        replace(track, number=number)
        for number, track in enumerate(tracks + match.extra, 1)
    ]


def _musicbrainz_cover(edition: musicbrainz.Edition) -> bytes | None:
    picture = musicbrainz.cover(edition)
    try:
        return _square(picture) if picture else None
    except (OSError, subprocess.SubprocessError) as error:
        log.info("MusicBrainz cover not usable: %s", error)
        return None


def _artist_in_titles(tracks: list[Track]) -> str:
    """The artist, if most titles are written as "Artist - Title"."""
    starts = Counter(
        track.title.split(" - ")[0].strip() for track in tracks if " - " in track.title
    )
    artist, count = starts.most_common(1)[0] if starts else ("", 0)
    return artist if count >= 2 and count * 5 >= len(tracks) * 3 else ""


def _fan_made(tracks: list[Track], title: str, artist: str) -> str:
    """Tidies a playlist put together by a fan, and gives the album's title.

    YouTube names the fan as the artist, and the real one is in every title.
    """
    for track in tracks:
        start, dash, rest = track.title.partition(" - ")
        if dash and start.strip() == artist:
            track.title, track.artist = rest.strip() or track.title, artist
    album = re.sub(r"\s*[(\[]\s*(full )?album\s*[)\]]", "", title, flags=re.IGNORECASE)
    if album.casefold().startswith(f"{artist.casefold()} - "):
        album = album[len(artist) + 3 :]
    # "Rainfall album" is Rainfall, but "The Album" is a name.
    album = re.sub(r"(?<!^the)\s+(full )?album$", "", album.strip(), flags=re.IGNORECASE)
    return album.strip() or title


def main_artist(tracks: list[Track]) -> str:
    """The artist of at least half the tracks, or else Various Artists."""
    counts = Counter(track.artist for track in tracks if track.artist)
    if not counts:
        return ""
    artist, count = counts.most_common(1)[0]
    return artist if count * 2 >= counts.total() else VARIOUS


def _ask_youtube(address: str, **options) -> dict:
    borrowed = cookies.Borrowed()
    settings = {"quiet": True, "no_warnings": True, "logger": log, **options}
    if borrowed.file:
        settings["cookiefile"] = borrowed.file
    with yt_dlp.YoutubeDL(settings) as ydl:
        try:
            info = ydl.extract_info(address, download=False)
            if info.get("entries") is not None:
                info["entries"] = list(info["entries"])
            return info
        finally:
            borrowed.check_expired(ydl.cookiejar)


def _playlist_problem(error: Exception) -> str:
    text = str(error).lower()
    if any(sign in text for sign in ("private", "does not exist", "sign in", "404")):
        if cookies.status()["expired"]:
            return "That playlist needs you to be signed in, and your cookies have expired."
        if not cookies.status()["present"]:
            return "That playlist is private or doesn't exist. If it's yours, add your YouTube cookies in Settings."
        return "That playlist is private or doesn't exist."
    return "YouTube couldn't be read. Try again in a few minutes."


def _artist(entry: dict) -> str:
    name = entry.get("uploader") or entry.get("channel") or ""
    # "Release" is only YouTube's stand-in when it has no artist to name.
    return "" if name == "Release - Topic" else name.removesuffix(" - Topic")


def _look_closer(tracks: list[Track], artist: str) -> tuple[str, str]:
    """The album's artist and year, from its tracks' own pages.

    Only those give the year. One track is enough, unless the artist is still
    unknown: then two are compared.
    """
    year, artists = "", []
    for track in [track for track in tracks if not track.problem][:2]:
        try:
            info = _ask_youtube(f"https://www.youtube.com/watch?v={track.video_id}")
        except yt_dlp.utils.YoutubeDLError:
            continue
        year = year or str(info.get("release_year") or "")
        artists += (info.get("artists") or [])[:1]
        if year and artist:
            break
    if not artist and artists:
        artist = artists[0] if len(set(artists)) == 1 else VARIOUS
    return artist, year


def _music_page(playlist: str) -> str:
    """The playlist's YouTube Music page, or nothing if it has none."""
    address = f"https://music.youtube.com/playlist?list={playlist}"
    with yt_dlp.YoutubeDL({"quiet": True, "logger": log}) as ydl:
        try:
            request = Request(address, headers={"User-Agent": BROWSER})
            page = ydl.urlopen(request).read().decode(errors="ignore")
        except Exception as error:
            log.info("No YouTube Music page: %s", error)
            return ""
    # Parts of the page write signs such as " as \x22.
    return re.sub(r"\\x([0-9a-f]{2})", lambda code: chr(int(code[1], 16)), page)


def _mark_music_videos(tracks: list[Track], page: str) -> None:
    """Finds the music videos: YouTube Music labels them, or else the title does."""
    labels = dict(
        re.findall(
            r'"videoId":"([\w-]{11})"(?:(?!"videoId").){0,400}?'
            r'"musicVideoType":"MUSIC_VIDEO_TYPE_(\w+)"',
            page,
        )
    )
    for track in tracks:
        label = labels.get(track.video_id)
        track.music_video = (
            label == "OMV" if label else bool(MUSIC_VIDEO.search(track.title))
        )


def _cover(info: dict, page: str) -> bytes | None:
    """The best square cover that YouTube really has."""
    pictures = sorted(
        info.get("thumbnails") or [],
        key=lambda picture: picture.get("width") or 0,
        reverse=True,
    )
    addresses = [picture["url"] for picture in pictures]
    with yt_dlp.YoutubeDL({"quiet": True, "logger": log}) as ydl:
        # The largest one is only named on the album's YouTube Music page.
        found = re.search(
            r"https://(?:yt3|lh3)\.googleusercontent\.com/[\w-]+=w\d+-h\d+", page
        )
        if found:
            addresses.insert(0, re.sub(r"=w.*", "=w1200-h1200-l90-rj", found[0]))
        # YouTube sometimes lists pictures that don't exist, so try in turn.
        for address in addresses:
            try:
                return _square(ydl.urlopen(address).read())
            except Exception as error:
                log.info("Cover not usable: %s", error)
    return None


def _square(picture: bytes) -> bytes:
    """Cuts a square from the middle, no larger than 1200, as a JPEG."""
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-frames:v", "1"]
        + ["-vf", "crop='min(iw,ih)':'min(iw,ih)',scale='min(1200,iw)':-1"]
        + ["-q:v", "2", "-f", "mjpeg", "pipe:1"],
        input=picture,
        capture_output=True,
        check=True,
        timeout=60,
    ).stdout


# --- Adding to the queue ---------------------------------------------------


def add(found: Preview, title: str, artist: str, year: str) -> int:
    """Puts every track in the queue, under the names the user settled on."""
    title = title.strip() or found.title
    if found.kind == "audio":
        artist = artist.strip() or VARIOUS
        year = year.strip()
        if year and not re.fullmatch(r"\d{4}", year):
            raise LinkError("The year should be four digits, or empty.")
        folder = Path("Audio", names.safe(artist), names.safe(title))
    else:
        artist = year = ""
        folder = Path("Video", names.safe(title))

    cover = cover_of(found)
    folder = free_folder(folder)
    if cover:
        (DOWNLOADS / folder).mkdir(parents=True)
        (DOWNLOADS / folder / COVER).write_bytes(cover)
    album = store.add_album(
        source=found.source,
        kind=found.kind,
        choice=found.choice,
        title=title,
        artist=artist,
        year=year,
        folder=folder,
        release="" if found.chosen is None else found.matches[found.chosen].edition.id,
        album_group=found.group
        or ("" if found.chosen is None else found.matches[found.chosen].edition.group),
        total=found.total,
        tracks=found.tracks,
    )
    _previews.pop(found.token, None)
    log.info(
        "Album %s added with %s's details: %s, %s tracks",
        *(album, "YouTube" if found.chosen is None else "MusicBrainz"),
        *(folder, found.total),
    )
    return album


def free_folder(folder: Path) -> str:
    taken = store.album_folders()
    wanted, number = folder, 2
    while str(folder) in taken or (DOWNLOADS / folder).exists():
        folder = wanted.with_name(f"{wanted.name} ({number})")
        number += 1
    return str(folder)


# --- The album as it stands ------------------------------------------------


class Album:
    """An album and its tracks. Every count on the pages comes from here."""

    def __init__(self, row, tracks):
        self.row = row
        self.tracks = tracks
        self.done = [track for track in tracks if track["status"] == "done"]
        self.pending = [
            track for track in tracks if track["status"] in ("waiting", "working")
        ]
        self.missing = [
            track for track in tracks if track["status"] in ("failed", "stopped")
        ]
        self.hidden = row["total"] - len(tracks)  # never shown to us by YouTube
        self.complete = len(self.done) == row["total"]
        self.size = sum(track["size"] for track in self.done)

    def __getattr__(self, name):
        try:
            return self.__dict__["row"][name]
        except (IndexError, KeyError):
            raise AttributeError(name) from None

    @property
    def retryable(self) -> bool:
        """Whether YouTube has anything more to give."""
        return any(track["video_id"] for track in self.missing)

    @property
    def working(self) -> bool:
        """Whether one of its tracks is being downloaded right now."""
        return any(track["status"] == "working" for track in self.pending)

    @property
    def stopped(self) -> bool:
        return any(track["status"] == "stopped" for track in self.tracks)

    @property
    def noun(self) -> str:
        noun = "track" if self.kind == "audio" else "video"
        return noun if self.total == 1 else f"{noun}s"

    @property
    def count(self) -> str:
        return f"{len(self.done)} of {self.total} {self.noun}"

    @property
    def where(self) -> str:
        """What has become of it, in a few words. Empty if there is nothing of it."""
        if self.working:
            return "Downloading…"
        if self.pending:
            return "In the queue"
        if not self.done:
            return ""
        return "In the Loft" if self.complete else f"In the Loft, {self.count}"

    @property
    def full_name(self) -> str:
        return f"{self.artist} - {self.title}" if self.artist else self.title

    @property
    def cover(self) -> Path | None:
        path = DOWNLOADS / self.folder / COVER
        return path if path.is_file() else None

    def percent(self, progress) -> int:
        """How far along, counting the track being downloaded now."""
        share = len(self.done)
        for track in self.pending:
            now = progress(track["id"])
            share += (now.percent or 0) / 100 if now else 0
        return min(99, int(share * 100 / (len(self.done) + len(self.pending) or 1)))


def get(album_id: int) -> Album | None:
    row = store.get_album(album_id)
    return Album(row, store.album_tracks(album_id)) if row else None


def every() -> list[Album]:
    """All albums, newest first."""
    tracks: dict[int, list] = {}
    for track in store.all_album_tracks():
        tracks.setdefault(track["album_id"], []).append(track)
    return [Album(row, tracks.get(row["id"], [])) for row in store.albums()]


def unfinished() -> list[Album]:
    """Albums for the Download page."""
    return [
        album
        for album in every()
        if album.pending or not (album.complete or album.dismissed)
    ]


def finished() -> list[Album]:
    """Albums for the Loft: something to play, and nothing still to come."""
    return [album for album in every() if album.done and not album.pending]


def final_check(album_id: int) -> None:
    """Once nothing is left to download, checks every file is really there."""
    album = get(album_id)
    if album and not album.pending:
        for track in album.done:
            path = DOWNLOADS / track["path"]
            if not path.is_file() or path.stat().st_size != track["size"]:
                log.warning("Download %s is no longer complete on disk", track["id"])
                store.set_lost(track["id"])


# --- Files -----------------------------------------------------------------


def delete(album: Album) -> None:
    """Erases the album for good. The Trash keeps those with finished files."""
    store.remove_album(album.id)
    for track in album.done:
        (DOWNLOADS / track["path"]).unlink(missing_ok=True)
    folder = DOWNLOADS / album.folder
    (folder / COVER).unlink(missing_ok=True)
    tidy(folder)


def tidy(folder: Path) -> None:
    """Removes an empty album folder, and its artist's folder if now empty."""
    while folder != DOWNLOADS and folder.parent != DOWNLOADS:
        try:
            folder.rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            return  # something else is in there
        folder = folder.parent


def zip_name(album: Album) -> str:
    name = names.safe(album.full_name)
    return f"{name}.zip" if album.complete else f"{name} - incomplete.zip"


def files(album: Album, folder: str) -> list[tuple[Path, str]]:
    """The album's files, each with its place in a zip."""
    paths = [DOWNLOADS / track["path"] for track in album.done]
    if album.cover:
        paths.append(album.cover)
    return [(path, f"{folder}/{path.name}") for path in paths]


def zipped(files: list[tuple[Path, str]]) -> Iterator[bytes]:
    """A zip of these files, made while it is sent, however large."""
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as bundle:
        for path, place in files:
            if not path.is_file():
                continue
            entry = zipfile.ZipInfo.from_file(path, place)
            with path.open("rb") as source, bundle.open(entry, "w") as target:
                while piece := source.read(1 << 20):
                    target.write(piece)
                    yield sink.take()
    yield sink.take()


class _Sink:
    """Catches what the zip writer produces, so it can be passed on."""

    def __init__(self):
        self._pieces: list[bytes] = []

    def write(self, piece) -> int:
        self._pieces.append(bytes(piece))
        return len(piece)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        taken, self._pieces = b"".join(self._pieces), []
        return taken
