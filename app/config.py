"""Where Hayloft keeps its things."""

import os
from pathlib import Path

DATA = Path(os.environ.get("HAYLOFT_DATA", "/data"))
DATABASE = DATA / "hayloft.db"
COOKIES = DATA / "cookies.txt"
DOWNLOADS = Path(os.environ.get("HAYLOFT_DOWNLOADS", "/downloads"))

# Unfinished downloads live here, so the library only ever holds whole files.
UNFINISHED = DOWNLOADS / ".unfinished"
