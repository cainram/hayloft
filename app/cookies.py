"""Keeps your YouTube cookies, which let Hayloft use your account.

They are as good as a password: never log them, show them or commit them.
"""

import io
import logging
import os
import secrets
from datetime import datetime, timezone

from . import store
from .config import COOKIES

log = logging.getLogger("uvicorn.error")

# YouTube sets this only while signed in, and clears it when cookies expire.
SIGNED_IN = "LOGIN_INFO"
HEADER = "# Netscape HTTP Cookie File\n"


class CookieError(ValueError):
    """The cookies can't be used. The message is shown to the user."""


def secret_key() -> str:
    """The key the extension must send. Made once, the first time it's needed."""
    if not store.get_setting("secret_key"):
        store.set_setting("secret_key", secrets.token_urlsafe(24))
    return store.get_setting("secret_key")


def is_secret_key(offered: str) -> bool:
    return secrets.compare_digest(offered.encode(), secret_key().encode())


def status() -> dict:
    """Whether there are cookies, when they arrived, and if they've expired."""
    return {
        "present": COOKIES.is_file(),
        "updated": store.get_setting("cookies_updated"),
        "expired": store.get_setting("cookies_expired") == "yes",
    }


def save_from_extension(cookies: list[dict]) -> None:
    """Takes cookies the way Chrome describes them."""
    lines = []
    try:
        for cookie in cookies:
            lines.append(
                _line(
                    domain=cookie["domain"],
                    path=cookie["path"],
                    secure=cookie["secure"],
                    expires=int(cookie.get("expirationDate") or 0),
                    name=cookie["name"],
                    value=cookie["value"],
                )
            )
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise CookieError("Those cookies couldn't be read.") from None
    _save([line for line in lines if line])


def save_from_file(text: str) -> None:
    """Takes the contents of a cookies.txt file.

    Read here rather than by yt-dlp, which logs any line it can't understand.
    """
    lines = []
    try:
        for line in text.splitlines():
            line = line.removeprefix("#HttpOnly_")
            if not line.strip() or line.startswith("#"):
                continue
            domain, _, path, secure, expires, name, value = line.split("\t")
            lines.append(
                _line(
                    domain=domain,
                    path=path,
                    secure=secure == "TRUE",
                    expires=int(float(expires or 0)),
                    name=name,
                    value=value,
                )
            )
    except (ValueError, OverflowError):
        lines = []
    if not lines:
        raise CookieError("That isn't a cookies.txt file.")
    _save([line for line in lines if line])


def forget() -> None:
    COOKIES.unlink(missing_ok=True)
    store.set_setting("cookies_updated", None)
    store.set_setting("cookies_expired", None)
    log.info("Cookies deleted")


class Borrowed:
    """A copy of the cookies for one download.

    yt-dlp changes the cookies it is given, so the originals stay untouched.
    """

    def __init__(self):
        self.updated = store.get_setting("cookies_updated")
        try:
            self.file = io.StringIO(COOKIES.read_text())
        except FileNotFoundError:
            self.file = None

    def check_expired(self, jar) -> bool:
        """Looks at the cookies after use. YouTube clears them if expired."""
        if not self.file or any(cookie.name == SIGNED_IN for cookie in jar):
            return False
        # Fresh ones may have arrived while this download was running.
        if self.updated == store.get_setting("cookies_updated"):
            store.set_setting("cookies_expired", "yes")
            log.warning("YouTube says the cookies have expired")
        return True


def _line(*, domain, path, secure, expires, name, value) -> str | None:
    """One line of a cookies.txt file, or nothing if it isn't YouTube's."""
    bare = domain.lstrip(".").lower()
    if bare != "youtube.com" and not bare.endswith(".youtube.com"):
        return None
    parts = [
        domain,
        "TRUE" if domain.startswith(".") else "FALSE",
        path,
        "TRUE" if secure else "FALSE",
        str(expires),
        name,
        value,
    ]
    if any(mark in part for part in parts for mark in "\t\r\n"):
        raise ValueError("unexpected character")
    return "\t".join(parts)


def _save(lines: list[str]) -> None:
    if not any(line.split("\t")[5] == SIGNED_IN for line in lines):
        raise CookieError("Those cookies aren't signed in to YouTube.")

    text = HEADER + "\n".join(sorted(lines)) + "\n"
    if status()["expired"] and COOKIES.is_file() and COOKIES.read_text() == text:
        raise CookieError(
            "Those are the cookies that expired. Open YouTube, check you're"
            " signed in, then send them again."
        )

    # Written beside the old file and swapped in, readable only by Hayloft.
    fresh = COOKIES.with_suffix(".new")
    fresh.unlink(missing_ok=True)
    with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)
    fresh.replace(COOKIES)
    store.set_setting("cookies_updated", datetime.now(timezone.utc).isoformat())
    store.set_setting("cookies_expired", None)
    log.info("Fresh cookies saved")
