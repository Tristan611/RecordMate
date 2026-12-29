"""
Laat zien welke platen je op een dag draaide. Leest alleen en verandert niets.

    python scripts/gedraaid.py               de laatste dag dat je iets draaide
    python scripts/gedraaid.py 2026-12-29    een bepaalde dag
"""

import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR / "src"))

from dotenv import load_dotenv

from discogs.library import DiscogsLibrary
from history.collection import assign_records
from history.stats import album_key
from history.store import COLUMNS, DEFAULT_PATH, Play

# Na middernacht doordraaien hoort nog bij dezelfde avond.
DAY_STARTS_AT = timedelta(hours=5)


def day_of(play: Play):
    return (datetime.fromtimestamp(play.started_at) - DAY_STARTS_AT).date()


def name_of(play: Play) -> tuple[str, str]:
    if play.record is not None:
        return play.record.title, play.record.artist
    return play.album or "Onbekend album", play.artist


def read_plays(path: Path) -> list[Play]:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as database:
        rows = database.execute(
            f"SELECT {', '.join(COLUMNS)} FROM plays ORDER BY started_at, id"
        ).fetchall()
    return [Play(*row) for row in rows]


def report(plays: list[Play], records, day=None) -> str:
    if not plays:
        return "Er is nog niets bewaard."
    day = day or day_of(plays[-1])
    groups: dict[tuple, list[Play]] = {}
    skipped = []
    for play in assign_records(plays, records):
        if day_of(play) != day:
            continue
        if not play.counts:
            skipped.append(play)
        else:
            groups.setdefault(album_key(*name_of(play)), []).append(play)
    lines = [f"{day:%d-%m-%Y}: {len(groups)} {'plaat' if len(groups) == 1 else 'platen'}"]
    for number, songs in enumerate(groups.values(), 1):
        title, artist = name_of(songs[0])
        start, end = (
            f"{datetime.fromtimestamp(moment):%H:%M}"
            for moment in (songs[0].started_at, songs[-1].ended_at)
        )
        owned = "" if songs[0].record is not None else "  [nog niet zeker]"
        lines += ["", f"{number}. {title} - {artist} ({start}-{end}){owned}"]
        for song in songs:
            other = album_key(song.album, song.artist) != album_key(title, artist)
            lines.append(f"   {song.title}" + (
                f"  (Shazam: {song.album or 'geen album'})" if other else ""
            ))
    if skipped:
        lines += ["", "Telt niet mee, want niet gevonden in je Discogs-collectie:"]
        lines += [
            f"   {play.title} - {play.artist}  (Shazam: {play.album or 'geen album'})"
            for play in skipped
        ]
    return "\n".join(lines)


if __name__ == "__main__":
    load_dotenv(PROJECT_DIR / ".env")
    if not DEFAULT_PATH.exists():
        sys.exit(f"Geen geschiedenis gevonden in {DEFAULT_PATH}.")
    chosen_day = datetime.strptime(sys.argv[1], "%Y-%m-%d").date() if sys.argv[1:] else None
    library = DiscogsLibrary(os.getenv("DISCOGS_USERNAME", "").strip(), "")
    collection = library.saved_records()
    print(f"Collectie: {len(collection)} platen, "
          f"{sum(bool(record.songs) for record in collection)} met nummerlijst.")
    print(report(read_plays(DEFAULT_PATH), collection, chosen_day))
