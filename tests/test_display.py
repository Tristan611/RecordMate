import io
from datetime import datetime, time
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from discogs.sides import Next, Record, SideEnd
from discogs.sides import Record
from display import weather_icon
from display.cover_loader import match_album, match_search, sharp_url
from display.manager import DisplayManager
from display.overlay import is_night
from weather.manager import WeatherManager


def picture(color) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (300, 300), color).save(buffer, "PNG")
    return buffer.getvalue()


def track(title, url="https://example.invalid/a.jpg", album="Album", **ids):
    return SimpleNamespace(
        title=title, artist="Artiest", album=album, cover_url=url, **ids
    )


@pytest.fixture
def display(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        DisplayManager, "current_time", lambda self: datetime(2026, 12, 28, 20, 0)
    )
    monkeypatch.setattr(DisplayManager, "COVER_DIR", tmp_path / "hoezen")
    window = DisplayManager()
    window.requests = []

    def get(url, kind):
        window.cover_loader.waiting += 1
        window.requests.append((url.toString(), kind))

    window.cover_loader.get = get
    window.show()
    app.processEvents()
    yield window
    app.removeEventFilter(window)
    window.close()


def test_vorige_hoes_verdwijnt_direct_bij_nieuw_nummer(display):
    display.show_playing(track("Een"))
    display.cover_loader.handle("shazam", picture("red"))
    assert display.playing_page.cover is not None

    display.show_playing(track("Twee", url="", album="Ander album"))
    assert display.playing_page.cover is None
    assert display.requests[-1][1] == "zoeken"


def test_zelfde_nummer_opnieuw_houdt_de_hoes(display):
    current = track("Een")
    display.show_playing(current)
    display.cover_loader.handle("shazam", picture("red"))
    display.show_playing(current)
    assert display.playing_page.cover is not None


def test_laat_antwoord_van_vorig_nummer_telt_niet(display):
    display.show_playing(track("Een"))
    old_request = display.cover_loader.request_id
    display.show_playing(track("Twee"))

    class LateReply:
        def deleteLater(self): pass
        def property(self, name): return {"request_id": old_request, "kind": "shazam"}[name]

    display.cover_loader.on_finished(LateReply())
    assert display.playing_page.cover is None


def test_mislukte_hoes_wordt_opnieuw_geprobeerd(display):
    display.show_playing(track("Een"))
    display.cover_loader.handle("shazam", b"")
    assert display.requests[-1][1] == "zoeken"
    display.cover_loader.handle("zoeken", b"")
    assert display.cover_loader.retry.isActive()
    display.clear_track()
    assert not display.cover_loader.retry.isActive()


def test_zoekresultaat_moet_echt_kloppen():
    def item(title, artist, album, url):
        return {"trackName": title, "artistName": artist,
                "collectionName": album, "artworkUrl100": url}

    results = [
        item("DARE", "Coverband", "Demon Days", "fout-1"),
        item("DARE", "Gorillaz", "Hits", "fout-2"),
        item("DARE (feat. Shaun Ryder)", "Gorillaz", "Demon Days", "goed"),
    ]
    assert match_search(results, "DARE", "Gorillaz", "Demon Days") == "goed"
    assert match_search(results, "DARE", "Gorillaz", "Onbekend album") == ""


def test_ander_deel_of_liveplaat_is_een_ander_album():
    def found(collection, album):
        item = {"trackName": "Een", "artistName": "Artiest",
                "collectionName": collection, "artworkUrl100": "hoes"}
        return match_search([item], "Een", "Artiest", album)

    assert found("Hits (Vol. 2)", "Hits (Vol. 1)") == ""
    assert found("Album (Live)", "Album") == ""
    assert found("Album (Deluxe Edition)", "Album") == "hoes"
    assert found("Een - Single", "Een") == "hoes"


def test_albumnummer_van_shazam_wijst_de_hoes_aan():
    results = [
        {"wrapperType": "track", "collectionId": 5, "artworkUrl100": "nummer"},
        {"wrapperType": "collection", "collectionId": 6, "artworkUrl100": "ander"},
        {"wrapperType": "collection", "collectionId": 5, "artworkUrl100": "goed"},
    ]
    assert match_album(results, "5") == "goed"
    assert match_album(results, "") == ""


def test_apple_hoes_wordt_scherper_opgevraagd():
    url = "https://is1-ssl.mzstatic.com/image/thumb/x/cover.jpg/400x400cc.jpg"
    assert sharp_url(url) == url.replace("400x400", "800x800")
    assert sharp_url("https://example.invalid/400x400cc.jpg").endswith("400x400cc.jpg")


def test_volgend_nummer_van_hetzelfde_album_heeft_direct_de_hoes(display):
    display.show_playing(track("Een"))
    display.cover_loader.handle("shazam", picture("red"))
    display.requests.clear()

    display.show_playing(track("Twee", url=""))
    assert display.playing_page.cover is not None
    assert display.requests == []

    display.show_playing(track("Drie", album="Ander album"))
    assert display.playing_page.cover is None


def test_zonder_hoes_van_shazam_meteen_naar_apple(display):
    display.show_playing(track("Een", url="", apple_album_id="5", apple_song_id=""))
    assert "lookup?id=5" in display.requests[0][0]
    answer = b'{"results": [{"wrapperType": "collection", "collectionId": 5,' \
             b' "artworkUrl100": "https://example.invalid/b.jpg"}]}'
    display.cover_loader.handle("zoeken", b"")
    display.cover_loader.handle("zoeken", answer)
    display.cover_loader.handle("apple", picture("blue"))
    assert display.playing_page.cover is not None
    assert not display.cover_loader.retry.isActive()


def test_trage_shazam_hoes_start_apple_erbij(display):
    display.show_playing(track("Een"))
    assert display.cover_loader.backup.isActive()
    display.cover_loader.start_backup()
    assert display.requests[-1][1] == "zoeken"


def test_scherpe_versie_vervangt_alleen_de_gewone(display):
    display.show_playing(track("Een"))
    loader = display.cover_loader
    loader.waiting = 3
    loader.handle("shazam", picture("red"))
    loader.handle("scherp", picture("blue"))
    assert loader.shown == "scherp"
    loader.handle("apple", picture("green"))
    assert loader.shown == "scherp"


def test_nacht_loopt_over_twaalf_uur_heen():
    start, end = time(23), time(7)
    assert is_night(time(23, 0), start, end)
    assert is_night(time(3), start, end)
    assert not is_night(time(7), start, end)
    assert not is_night(time(22, 59), start, end)


def test_dimt_na_elf_uur_en_aanraken_maakt_wakker(display):
    display.current_time = lambda: datetime(2026, 12, 28, 23, 0)
    display.update_clock()
    assert display.night and display.idle_page.button.isHidden()

    press = QMouseEvent(
        QEvent.Type.MouseButtonPress, QPointF(700, 420), QPointF(700, 420),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(display.idle_page, press)
    assert not display.night
    assert display.stack.currentWidget() is display.idle_page

    display.awake_timer.stop()
    display.update_clock()
    assert display.night


def test_fout_is_zichtbaar_en_daarna_komt_de_plaat_terug(display):
    current = track("Een")
    display.show_playing(current)
    display.cover_loader.handle("shazam", picture("red"))
    display.show_error("No sound input. Check the USB cable.")
    assert display.stack.currentWidget() is display.idle_page
    assert "USB-kabel" in display.idle_page.status

    display.show_playing(current)
    assert display.stack.currentWidget() is display.playing_page
    assert display.playing_page.cover is not None
    display.clear_track()
    assert display.stack.currentWidget() is display.idle_page


def side_end(kind=Next.TURN):
    return SideEnd(kind, Record(1, "Album", ("Artiest",)), "B", "Eerste nummer")


def test_omdraaien_blijft_staan_tot_het_volgende_nummer(display):
    display.show_playing(track("Een"))
    display.cover_loader.handle("shazam", picture("red"))
    display.show_side_ending(side_end())
    assert display.playing_page.notice == "Bijna tijd om te draaien"

    display.show_side_end(side_end())
    display.clear_track()
    display.show_listening()
    assert display.stack.currentWidget() is display.turn_page
    assert display.turn_page.cover is not None

    display.show_playing(track("Twee"))
    display.hide_side_end()
    assert display.stack.currentWidget() is display.playing_page
    assert display.playing_page.notice == ""


def test_omdraaien_verdwijnt_na_aanraken_of_wachten(display):
    for dismiss in (display.turn_page.dismissed.emit, display.turn_timer.timeout.emit):
        display.show_playing(track("Een"))
        display.show_side_end(side_end(Next.FINISHED))
        display.clear_track()
        dismiss()
        assert display.stack.currentWidget() is display.idle_page


def test_weer_gebruikt_ingestelde_plaats(monkeypatch):
    calls = []

    def fake_get(url, params, timeout):
        calls.append(params)
        body = (
            {"results": [{"latitude": 52.72, "longitude": 6.47}]} if "name" in params
            else {"current": {"temperature_2m": 8.2, "weather_code": 3}}
        )
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setenv("LOCATION_NAME", "Hoogeveen")
    monkeypatch.setattr("weather.manager.requests.get", fake_get)
    weather = WeatherManager().get_weather()
    assert calls[0]["name"] == "Hoogeveen"
    assert calls[1]["latitude"] == 52.72
    assert weather.description == "Bewolkt"


def test_elke_weersomschrijving_heeft_een_icoon():
    codes = [0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73,
             75, 77, 80, 81, 82, 85, 86, 95, 96, 99]
    for code in codes:
        description = WeatherManager()._weather_description(code)
        assert weather_icon.kind_of(description) != "unknown", description


def own_record(title="52nd Street"):
    return Record(1, title, ("Artiest",), cover_url="https://example.invalid/discogs.jpg")


def test_eigen_plaat_vervangt_verzamelalbum_en_hoes(display):
    current = track("Een", album="Greatest Hits")
    display.show_playing(current)
    display.cover_loader.handle("shazam", picture("red"))
    display.show_own_record(current, own_record())
    assert display.playing_page.album == "52nd Street"
    assert display.playing_page.cover is None
    # Eerst een scherpe hoes van Apple bij precies dit album, anders die van Discogs.
    assert display.requests[-1][1] == "zoeken"
    display.cover_loader.handle("zoeken", b"")
    assert display.requests[-1][1] == "discogs"
    display.cover_loader.handle("discogs", picture("blue"))
    assert display.playing_page.cover is not None
    assert not display.cover_loader.retry.isActive()

    # Hetzelfde nummer opnieuw gemeld zet Shazams album niet terug.
    display.show_playing(current)
    assert display.playing_page.album == "52nd Street"
    assert current.album == "Greatest Hits"


def test_eigen_plaat_verandert_niets_als_shazam_goed_zit_of_te_laat_is(display):
    first = track("Een", album="52nd Street (Remastered)")
    display.show_playing(first)
    count = len(display.requests)
    display.show_own_record(first, own_record())
    assert len(display.requests) == count
    display.show_playing(track("Twee"))
    display.show_own_record(first, own_record("Oud"))
    assert display.playing_page.album == "Album"
