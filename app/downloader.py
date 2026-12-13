"""Runs yt-dlp, one download at a time, in the background."""

import logging
import shutil
import threading
import time
from pathlib import Path

import yt_dlp

from . import albums, cookies, names, store, tags, trash, updates
from .config import DOWNLOADS, UNFINISHED
from .progress import Progress

log = logging.getLogger("uvicorn.error")

# The queue itself is the list of waiting records. This wakes the worker up.
_wake = threading.Event()

# What the worker is doing now, if anything. The lock keeps Stop and the worker
# from tripping over each other.
_lock = threading.Lock()
_current: "Job | None" = None

QUALITIES = [144, 240, 360, 480, 720, 1080, 1440, 2160, 4320]

FOLDERS = {"audio": "Audio", "video": "Video"}

# Problems that signing in could solve: what yt-dlp's error contains, what to
# say without cookies, and what to say when the account still isn't enough.
SIGN_IN_ERRORS = [
    (
        "private video",
        "This video is private. If your account can see it, add your YouTube cookies in Settings.",
        "This video is private, and your YouTube account can't see it.",
    ),
    (
        "not a bot",
        "YouTube wants proof that you're signed in. Add your YouTube cookies in Settings.",
        "YouTube is asking for extra proof that you're a person. Try again later.",
    ),
    (
        "confirm your age",
        "This video is age-restricted. Add your YouTube cookies in Settings.",
        "This video is age-restricted, and your YouTube account can't open it.",
    ),
]

# What yt-dlp's error contains, and what to tell the user instead.
FRIENDLY_ERRORS = [
    ("members-only", "This video is for channel members only."),
    ("available to this channel's members", "This video is for channel members only."),
    ("premieres in", "This video hasn't been released yet."),
    ("live event will begin", "This live stream hasn't started yet."),
    ("in your country", "This video is blocked in your country."),
    ("no space left", "The server's disk is full."),
    ("quota exceeded", "The server's disk is full."),
    ("has been removed", "This video has been removed."),
    ("unavailable", "This video is unavailable."),
    ("not available", "This video is unavailable."),
    ("unable to download", "YouTube couldn't be reached. Try again in a few minutes."),
]


class Skipped(Exception):
    """The video can't be downloaded. The message is shown to the user."""


class Stopped(yt_dlp.utils.DownloadCancelled):
    """The user pressed Stop."""


class Job:
    """One download in progress."""

    def __init__(self, row):
        self.row = row
        self.id = row["id"]
        self.progress = Progress()
        self.stopped = threading.Event()
        self.cookies = cookies.Borrowed()
        self.cookies_expired = False

    def check(self) -> None:
        if self.stopped.is_set():
            raise Stopped


def prepare() -> None:
    """Clears half-finished files and starts the worker.

    There is a single worker, so downloads take turns and stay gentle on
    YouTube.
    """
    shutil.rmtree(UNFINISHED, ignore_errors=True)
    UNFINISHED.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_work, name="downloads", daemon=True).start()


def wake() -> None:
    """Tells the worker there is something new to download."""
    _wake.set()


def stop(download_id: int) -> None:
    with _lock:
        store.set_stopped(download_id)
        if _current and _current.id == download_id:
            _current.stopped.set()


def stop_album(album_id: int) -> None:
    with _lock:
        for track in store.album_tracks(album_id):
            store.set_stopped(track["id"])
        if _current and _current.row["album_id"] == album_id:
            _current.stopped.set()


def progress(download_id: int) -> Progress | None:
    job = _current
    return job.progress if job and job.id == download_id else None


def pending(item) -> list:
    """What is still to come of an album, or of a single download."""
    if isinstance(item, albums.Album):
        return item.pending
    return [item] if item["status"] in ("waiting", "working") else []


def listed() -> list:
    """Everything unfinished, the way the Download page shows it.

    First what is downloading now, then what is waiting, in the order it will
    be downloaded. Below those, what stopped or failed, newest first.
    """

    def place(item) -> tuple:
        if queue := pending(item):
            working = any(row["status"] == "working" for row in queue)
            return (0 if working else 1, min(row["id"] for row in queue))
        newest = item.tracks[-1]["id"] if isinstance(item, albums.Album) else item["id"]
        return (2, -newest)

    return sorted([*store.unfinished(), *albums.unfinished()], key=place)


def options(kind: str, choice: str, folder: Path) -> dict:
    """The yt-dlp settings for one download."""
    chosen = {
        "outtmpl": str(folder / "%(title).180B.%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": True,
        "noprogress": True,
        "quiet": True,
        "logger": log,
        "postprocessors": [],
    }
    if kind == "audio":
        # YouTube's own M4A is kept exactly as it is; only MP3 is converted.
        chosen["format"] = (
            "bestaudio[ext=m4a]/bestaudio/best" if choice == "m4a" else "bestaudio/best"
        )
        chosen["postprocessors"].append(
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": choice,
                "preferredquality": "0",
            }
        )
    else:
        chosen["format"] = "bestvideo*+bestaudio/best"
        if choice == "best":
            # The best picture, whatever can play it. VP9 comes before AV1:
            # YouTube gives it more data, and more computers play it smoothly.
            chosen["format_sort"] = ["lang", "res", "fps", "vcodec:vp9.2"]
        else:
            # "res:1080" means 1080p, or else the next best below it. Among
            # equals, prefer H.264 and AAC, which play almost everywhere.
            chosen["format_sort"] = [
                "lang", f"res:{choice}", "fps", "vcodec:h264", "acodec:aac"
            ]
        chosen["merge_output_format"] = "mp4"
        chosen["postprocessors"].append(
            {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}
        )
    chosen["postprocessors"].append({"key": "FFmpegMetadata"})
    return chosen


def quality_name(width: int | None, height: int | None) -> str | None:
    """The name YouTube would give this picture size, such as 1080p."""
    if not width or not height:
        return None
    # Upright videos are measured on their side; wide films by their width.
    short, long = sorted((width, height))
    size = max(short, long * 9 / 16)
    return f"{min(QUALITIES, key=lambda quality: abs(quality - size))}p"


def friendly_error(error: Exception, job: Job) -> str:
    text = str(error).lower().replace("’", "'")
    for sign, without_cookies, with_cookies in SIGN_IN_ERRORS:
        if sign in text:
            if job.cookies_expired:
                return "This video needs you to be signed in. Retry it once your cookies are fresh."
            return with_cookies if job.cookies.file else without_cookies
    for sign, message in FRIENDLY_ERRORS:
        if sign in text:
            return message
    return "The download didn't work."


def _work() -> None:
    global _current
    while True:
        _wake.clear()
        if updates.due():
            # Between two downloads. What is still waiting carries on afterwards.
            updates.restart()
            return
        _make_room()
        try:
            with _lock:
                row = store.take_next()
                _current = Job(row) if row else None
            if _current:
                _run(_current)
                continue
        except Exception:
            # Never let one surprise end the queue for good.
            log.exception("The download queue hit a problem")
        _wake.wait(timeout=30)


def _make_room() -> None:
    try:
        trash.thin()
    except Exception:
        # Trouble with the Trash must never hold up the queue.
        log.exception("The Trash couldn't be checked")


def _run(job: Job) -> None:
    folder = UNFINISHED / str(job.id)
    problem = None
    row, start = job.row, time.monotonic()
    log.info(
        "Download %s started: %s %s, video %s%s",
        *(job.id, row["kind"], row["choice"], row["video_id"]),
        f", album {row['album_id']}" if row["album_id"] else "",
    )
    try:
        folder.mkdir(parents=True, exist_ok=True)
        finished = _download(job, folder)
        size = finished.stat().st_size
        path = str(finished.relative_to(DOWNLOADS))
        if store.set_done(job.id, path, size):
            seconds = time.monotonic() - start
            log.info("Download %s finished in %.0f s: %s, %s bytes", job.id, seconds, path, size)
        else:
            # Stop or Delete was pressed at the very last moment.
            finished.unlink()
            if job.row["album_id"]:
                albums.tidy(finished.parent)
    except Stopped:
        log.info("Download %s stopped", job.id)
    except Skipped as reason:
        problem = str(reason)
    except Exception as error:
        log.exception("Download %s hit a problem", job.id)
        problem = friendly_error(error, job)

    # Clear up first: on a full disk, this makes the room to record the problem.
    shutil.rmtree(folder, ignore_errors=True)
    if problem:
        log.warning("Download %s failed: %s", job.id, problem)
        store.set_failed(job.id, problem)
    if job.row["album_id"]:
        albums.final_check(job.row["album_id"])


def _download(job: Job, folder: Path) -> Path:
    row = job.row
    album = albums.get(row["album_id"]) if row["album_id"] else None
    skipped = []

    def look_first(info, *, incomplete=False):
        # yt-dlp calls this once it knows the video, before downloading it.
        job.check()
        # An album's tracks keep the names from its preview, except those that
        # had no real name because they were unavailable at the time.
        if info.get("title") and (not album or row["title"] in albums.GONE):
            store.set_title(job.id, info["title"])
        if info.get("is_live"):
            skipped.append("This is a live stream. Try again once it has ended.")
            return skipped[-1]
        job.progress.expect(info.get("requested_formats") or [info])
        return None

    def while_downloading(update):
        job.check()
        job.progress.update(update)

    def while_finishing(_):
        job.check()
        job.progress.finishing = True

    settings = options(row["kind"], row["choice"], folder)
    settings["match_filter"] = look_first
    settings["progress_hooks"] = [while_downloading]
    settings["postprocessor_hooks"] = [while_finishing]
    if album:
        # A short breath between tracks, to stay gentle on YouTube.
        settings["sleep_interval"], settings["max_sleep_interval"] = 1, 3
    if job.cookies.file:
        settings["cookiefile"] = job.cookies.file
    with yt_dlp.YoutubeDL(settings) as ydl:
        try:
            info = ydl.extract_info(
                f"https://www.youtube.com/watch?v={row['video_id']}"
            )
        finally:
            job.cookies_expired = job.cookies.check_expired(ydl.cookiejar)

    if skipped:
        raise Skipped(skipped[0])
    job.check()

    if row["kind"] == "video":
        store.set_quality(job.id, quality_name(info.get("width"), info.get("height")))

    made = Path(info["requested_downloads"][0]["filepath"])
    if album:
        return _file_in_album(album, store.get(job.id) or row, made, info)
    library = DOWNLOADS / FOLDERS[row["kind"]]
    library.mkdir(parents=True, exist_ok=True)
    return made.rename(names.free_path(library, made.name))


def _file_in_album(album: albums.Album, track, made: Path, info: dict) -> Path:
    """Tags a finished track, then numbers it and puts it in its folder."""
    if album.kind == "audio":
        artist = track["artist"] or album.artist
        if not album.release:  # YouTube's own page names every artist on a track
            artist = ", ".join(info.get("artists") or []) or artist
        tags.write(
            made,
            title=track["title"],
            artist=artist,
            album=album.title,
            album_artist=album.artist,
            number=track["number"],
            total=album.total,
            year=album.year,
            cover=album.cover.read_bytes() if album.cover else None,
        )
    digits = max(2, len(str(album.total)))
    name = f"{track['number']:0{digits}} - {names.safe(track['title'])}{made.suffix}"
    folder = DOWNLOADS / album.folder
    folder.mkdir(parents=True, exist_ok=True)
    return made.rename(names.free_path(folder, name))
