import io
from datetime import datetime, time
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from display import weather_icon
from display.cover_loader import cover_urls, match_search
from display.manager import DisplayManager
from display.overlay import is_night
from weather.manager import WeatherManager


def picture(color) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (300, 300), color).save(buffer, "PNG")
    return buffer.getvalue()


def track(title, url="https://example.invalid/a.jpg"):
    return SimpleNamespace(title=title, artist="Artiest", album="Album", cover_url=url)


@pytest.fixture
def display(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        DisplayManager, "current_time", lambda self: datetime(2026, 12, 28, 20, 0)
    )
    window = DisplayManager()
    window.requests = []
    window.cover_loader.get = lambda url, kind: window.requests.append((url.toString(), kind))
    window.show()
    app.processEvents()
    yield window
    app.removeEventFilter(window)
    window.close()


def test_vorige_hoes_verdwijnt_direct_bij_nieuw_nummer(display):
    display.show_playing(track("Een"))
    display.cover_loader.handle("cover", picture("red"))
    assert display.playing_page.cover is not None

    display.show_playing(track("Twee", url=""))
    assert display.playing_page.cover is None
    assert display.requests[-1][1] == "search"


def test_zelfde_nummer_opnieuw_houdt_de_hoes(display):
    current = track("Een")
    display.show_playing(current)
    display.cover_loader.handle("cover", picture("red"))
    display.show_playing(current)
    assert display.playing_page.cover is not None


def test_laat_antwoord_van_vorig_nummer_telt_niet(display):
    display.show_playing(track("Een"))
    old_request = display.cover_loader.request_id
    display.show_playing(track("Twee"))

    class LateReply:
        def deleteLater(self): pass
        def property(self, name): return {"request_id": old_request, "kind": "cover"}[name]

    display.cover_loader.on_finished(LateReply())
    assert display.playing_page.cover is None


def test_mislukte_hoes_wordt_opnieuw_geprobeerd(display):
    display.show_playing(track("Een"))
    display.cover_loader.handle("cover", b"")
    assert display.requests[-1][1] == "search"
    display.cover_loader.handle("search", b"")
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


def test_apple_hoes_wordt_scherper_opgevraagd():
    url = "https://is1-ssl.mzstatic.com/image/thumb/x/cover.jpg/400x400cc.jpg"
    assert cover_urls(url) == [url.replace("400x400", "800x800"), url]
    assert cover_urls("") == []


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
    display.cover_loader.handle("cover", picture("red"))
    display.show_error("No sound input. Check the USB cable.")
    assert display.stack.currentWidget() is display.idle_page
    assert "USB-kabel" in display.idle_page.status

    display.show_playing(current)
    assert display.stack.currentWidget() is display.playing_page
    assert display.playing_page.cover is not None
    display.clear_track()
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
