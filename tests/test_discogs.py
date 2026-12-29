import asyncio
import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from time import time
from unittest.mock import MagicMock, patch

import requests

from discogs.library import DiscogsLibrary, LookupIncomplete
from discogs.side_guide import Phase, SideGuide
from discogs.sides import Next, Record, find_on_record, is_same_artist, parse_sides
from discogs.turntable import Turntable
from Models.recognized_track import RecognizedTrack


def tracklist(*positions, duration="4:00"):
    return [
        {"position": position, "title": f"Nummer {position}", "type_": "track",
         "duration": duration}
        for position in positions
    ]


def record(*positions, id=1, title="Album", artist="Artiest"):
    return Record(id, title, (artist,), parse_sides(tracklist(*positions)))


def place(plate, position):
    return find_on_record(plate, f"Nummer {position}", "Artiest")


def heard(title, offset=0.0, at=0.0, song_id=""):
    return RecognizedTrack(
        title=title, artist="Artiest", album="", cover_url="", isrc="", genre="",
        offset_seconds=offset, recorded_at=at, apple_song_id=song_id,
    )


class SidesTest(unittest.TestCase):
    def labels(self, *positions):
        return [side.label for side in parse_sides(tracklist(*positions))]

    def test_reads_common_positions(self):
        self.assertEqual(self.labels("A1", "A2", "B1", "B2"), ["A", "B"])
        self.assertEqual(self.labels("A", "B1", "B2", "C1"), ["A", "B", "C"])
        self.assertEqual(self.labels("A", "AA"), ["A", "AA"])
        self.assertEqual(self.labels("A1a", "A1b", "B1.1"), ["A", "B"])
        self.assertEqual(self.labels("LP1-A1", "LP1-B1", "LP2-A1"), ["A", "B", "A"])

    def test_ignores_bonus_cd_and_headings(self):
        items = [{"position": "", "title": "Kop", "type_": "heading"}]
        items += tracklist("A1", "B1", "CD1", "CD1-2", "3")
        self.assertEqual([s.label for s in parse_sides(items)], ["A", "B"])

    def test_unclear_layout_gives_nothing(self):
        self.assertEqual(self.labels("1", "2", "3"), [])
        self.assertEqual(self.labels("A1", "", "B1"), [])

    def test_parts_of_a_suite_count_when_they_have_a_position(self):
        items = [{"position": "", "title": "Suite", "type_": "index",
                  "sub_tracks": tracklist("A1a", "A1b")}] + tracklist("B1")
        self.assertEqual([len(s.songs) for s in parse_sides(items)], [2, 1])

    def test_what_happens_after_each_side(self):
        double = record("A1", "A2", "B1", "C1", "D1")
        self.assertIsNone(place(double, "A1")[0].side_end())
        ends = [place(double, p)[0].side_end() for p in ("A2", "B1", "C1", "D1")]
        self.assertEqual(
            [(end.next, end.side) for end in ends],
            [(Next.TURN, "B"), (Next.NEXT_RECORD, "C"), (Next.TURN, "D"),
             (Next.FINISHED, "")],
        )
        self.assertEqual(ends[0].first_song, "Nummer B1")
        self.assertEqual(ends[0].seconds, 240)

    def test_titles_and_artists_are_compared_loosely(self):
        plate = Record(1, "X", ("Persuader, The",), parse_sides([
            {"position": "A1", "title": "Djurgårdsbron"},
            {"position": "A2", "title": "Song (Reprise)"},
            {"position": "B1", "title": "Song"},
        ]))

        def found(title, artist="The Persuader"):
            return [p.side.songs[p.song_index].title
                    for p in find_on_record(plate, title, artist)]

        self.assertEqual(found("Djurgardsbron (2009 Remaster)"), ["Djurgårdsbron"])
        self.assertEqual(found("Song - Remastered 2011"), ["Song"])
        self.assertEqual(found("Song (feat. Iemand)"), ["Song"])
        self.assertEqual(found("Song", "Iemand Anders"), [])
        self.assertTrue(is_same_artist("Prince", ("Prince And The Revolution",)))
        self.assertTrue(is_same_artist("Nirvana", ("Nirvana (2)",)))
        self.assertFalse(is_same_artist("Queens", ("Queen",)))


class TurntableTest(unittest.TestCase):
    def test_needs_two_songs_in_order(self):
        plate = record("A1", "A2", "B1", "B2")
        table = Turntable()
        self.assertIsNone(table.update(place(plate, "A2"), True))
        table = Turntable()
        table.update(place(plate, "A1"), True)
        self.assertEqual(table.update(place(plate, "A2"), False).side, "B")
        self.assertIsNone(table.update(place(plate, "B1"), True))
        self.assertEqual(table.update(place(plate, "B2"), False).next, Next.FINISHED)

    def test_single_needs_only_one_song(self):
        single = record("A", "B")
        self.assertEqual(Turntable().update(place(single, "A"), True).side, "B")
        self.assertIsNone(Turntable().update(place(single, "A"), False))

    def test_order_tells_album_from_compilation(self):
        album = record("A1", "A2", "B1")
        other = Record(2, "Hits", ("Artiest",), parse_sides(
            [{"position": "A1", "title": "Nummer A2"}, {"position": "A2", "title": "Iets"}]
        ))
        table = Turntable()
        table.update(place(album, "A1"), True)
        both = place(album, "A2") + place(other, "A2")
        self.assertEqual(table.update(both, False).side, "B")

    def test_pressings_that_differ_give_nothing(self):
        def update(first, second):
            table = Turntable()
            table.update(place(first, "A1") + place(second, "A1"), True)
            return table.update(place(first, "A2") + place(second, "A2"), False)

        original = record("A1", "A2", "B1")
        self.assertIsNotNone(update(original, record("A1", "A2", "B1", id=2)))
        self.assertIsNone(update(original, record("A1", "A2", "A3", "B1", id=2)))

    def test_quiet_passage_keeps_the_record(self):
        plate = record("A1", "A2", "B1")
        table = Turntable()
        table.update(place(plate, "A1"), True)
        table.update(place(plate, "A2"), False)
        self.assertIsNotNone(table.update(place(plate, "A2"), True))


class SideGuideTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = patch("builtins.print")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.plate = record("A1", "A2", "B1")
        self.library = MagicMock()
        self.library.find = lambda track: find_on_record(
            self.plate, track.title, track.artist
        )
        self.phases = []
        self.guide = SideGuide(self.library, lambda phase, end: self.phases.append(phase))

    async def hear(self, track):
        self.guide.heard(track)
        await self.guide.lookup

    async def last_song(self, **extra):
        await self.hear(heard("Nummer A1"))
        await self.hear(heard("Nummer A2", at=240.0, **extra))

    async def test_announces_thirty_seconds_before_the_end(self):
        await self.last_song()
        self.guide.tick(449)
        self.assertEqual(self.phases, [])
        self.guide.tick(450)
        self.assertEqual(self.phases, [Phase.ENDING])
        self.guide.stopped(478, silent=True)
        self.assertEqual(self.phases, [Phase.ENDING, Phase.ENDED])

    async def test_lifting_the_needle_early_is_not_the_end(self):
        await self.last_song()
        self.guide.stopped(300, silent=True)
        self.assertEqual(self.phases, [])

    async def test_noisy_run_out_groove_also_ends(self):
        await self.last_song()
        self.guide.tick(500)
        self.assertEqual(self.phases, [Phase.ENDED])

    async def test_song_longer_than_discogs_says(self):
        await self.last_song()
        self.guide.tick(500)
        await self.hear(heard("Nummer A2", offset=262, at=502))
        self.guide.tick(520)
        self.assertEqual(self.phases, [Phase.ENDED, Phase.PLAYING])
        self.guide.stopped(530, silent=True)
        self.assertEqual(self.phases[-1], Phase.ENDED)

    async def test_one_wrong_position_does_not_count(self):
        await self.last_song()
        await self.hear(heard("Nummer A2", offset=30, at=270))
        await self.hear(heard("Nummer A2", offset=225, at=290))
        self.guide.tick(300)
        self.assertEqual(self.phases, [])

    async def test_apple_fills_in_a_missing_length(self):
        self.plate = Record(1, "Album", ("Artiest",), parse_sides(
            tracklist("A1", "A2", "B1", duration="")
        ))
        with patch("discogs.side_guide.requests.get") as get:
            get.return_value.json.return_value = {"results": [{"trackTimeMillis": 200_000}]}
            await self.last_song(song_id="7")
        self.guide.tick(410)
        self.assertEqual(self.phases, [Phase.ENDING])

    async def test_without_length_only_silence_counts(self):
        self.plate = Record(1, "Album", ("Artiest",), parse_sides(
            tracklist("A1", "A2", "B1", duration="")
        ))
        await self.last_song()
        self.guide.tick(9999)
        self.assertEqual(self.phases, [])
        self.guide.stopped(9999, silent=True)
        self.assertEqual(self.phases, [Phase.ENDED])

    async def test_incomplete_lookup_is_repeated(self):
        find = self.library.find
        await self.hear(heard("Nummer A1"))
        self.library.find = MagicMock(side_effect=LookupIncomplete("test"))
        await self.hear(heard("Nummer A2", at=240.0))
        self.library.find = find
        await self.hear(heard("Nummer A2", offset=12, at=252.0))
        self.guide.tick(460)
        self.assertEqual(self.phases, [Phase.ENDING])


class LibraryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = patch("builtins.print")
        patcher.start()
        self.addCleanup(patcher.stop)
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.calls = []

    def library(self, answers):
        library = DiscogsLibrary("tristan", "geheim", self.folder)
        library.PAUSE_SECONDS = 0

        def get(path, **params):
            self.calls.append(path)
            answer = answers[path.rsplit("/", 1)[-1]]
            if isinstance(answer, Exception):
                raise answer
            return answer

        library._get = get
        return library

    @staticmethod
    def collection(*formats):
        return {"pagination": {"pages": 1}, "releases": [
            {"id": number, "basic_information": {
                "title": f"Plaat {number}", "artists": [{"name": "Artiest"}],
                "cover_image": "groot", "thumb": "klein", "formats": [{"name": name}]}}
            for number, name in enumerate(formats, 1)
        ]}

    async def test_keeps_everything_on_disk(self):
        answers = {"releases": self.collection("Vinyl", "CD"),
                   "1": {"tracklist": tracklist("A1", "B1")}}
        await self.library(answers)._update()
        self.assertEqual(self.calls[1:], ["/releases/1"])

        offline = self.library({})
        await offline._update()
        self.assertEqual(offline.find(heard("Nummer A1"))[0].record.title, "Plaat 1")
        self.assertEqual(
            [(r.id, r.artist, r.cover_url) for r in offline.all_records()],
            [(1, "Artiest", "groot")],
        )
        self.assertEqual(len(self.calls), 2)
        saved = "".join(p.read_text() for p in self.folder.rglob("*.json"))
        self.assertNotIn("geheim", saved)

    async def test_new_record_is_picked_up_after_an_hour(self):
        answers = {"releases": self.collection("Vinyl"), "1": {"tracklist": []},
                   "2": {"tracklist": tracklist("A1", "B1")}}
        library = self.library(answers)
        await library._update()
        answers["releases"] = self.collection("Vinyl", "Vinyl")
        await library._update()
        self.assertEqual(len(library.all_records()), 1)
        with patch("discogs.library.time", lambda: time() + 3601):
            await library._update()
        self.assertEqual(library.find(heard("Nummer A1"))[0].record.title, "Plaat 2")

    async def test_restart_counts_the_age_of_the_saved_list(self):
        await self.library({"releases": self.collection()})._update()
        pauses = []

        async def sleep(seconds):
            pauses.append(seconds)
            raise asyncio.CancelledError

        with patch("discogs.library.time", lambda: time() + 3000), \
                patch("discogs.library.asyncio.sleep", sleep), \
                self.assertRaises(asyncio.CancelledError):
            await self.library({}).keep_up_to_date()
        self.assertAlmostEqual(pauses[0], 600, delta=5)

    async def test_find_reports_what_it_could_not_see(self):
        with self.assertRaises(LookupIncomplete):
            self.library({}).find(heard("Nummer A1"))
        library = self.library({"releases": self.collection("Vinyl"),
                                "1": requests.ConnectionError()})
        library._download_collection()
        with self.assertRaises(LookupIncomplete):
            library.find(heard("Nummer A1"))

    async def test_real_answer_from_discogs(self):
        """Vorm van api.discogs.com/releases/1, ingekort."""
        answer = json.loads("""{"title": "Stockholm", "tracklist": [
            {"duration": "4:45", "position": "A", "type_": "track", "title": "Östermalm"},
            {"duration": "6:11", "position": "B1", "type_": "track", "title": "Vasastaden"},
            {"duration": "2:49", "position": "B2", "type_": "track", "title": "Kungsholmen"},
            {"duration": "5:38", "position": "C1", "type_": "track", "title": "Södermalm"}]}""")
        self.assertEqual([s.label for s in parse_sides(answer["tracklist"])], ["A", "B", "C"])


if __name__ == "__main__":
    unittest.main()
