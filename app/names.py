"""Names for files and folders that every computer accepts."""

from pathlib import Path

from yt_dlp.utils import sanitize_filename


def safe(name: str) -> str:
    """One file or folder name. Signs like / and : become lookalikes."""
    name = sanitize_filename(name).strip(" .")
    # Disks count bytes, and allow 255. This leaves room for numbers and endings.
    name = name.encode()[:180].decode(errors="ignore").strip(" .")
    return name or "Untitled"


def free_path(folder: Path, name: str) -> Path:
    """A path not already taken, adding (2), (3) and so on when needed."""
    path = folder / name
    number = 2
    while path.exists():
        path = folder / f"{Path(name).stem} ({number}){Path(name).suffix}"
        number += 1
    return path
