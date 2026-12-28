import sqlite3
from datetime import datetime, timedelta

import pytest

from history.recorder import HistoryRecorder
from history.stats import count_albums, forgotten, since, summarize
from history.store import HistoryStore, Play
from Models.recognized_track import RecognizedTrack

START = datetime(2026, 12, 1, 20, 0).timestamp()


def song(title, artist="Artiest", album="Album"):
    return RecognizedTrack(title=title, artist=artist, album=album,
                           cover_url="", isrc="", genre="")


def play(title, minute, album="Album", artist="Artiest", apple=""):
    start = START + minute * 60
    return Play(start, start + 180, title, artist, album, apple_album_id=apple)


@pytest.fixture
def store(tmp_path):
    return HistoryStore(tmp_path / "data" / "geschiedenis.db")


class Player:
    def __init__(self, store):
        self.now = START
        self.store = store
        self.recorder = HistoryRecorder(store, clock=lambda: self.now)

    def hear(self, *tracks, every=12):
        for track in tracks:
            self.recorder.heard(track)
            self.now += every

    def titles(self):
        self.recorder.close()
        return [play.title for play in self.store.plays()]


def test_zelfde_nummer_achter_elkaar_telt_een_keer(store):
    player = Player(store)
    player.hear(*[song("Een")] * 15, *[song("Twee")] * 3)
    assert player.titles() == ["Een", "Twee"]
    assert store.plays()[0].ended_at == START + 15 * 12


def test_verkeerde_herkenning_ertussen_telt_niet(store):
    player = Player(store)
    player.hear(song("Een"), song("Een"), song("Fout"), song("Een"), song("Een"))
    assert player.titles() == ["Een"]


def test_pauze_in_hetzelfde_nummer_telt_niet_dubbel(store):
    player = Player(store)
    player.hear(song("Een"), song("Een"))
    player.recorder.stopped()
    player.now += 60
    player.hear(song("Een"), song("Een"))
    assert player.titles() == ["Een"]


def test_later_op_de_avond_telt_wel_opnieuw(store):
    player = Player(store)
    player.hear(song("Een"), song("Een"))
    player.recorder.stopped()
    player.now += 3600
    player.hear(song("Een"), song("Een"))
    assert player.titles() == ["Een", "Een"]


def test_lastig_nummer_dat_een_keer_herkend_is_telt_na_twintig_seconden(store):
    player = Player(store)
    player.hear(song("Lastig"), every=25)
    player.recorder.stopped()
    player.hear(song("Kort"), every=5)
    assert player.titles() == ["Lastig"]


def test_mislukt_bewaren_wordt_opnieuw_geprobeerd(store, monkeypatch):
    player = Player(store)
    add, calls = store.add, []

    def flaky(play):
        calls.append(play)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database or disk is full")
        return add(play)

    monkeypatch.setattr(store, "add", flaky)
    player.hear(song("Een"), song("Een"))
    player.recorder.writer.submit(lambda: None).result()
    player.hear(song("Een"))
    assert player.titles() == ["Een"]


def test_geschiedenis_blijft_na_herstart(store):
    store.add(play("Een", 0))
    assert [p.title for p in HistoryStore(store.path).plays()] == ["Een"]


@pytest.mark.parametrize("damage", [b"", b"kapot" * 2000])
def test_beschadigd_bestand_wordt_uit_de_kopie_hersteld(store, damage):
    store.add(play("Een", 0))
    HistoryStore(store.path).open()
    store.path.write_bytes(damage)
    repaired = HistoryStore(store.path)
    assert [p.title for p in repaired.plays()] == ["Een"]
    repaired.add(play("Twee", 5))
    assert len(repaired.plays()) == 2
    assert len(list(store.path.parent.glob("*beschadigd*"))) == bool(damage)


def test_afgebroken_schrijven_laat_de_rest_heel(store):
    store.add(play("Een", 0))
    database = sqlite3.connect(store.path)
    database.execute("DELETE FROM plays")
    database.close()  # zonder commit, zoals bij stroomuitval
    assert len(HistoryStore(store.path).plays()) == 1


def test_hele_plaat_is_een_draaibeurt():
    evening = [play(f"Nummer {n}", n * 4) for n in range(10)]
    assert count_albums(evening)[0].spins == 1
    again = [play(f"Nummer {n}", 45 + n * 4) for n in range(10)]
    assert count_albums(evening + again)[0].spins == 2
    assert count_albums(evening + [play("Nummer 11", 600)])[0].spins == 2


def test_uitgaven_gastartiesten_en_verzamelaars_horen_bij_elkaar():
    albums = count_albums([
        play("Een", 0, "Demon Days", "Gorillaz"),
        play("Twee", 4, "Demon Days (Deluxe Edition)", "Gorillaz feat. De La Soul"),
        play("Drie", 8, "Nederpop", "Doe Maar", "77"),
        play("Vier", 12, "Nederpop", "Golden Earring", "77"),
    ])
    assert [(a.title, a.artist, a.songs) for a in albums] == [
        ("Nederpop", "Diverse artiesten", 2), ("Demon Days", "Gorillaz", 2),
    ]


def test_samenvatting_en_periode():
    plays = [play("Een", 0), play("Twee", 4, artist="Ander", album="B"), play("Drie", 8)]
    stats = summarize(plays)
    assert (stats.spins, stats.songs, stats.seconds) == (2, 3, 540)
    assert stats.artists[0] == ("Artiest", 2)
    assert len(since(plays, datetime(2026, 12, 1, 20, 3))) == 2


def test_vergeten_is_vaker_gedraaid_en_lang_geleden():
    plays = [play("Een", 0), play("Een", 200), play("Nieuw", 0, "Eén keer")]
    now = datetime(2026, 12, 1, 20, 0)
    assert forgotten(plays, now + timedelta(days=10)) == []
    assert [a.title for a in forgotten(plays, now + timedelta(days=60))] == ["Album"]
