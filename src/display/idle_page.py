"""Rustscherm: flipklok, datum, weer en eigen foto's. 's Nachts alleen de klok."""

import random
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QImageReader,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QPushButton, QWidget

from display import theme
from display.gems import Gem
from display.vinyl import LABEL_SHARE, SHADOW, render_disc, render_label
from display.weather_icon import paint_weather_icon

DAYS = ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag")
MONTHS = (
    "januari", "februari", "maart", "april", "mei", "juni", "juli",
    "augustus", "september", "oktober", "november", "december",
)
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}


class IdlePage(QWidget):
    LEFT = 40
    CARD = QSize(82, 124)
    CARD_X = (40, 128, 236, 324)
    CARD_Y = 74
    PHOTO_SECONDS = 30
    # Af en toe ligt er een vergeten plaat op het rustscherm, verder blijft het stil.
    FIRST_GEM_SECONDS = 60
    GEM_EVERY_SECONDS = 600
    GEM_SECONDS = 120

    pick_requested = Signal()
    photo_ready = Signal(QImage)
    gem_wanted = Signal()

    def __init__(self, photo_dir: Path, place: str):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.photo_dir = photo_dir
        self.place = place
        self.night = False
        self.busy = False
        self.status = ""
        self.temperature = ""
        self.weather = ""
        self.digits = self.old_digits = "----"
        self.date = ""
        self.flip = 1.0
        self.pulse = 0.0
        self.base: QPixmap | None = None
        self.panel: QPixmap | None = None
        self.old_panel: QPixmap | None = None
        self.panel_fade = 1.0
        self.cards: dict[str, QPixmap] = {}
        self.photo_queue: list[Path] = []
        self.last_photo: Path | None = None
        self.loading_photo = False

        self.button = QPushButton("Kies een plaat", self)
        self.button.setFont(theme.font(18, QFont.Weight.Bold))
        self.button.setStyleSheet(
            f"QPushButton {{ background: {theme.ACCENT}; color: #20140c; border: none;"
            " border-radius: 26px; }"
            "QPushButton:pressed { background: #b98459; }"
        )
        self.button.clicked.connect(self.pick_requested)

        self.flip_animation = self.animation(520, self.set_flip)
        self.panel_animation = self.animation(1200, self.set_panel_fade)
        self.panel_animation.finished.connect(self.drop_old_panel)
        self.pulse_timer = QTimer(self)
        self.pulse_timer.setInterval(60)
        self.pulse_timer.timeout.connect(self.advance_pulse)
        self.photo_timer = QTimer(self)
        self.photo_timer.setInterval(self.PHOTO_SECONDS * 1000)
        self.photo_timer.timeout.connect(self.next_photo)
        self.photo_ready.connect(self.show_photo)
        self.gem: Gem | None = None
        self.gem_timer = QTimer(self)
        self.gem_timer.setSingleShot(True)
        self.gem_timer.timeout.connect(self.next_gem)

    def animation(self, duration, slot) -> QVariantAnimation:
        animation = QVariantAnimation(self)
        animation.setDuration(duration)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        animation.valueChanged.connect(slot)
        return animation

    # --- inhoud -----------------------------------------------------------

    def set_time(self, now: datetime) -> None:
        digits = now.strftime("%H%M")
        date = f"{DAYS[now.weekday()]} {now.day} {MONTHS[now.month - 1]}"
        if date != self.date:
            self.date = date
            self.update()
        if digits == self.digits:
            return
        self.old_digits, self.digits = self.digits, digits
        if self.isVisible() and not self.night and "-" not in self.old_digits:
            self.flip_animation.stop()
            self.flip_animation.start()
        else:
            self.flip = 1.0
            self.update()

    def set_weather(self, temperature: str, description: str) -> None:
        self.temperature, self.weather = temperature, description
        self.update()

    def set_status(self, text: str, busy: bool = False) -> None:
        self.status, self.busy = text, busy
        if busy and self.isVisible():
            self.pulse_timer.start()
        elif not busy:
            self.pulse_timer.stop()
            self.pulse = 0.0
        self.update()

    def set_night(self, night: bool) -> None:
        if night == self.night:
            return
        self.night = night
        self.button.setVisible(not night)
        self.update()

    # --- foto's -----------------------------------------------------------

    def next_photo(self) -> None:
        if self.loading_photo or self.night or self.gem:
            return
        if not self.photo_queue:
            try:
                self.photo_queue = [
                    path for path in self.photo_dir.iterdir()
                    if path.suffix.lower() in PHOTO_TYPES and not path.name.startswith(".")
                ]
            except OSError:
                self.photo_queue = []
            random.shuffle(self.photo_queue)
            if len(self.photo_queue) > 1 and self.photo_queue[-1] == self.last_photo:
                self.photo_queue.reverse()
        if not self.photo_queue:
            return
        path = self.photo_queue.pop()
        if path == self.last_photo:
            return
        self.last_photo = path
        ratio = self.devicePixelRatioF()
        target = QSize(round(self.panel_width() * ratio), round(self.height() * ratio))
        self.loading_photo = True
        # Grote telefoonfoto's inlezen gebeurt buiten het scherm om, zonder hapering.
        QThreadPool.globalInstance().start(lambda: self.load_photo(path, target))

    def load_photo(self, path: Path, target: QSize) -> None:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            side = max(target.width(), target.height())
            scaled = size.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            if scaled.width() < size.width():
                reader.setScaledSize(scaled)
        self.photo_ready.emit(reader.read())

    def show_photo(self, image: QImage) -> None:
        self.loading_photo = False
        if image.isNull():
            print("[DISPLAY] Foto kon niet worden gelezen en wordt overgeslagen.")
            return
        if self.gem is None:
            self.fade_to(self.render_photo(image))

    def fade_to(self, panel: QPixmap) -> None:
        self.old_panel, self.panel = self.panel, panel
        self.panel_animation.stop()
        self.panel_animation.start()

    # --- vergeten parels --------------------------------------------------

    def next_gem(self) -> None:
        if self.gem is not None:
            self.gem = None
            self.fade_to(self.render_vinyl_panel())
            # Staan er eigen foto's, dan gaan die weer verder. Ook als het er maar één is.
            self.last_photo = None
            self.next_photo()
        elif not self.night:
            self.gem_wanted.emit()
        self.gem_timer.start(self.GEM_EVERY_SECONDS * 1000)

    def show_gem(self, gem: Gem) -> None:
        """Legt de plaat een tijdje neer, zonder geluid of melding."""
        if not self.isVisible() or self.night:
            return
        self.gem = gem
        self.fade_to(self.render_vinyl_panel(gem))
        self.gem_timer.start(self.GEM_SECONDS * 1000)

    # --- animatie ---------------------------------------------------------

    def set_flip(self, value) -> None:
        self.flip = value
        self.update(self.clock_rect().toAlignedRect())

    def set_panel_fade(self, value) -> None:
        self.panel_fade = value
        self.update()

    def drop_old_panel(self) -> None:
        self.old_panel = None

    def advance_pulse(self) -> None:
        self.pulse = (self.pulse + 0.045) % 1
        self.update(self.LEFT - 12, self.height() - 74, 40, 48)

    def showEvent(self, event) -> None:
        self.photo_timer.start()
        self.gem_timer.start(self.FIRST_GEM_SECONDS * 1000)
        if self.busy:
            self.pulse_timer.start()
        if self.last_photo is None:
            QTimer.singleShot(0, self.next_photo)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.photo_timer.stop()
        self.pulse_timer.stop()
        self.gem_timer.stop()
        if self.gem is not None:
            self.gem = self.panel = self.last_photo = None
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        self.base = self.panel = self.old_panel = self.gem = None
        self.cards.clear()
        self.last_photo = None
        self.button.setGeometry(self.width() - 40 - 176, self.height() - 80, 176, 52)
        if self.isVisible():
            QTimer.singleShot(0, self.next_photo)
        super().resizeEvent(event)

    # --- tekenen ----------------------------------------------------------

    def panel_width(self) -> float:
        return self.width() - 430

    def clock_rect(self) -> QRectF:
        return QRectF(self.LEFT - 4, self.CARD_Y - 4, 380, self.CARD.height() + 8)

    def render_base(self) -> QPixmap:
        base = theme.canvas(self, self.width(), self.height())
        painter = QPainter(base)
        theme.paint_backdrop(painter, QRectF(self.rect()), None)
        painter.end()
        return base

    def render_vinyl_panel(self, gem: Gem | None = None) -> QPixmap:
        """Een grote plaat die half het beeld in steekt, met een parel als label."""
        diameter = 500
        panel = theme.canvas(self, self.panel_width(), self.height())
        painter = QPainter(panel)
        theme.smooth(painter)
        center = QPointF(self.panel_width() - 60, self.height() / 2 - 20)
        half = diameter / 2 + SHADOW
        painter.drawPixmap(center - QPointF(half, half),
                           render_disc(self, diameter, theme.ACCENT))
        label = diameter * LABEL_SHARE
        cover = QPixmap.fromImage(gem.cover) if gem else None
        painter.save()
        painter.translate(center)
        painter.rotate(-8 if gem else -18)
        painter.drawPixmap(QPointF(-label / 2, -label / 2),
                           render_label(self, label, theme.ACCENT, cover))
        painter.restore()
        if gem:
            self.paint_gem_text(painter, gem)
        painter.end()
        return panel

    def paint_gem_text(self, painter: QPainter, gem: Gem) -> None:
        room = QRectF(96, 328, self.panel_width() - 136, 24)
        for line, size, weight, color in (
            ("Deze weer eens draaien?", 15, QFont.Weight.Medium, theme.MUTED),
            (gem.title, 18, QFont.Weight.Bold, theme.TEXT),
        ):
            font, line = theme.fit_text(line, room.width(), (size,), weight)
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(
                room, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, line
            )
            room.translate(0, 25)

    def render_photo(self, image: QImage) -> QPixmap:
        rect = QRectF(0, 0, self.panel_width(), self.height())
        panel = theme.canvas(self, rect.width(), rect.height())
        painter = QPainter(panel)
        theme.smooth(painter)
        theme.draw_cropped(painter, rect, QPixmap.fromImage(image))
        shade = QLinearGradient(0, rect.height() * 0.6, 0, rect.height())
        shade.setColorAt(0, QColor(0, 0, 0, 0))
        shade.setColorAt(1, QColor(0, 0, 0, 150))
        painter.fillRect(rect, shade)
        # Links loopt de foto zacht over in de achtergrond.
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        edge = QLinearGradient(0, 0, 130, 0)
        edge.setColorAt(0, QColor(0, 0, 0, 0))
        edge.setColorAt(1, QColor(0, 0, 0, 255))
        painter.fillRect(rect, edge)
        painter.end()
        return panel

    def card(self, digit: str) -> QPixmap:
        if digit not in self.cards:
            width, height = self.CARD.width(), self.CARD.height()
            card = theme.canvas(self, width, height)
            painter = QPainter(card)
            theme.smooth(painter)
            fill = QLinearGradient(0, 0, 0, height)
            for stop, color in ((0, "#3a302c"), (0.495, "#2a2220"),
                                (0.505, "#211a19"), (1, "#2b2321")):
                fill.setColorAt(stop, QColor(color))
            painter.setBrush(fill)
            painter.setPen(QPen(QColor(255, 255, 255, 26), 1))
            painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), 12, 12)
            painter.setFont(theme.font(98, QFont.Weight.ExtraBold))
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(QRectF(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, digit)
            painter.fillRect(QRectF(0, height / 2 - 1, width, 2), QColor(10, 7, 6, 210))
            painter.end()
            self.cards[digit] = card
        return self.cards[digit]

    def draw_half(self, painter, x, digit, top: bool, squeeze: float = 1.0) -> None:
        card = self.card(digit)
        width, half = self.CARD.width(), self.CARD.height() / 2
        source = QRectF(0, 0 if top else card.height() / 2, card.width(), card.height() / 2)
        height = half * squeeze
        y = self.CARD_Y + (half - height if top else half)
        painter.drawPixmap(QRectF(x, y, width, height), card, source)

    def paint_clock(self, painter: QPainter) -> None:
        for x, old, new in zip(self.CARD_X, self.old_digits, self.digits):
            if old == new or self.flip >= 1:
                self.draw_half(painter, x, new, True)
                self.draw_half(painter, x, new, False)
                continue
            self.draw_half(painter, x, new, True)
            self.draw_half(painter, x, old, False)
            if self.flip < 0.5:
                self.draw_half(painter, x, old, True, 1 - self.flip * 2)
            else:
                self.draw_half(painter, x, new, False, self.flip * 2 - 1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.ACCENT))
        for offset in (-18, 18):
            painter.drawEllipse(
                QPointF(223, self.CARD_Y + self.CARD.height() / 2 + offset), 4.5, 4.5
            )

    def paint_night(self, painter: QPainter) -> None:
        """Bijna zwart scherm met een zachte klok, prettig in een donkere kamer."""
        painter.fillRect(self.rect(), QColor("#000000"))
        painter.setPen(QColor("#dc9c66"))
        painter.setFont(theme.font(150, QFont.Weight.Medium))
        painter.drawText(QRectF(0, 110, self.width(), 190), Qt.AlignmentFlag.AlignCenter,
                         f"{self.digits[:2]}:{self.digits[2:]}")
        painter.setPen(QColor("#a87a58"))
        painter.setFont(theme.font(22, QFont.Weight.Medium))
        painter.drawText(QRectF(0, 306, self.width(), 34),
                         Qt.AlignmentFlag.AlignCenter, self.date)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        theme.smooth(painter)
        if self.night:
            self.paint_night(painter)
            return
        if self.base is None:
            self.base = self.render_base()
        if self.panel is None:
            self.panel = self.render_vinyl_panel()
        painter.drawPixmap(0, 0, self.base)
        corner = QPointF(self.width() - self.panel_width(), 0)
        if self.old_panel is not None:
            painter.setOpacity(1 - self.panel_fade)
            painter.drawPixmap(corner, self.old_panel)
            painter.setOpacity(self.panel_fade)
        painter.drawPixmap(corner, self.panel)
        painter.setOpacity(1)

        self.paint_clock(painter)

        painter.setPen(QColor(theme.TEXT))
        painter.setFont(theme.font(25, QFont.Weight.Bold))
        painter.drawText(QRectF(self.LEFT, 214, 380, 40),
                         Qt.AlignmentFlag.AlignVCenter, self.date.capitalize())

        if self.temperature:
            paint_weather_icon(
                painter, QRectF(self.LEFT, 278, 68, 68), self.weather,
                daylight=7 <= int(self.digits[:2] if self.digits[0] != "-" else 12) < 20,
            )
            number = theme.font(44, QFont.Weight.ExtraBold)
            painter.setFont(number)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(QRectF(126, 278, 200, 68),
                             Qt.AlignmentFlag.AlignVCenter, self.temperature)
            x = 126 + QFontMetricsF(number).horizontalAdvance(self.temperature) + 18
            painter.setFont(theme.font(18, QFont.Weight.Bold))
            painter.drawText(QPointF(x, 308), self.weather)
            painter.setFont(theme.font(16))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QPointF(x, 332), self.place)

        middle = self.height() - 50
        painter.setPen(Qt.PenStyle.NoPen)
        accent = QColor(theme.ACCENT)
        if self.busy:
            accent.setAlphaF(0.45 * (1 - self.pulse))
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(self.LEFT + 6, middle),
                                5 + 11 * self.pulse, 5 + 11 * self.pulse)
        painter.setBrush(QColor(theme.ACCENT if self.busy else "#8b7a6e"))
        painter.drawEllipse(QPointF(self.LEFT + 6, middle), 5, 5)
        painter.setFont(theme.font(17, QFont.Weight.Medium))
        painter.setPen(QColor(theme.TEXT if self.busy else theme.MUTED))
        painter.drawText(QRectF(self.LEFT + 26, middle - 16, 340, 32),
                         Qt.AlignmentFlag.AlignVCenter, self.status)
