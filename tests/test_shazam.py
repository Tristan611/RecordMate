import asyncio
import unittest
from unittest.mock import AsyncMock

from recognition.shazam import ShazamRecognizer


class ShazamTest(unittest.TestCase):
    def recognize(self, **extra):
        recognizer = ShazamRecognizer.__new__(ShazamRecognizer)
        recognizer.shazam = AsyncMock()
        recognizer.shazam.recognize.return_value = {
            "track": {"title": "Een", "subtitle": "Artiest", **extra}
        }
        return asyncio.run(recognizer.recognize("x.wav"))

    def test_velden_voor_de_hoes(self):
        track = self.recognize(
            albumadamid="5",
            images={"coverarthq": "https://example.invalid/a.jpg"},
            hub={"actions": [{"type": "applemusicplay", "id": "7"}, {"type": "uri"}]},
        )
        self.assertEqual(track.cover_url, "https://example.invalid/a.jpg")
        self.assertEqual((track.apple_album_id, track.apple_song_id), ("5", "7"))

    def test_alles_mag_ontbreken(self):
        track = self.recognize()
        self.assertEqual((track.cover_url, track.apple_album_id, track.apple_song_id), ("", "", ""))
