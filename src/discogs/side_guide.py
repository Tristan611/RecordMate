"""Bepaalt wanneer de kant van een plaat bijna en helemaal is afgelopen."""

import asyncio
from collections.abc import Callable
from enum import Enum

import requests

from discogs.library import DiscogsLibrary, LookupIncomplete
from discogs.sides import SideEnd
from discogs.turntable import Turntable


class Phase(Enum):
    PLAYING = "speelt"
    ENDING = "bijna afgelopen"
    ENDED = "afgelopen"


def recording_seconds(track) -> int | None:
    """Lengte volgens Apple, voor als Discogs die niet kent."""
    if not track.apple_song_id.isdigit():
        return None
    response = requests.get(
        "https://itunes.apple.com/lookup",
        params={"id": track.apple_song_id, "country": "NL"},
        timeout=15,
    )
    response.raise_for_status()
    for item in response.json().get("results") or []:
        if item.get("trackTimeMillis"):
            return round(item["trackTimeMillis"] / 1000)
    return None


class SideGuide:
    # Zo lang voor het einde komt de aankondiging.
    LEAD_SECONDS = 30
    # Discogs en Shazam zitten er wel eens wat naast.
    MARGIN_SECONDS = 25
    # Uitloopgroef: soms kraakt die zo hard dat het nooit stil wordt.
    RUN_OUT_SECONDS = 20
    # Metingen die zo dicht bij elkaar liggen, bevestigen elkaar.
    AGREEMENT_SECONDS = 3

    def __init__(
        self,
        library: DiscogsLibrary,
        on_change: Callable[[Phase, SideEnd | None], None],
    ):
        self.library = library
        self.on_change = on_change
        self.turntable = Turntable()
        self.lookup: asyncio.Task | None = None

        self.after_stop = True
        self.phase = Phase.PLAYING
        self.forget_track()

    def forget_track(self) -> None:
        self.track = None
        self.looked_up = False
        self.starts: list[float] = []
        self.side_end: SideEnd | None = None
        self.seconds: int | None = None

    # --- aangeroepen door RecordMate --------------------------------------

    def heard(self, track) -> None:
        """Een nummer is herkend, voor het eerst of opnieuw."""
        if self.track is None or not track.is_same_as(self.track):
            self.forget_track()
            self.track = track
            self.set_phase(Phase.PLAYING)
            self.started_after_stop, self.after_stop = self.after_stop, False

        if track.offset_seconds is not None and track.recorded_at is not None:
            end = self.ends_at()
            self.starts.append(track.recorded_at - track.offset_seconds)
            if end is not None and track.recorded_at > end:
                # Het nummer speelt nog, dus de lengte klopt niet.
                self.seconds = None
                self.set_phase(Phase.PLAYING)

        if not self.looked_up and (self.lookup is None or self.lookup.done()):
            self.lookup = asyncio.create_task(self.look_up())

    def tick(self, now: float) -> None:
        end = self.ends_at()
        if end is None or self.phase is Phase.ENDED:
            return
        if now >= end + self.RUN_OUT_SECONDS:
            self.set_phase(Phase.ENDED)
        elif now >= end - self.LEAD_SECONDS:
            self.set_phase(Phase.ENDING)
        else:
            self.set_phase(Phase.PLAYING)

    def stopped(self, at: float, silent: bool) -> None:
        """De muziek stopte op tijdstip `at`, door stilte of onherkenbaar geluid."""
        if self.phase is not Phase.ENDED:
            end = self.ends_at()
            finished = (
                at >= end - self.MARGIN_SECONDS if end is not None
                # Lengte onbekend: stilte na het laatste nummer is genoeg.
                else silent and self.side_end is not None
            )
            self.set_phase(Phase.ENDED if finished else Phase.PLAYING)
        self.forget_track()
        self.after_stop = True

    # --- berekenen --------------------------------------------------------

    async def look_up(self) -> None:
        while self.track is not None and not self.looked_up:
            track, after_stop = self.track, self.started_after_stop
            try:
                placements = await asyncio.to_thread(self.library.find, track)
            except LookupIncomplete as error:
                # Bij de volgende herkenning van dit nummer opnieuw.
                print(f"[DISCOGS] Opzoeken lukt nog niet ({error}).")
                if self.track is track:
                    return
                continue

            side_end = self.turntable.update(placements, after_stop)
            if self.track is not track:
                continue
            self.looked_up = True
            self.side_end = side_end
            if side_end is None:
                return

            print(f"[DISCOGS] Laatste nummer van deze kant: {side_end.record.title}")
            self.seconds = side_end.seconds
            if self.seconds is None:
                try:
                    seconds = await asyncio.to_thread(recording_seconds, track)
                except (requests.RequestException, ValueError) as error:
                    print(f"[DISCOGS] Geen lengte gevonden ({type(error).__name__}).")
                    continue
                if self.track is track:
                    self.seconds = seconds

    def ends_at(self) -> float | None:
        if self.side_end is None or self.seconds is None or not self.starts:
            return None
        return self.started_at() + self.seconds

    def started_at(self) -> float:
        """
        Shazam kan een herhaald refrein op de verkeerde plek herkennen. Daarom
        telt de meting die het vaakst wordt bevestigd, en anders de nieuwste.
        """
        return max(
            reversed(self.starts),
            key=lambda start: sum(
                abs(start - other) <= self.AGREEMENT_SECONDS for other in self.starts
            ),
        )

    def set_phase(self, phase: Phase) -> None:
        if phase is self.phase:
            return
        self.phase = phase
        print(f"[DISCOGS] Kant {phase.value}")
        self.on_change(phase, self.side_end)
