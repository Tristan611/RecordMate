"""Rekent de geschiedenis om naar platen, artiesten en vergeten parels."""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from discogs.sides import is_various
from history.store import Play

# Zo lang mag er tussen twee nummers van een plaat zitten (kant omdraaien,
# even bellen) om nog als dezelfde draaibeurt te tellen.
SAME_SPIN_SECONDS = 45 * 60
VARIOUS = "Diverse artiesten"
FORGOTTEN_AFTER = timedelta(days=45)

EDITION = re.compile(
    r"\s*[(\[][^)\]]*\b(?:deluxe|remaster(?:ed)?|expanded|bonus|explicit|edition"
    r"|anniversary)\b[^)\]]*[)\]]|\s-\s(?:single|ep)$",
    re.IGNORECASE,
)


@dataclass
class Album:
    title: str
    artist: str
    spins: int = 0
    songs: int = 0
    last_played: float = 0.0
    # Onder deze namen kan de hoes bewaard zijn, de beste als laatste.
    names: list[tuple[str, str]] = field(default_factory=list)
    # De plaat uit de eigen collectie, als het nummer daarop staat.
    record: Any = None


@dataclass
class Stats:
    albums: list[Album]
    artists: list[tuple[str, int]]
    songs: int
    spins: int
    seconds: float


def main_artist(name: str) -> str:
    """Zonder gastartiesten, zodat een duet bij dezelfde artiest telt."""
    return re.split(r"\s+(?:feat|ft|featuring)\b\.?", name, flags=re.IGNORECASE)[0].strip()


def album_key(title: str, artist: str) -> tuple[str, str]:
    return EDITION.sub("", title).strip().casefold(), main_artist(artist).casefold()


def discogs_cover_name(record) -> tuple[str, str]:
    """Eigen naam, zodat deze hoes nooit de scherpere van het afspeelscherm vervangt."""
    return f"discogs {record.id}", record.title


def count_albums(plays: list[Play]) -> list[Album]:
    """
    Platen met hun aantal draaibeurten, vaakst gedraaid eerst. Een hele plaat
    luisteren telt als één keer, een nummer dat terugkomt begint een nieuwe.
    """
    albums: dict[tuple, Album] = {}
    titles: dict[tuple, set[str]] = {}
    # Een verzamelalbum heeft per nummer een andere artiest, maar één albumnummer.
    keys_by_id: dict[str, tuple] = {}
    for play in sorted(plays, key=lambda play: play.started_at):
        record, title = play.record, play.title.casefold()
        if not play.counts or (not play.album and record is None):
            continue
        shazam_key = album_key(play.album, play.artist)
        if record is not None:
            key = album_key(record.title, record.artist)
            album = albums.setdefault(key, Album(record.title, record.artist))
            if album.record is None:
                album.record = record
                album.title, album.artist = record.title, record.artist
                if is_various(record.artists):
                    album.artist = VARIOUS
                album.names.insert(0, discogs_cover_name(record))
        else:
            key = shazam_key
            if play.apple_album_id:
                key = keys_by_id.setdefault(play.apple_album_id, key)
            album = albums.setdefault(key, Album(
                EDITION.sub("", play.album).strip() or play.album, main_artist(play.artist)
            ))
        if (
            not album.spins
            or play.started_at - album.last_played > SAME_SPIN_SECONDS
            or title in titles[key]
        ):
            album.spins += 1
            titles[key] = set()
        titles[key].add(title)
        if album.record is None and main_artist(play.artist).casefold() != album.artist.casefold():
            album.artist = VARIOUS
        album.songs += 1
        album.last_played = max(album.last_played, play.ended_at)
        names = [(play.artist, play.album)]
        if record is not None:
            # Noemde Shazam een ander album, dan is dat ook een andere hoes.
            names = [(play.artist, record.title)] + (names if shazam_key == key else [])
        album.names += [name for name in names if name not in album.names]
    return sorted(
        albums.values(), key=lambda a: (-a.spins, -a.songs, -a.last_played)
    )


def summarize(plays: list[Play]) -> Stats:
    plays = [play for play in plays if play.counts]
    albums = count_albums(plays)
    names: dict[str, str] = {}
    counts: Counter[str] = Counter()
    for play in plays:
        artist = main_artist(play.artist)
        names.setdefault(artist.casefold(), artist)
        counts[artist.casefold()] += 1
    return Stats(
        albums=albums,
        artists=[(names[key], count) for key, count in counts.most_common()],
        songs=len(plays),
        spins=sum(album.spins for album in albums),
        # Een nummer dat blijft hangen telt niet eindeloos door.
        seconds=sum(max(0.0, min(p.ended_at - p.started_at, 1800)) for p in plays),
    )


def since(plays: list[Play], start: datetime | None) -> list[Play]:
    if start is None:
        return plays
    return [play for play in plays if play.started_at >= start.timestamp()]


def forgotten(plays: list[Play], now: datetime) -> list[Album]:
    """Platen die je vaker draaide, maar al een tijd niet meer."""
    limit = (now - FORGOTTEN_AFTER).timestamp()
    return [
        album for album in count_albums(plays)
        if album.spins >= 2 and album.last_played < limit
    ]
