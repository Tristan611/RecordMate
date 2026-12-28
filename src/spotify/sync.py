import asyncio
from time import monotonic

from spotipy.exceptions import SpotifyException

from Models.recognized_track import RecognizedTrack
from spotify.manager import NotPlayable, SpotifyManager


class SpotifySync:
    """
    Laat Spotify de plaat volgen. Er loopt steeds één opdracht tegelijk;
    komt er intussen iets nieuws, dan telt alleen het laatste.
    """

    def __init__(self, manager: SpotifyManager | None = None):
        self.manager = manager or SpotifyManager()
        self.started = False
        self.target: RecognizedTrack | None = None
        self.playing: RecognizedTrack | None = None
        self.task: asyncio.Task | None = None

    def follow(self, track: RecognizedTrack | None) -> None:
        """Geef het zojuist herkende nummer door, of None bij stilte."""
        self.target = track

        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._work())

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

        if not self.started:
            self.manager.start()
            self.started = True

        try:
            self.manager.play(target)
        except NotPlayable as reason:
            # Laat het vorige nummer niet doorspelen onder een ander nummer.
            self.manager.pause()
            return f"afspelen niet gestart: {reason}"

        self.playing = target
        return "afspelen gestart"
