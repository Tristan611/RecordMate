"""Afspeelscherm: hoes, draaiende plaat ervoor en de titel eronder."""

import time

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from display import theme
from display.vinyl import LABEL_SHARE, SHADOW, render_disc, render_label


class PlayingPage(QWidget):
    SLEEVE = 292
    DISC = 312
    TOP = 30
    # Eén omwenteling per 7 seconden: rustig, maar duidelijk zichtbaar.
    DEGREES_PER_SECOND = 360 / 7
    FRAME_MS = 33

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.title = self.artist = self.album = self.notice = ""
        self.cover: QPixmap | None = None
        self.backdrop: QImage | None = None
        self.accent = theme.ACCENT
        self.angle = 0.0
        self.slide = 1.0
        self.fade = 1.0
        self.scene: QPixmap | None = None
        self.previous: QPixmap | None = None
        self.disc: QPixmap | None = None
        self.label: QPixmap | None = None

        self.spin_timer = QTimer(self)
        self.spin_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.spin_timer.setInterval(self.FRAME_MS)
        self.spin_timer.timeout.connect(self.rotate)
        self.last_frame = time.perf_counter()

        self.slide_animation = self.animation(1100, self.set_slide)
        self.fade_animation = self.animation(600, self.set_fade)
        self.fade_animation.finished.connect(self.drop_previous)

    def animation(self, duration, slot) -> QVariantAnimation:
        animation = QVariantAnimation(self)
        animation.setDuration(duration)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        animation.valueChanged.connect(slot)
        return animation

    # --- inhoud -----------------------------------------------------------

    def set_track(self, title: str, artist: str, album: str = "") -> None:
        """Nieuw nummer: de oude hoes gaat direct weg en de plaat schuift uit."""
        self.title, self.artist, self.album = title, artist, album
        self.notice = ""
        self.cover = self.backdrop = None
        self.accent = theme.ACCENT
        self.rebuild()
        self.slide_animation.stop()
        self.slide_animation.start()

    def set_album(self, album: str) -> None:
        """Hetzelfde nummer blijkt van een andere plaat: ook de oude hoes gaat weg."""
        self.album = album
        self.cover = self.backdrop = None
        self.accent = theme.ACCENT
        self.rebuild()

    def set_cover(self, cover: QPixmap, backdrop: QImage, accent: str) -> None:
        self.cover, self.backdrop, self.accent = cover, backdrop, accent
        self.rebuild()

    def set_notice(self, text: str) -> None:
        """Rustige melding op de plek van de artiest; leeg haalt hem weg."""
        if text != self.notice:
            self.notice = text
            self.rebuild()

    def clear(self) -> None:
        self.title = self.artist = self.album = self.notice = ""
        self.cover = self.backdrop = None
        self.accent = theme.ACCENT
        self.scene = self.previous = None

    # --- animatie ---------------------------------------------------------

    def set_slide(self, value) -> None:
        self.slide = value
        self.update()

    def set_fade(self, value) -> None:
        self.fade = value
        self.update()

    def drop_previous(self) -> None:
        self.previous = None

    def rotate(self) -> None:
        now = time.perf_counter()
        # Op tijd in plaats van per beeld, zodat een hapering de plaat niet vertraagt.
        self.angle = (
            self.angle + (now - self.last_frame) * self.DEGREES_PER_SECOND
        ) % 360
        self.last_frame = now
        # Alleen het label verandert; de rest van het scherm blijft staan.
        center, radius = self.disc_center(), self.DISC * LABEL_SHARE / 2 + 2
        self.update(QRectF(
            center.x() - radius, center.y() - radius, 2 * radius, 2 * radius
        ).toAlignedRect())

    def showEvent(self, event) -> None:
        self.last_frame = time.perf_counter()
        self.spin_timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.spin_timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        self.scene = self.previous = None
        super().resizeEvent(event)

    # --- tekenen ----------------------------------------------------------

    def sleeve_rect(self) -> QRectF:
        group = self.SLEEVE + self.DISC * 0.62
        return QRectF(
            (self.width() - group) / 2,
            self.TOP + (self.DISC - self.SLEEVE) / 2,
            self.SLEEVE,
            self.SLEEVE,
        )

    def disc_center(self) -> QPointF:
        sleeve = self.sleeve_rect()
        rest = sleeve.right() + self.DISC * 0.12
        start = sleeve.center().x()
        return QPointF(start + (rest - start) * self.slide, self.TOP + self.DISC / 2)

    def rebuild(self) -> None:
        if self.width() < 100:
            return
        if self.scene is not None and self.isVisible():
            # Komt de hoes meteen na de titel, dan vloeit het vorige beeld direct over.
            if self.previous is None or self.fade > 0.1:
                self.previous = self.scene
            self.fade_animation.stop()
            self.fade = 0.0
            self.fade_animation.start()
        self.scene = self.render_scene()
        self.disc = render_disc(self, self.DISC, self.accent)
        self.label = render_label(self, self.DISC * LABEL_SHARE, self.accent, self.cover)
        self.update()

    def render_scene(self) -> QPixmap:
        """Alles wat stilstaat: achtergrond, hoes en tekst."""
        width, height = self.width(), self.height()
        scene = theme.canvas(self, width, height)
        painter = QPainter(scene)
        theme.smooth(painter)
        theme.paint_backdrop(painter, QRectF(0, 0, width, height), self.backdrop)

        sleeve = self.sleeve_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        for spread in range(18, 0, -2):
            painter.setBrush(QColor(0, 0, 0, 14))
            painter.drawRoundedRect(
                sleeve.adjusted(-spread, -spread + 6, spread, spread + 6), spread, spread
            )
        if self.cover is not None:
            theme.draw_cropped(painter, sleeve, self.cover)
        else:
            self.paint_empty_sleeve(painter, sleeve)
        painter.setPen(QPen(QColor(255, 255, 255, 38), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(sleeve.adjusted(0.5, 0.5, -0.5, -0.5))

        room = width - 72
        title_font, title = theme.fit_text(
            self.title, room, (38, 34, 30, 27, 24), QFont.Weight.ExtraBold
        )
        painter.setFont(title_font)
        painter.setPen(QColor(theme.TEXT))
        painter.drawText(QRectF(36, 362, room, 52), Qt.AlignmentFlag.AlignCenter, title)

        if self.notice:
            self.paint_notice(painter)
            painter.end()
            return scene

        line = self.artist
        if self.album and self.album.casefold() != self.title.casefold():
            line = f"{self.artist}  ·  {self.album}"
        artist_font, line = theme.fit_text(line, room, (21, 19, 17), QFont.Weight.Bold)
        painter.setFont(artist_font)
        painter.setPen(QColor(self.accent))
        painter.drawText(QRectF(36, 414, room, 32), Qt.AlignmentFlag.AlignCenter, line)
        painter.end()
        return scene

    def paint_notice(self, painter: QPainter) -> None:
        font = theme.font(20, QFont.Weight.Bold)
        width = QFontMetricsF(font).horizontalAdvance(self.notice) + 48
        pill = QRectF((self.width() - width) / 2, 416, width, 40)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.accent))
        painter.drawRoundedRect(pill, 20, 20)
        painter.setPen(QColor("#1d1510"))
        painter.setFont(font)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, self.notice)

    @staticmethod
    def paint_empty_sleeve(painter: QPainter, sleeve: QRectF) -> None:
        painter.fillRect(sleeve, QColor("#2b211c"))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for index, radius in enumerate(range(24, 132, 18)):
            painter.setPen(QPen(QColor(215, 164, 122, 120 - index * 16), 2))
            painter.drawEllipse(sleeve.center(), radius, radius)

    def paintEvent(self, event) -> None:
        if self.scene is None:
            self.rebuild()
            if self.scene is None:
                return
        painter = QPainter(self)
        theme.smooth(painter)
        painter.drawPixmap(0, 0, self.scene)
        if self.previous is not None:
            painter.setOpacity(1 - self.fade)
            painter.drawPixmap(0, 0, self.previous)
            painter.setOpacity(1)

        center = self.disc_center()
        half = self.DISC / 2 + SHADOW
        painter.setOpacity(min(1.0, self.slide * 4))
        painter.drawPixmap(QPointF(center.x() - half, center.y() - half), self.disc)
        painter.translate(center)
        painter.rotate(self.angle)
        radius = self.DISC * LABEL_SHARE / 2
        painter.drawPixmap(QPointF(-radius, -radius), self.label)
