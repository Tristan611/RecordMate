from shazamio import Shazam

from Models.recognized_track import RecognizedTrack


class ShazamRecognizer:

    def __init__(self):
        self.shazam = Shazam()

    async def recognize(self, file_path: str):

        result = await self.shazam.recognize(file_path)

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
            apple_album_id=str(track.get("albumadamid") or ""),
            apple_song_id=next(
                (str(action["id"]) for action in actions if action.get("id")), ""
            ),
        )
