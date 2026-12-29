from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from discogs.sides import Record
from display.gems import Gem, pick
from display.manager import LEFT
from history.recorder import HistoryRecorder
from history.store import HistoryStore, Play
from tests.test_display import display, picture  # noqa: F401

NOW = datetime(2026, 12, 28, 20, 0)


def played(when, album="Album", title="Een", artist="Artiest"):
    start = when.timestamp()
    return Play(start, start + 200, title, artist, album)


def test_nieuwe_draaibeurt_komt_vanzelf_op_het_statistiekscherm(display, tmp_path):  # noqa: F811
    history = HistoryRecorder(HistoryStore(tmp_path / "geschiedenis.db"))
    display.follow_history(history)
    track = SimpleNamespace(title="Een", artist="Artiest", album="Album", genre="",
                            isrc="", apple_album_id="", is_same_as=lambda other: True)
    history.heard(track)
    history.heard(track)
    history.close()
    QTest.qWait(50)
    assert [play.title for play in display.stats_page.plays] == ["Een"]


def test_periodes(display):  # noqa: F811
    page = display.stats_page
    assert display.side_pages[LEFT][0] is page
    page.set_plays([
        played(datetime(2025, 5, 1), "Vorig jaar"),
        played(datetime(2026, 5, 1), "Mei"),
        played(datetime(2026, 12, 2), "December"),
    ])
    albums = {}
    for period in page.buttons:
        page.choose(period)
        page.grab()
        albums[period] = {album.title for album in page.stats.albums}
    assert albums == {
        "month": {"December"}, "year": {"Mei", "December"},
        "last_year": {"Vorig jaar"}, "always": {"Vorig jaar", "Mei", "December"},
    }


def test_hoes_die_later_komt_verschijnt_bij_de_volgende_veeg(display):  # noqa: F811
    page = display.stats_page
    page.set_plays([played(NOW)])
    page.grab()
    assert page.missing_cover
    display.cover_loader.store.write(
        SimpleNamespace(artist="Artiest", album="Album"), picture("red")
    )
    page.prepare()
    page.grab()
    assert not page.missing_cover


def test_parel_is_een_oude_favoriet_of_anders_ongedraaid():
    records = [Record(1, "Album", ("Artiest",)), Record(2, "Stoffig", ("Ander",))]
    assert pick([played(NOW)], records, NOW).title == "Stoffig"
    old = [played(datetime(2026, 3, 1), "Favoriet"), played(datetime(2026, 4, 1), "Favoriet")]
    assert pick([*old, played(NOW)], records, NOW).title == "Favoriet"
    assert pick([], records, NOW, skip={("album", "artiest"), ("stoffig", "ander")}) is None


def test_parel_verschijnt_en_verdwijnt_weer(display):  # noqa: F811
    page = display.idle_page
    cover = QImage()
    cover.loadFromData(picture("red"))
    page.show_gem(Gem("Stoffig", "Ander", cover))
    assert page.gem is not None
    display.grab()
    page.next_gem()
    assert page.gem is None

    page.show_gem(Gem("Stoffig", "Ander", cover))
    page.hide()
    assert page.gem is None and not page.gem_timer.isActive()


def test_geen_parel_in_de_nacht(display):  # noqa: F811
    display.idle_page.set_night(True)
    display.idle_page.show_gem(Gem("Stoffig", "Ander", QImage()))
    assert display.idle_page.gem is None


def test_hoes_van_eigen_plaat_komt_van_discogs(display, monkeypatch):  # noqa: F811
    monkeypatch.setattr("display.stats_page.download_cover", lambda record: picture("red"))
    page = display.stats_page
    record = Record(7, "52nd Street", ("Billy Joel",), cover_url="https://example.invalid/a")
    page.set_plays([replace(played(NOW, "Greatest Hits", artist="Billy Joel"), record=record)])
    page.grab()
    assert page.stats.albums[0].title == "52nd Street"
    QTest.qWait(200)
    page.grab()
    assert not page.missing_cover
