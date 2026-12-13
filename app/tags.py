"""Writes an album's details into its music files, so players show them."""

from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TPE2, TRCK
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover


def write(
    path: Path,
    *,
    title: str,
    artist: str,
    album: str,
    album_artist: str,
    number: int,
    total: int,
    year: str | None,
    cover: bytes | None,
) -> None:
    if path.suffix == ".mp3":
        song = MP3(path)
        song.tags = ID3()
        for tag in (
            TIT2(text=title),
            TPE1(text=artist),
            TALB(text=album),
            TPE2(text=album_artist),
            TRCK(text=f"{number}/{total}"),
        ):
            song.tags.add(tag)
        if year:
            song.tags.add(TDRC(text=year))
        if cover:
            song.tags.add(APIC(mime="image/jpeg", type=3, desc="Cover", data=cover))
        # ID3 2.3 is the version that every player reads. It has its own year tag.
        song.tags.update_to_v23()
        song.save(v2_version=3)
    else:
        song = MP4(path)
        song.clear()
        song["\xa9nam"] = title
        song["\xa9ART"] = artist
        song["\xa9alb"] = album
        song["aART"] = album_artist
        song["trkn"] = [(number, total)]
        if year:
            song["\xa9day"] = year
        if cover:
            song["covr"] = [MP4Cover(cover, MP4Cover.FORMAT_JPEG)]
        song.save()
