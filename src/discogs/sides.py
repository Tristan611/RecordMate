"""Leest uit een nummerlijst van Discogs welk nummer op welke kant staat."""

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import Enum
from functools import lru_cache
from itertools import groupby

POSITION = re.compile(
    r"(?:(?:LP|Vinyl)?\s*(?P<disc>\d+)\s*[-.]?\s*)?(?P<side>AA|BB|[A-Z])(?:[-. ]?\d.*|[a-z]?)"
)
# Meegeleverde cd's, dvd's en downloads hebben geen kanten.
OTHER_MEDIUM = re.compile(r"(?:CD|DVD|BD|Blu-?ray|File|Cass|MP3)?[-. ]*\d+(?:[-.]\d+)*", re.IGNORECASE)
SMALL_WORDS = {"the", "and", "en"}
# Toevoegingen waarbij het om dezelfde opname gaat.
SAME_RECORDING = re.compile(
    r"[(\[][^)\]]*\b(?:remaster(?:ed)?|feat|ft|featuring|with)\b[^)\]]*[)\]]"
    r"|\s-\s[^-]*\bremaster(?:ed)?\b.*$"
    r"|\s(?:feat|ft|featuring)\b.*$"
)


@dataclass(frozen=True)
class Song:
    title: str
    artists: tuple[str, ...] = ()
    seconds: int | None = None


@dataclass(frozen=True)
class Side:
    label: str
    songs: tuple[Song, ...]


@dataclass(frozen=True)
class Record:
    """Een plaat uit de collectie. Zonder bruikbare kantindeling is sides leeg."""

    id: int
    title: str
    artists: tuple[str, ...]
    sides: tuple[Side, ...] = ()
    cover_url: str = ""
    # Alle nummers op volgorde, ook als de kantindeling onduidelijk is.
    songs: tuple[Song, ...] = ()

    @property
    def artist(self) -> str:
        # Discogs nummert artiesten met dezelfde naam: "Nirvana (2)".
        return ", ".join(re.sub(r"\s\(\d+\)$", "", name) for name in self.artists)


class Next(Enum):
    TURN = "omdraaien"
    NEXT_RECORD = "volgende plaat"
    FINISHED = "einde"


@dataclass(frozen=True)
class SideEnd:
    """Wat er moet gebeuren als de kant is afgelopen."""

    next: Next
    record: Record
    side: str = ""
    first_song: str = ""
    # Lengte van het laatste nummer, als Discogs die kent.
    seconds: int | None = None

    def advises_same_as(self, other: "SideEnd") -> bool:
        return (self.next, self.side, words(self.first_song)) == (
            other.next, other.side, words(other.first_song)
        )


@dataclass(frozen=True)
class Placement:
    """Eén plek waar een herkend nummer op een plaat staat."""

    record: Record
    side_index: int
    song_index: int

    @property
    def side(self) -> Side:
        return self.record.sides[self.side_index]

    def side_end(self) -> SideEnd | None:
        """None als er op deze kant nog een nummer volgt."""
        if self.song_index < len(self.side.songs) - 1:
            return None
        seconds = self.side.songs[-1].seconds
        if self.side_index == len(self.record.sides) - 1:
            return SideEnd(Next.FINISHED, self.record, seconds=seconds)

        following = self.record.sides[self.side_index + 1]
        return SideEnd(
            Next.TURN if _is_back(self.side.label, following.label) else Next.NEXT_RECORD,
            self.record,
            following.label,
            following.songs[0].title,
            seconds,
        )


def _is_back(label: str, following: str) -> bool:
    """B is de achterkant van A en D die van C, maar C zit op een nieuwe plaat."""
    if following == label * 2:
        return True
    return ord(label[0]) % 2 == 1 and ord(following[0]) == ord(label[0]) + 1


@lru_cache(maxsize=20000)
def words(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"['’`]", "", text)
    return " ".join(
        word for word in re.findall(r"\w+", text) if word not in SMALL_WORDS
    )


def _exact_title(title: str) -> str:
    return words(SAME_RECORDING.sub(" ", title.casefold()))


def _loose_title(title: str) -> str:
    title = SAME_RECORDING.sub(" ", title.casefold())
    return words(re.sub(r"[(\[].*?[)\]]", " ", title)) or words(title)


def is_same_artist(heard: str, names: tuple[str, ...]) -> bool:
    """"Prince" is ook goed voor "Prince And The Revolution", en andersom."""
    heard = f" {words(heard)} "
    for name in names:
        name = f" {words(re.sub(r'\s\(\d+\)$', '', name))} "
        if heard.strip() and name.strip() and (heard in name or name in heard):
            return True
    return False


def is_various(names: tuple[str, ...]) -> bool:
    return any(words(name) in ("various", "various artists") for name in names)


def find_on_record(record: Record, title: str, artist: str) -> list[Placement]:
    """Alle plekken van een nummer op deze plaat, de precieze titel eerst."""
    by_record_artist = is_same_artist(artist, record.artists)
    for simplify in (_exact_title, _loose_title):
        wanted = simplify(title)
        found = [
            Placement(record, side_index, song_index)
            for side_index, side in enumerate(record.sides)
            for song_index, song in enumerate(side.songs)
            if wanted and simplify(song.title) == wanted
            and (by_record_artist or is_same_artist(artist, song.artists))
        ]
        if found:
            return found
    return []


@lru_cache(maxsize=65536)
def is_similar_artist(heard: str, names: tuple[str, ...]) -> bool:
    """
    Ook "P!nk" en "Pink", of "Hall & Oates" en "Daryl Hall & John Oates". Alleen
    samen met een kloppende titel gebruiken.
    """
    if is_same_artist(heard, names):
        return True
    heard = words(heard)
    for name in names:
        name = words(re.sub(r"\s\(\d+\)$", "", name))
        one, other = set(heard.split()), set(name.split())
        if one and other and (one <= other or other <= one):
            return True
        if _alike(heard, name, 0.85):
            return True
    return False


def _alike(one: str, other: str, share: float) -> bool:
    """Bijna gelijk, los van spaties. Getallen moeten kloppen: deel 1 is niet deel 2."""
    if re.findall(r"\d+", one) != re.findall(r"\d+", other):
        return False
    one, other = one.replace(" ", ""), other.replace(" ", "")
    if one == other:
        return bool(one)
    return min(len(one), len(other)) >= 3 and (
        SequenceMatcher(None, one, other, autojunk=False).ratio() >= share
    )


def _bare_title(title: str) -> str:
    """Zonder toevoeging achter een streepje, zoals "- Live" of "- Single Version"."""
    return _loose_title(re.split(r"\s[-–]\s", title)[0])


def find_song(record: Record, title: str, artist: str) -> tuple[int, bool] | None:
    """
    De plek van een nummer op de plaat, en of de titel precies klopt. Ruimer dan
    find_on_record: Shazam en Discogs schrijven titels vaak net anders.
    """
    songs = [
        (index, song) for index, song in enumerate(record.songs)
        if is_similar_artist(artist, record.artists) or is_similar_artist(artist, song.artists)
    ]
    for simplify in (_exact_title, _loose_title, _bare_title):
        wanted = simplify(title)
        for index, song in songs:
            if wanted and simplify(song.title) == wanted:
                return index, simplify is _exact_title
    wanted = _bare_title(title)
    for index, song in songs:
        if _alike(wanted, _bare_title(song.title), 0.88):
            return index, False
    return None


def parse_songs(tracklist: list[dict]) -> tuple[Song, ...]:
    return tuple(_song(item) for item in _songs(tracklist))


def parse_sides(tracklist: list[dict]) -> tuple[Side, ...]:
    """Geeft niets terug als de indeling onduidelijk is: liever geen seintje."""
    placed = []
    for item in _songs(tracklist):
        position = (item.get("position") or "").strip()
        match = POSITION.fullmatch(position)
        if match:
            placed.append(((match["disc"], match["side"]), _song(item)))
        elif not position or not OTHER_MEDIUM.fullmatch(position):
            return ()

    return tuple(
        Side(label, tuple(song for _, song in group))
        for (_, label), group in groupby(placed, key=lambda entry: entry[0])
    )


def _song(item: dict) -> Song:
    return Song(
        item.get("title") or "",
        tuple(artist["name"] for artist in item.get("artists") or []),
        _seconds(item.get("duration") or ""),
    )


def _songs(tracklist: list[dict]):
    for item in tracklist:
        kind = item.get("type_") or "track"
        parts = item.get("sub_tracks") or []
        if kind == "track" or (item.get("position") and not parts):
            yield item
        elif kind == "index":
            # Een suite: de delen tellen mee als ze een eigen plek hebben.
            yield from parts if any(p.get("position") for p in parts) else [item]


def _seconds(duration: str) -> int | None:
    if not re.fullmatch(r"\d+(?::\d{1,2}){1,2}", duration.strip()):
        return None
    total = 0
    for part in duration.strip().split(":"):
        total = total * 60 + int(part)
    return total or None
