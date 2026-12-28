"""Scherm na een kant: de plaat draait om en je ziet wat er nu op moet."""

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from discogs.sides import Next, SideEnd
from display import theme
from display.vinyl import LABEL_SHARE, SHADOW, render_disc, render_label


class TurnPage(QWidget):
    dismissed = Signal()

    DISC = 316
    TEXT_LEFT = 452
    FIRST_DELAY_MS = 700
    MOVE_MS = 1500
    # Af en toe nog een rondje, zodat het van een afstand opvalt.
    REPEAT_MS = 9000

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.end: SideEnd | None = None
        self.cover: QPixmap | None = None
        self.backdrop = None
        self.accent = theme.ACCENT
        self.scene: QPixmap | None = None
        self.disc: QPixmap | None = None
        self.labels: tuple[QPixmap, QPixmap] | None = None
        # In halve omwentelingen: 0 is de gespeelde kant, 1 de volgende.
        self.progress = 0.0

        self.move_animation = QVariantAnimation(self)
        self.move_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.move_animation.valueChanged.connect(self.set_progress)
        self.move_animation.finished.connect(self.plan_repeat)
        self.move_timer = QTimer(self)
        self.move_timer.setSingleShot(True)
        self.move_timer.timeout.connect(self.start_move)

    # --- inhoud -----------------------------------------------------------

    def set_end(self, end: SideEnd, cover, backdrop, accent: str) -> None:
        self.end = end
        self.cover, self.backdrop, self.accent = cover, backdrop, accent
        self.scene = None
        self.move_timer.stop()
        self.move_animation.stop()
        self.progress = 0.0
        if self.isVisible():
            self.plan_first()
        self.update()

    def texts(self) -> tuple[str, str, str, str]:
        """Kop, grote tekst, onderschrift en naam."""
        end = self.end
        if end.next is Next.FINISHED:
            return "Dat was hem", "Einde van de plaat", end.record.artist, end.record.title
        heading = "Draai de plaat om" if end.next is Next.TURN else "Pak de volgende plaat"
        return heading, f"Kant {end.side}", "Begint met", end.first_song

    # --- animatie ---------------------------------------------------------

    def plan_first(self) -> None:
        if self.end is not None and self.end.next is not Next.FINISHED:
            self.move_timer.start(self.FIRST_DELAY_MS)

    def start_move(self) -> None:
        turns = 2 if self.progress else 1
        self.move_animation.setStartValue(self.progress)
        self.move_animation.setEndValue(self.progress + turns)
        self.move_animation.setDuration(self.MOVE_MS * turns)
        self.move_animation.start()

    def plan_repeat(self) -> None:
        self.progress = 1.0
        if self.end.next is Next.TURN:
            self.move_timer.start(self.REPEAT_MS)

    def set_progress(self, value) -> None:
        self.progress = value
        self.update(QRectF(0, 0, self.TEXT_LEFT - 8, self.height()).toAlignedRect())

    def showEvent(self, event) -> None:
        self.progress = 0.0
        self.plan_first()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.move_timer.stop()
        self.move_animation.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event) -> None:
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        # Een veeg laat buiten beeld los en is geen tik.
        if self.rect().contains(event.position().toPoint()):
            self.dismissed.emit()

    def resizeEvent(self, event) -> None:
        self.scene = None
        super().resizeEvent(event)

    # --- tekenen ----------------------------------------------------------

    def render_parts(self) -> None:
        self.scene = self.render_scene()
        self.disc = render_disc(self, self.DISC, self.accent)
        size = self.DISC * LABEL_SHARE
        self.labels = (
            render_label(self, size, self.accent, self.cover),
            self.render_side_label(size),
        )

    def render_side_label(self, size: float) -> QPixmap:
        label = theme.canvas(self, size, size)
        painter = QPainter(label)
        theme.smooth(painter)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.accent))
        painter.drawEllipse(QRectF(1, 1, size - 2, size - 2))
        painter.setPen(QColor("#1d1510"))
        painter.setFont(theme.font(size * 0.5, QFont.Weight.ExtraBold))
        painter.drawText(
            QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, self.end.side
        )
        painter.end()
        return label

    def render_scene(self) -> QPixmap:
        scene = theme.canvas(self, self.width(), self.height())
        painter = QPainter(scene)
        theme.smooth(painter)
        theme.paint_backdrop(painter, QRectF(self.rect()), self.backdrop)

        heading, large, caption, name = self.texts()
        room = self.width() - self.TEXT_LEFT - 32
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        lines = [
            (heading, (22, 20), QFont.Weight.Bold, self.accent, 34),
            (large, (76, 34, 30), QFont.Weight.ExtraBold, theme.TEXT, 92),
            (caption, (18, 16), QFont.Weight.Medium, theme.MUTED, 30),
            (name, (28, 25, 22), QFont.Weight.Bold, theme.TEXT, 40),
        ]
        y = (self.height() - sum(line[-1] for line in lines)) / 2
        for text, sizes, weight, color, height in lines:
            chosen, text = theme.fit_text(text, room, sizes, weight)
            painter.setFont(chosen)
            painter.setPen(QColor(color))
            painter.drawText(QRectF(self.TEXT_LEFT, y, room, height), left, text)
            y += height
        painter.end()
        return scene

    def paintEvent(self, event) -> None:
        if self.end is None:
            return
        if self.scene is None:
            self.render_parts()
        painter = QPainter(self)
        theme.smooth(painter)
        painter.drawPixmap(0, 0, self.scene)

        center = QPointF(self.TEXT_LEFT / 2 + 6, self.height() / 2)
        if self.end.next is Next.NEXT_RECORD:
            # De oude plaat gaat omhoog weg en de nieuwe komt van onderen.
            for side, offset in ((0, -self.progress), (1, 1 - self.progress)):
                if abs(offset) < 1:
                    place = center + QPointF(0, offset * (self.height() + 2 * SHADOW))
                    self.paint_disc(painter, place, 1.0, side)
            return
        turn = math.cos(self.progress * math.pi)
        self.paint_disc(painter, center, max(abs(turn), 0.02), 0 if turn >= 0 else 1)

    def paint_disc(self, painter, center: QPointF, width: float, side: int) -> None:
        painter.save()
        painter.translate(center)
        painter.scale(width, 1)
        half, radius = self.DISC / 2 + SHADOW, self.DISC * LABEL_SHARE / 2
        painter.drawPixmap(QPointF(-half, -half), self.disc)
        painter.drawPixmap(QPointF(-radius, -radius), self.labels[side])
        painter.restore()
