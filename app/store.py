"""Hayloft's records: one row per download, kept in a single SQLite file."""

import json
import sqlite3
from contextlib import contextmanager

from .config import DATABASE

SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id   TEXT NOT NULL,
    kind       TEXT NOT NULL,                    -- audio or video
    choice     TEXT NOT NULL,                    -- m4a, mp3, best, 1080 or 720
    status     TEXT NOT NULL DEFAULT 'waiting',  -- or working, done, failed, stopped
    title      TEXT,
    path       TEXT,                             -- inside the downloads folder
    size       INTEGER,
    error      TEXT,
    quality    TEXT,                             -- what a video really came in
    album_id   INTEGER,                          -- empty for a single download
    number     INTEGER,                          -- its place in the album
    artist     TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT
)
"""

# Albums, and playlists too. Their tracks are ordinary downloads.
ALBUMS = """
CREATE TABLE IF NOT EXISTS albums (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    source     TEXT NOT NULL,                    -- YouTube's id for it
    kind       TEXT NOT NULL,
    choice     TEXT NOT NULL,
    title      TEXT NOT NULL,
    artist     TEXT NOT NULL,
    year       TEXT NOT NULL,
    folder     TEXT NOT NULL,                    -- inside the downloads folder
    total      INTEGER NOT NULL,                 -- how many tracks it should have
    dismissed  INTEGER NOT NULL DEFAULT 0,       -- hidden from the Download page
    release    TEXT NOT NULL DEFAULT '',         -- MusicBrainz's id, if its details are used
    album_group TEXT NOT NULL DEFAULT '',        -- its id for the album, whatever the edition
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

# Deleted things, taken out of the tables above. Each holds its records as JSON,
# so they can be put back exactly as they were.
TRASH = """
CREATE TABLE IF NOT EXISTS trash (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    album      TEXT,                             -- empty for a single download
    downloads  TEXT NOT NULL,
    deleted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
)
"""

# Bands followed on the Following page, by MusicBrainz's id for them.
BANDS = """
CREATE TABLE IF NOT EXISTS bands (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    about       TEXT NOT NULL,                   -- MusicBrainz's description
    followed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    checked_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
)
"""

# Their studio albums, as far as Hayloft knows them.
BAND_ALBUMS = """
CREATE TABLE IF NOT EXISTS band_albums (
    band       TEXT NOT NULL,
    id         TEXT NOT NULL,                    -- MusicBrainz's id for the album
    title      TEXT NOT NULL,
    date       TEXT NOT NULL,                    -- first released: 2011, 2011-03 or 2011-03-14
    state      TEXT NOT NULL DEFAULT 'known',    -- or held, or new
    PRIMARY KEY (band, id)
)
"""

# Bands unfollowed on purpose, so downloading one of their albums won't follow them again.
UNFOLLOWED = "CREATE TABLE IF NOT EXISTS unfollowed (id TEXT PRIMARY KEY)"

SETTINGS = "CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT)"


@contextmanager
def _connect():
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def prepare() -> bool:
    """Gets the records ready. Says whether this is a new install."""
    new = not DATABASE.exists()
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as db:
        db.execute(SCHEMA)
        db.execute(ALBUMS)
        db.execute(TRASH)
        db.execute(BANDS)
        db.execute(BAND_ALBUMS)
        db.execute(UNFOLLOWED)
        db.execute(SETTINGS)
        # Records made before these columns existed need them added.
        columns = {row["name"] for row in db.execute("PRAGMA table_info(downloads)")}
        for name, kind in [
            ("quality", "TEXT"),
            ("album_id", "INTEGER"),
            ("number", "INTEGER"),
            ("artist", "TEXT"),
            ("finished_at", "TEXT"),
        ]:
            if name not in columns:
                db.execute(f"ALTER TABLE downloads ADD COLUMN {name} {kind}")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(albums)")}
        for name in ("release", "album_group"):
            if name not in columns:
                db.execute(f"ALTER TABLE albums ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
        # Anything cut off by a restart goes back in the queue.
        db.execute("UPDATE downloads SET status = 'waiting' WHERE status = 'working'")
    return new


def get_setting(name: str) -> str | None:
    with _connect() as db:
        row = db.execute(
            "SELECT value FROM settings WHERE name = ?", (name,)
        ).fetchone()
        return row["value"] if row else None


def set_setting(name: str, value: str | None) -> None:
    with _connect() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value))


def add(video_id: str, kind: str, choice: str) -> int:
    with _connect() as db:
        return db.execute(
            "INSERT INTO downloads (video_id, kind, choice) VALUES (?, ?, ?)",
            (video_id, kind, choice),
        ).lastrowid


def get(download_id: int) -> sqlite3.Row | None:
    with _connect() as db:
        return db.execute(
            "SELECT * FROM downloads WHERE id = ?", (download_id,)
        ).fetchone()


def idle() -> bool:
    """Whether nothing is downloading or waiting to."""
    with _connect() as db:
        return not db.execute(
            "SELECT 1 FROM downloads WHERE status IN ('waiting', 'working') LIMIT 1"
        ).fetchone()


def unfinished() -> list[sqlite3.Row]:
    """Single downloads for the Download page, newest first."""
    with _connect() as db:
        return db.execute(
            "SELECT * FROM downloads WHERE status != 'done' AND album_id IS NULL"
            " ORDER BY id DESC"
        ).fetchall()


def library() -> list[sqlite3.Row]:
    """Single downloads that succeeded, newest first."""
    with _connect() as db:
        return db.execute(
            "SELECT * FROM downloads WHERE status = 'done' AND album_id IS NULL"
            " ORDER BY id DESC"
        ).fetchall()


def remove(download_id: int) -> None:
    """Forgets a download. One still in the queue must be stopped first."""
    with _connect() as db:
        db.execute(
            "DELETE FROM downloads"
            " WHERE id = ? AND status IN ('done', 'failed', 'stopped')",
            (download_id,),
        )


def take_next() -> sqlite3.Row | None:
    """Marks the oldest waiting download as working, and returns it."""
    with _connect() as db:
        return db.execute(
            "UPDATE downloads SET status = 'working' WHERE id ="
            " (SELECT MIN(id) FROM downloads WHERE status = 'waiting') RETURNING *"
        ).fetchone()


def set_stopped(download_id: int) -> None:
    with _connect() as db:
        db.execute(
            "UPDATE downloads SET status = 'stopped'"
            " WHERE id = ? AND status IN ('waiting', 'working')",
            (download_id,),
        )


def retry(download_id: int) -> None:
    with _connect() as db:
        db.execute(
            "UPDATE downloads SET status = 'waiting', error = NULL, quality = NULL"
            " WHERE id = ? AND status IN ('failed', 'stopped')",
            (download_id,),
        )


def set_title(download_id: int, title: str) -> None:
    with _connect() as db:
        db.execute(
            "UPDATE downloads SET title = ? WHERE id = ?", (title, download_id)
        )


def set_quality(download_id: int, quality: str | None) -> None:
    with _connect() as db:
        db.execute(
            "UPDATE downloads SET quality = ? WHERE id = ?", (quality, download_id)
        )


# The two below only touch a download that is still working, so a late result
# can't overwrite a Stop.


def set_done(download_id: int, path: str, size: int) -> bool:
    with _connect() as db:
        return bool(
            db.execute(
                "UPDATE downloads SET status = 'done', path = ?, size = ?,"
                " finished_at = CURRENT_TIMESTAMP"
                " WHERE id = ? AND status = 'working'",
                (path, size, download_id),
            ).rowcount
        )


def set_failed(download_id: int, error: str) -> None:
    with _connect() as db:
        db.execute(
            "UPDATE downloads SET status = 'failed', error = ?"
            " WHERE id = ? AND status = 'working'",
            (error, download_id),
        )


def set_lost(download_id: int) -> None:
    """For a finished file that turns out not to be there."""
    with _connect() as db:
        db.execute(
            "UPDATE downloads SET status = 'failed', error = 'The file is missing.'"
            " WHERE id = ? AND status = 'done'",
            (download_id,),
        )


# Albums


def add_album(*, tracks: list, **details) -> int:
    """Records an album and queues its tracks, all together or not at all."""
    names = ", ".join(details)
    marks = ", ".join("?" * len(details))
    with _connect() as db:
        album = db.execute(
            f"INSERT INTO albums ({names}) VALUES ({marks})", tuple(details.values())
        ).lastrowid
        db.executemany(
            "INSERT INTO downloads (video_id, kind, choice, status, error, title,"
            " artist, album_id, number) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    track.video_id,
                    details["kind"],
                    details["choice"],
                    "failed" if track.problem else "waiting",
                    track.problem,
                    track.title,
                    track.artist,
                    album,
                    track.number,
                )
                for track in tracks
            ],
        )
        return album


def albums() -> list[sqlite3.Row]:
    with _connect() as db:
        return db.execute("SELECT * FROM albums ORDER BY id DESC").fetchall()


def get_album(album_id: int) -> sqlite3.Row | None:
    with _connect() as db:
        return db.execute("SELECT * FROM albums WHERE id = ?", (album_id,)).fetchone()


def album_folders() -> set[str]:
    with _connect() as db:
        return {row["folder"] for row in db.execute("SELECT folder FROM albums")}


def album_tracks(album_id: int) -> list[sqlite3.Row]:
    with _connect() as db:
        return db.execute(
            "SELECT * FROM downloads WHERE album_id = ? ORDER BY number", (album_id,)
        ).fetchall()


def all_album_tracks() -> list[sqlite3.Row]:
    with _connect() as db:
        return db.execute(
            "SELECT * FROM downloads WHERE album_id IS NOT NULL ORDER BY number"
        ).fetchall()


def retry_album(album_id: int) -> None:
    with _connect() as db:
        db.execute("UPDATE albums SET dismissed = 0 WHERE id = ?", (album_id,))
        db.execute(
            "UPDATE downloads SET status = 'waiting', error = NULL, quality = NULL"
            " WHERE album_id = ? AND status IN ('failed', 'stopped')"
            " AND video_id != ''",  # songs that YouTube's playlist doesn't have
            (album_id,),
        )


def dismiss_album(album_id: int) -> None:
    with _connect() as db:
        db.execute("UPDATE albums SET dismissed = 1 WHERE id = ?", (album_id,))


def remove_album(album_id: int) -> None:
    with _connect() as db:
        db.execute("DELETE FROM downloads WHERE album_id = ?", (album_id,))
        db.execute("DELETE FROM albums WHERE id = ?", (album_id,))


# The Trash


def move_to_trash(
    *, download_id: int | None = None, album_id: int | None = None
) -> int | None:
    """Moves a finished download, or an album with its tracks, to the Trash."""
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        album = None
        if album_id is not None:
            album = db.execute(
                "SELECT * FROM albums WHERE id = ?", (album_id,)
            ).fetchone()
            downloads = db.execute(
                "SELECT * FROM downloads WHERE album_id = ? ORDER BY number",
                (album_id,),
            ).fetchall()
        else:
            downloads = db.execute(
                "SELECT * FROM downloads WHERE id = ? AND status = 'done'",
                (download_id,),
            ).fetchall()
        if not downloads:
            return None
        db.executemany(
            "DELETE FROM downloads WHERE id = ?", [(row["id"],) for row in downloads]
        )
        db.execute("DELETE FROM albums WHERE id = ?", (album_id,))
        return db.execute(
            "INSERT INTO trash (album, downloads) VALUES (?, ?)",
            (
                json.dumps(dict(album)) if album else None,
                json.dumps([dict(row) for row in downloads]),
            ),
        ).lastrowid


def trash() -> list[sqlite3.Row]:
    """Newest first."""
    with _connect() as db:
        return db.execute("SELECT * FROM trash ORDER BY id DESC").fetchall()


def take_from_trash(entry_id: int, album: dict | None, downloads: list[dict]) -> None:
    """Puts the records back where they came from, all together or not at all."""
    with _connect() as db:
        db.execute("DELETE FROM trash WHERE id = ?", (entry_id,))
        rows = [("downloads", download) for download in downloads]
        if album:
            rows.append(("albums", album))
        for table, row in rows:
            marks = ", ".join("?" * len(row))
            db.execute(
                f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})",
                tuple(row.values()),
            )


def forget_trash(entry_id: int) -> None:
    with _connect() as db:
        db.execute("DELETE FROM trash WHERE id = ?", (entry_id,))


# Following


def follow(band: dict, albums: list[dict]) -> None:
    """Records a band and the albums it has now, all together or not at all."""
    with _connect() as db:
        db.execute("DELETE FROM band_albums WHERE band = ?", (band["id"],))
        db.execute("DELETE FROM unfollowed WHERE id = ?", (band["id"],))
        db.execute(
            "INSERT OR REPLACE INTO bands (id, name, about) VALUES (?, ?, ?)",
            (band["id"], band["name"], band["about"]),
        )
        db.executemany(
            "INSERT OR REPLACE INTO band_albums (band, id, title, date, state)"
            " VALUES (?, ?, ?, ?, ?)",
            [(band["id"], album["id"], album["title"], album["date"], album["state"])
             for album in albums],
        )


def unfollow(band_id: str) -> None:
    with _connect() as db:
        db.execute("DELETE FROM band_albums WHERE band = ?", (band_id,))
        db.execute("DELETE FROM bands WHERE id = ?", (band_id,))
        db.execute("INSERT OR IGNORE INTO unfollowed VALUES (?)", (band_id,))


def unfollowed() -> set[str]:
    with _connect() as db:
        return {row["id"] for row in db.execute("SELECT id FROM unfollowed")}


def bands() -> list[sqlite3.Row]:
    with _connect() as db:
        return db.execute("SELECT * FROM bands").fetchall()


def band_albums() -> list[sqlite3.Row]:
    with _connect() as db:
        return db.execute("SELECT * FROM band_albums").fetchall()


def keep_album(band_id: str, album: dict, replacing: str = "") -> None:
    """Records an album of a band, or updates it. replacing: an id it takes over."""
    with _connect() as db:
        if replacing:
            db.execute("DELETE FROM band_albums WHERE band = ? AND id = ?", (band_id, replacing))
        db.execute(
            "INSERT OR REPLACE INTO band_albums (band, id, title, date, state)"
            " VALUES (?, ?, ?, ?, ?)",
            (band_id, album["id"], album["title"], album["date"], album["state"]),
        )


def set_album_state(band_id: str, album_id: str, state: str) -> None:
    with _connect() as db:
        db.execute(
            "UPDATE band_albums SET state = ? WHERE band = ? AND id = ?",
            (state, band_id, album_id),
        )


def band_checked(band_id: str) -> None:
    with _connect() as db:
        db.execute(
            "UPDATE bands SET checked_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?",
            (band_id,),
        )


def new_albums() -> list[sqlite3.Row]:
    """The notifications, with the band's name."""
    with _connect() as db:
        return db.execute(
            "SELECT band_albums.*, bands.name AS band_name FROM band_albums"
            " JOIN bands ON bands.id = band_albums.band WHERE state = 'new'"
        ).fetchall()


def count_new_albums() -> int:
    with _connect() as db:
        return db.execute(
            "SELECT count(*) FROM band_albums JOIN bands ON bands.id = band_albums.band"
            " WHERE state = 'new'"
        ).fetchone()[0]

