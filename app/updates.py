"""Keeps yt-dlp up to date.

YouTube changes often, and an old yt-dlp stops working. Newer versions are kept
in the data folder, beside the one Hayloft was built with, and the newest is
used from the next start. So after an update, Hayloft restarts itself.
"""

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from .config import DATA

log = logging.getLogger("uvicorn.error")

VERSIONS = DATA / "yt-dlp"
NEWEST = "https://pypi.org/pypi/yt-dlp/json"
DAY = 24 * 60 * 60
QUIET = 10 * 60  # how long nobody must have used Hayloft before it restarts

# Set while a new version is being tried out, before it is trusted.
TRIAL = "HAYLOFT_TRY_YT_DLP"


def use_newest() -> None:
    """Chooses which yt-dlp to run. Must happen before it is first imported."""
    if trial := os.environ.get(TRIAL):
        sys.path.insert(0, trial)
        return
    kept = [path for path in VERSIONS.glob("*") if path.is_dir()]
    best = max(kept, key=lambda path: _number(path.name), default=None)
    if best and _number(best.name) > _number(metadata.version("yt-dlp")):
        sys.path.insert(0, str(best))
    else:
        best = None
    for path in kept:
        if path != best:
            shutil.rmtree(path, ignore_errors=True)


def current() -> str:
    from yt_dlp.version import __version__

    return __version__


def _number(version: str) -> tuple[int, ...]:
    """Makes versions comparable. 2026.12.06 and 2026.12.6 are the same."""
    return tuple(int(part) for part in re.findall(r"\d+", version))


# --- How it stands ---------------------------------------------------------


class _State:
    busy = False  # looking for a new version, or fetching it
    ready = False  # a new version is waiting for a restart
    asked = False  # someone pressed the button, so don't wait for a quiet time
    problem = ""
    checked: datetime | None = None


_state = _State()
_lock = threading.Lock()
_wake: Callable[[], None] = lambda: None


def status() -> dict:
    return {
        "version": current(),
        "busy": _state.busy,
        "ready": _state.ready,
        "asked": _state.asked,
        "problem": _state.problem,
        "checked": _state.checked,
    }


class Activity:
    """Counts the pages and files being sent, to know when nobody is around."""

    # An open Settings page asks for these by itself, even with nobody there.
    AUTOMATIC = {("GET", "/settings/cookies"), ("GET", "/settings/yt-dlp")}

    open = 0
    last = time.monotonic()

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or (scope["method"], scope["path"]) in self.AUTOMATIC:
            return await self.app(scope, receive, send)
        Activity.open += 1
        try:
            await self.app(scope, receive, send)
        finally:
            Activity.open -= 1
            Activity.last = time.monotonic()

    @classmethod
    def quiet(cls) -> bool:
        return cls.open == 0 and time.monotonic() - cls.last > QUIET


# --- Updating --------------------------------------------------------------


def start(wake: Callable[[], None], idle: Callable[[], bool]) -> None:
    """Checks for a new version once a day.

    wake() nudges the download worker, and idle() says if its queue is empty.
    """
    global _wake
    _wake = wake
    threading.Thread(target=_every_day, args=(idle,), name="updates", daemon=True).start()


def _every_day(idle: Callable[[], bool]) -> None:
    next_check = time.monotonic() + 60
    while True:
        time.sleep(30)
        if time.monotonic() >= next_check:
            next_check = time.monotonic() + DAY
            update()
        if _state.ready and idle() and Activity.quiet():
            restart()


def update_now() -> None:
    """For the button: updates, and restarts as soon as no download is running."""
    _state.asked = True
    if _state.ready:
        _wake()
    elif _claim():
        threading.Thread(target=_update, name="update now", daemon=True).start()


def update() -> None:
    """Fetches the newest version, if there is one, and tries it out."""
    if _claim():
        _update()


def _claim() -> bool:
    """Only one update may run at a time."""
    with _lock:
        if _state.busy or _state.ready:
            return False
        _state.busy, _state.problem = True, ""
        return True


def _update() -> None:
    try:
        newest = _newest()
        _state.checked = datetime.now(timezone.utc)
        log.info("The newest yt-dlp is %s. This is %s", newest, current())
        if _number(newest) > _number(current()):
            log.info("Updating yt-dlp to %s", newest)
            _fetch(newest)
            _state.ready = True
    except subprocess.SubprocessError as error:
        output = getattr(error, "stderr", None) or ""
        log.warning("yt-dlp wasn't updated: %s %s", error, output[-2000:])
        _state.problem = "The new version didn't work, so Hayloft kept this one."
    except (OSError, ValueError, KeyError) as error:
        log.warning("yt-dlp wasn't updated: %s", error)
        _state.problem = "The update couldn't be fetched. Try again later."
    finally:
        _state.busy = False
    if _state.ready:
        _wake()
    else:
        _state.asked = False


def _newest() -> str:
    request = urllib.request.Request(NEWEST, headers={"User-Agent": "Hayloft"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)["info"]["version"]


def _fetch(version: str) -> None:
    trial = VERSIONS / ".trial"
    shutil.rmtree(trial, ignore_errors=True)
    trial.mkdir(parents=True)
    try:
        _run(
            *("-m", "pip", "install", "--quiet", "--no-cache-dir"),
            *("--disable-pip-version-check", "--only-binary", ":all:"),
            *("--target", str(trial), f"yt-dlp[default]=={version}"),
        )
        # Does Hayloft still work with it?
        _run(
            "-c",
            "import app.main, yt_dlp; yt_dlp.YoutubeDL({'quiet': True}).close();"
            f" assert yt_dlp.__file__.startswith({str(trial)!r})",
            trial=str(trial),
        )
        trial.rename(VERSIONS / version)
    finally:
        shutil.rmtree(trial, ignore_errors=True)


def _run(*command: str, trial: str = "") -> None:
    subprocess.run(
        [sys.executable, *command],
        cwd=Path(__file__).parent.parent,
        env=os.environ | ({TRIAL: trial} if trial else {}),
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )


def due() -> bool:
    """Whether the download worker should make way for a restart."""
    return _state.ready and _state.asked


def restart() -> None:
    """Ends Hayloft tidily. Docker starts it again at once."""
    log.info("Restarting to use the new yt-dlp")
    os.kill(os.getpid(), signal.SIGTERM)
