"""Laag boven alle schermen voor dimmen en zachte overgangen."""

import os
from datetime import datetime, time

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QWidget


def read_time(name: str, default: str) -> time:
    try:
        return datetime.strptime(os.getenv(name, "").strip() or default, "%H:%M").time()
    except ValueError:
        print(f"[DISPLAY] {name} is geen geldige tijd (UU:MM); {default} wordt gebruikt.")
        return datetime.strptime(default, "%H:%M").time()


def is_night(now: time, start: time, end: time) -> bool:
    """Ook goed wanneer de nacht over twaalf uur heen loopt."""
    if start <= end:
        return start <= now < end
    return now >= start or now < end


class Overlay(QWidget):
    DIM = 0.55

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.dim = 0.0
        self.snapshot: QPixmap | None = None
        self.snapshot_opacity = 0.0
        self.dim_animation = QVariantAnimation(self)
        self.dim_animation.valueChanged.connect(self.set_dim)
        self.fade_animation = QVariantAnimation(self)
        self.fade_animation.setDuration(450)
        self.fade_animation.setStartValue(1.0)
        self.fade_animation.setEndValue(0.0)
        self.fade_animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.fade_animation.valueChanged.connect(self.set_snapshot_opacity)
        self.fade_animation.finished.connect(self.end_fade)
        self.hide()

    def dim_to(self, level: float, duration: int) -> None:
        self.dim_animation.stop()
        self.dim_animation.setStartValue(self.dim)
        self.dim_animation.setEndValue(level)
        self.dim_animation.setDuration(duration)
        self.refresh()
        self.dim_animation.start()

    def set_dim(self, value) -> None:
        self.dim = value
        self.refresh()

    def fade_from(self, snapshot: QPixmap) -> None:
        self.snapshot = snapshot
        self.snapshot_opacity = 1.0
        self.fade_animation.stop()
        self.fade_animation.start()
        self.refresh()

    def set_snapshot_opacity(self, value) -> None:
        self.snapshot_opacity = value
        self.update()

    def end_fade(self) -> None:
        self.snapshot = None
        self.refresh()

    def refresh(self) -> None:
        # Verborgen als er niets te doen is, zodat de Pi hem niet mee hoeft te tekenen.
        self.setVisible(self.dim > 0 or self.snapshot is not None)
        self.raise_()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if self.snapshot is not None:
            painter.setOpacity(self.snapshot_opacity)
            painter.drawPixmap(0, 0, self.snapshot)
            painter.setOpacity(1)
        if self.dim > 0:
            painter.fillRect(event.rect(), QColor(0, 0, 0, round(255 * self.dim)))
