"""Maakt van losse herkenningen een nette lijst: elk gedraaid nummer één keer."""

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from history.collection import assign_records
from history.store import HistoryStore, Play


@dataclass
class Heard:
    track: Any
    started_at: float
    last_heard: float
    times: int = 1
    # Nummer in de geschiedenis; None zolang het nog niet meetelt.
    saved: Any = None


class HistoryRecorder:
    """
    Een nummer telt mee als het twee keer herkend is, of twintig seconden in
    beeld stond. Zo telt één verkeerde herkenning niet mee.
    """

    MIN_SECONDS = 20
    # Hetzelfde nummer binnen deze tijd is dezelfde keer draaien, ook als er
    # intussen een pauze of een verkeerde herkenning was.
    SAME_PLAY_SECONDS = 600

    def __init__(self, store: HistoryStore, clock=time.time):
        self.store = store
        self.on_change = None
        self.library = None
        self.records = []
        self.known: dict = {}
        self.clock = clock
        self.recent: list[Heard] = []
        self.current: Heard | None = None
        # Schrijven naar de SD-kaart kan even duren en mag het scherm niet ophouden.
        self.writer = ThreadPoolExecutor(1, "geschiedenis")

    def heard(self, track) -> None:
        """Bij elke herkenning, ook als het nummer hetzelfde is gebleven."""
        now = self.clock()
        self.recent = [
            play for play in self.recent
            if abs(now - play.last_heard) < self.SAME_PLAY_SECONDS
        ]
        play = next((p for p in self.recent if track.is_same_as(p.track)), None)
        if play is not self.current:
            self.stopped()
        if play is None:
            play = Heard(track, now, now)
            self.recent.append(play)
        else:
            play.times += 1
            play.last_heard = now
        self.current = play
        if play.saved is not None and play.saved.done() and play.saved.result() is None:
            # Bewaren mislukte (bijvoorbeeld een volle kaart): opnieuw proberen.
            play.saved = None
        if play.times >= 2 and play.saved is None:
            self.save(play)

    def stopped(self) -> None:
        """De plaat is gestopt of er begint een ander nummer."""
        play, self.current = self.current, None
        if play is None:
            return
        play.last_heard = self.clock()
        if play.saved is not None:
            self.write(self.update_end, play, play.last_heard)
        elif play.last_heard - play.started_at >= self.MIN_SECONDS:
            self.save(play)

    def follow(self, on_change) -> None:
        """
        on_change krijgt nu en na elke wijziging de hele geschiedenis. De
        aanroep komt uit een andere thread, dus gebruik een Qt-signaal.
        """
        self.on_change = on_change
        self.publish()

    def use_library(self, library) -> None:
        """Telt voortaan de platen uit de eigen Discogs-collectie."""
        self.library = library
        library.on_update = self.publish
        self.publish()

    def publish(self) -> None:
        self.write(lambda: None)

    def close(self) -> None:
        self.stopped()
        self.writer.shutdown()

    def save(self, play: Heard) -> None:
        track = play.track
        play.saved = self.write(self.store.add, Play(
            started_at=play.started_at, ended_at=play.last_heard,
            title=track.title, artist=track.artist, album=track.album or "",
            genre=track.genre or "", isrc=track.isrc or "",
            apple_album_id=track.apple_album_id or "",
        ))

    def update_end(self, play: Heard, ended_at: float) -> None:
        play_id = play.saved.result()
        if play_id is not None:
            self.store.set_end(play_id, ended_at)

    def assign(self, plays: list[Play]) -> list[Play]:
        records = self.library.saved_records()
        if records != self.records:
            self.records, self.known = records, {}
        return assign_records(plays, records, self.known)

    def write(self, action, *values):
        return self.writer.submit(self.run, action, *values)

    def run(self, action, *values):
        try:
            result = action(*values)
        except (OSError, sqlite3.Error) as error:
            print(f"[HISTORY] Bewaren mislukt ({type(error).__name__}: {error})")
            return None
        if self.on_change is not None:
            try:
                plays = self.store.plays()
                if self.library is not None:
                    plays = self.assign(plays)
                self.on_change(plays)
            except (OSError, sqlite3.Error) as error:
                print(f"[HISTORY] Lezen mislukt ({type(error).__name__}: {error})")
        return result
