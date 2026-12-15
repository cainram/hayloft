"""Keeps Hayloft's log in the data folder, so it survives restarts and updates.

Everything goes to data/logs/hayloft.log, in UTC. When that is full it becomes
hayloft.log.1 and so on, and the oldest is dropped. Never log cookies or the
secret key.
"""

import logging
import time
from logging.handlers import RotatingFileHandler

from .config import DATA

FOLDER = DATA / "logs"
SIZE = 5_000_000  # bytes in each file
OLDER = 9  # how many older files to keep


class _Lines(logging.Formatter):
    converter = time.localtime  # the time zone chosen in Settings

    def __init__(self):
        super().__init__("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")

    def formatMessage(self, record):
        if record.name == "uvicorn.access":
            _, method, path, _, status = record.args
            record.message = f"{method} {path.partition('?')[0]} gave {status}"
        return super().formatMessage(record)


def _worth_keeping(record: logging.LogRecord) -> bool:
    """Of the pages asked for, only the buttons pressed and the problems."""
    if record.name != "uvicorn.access":
        return True
    _, method, _, _, status = record.args
    return method not in ("GET", "HEAD") or status >= 400


def start() -> None:
    log = logging.getLogger("uvicorn.error")
    try:
        FOLDER.mkdir(exist_ok=True)
        keeper = RotatingFileHandler(
            FOLDER / "hayloft.log", maxBytes=SIZE, backupCount=OLDER, encoding="utf-8"
        )
    except OSError as error:
        log.warning("The log can't be kept: %s", error)
        return
    keeper.setFormatter(_Lines())
    keeper.addFilter(_worth_keeping)
    log.addHandler(keeper)
    logging.getLogger("uvicorn.access").addHandler(keeper)
