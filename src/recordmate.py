import asyncio
from time import monotonic

from audio.manager import AudioManager
from core.state import State
from core.state_manager import StateManager
from recognition.manager import RecognitionManager
from spotify.manager import SpotifyManager
from core.event_manager import EventManager
from core.events import Events
from weather.manager import WeatherManager

class RecordMate:
    SCAN_INTERVAL_SECONDS = 5
    AUDIO_THRESHOLD = 300.0
    LEVEL_CHECK_DURATION = 1
    RECOGNITION_SAMPLE_SECONDS = 8
    RECOGNITION_TIMEOUT_SECONDS = 20

    def __init__(self, display):
        self.display = display

        self.events = EventManager()
        self.state = StateManager(self.events)
        self.weather_manager = WeatherManager()
        self.recognition_manager = RecognitionManager()
        self.audio_manager = AudioManager()
        self.spotify_manager = SpotifyManager()

        self.current_track = None
        self.no_music_count = 0
        self.max_no_music_count = 3

        self.spotify_task: asyncio.Task | None = None
        self.spotify_started = False

        self.events.subscribe(
            Events.TRACK_CHANGED,
            self.on_track_changed,
        )

        self.events.subscribe(
            Events.WEATHER_CHANGED,
            self.on_weather_changed,
        )

        self.events.subscribe(
            Events.TRACK_CLEARED,
            self.on_track_cleared,
        )

        self.events.subscribe(
            Events.STATE_CHANGED,
            self.on_state_changed,
        )

    def on_state_changed(self, state: State) -> None:
        print(f"[EVENT] State gewijzigd: {state.value}")

        match state:
            case State.IDLE:
                if self.current_track is None:
                    self.display.show_idle()

            case State.LISTENING:
                if self.current_track is None:
                    self.display.show_listening()

            case State.RECOGNIZING:
                if self.current_track is None:
                    self.display.show_recognizing()

            case State.SEARCHING:
                if self.current_track is None:
                    self.display.show_searching()

            case State.PLAYING:
                pass

            case State.ERROR:
                self.display.show_error("Something went wrong")

    def print_header(self):
        print("=" * 45)
        print("                 RecordMate")
        print("=" * 45)

    def register_no_music(self, message: str) -> None:
        self.no_music_count += 1

        print(
            f"{message} "
            f"({self.no_music_count}/{self.max_no_music_count})."
        )

        if self.no_music_count >= self.max_no_music_count:
            if self.current_track is not None:
                self.current_track = None

                self.events.emit(Events.TRACK_CLEARED)

                print("Muziek is gestopt. Huidige track is gewist.")

            self.no_music_count = 0

    def on_track_changed(self, track) -> None:

        self.display.show_playing(track)

        print(
            f"[EVENT] Nieuwe track: "
            f"{track.artist} - {track.title}"
        )
    def on_weather_changed(self, weather):
        self.display.set_weather(
            f"{round(weather.temperature)}°C",
            weather.description,
        )

    def on_track_cleared(self) -> None:
        self.display.clear_track()
        print("[EVENT] Geen actieve track meer.")

    @staticmethod
    def is_same_track(track, current_track) -> bool:
        if track.isrc and current_track.isrc:
            return track.isrc == current_track.isrc

        return (track.artist.casefold(), track.title.casefold()) == (
            current_track.artist.casefold(),
            current_track.title.casefold(),
        )

    def play_spotify(self, track) -> bool:
        if not self.spotify_started:
            self.spotify_manager.start()
            self.spotify_started = True

        return self.spotify_manager.play(track)

    async def sync_spotify(self, track) -> None:
        while track is not None:
            started_at = monotonic()
            try:
                success = await asyncio.to_thread(self.play_spotify, track)
            except Exception as error:
                outcome = f"fout ({type(error).__name__})"
            else:
                outcome = "afspelen gestart" if success else "afspelen niet gestart"

            print(
                f"[SPOTIFY] {track.artist} - {track.title}: {outcome} "
                f"({monotonic() - started_at:.1f} s)"
            )

            if self.current_track is track:
                return
            track = self.current_track

    async def run_pipeline(self):
        #
        # IDLE / AUDIO DETECTION
        #
        weather = await asyncio.to_thread(
            self.weather_manager.get_weather
        )

        if weather:
            self.events.emit(
                Events.WEATHER_CHANGED,
                weather,
            )

        self.state.set(State.IDLE)

        print("\nControleren op audiosignaal...")

        has_audio = await asyncio.to_thread(
            self.audio_manager.has_audio_signal,
            self.AUDIO_THRESHOLD,
            self.LEVEL_CHECK_DURATION,
        )

        if not has_audio:
            self.register_no_music("Geen muziek gedetecteerd")
            return

        #
        # LISTENING
        #
        self.state.set(State.LISTENING)

        print("\n[1/4] Audio opnemen...")
        print("      Live-opname wordt gestart...")

        audio_file = await asyncio.to_thread(
            self.audio_manager.record_sample,
            duration=self.RECOGNITION_SAMPLE_SECONDS,
        )

        if not audio_file.exists():
            self.state.set(State.ERROR)
            print(f"FOUT: Audiobestand niet gevonden: {audio_file}")
            return

        print(f"OK: Audio opgenomen: {audio_file}")

        #
        # RECOGNIZING
        #
        self.state.set(State.RECOGNIZING)

        print("\n[2/4] Nummer herkennen...")
        started_at = monotonic()

        try:
            recognized_track = await asyncio.wait_for(
                self.recognition_manager.recognize(audio_file),
                timeout=self.RECOGNITION_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            print(f"[SHAZAM] Time-out na {monotonic() - started_at:.1f} s")
            self.state.set(State.IDLE)
            return
        except Exception as error:
            print(
                f"[SHAZAM] Fout na {monotonic() - started_at:.1f} s: "
                f"{type(error).__name__}"
            )
            self.state.set(State.IDLE)
            return

        if recognized_track is None:
            self.register_no_music(
                f"[SHAZAM] Geen match na {monotonic() - started_at:.1f} s"
            )
            self.state.set(State.IDLE)
            return

        # Er is een geldige track herkend.
        self.no_music_count = 0

        print(
            f"[SHAZAM] Match na {monotonic() - started_at:.1f} s: "
            f"{recognized_track.artist} - {recognized_track.title}"
        )

        if (
            self.current_track is not None
            and self.is_same_track(recognized_track, self.current_track)
        ):
            print(
                "Nummer is al actief. "
                "Spotify wordt niet opnieuw gestart."
            )
            self.state.set(State.IDLE)
            return

        self.current_track = recognized_track
        self.events.emit(Events.TRACK_CHANGED, recognized_track)
        self.state.set(State.PLAYING)

        if self.spotify_task is None or self.spotify_task.done():
            self.spotify_task = asyncio.create_task(
                self.sync_spotify(recognized_track)
            )

    async def run(self):
        self.print_header()

        try:
            while True:
                await self.run_pipeline()
                await asyncio.sleep(self.SCAN_INTERVAL_SECONDS)

        except asyncio.CancelledError:
            if self.spotify_task is not None and not self.spotify_task.done():
                self.spotify_task.cancel()
                await asyncio.gather(self.spotify_task, return_exceptions=True)
