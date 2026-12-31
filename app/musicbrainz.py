"""Compares a playlist with MusicBrainz, a free public database of albums."""

import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher, get_close_matches
from functools import cached_property, lru_cache
from urllib.parse import urlencode

log = logging.getLogger("uvicorn.error")

ADDRESS = "https://musicbrainz.org/ws/2"
COVERS = "https://coverartarchive.org"
NAME = "Hayloft ( https://github.com/cainram/hayloft )"

# MusicBrainz allows one request per second. It is often busy, and then asks to
# be tried again a little later.
PAUSE = 1.1
TRIES = 8
# The nightly check is never in a hurry: more tries, waiting longer each time.
NIGHT_TRIES = 6
NIGHT_WAITS = (5, 15, 45, 120, 300)  # seconds, or longer if MusicBrainz asks
PATIENCE = 45  # seconds that one check may take
REQUESTS = 9  # the most that one check may make, not counting second tries

VARIOUS = "89ad4ac3-39f7-470e-963a-56509c546377"
MOST_TRACKS = 200
PICTURES = ("DVD", "Blu-ray", "VHS", "LaserDisc", "VCD")
# Words that mark an edition as more than the album itself.
SPECIAL = re.compile(r"\b(deluxe|expanded|anniversary|bonus|collectors?|special edition)\b")


class Unreachable(Exception):
    """MusicBrainz didn't answer, so nothing is known either way."""


# --- What was found --------------------------------------------------------


@dataclass
class Song:
    title: str
    artist: str
    duration: int | None  # in seconds


@dataclass
class Edition:
    """One release of an album. An album often has many."""

    id: str
    group: str
    title: str
    artist: str
    year: str  # when the album first came out, not this edition
    label: str  # tells it apart from the other editions
    official: bool
    has_cover: bool
    songs: list[Song]
    band: "Artist | None" = None  # the first artist credited, unless it is Various Artists
    date: str = ""  # when this edition came out: 1994, 1994-07 or 1994-07-05
    note: str = ""  # MusicBrainz's own note, such as "bonus track"
    album: str = ""  # the album's own name, whatever this edition is called

    @property
    def special(self) -> bool:
        """Whether it says it is a deluxe, anniversary or such edition."""
        return bool(SPECIAL.search(_beyond(self.title, self.album) + " " + _words(self.note)))

    @property
    def deluxe(self) -> bool:
        return "deluxe" in _beyond(self.title, self.album) + " " + _words(self.note)


@dataclass(frozen=True)
class Kind:
    """How an edition compares with the album as it first came out."""

    name: str  # standard, deluxe, longer or shorter
    tracks: int
    original: int  # how many tracks the original has

    @property
    def words(self) -> str:
        """Such as "Deluxe edition, 14 more than the original"."""
        gap = abs(self.tracks - self.original)
        return f"{self.name.capitalize()} edition, {gap} {'fewer' if self.name == 'shorter' else 'more'} than the original"


@dataclass(frozen=True)
class Artist:
    id: str
    name: str
    about: str  # such as "jazz double bassist"; tells namesakes apart


@dataclass(frozen=True)
class Album:
    """An album itself, whatever its editions."""

    id: str
    title: str
    year: str
    date: str = ""  # when it first came out, as far as known: 2011, 2011-03 or 2011-03-14


@dataclass
class Match:
    """How a playlist compares with one edition."""

    edition: Edition
    tracks: list  # the playlist's tracks
    names: list[str]  # their titles, in plain form
    pairs: dict[int, int]  # place in the edition -> place in the playlist

    @cached_property
    def missing(self) -> list[tuple[int, Song]]:
        """Songs on the edition that the playlist doesn't have."""
        return [
            (place + 1, song)
            for place, song in enumerate(self.edition.songs)
            if place not in self.pairs
        ]

    @cached_property
    def extra(self) -> list:
        """The playlist's tracks that aren't on the edition."""
        used = set(self.pairs.values())
        return [track for place, track in enumerate(self.tracks) if place not in used]

    @cached_property
    def in_order(self) -> bool:
        places = [self.pairs[place] for place in sorted(self.pairs)]
        return places == sorted(places)

    @cached_property
    def other_lengths(self) -> list[tuple]:
        """Tracks so much longer or shorter that they may be other versions."""
        return [
            (self.tracks[theirs], self.edition.songs[place])
            for place, theirs in sorted(self.pairs.items())
            if (_apart(self.tracks[theirs], self.edition.songs[place]) or 0) > 15
        ]

    @property
    def perfect(self) -> bool:
        return not (
            self.missing or self.extra or self.other_lengths or not self.in_order
        )

    @property
    def fit(self) -> tuple:
        """Smaller is better. Editions with the same fit match equally well."""
        return (
            len(self.missing) + len(self.extra),
            not self.in_order,
            len(self.other_lengths),
        )

    @property
    def layout(self) -> tuple:
        """The same for editions that only differ in how things are written."""
        return tuple(
            self.pairs.get(place, _plain(song.title))
            for place, song in enumerate(self.edition.songs)
        )

    @property
    def closeness(self) -> tuple:
        """Larger is better: picks one of several editions that fit the same."""
        alike = sum(
            _alike(self.names[theirs], _plain(self.edition.songs[place].title))
            for place, theirs in self.pairs.items()
        )
        gaps = [
            _apart(self.tracks[theirs], self.edition.songs[place])
            for place, theirs in self.pairs.items()
        ]
        known = [gap for gap in gaps if gap is not None]
        gap = sum(known) / len(known) if known else 99
        return (round(alike, 1), self.edition.has_cover, self.edition.official, -gap)


# --- Looking an album up ---------------------------------------------------


def find(
    title: str, artist: str, tracks: list, wanted: Callable[[], bool] = lambda: True
) -> list[Match]:
    """The closest edition, or a few if they fit equally well. Can be empty.

    Gives up as soon as wanted() says the answer is no longer needed.
    """
    start = time.monotonic()

    def go_on() -> bool:
        return wanted() and time.monotonic() - start < PATIENCE

    if not 0 < len(tracks) <= MOST_TRACKS:
        return []
    matches: list[Match] = []
    seen: set[str] = set()
    budget = REQUESTS
    for query in _queries(title, artist, len(tracks)):
        if budget <= 0:
            break
        budget -= 1
        found = _ask(go_on, query=query, limit=50)
        for group in _likely_groups(found.get("releases", []), len(tracks)):
            if group in seen:
                continue
            seen.add(group)
            offset, total = 0, 1
            while offset < total and budget > 0:
                budget -= 1
                page = _ask(
                    go_on,
                    **{"release-group": group},
                    inc="recordings+artist-credits+media+release-groups",
                    limit=100,
                    offset=offset,
                )
                releases = page.get("releases", [])
                total = page.get("release-count", 0)
                offset += len(releases) or total
                matches += compare(tracks, [_edition(release) for release in releases])
                if any(match.perfect for match in matches):
                    return best(matches)
        if matches:
            break
    return best(matches)


def artists(name: str, wanted: Callable[[], bool] = lambda: True) -> list[Artist]:
    """The artists who may be meant by a name, the likeliest first."""
    found = _ask(_patient(wanted), "artist", query=name, dismax="true", limit=8)
    return [
        Artist(artist["id"], artist["name"], artist.get("disambiguation") or "")
        for artist in found.get("artists", [])
        if artist["id"] != VARIOUS and artist.get("score", 0) >= 50
    ]


def studio_albums(
    artist: Artist, wanted: Callable[[], bool] = lambda: True, night: bool = False
) -> list[Album]:
    """An artist's albums, oldest first: no live albums, compilations or singles.

    At night, it takes as long as it takes.
    """
    query = f"arid:{artist.id} AND primarytype:album AND status:official"
    query += " AND NOT secondarytype:*"
    go_on, found, total = wanted if night else _patient(wanted), [], 1
    while len(found) < total:  # a long list comes in pages of 100
        page = _ask(
            go_on, "release-group", night=night, query=query, limit=100, offset=len(found)
        )
        albums = page.get("release-groups", [])
        if not albums:
            break
        found += albums
        total = page.get("count", 0)
    dated = sorted(found, key=lambda album: album.get("first-release-date") or "9999")
    return [
        Album(album["id"], album["title"], date[:4], date)
        for album in dated
        for date in [album.get("first-release-date") or ""]
    ]


def _patient(wanted: Callable[[], bool]) -> Callable[[], bool]:
    start = time.monotonic()
    return lambda: wanted() and time.monotonic() - start < PATIENCE


def editions(
    title: str, artist: str, wanted: Callable[[], bool] = lambda: True, album: str = ""
) -> list[Edition]:
    """The editions of an album that is known by its name, or better, its id.

    Can be empty.
    """
    go_on = _patient(wanted)
    groups = [album] if album else []
    for query in [] if album else _queries_by_name(title, artist):
        if groups := _groups_named(title, _ask(go_on, query=query, limit=50)):
            break
    found: list[Edition] = []
    for group in groups:
        offset = 0
        # A famous album can have a hundred editions, so stop at a few pages.
        for _ in range(3 if len(groups) == 1 else 1):
            try:
                page = _ask(
                    go_on,
                    **{"release-group": group},
                    inc="recordings+artist-credits+media+release-groups",
                    limit=100,
                    offset=offset,
                )
            except Unreachable:
                if found:
                    return found  # enough to go on
                raise
            releases = page.get("releases", [])
            found += [_edition(release) for release in releases]
            offset += len(releases)
            if not releases or offset >= page.get("release-count", 0):
                break
    return found


def kind(edition: Edition, editions: list[Edition], title: str = "") -> Kind | None:
    """Whether an edition is the standard one, or a deluxe, longer or shorter one.

    The original is what came out in the album's first year, without the words
    of a deluxe edition. A first year often has several editions, one with a
    hidden track listed on its own, another with a bonus track, so any of them is
    standard, and so is a later edition with as many tracks as one of them. The
    title is YouTube's, which may say deluxe too. None if MusicBrainz doesn't say
    when any of them came out.
    """
    same = [one for one in editions if one.group == edition.group and one.official and one.songs]
    plain = [one for one in same if not one.special and one.date]
    years = {one.date[:4] for one in plain}
    if not years:
        return None
    year = edition.year if edition.year in years else min(years)
    counts = [len(one.songs) for one in plain if one.date[:4] == year]
    tracks = len(edition.songs)
    first = edition.official and not edition.special and edition.date[:4] == year
    if tracks < min(counts) and not first:
        name, original = "shorter", min(counts)
    elif tracks > max(counts) or (edition.special and tracks not in counts):
        name, original = "longer", max(counts)
        if edition.deluxe or "deluxe" in _beyond(title, edition.album):
            name = "deluxe"
    else:
        name, original = "standard", min(counts)
    return Kind(name, tracks, original)


def names_album(title: str, album: str) -> bool:
    """Whether a title on YouTube holds the album's name, small slips allowed."""
    words = _plain(title).split()
    wanted = _plain(album).split()
    found = sum(bool(get_close_matches(word, words, 1, 0.8)) for word in wanted)
    return found * 10 >= len(wanted) * 7


def sort_name(name: str) -> str:
    """For alphabetical order: "The Band" goes under B, and accents don't count."""
    plain = _without_accents(name).strip()
    return re.sub(r"^(the|a|an) ", "", plain) or plain


def same_name(one: str, other: str) -> bool:
    """Whether two names differ only in accents, signs and capitals."""
    return (_plain(one) or one.casefold()) == (_plain(other) or other.casefold())


def best(matches: list[Match]) -> list[Match]:
    """The best fit, or up to three that fit equally well but differ."""
    if not matches:
        return []
    top = min(match.fit for match in matches)
    chosen: dict[tuple, Match] = {}
    for match in matches:
        if match.fit == top:
            rival = chosen.get(match.layout)
            if rival is None or match.closeness > rival.closeness:
                chosen[match.layout] = match
    return sorted(chosen.values(), key=lambda match: match.closeness, reverse=True)[:3]


def compare(tracks: list, editions: list[Edition]) -> list[Match]:
    """Only the editions that really are this album."""
    names = [_plain(track.title, track.artist) for track in tracks]
    matches = []
    for edition in editions:
        larger, smaller = sorted((len(tracks), len(edition.songs)), reverse=True)
        if larger > smaller * 2:
            continue
        match = Match(edition, tracks, names, _pair(tracks, names, edition.songs))
        if len(match.pairs) * 5 >= larger * 3:
            matches.append(match)
    return matches


def cover(edition: Edition) -> bytes | None:
    """The front cover, as it was sent. None if there isn't one."""
    places = [f"release-group/{edition.group}"]
    if edition.has_cover:
        places.insert(0, f"release/{edition.id}")
    for place in places:
        try:
            return _open(f"{COVERS}/{place}/front-1200")
        except OSError as error:
            log.info("No MusicBrainz cover: %s", error)
    return None


def _queries(title: str, artist: str, count: int):
    """What to search for, the most exact first. The tracks decide what fits."""
    title = _clean_title(title)
    if artist and title.casefold().startswith(f"{artist.casefold()} - "):
        title = title[len(artist) + 3 :].strip()
    if artist == "Various Artists":
        yield f"release:{_quoted(title)} AND arid:{VARIOUS}"
    elif artist:
        yield f"release:{_quoted(title)} AND artist:{_quoted(artist)}"
    # The channel may not be the artist.
    left, dash, right = title.partition(" - ")
    if dash:
        yield f"release:{_quoted(right)} AND artist:{_quoted(left)}"
    else:
        yield f"release:{_quoted(title)} AND tracks:{count}"
    # The title may hold extra words, or not be the album's name at all.
    if artist and artist != "Various Artists":
        if words := re.findall(r"\w+", title.lower()):
            yield f"release:({' '.join(words)}) AND artist:{_quoted(artist)}"
        yield f"artist:{_quoted(artist)} AND tracks:{count}"


def _queries_by_name(title: str, artist: str):
    """The same, when there are no tracks to go by."""
    if artist.casefold() in ("various artists", "various"):
        by = f"arid:{VARIOUS}"
    else:
        by = f"artist:{_quoted(artist)}"
    yield f"release:{_quoted(title)} AND {by}"
    if words := re.findall(r"\w+", title.lower()):
        yield f"release:({' '.join(words)}) AND {by}"


def _groups_named(title: str, found: dict) -> list[str]:
    """The albums from a search with the closest name.

    Usually that is one. Some bands have several albums with the same name.
    """
    wanted, ranks = _plain(title), {}
    for release in found.get("releases", []):
        group = release["release-group"]
        alike = round(_alike(_plain(release["title"]), wanted), 1)
        real = group.get("primary-type") == "Album" and not group.get("secondary-types")
        if alike >= 0.6:
            ranks[group["id"]] = min(ranks.get(group["id"], (0, True)), (-alike, not real))
    top = min(ranks.values(), default=None)
    return [group for group, rank in ranks.items() if rank == top][:6]


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", _without_accents(text)))


def _beyond(title: str, album: str) -> str:
    """A title's words without the album's name: an album may be called Deluxe."""
    words, name = _words(title), _words(album)
    return words.replace(name, "", 1).strip() if name else words


def _clean_title(title: str) -> str:
    """Takes off notes such as (Deluxe Edition) and [Full Album]."""
    clean = re.sub(r"\s*[(\[][^)\]]*[)\]]", "", title)
    clean = re.sub(r"\bfull album\b", "", clean, flags=re.IGNORECASE).strip(" -|")
    return clean or title


def _quoted(words: str) -> str:
    return '"' + re.sub(r'(["\\])', r"\\\1", words) + '"'


def _likely_groups(releases: list[dict], count: int) -> list[str]:
    """Albums from a search with about the right number of tracks."""
    groups = []
    for release in releases:
        group = release["release-group"]["id"]
        size = release.get("track-count") or 0
        if group not in groups and count <= size * 2 and size <= count * 2:
            groups.append(group)
    return groups[:3]


def _edition(release: dict) -> Edition:
    songs, formats = [], []
    for disc in release.get("media") or []:
        kind = disc.get("format") or ""
        if kind.startswith(PICTURES):
            continue
        formats.append(kind)
        for track in disc.get("tracks") or []:
            recording = track.get("recording") or {}
            length = track.get("length") or recording.get("length")
            if not recording.get("video"):
                songs.append(
                    Song(
                        title=track["title"],
                        artist=_credit(track),
                        duration=round(length / 1000) if length else None,
                    )
                )
    group = release.get("release-group") or {}
    first = group.get("first-release-date") or release.get("date") or ""
    label = [
        (release.get("date") or "")[:4],
        release.get("country") or "",
        formats[0] if formats else "",
        release.get("disambiguation") or "",
    ]
    return Edition(
        id=release["id"],
        group=group.get("id", ""),
        title=release["title"],
        artist=_credit(release),
        year=first[:4],
        label=", ".join(part for part in label if part),
        official=release.get("status") == "Official",
        has_cover=bool((release.get("cover-art-archive") or {}).get("front")),
        songs=songs,
        band=band_of(release),
        date=release.get("date") or "",
        note=release.get("disambiguation") or "",
        album=group.get("title") or "",
    )


def band_of(release: dict) -> "Artist | None":
    """Who made a release, by MusicBrainz's id: the first artist credited."""
    credits = release.get("artist-credit") or []
    artist = credits[0].get("artist") or {} if credits else {}
    if not artist.get("id") or artist["id"] == VARIOUS:
        return None
    return Artist(artist["id"], artist.get("name") or credits[0].get("name", ""),
                  artist.get("disambiguation") or "")


def band_of_release(release_id: str) -> "Artist | None":
    """Asks who made a release. Patient, as at night."""
    return band_of(_ask(lambda: True, f"release/{release_id}", night=True, inc="artist-credits"))


def _credit(item: dict) -> str:
    return "".join(
        credit["name"] + credit.get("joinphrase", "")
        for credit in item.get("artist-credit") or []
    )


# --- Pairing tracks with songs ---------------------------------------------


def _pair(tracks: list, names: list[str], songs: list[Song]) -> dict[int, int]:
    """Gives each song at most one track, the surest pairs first."""
    likely = []
    for theirs, track in enumerate(tracks):
        for place, song in enumerate(songs):
            if sure := _sureness(track, names[theirs], song, theirs == place):
                likely.append((-sure, abs(theirs - place), place, theirs))
    pairs: dict[int, int] = {}
    used = set()
    for _, _, place, theirs in sorted(likely):
        if place not in pairs and theirs not in used:
            pairs[place] = theirs
            used.add(theirs)
    return pairs


def _sureness(track, name: str, song: Song, same_place: bool) -> float:
    """How surely this is that song, from 0 (it isn't) to about 2."""
    gap = _apart(track, song)
    near = gap is not None and gap <= 3
    alike = _alike(name, _plain(song.title))
    # A near miss in the title needs the length to agree.
    if alike >= 0.85 or (near and alike >= 0.6):
        return alike + (0.5 if near else 0) + (0.1 if same_place else 0)
    # "Coyote" may be listed as "Coyote / [Hidden Song]".
    short, long = sorted((name, _plain(song.title)), key=len)
    if same_place and short and long.startswith(f"{short} "):
        return 0.3
    # A title in another alphabet can't be compared, and a deleted video has
    # none, so those go by their place.
    nameless = track.problem and track.duration is None
    foreign = _latin(name) != _latin(_plain(song.title))
    return 0.1 if same_place and (nameless or (near and foreign)) else 0


def _latin(name: str) -> bool:
    return bool(re.search("[a-z]", name))


def _apart(track, song: Song) -> int | None:
    """The difference in length, in seconds, if both are known."""
    if not track.duration or not song.duration:
        return None
    return abs(track.duration - song.duration)


@lru_cache(maxsize=4096)
def _plain(title: str, artist: str = "") -> str:
    """A title without accents, signs, or notes that don't change the song."""
    title, artist = _without_accents(title), _without_accents(artist)
    title = re.sub(
        r"[(\[][^)\]]*\b(feat|ft|featuring|with|remaster|remastered|official|audio"
        r"|video|lyrics?|explicit|hd|hq|album version)\b[^)\]]*[)\]]",
        "",
        title,
    )
    title = re.sub(r"\s-\s[^-]*\bremaster(ed)?\b.*$", "", title)
    if artist:
        title = title.removeprefix(f"{artist} - ")
    title = re.sub(r"\bpart\b", "pt", title.replace("&", " and "))
    title = re.sub(r"['’`´]", "", title)
    return " ".join(re.findall(r"\w+", title)) or title.strip()


def _without_accents(words: str) -> str:
    words = unicodedata.normalize("NFKD", words).casefold()
    return "".join(sign for sign in words if not unicodedata.combining(sign))


@lru_cache(maxsize=65536)
def _alike(one: str, other: str) -> float:
    if one == other:
        return 1.0
    # "Volume 1" and "Volume 2" look alike but are different songs.
    if re.findall(r"\d+", one) != re.findall(r"\d+", other):
        return 0.0
    return SequenceMatcher(None, one, other).ratio()


# --- Asking ----------------------------------------------------------------


_turn = threading.Lock()
_last = 0.0


def _ask(
    go_on: Callable[[], bool], what: str = "release", *, night: bool = False, **question
) -> dict:
    """One question to MusicBrainz, waiting for its turn.

    Every request, Find's and the nightly check's, takes its turn in the same
    line, so together they never ask more than once a second. A second try
    waits outside the line, so that others can go meanwhile.
    """
    global _last
    address = f"{ADDRESS}/{what}?{urlencode(question | {'fmt': 'json'}, safe='+')}"
    for attempt in range(NIGHT_TRIES if night else TRIES):
        asked = 0.0  # seconds MusicBrainz asked to wait
        with _turn:
            time.sleep(max(0, _last + PAUSE - time.monotonic()))
            if not go_on():
                break
            try:
                return json.loads(_open(address))
            except urllib.error.HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504):
                    log.warning("MusicBrainz refused: %s", error)
                    break
                asked = _seconds(error.headers.get("Retry-After"))
            except (TimeoutError, urllib.error.URLError) as error:
                if not night or not _timed_out(error):
                    log.warning("MusicBrainz can't be reached: %s", error)
                    break
            except (OSError, ValueError) as error:
                log.warning("MusicBrainz can't be reached: %s", error)
                break
            finally:
                _last = time.monotonic()
        if night and attempt < NIGHT_TRIES - 1:
            wait = max(asked, NIGHT_WAITS[attempt])
            log.info("MusicBrainz is busy. Asking again in %.0f s", wait)
            time.sleep(wait)
        else:
            time.sleep(min(asked, 5) or attempt * 0.4)
    log.warning("MusicBrainz gave no answer, or it was no longer needed")
    raise Unreachable


def _seconds(retry_after: str | None) -> float:
    """MusicBrainz's "Retry-After", in seconds. Nothing if it didn't say."""
    try:
        return min(float(retry_after or 0), 3600)
    except ValueError:
        return 0.0


def _timed_out(error: Exception) -> bool:
    return isinstance(error, TimeoutError) or isinstance(
        getattr(error, "reason", None), TimeoutError
    )


def _open(address: str) -> bytes:
    request = urllib.request.Request(address, headers={"User-Agent": NAME})
    with urllib.request.urlopen(request, timeout=20) as answer:
        return answer.read()
