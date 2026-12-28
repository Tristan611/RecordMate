import asyncio
from time import monotonic

from audio.manager import AudioManager
from audio.recorder import AudioError
from core.state import State
from core.state_manager import StateManager
from recognition.manager import RecognitionManager
from spotify.sync import SpotifySync
from core.event_manager import EventManager
from core.events import Events
from weather.manager import WeatherManager

class RecordMate:
    SCAN_INTERVAL_SECONDS = 5
    AUDIO_THRESHOLD = 300.0
    LEVEL_CHECK_DURATION = 1
    RECOGNITION_SAMPLE_SECONDS = 8
    RECOGNITION_TIMEOUT_SECONDS = 20

    # Na stilte sneller opnieuw meten, zodat Spotify snel mee stopt.
    SILENCE_INTERVAL_SECONDS = 1
    MAX_SILENCE_COUNT = 4
    MAX_NO_MATCH_COUNT = 3

    # Pas na meerdere fouten op rij een foutscherm tonen.
    MAX_ERROR_COUNT = 3

    def __init__(self, display):
        self.display = display

        self.events = EventManager()
        self.state = StateManager(self.events)
        self.weather_manager = WeatherManager()
        self.recognition_manager = RecognitionManager()
        self.audio_manager = AudioManager()
        self.spotify_sync = SpotifySync()

        self.current_track = None
        self.silence_count = 0
        self.no_match_count = 0
        self.error_count = 0
        self.error_message = "Something went wrong"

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
                self.display.show_error(self.error_message)

    def print_header(self):
        print("=" * 45)
        print("                 RecordMate")
        print("=" * 45)

    def register_silence(self) -> None:
        self.silence_count += 1
        print(
            f"Geen muziek gedetecteerd "
            f"({self.silence_count}/{self.MAX_SILENCE_COUNT})."
        )

        # Ook zonder huidig nummer: een mislukte pauze wordt zo herhaald.
        if self.current_track is None or (
            self.silence_count >= self.MAX_SILENCE_COUNT
        ):
            self.clear_current_track()

    def register_no_match(self, message: str) -> None:
        self.no_match_count += 1
        print(f"{message} ({self.no_match_count}/{self.MAX_NO_MATCH_COUNT}).")

        if self.no_match_count >= self.MAX_NO_MATCH_COUNT:
            self.clear_current_track()

    def clear_current_track(self) -> None:
        self.silence_count = 0
        self.no_match_count = 0
        self.spotify_sync.follow(None)

        if self.current_track is None:
            return

        self.current_track = None
        self.events.emit(Events.TRACK_CLEARED)
        print("Muziek is gestopt. Huidige track is gewist.")

    def register_error(self, error: Exception) -> None:
        self.error_count += 1
        print(
            f"[FOUT] {type(error).__name__}: {error} "
            f"({self.error_count} op rij). Nieuwe poging volgt."
        )

        if self.error_count == self.MAX_ERROR_COUNT:
            self.error_message = (
                "No sound input. Check the USB cable."
                if isinstance(error, AudioError)
                else "Something went wrong"
            )
            self.state.set(State.ERROR)

    def register_recovery(self) -> None:
        """Opnemen werkt weer; haal een eventueel foutscherm weg."""
        had_error_screen = self.state.current is State.ERROR
        self.state.set(State.IDLE)

        if had_error_screen and self.current_track is not None:
            self.display.show_playing(self.current_track)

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

        print("\nControleren op audiosignaal...")

        has_audio = await asyncio.to_thread(
            self.audio_manager.has_audio_signal,
            self.AUDIO_THRESHOLD,
            self.LEVEL_CHECK_DURATION,
        )

        self.register_recovery()

        if not has_audio:
            self.register_silence()
            return

        self.silence_count = 0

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

        # Terugrekenen vanaf het eind: arecord heeft zelf ook opstarttijd.
        recorded_at = monotonic() - self.RECOGNITION_SAMPLE_SECONDS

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
            self.register_no_match(
                f"[SHAZAM] Geen match na {monotonic() - started_at:.1f} s"
            )
            self.state.set(State.IDLE)
            return

        # Er is een geldige track herkend.
        self.no_match_count = 0
        recognized_track.recorded_at = recorded_at

        print(
            f"[SHAZAM] Match na {monotonic() - started_at:.1f} s: "
            f"{recognized_track.artist} - {recognized_track.title}"
        )

        if (
            self.current_track is not None
            and recognized_track.is_same_as(self.current_track)
        ):
            print("Nummer is al actief. Spotify wordt alleen bijgestuurd.")
            self.spotify_sync.follow(recognized_track)
            self.state.set(State.IDLE)
            return

        self.current_track = recognized_track
        self.events.emit(Events.TRACK_CHANGED, recognized_track)
        self.state.set(State.PLAYING)

        self.spotify_sync.follow(recognized_track)

    async def run(self):
        self.print_header()

        try:
            while True:
                try:
                    await self.run_pipeline()
                    self.error_count = 0
                except Exception as error:
                    self.register_error(error)

                await asyncio.sleep(
                    self.SILENCE_INTERVAL_SECONDS
                    if self.silence_count > 0 and self.current_track is not None
                    else self.SCAN_INTERVAL_SECONDS
                )

        except asyncio.CancelledError:
            await self.spotify_sync.stop()
