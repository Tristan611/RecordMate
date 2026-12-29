"""
Een hele avond platen, van herkenning tot statistiekscherm. De nummers van de drie
platen zijn de echte, en Shazam noemt steeds een ander album of een andere titel.
"""

import random

import pytest

from discogs.library import DiscogsLibrary
from history.recorder import HistoryRecorder
from history.stats import summarize
from history.store import HistoryStore
from Models.recognized_track import RecognizedTrack

RECORDS = {
    1: ("Room For Squares", "John Mayer", [
        "No Such Thing", "Why Georgia", "My Stupid Mouth", "Your Body Is A Wonderland",
        "Neon", "City Love", "83", "3x5", "Love Song For No One", "Back To You",
        "Great Indoors", "Not Myself", "St. Patrick's Day"]),
    2: ("Piss In The Wind", "Joji", [
        "Pixelated Kisses", "Cigarette", "Last Of A Dying Breed", "Love You Less",
        "If It Only Gets Better", "Love Me Better", "Piece Of You", "Hotel California",
        "Tarmac", "Forehead Touch The Ground", "Past Won't Leave My Bed", "Fade To Black",
        "Can't See Sh*t In The Club", "Sojourn", "Dykily", "Rose Colored",
        "Silhouette Man", "Fragments", "Horses To Water", "Strange Home", "Dior"]),
    3: ("52nd Street", "Billy Joel", [
        "Big Shot", "Honesty", "My Life", "Zanzibar", "Stiletto", "Rosalinda's Eyes",
        "Half A Mile Away", "Until The Night", "52nd Street"]),
    # Andere platen in de kast, met deels dezelfde nummers.
    4: ("Greatest Hits Volume I & Volume II", "Billy Joel", [
        "Piano Man", "Big Shot", "My Life", "Honesty", "Allentown"]),
    5: ("Hotel California", "Eagles", ["Hotel California", "New Kid In Town"]),
}
# Zo schrijft Shazam ze: (titel, artiest, album).
SHAZAM = {
    "Why Georgia": ("Why Georgia (Live)", "John Mayer", "Any Given Thursday"),
    "Neon": ("Neon - Live at the Nokia Theatre", "John Mayer", "Where the Light Is"),
    "3x5": ("3 x 5", "John Mayer", "Room for Squares"),
    "St. Patrick's Day": ("St. Patrick’s Day", "John Mayer", "Room for Squares"),
    "Piece Of You": ("Piece of You (feat. Giveon)", "Joji & GIVEON", "Piece of You - Single"),
    "Can't See Sh*t In The Club": ("CAN'T SEE SHIT IN THE CLUB", "Joji", "Piss In The Wind"),
    "Honesty": ("Honesty (Remastered 2011)", "Billy Joel", "The Essential Billy Joel"),
    "My Life": ("My Life", "Billy Joel", "Greatest Hits, Vol. 1 & 2"),
    "Big Shot": ("Big Shot", "Billy Joel", "Greatest Hits Volume I & Volume II"),
    "Zanzibar": ("Zanzibar - 2008 Remaster", "Billy Joel", "Live Through the Years"),
    "Until The Night": ("Until the Night", "Billy Joel", ""),
}


def shazam(title, artist, album=None):
    said = SHAZAM.get(title, (title, artist, album or "Een verzamelalbum"))
    return RecognizedTrack(
        title=said[0], artist=said[1], album=said[2], cover_url="", isrc="", genre=""
    )


def shelf(folder, records):
    library = DiscogsLibrary("iemand", "", folder)
    library._write(folder / "collectie.json", {
        "username": "iemand", "saved_at": 0,
        "releases": {
            str(key): {"title": title, "artists": [artist], "cover_url": ""}
            for key, (title, artist, _) in records.items()
        },
    })
    for key, (_, _, songs) in records.items():
        library._write(library._release_path(key), [
            {"position": f"{'AB'[n * 2 // len(songs)]}{n + 1}", "title": song}
            for n, song in enumerate(songs)
        ])
    return library


class Evening:
    def __init__(self, tmp_path, records):
        self.now = 1_800_000_000.0
        self.plays = []
        self.recorder = HistoryRecorder(
            HistoryStore(tmp_path / "geschiedenis.db"), clock=lambda: self.now
        )
        self.recorder.follow(self.keep)
        self.recorder.use_library(shelf(tmp_path / "discogs", records))

    def keep(self, plays):
        self.plays = plays

    def hear(self, track, seconds=200):
        for _ in range(3):
            self.recorder.heard(track)
            self.now += seconds / 3

    def finish(self):
        self.recorder.close()
        return summarize(self.plays)


def test_de_avond_van_drie_platen(tmp_path):
    evening = Evening(tmp_path, RECORDS)
    for key in (1, 2, 3):
        title, artist, songs = RECORDS[key]
        # Een intro die even voor iets heel anders wordt aangezien.
        evening.hear(shazam(f"Intro {key}", "Onbekende band", "Niet in de kast"), 30)
        for song in songs:
            evening.hear(shazam(song, artist))
        evening.recorder.stopped()
        evening.now += 120
    stats = evening.finish()

    assert {(album.title, album.spins, album.songs) for album in stats.albums} == {
        ("Room For Squares", 1, 13), ("Piss In The Wind", 1, 21), ("52nd Street", 1, 9),
    }
    assert stats.spins == 3
    assert stats.songs == 43
    # Wat niet meetelt, is niet weg.
    assert len(evening.plays) == 46


@pytest.mark.parametrize("seed", range(5))
def test_werkt_voor_elke_collectie(tmp_path, seed):
    """Zestig platen en van elke artiest een verzamelaar met dezelfde nummers."""
    chance = random.Random(seed)
    alphabet = "bcdfghklmnprstvz"

    def word():
        return "".join(chance.choice(alphabet) + chance.choice("aeiou") for _ in range(4))

    records = {}
    for number in range(15):
        artist = f"{word()} {word()}"
        studio = [[f"{word()} {word()}" for _ in range(9)] for _ in range(3)]
        for songs in studio:
            records[len(records) + 1] = (word(), artist, songs)
        hits = [song for songs in studio for song in chance.sample(songs, 4)]
        chance.shuffle(hits)
        records[len(records) + 1] = (f"Best of {number}", artist, hits)

    evening = Evening(tmp_path, records)
    chosen = chance.sample(sorted(records), 8)
    for key in chosen:
        _, artist, songs = records[key]
        other = chance.choice([r[0] for r in records.values() if r[1] == artist])
        for song in songs:
            evening.hear(shazam(song, artist, chance.choice([other, "Hits", ""])))
        evening.recorder.stopped()
        evening.now += 4 * 3600
    stats = evening.finish()
    assert sorted((a.title, a.spins, a.songs) for a in stats.albums) == sorted(
        (records[key][0], 1, len(records[key][2])) for key in chosen
    )


def test_andere_schrijfwijze_van_de_artiest(tmp_path):
    evening = Evening(tmp_path, {
        1: ("Missundaztood", "P!nk", ["Get The Party Started"]),
        2: ("H2O", "Daryl Hall & John Oates", ["Maneater"]),
        3: ("Deel twee", "Queen", ["Innuendo Part 2"]),
    })
    evening.hear(shazam("Get the Party Started", "Pink"))
    evening.now += 9999
    evening.hear(shazam("Maneater", "Hall & Oates"))
    evening.now += 9999
    evening.hear(shazam("Innuendo Part 1", "Queen"))
    evening.finish()
    assert [play.record and play.record.title for play in evening.plays] == [
        "Missundaztood", "H2O", None]
