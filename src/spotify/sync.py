import asyncio
import threading
from time import monotonic

from spotipy.exceptions import SpotifyException

from Models.recognized_track import RecognizedTrack
from spotify.manager import NotPlayable, SpotifyManager


class SpotifySync:
    """
    Laat Spotify de plaat volgen. Er loopt steeds één opdracht tegelijk;
    komt er intussen iets nieuws, dan telt alleen het laatste.
    """

    # Langer wachten we niet op Spotify voordat een nummer in beeld komt.
    CHECK_TIMEOUT_SECONDS = 3

    def __init__(self, manager: SpotifyManager | None = None):
        self.manager = manager or SpotifyManager()
        self.started = False
        self.target: RecognizedTrack | None = None
        self.playing: RecognizedTrack | None = None
        self.task: asyncio.Task | None = None
        self.start_lock = threading.Lock()
        self.check: asyncio.Task | None = None

    def follow(self, track: RecognizedTrack | None) -> None:
        """Geef het zojuist herkende nummer door, of None bij stilte."""
        self.target = track

        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._work())

    async def is_source(self, track: RecognizedTrack) -> bool:
        """Komt dit geluid van Spotify zelf in plaats van de platenspeler?"""
        if self.playing is not None and track.is_same_as(self.playing):
            return False

        # Hangt een vorige vraag nog, stapel er dan geen nieuwe bovenop.
        if self.check is not None and not self.check.done():
            return False

        check = self.check = asyncio.create_task(self._ask_source(track))
        await asyncio.wait({check}, timeout=self.CHECK_TIMEOUT_SECONDS)
        return check.done() and check.result()

    async def _ask_source(self, track: RecognizedTrack) -> bool:
        def ask() -> bool:
            self._ensure_started()
            return self.manager.already_plays(track)

        try:
            return await asyncio.to_thread(ask)
        except Exception as error:
            print(f"[SPOTIFY] Bron niet te bepalen ({type(error).__name__})")
            return False

    def _ensure_started(self) -> None:
        with self.start_lock:
            if not self.started:
                self.manager.start()
                self.started = True

    async def stop(self) -> None:
        if self.task is not None and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def _work(self) -> None:
        while True:
            target = self.target
            started_at = monotonic()

            try:
                outcome = await asyncio.to_thread(self._apply, target)
            except SpotifyException as error:
                # De volledige tekst bevat adressen; status en reden volstaan.
                outcome = f"fout ({error.http_status}, {error.reason})"
            except Exception as error:
                outcome = f"fout ({type(error).__name__})"

            if outcome:
                name = f"{target.artist} - {target.title}" if target else "Stilte"
                print(
                    f"[SPOTIFY] {name}: {outcome} "
                    f"({monotonic() - started_at:.1f} s)"
                )

            if self.target is target:
                return

    def _apply(self, target: RecognizedTrack | None) -> str | None:
        if target is None:
            self.playing = None
            return "gepauzeerd" if self.manager.pause() else None

        if self.playing is not None and target.is_same_as(self.playing):
            # Een andere uitgave kan andere tijden hebben.
            if target.isrc != self.playing.isrc:
                return None
            return self.manager.correct(target)

        self.playing = None

        self._ensure_started()

        try:
            self.manager.play(target)
        except NotPlayable as reason:
            # Laat het vorige nummer niet doorspelen onder een ander nummer.
            self.manager.pause()
            return f"afspelen niet gestart: {reason}"

        self.playing = target
        return "afspelen gestart"
