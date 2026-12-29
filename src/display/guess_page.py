"""Raad de plaat: een hoes uit je eigen collectie wordt langzaam scherp."""

import os
import time

import requests
from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest

from display import theme
from display.guess_game import (
    MAX_POINTS,
    OPTIONS,
    ROUNDS,
    SECONDS,
    GuessCover,
    Question,
    artist_name,
    blur_position,
    make_questions,
    playable,
    points_at,
    prepare_cover,
)
from display.record_picker import COLLECTION_MAX_AGE, load_collection
from display.side_page import SidePage
from display.vinyl import LABEL_SHARE, SHADOW, render_disc, render_label

RIGHT = "#8fce9b"
WRONG = "#e58a7b"
CENTER = Qt.AlignmentFlag.AlignCenter
MIDDLE = Qt.AlignmentFlag.AlignVCenter
TOP_WRAP = Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap


class GuessPage(SidePage):
    COVER = QRectF(36, 84, 360, 360)
    COLUMN = QRectF(428, 84, 336, 360)
    COUNTER = QRectF(424, 80, 344, 74)
    OPTION_TOP, OPTION_HEIGHT, OPTION_GAP = 166, 62, 10
    BUTTON = QRectF(428, 388, 336, 56)
    RESULT_BUTTON = QRectF(232, 388, 336, 56)

    # De hoes verandert zo langzaam dat 20 beelden per seconde vloeiend is.
    FRAME_MS = 50
    REVEAL_SECONDS = 0.8
    # Ruimer dan standaard: een vraag duurt 24 seconden en je mag overleggen.
    RETURN_SECONDS = 90
    # Even naar het hoofdscherm vegen kan; na langer begint het spel opnieuw.
    RESUME_SECONDS = 120
    TAP_DISTANCE = 16
    TIMEOUT_MS = 25000
    MAX_FAILED_COVERS = 4

    collection_ready = Signal(object, str)
    cover_ready = Signal(int, object)

    def __init__(self):
        super().__init__()
        # start, loading, guessing, answer of result
        self.state = "start"
        self.message = ""
        self.records = []
        self.queue: list[Question] = []
        self.question: Question | None = None
        self.cover: GuessCover | None = None
        self.next_question: Question | None = None
        self.next_cover: GuessCover | None = None
        self.choice = None
        self.results: list[tuple[QPixmap, int]] = []
        self.progress = 0.0
        self.gained = 0
        self.failed_covers = 0
        # Antwoorden van een vorig spel of een oudere hoes tellen niet mee.
        self.request_id = 0
        self.fetching = False
        self.checked_at = time.monotonic()

        self.pressed_at: QPointF | None = None
        self.scene: QPixmap | None = None
        self.previous: QPixmap | None = None
        self.fade = 1.0

        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.on_download)
        self.collection_ready.connect(self.on_collection)
        self.cover_ready.connect(self.on_cover)

        self.frame_timer = QTimer(self)
        self.frame_timer.setInterval(self.FRAME_MS)
        self.frame_timer.timeout.connect(self.advance)
        self.last_frame = time.perf_counter()
        self.hidden_at = time.monotonic()

        self.fade_animation = QVariantAnimation(self)
        self.fade_animation.setDuration(350)
        self.fade_animation.setStartValue(0.0)
        self.fade_animation.setEndValue(1.0)
        self.fade_animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.fade_animation.valueChanged.connect(self.set_fade)
        self.fade_animation.finished.connect(self.drop_previous)

    @property
    def score(self) -> int:
        return sum(points for _, points in self.results)

    # --- spelverloop ------------------------------------------------------

    def show_state(self, state: str, message: str = "") -> None:
        if self.isVisible():
            self.previous = self.grab()
            self.fade_animation.stop()
            self.fade_animation.start()
        self.state, self.message = state, message
        self.scene = None
        if state in ("guessing", "answer") and self.isVisible():
            self.start_clock()
        else:
            self.frame_timer.stop()
        self.update()

    def start_clock(self) -> None:
        self.last_frame = time.perf_counter()
        self.frame_timer.start()

    def start_game(self) -> None:
        self.results = []
        self.failed_covers = 0
        self.next_question = self.next_cover = None
        if self.records and time.monotonic() - self.checked_at < COLLECTION_MAX_AGE:
            self.queue = make_questions(self.records)
            self.prepare_next()
            self.show_next()
            return
        username = os.getenv("DISCOGS_USERNAME", "").strip()
        if not username:
            self.show_state("start", "Vul DISCOGS_USERNAME in je .env-bestand in.")
            return
        self.show_state("loading", "Je platenkast openen…")
        if not self.fetching:
            self.fetching = True
            token = os.getenv("DISCOGS_TOKEN", "").strip()
            QThreadPool.globalInstance().start(lambda: self.fetch_collection(username, token))

    def fetch_collection(self, username: str, token: str) -> None:
        """Draait buiten het scherm om, zodat luisteren en tekenen doorgaan."""
        try:
            records, problem = load_collection(username, token), ""
        except (requests.RequestException, KeyError, TypeError, ValueError) as error:
            print(f"[RAAD DE PLAAT] Collectie ophalen mislukt: {type(error).__name__}")
            records, problem = [], "Discogs is niet bereikbaar. Probeer het zo nog eens."
        self.collection_ready.emit(records, problem)

    def on_collection(self, collection, problem: str) -> None:
        self.fetching = False
        self.checked_at = time.monotonic()
        records = playable(collection)
        if not problem and len(records) < max(ROUNDS, OPTIONS):
            problem = "Er staan te weinig platen met een hoes in je collectie."
        if not problem:
            self.records = records
        elif self.records:
            # Lukt bijwerken niet, dan speelt het spel verder met de vorige lijst.
            problem = ""
        if self.state != "loading":
            return
        if problem:
            self.show_state("start", problem)
        else:
            self.start_game()

    def prepare_next(self) -> None:
        """Haalt de volgende hoes alvast op terwijl je nog aan het raden bent."""
        self.request_id += 1
        self.next_cover = None
        self.next_question = self.queue.pop() if self.queue else None
        if self.next_question is not None:
            self.download(self.next_question.record.large_cover_url)

    def download(self, url: str) -> None:
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(self.TIMEOUT_MS)
        request.setRawHeader(b"User-Agent", b"RecordMate/1.0")
        reply = self.network.get(request)
        reply.setProperty("request_id", self.request_id)

    def on_download(self, reply) -> None:
        reply.deleteLater()
        request_id = reply.property("request_id")
        if request_id != self.request_id:
            return
        data = bytes(reply.readAll())
        side = round(self.COVER.width() * self.devicePixelRatioF())
        QThreadPool.globalInstance().start(
            lambda: self.cover_ready.emit(request_id, prepare_cover(data, side))
        )

    def on_cover(self, request_id: int, cover: GuessCover | None) -> None:
        if request_id != self.request_id:
            return
        if cover is None:
            self.failed_covers += 1
            if self.failed_covers < self.MAX_FAILED_COVERS and self.queue:
                self.prepare_next()
                return
            print("[RAAD DE PLAAT] Hoezen laden mislukt.")
            self.next_question = None
            if self.state == "loading":
                self.show_next()
            return
        self.failed_covers = 0
        self.next_cover = cover
        if self.state == "loading":
            self.show_next()

    def show_next(self) -> None:
        if len(self.results) >= ROUNDS:
            self.show_state("result")
        elif self.next_question is None:
            self.show_state("start", "De hoezen laden niet. Probeer het zo nog eens.")
        elif self.next_cover is None:
            if self.state != "loading":
                self.show_state("loading", "Een plaat uit de kast pakken…")
        else:
            self.question, self.cover = self.next_question, self.next_cover
            self.choice = None
            self.progress = 0.0
            self.show_state("guessing")
            if len(self.results) + 1 < ROUNDS:
                self.prepare_next()

    def answer(self, choice) -> None:
        """choice is None als de tijd om is."""
        correct = choice is self.question.record
        self.choice = choice
        self.gained = points_at(self.progress) if correct else 0
        sharp = QPixmap.fromImage(self.cover.steps[-1])
        self.results.append((sharp, self.gained))
        self.show_state("answer")

    def prepare(self) -> None:
        if time.monotonic() - self.hidden_at > self.RESUME_SECONDS:
            self.request_id += 1
            self.cover = self.next_cover = None
            self.results = []
            self.show_state("start")

    # --- animatie ---------------------------------------------------------

    def advance(self) -> None:
        now = time.perf_counter()
        elapsed, self.last_frame = now - self.last_frame, now
        if self.state == "guessing":
            self.progress = min(1.0, self.progress + elapsed / SECONDS)
            if self.progress >= 1:
                self.answer(None)
                return
            self.update(self.COUNTER.toAlignedRect())
        else:
            # Na het antwoord wordt de rest van de hoes snel scherp.
            self.progress = min(1.0, self.progress + elapsed / self.REVEAL_SECONDS)
            if self.progress >= 1:
                self.frame_timer.stop()
        self.update(self.COVER.toAlignedRect())

    def set_fade(self, value) -> None:
        self.fade = value
        self.update()

    def drop_previous(self) -> None:
        self.previous = None
        self.update()

    def showEvent(self, event) -> None:
        if self.state in ("guessing", "answer"):
            self.start_clock()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.frame_timer.stop()
        self.hidden_at = time.monotonic()
        self.pressed_at = None
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        self.scene = self.previous = None
        super().resizeEvent(event)

    # --- aanraken ---------------------------------------------------------

    def mousePressEvent(self, event) -> None:
        self.pressed_at = event.position()

    def mouseReleaseEvent(self, event) -> None:
        start, self.pressed_at = self.pressed_at, None
        # Een veeg over het scherm is geen antwoord.
        if start is None or (event.position() - start).manhattanLength() > self.TAP_DISTANCE:
            return
        self.tap(event.position())

    def tap(self, point: QPointF) -> None:
        if self.state == "guessing":
            for index, option in enumerate(self.question.options):
                if self.option_rect(index).contains(point):
                    self.answer(option)
                    return
        elif self.state != "loading" and self.button_rect().contains(point):
            if self.state == "answer":
                self.show_next()
            else:
                self.start_game()

    def button_rect(self) -> QRectF:
        return self.RESULT_BUTTON if self.state == "result" else self.BUTTON

    def option_rect(self, index: int) -> QRectF:
        return QRectF(
            self.COLUMN.x(),
            self.OPTION_TOP + index * (self.OPTION_HEIGHT + self.OPTION_GAP),
            self.COLUMN.width(),
            self.OPTION_HEIGHT,
        )

    # --- tekenen ----------------------------------------------------------

    @staticmethod
    def text(painter, rect, text, size, color, weight=QFont.Weight.Bold, align=MIDDLE) -> None:
        painter.setFont(theme.font(size, weight))
        painter.setPen(QColor(color))
        painter.drawText(rect, align, text)

    def wrapped(self, painter, rect: QRectF, text: str, sizes, color) -> float:
        """Tekst over meer regels, zo groot als past. Geeft de onderkant terug."""
        for size in sizes:
            font = theme.font(size, QFont.Weight.ExtraBold)
            bounds = QFontMetricsF(font).boundingRect(rect, TOP_WRAP, text)
            if bounds.height() <= rect.height() and bounds.width() <= rect.width():
                break
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.save()
        painter.setClipRect(rect)
        painter.drawText(rect, TOP_WRAP, text)
        painter.restore()
        return rect.y() + min(bounds.height(), rect.height())

    def button(self, painter, text: str, color: str) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        rect = self.button_rect()
        painter.drawRoundedRect(rect, 28, 28)
        self.text(painter, rect, text, 19, "#20140c", align=CENTER)

    def render_scene(self) -> QPixmap:
        """Alles wat stilstaat; hoes en teller komen er bij het tekenen overheen."""
        scene = theme.canvas(self, self.width(), self.height())
        painter = QPainter(scene)
        theme.smooth(painter)
        in_round = self.state in ("guessing", "answer")
        theme.paint_backdrop(
            painter, QRectF(self.rect()), self.cover.backdrop if in_round else None
        )
        if in_round:
            self.paint_round(painter)
        elif self.state == "result":
            self.paint_result(painter)
        else:
            self.paint_start(painter)
        painter.end()
        return scene

    def paint_start(self, painter: QPainter) -> None:
        diameter = 350
        center = QPointF(self.COVER.center().x(), self.height() / 2)
        half = diameter / 2 + SHADOW
        painter.drawPixmap(center - QPointF(half, half),
                           render_disc(self, diameter, theme.ACCENT))
        label = diameter * LABEL_SHARE
        blank = QPixmap(8, 8)
        blank.fill(QColor(theme.ACCENT))
        painter.drawPixmap(center - QPointF(label / 2, label / 2),
                           render_label(self, label, theme.ACCENT, blank))
        spot = QRectF(center.x() - label / 2, center.y() - label / 2, label, label)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.ACCENT))
        painter.drawEllipse(center, label * 0.3, label * 0.3)
        self.text(painter, spot, "?", 88, "#20140c", QFont.Weight.ExtraBold, CENTER)

        x, width = self.COLUMN.x(), self.COLUMN.width()
        self.text(painter, QRectF(x, 112, width, 56), "Raad de plaat", 44, theme.TEXT,
                  QFont.Weight.ExtraBold)
        self.text(
            painter, QRectF(x, 184, width, 110),
            "Een hoes uit je eigen platenkast wordt langzaam scherp. "
            "Hoe eerder je hem herkent, hoe meer punten.",
            19, theme.MUTED, QFont.Weight.Medium, TOP_WRAP,
        )
        if self.state == "loading":
            self.text(painter, self.BUTTON, self.message, 18, theme.ACCENT)
            return
        if self.message:
            self.text(painter, QRectF(x, 316, width, 60), self.message, 16, WRONG,
                      align=TOP_WRAP)
        self.button(painter, "Start", theme.ACCENT)

    def paint_round(self, painter: QPainter) -> None:
        number = len(self.results) + (self.state == "guessing")
        accent = self.cover.accent
        header = QRectF(self.COVER.x(), 24, 728, 40)
        self.text(painter, header, f"Plaat {number} van {ROUNDS}", 20, theme.TEXT)
        self.text(painter, header, f"{self.score} punten", 20, accent,
                  align=MIDDLE | Qt.AlignmentFlag.AlignRight)

        painter.setPen(Qt.PenStyle.NoPen)
        for spread in range(18, 0, -2):
            painter.setBrush(QColor(0, 0, 0, 14))
            painter.drawRoundedRect(
                self.COVER.adjusted(-spread, -spread + 6, spread, spread + 6), spread, spread
            )
        if self.state == "guessing":
            for index, option in enumerate(self.question.options):
                self.paint_option(painter, self.option_rect(index), option)
        else:
            self.paint_answer(painter, accent, number)

    def paint_option(self, painter: QPainter, rect: QRectF, record) -> None:
        painter.setPen(QPen(QColor(255, 255, 255, 46), 1))
        painter.setBrush(QColor(20, 15, 15, 150))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
        room = rect.width() - 36
        for text, y, size, color, weight in (
            (record.title, 9, 18, theme.TEXT, QFont.Weight.Bold),
            (artist_name(record), 33, 15, theme.MUTED, QFont.Weight.Medium),
        ):
            font, text = theme.fit_text(text, room, (size, size - 1, size - 2), weight)
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(QRectF(rect.x() + 18, rect.y() + y, room, 22), MIDDLE, text)

    def paint_answer(self, painter: QPainter, accent: str, number: int) -> None:
        x, width = self.COLUMN.x(), self.COLUMN.width()
        if self.gained:
            title, color = f"Goed! +{self.gained}", RIGHT
        else:
            title, color = "Tijd is om" if self.choice is None else "Helaas", WRONG
        self.text(painter, QRectF(x, 84, width, 44), title, 34, color, QFont.Weight.ExtraBold)
        record = self.question.record
        bottom = self.wrapped(
            painter, QRectF(x, 144, width, 128), record.title, (34, 30, 26, 22), theme.TEXT
        )
        font, artist = theme.fit_text(
            artist_name(record), width, (21, 19, 17), QFont.Weight.Bold
        )
        painter.setFont(font)
        painter.setPen(QColor(accent))
        painter.drawText(QRectF(x, bottom + 6, width, 30), MIDDLE, artist)
        if self.choice is not None and not self.gained:
            font, text = theme.fit_text(
                f"Jij koos {self.choice.title}", width, (16,), QFont.Weight.Medium
            )
            painter.setFont(font)
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QRectF(x, 340, width, 26), MIDDLE, text)
        self.button(painter, "Volgende plaat" if number < ROUNDS else "Bekijk je score", accent)

    def paint_result(self, painter: QPainter) -> None:
        share = self.score / (ROUNDS * MAX_POINTS)
        praise = (
            "Jij kent je platenkast!" if share >= 0.6
            else "Mooi gespeeld!" if share >= 0.3
            else "Tijd om weer eens te draaien!"
        )
        self.text(painter, QRectF(36, 36, 728, 40), praise, 26, theme.TEXT, align=CENTER)
        self.text(painter, QRectF(36, 78, 728, 92), str(self.score), 84, theme.ACCENT,
                  QFont.Weight.ExtraBold, CENTER)
        self.text(painter, QRectF(36, 170, 728, 26), f"van de {ROUNDS * MAX_POINTS} punten",
                  17, theme.MUTED, QFont.Weight.Medium, CENTER)
        side, gap = 116, 20
        x = (self.width() - ROUNDS * side - (ROUNDS - 1) * gap) / 2
        for cover, points in self.results:
            rect = QRectF(x, 216, side, side)
            theme.draw_cropped(painter, rect, cover)
            painter.setPen(QPen(QColor(255, 255, 255, 38), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
            self.text(painter, QRectF(x, 336, side, 28), f"+{points}" if points else "0", 18,
                      RIGHT if points else theme.MUTED, align=CENTER)
            x += side + gap
        self.button(painter, "Nog een keer", theme.ACCENT)

    def paint_cover(self, painter: QPainter) -> None:
        position = blur_position(self.progress)
        index = min(int(position), len(self.cover.steps) - 1)
        # De plaatjes hebben al precies de goede maat; niet opnieuw schalen scheelt tijd.
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawImage(self.COVER, self.cover.steps[index])
        if position > index:
            painter.setOpacity(position - index)
            painter.drawImage(self.COVER, self.cover.steps[index + 1])
            painter.setOpacity(1)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    def paint_counter(self, painter: QPainter) -> None:
        x, y, width = self.COLUMN.x(), self.COLUMN.y(), self.COLUMN.width()
        points = str(points_at(self.progress))
        font = theme.font(46, QFont.Weight.ExtraBold)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT))
        painter.drawText(QRectF(x, y - 4, width, 50), MIDDLE, points)
        offset = QFontMetricsF(font).horizontalAdvance(points) + 12
        self.text(painter, QRectF(x + offset, y + 8, 200, 36), "punten te winnen", 16,
                  theme.MUTED, QFont.Weight.Medium)
        painter.setPen(Qt.PenStyle.NoPen)
        bar = QRectF(x, y + 56, width, 6)
        painter.setBrush(QColor(255, 255, 255, 40))
        painter.drawRoundedRect(bar, 3, 3)
        bar.setWidth(max(6, width * (1 - self.progress)))
        painter.setBrush(QColor(self.cover.accent))
        painter.drawRoundedRect(bar, 3, 3)

    def paintEvent(self, event) -> None:
        if self.scene is None:
            self.scene = self.render_scene()
        painter = QPainter(self)
        theme.smooth(painter)
        painter.drawPixmap(0, 0, self.scene)
        if self.state in ("guessing", "answer"):
            if event.rect().intersects(self.COVER.toAlignedRect()):
                self.paint_cover(painter)
            if self.state == "guessing":
                self.paint_counter(painter)
        if self.previous is not None:
            painter.setOpacity(1 - self.fade)
            painter.drawPixmap(0, 0, self.previous)
