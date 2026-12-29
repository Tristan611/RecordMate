import asyncio
import io
import unittest
import wave
from unittest.mock import MagicMock, patch

from audio.listener import CHUNK_SECONDS, AudioError, Chunk
from discogs.sides import Record, find_on_record, parse_sides
from Models.recognized_track import RecognizedTrack
from recordmate import RecordMate
from spotify.manager import NotPlayable
from spotify.sync import SpotifySync

LOUD = (1400).to_bytes(2, "little") * 100
INTRO = (120).to_bytes(2, "little") * 100
QUIET = (6).to_bytes(2, "little") * 100


def song(title, isrc=""):
    return RecognizedTrack(
        title=title, artist="Artiest", album="", cover_url="",
        isrc=isrc, genre="", offset_seconds=30.0,
    )


class RecordMateTest(unittest.IsolatedAsyncioTestCase):
    """Speelt halve seconden geluid af op een nagemaakte klok."""

    def setUp(self):
        patcher = patch("builtins.print")
        patcher.start()
        self.addCleanup(patcher.stop)

        with patch("recordmate.RecognitionManager"):
            self.app = RecordMate(MagicMock(), MagicMock())
        self.display = self.app.display
        self.app.library.username = ""
        self.app.weather_manager = MagicMock()
        self.app.weather_manager.get_weather.return_value = None

        self.spotify = MagicMock()
        self.spotify.already_plays.return_value = False
        self.app.spotify_sync = SpotifySync(self.spotify)

        self.now = 0.0
        self.answers = []      # (tijdstip, future, antwoord)
        self.requested_at = []
        self.sample_seconds = []
        self.delay = 1.0
        self.playing = None    # wat Shazam zou herkennen
        self.app.recognition_manager.recognize = self.fake_shazam

    async def fake_shazam(self, wav):
        with wave.open(io.BytesIO(wav)) as recording:
            samples = recording.getnframes()
        self.sample_seconds.append(samples / len(LOUD) * 4 * CHUNK_SECONDS)
        self.requested_at.append(self.now)
        future = asyncio.get_running_loop().create_future()
        self.answers.append((self.now + self.delay, future, self.playing))
        return await future

    async def settle(self):
        for _ in range(5):
            await asyncio.sleep(0)
        if self.app.spotify_sync.check:
            await self.app.spotify_sync.check
            for _ in range(5):
                await asyncio.sleep(0)
        if self.app.spotify_sync.task:
            await self.app.spotify_sync.task

    async def play(self, playing, seconds, sound=LOUD):
        """Laat `seconds` geluid horen; playing "stil" is stilte."""
        self.playing = None if playing == "stil" else playing
        data = QUIET if playing == "stil" else sound

        for _ in range(int(seconds / CHUNK_SECONDS)):
            self.now += CHUNK_SECONDS
            for answer in [a for a in self.answers if a[0] <= self.now]:
                self.answers.remove(answer)
                _, future, result = answer
                if future.done():
                    continue
                if isinstance(result, Exception):
                    future.set_exception(result)
                else:
                    future.set_result(result)
            await self.settle()
            self.app.hear(Chunk(data, self.now))
            await self.settle()

    async def test_recognizes_within_six_seconds(self):
        await self.play(song("A"), 5.5)
        self.display.show_playing.assert_called_once()

    async def test_own_record_replaces_compilation(self):
        record = object()
        self.app.now_playing.find = lambda track: record
        track = song("A")
        await self.play(track, 5.5)
        await self.app.own_record_task
        self.display.show_own_record.assert_called_once_with(track, record)

    async def test_position_counts_from_start_of_sample(self):
        await self.play("stil", 10)
        await self.play(song("A"), 6)
        track = self.spotify.play.call_args.args[0]
        self.assertEqual(track.recorded_at, 10.0)

    async def test_music_from_spotify_itself_is_not_a_record(self):
        self.spotify.already_plays.return_value = True
        await self.play(song("A"), 30)
        await self.play(song("B"), 30)

        self.display.show_playing.assert_not_called()
        self.app.history.heard.assert_not_called()
        self.spotify.play.assert_not_called()

        # Daarna gaat er wel een plaat op.
        await self.play("stil", 5)
        self.spotify.already_plays.return_value = False
        await self.play(song("C"), 6)
        self.display.show_playing.assert_called_once()

    async def test_song_change_on_spotify_is_not_a_record(self):
        self.spotify.already_plays.side_effect = (
            [True, False] + [True] * 20
        )
        await self.play(song("A"), 40)
        self.display.show_playing.assert_not_called()

    async def test_switching_from_spotify_to_record_without_pause(self):
        self.spotify.already_plays.return_value = True
        await self.play(song("A"), 20)
        self.spotify.already_plays.return_value = False
        await self.play(song("B"), 20)
        self.assertEqual(self.app.current_track.title, "B")

    async def test_unreachable_spotify_does_not_hide_the_record(self):
        self.spotify.already_plays.side_effect = OSError("geen internet")
        await self.play(song("A"), 6)
        self.display.show_playing.assert_called_once()

    async def test_soft_intro_counts_as_music(self):
        await self.play("stil", 3)
        await self.play(song("A"), 5.5, INTRO)
        self.display.show_playing.assert_called_once()

    async def test_difficult_song_gets_longer_sample(self):
        await self.play(None, 17)
        self.assertEqual(self.sample_seconds, [4, 7, 10, 12, 12])

    async def test_known_song_uses_short_sample(self):
        await self.play(song("A"), 40)
        self.assertEqual(max(self.sample_seconds), 8)

    async def test_keeps_trying_while_connection_hangs(self):
        self.delay = 1000
        await self.play(song("A"), 19)
        self.delay = 1
        await self.play(song("A"), 4.5)
        self.display.show_playing.assert_called_once()

    async def test_slow_server_does_not_block_next_attempts(self):
        self.delay = 16
        await self.play(song("A"), 11)
        self.assertEqual(self.requested_at, [4, 7, 10])
        self.delay = 1
        await self.play(song("A"), 9.5)
        self.display.show_playing.assert_called_once()

    async def test_failed_request_is_followed_by_new_attempt(self):
        await self.play(OSError("geen internet"), 5)
        await self.play(song("A"), 4)
        self.display.show_playing.assert_called_once()

    async def test_stops_after_five_seconds_of_silence(self):
        await self.play(song("A"), 10)
        await self.play("stil", 4.5)
        self.display.clear_track.assert_not_called()
        await self.play("stil", 0.5)
        self.display.clear_track.assert_called_once()
        self.spotify.pause.assert_called_once()

    async def test_gap_between_songs_is_not_a_stop(self):
        await self.play(song("A"), 30)
        await self.play("stil", 4)
        await self.play(song("B"), 5.5)
        self.display.clear_track.assert_not_called()
        self.spotify.pause.assert_not_called()
        self.assertEqual(self.app.current_track.title, "B")

    async def test_late_answer_does_not_show_song_after_stop(self):
        self.delay = 12
        await self.play(song("A"), 5)
        await self.play("stil", 20)
        self.display.show_playing.assert_not_called()

    async def test_older_answer_does_not_replace_newer_one(self):
        self.delay = 20
        await self.play(song("A"), 5)
        await self.play("stil", 2)
        self.delay = 1
        await self.play(song("B"), 25)
        self.assertEqual(self.app.current_track.title, "B")
        self.display.show_playing.assert_called_once()

    async def test_song_change_without_gap_is_found(self):
        await self.play(song("A"), 30)
        await self.play(song("B"), 14)
        self.assertEqual(self.app.current_track.title, "B")

    async def test_same_song_is_corrected_not_restarted(self):
        await self.play(song("A", "1"), 40)
        self.spotify.play.assert_called_once()
        self.spotify.correct.assert_called()
        self.display.show_playing.assert_called_once()

    async def test_other_release_of_same_song_changes_nothing(self):
        await self.play(song("A", "1"), 6)
        await self.play(song("A", "2"), 20)
        self.spotify.play.assert_called_once()
        self.spotify.correct.assert_not_called()
        self.display.show_playing.assert_called_once()

    async def test_noise_clears_song_and_spares_shazam(self):
        await self.play(song("A"), 30)
        await self.play(None, 35)
        self.display.clear_track.assert_called_once()

        self.requested_at.clear()
        await self.play(None, 60)
        self.assertLessEqual(len(self.requested_at), 12)

    async def test_tells_when_to_turn_the_record(self):
        tracks = [
            {"position": position, "title": title, "duration": "1:00"}
            for position, title in (("A1", "A"), ("A2", "B"), ("B1", "C"))
        ]
        record = Record(1, "Album", ("Artiest",), parse_sides(tracks))
        self.app.library.find = lambda track: find_on_record(
            record, track.title, track.artist
        )
        # Shazam hoort elk nummer hier vanaf seconde 30.
        await self.play(song("A"), 10)
        await self.play("stil", 2)
        await self.play(song("B"), 6)
        await self.app.side_guide.lookup
        await self.play(song("B"), 20)
        self.display.show_side_ending.assert_called_once()
        self.display.show_side_end.assert_not_called()

        await self.play("stil", 5)
        self.assertEqual(self.display.show_side_end.call_args.args[0].side, "B")
        # Eerst het omdraaien, want daarna wist het scherm de hoes.
        names = [call[0] for call in self.display.method_calls]
        self.assertLess(names.index("show_side_end"), names.index("clear_track"))

    async def test_failed_pause_is_repeated(self):
        await self.play(song("A"), 10)
        self.spotify.pause.side_effect = [OSError("geen internet"), True]
        await self.play("stil", 10)
        self.assertEqual(self.spotify.pause.call_count, 2)

    async def test_failed_spotify_start_is_retried(self):
        self.spotify.play.side_effect = [NotPlayable("geen apparaat"), None]
        await self.play(song("A"), 9)
        self.assertEqual(self.spotify.play.call_count, 2)

    async def test_keeps_listening_after_errors(self):
        self.app.RESTART_SECONDS = 0
        self.app.current_track = song("A")
        finished = asyncio.Event()
        loop = asyncio.get_running_loop()
        steps = iter([AudioError("weg")] * 4 + [Chunk(QUIET, 0.0)])

        def read():
            step = next(steps, None)
            if step is None:
                loop.call_soon_threadsafe(finished.set)
                raise AudioError("einde van de test")
            if isinstance(step, Exception):
                raise step
            return step

        self.app.audio = MagicMock()
        self.app.audio.read = read
        task = asyncio.create_task(self.app.run())
        await asyncio.wait_for(finished.wait(), 5)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

        self.display.show_error.assert_called_once_with(
            "No sound input. Check the USB cable."
        )
        self.display.show_playing.assert_called_once()


if __name__ == "__main__":
    unittest.main()
