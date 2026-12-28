"""Zoekt een vergeten parel: een plaat die al een tijd niet gedraaid is."""

import os
import random
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace

import requests
from PySide6.QtCore import QObject, QThreadPool, Signal
from PySide6.QtGui import QImage

from display.record_picker import Record, load_collection
from history.stats import FORGOTTEN_AFTER, Album, album_key, count_albums, forgotten


@dataclass(frozen=True)
class Gem:
    title: str
    artist: str
    cover: QImage


def pick(plays, records, now: datetime, skip=()) -> Album | Record | None:
    """
    Liefst een plaat die je eerder vaker draaide. Zolang de geschiedenis nog
    kort is, een plaat uit de collectie die daar (al lang) niet in staat.
    """
    old = [
        album for album in forgotten(plays, now)
        if album_key(album.title, album.artist) not in skip
    ]
    if old:
        return random.choice(old)
    limit = (now - FORGOTTEN_AFTER).timestamp()
    recent = {
        album_key(album.title, album.artist)
        for album in count_albums(plays) if album.last_played >= limit
    }
    choices = [
        record for record in records
        if (key := album_key(record.title, record.artist)) not in recent and key not in skip
    ]
    return random.choice(choices) if choices else None


class GemFinder(QObject):
    found = Signal(object)

    REMEMBER = 12
    TIMEOUT_SECONDS = 15

    def __init__(self, covers, current_time, parent=None):
        super().__init__(parent)
        self.covers = covers
        self.current_time = current_time
        self.plays = []
        self.records: list[Record] = []
        self.records_from = None
        self.shown: deque = deque(maxlen=self.REMEMBER)
        self.busy = False

    def set_plays(self, plays) -> None:
        self.plays = plays

    def search(self) -> None:
        """Zoekt op de achtergrond; lukt het niet, dan blijft het rustscherm zoals het is."""
        if not self.busy:
            self.busy = True
            QThreadPool.globalInstance().start(self.run)

    def run(self) -> None:
        try:
            gem = self.find()
        except Exception as error:
            print(f"[DISPLAY] Geen vergeten parel gevonden ({type(error).__name__}).")
            gem = None
        self.busy = False
        if gem is not None:
            self.found.emit(gem)

    def find(self) -> Gem | None:
        now = self.current_time()
        choice = pick(self.plays, self.collection(now), now, self.shown)
        if choice is None:
            # Kleine collectie: na een ronde mag alles weer.
            self.shown.clear()
            return None
        self.shown.append(album_key(choice.title, choice.artist))
        cover = QImage()
        if not cover.loadFromData(self.cover_data(choice)):
            return None
        return Gem(choice.title, choice.artist, cover)

    def collection(self, now: datetime) -> list[Record]:
        username = os.getenv("DISCOGS_USERNAME", "").strip()
        if username and self.records_from != now.date():
            try:
                self.records = load_collection(
                    username, os.getenv("DISCOGS_TOKEN", "").strip()
                )
                self.records_from = now.date()
            except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                print(f"[DISPLAY] Collectie niet opgehaald ({type(error).__name__}).")
        return self.records

    def cover_data(self, choice: Album | Record) -> bytes:
        if isinstance(choice, Album):
            for artist, album in reversed(choice.names):
                data = self.covers.read(SimpleNamespace(artist=artist, album=album))
                if data:
                    return data
            return b""
        url = choice.large_cover_url
        if not url.startswith("https://"):
            return b""
        response = requests.get(
            url, headers={"User-Agent": "RecordMate/1.0"}, timeout=self.TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return response.content
