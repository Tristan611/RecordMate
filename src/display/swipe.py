"""Met een veeg wisselen tussen het hoofdscherm en de schermen ernaast."""

from time import monotonic

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from display import theme


class SwipeLayer(QWidget):
    """
    Toont tijdens het vegen twee momentopnames naast elkaar.

    De echte schermen staan dan stil, zodat de Pi alleen twee plaatjes hoeft te
    verschuiven. Links is -1, rechts is 1; `step` is de kant van het scherm dat
    in beeld schuift.
    """

    START_DISTANCE = 14
    ACCEPT_SHARE = 0.22
    # Een korte, snelle veeg telt ook (punten per seconde).
    FLICK_SPEED = 450
    # Zoveel geeft de rand mee als er aan die kant geen scherm is.
    EDGE_GIVE = 0.18

    finished = Signal(int)

    def __init__(self, parent, take_current, open_neighbour):
        """take_current() en open_neighbour(step) geven een momentopname, of None."""
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.open_neighbour = open_neighbour
        self.take_current = take_current
        self.dots: tuple[int, int] = (1, 0)
        self.current: QPixmap | None = None
        self.neighbours: dict[int, QPixmap | None] = {}
        self.offset = 0.0
        self.pressed_at: QPointF | None = None
        self.dragging = False
        self.releasing = False
        self.trail: list[tuple[float, float]] = []

        self.animation = QVariantAnimation(self)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.set_offset)
        self.animation.finished.connect(self.settle)
        self.target_step = 0
        self.hide()

    # --- aanraken ---------------------------------------------------------

    def handle(self, window, event, enabled: bool) -> bool:
        """Verwerkt een muisgebeurtenis van het venster; True als die een veeg was."""
        if self.releasing:
            return False
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress:
            if self.animation.state() == QVariantAnimation.State.Running:
                # Direct door kunnen vegen: de vorige beweging is meteen klaar.
                self.animation.stop()
                self.settle()
            self.pressed_at = event.position() if enabled else None
            self.trail = [(monotonic(), event.position().x())]
            return False
        if self.pressed_at is None:
            return False
        if kind == QEvent.Type.MouseMove:
            return self.move_to(window, event.position())
        if kind == QEvent.Type.MouseButtonRelease:
            self.pressed_at = None
            if self.dragging:
                self.let_go()
                return True
        return False

    def move_to(self, window, position: QPointF) -> bool:
        moved = position - self.pressed_at
        if not self.dragging:
            if max(abs(moved.x()), abs(moved.y())) < self.START_DISTANCE:
                return False
            if abs(moved.x()) < 1.5 * abs(moved.y()):
                # Een verticale beweging is geen veeg, ook niet als hij later afbuigt.
                self.pressed_at = None
                return False
            self.release_widgets(window)
            self.begin()
        now = monotonic()
        self.trail = [point for point in self.trail if now - point[0] < 0.12]
        self.trail.append((now, position.x()))
        start = self.START_DISTANCE if moved.x() > 0 else -self.START_DISTANCE
        distance = max(-self.width(), min(self.width(), moved.x() - start))
        if distance and self.neighbour(-1 if distance > 0 else 1) is None:
            distance *= self.EDGE_GIVE
        self.set_offset(distance)
        return True

    def release_widgets(self, window) -> None:
        """Laat een aangeraakte knop los buiten beeld, zodat de veeg niet als tik telt."""
        outside = QPointF(-10000, -10000)
        event = QMouseEvent(
            QEvent.Type.MouseButtonRelease, outside, outside,
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.releasing = True
        try:
            QGuiApplication.sendEvent(window, event)
        finally:
            self.releasing = False

    # --- beweging ---------------------------------------------------------

    def begin(self) -> None:
        self.dragging = True
        self.neighbours = {}
        self.offset = 0.0
        self.current = self.take_current()
        self.show()

    def neighbour(self, step: int) -> QPixmap | None:
        if step not in self.neighbours:
            self.neighbours[step] = self.open_neighbour(step)
        return self.neighbours[step]

    def let_go(self) -> None:
        self.dragging = False
        (first_time, first_x), (_, last_x) = self.trail[0], self.trail[-1]
        speed = (last_x - first_x) / max(monotonic() - first_time, 0.02)
        far = abs(self.offset) > self.width() * self.ACCEPT_SHARE
        flick = abs(speed) > self.FLICK_SPEED and speed * self.offset > 0
        back = abs(speed) > self.FLICK_SPEED and speed * self.offset < 0
        step = -1 if self.offset > 0 else 1
        accept = (far or flick) and not back and self.neighbour(step) is not None
        self.slide(step if accept else 0)

    def slide(self, step: int) -> None:
        self.target_step = step
        end = float(-step * self.width())
        self.animation.setStartValue(float(self.offset))
        self.animation.setEndValue(end)
        share = abs(end - self.offset) / max(self.width(), 1)
        self.animation.setDuration(round(140 + 200 * share))
        self.animation.start()

    def settle(self) -> None:
        self.finished.emit(self.target_step)
        self.hide()
        self.current = None
        self.neighbours = {}

    def cancel(self) -> None:
        """Stopt zonder te wisselen, bijvoorbeeld als het scherm dimt."""
        self.pressed_at = None
        if not self.isHidden():
            self.dragging = False
            self.animation.stop()
            self.target_step = 0
            self.settle()

    def set_offset(self, value) -> None:
        self.offset = value
        self.update()

    # --- tekenen ----------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        # Hele schermpunten: scherp, en veel sneller dan tussenstanden berekenen.
        ratio = self.devicePixelRatioF()
        x = round(self.offset * ratio) / ratio
        painter.fillRect(self.rect(), QColor(theme.INK))
        if self.current is not None:
            painter.drawPixmap(QPointF(x, 0), self.current)
        step = -1 if x > 0 else 1
        pixmap = self.neighbours.get(step) if x else None
        if pixmap is not None:
            painter.drawPixmap(QPointF(x + step * self.width(), 0), pixmap)
        self.paint_dots(painter)

    def paint_dots(self, painter: QPainter) -> None:
        """Bolletjes die laten zien waar je bent; alleen zichtbaar tijdens het vegen."""
        count, index = self.dots
        theme.smooth(painter)
        painter.setPen(Qt.PenStyle.NoPen)
        position = index - self.offset / max(self.width(), 1)
        for dot in range(count):
            near = max(0.0, 1 - abs(dot - position))
            painter.setBrush(QColor(251, 244, 236, round(80 + 170 * near)))
            painter.drawEllipse(
                QPointF(self.width() / 2 + (dot - (count - 1) / 2) * 18,
                        self.height() - 14),
                3 + near, 3 + near,
            )
