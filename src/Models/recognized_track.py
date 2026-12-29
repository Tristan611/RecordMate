from dataclasses import dataclass


@dataclass
class RecognizedTrack:
    title: str
    artist: str
    album: str
    cover_url: str
    isrc: str
    genre: str
    confidence: float | None = None

    # Plek in het nummer (seconden) waar de opname begon, volgens Shazam.
    offset_seconds: float | None = None
    # time.monotonic() op het moment dat de opname begon.
    recorded_at: float | None = None
    # Afwijking in snelheid volgens Shazam (0.01 is 1%). Een platenspeler loopt
    # nooit precies goed, tv en Spotify wel.
    time_skew: float | None = None

    # Nummers bij Apple Music, om precies de juiste hoes op te zoeken.
    apple_album_id: str = ""
    apple_song_id: str = ""

    def is_same_as(self, other: "RecognizedTrack") -> bool:
        if self.isrc and self.isrc == other.isrc:
            return True

        # Shazam wisselt soms tussen uitgaven (en dus ISRC's) van een nummer.
        return (self.artist.casefold(), self.title.casefold()) == (
            other.artist.casefold(),
            other.title.casefold(),
        )

    def position_ms(self, now: float) -> int | None:
        """Waar de plaat op tijdstip `now` (time.monotonic()) is."""
        if self.offset_seconds is None or self.recorded_at is None:
            return None

        return round(
            (self.offset_seconds + now - self.recorded_at) * 1000
        )
