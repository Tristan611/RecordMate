import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from discogs.sides import Next, Record, SideEnd
from display.manager import LEFT, RIGHT
from display.side_page import SidePage
from tests.test_display import display, track  # noqa: F401


@pytest.fixture
def pages(display):  # noqa: F811
    # Los van de echte zijpagina's testen.
    display.side_pages = {LEFT: [], RIGHT: []}
    left, right = SidePage(), SidePage()
    display.add_side_page(left, LEFT)
    display.add_side_page(right, RIGHT)
    return display, left, right


def drag(window, start, *points, settle=True):
    handle = window.windowHandle()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=QPoint(*start))
    for point in points:
        QTest.mouseMove(handle, QPoint(*point))
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=QPoint(*points[-1]))
    if settle:
        QTest.qWait(450)
        assert window.swipe.isHidden()


def test_vinger_naar_rechts_opent_de_linkerpagina_en_terug(pages):
    window, left, _ = pages
    drag(window, (200, 200), (260, 205), (500, 210))
    assert window.stack.currentWidget() is left
    assert window.home_timer.isActive()
    drag(window, (600, 200), (540, 205), (200, 210))
    assert window.stack.currentWidget() is window.idle_page
    assert not window.home_timer.isActive()


def test_vinger_naar_links_opent_de_rechterpagina(pages):
    window, _, right = pages
    drag(window, (600, 200), (540, 205), (200, 210))
    assert window.stack.currentWidget() is right
    # Aan het einde van de rij gebeurt er niets.
    drag(window, (600, 200), (540, 205), (200, 210))
    assert window.stack.currentWidget() is right


def test_korte_of_verticale_beweging_wisselt_niet(pages):
    window, _, _ = pages
    handle = window.windowHandle()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=QPoint(300, 200))
    QTest.mouseMove(handle, QPoint(360, 200))
    QTest.qWait(200)
    QTest.mouseMove(handle, QPoint(361, 200))
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=QPoint(361, 200))
    QTest.qWait(450)
    assert window.stack.currentWidget() is window.idle_page
    drag(window, (300, 100), (305, 200), (600, 300))
    assert window.stack.currentWidget() is window.idle_page


def test_vegen_over_de_knop_opent_de_record_picker_niet(pages, monkeypatch):
    window, _, right = pages
    monkeypatch.setattr(window.record_picker, "spin", lambda: None)
    drag(window, (700, 420), (600, 420), (300, 420))
    assert window.stack.currentWidget() is right
    window.go_home()
    # Een gewone tik werkt daarna nog steeds.
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=QPoint(700, 420))
    assert window.stack.currentWidget() is window.record_picker
    # De Record Picker hoort niet bij de rij.
    drag(window, (200, 200), (260, 200), (500, 200))
    assert window.stack.currentWidget() is window.record_picker


def test_nummer_tijdens_zijpagina_wacht_op_het_hoofdscherm(pages):
    window, left, _ = pages
    drag(window, (200, 200), (260, 200), (500, 200))
    window.show_playing(track("Een"))
    assert window.stack.currentWidget() is left
    left.home_requested.emit()
    assert window.stack.currentWidget() is window.playing_page
    drag(window, (200, 200), (260, 200), (500, 200))
    window.clear_track()
    window.home_timer.timeout.emit()
    assert window.stack.currentWidget() is window.idle_page


def test_nummer_begint_midden_in_een_veeg(pages):
    window, left, _ = pages
    handle = window.windowHandle()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=QPoint(200, 200))
    QTest.mouseMove(handle, QPoint(400, 200))
    window.show_playing(track("Een"))
    QTest.mouseMove(handle, QPoint(500, 200))
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=QPoint(500, 200))
    QTest.qWait(450)
    assert window.stack.currentWidget() is left
    assert window.base_page is window.playing_page


def test_snel_achter_elkaar_vegen(pages):
    window, _, right = pages
    drag(window, (200, 200), (260, 200), (500, 200), settle=False)
    drag(window, (600, 200), (500, 200), (200, 200), settle=False)
    drag(window, (600, 200), (500, 200), (200, 200))
    assert window.stack.currentWidget() is right
    QApplication.processEvents()


def test_vegen_vanaf_draai_de_plaat_houdt_het_seintje_staan(pages):
    window, left, _ = pages
    window.show_side_end(SideEnd(Next.TURN, Record(1, "Album", ("Artiest",)), "B"))
    assert window.stack.currentWidget() is window.turn_page
    drag(window, (200, 200), (260, 200), (500, 200))
    assert window.stack.currentWidget() is left
    window.go_home()
    assert window.stack.currentWidget() is window.turn_page
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=QPoint(400, 200))
    assert window.stack.currentWidget() is window.idle_page
