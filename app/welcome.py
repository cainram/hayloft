"""The Welcome page: a few cards that explain Hayloft after a new install.

Each card stays until its "Got it" button is clicked. Once all are cleared, the
page leaves the menu. Settings can bring it back.
"""

from . import store

CARDS = ("cookies", "musicbrainz", "pages", "following")
# Cards added in an update. Installs that cleared the others see them once.
LATER = ("following",)

SHOWING = "showing"
UNSEEN = "welcome_unseen"  # set until the page has been opened once


def begin() -> None:
    """Shows every card, as on a new install."""
    for card in CARDS:
        store.set_setting(f"welcome_{card}", SHOWING)
    for card in LATER:
        store.set_setting(f"welcome_{card}_offered", "yes")
    store.set_setting(UNSEEN, "yes")


def offer_later_cards() -> None:
    """Shows each card added since this install began, once."""
    for card in LATER:
        if store.get_setting(f"welcome_{card}_offered") is None:
            store.set_setting(f"welcome_{card}", SHOWING)
            store.set_setting(f"welcome_{card}_offered", "yes")


def clear(card: str) -> None:
    if card in CARDS:
        store.set_setting(f"welcome_{card}", None)


def cards() -> list[str]:
    """The cards still to be read."""
    return [card for card in CARDS if store.get_setting(f"welcome_{card}") == SHOWING]


def progress() -> str:
    """How many cards are cleared, such as "1/3". Empty when all of them are."""
    left = len(cards())
    return f"{len(CARDS) - left}/{len(CARDS)}" if left else ""


def comes_first() -> bool:
    """Whether Hayloft should open on this page: only the very first time."""
    return store.get_setting(UNSEEN) == "yes"


def opened() -> None:
    if comes_first():
        store.set_setting(UNSEEN, None)
