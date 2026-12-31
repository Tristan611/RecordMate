import importlib.util
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from discogs.library import DiscogsLibrary
from discogs.sides import Record, Song
from history.collection import assign_records
from history.now_playing import NowPlaying
from history.recorder import HistoryRecorder
from history.stats import count_albums, summarize
from history.store import HistoryStore, Play

START = datetime(2026, 12, 29, 19, 30).timestamp()


def plate(number, title, artist, *songs):
    return Record(number, title, (artist,), songs=tuple(Song(song) for song in songs))


STREET = plate(1, "52nd Street", "Billy Joel",
               "Big Shot", "Honesty", "My Life", "Zanzibar", "Stiletto")
HITS = plate(2, "Greatest Hits", "Billy Joel", "Piano Man", "My Life", "Big Shot", "Honesty")
RUMOURS = plate(3, "Rumours", "Fleetwood Mac", "Dreams", "Go Your Own Way")


def played(*songs, artist="Billy Joel", album="The Essential", start=START):
    return [
        Play(start + n * 240, start + n * 240 + 230, song, artist, album)
        for n, song in enumerate(songs)
    ]


def titles(plays, *records):
    return [p.record and p.record.title for p in assign_records(plays, list(records))]


def test_verzamelalbum_van_shazam_wordt_de_eigen_plaat():
    plays = [
        *played("Big Shot", album="Greatest Hits, Vol. 1"),
        *played("Honesty", album="The Essential", start=START + 300),
        *played("Zanzibar", album="52nd Street", start=START + 600),
    ]
    albums = count_albums(assign_records(plays, [STREET, RUMOURS]))
    assert [(a.title, a.artist, a.spins, a.songs) for a in albums] == [
        ("52nd Street", "Billy Joel", 1, 3)
    ]
    # Alleen de hoes van het juiste album telt, niet die van de verzamelaar.
    assert ("Billy Joel", "Greatest Hits, Vol. 1") not in albums[0].names
    assert albums[0].names[-1] == ("Billy Joel", "52nd Street")


def test_nummer_op_twee_eigen_platen_volgt_de_rest():
    songs = played("Big Shot", "Honesty", "My Life", "Zanzibar", album="Greatest Hits")
    assert titles(songs, STREET, HITS) == ["52nd Street"] * 4
    songs = played("Piano Man", "My Life", "Big Shot", album="52nd Street")
    assert titles(songs, STREET, HITS) == ["Greatest Hits"] * 3
    # Alles staat op beide platen: de volgorde beslist.
    assert titles(played("Honesty", "My Life", album="Greatest Hits"),
                  STREET, HITS) == ["52nd Street"] * 2


def test_los_nummer_op_twee_platen_volgt_shazam():
    assert titles(played("My Life", album="Greatest Hits"), STREET, HITS) == ["Greatest Hits"]
    assert titles(played("My Life", album="52nd Street"), HITS, STREET) == ["52nd Street"]


def test_andere_plaat_erna_wordt_niet_meegetrokken():
    plays = [*played("Big Shot", "Honesty"),
             *played("Dreams", artist="Fleetwood Mac", start=START + 900)]
    assert titles(plays, STREET, RUMOURS) == ["52nd Street"] * 2 + ["Rumours"]


def test_niet_in_de_collectie_telt_niet_tot_de_plaat_erbij_komt():
    plays = [*played("Thriller", artist="Michael Jackson", album="Thriller"),
             *played("Big Shot", "Honesty", start=START + 300)]
    stats = summarize(assign_records(plays, [STREET]))
    assert [album.title for album in stats.albums] == ["52nd Street"]
    assert (stats.songs, stats.artists) == (2, [("Billy Joel", 2)])
    new = plate(8, "Thriller", "Michael Jackson", "Thriller")
    assert summarize(assign_records(plays, [STREET, new])).songs == 3


def test_zonder_complete_collectie_verdwijnt_er_niets():
    plays = played("Honesty", album="The Essential")
    assert summarize(assign_records(plays, [])).songs == 1
    bare = Record(1, "52nd Street", ("Billy Joel",))
    assert summarize(assign_records(plays, [bare])).albums[0].title == "The Essential"


def test_onbekende_titel_van_dezelfde_artiest_hoort_bij_de_plaat():
    assert titles(played("Big Shot", "Heel anders geschreven", "My Life"), STREET) == [
        "52nd Street"] * 3
    plays = [*played("Big Shot"), *played("Intro", artist="Ander", start=START + 240)]
    assert titles(plays, STREET) == ["52nd Street", None]


def test_zonder_nummerlijst_telt_de_albumnaam():
    bare = Record(1, "52nd Street", ("Billy Joel",))
    assert titles(played("Honesty", album="52nd Street (Remastered)"), bare) == ["52nd Street"]


def test_twee_persingen_zijn_een_plaat():
    second = plate(9, "52nd Street", "Billy Joel", "Big Shot", "Honesty")
    plays = assign_records(played("Big Shot", "Honesty", "My Life"), [second, STREET])
    assert len(count_albums(plays)) == 1


def test_oude_nummers_verbeteren_zodra_de_collectie_er_is(tmp_path):
    store = HistoryStore(tmp_path / "geschiedenis.db")
    for play in played("Big Shot", "Honesty"):
        store.add(play)
    seen = []
    recorder = HistoryRecorder(store)
    recorder.follow(seen.append)
    library = SimpleNamespace(saved_records=lambda: [], on_update=None)
    recorder.use_library(library)
    recorder.writer.submit(lambda: None).result()
    library.saved_records = lambda: [STREET]
    library.on_update()
    recorder.close()
    assert [play.record for play in seen[1]] == [None, None]
    assert [play.record for play in seen[2]] == [STREET, STREET]
    # Wat Shazam noemde blijft onveranderd bewaard.
    assert [play.album for play in store.plays()] == ["The Essential"] * 2


def test_bewaarde_platen_komen_zonder_internet(tmp_path, monkeypatch):
    library = DiscogsLibrary("iemand", "", tmp_path)
    monkeypatch.setattr(library, "_get", None)
    info = {"title": "52nd Street", "artists": ["Billy Joel"], "cover_url": ""}
    library._write(tmp_path / "collectie.json", {
        "username": "iemand", "saved_at": 0,
        "releases": {"1": info, "2": info, "3": info},
    })
    # Posities zonder kant zijn voor het seintje onbruikbaar, voor het tellen niet.
    library._write(library._release_path(1), [{"position": "1", "title": "Big Shot"}])
    library._release_path(2).write_text("{kapot")
    records = library.saved_records()
    assert [[song.title for song in r.songs] for r in records] == [["Big Shot"], [], []]


def test_overzicht_leest_alleen(tmp_path):
    path = Path(__file__).parents[1] / "scripts" / "gedraaid.py"
    spec = importlib.util.spec_from_file_location("gedraaid", path)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    store = HistoryStore(tmp_path / "geschiedenis.db")
    for play in [*played("Big Shot", album="Greatest Hits"),
                 *played("Dreams", artist="Ander", album="B", start=START + 5 * 3600)]:
        store.add(play)
    before = store.path.read_bytes()
    text = script.report(script.read_plays(store.path), [STREET])
    assert "29-12-2026: 1 plaat" in text
    assert "1. 52nd Street - Billy Joel (19:30-19:33)" in text
    assert "Big Shot  (Shazam: Greatest Hits)" in text
    assert "Dreams - Ander  (Shazam: B)" in text.split("Telt niet mee")[1]
    assert store.path.read_bytes() == before


def test_wat_nu_speelt_volgt_de_plaat_die_er_ligt():
    now = NowPlaying(SimpleNamespace(saved_records=lambda: [STREET, HITS]), clock=lambda: START)

    def find(title):
        return now.find(SimpleNamespace(title=title, artist="Billy Joel", album="Greatest Hits"))

    assert find("Zanzibar") is STREET
    assert find("My Life") is STREET
