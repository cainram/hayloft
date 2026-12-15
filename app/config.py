"""Hayloft's version, and where it keeps its things."""

import os
from pathlib import Path

# Year.month.fix: 26.12.1 is the second release of December 2026.
VERSION = "26.12.1"

DATA = Path(os.environ.get("HAYLOFT_DATA", "/data"))
DATABASE = DATA / "hayloft.db"
COOKIES = DATA / "cookies.txt"
DOWNLOADS = Path(os.environ.get("HAYLOFT_DOWNLOADS", "/downloads"))

# Unfinished downloads live here, so the library only ever holds whole files.
UNFINISHED = DOWNLOADS / ".unfinished"
