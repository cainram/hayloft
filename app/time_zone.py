"""Hayloft's time zone, chosen in Settings. It sets the log's times and when
the nightly check of followed bands runs."""

import logging
import os
import time
import zoneinfo
from datetime import datetime
from functools import cache

from . import store

DEFAULT = "America/Chicago"
SETTING = "time_zone"

log = logging.getLogger("uvicorn.error")


@cache
def _known() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


@cache
def zones() -> list[str]:
    """The places to choose from, such as Europe/Paris, in alphabetical order."""
    odd = ("Etc/", "SystemV/", "posix/", "right/", "US/", "Canada/", "Mexico/", "Brazil/", "Chile/")
    return sorted(
        name for name in _known()
        if "/" in name and not name.startswith(odd)
    ) + ["UTC"]


def zone() -> str:
    chosen = store.get_setting(SETTING)
    return chosen if chosen in _known() else DEFAULT


def apply() -> None:
    """Makes every clock in Hayloft use the chosen time zone."""
    os.environ["TZ"] = zone()
    time.tzset()


def choose(name: str) -> bool:
    if name not in zones():
        return False
    store.set_setting(SETTING, name)
    apply()
    log.info("Time zone set to %s", name)
    return True


def now() -> str:
    """Such as "9:42 PM", the time there now."""
    return datetime.now().strftime("%-I:%M %p")


def label(name: str) -> str:
    return name.replace("_", " ")
