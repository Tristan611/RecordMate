"""Hoofdvenster van RecordMate: kiest welk scherm zichtbaar is."""

import os
from copy import copy
from datetime import datetime
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QEvent, QTimer
from PySide6.QtGui import QMouseEvent, QPixmap
from PySide6.QtWidgets import QApplication, QStackedWidget, QWidget

from discogs.sides import Next, SideEnd
from display import theme
from display.cover_loader import CoverLoader, CoverStore
from display.gems import GemFinder
from display.guess_page import GuessPage
from display.idle_page import IdlePage
from display.overlay import Overlay, is_night, read_time
from display.playing_page import PlayingPage
from display.record_picker import RecordPicker
from display.side_page import SidePage
from display.stats_page import StatsPage
from display.swipe import SwipeLayer
from display.turn_page import TurnPage
from history.stats import album_key

PROJECT_DIR = Path(__file__).resolve().parents[2]
LEFT, RIGHT = -1, 1


class DisplayManager(QWidget):
    """
    Schermen: rust (klok, weer, foto's), afspelen en "Kies een plaat".

    Rust en afspelen vormen samen het hoofdscherm. Daarnaast staan links en
    rechts zijpagina's, waar je naartoe veegt.

    Alle maten zijn voor 800x480. app.py vergroot dat naar de resolutie van
    het aangesloten scherm.
    """

    AWAKE_SECONDS = 30
    # Zo lang blijft staan dat de plaat om moet, als er niets gebeurt.
    TURN_SECONDS = 180
    ENDING = {
        Next.TURN: "Bijna tijd om te draaien",
        Next.NEXT_RECORD: "Bijna tijd voor de volgende plaat",
        Next.FINISHED: "Bijna het einde van de plaat",
    }
    COVER_DIR = Path.home() / ".cache" / "recordmate" / "hoezen"
    ERRORS = {
        "Something went wrong": "Er ging iets mis, ik probeer het opnieuw",
        "No sound input. Check the USB cable.": "Geen geluid, controleer de USB-kabel",
    }

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("RecordMate")
        self.resize(800, 480)
        QApplication.instance().setFont(theme.font(16))

        photo_dir = Path(os.getenv("PHOTOS_DIR", "").strip() or "photos").expanduser()
        self.night_start = read_time("DIM_START", "23:00")
        self.night_end = read_time("DIM_END", "07:00")
        self.night = False
        self.woken_at = float("-inf")
        self.has_track = False
        self.shown_track = None

        self.stack = QStackedWidget(self)
        self.idle_page = IdlePage(
            PROJECT_DIR / photo_dir,
            os.getenv("LOCATION_NAME", "").strip() or "Hoogeveen",
        )
        self.playing_page = PlayingPage()
        self.record_picker = RecordPicker(self.close_record_picker)
        for page in (self.idle_page, self.playing_page, self.record_picker):
            self.stack.addWidget(page)
        self.base_page: QWidget = self.idle_page
        # Van dichtbij naar ver weg.
        self.side_pages: dict[int, list[SidePage]] = {LEFT: [], RIGHT: []}
        self.add_side_page(GuessPage(), RIGHT)
        self.idle_page.pick_requested.connect(self.open_record_picker)

        # Eerst de veeglaag en dan pas dimmen, zodat ook een veeg gedimd is.
        self.swipe = SwipeLayer(self, self.stack.grab, self.grab_neighbour)
        self.swipe.finished.connect(self.finish_swipe)
        self.home_timer = QTimer(self)
        self.home_timer.setSingleShot(True)
        self.home_timer.timeout.connect(self.go_home)

        self.overlay = Overlay(self)
        covers = CoverStore(self.COVER_DIR)
        self.stats_page = StatsPage(covers, self.current_time)
        self.add_side_page(self.stats_page, LEFT)
        self.gem_finder = GemFinder(covers, self.current_time, self)
        self.stats_page.plays_changed.connect(self.gem_finder.set_plays)
        self.idle_page.gem_wanted.connect(self.gem_finder.search)
        self.gem_finder.found.connect(self.idle_page.show_gem)
        self.cover_loader = CoverLoader(covers, self)
        self.cover_loader.loaded.connect(self.playing_page.set_cover)

        self.turn_page = TurnPage()
        self.turn_page.dismissed.connect(self.end_turn)
        self.stack.addWidget(self.turn_page)
        self.turn_timer = QTimer(self)
        self.turn_timer.setSingleShot(True)
        self.turn_timer.setInterval(self.TURN_SECONDS * 1000)
        self.turn_timer.timeout.connect(self.end_turn)

        self.awake_timer = QTimer(self)
        self.awake_timer.setSingleShot(True)
        self.awake_timer.setInterval(self.AWAKE_SECONDS * 1000)
        self.awake_timer.timeout.connect(self.update_clock)
        self.clock_timer = QTimer(self)
        self.clock_timer.setInterval(1000)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start()

        QApplication.instance().installEventFilter(self)
        self.update_clock()
        self.show_idle()

    def resizeEvent(self, event) -> None:
        self.swipe.cancel()
        self.stack.setGeometry(self.rect())
        self.swipe.setGeometry(self.rect())
        self.overlay.setGeometry(self.rect())
        super().resizeEvent(event)

    # --- klok en nacht ----------------------------------------------------

    def current_time(self) -> datetime:
        return datetime.now()

    def update_clock(self) -> None:
        now = self.current_time()
        self.idle_page.set_time(now)
        dark = is_night(now.time(), self.night_start, self.night_end)
        self.set_night(dark and not self.awake_timer.isActive())

    def set_night(self, night: bool) -> None:
        if night == self.night:
            return
        self.night = night
        if night:
            self.swipe.cancel()
        if self.stack.currentWidget() is self.idle_page:
            self.fade_over()
        self.idle_page.set_night(night)
        self.overlay.dim_to(Overlay.DIM if night else 0.0, 3000 if night else 300)

    def eventFilter(self, watched, event) -> bool:
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.TouchBegin):
            if self.night:
                # De eerste aanraking maakt alleen wakker en drukt nergens op.
                self.woken_at = monotonic()
                self.awake_timer.start()
                self.update_clock()
                return True
            if monotonic() - self.woken_at < 0.4:
                # Een touchscreen stuurt na de aanraking soms ook nog een muisklik.
                return True
            if self.awake_timer.isActive():
                self.awake_timer.start()
            if self.home_timer.isActive():
                self.home_timer.start()
        # Alleen op het venster kijken, anders telt elke aanraking per knop nog eens mee.
        if isinstance(event, QMouseEvent) and watched is self.windowHandle():
            if self.swipe.handle(watched, event, self.position() is not None):
                return True
        return super().eventFilter(watched, event)

    # --- wisselen van scherm ----------------------------------------------

    def fade_over(self) -> None:
        if self.isVisible():
            self.overlay.fade_from(self.stack.grab())

    def go_to(self, page: QWidget) -> None:
        if self.stack.currentWidget() is not page:
            if self.swipe.isHidden():
                self.fade_over()
            self.home_timer.stop()
            self.stack.setCurrentWidget(page)

    def show_base_page(self, page: QWidget) -> None:
        """Nieuw hoofdscherm; een zijpagina of de Record Picker blijft in beeld."""
        self.base_page = page
        if self.position() == 0:
            self.go_to(page)

    def open_record_picker(self) -> None:
        self.go_to(self.record_picker)
        self.record_picker.spin()

    def close_record_picker(self) -> None:
        self.go_home()

    def go_home(self) -> None:
        self.swipe.cancel()
        self.go_to(self.base_page)

    # --- vegen ------------------------------------------------------------

    def add_side_page(self, page: SidePage, side: int) -> None:
        """Zet een pagina aan de buitenkant erbij, links (LEFT) of rechts (RIGHT)."""
        self.stack.addWidget(page)
        self.side_pages[side].append(page)
        page.home_requested.connect(self.go_home)

    def position(self) -> int | None:
        """Plek in de rij: 0 is het hoofdscherm, None hoort niet bij de rij."""
        current = self.stack.currentWidget()
        for side, pages in self.side_pages.items():
            if current in pages:
                return side * (pages.index(current) + 1)
        return None if current is self.record_picker else 0

    def page_at(self, position: int) -> QWidget | None:
        if position == 0:
            return self.base_page
        pages = self.side_pages[LEFT if position < 0 else RIGHT]
        return pages[abs(position) - 1] if abs(position) <= len(pages) else None

    def grab_neighbour(self, step: int) -> QPixmap | None:
        left = len(self.side_pages[LEFT])
        self.swipe.dots = (
            left + 1 + len(self.side_pages[RIGHT]), left + self.position()
        )
        page = self.page_at(self.position() + step)
        if page is None:
            return None
        if isinstance(page, SidePage):
            page.prepare()
        page.resize(self.stack.size())
        return page.grab()

    def finish_swipe(self, step: int) -> None:
        if step == 0:
            return
        page = self.page_at(self.position() + step)
        self.stack.setCurrentWidget(page)
        if isinstance(page, SidePage):
            self.home_timer.start(page.RETURN_SECONDS * 1000)
        else:
            self.home_timer.stop()

    # --- aangeroepen door RecordMate --------------------------------------

    def follow_library(self, library) -> None:
        self.gem_finder.all_records = library.all_records

    def follow_history(self, history) -> None:
        history.follow(self.stats_page.plays_changed.emit)

    def show_status(self, text: str, busy: bool = False) -> None:
        self.idle_page.set_status(text, busy)
        # Tijdens het omdraaien hoort de naald ook geluid; laat dan staan wat er moet.
        if not self.turn_timer.isActive():
            self.show_track_or_idle()

    def show_track_or_idle(self) -> None:
        self.show_base_page(self.playing_page if self.has_track else self.idle_page)

    def show_idle(self) -> None:
        self.show_status("Zet een plaat op")

    def show_listening(self) -> None:
        self.show_status("Luistert mee…", busy=True)

    def show_recognizing(self) -> None:
        self.show_status("Nummer herkennen…", busy=True)

    def show_searching(self) -> None:
        self.show_status("Zoeken op Spotify…", busy=True)

    def show_error(self, message: str) -> None:
        # Ook tijdens een nummer in beeld, anders merk je een losse kabel niet op.
        self.turn_timer.stop()
        self.idle_page.set_status(self.ERRORS.get(message, message))
        self.show_base_page(self.idle_page)

    def set_weather(self, temperature: str, description: str) -> None:
        self.idle_page.set_weather(temperature, description)

    def show_side_ending(self, end: SideEnd) -> None:
        self.playing_page.set_notice(self.ENDING[end.next])

    def show_side_end(self, end: SideEnd) -> None:
        page = self.playing_page
        self.turn_page.set_end(end, page.cover, page.backdrop, page.accent)
        self.turn_timer.start()
        self.show_base_page(self.turn_page)

    def hide_side_end(self) -> None:
        """De kant gaat toch door, of er speelt iets anders."""
        self.playing_page.set_notice("")
        if self.turn_timer.isActive():
            self.end_turn()

    def end_turn(self) -> None:
        self.turn_timer.stop()
        self.show_track_or_idle()

    def show_playing(self, track) -> None:
        self.turn_timer.stop()
        if self.has_track and track is self.shown_track:
            # Zelfde nummer opnieuw gemeld: hoes en animatie laten staan.
            self.show_base_page(self.playing_page)
            return
        self.has_track = True
        self.shown_track = track
        self.playing_page.set_track(
            track.title, track.artist, getattr(track, "album", "") or ""
        )
        self.show_base_page(self.playing_page)
        self.cover_loader.load(track)

    def show_own_record(self, track, record) -> None:
        """Vervangt het album en de hoes van Shazam door die van de eigen plaat."""
        if not self.has_track or track is not self.shown_track:
            return
        if album_key(track.album or "", track.artist) == album_key(record.title, record.artist):
            return
        self.playing_page.set_album(record.title)
        own = copy(track)
        own.album = record.title
        own.cover_url = own.apple_album_id = own.apple_song_id = ""
        self.cover_loader.load(own, record.cover_url)

    def clear_track(self) -> None:
        self.has_track = False
        self.shown_track = None
        self.cover_loader.cancel()
        self.show_idle()
        self.playing_page.clear()

    def closeEvent(self, event) -> None:
        self.clock_timer.stop()
        super().closeEvent(event)
