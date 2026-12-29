"""Zoekt bij het nummer dat nu speelt de plaat uit de eigen collectie."""

import time

from history.collection import assign_records
from history.store import Play


class NowPlaying:
    # Genoeg nummers ervoor om te zien welke plaat er ligt.
    REMEMBER = 12

    def __init__(self, library, clock=time.time):
        self.library = library
        self.clock = clock
        self.plays: list[Play] = []

    def find(self, track):
        """
        De plaat, of None als het nummer op geen eigen plaat staat. Kan op een
        slot wachten, dus aanroepen via asyncio.to_thread.
        """
        now = self.clock()
        self.plays = [
            *self.plays[-self.REMEMBER:],
            Play(now, now, track.title, track.artist, track.album or ""),
        ]
        return assign_records(self.plays, self.library.saved_records())[-1].record
