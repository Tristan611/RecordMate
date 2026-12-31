import unittest
from unittest.mock import patch

from Models.recognized_track import RecognizedTrack
from spotify.manager import NotPlayable, SpotifyManager
from spotify.player import SpotifyPlayer
from spotify.search import SpotifySearch


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeSpotify:
    """Speelt af op de nagemaakte klok, met een vertraging bij het starten."""

    DURATION = 240_000

    def __init__(self, clock):
        self.clock = clock
        self.start_delay = 1.2
        self.uri = None
        self.is_playing = False
        self.anchor = (0.0, 0)
        self.queries = []
        self.starts = []
        self.seeks = []
        self.known_isrcs = {"ISRC1"}

    @property
    def progress(self):
        started_at, position = self.anchor
        if not self.is_playing:
            return position
        return position + max(0, round((self.clock() - started_at) * 1000))

    def search(self, q, type, limit):
        self.queries.append(q)
        if q.startswith("isrc:") and q[5:] not in self.known_isrcs:
            return {"tracks": {"items": []}}
        return {"tracks": {"items": [{
            "name": "Nummer", "uri": "uri:1", "duration_ms": self.DURATION,
            "artists": [{"name": "Artiest"}],
            "album": {"name": "Album", "images": []},
        }]}}

    def devices(self):
        return {"devices": [{"id": "speaker", "is_active": True}]}

    def current_playback(self):
        if self.uri is None:
            return None
        return {
            "item": {"uri": self.uri},
            "is_playing": self.is_playing,
            "progress_ms": self.progress,
            "device": {"id": "speaker"},
        }

    def start_playback(self, device_id, uris, position_ms):
        self.starts.append(position_ms)
        self.uri = uris[0]
        self.is_playing = True
        self.anchor = (self.clock() + self.start_delay, position_ms)

    def seek_track(self, position_ms):
        self.seeks.append(position_ms)
        self.anchor = (self.clock(), position_ms)

    def pause_playback(self):
        self.anchor = (self.clock(), self.progress)
        self.is_playing = False


class SpotifyManagerTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        for name, value in (
            ("monotonic", self.clock), ("sleep", self.clock.sleep)
        ):
            patcher = patch(f"spotify.manager.{name}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.spotify = FakeSpotify(self.clock)
        self.manager = SpotifyManager()
        self.manager.offset_ms = 0
        self.manager.search = SpotifySearch(self.spotify)
        self.manager.player = SpotifyPlayer(self.spotify)

    def heard(self, offset, isrc="ISRC1", seconds_ago=10):
        """De plaat was `seconds_ago` geleden op `offset` seconden."""
        return RecognizedTrack(
            title="Nummer", artist="Artiest", album="", cover_url="",
            isrc=isrc, genre="", offset_seconds=offset,
            recorded_at=self.clock() - seconds_ago,
        )

    def test_starts_where_the_record_is(self):
        self.manager.play(self.heard(60))
        self.assertEqual(self.spotify.starts, [70_000])

    def test_start_delay_is_corrected_at_once(self):
        track = self.heard(60)
        self.manager.play(track)
        self.assertEqual(
            self.spotify.progress, track.position_ms(self.clock())
        )

    def test_fine_tuning_shifts_spotify_forward(self):
        self.manager.offset_ms = 300
        self.manager.play(self.heard(60))
        self.assertEqual(self.spotify.starts, [70_300])

    def test_without_position_starts_at_beginning(self):
        self.manager.play(self.heard(None))
        self.assertEqual(self.spotify.starts, [0])
        self.assertEqual(self.spotify.seeks, [])

    def test_searches_exact_recording_first(self):
        self.manager.play(self.heard(60))
        self.assertEqual(self.spotify.queries, ["isrc:ISRC1"])

        self.manager.play(self.heard(60, isrc="ONBEKEND"))
        self.assertEqual(
            self.spotify.queries[1:],
            ["isrc:ONBEKEND", "artist:Artiest track:Nummer"],
        )

    def test_drift_is_corrected_after_two_equal_measurements(self):
        self.spotify.start_delay = 0
        self.manager.play(self.heard(60))
        moved = self.heard(90)

        self.assertIsNone(self.manager.correct(moved))
        self.clock.sleep(15)
        self.assertIsNotNone(self.manager.correct(moved))
        self.assertEqual(
            self.spotify.progress, moved.position_ms(self.clock())
        )

    def test_single_wrong_measurement_is_ignored(self):
        self.spotify.start_delay = 0
        good = self.heard(60)
        self.manager.play(good)

        for measurement in (self.heard(120), good, self.heard(20)):
            self.assertIsNone(self.manager.correct(measurement))
            self.clock.sleep(15)

        self.assertEqual(self.spotify.seeks, [])

    def test_leaves_own_choice_and_manual_pause_alone(self):
        self.manager.play(self.heard(60))
        self.spotify.seeks.clear()

        self.spotify.pause_playback()
        for _ in range(3):
            self.assertIsNone(self.manager.correct(self.heard(120)))

        self.spotify.start_playback("speaker", ["uri:eigen"], 0)
        for _ in range(3):
            self.assertIsNone(self.manager.correct(self.heard(120)))

        self.assertFalse(self.manager.pause())
        self.assertTrue(self.spotify.is_playing)
        self.assertEqual(self.spotify.seeks, [])

    def test_restarts_when_spotify_finished_but_record_did_not(self):
        self.manager.play(self.heard(60))
        self.spotify.is_playing = False
        self.spotify.anchor = (0, 0)

        self.assertIsNone(self.manager.correct(self.heard(30)))
        self.assertIsNotNone(self.manager.correct(self.heard(45)))
        self.assertEqual(self.spotify.starts[-1], 55_000)

    def test_pauses_when_record_stops(self):
        self.manager.play(self.heard(60))
        self.assertTrue(self.manager.pause())
        self.assertFalse(self.spotify.is_playing)

    def test_recognizes_own_song_with_replaced_uri(self):
        self.manager.play(self.heard(60))
        playback = self.spotify.current_playback()
        playback["item"] = {
            "uri": "uri:vervangen", "name": "Nummer",
            "artists": [{"name": "Artiest"}],
        }
        self.spotify.current_playback = lambda: playback
        self.assertTrue(self.manager.pause())

    def play_on_tv(self, name="Nummer", artist="Artiest", isrc=None):
        self.spotify.start_playback("tv", ["uri:tv"], 0)
        self.spotify.starts.clear()
        playback = self.spotify.current_playback()
        playback["item"] = {
            "uri": "uri:tv", "name": name, "artists": [{"name": artist}],
            "external_ids": {"isrc": isrc} if isrc else {},
        }
        self.spotify.current_playback = lambda: playback

    def test_hears_that_spotify_itself_is_the_source(self):
        heard = self.heard(60)
        self.assertFalse(self.manager.already_plays(heard))

        for item in (
            {"name": "Nummer - Remastered 2011"},
            {"name": "Nummer (Live)"},
            {"name": "Heel anders", "isrc": "ISRC1"},
        ):
            self.play_on_tv(**item)
            self.assertTrue(self.manager.already_plays(heard), item)

        self.play_on_tv(name="Ander nummer")
        self.assertFalse(self.manager.already_plays(heard))

    def test_own_playback_is_not_the_source(self):
        self.manager.play(self.heard(60))
        self.assertFalse(self.manager.already_plays(self.heard(60)))

    def test_does_not_interrupt_someone_elses_music(self):
        self.play_on_tv(name="Ander nummer")
        with self.assertRaisesRegex(NotPlayable, "speelt al iets anders"):
            self.manager.play(self.heard(60))
        self.assertEqual(self.spotify.starts, [])
        self.assertFalse(self.manager.pause())

    def test_says_why_it_cannot_play(self):
        self.spotify.devices = lambda: {"devices": []}
        with self.assertRaisesRegex(NotPlayable, "geen apparaat"):
            self.manager.play(self.heard(60))

        self.spotify.search = lambda **_: {"tracks": {"items": []}}
        with self.assertRaisesRegex(NotPlayable, "niet gevonden"):
            self.manager.play(self.heard(60))

    def test_does_not_start_past_the_end(self):
        with self.assertRaisesRegex(NotPlayable, "voorbij"):
            self.manager.play(self.heard(239))
        self.assertEqual(self.spotify.starts, [])


if __name__ == "__main__":
    unittest.main()
