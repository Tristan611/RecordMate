import asyncio
import os
from time import monotonic

from audio.listener import CHUNK_SECONDS, AudioError, AudioListener, Chunk, to_wav
from core.state import State
from core.state_manager import StateManager
from history.now_playing import NowPlaying
from history.recorder import HistoryRecorder
from discogs.library import DiscogsLibrary
from discogs.side_guide import Phase, SideGuide
from recognition.manager import RecognitionManager
from spotify.sync import SpotifySync
from core.event_manager import EventManager
from core.events import Events
from weather.manager import WeatherManager

class RecordMate:
    # Gemeten op de Pi: 1 tot 6 in stilte, een zacht intro begint rond 120.
    AUDIO_THRESHOLD = 40.0

    # Vanaf hier geldt stilte als pauze tussen twee nummers. Het geluid erna
    # telt als een nieuw nummer en wordt meteen herkend.
    GAP_SECONDS = 1
    # Vanaf hier geldt de plaat als gestopt.
    STOP_SECONDS = 5

    # Eerste poging al na 4 s geluid, daarna met steeds langere fragmenten.
    FIRST_SAMPLE_SECONDS = 4
    SAMPLE_SECONDS = 8
    # Een lastig stuk krijgt na een misser een langer fragment.
    MAX_SAMPLE_SECONDS = 12
    RETRY_SECONDS = 3
    # Herkend: af en toe opnieuw, voor het volgende nummer en de Spotify-sync.
    RECHECK_SECONDS = 12
    # Na zoveel missers op rij klopt het getoonde nummer niet meer.
    MAX_NO_MATCH_COUNT = 5
    # Na nog meer missers (bijvoorbeeld bij ruis) Shazam ontzien.
    SLOW_AFTER_COUNT = 10
    SLOW_RETRY_SECONDS = 8

    # Hapert de verbinding, dan loopt een volgende poging er alvast naast.
    # Genoeg om elke 3 s te blijven proberen tot de oudste verloopt.
    MAX_ATTEMPTS_AT_ONCE = 7
    RECOGNITION_TIMEOUT_SECONDS = 20

    WEATHER_INTERVAL_SECONDS = 60
    RESTART_SECONDS = 3

    # Pas na meerdere fouten op rij een foutscherm tonen.
    MAX_ERROR_COUNT = 3

    def __init__(self, display, history: HistoryRecorder):
        self.display = display
        self.history = history

        self.events = EventManager()
        self.state = StateManager(self.events)
        self.weather_manager = WeatherManager()
        self.recognition_manager = RecognitionManager()
        self.audio = AudioListener()
        self.spotify_sync = SpotifySync()
        self.library = DiscogsLibrary(
            os.getenv("DISCOGS_USERNAME", "").strip(),
            os.getenv("DISCOGS_TOKEN", "").strip(),
        )
        self.display.follow_library(self.library)
        self.history.use_library(self.library)
        self.now_playing = NowPlaying(self.library)
        self.own_record_task: asyncio.Task | None = None
        self.side_guide = SideGuide(
            self.library,
            lambda phase, end: self.events.emit(Events.SIDE_CHANGED, phase, end),
        )

        self.current_track = None
        self.no_match_count = 0
        self.error_count = 0

        # Het geluid sinds de laatste pauze.
        self.fragment: list[Chunk] = []
        self.heard_seconds = 0.0
        self.silent_seconds = 0.0
        self.next_attempt_at = self.FIRST_SAMPLE_SECONDS
        # Het geluid komt van Spotify (bijvoorbeeld via de tv), niet van een plaat.
        self.hears_spotify = False
        self.doubts_spotify = False

        self.attempts: set[asyncio.Task] = set()
        # Antwoorden over ouder geluid dan dit zijn achterhaald.
        self.newest_result_at = float("-inf")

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

        self.events.subscribe(
            Events.SIDE_CHANGED,
            self.on_side_changed,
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

    def register_no_match(self, message: str) -> None:
        self.no_match_count += 1
        print(f"{message} ({self.no_match_count} op rij).")

        if self.no_match_count == self.MAX_NO_MATCH_COUNT:
            self.clear_current_track(monotonic(), silent=False)

    def clear_current_track(self, stopped_at: float, silent: bool) -> None:
        self.spotify_sync.follow(None)

        if self.current_track is None:
            return

        self.side_guide.stopped(stopped_at, silent)
        self.current_track = None
        self.history.stopped()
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
        self.error_count = 0

        if self.state.current is not State.ERROR:
            return

        self.state.set(State.IDLE)

        if self.current_track is not None:
            self.display.show_playing(self.current_track)

    def on_track_changed(self, track) -> None:

        self.display.show_playing(track)

        print(
            f"[EVENT] Nieuwe track: "
            f"{track.artist} - {track.title}"
        )

    def on_side_changed(self, phase: Phase, end) -> None:
        match phase:
            case Phase.PLAYING:
                self.display.hide_side_end()
            case Phase.ENDING:
                self.display.show_side_ending(end)
            case Phase.ENDED:
                self.display.show_side_end(end)

    def on_weather_changed(self, weather):
        self.display.set_weather(
            f"{round(weather.temperature)}°C",
            weather.description,
        )

    def on_track_cleared(self) -> None:
        self.display.clear_track()
        print("[EVENT] Geen actieve track meer.")

    async def update_weather(self) -> None:
        while True:
            try:
                weather = await asyncio.to_thread(
                    self.weather_manager.get_weather
                )
                if weather:
                    self.events.emit(Events.WEATHER_CHANGED, weather)
            except Exception as error:
                print(f"[WEATHER] Fout ({type(error).__name__})")

            await asyncio.sleep(self.WEATHER_INTERVAL_SECONDS)

    def hear(self, chunk: Chunk) -> None:
        """Verwerkt een halve seconde geluid."""
        self.register_recovery()
        self.side_guide.tick(chunk.ended_at)

        if chunk.level < self.AUDIO_THRESHOLD:
            self.hear_silence(chunk)
            return

        self.silent_seconds = 0.0
        self.extend_fragment(chunk)

        if self.current_track is not None:
            self.state.set(State.PLAYING)
        elif self.hears_spotify:
            self.state.set(State.IDLE)
        elif self.attempts:
            self.state.set(State.RECOGNIZING)
        else:
            self.state.set(State.LISTENING)

        if (
            self.heard_seconds >= self.next_attempt_at
            and len(self.attempts) < self.MAX_ATTEMPTS_AT_ONCE
        ):
            self.start_attempt()

    def hear_silence(self, chunk: Chunk) -> None:
        self.silent_seconds += CHUNK_SECONDS

        if self.silent_seconds < self.GAP_SECONDS:
            # Een korte rust hoort gewoon bij het nummer.
            if self.fragment:
                self.extend_fragment(chunk)
            return

        if self.silent_seconds == self.GAP_SECONDS:
            print(f"[AUDIO] Stilte (niveau {chunk.level:.0f})")

        self.fragment = []
        self.heard_seconds = 0.0
        self.next_attempt_at = self.FIRST_SAMPLE_SECONDS
        self.no_match_count = 0

        # Steeds opnieuw, zodat een mislukte pauze van Spotify wordt herhaald.
        if self.silent_seconds % self.STOP_SECONDS == 0:
            self.hears_spotify = False
            self.cancel_attempts()
            self.clear_current_track(
                chunk.ended_at - self.silent_seconds, silent=True
            )

        # Tot de plaat echt gestopt is, blijft een lopende herkenning in beeld.
        if not self.attempts:
            self.state.set(State.IDLE)

    def extend_fragment(self, chunk: Chunk) -> None:
        self.fragment.append(chunk)
        self.heard_seconds += CHUNK_SECONDS

        max_chunks = int(self.MAX_SAMPLE_SECONDS / CHUNK_SECONDS)
        del self.fragment[:-max_chunks]

    def start_attempt(self) -> None:
        seconds = (
            self.MAX_SAMPLE_SECONDS if self.no_match_count
            else self.SAMPLE_SECONDS
        )
        sample = self.fragment[-int(seconds / CHUNK_SECONDS):]
        self.schedule_attempt(self.RETRY_SECONDS)

        task = asyncio.create_task(self.recognize(sample))
        self.attempts.add(task)
        task.add_done_callback(self.attempts.discard)

    def schedule_attempt(self, seconds: float) -> None:
        self.next_attempt_at = self.heard_seconds + seconds

    def cancel_attempts(self) -> None:
        for task in self.attempts:
            task.cancel()

    async def recognize(self, sample: list[Chunk]) -> None:
        duration = len(sample) * CHUNK_SECONDS
        ended_at = sample[-1].ended_at
        started_at = monotonic()

        try:
            track = await asyncio.wait_for(
                self.recognition_manager.recognize(to_wav(sample)),
                timeout=self.RECOGNITION_TIMEOUT_SECONDS,
            )
        except Exception as error:
            print(
                f"[SHAZAM] Fout na {monotonic() - started_at:.1f} s: "
                f"{type(error).__name__}"
            )
            return

        if ended_at <= self.newest_result_at:
            return
        self.newest_result_at = ended_at

        level = max(chunk.level for chunk in sample)
        summary = (
            f"na {monotonic() - started_at:.1f} s "
            f"({duration:.0f} s geluid, niveau {level:.0f})"
        )

        if track is None:
            self.register_no_match(f"[SHAZAM] Geen match {summary}")
            if self.no_match_count >= self.SLOW_AFTER_COUNT:
                self.schedule_attempt(self.SLOW_RETRY_SECONDS)
            return

        skew = "onbekend" if track.time_skew is None else f"{track.time_skew:+.3%}"
        print(
            f"[SHAZAM] Match {summary}: {track.artist} - {track.title}, "
            f"snelheid {skew}"
        )

        self.no_match_count = 0
        track.recorded_at = ended_at - duration

        is_spotify = await self.spotify_sync.is_source(track)
        if ended_at < self.newest_result_at:
            return

        # Net na een nummerwissel hoort Shazam nog het vorige nummer. Geloof
        # daarom pas na twee keer dat het geluid niet meer van Spotify komt.
        self.doubts_spotify = (
            self.hears_spotify and not is_spotify and not self.doubts_spotify
        )
        self.hears_spotify = is_spotify or self.doubts_spotify

        if self.hears_spotify:
            print("[SPOTIFY] Speelt dit zelf al, dus geen plaat.")
            self.clear_current_track(monotonic(), silent=False)
            self.schedule_attempt(
                self.RETRY_SECONDS if self.doubts_spotify
                else self.RECHECK_SECONDS
            )
            return

        self.on_match(track, confident=duration >= self.SAMPLE_SECONDS)

    def on_match(self, track, confident: bool) -> None:
        # Een kort fragment kan een verkeerde versie opleveren: sneller nakijken.
        # Is er intussen een nieuw nummer begonnen, dan blijft diens planning staan.
        if self.heard_seconds >= self.FIRST_SAMPLE_SECONDS:
            self.schedule_attempt(
                self.RECHECK_SECONDS if confident else self.RETRY_SECONDS
            )

        if self.current_track is None or not track.is_same_as(self.current_track):
            self.current_track = track
            self.events.emit(Events.TRACK_CHANGED, track)
            self.state.set(State.PLAYING)
            self.own_record_task = asyncio.create_task(self.show_own_record(track))

        self.history.heard(track)
        self.side_guide.heard(track)

        # Zelfde nummer: Spotify wordt alleen bijgestuurd.
        self.spotify_sync.follow(track)

    async def show_own_record(self, track) -> None:
        """Shazam noemt vaak een verzamelalbum; toon liever de plaat die er ligt."""
        try:
            record = await asyncio.to_thread(self.now_playing.find, track)
        except Exception as error:
            print(f"[DISCOGS] Eigen plaat niet gevonden ({type(error).__name__}).")
            return
        if record is not None and self.current_track is track:
            self.display.show_own_record(track, record)

    async def listen(self) -> None:
        try:
            await asyncio.to_thread(self.audio.start)
            while True:
                self.hear(await asyncio.to_thread(self.audio.read))
        finally:
            self.audio.stop()

    async def run(self):
        self.print_header()
        weather_task = asyncio.create_task(self.update_weather())
        library_task = asyncio.create_task(self.library.keep_up_to_date())

        try:
            while True:
                try:
                    await self.listen()
                except Exception as error:
                    self.register_error(error)

                self.fragment = []
                self.heard_seconds = 0.0
                self.next_attempt_at = self.FIRST_SAMPLE_SECONDS
                await asyncio.sleep(self.RESTART_SECONDS)

        except asyncio.CancelledError:
            weather_task.cancel()
            library_task.cancel()
            self.cancel_attempts()
            await self.spotify_sync.stop()
            self.history.close()
