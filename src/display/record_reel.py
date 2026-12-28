"""De band met platen die voorbijrolt, en de baan die hij daarbij aflegt."""

import random

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from display import theme

GOLD = "#ffcf5c"
GENRE_COLORS = {
    "Rock": "#e0503f",
    "Electronic": "#3fa9e8",
    "Pop": "#f07ab4",
    "Funk / Soul": "#4fbf7c",
    "Hip Hop": "#f08a3c",
    "Jazz": "#9a77f0",
    "Classical": "#d8d3c8",
    "Reggae": "#9ccb3f",
    "Blues": "#4a6cf0",
    "Latin": "#e8623c",
    "Folk, World, & Country": "#b98a52",
    "Stage & Screen": "#48c6c0",
}


def genre_color(genre: str) -> str:
    return GENRE_COLORS.get(genre, theme.ACCENT)


class SpinPath:
    """
    Kort op gang komen en daarna steeds langzamer, tot de band bijna kruipt.

    De hele baan ligt vooraf vast. Daardoor kan het geluid in één keer worden
    gemaakt en valt elke tik precies samen met een plaat die voorbijkomt.
    """

    DURATION = 6800
    RAMP = 0.07
    SLOWING = 2.0

    def __init__(self, start: float, end: float):
        self.start, self.end = start, end
        self.times = np.linspace(0, 1, 721)
        ramp = np.clip(self.times / self.RAMP, 0, 1)
        speed = ramp * ramp * (3 - 2 * ramp) * (1 - self.times) ** self.SLOWING
        distance = np.concatenate(([0], np.cumsum((speed[1:] + speed[:-1]) / 2)))
        self.positions = start + (end - start) * distance / distance[-1]

    def position(self, progress: float) -> float:
        return float(np.interp(progress, self.times, self.positions))

    def crossings(self) -> list[float]:
        """Seconden waarop de naad tussen twee platen onder de streep doorgaat."""
        edges = np.arange(np.ceil(self.start - 0.5) + 0.5, self.end, 1.0)
        # Aan het eind staat de band vrijwel stil; interp vraagt een stijgende reeks.
        moments = np.interp(edges, self.positions, self.times)
        return [float(moment) * self.DURATION / 1000 for moment in moments]


def landing_offset() -> float:
    """Waar op de winnende hoes de streep stopt: vaak spannend dicht bij de rand."""
    if random.random() < 0.5:
        return random.choice((-1, 1)) * random.uniform(0.38, 0.46)
    return random.uniform(-0.36, 0.36)


class RecordReel(QWidget):
    CARD = 156
    STRIP = 50
    GAP = 10
    HEIGHT = 238
    TOP = 16
    SLEEVES = ("#674435", "#3b4e56", "#625345", "#504459", "#45564c")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.records: list = []
        self.golden: set[int] = set()
        self.cards: list[QPixmap] = []
        self.position = 0.0
        self.focus = 0.0
        self.gold_card: QPixmap | None = None
        self.shade: QPixmap | None = None

    def set_records(self, records: list, golden: set[int], covers: dict[str, QPixmap]) -> None:
        self.records, self.golden = records, golden
        drawn: dict = {}
        self.cards = []
        for index, record in enumerate(records):
            if index in golden:
                self.cards.append(self.golden_card())
                continue
            if record not in drawn:
                drawn[record] = self.render_card(record, covers.get(record.cover_url))
            self.cards.append(drawn[record])
        self.focus = 0.0
        self.update()

    def set_cover(self, url: str, cover: QPixmap) -> None:
        drawn: dict = {}
        for index, record in enumerate(self.records):
            if record.cover_url == url and index not in self.golden:
                if record not in drawn:
                    drawn[record] = self.render_card(record, cover)
                self.cards[index] = drawn[record]
        if drawn:
            self.update()

    def move_to(self, position: float) -> None:
        self.position = position
        self.update()

    def set_focus(self, value: float) -> None:
        self.focus = value
        self.update()

    def cover_rect(self, index: int) -> QRectF:
        """Plek van de hoes, in de maten van dit widget."""
        x = self.width() / 2 + (index - self.position) * (self.CARD + self.GAP)
        return QRectF(x - self.CARD / 2, self.TOP, self.CARD, self.CARD)

    # --- tekenen ----------------------------------------------------------

    def opaque_card(self, background: str) -> QPixmap:
        # Zonder doorzichtigheid is een kaart voor de Pi een simpele kopie.
        ratio = self.devicePixelRatioF()
        card = QPixmap(round(self.CARD * ratio), round((self.CARD + self.STRIP) * ratio))
        card.setDevicePixelRatio(ratio)
        card.fill(QColor(background))
        return card

    def render_card(self, record, cover: QPixmap | None) -> QPixmap:
        card = self.opaque_card("#1c1716")
        painter = QPainter(card)
        theme.smooth(painter)
        square = QRectF(0, 0, self.CARD, self.CARD)
        if cover is not None:
            theme.draw_cropped(painter, square, cover)
        else:
            self.paint_sleeve(painter, square, record)

        color = QColor(genre_color(record.genre))
        strip = QRectF(0, self.CARD, self.CARD, self.STRIP)
        glow = QLinearGradient(strip.topLeft(), strip.bottomLeft())
        for stop, alpha in ((0, 0), (1, 120)):
            color.setAlpha(alpha)
            glow.setColorAt(stop, color)
        painter.fillRect(strip, glow)
        color.setAlpha(255)
        painter.fillRect(QRectF(0, self.CARD + self.STRIP - 4, self.CARD, 4), color)
        for text, y, size, weight, ink in (
            (record.title, 4, 14, QFont.Weight.Bold, theme.TEXT),
            (record.artist, 23, 12, QFont.Weight.Medium, "#d2c6be"),
        ):
            chosen, text = theme.fit_text(text, self.CARD - 16, (size,), weight)
            painter.setFont(chosen)
            painter.setPen(QColor(ink))
            painter.drawText(QRectF(8, self.CARD + y, self.CARD - 16, 20),
                             Qt.AlignmentFlag.AlignCenter, text)
        painter.end()
        return card

    def paint_sleeve(self, painter: QPainter, square: QRectF, record) -> None:
        """Voor een plaat zonder foto op Discogs."""
        color = self.SLEEVES[sum(map(ord, record.artist + record.title)) % len(self.SLEEVES)]
        painter.fillRect(square, QColor(color))
        painter.setPen(QColor(0, 0, 0, 90))
        painter.setBrush(QColor("#141214"))
        painter.drawEllipse(square.center(), 54, 54)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.ACCENT))
        painter.drawEllipse(square.center(), 20, 20)
        painter.setBrush(QColor("#141214"))
        painter.drawEllipse(square.center(), 3, 3)

    def golden_card(self) -> QPixmap:
        ratio = self.devicePixelRatioF()
        if self.gold_card is None or self.gold_card.devicePixelRatio() != ratio:
            card = self.opaque_card("#3a2708")
            painter = QPainter(card)
            theme.smooth(painter)
            square = QRectF(0, 0, self.CARD, self.CARD)
            shine = QLinearGradient(square.topLeft(), square.bottomRight())
            for stop, color in ((0, "#8a5a12"), (0.3, "#f2bd48"), (0.48, "#fff0b8"),
                                (0.62, "#eeb23c"), (1, "#7d4f0e")):
                shine.setColorAt(stop, QColor(color))
            painter.fillRect(square, shine)
            painter.setPen(theme.round_pen(QColor(70, 42, 4, 150), 1.5))
            for radius in (57, 49, 41, 33):
                painter.drawEllipse(square.center(), radius, radius)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#3a2708"))
            painter.drawEllipse(square.center(), 25, 25)
            painter.setPen(QColor(GOLD))
            painter.setFont(theme.font(32, QFont.Weight.ExtraBold))
            painter.drawText(square, Qt.AlignmentFlag.AlignCenter, "?")
            painter.setFont(theme.font(15, QFont.Weight.ExtraBold))
            painter.drawText(QRectF(0, self.CARD, self.CARD, self.STRIP - 4),
                             Qt.AlignmentFlag.AlignCenter, "Gouden plaat")
            painter.fillRect(QRectF(0, self.CARD + self.STRIP - 4, self.CARD, 4), QColor(GOLD))
            painter.end()
            self.gold_card = card
        return self.gold_card

    def side_shade(self, width: float) -> QPixmap:
        """Loopt naar de zijkant donker weg; rechts wordt hij gespiegeld getekend."""
        if self.shade is None:
            self.shade = theme.canvas(self, width, self.CARD + self.STRIP)
            fade = QLinearGradient(0, 0, width, 0)
            fade.setColorAt(0, QColor(12, 10, 11, 250))
            fade.setColorAt(1, QColor(12, 10, 11, 0))
            painter = QPainter(self.shade)
            painter.fillRect(QRectF(0, 0, width, self.CARD + self.STRIP), fade)
            painter.end()
        return self.shade

    def resizeEvent(self, event) -> None:
        self.shade = None
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        width, middle = self.width(), self.width() / 2
        painter.fillRect(self.rect(), QColor(theme.INK))
        stride, ratio = self.CARD + self.GAP, self.devicePixelRatioF()

        if not self.cards:
            for offset in range(-3, 4):
                painter.fillRect(
                    QRectF(middle + offset * stride - self.CARD / 2, self.TOP,
                           self.CARD, self.CARD + self.STRIP), QColor("#171314"))
        for index, card in enumerate(self.cards):
            x = self.cover_rect(index).x()
            if -self.CARD < x < width:
                # Op hele beeldpunten, dan hoeft er niets te worden omgerekend.
                painter.drawPixmap(QPointF(round(x * ratio) / ratio, self.TOP), card)

        shade_width = width * 0.3
        shade = self.side_shade(shade_width)
        painter.drawPixmap(QPointF(0, self.TOP), shade)
        painter.save()
        painter.translate(width, 0)
        painter.scale(-1, 1)
        painter.drawPixmap(QPointF(0, self.TOP), shade)
        painter.restore()

        if self.focus > 0:
            side = middle - self.CARD / 2 - self.GAP / 2
            dark = QColor(12, 10, 11, round(215 * self.focus))
            for x in (0, width - side):
                painter.fillRect(QRectF(x, 0, side, self.height()), dark)

        painter.setOpacity(1 - self.focus)
        marker = QColor(theme.TEXT)
        painter.fillRect(QRectF(middle - 1, self.TOP - 6, 2,
                                self.CARD + self.STRIP + 12), marker)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(marker)
        for tip, base in ((self.TOP - 1, 2), (self.TOP + self.CARD + self.STRIP + 1,
                                              self.height() - 2)):
            painter.drawPolygon(QPolygonF([
                QPointF(middle - 9, base), QPointF(middle + 9, base), QPointF(middle, tip)
            ]))
