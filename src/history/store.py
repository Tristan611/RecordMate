"""
Bewaart wat er gedraaid is, alleen op de Pi zelf.

Het bestand staat buiten de projectmap, dus `git pull` raakt het niet en het
kan niet op GitHub belanden. SQLite maakt een nummer pas definitief als het
echt op de SD-kaart staat, zodat een stroomuitval niets halfs achterlaat.
"""

import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path.home() / ".local" / "share" / "recordmate" / "geschiedenis.db"


@dataclass(frozen=True)
class Play:
    started_at: float
    ended_at: float
    title: str
    artist: str
    album: str = ""
    genre: str = ""
    isrc: str = ""
    apple_album_id: str = ""
    # De plaat uit de eigen collectie. Wordt niet bewaard maar steeds opnieuw
    # bepaald (history/collection.py), zodat oude nummers mee verbeteren.
    record: Any = None
    # Zo ook: een plaat die niet in de collectie staat, telt niet mee.
    counts: bool = True


COLUMNS = tuple(name for name in Play.__dataclass_fields__ if name not in ("record", "counts"))


class HistoryStore:
    VERSION = 1

    def __init__(self, path: Path = DEFAULT_PATH):
        self.path = path
        self.copy_path = path.with_name(path.stem + "-kopie.db")
        self.ready = False
        self.copied_on = None

    def connect(self) -> sqlite3.Connection:
        database = sqlite3.connect(self.path, timeout=10)
        # Ook het opruimen van het hulpbestand vastleggen op de kaart.
        database.execute("PRAGMA synchronous = EXTRA")
        return database

    def open(self) -> None:
        """Eén keer bij het eerste gebruik: controleren, aanmaken en een kopie maken."""
        if self.ready:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Een leeg bestand kan overblijven als de stroom uitvalt tijdens het aanmaken.
        if self.path.exists() and self.path.stat().st_size:
            if not self.is_healthy(self.path):
                self.set_aside()
                self.restore_copy()
        else:
            self.restore_copy()

        with closing(self.connect()) as database, database:
            version = database.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                database.execute(
                    "CREATE TABLE IF NOT EXISTS plays ("
                    "id INTEGER PRIMARY KEY, started_at REAL NOT NULL,"
                    " ended_at REAL NOT NULL, title TEXT NOT NULL, artist TEXT NOT NULL,"
                    " album TEXT NOT NULL, genre TEXT NOT NULL, isrc TEXT NOT NULL,"
                    " apple_album_id TEXT NOT NULL)"
                )
                database.execute(f"PRAGMA user_version = {self.VERSION}")
        self.ready = True
        self.make_copy()

    @staticmethod
    def is_healthy(path: Path) -> bool:
        try:
            with closing(sqlite3.connect(path, timeout=10)) as database:
                return database.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        except sqlite3.OperationalError:
            # Bijvoorbeeld even op slot of een volle kaart: het bestand is niet stuk.
            raise
        except sqlite3.DatabaseError:
            return False

    def set_aside(self) -> None:
        """Een beschadigd bestand nooit weggooien; misschien is er nog iets te redden."""
        broken = self.path.with_name(
            f"{self.path.stem}-beschadigd-{datetime.now():%Y%m%d-%H%M%S}.db"
        )
        self.path.replace(broken)
        journal = Path(f"{self.path}-journal")
        if journal.exists():
            journal.replace(f"{broken}-journal")
        print(f"[HISTORY] Geschiedenis was beschadigd en staat nu in {broken}.")

    def restore_copy(self) -> None:
        if self.copy_path.exists() and self.is_healthy(self.copy_path):
            self.copy(self.copy_path, self.path)
            print("[HISTORY] Geschiedenis hersteld uit de reservekopie.")

    def make_copy(self) -> None:
        self.copy(self.path, self.copy_path)
        self.copied_on = datetime.now().date()

    @staticmethod
    def copy(source: Path, target: Path) -> None:
        # Eerst los wegschrijven, zodat er altijd één hele versie overblijft.
        temporary = target.with_suffix(".tmp")
        temporary.unlink(missing_ok=True)
        with (
            closing(sqlite3.connect(source, timeout=10)) as original,
            closing(sqlite3.connect(temporary)) as duplicate,
        ):
            original.backup(duplicate)
        with open(temporary, "rb+") as file:
            os.fsync(file.fileno())
        temporary.replace(target)

    def add(self, play: Play) -> int:
        self.open()
        if self.copied_on != datetime.now().date():
            self.make_copy()
        with closing(self.connect()) as database, database:
            return database.execute(
                f"INSERT INTO plays ({', '.join(COLUMNS)})"
                f" VALUES ({', '.join('?' * len(COLUMNS))})",
                [getattr(play, name) for name in COLUMNS],
            ).lastrowid

    def set_end(self, play_id: int, ended_at: float) -> None:
        with closing(self.connect()) as database, database:
            database.execute(
                "UPDATE plays SET ended_at = ? WHERE id = ?", (ended_at, play_id)
            )

    def plays(self) -> list[Play]:
        """Alles wat gedraaid is, oudste eerst."""
        self.open()
        with closing(self.connect()) as database:
            rows = database.execute(
                f"SELECT {', '.join(COLUMNS)} FROM plays ORDER BY started_at, id"
            ).fetchall()
        return [Play(*row) for row in rows]
