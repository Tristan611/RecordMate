import re
from time import monotonic, sleep

from core.config import Config
from spotify.auth import SpotifyAuth
from spotify.player import SpotifyPlayer
from spotify.search import SpotifySearch


class NotPlayable(Exception):
    """Spotify kan dit nummer nu niet afspelen; de tekst zegt waarom."""


def _short_title(title: str) -> str:
    """Zonder toevoegingen zoals "(Remastered 2011)" of " - Live"."""
    return re.split(r"\s+[(\[]|\s+-\s", title.casefold())[0].strip()


def _is_same_song(recognized_track, item: dict) -> bool:
    isrc = (item.get("external_ids") or {}).get("isrc")
    if isrc and isrc == recognized_track.isrc:
        return True

    heard_artist = recognized_track.artist.casefold()
    artists = [a["name"].casefold() for a in item.get("artists") or []]

    return _short_title(item.get("name") or "") == _short_title(
        recognized_track.title
    ) and any(a in heard_artist or heard_artist in a for a in artists)


class SpotifyManager:
    # Vlak na de start: Spotify heeft even nodig om te beginnen.
    START_CHECK_DELAY_SECONDS = 1.5
    START_TOLERANCE_MS = 400

    # Tijdens het nummer: pas bijsturen als twee metingen hetzelfde zeggen,
    # want Shazam kan een herhaald refrein op de verkeerde plek herkennen.
    DRIFT_TOLERANCE_MS = 1000
    DRIFT_AGREEMENT_MS = 1000

    # Is er minder dan dit over, dan is opnieuw starten niet zinvol.
    MIN_REMAINING_MS = 10_000

    def __init__(self, logger=None):
        self.logger = logger
        self.spotify = None
        self.search = None
        self.player = None

        self.offset_ms = Config().spotify_sync_offset_ms
        self.loaded_track = None
        self.pending_drift = None

    def start(self):
        if self.logger:
            self.logger.info("Connecting to Spotify...")

        auth = SpotifyAuth()

        self.spotify = auth.authenticate()
        self.search = SpotifySearch(self.spotify)
        self.player = SpotifyPlayer(self.spotify)

        if self.logger:
            self.logger.info("Spotify connected.")

    def already_plays(self, recognized_track) -> bool:
        """
        Speelt Spotify dit nummer al, zonder dat RecordMate het startte? Dan
        komt het geluid van Spotify zelf (bijvoorbeeld via de tv) en niet van
        de platenspeler.
        """
        playback = self.player.get_playback()
        return self._is_someone_elses(playback) and _is_same_song(
            recognized_track, playback.get("item") or {}
        )

    def _is_someone_elses(self, playback) -> bool:
        return bool(
            playback
            and playback.get("is_playing")
            and not self._is_ours(playback)
        )

    def play(self, recognized_track) -> None:
        """Start het nummer waar de plaat is, of geeft NotPlayable."""
        if self.search is None or self.player is None:
            raise RuntimeError(
                "SpotifyManager is niet gestart. Roep eerst start() aan."
            )

        if self._is_someone_elses(self.player.get_playback()):
            raise NotPlayable("Spotify speelt al iets anders")

        spotify_track = None

        if recognized_track.isrc:
            spotify_track = self.search.search_isrc(recognized_track.isrc)

        if spotify_track is None:
            spotify_track = self.search.search_track(
                recognized_track.artist,
                recognized_track.title,
            )

        if spotify_track is None:
            raise NotPlayable("nummer niet gevonden op Spotify")

        devices = self.player.get_devices()

        if not devices:
            raise NotPlayable(
                "geen apparaat gevonden, open Spotify op een telefoon, "
                "computer of speaker"
            )

        selected_device = next(
            (device for device in devices if device.get("is_active")),
            devices[0],
        )

        if not self._start(
            spotify_track, recognized_track, selected_device["id"]
        ):
            raise NotPlayable("de plaat is al voorbij het eind van dit nummer")

        self._check_start(recognized_track)

    def correct(self, recognized_track) -> str | None:
        """
        Vergelijkt Spotify met een nieuwe meting van hetzelfde nummer en
        stuurt zo nodig bij. Geeft terug wat er is gedaan, of None.
        """
        previous_drift, self.pending_drift = self.pending_drift, None

        expected, playback = self._compare(recognized_track)

        if expected is None or playback is None:
            return None

        remaining = self.loaded_track.duration_ms - expected
        progress = playback.get("progress_ms") or 0

        if remaining < self.MIN_REMAINING_MS:
            return None

        # Gepauzeerd halverwege: dat deed iemand zelf, dus afblijven.
        # Gestopt aan het begin of eind: Spotify was klaar, de plaat niet.
        finished = not playback["is_playing"]
        if finished and 0 < progress < self.loaded_track.duration_ms - 3000:
            return None

        drift = progress - expected

        if finished:
            # De positie staat stil; vergelijk de metingen niet onderling.
            confirmed = previous_drift == "finished"
            self.pending_drift = "finished"
        else:
            if abs(drift) <= self.DRIFT_TOLERANCE_MS:
                return None
            confirmed = (
                isinstance(previous_drift, int)
                and abs(drift - previous_drift) <= self.DRIFT_AGREEMENT_MS
            )
            self.pending_drift = drift

        if not confirmed:
            return None

        self.pending_drift = None

        if finished:
            device = playback.get("device") or {}
            if not self._start(
                self.loaded_track, recognized_track, device.get("id")
            ):
                return None
            self._check_start(recognized_track)
            return "opnieuw gestart"

        self.player.seek(max(0, self._expected_ms(recognized_track)))
        return f"{drift / 1000:+.1f} s verschil bijgestuurd"

    def pause(self) -> bool:
        """Pauzeert alleen muziek die RecordMate zelf heeft gestart."""
        if self.loaded_track is None:
            return False

        playback = self.player.get_playback()
        paused = self._is_ours(playback) and playback["is_playing"]

        if paused:
            self.player.pause()

        self.loaded_track = None
        self.pending_drift = None
        return paused

    def _expected_ms(self, recognized_track) -> int | None:
        position = recognized_track.position_ms(monotonic())
        return None if position is None else position + self.offset_ms

    def _start(self, spotify_track, recognized_track, device_id) -> bool:
        position = max(0, self._expected_ms(recognized_track) or 0)

        if position >= spotify_track.duration_ms:
            return False

        self.player.play_track(
            spotify_track.uri,
            device_id=device_id,
            position_ms=position,
        )
        self.loaded_track = spotify_track
        self.pending_drift = None
        return True

    def _check_start(self, recognized_track) -> None:
        """Haalt de opstartvertraging van Spotify er direct uit."""
        try:
            sleep(self.START_CHECK_DELAY_SECONDS)
            expected, playback = self._compare(recognized_track)

            if (
                expected is None
                or playback is None
                or not playback["is_playing"]
            ):
                return

            drift = (playback.get("progress_ms") or 0) - expected

            if abs(drift) > self.START_TOLERANCE_MS:
                self.player.seek(max(0, self._expected_ms(recognized_track)))
        except Exception as error:
            # Het nummer speelt al; een latere meting stuurt alsnog bij.
            print(f"[SPOTIFY] Startcontrole mislukt ({type(error).__name__})")

    def _compare(self, recognized_track):
        """
        Geeft (verwachte positie, afspeelstatus). De status is None als
        Spotify inmiddels iets anders speelt.
        """
        before = monotonic()
        playback = self.player.get_playback()
        halfway = (before + monotonic()) / 2

        position = recognized_track.position_ms(halfway)
        expected = None if position is None else position + self.offset_ms

        return expected, playback if self._is_ours(playback) else None

    def _is_ours(self, playback) -> bool:
        item = (playback or {}).get("item")

        if self.loaded_track is None or not item:
            return False

        if item.get("uri") == self.loaded_track.uri:
            return True

        # Spotify kan een nummer vervangen door dezelfde opname met een
        # andere URI (relinking) en meldt dat niet altijd.
        artists = item.get("artists") or [{}]
        return (item.get("name"), artists[0].get("name")) == (
            self.loaded_track.name, self.loaded_track.artist
        )
