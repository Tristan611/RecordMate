from aiohttp_retry import ExponentialRetry
from shazamio import Shazam
from shazamio.client import HTTPClient

from Models.recognized_track import RecognizedTrack


async def _log_status(_session, _context, params) -> None:
    if params.response.status != 200:
        print(f"[SHAZAM] Server antwoordt met {params.response.status}")


async def _log_exception(_session, _context, params) -> None:
    print(f"[SHAZAM] Verbinding mislukt ({type(params.exception).__name__})")


class ShazamRecognizer:
    # Van langere opnames gebruikt Shazam alleen het midden, en dan klopt de
    # gemeten positie in het nummer niet meer.
    MAX_SECONDS = 12

    def __init__(self):
        # Standaard probeert shazamio het 20 keer met steeds langere pauzes,
        # samen al snel een halve minuut. Liever kort: er volgt vanzelf een
        # nieuwe poging met verser geluid.
        http_client = HTTPClient(
            retry_options=ExponentialRetry(
                attempts=3,
                start_timeout=0.25,
                statuses={429, 500, 502, 503, 504},
            )
        )
        http_client.trace_config.on_request_end.append(_log_status)
        http_client.trace_config.on_request_exception.append(_log_exception)
        self.shazam = Shazam(
            http_client=http_client,
            segment_duration_seconds=self.MAX_SECONDS,
        )

    async def recognize(self, audio: str | bytes):
        """Herkent een geluidsbestand (pad) of de inhoud ervan."""
        result = await self.shazam.recognize(audio)

        track = result.get("track")

        if not track or not track.get("title") or not track.get("subtitle"):
            return None

        album = ""

        for section in (track.get("sections") or []):
            if section.get("type") == "SONG":
                for item in (section.get("metadata") or []):
                    if item.get("title") == "Album":
                        album = item.get("text") or ""

        matches = result.get("matches") or [{}]
        images = track.get("images") or {}
        actions = (track.get("hub") or {}).get("actions") or []

        return RecognizedTrack(
            title=track["title"],
            artist=track["subtitle"],
            album=album,
            cover_url=images.get("coverart") or images.get("coverarthq") or "",
            isrc=track.get("isrc") or "",
            genre=(track.get("genres") or {}).get("primary") or "",
            offset_seconds=matches[0].get("offset"),
            time_skew=matches[0].get("timeskew"),
            apple_album_id=str(track.get("albumadamid") or ""),
            apple_song_id=next(
                (str(action["id"]) for action in actions if action.get("id")), ""
            ),
        )
