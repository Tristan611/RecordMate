"""De vinylplaat, één keer getekend en daarna als plaatje hergebruikt."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

from display.theme import canvas, draw_cropped, round_pen, smooth

LABEL_SHARE = 0.40
SHADOW = 26


def render_disc(widget, diameter: float, accent: str) -> QPixmap:
    """Plaat zonder label. Rondom zit SHADOW ruimte voor de slagschaduw."""
    size = diameter + 2 * SHADOW
    disc = canvas(widget, size, size)
    center = QPointF(size / 2, size / 2)
    radius = diameter / 2
    painter = QPainter(disc)
    smooth(painter)
    painter.setPen(Qt.PenStyle.NoPen)

    shadow = QRadialGradient(center, radius + SHADOW)
    shadow.setColorAt(radius / (radius + SHADOW) - 0.03, QColor(0, 0, 0, 190))
    shadow.setColorAt(1, QColor(0, 0, 0, 0))
    painter.setBrush(shadow)
    painter.drawEllipse(center, radius + SHADOW, radius + SHADOW)

    painter.setBrush(QColor("#0e0d0f"))
    painter.drawEllipse(center, radius, radius)

    # Lichtval: twee tegenover elkaar liggende banen, zoals bij echt vinyl.
    # Het licht staat stil terwijl de plaat draait, dus dit hoeft niet mee.
    light = QConicalGradient(center, 55)
    for start in (0.0, 0.5):
        for offset, alpha in ((0, 88), (0.06, 34), (0.13, 6), (0.37, 6), (0.44, 34)):
            light.setColorAt(start + offset, QColor(255, 255, 255, alpha))
    light.setColorAt(1, QColor(255, 255, 255, 88))
    painter.setBrush(light)
    painter.drawEllipse(center, radius - 2, radius - 2)

    painter.setBrush(Qt.BrushStyle.NoBrush)
    label = radius * LABEL_SHARE
    groove, index = label + 9, 0
    while groove < radius - 5:
        # Om de zoveel groeven een bredere stille groef tussen twee nummers.
        gap = index % 13 == 12
        painter.setPen(QPen(QColor(0, 0, 0, 170 if gap else 90), 1.6 if gap else 0.8))
        painter.drawEllipse(center, groove, groove)
        groove += 2.4
        index += 1

    rim = QColor(accent)
    rim.setAlpha(120)
    painter.setPen(QPen(rim, 1.4))
    painter.drawEllipse(center, radius - 0.7, radius - 0.7)
    painter.end()
    return disc


def render_label(widget, diameter: float, accent: str, cover: QPixmap | None) -> QPixmap:
    """Het draaiende label met de hoes erop."""
    label = canvas(widget, diameter, diameter)
    center = QPointF(diameter / 2, diameter / 2)
    radius = diameter / 2
    painter = QPainter(label)
    smooth(painter)
    circle = QPainterPath()
    circle.addEllipse(center, radius - 0.5, radius - 0.5)
    if cover is not None:
        painter.setClipPath(circle)
        draw_cropped(painter, QRectF(0, 0, diameter, diameter), cover)
        painter.setClipping(False)
    else:
        painter.fillPath(circle, QColor(accent))
        painter.setPen(round_pen(QColor(20, 14, 10, 150), 3))
        for y, width in ((0.27, 0.34), (0.34, 0.2), (0.72, 0.26)):
            painter.drawLine(
                QPointF(radius - width * radius, diameter * y),
                QPointF(radius + width * radius, diameter * y),
            )
    painter.setPen(QPen(QColor(0, 0, 0, 150), 2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(center, radius - 1, radius - 1)
    painter.setPen(QPen(QColor(255, 255, 255, 60), 1))
    painter.drawEllipse(center, radius * 0.2, radius * 0.2)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0a090a"))
    painter.drawEllipse(center, 4, 4)
    painter.end()
    return label
