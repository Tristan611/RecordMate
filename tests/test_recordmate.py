import asyncio
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from audio.recorder import AudioError
from Models.recognized_track import RecognizedTrack
from recordmate import RecordMate
from spotify.sync import SpotifySync


def song(title, isrc=""):
    return RecognizedTrack(
        title=title, artist="Artiest", album="", cover_url="",
        isrc=isrc, genre="", offset_seconds=30.0,
    )


class RecordMateTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = patch("builtins.print")
        patcher.start()
        self.addCleanup(patcher.stop)

        with patch("recordmate.RecognitionManager"):
            self.app = RecordMate(MagicMock())

        self.app.SCAN_INTERVAL_SECONDS = 0
        self.app.SILENCE_INTERVAL_SECONDS = 0
        self.app.weather_manager = MagicMock()
        self.app.weather_manager.get_weather.return_value = None

        self.spotify = MagicMock()
        self.spotify.play.return_value = True
        self.app.spotify_sync = SpotifySync(self.spotify)

        self.app.audio_manager = MagicMock()
        self.app.audio_manager.record_sample.return_value = Path("x.wav")

    async def play_through(self, steps):
        """
        Elke stap is één ronde: een nummer, None (geen match), "stil" of
        een fout bij het opnemen. Daarna stopt de app.
        """
        steps = iter(steps)
        finished = asyncio.Event()
        loop = asyncio.get_running_loop()
        current = None

        def has_audio(*_):
            nonlocal current
            current = next(steps, "klaar")
            if current == "klaar":
                loop.call_soon_threadsafe(finished.set)
                raise AudioError("einde van de test")
            if isinstance(current, Exception):
                raise current
            return current != "stil"

        async def recognize(_):
            return current

        self.app.audio_manager.has_audio_signal.side_effect = has_audio
        self.app.recognition_manager.recognize = recognize

        # Laat Spotify elke ronde bijkomen, zodat de volgorde vastligt.
        run_pipeline = self.app.run_pipeline

        async def run_and_settle():
            try:
                await run_pipeline()
            finally:
                if self.app.spotify_sync.task:
                    await self.app.spotify_sync.task

        self.app.run_pipeline = run_and_settle

        task = asyncio.create_task(self.app.run())
        await asyncio.wait_for(finished.wait(), 5)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def test_keeps_listening_after_recording_error(self):
        await self.play_through([AudioError("weg"), song("A")])
        self.app.display.show_playing.assert_called_once()
        self.app.display.show_error.assert_not_called()

    async def test_error_screen_disappears_after_recovery(self):
        await self.play_through(
            [song("A"), *[AudioError("weg")] * 5, song("A")]
        )
        self.app.display.show_error.assert_called_once_with(
            "No sound input. Check the USB cable."
        )
        self.assertEqual(self.app.display.show_playing.call_count, 2)
        self.spotify.play.assert_called_once()

    async def test_spotify_pauses_after_silence(self):
        await self.play_through([song("A"), *["stil"] * 4])
        self.spotify.pause.assert_called_once()
        self.app.display.clear_track.assert_called_once()

    async def test_short_gap_does_not_pause(self):
        await self.play_through(
            [song("A"), "stil", "stil", "stil", song("B"), "stil"]
        )
        self.spotify.pause.assert_not_called()
        self.assertEqual(self.spotify.play.call_count, 2)

    async def test_failed_pause_is_repeated(self):
        self.spotify.pause.side_effect = [OSError("geen internet"), True]
        await self.play_through([song("A"), *["stil"] * 5])
        self.assertEqual(self.spotify.pause.call_count, 2)

    async def test_same_song_is_corrected_not_restarted(self):
        await self.play_through([song("A", "1"), song("A", "1")])
        self.spotify.play.assert_called_once()
        self.spotify.correct.assert_called_once()

    async def test_other_release_of_same_song_changes_nothing(self):
        await self.play_through([song("A", "1"), song("A", "2")])
        self.spotify.play.assert_called_once()
        self.spotify.correct.assert_not_called()
        self.app.display.show_playing.assert_called_once()

    async def test_failed_start_is_retried(self):
        self.spotify.play.side_effect = [False, True]
        await self.play_through([song("A"), song("A")])
        self.assertEqual(self.spotify.play.call_count, 2)

    async def test_recording_start_time_is_passed_on(self):
        await self.play_through([song("A")])
        track = self.spotify.play.call_args.args[0]
        self.assertIsNotNone(track.recorded_at)


if __name__ == "__main__":
    unittest.main()
