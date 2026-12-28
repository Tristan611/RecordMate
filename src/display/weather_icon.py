"""Getekende weericonen, dus geen los emoji-lettertype nodig op de Pi."""

from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath

from display.theme import round_pen

SUN = "#ffc861"
MOON = "#e9dcc3"
CLOUD = "#e4e0de"
RAIN = "#7fb6e8"


def kind_of(description: str) -> str:
    text = description.casefold()
    for word, kind in (
        ("onweer", "thunder"), ("sneeuw", "snow"), ("ijzel", "rain"),
        ("regen", "rain"), ("mist", "fog"), ("licht bewolkt", "partly"),
        ("overwegend helder", "partly"), ("bewolkt", "cloud"), ("helder", "clear"),
    ):
        if word in text:
            return kind
    return "unknown"


def _cloud(rect: QRectF) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    x, y, w, h = rect.getRect()
    path.addRoundedRect(QRectF(x, y + h * 0.5, w, h * 0.5), h * 0.25, h * 0.25)
    path.addEllipse(QPointF(x + w * 0.35, y + h * 0.48), h * 0.33, h * 0.33)
    path.addEllipse(QPointF(x + w * 0.62, y + h * 0.42), h * 0.42, h * 0.42)
    return path.simplified()


def _sky(painter: QPainter, center: QPointF, radius: float, daylight: bool) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    if not daylight:
        moon = QPainterPath()
        moon.addEllipse(center, radius * 1.25, radius * 1.25)
        bite = QPainterPath()
        bite.addEllipse(center + QPointF(radius * 0.65, -radius * 0.4), radius, radius)
        painter.fillPath(moon.subtracted(bite), QColor(MOON))
        return
    painter.setBrush(QColor(SUN))
    painter.drawEllipse(center, radius, radius)
    painter.setPen(round_pen(SUN, radius * 0.24))
    for step in range(8):
        direction = QPointF(cos(step * pi / 4), sin(step * pi / 4))
        painter.drawLine(center + direction * radius * 1.42, center + direction * radius * 1.8)


def paint_weather_icon(painter: QPainter, rect: QRectF, description: str, daylight: bool) -> None:
    kind = kind_of(description)
    if kind == "unknown":
        return
    painter.save()
    x, y, size, _ = rect.getRect()
    if kind == "clear":
        _sky(painter, rect.center(), size * 0.25, daylight)
        painter.restore()
        return
    if kind == "partly":
        _sky(painter, QPointF(x + size * 0.64, y + size * 0.34), size * 0.18, daylight)
        painter.fillPath(_cloud(QRectF(x, y + size * 0.34, size * 0.84, size * 0.5)), QColor(CLOUD))
        painter.restore()
        return

    low = kind == "cloud"
    painter.fillPath(
        _cloud(QRectF(x, y + size * (0.2 if low else 0.06), size, size * 0.58)), QColor(CLOUD)
    )
    pen = round_pen(RAIN, size * 0.06)
    painter.setPen(pen)
    if kind == "rain":
        for step in (0.26, 0.5, 0.74):
            painter.drawLine(QPointF(x + size * step, y + size * 0.74),
                             QPointF(x + size * (step - 0.08), y + size * 0.93))
    elif kind == "snow":
        painter.setPen(round_pen("#ffffff", size * 0.1))
        for step, drop in ((0.26, 0.78), (0.5, 0.9), (0.74, 0.78)):
            painter.drawPoint(QPointF(x + size * step, y + size * drop))
    elif kind == "fog":
        painter.setPen(round_pen("#b9b3b0", size * 0.06))
        for drop, inset in ((0.76, 0.06), (0.91, 0.2)):
            painter.drawLine(QPointF(x + size * inset, y + size * drop),
                             QPointF(x + size * (1 - inset), y + size * drop))
    elif kind == "thunder":
        bolt = QPainterPath(QPointF(x + size * 0.56, y + size * 0.56))
        for px, py in ((0.36, 0.82), (0.5, 0.82), (0.42, 1.0), (0.66, 0.74), (0.52, 0.74)):
            bolt.lineTo(x + size * px, y + size * py)
        bolt.closeSubpath()
        painter.fillPath(bolt, QColor(SUN))
    painter.restore()
