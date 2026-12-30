"""Statistieken: welke platen en artiesten je het vaakst draait."""

from datetime import datetime
from types import SimpleNamespace

import requests
from PySide6.QtCore import QBuffer, QByteArray, QPointF, QRectF, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QButtonGroup, QPushButton

from display import theme
from display.discogs_cover import download_cover
from display.idle_page import MONTHS
from display.side_page import SidePage
from display.vinyl import SHADOW, render_disc, render_label
from history.stats import Album, Stats, discogs_cover_name, since, summarize

MIDDLE = Qt.AlignmentFlag.AlignVCenter


def times(count: int) -> str:
    return f"{count} keer gedraaid"


def duration(seconds: float) -> tuple[str, str]:
    minutes = round(seconds / 60)
    if minutes < 120:
        return str(minutes), "minuut" if minutes == 1 else "minuten"
    return str(round(minutes / 60)), "uur"


class StatsPage(SidePage):
    LEFT = 40
    HERO = 206
    LIST_X = 412
    ROW = 65
    THUMB = 50
    SHOWN = 5

    plays_changed = Signal(list)
    cover_saved = Signal()

    def __init__(self, covers, current_time):
        super().__init__()
        self.covers = covers
        self.current_time = current_time
        self.plays = []
        self.stats: Stats | None = None
        self.period = "year"
        self.thumbs: dict[tuple, QPixmap] = {}
        self.scene: QPixmap | None = None
        self.scene_day = None
        self.missing_cover = False

        self.buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        for period in ("month", "year", "last_year", "always"):
            button = QPushButton(self)
            button.setCheckable(True)
            button.setFont(theme.font(16, QFont.Weight.Bold))
            button.setStyleSheet(
                f"QPushButton {{ background: rgba(255,255,255,20); color: {theme.TEXT};"
                " border: none; border-radius: 20px; }"
                f"QPushButton:checked {{ background: {theme.ACCENT}; color: #20140c; }}"
            )
            button.clicked.connect(lambda _=False, chosen=period: self.choose(chosen))
            group.addButton(button)
            self.buttons[period] = button
        self.buttons[self.period].setChecked(True)
        self.plays_changed.connect(self.set_plays)
        self.cover_saved.connect(self.refresh)
        self.requested: set[int] = set()

    # --- inhoud -----------------------------------------------------------

    def set_plays(self, plays) -> None:
        self.plays = plays
        self.refresh()

    def choose(self, period: str) -> None:
        self.period = period
        self.buttons[period].setChecked(True)
        self.refresh()

    def prepare(self) -> None:
        # Na middernacht kan er een nieuwe maand of een nieuw jaar begonnen zijn.
        # Een hoes die bij het tekenen nog ontbrak, kan intussen bewaard zijn.
        if self.scene_day != self.current_time().date() or self.missing_cover:
            self.refresh()

    def refresh(self) -> None:
        self.scene = None
        self.place_buttons(self.current_time())
        self.update()

    def period_plays(self, today: datetime):
        month = datetime(today.year, today.month, 1)
        year = datetime(today.year, 1, 1)
        if self.period == "last_year":
            plays = since(self.plays, datetime(today.year - 1, 1, 1))
            return [play for play in plays if play.started_at < year.timestamp()]
        return since(self.plays, {"month": month, "year": year}.get(self.period))

    def place_buttons(self, today: datetime) -> None:
        """Vorig jaar staat er alleen bij als er toen iets is gedraaid."""
        year = datetime(today.year, 1, 1).timestamp()
        has_last_year = any(play.started_at < year for play in self.plays)
        names = {
            "month": MONTHS[today.month - 1].capitalize(),
            "year": str(today.year),
            "last_year": str(today.year - 1),
            "always": "Altijd",
        }
        if self.period == "last_year" and not has_last_year:
            self.period = "year"
            self.buttons["year"].setChecked(True)
        x = self.width() - self.LEFT
        for period in reversed(self.buttons):
            button = self.buttons[period]
            button.setVisible(period != "last_year" or has_last_year)
            if period == "last_year" and not has_last_year:
                continue
            button.setText(names[period])
            width = QFontMetricsF(button.font()).horizontalAdvance(names[period]) + 36
            x -= round(width)
            button.setGeometry(x, 26, round(width), 40)
            x -= 8

    def resizeEvent(self, event) -> None:
        self.refresh()
        super().resizeEvent(event)

    # --- tekenen ----------------------------------------------------------

    def cover(self, album: Album, side: float) -> QPixmap | None:
        """De bewaarde hoes op maat, of None als die er (nog) niet is."""
        pixels = round(side * self.devicePixelRatioF())
        for artist, name in reversed(album.names):
            key = (artist, name, pixels)
            if key in self.thumbs:
                return self.thumbs[key]
            data = self.covers.read(SimpleNamespace(artist=artist, album=name))
            if not data:
                continue
            buffer = QBuffer()
            buffer.setData(QByteArray(data))
            reader = QImageReader(buffer)
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(
                    QSize(pixels, pixels), Qt.AspectRatioMode.KeepAspectRatioByExpanding
                ))
            image = reader.read()
            if image.isNull():
                continue
            if len(self.thumbs) >= 60:
                self.thumbs.pop(next(iter(self.thumbs)))
            self.thumbs[key] = QPixmap.fromImage(image)
            return self.thumbs[key]
        self.missing_cover = True
        record = album.record
        if record is not None and record.id not in self.requested:
            self.requested.add(record.id)
            QThreadPool.globalInstance().start(lambda: self.fetch_cover(record))
        return None

    def fetch_cover(self, record) -> None:
        """Haalt een ontbrekende hoes één keer op en bewaart hem op de Pi."""
        try:
            data = download_cover(record)
        except requests.RequestException as error:
            print(f"[DISPLAY] Hoes van Discogs mislukt ({type(error).__name__}).")
            # Bij de volgende keer openen opnieuw proberen.
            self.requested.discard(record.id)
            return
        if data:
            artist, album = discogs_cover_name(record)
            self.covers.write(SimpleNamespace(artist=artist, album=album), data)
            self.cover_saved.emit()

    def text(self, painter, rect, text, size, weight, color, sizes=(),
             align=Qt.AlignmentFlag.AlignLeft) -> None:
        font, text = theme.fit_text(text, rect.width(), (size, *sizes), weight)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(rect, align | MIDDLE, text)

    def paint_sleeve(self, painter, rect: QRectF, cover: QPixmap | None) -> None:
        if cover is not None:
            theme.draw_cropped(painter, rect, cover)
        else:
            painter.fillRect(rect, QColor("#2b211c"))
            painter.setPen(Qt.PenStyle.NoPen)
            for share, color in ((0.36, "#120e0e"), (0.14, theme.ACCENT), (0.025, "#120e0e")):
                painter.setBrush(QColor(color))
                painter.drawEllipse(rect.center(), rect.width() * share, rect.width() * share)
        painter.setPen(QPen(QColor(255, 255, 255, 38), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))

    def render_scene(self) -> QPixmap:
        today = self.current_time()
        self.scene_day = today.date()
        self.missing_cover = False
        self.stats = summarize(self.period_plays(today))

        scene = theme.canvas(self, self.width(), self.height())
        painter = QPainter(scene)
        theme.smooth(painter)
        theme.paint_backdrop(painter, QRectF(self.rect()), None)
        self.text(painter, QRectF(self.LEFT, 24, 320, 44), "Jouw platen", 30,
                  QFont.Weight.ExtraBold, theme.TEXT)
        if self.stats.songs:
            self.paint_albums(painter)
            self.paint_totals(painter)
        else:
            self.paint_empty(painter)
        painter.end()
        return scene

    def paint_empty(self, painter) -> None:
        # Zonder platen in beeld is een lege plaat de vriendelijkste plaatshouder.
        diameter = 190
        center = QPointF(self.width() / 2, 208)
        half = diameter / 2 + SHADOW
        painter.drawPixmap(center - QPointF(half, half),
                           render_disc(self, diameter, theme.ACCENT))
        painter.drawPixmap(center - QPointF(38, 38),
                           render_label(self, 76, theme.ACCENT, None))
        for y, line, size, color in (
            (326, "Hier komen je meest gedraaide platen", 24, theme.TEXT),
            (364, "Zet een plaat op, dan houdt RecordMate het vanaf nu bij.", 17, theme.MUTED),
        ):
            self.text(painter, QRectF(self.LEFT, y, self.width() - 2 * self.LEFT, 34), line,
                      size, QFont.Weight.Bold, color, align=Qt.AlignmentFlag.AlignHCenter)

    def paint_albums(self, painter) -> None:
        albums = self.stats.albums[:self.SHOWN]
        if not albums:
            return
        first = albums[0]
        sleeve = QRectF(self.LEFT, 88, self.HERO, self.HERO)
        diameter = self.HERO - 10
        center = QPointF(sleeve.right() + 14, sleeve.center().y())
        cover = self.cover(first, self.HERO)
        half = diameter / 2 + SHADOW
        painter.drawPixmap(center - QPointF(half, half),
                           render_disc(self, diameter, theme.ACCENT))
        label = diameter * 0.4
        painter.drawPixmap(center - QPointF(label / 2, label / 2),
                           render_label(self, label, theme.ACCENT, cover))
        self.paint_sleeve(painter, sleeve, cover)

        room = self.LIST_X - self.LEFT - 32
        self.text(painter, QRectF(self.LEFT, 304, room, 32), first.title, 24,
                  QFont.Weight.ExtraBold, theme.TEXT, (21, 19))
        count = times(first.spins)
        self.text(painter, QRectF(self.LEFT, 336, room, 26), f"{count}  ·  {first.artist}",
                  17, QFont.Weight.Bold, theme.ACCENT, (15,))

        for index, album in enumerate(albums[1:]):
            y = 88 + index * self.ROW
            thumb = QRectF(self.LIST_X, y, self.THUMB, self.THUMB)
            self.paint_sleeve(painter, thumb, self.cover(album, self.THUMB))
            x = thumb.right() + 16
            width = self.width() - self.LEFT - x - 58
            self.text(painter, QRectF(x, y + 1, width, 26), album.title, 18,
                      QFont.Weight.Bold, theme.TEXT, (16,))
            self.text(painter, QRectF(x, y + 26, width, 22), album.artist, 15,
                      QFont.Weight.Medium, theme.MUTED)
            self.text(painter, QRectF(self.width() - self.LEFT - 54, y, 54, self.THUMB),
                      f"{album.spins}×", 20, QFont.Weight.ExtraBold, theme.ACCENT,
                      align=Qt.AlignmentFlag.AlignRight)

    def paint_totals(self, painter) -> None:
        stats = self.stats
        painter.setPen(QPen(QColor(255, 255, 255, 28), 1))
        painter.drawLine(QPointF(self.LEFT, 380), QPointF(self.width() - self.LEFT, 380))
        amount, unit = duration(stats.seconds)
        tiles = [
            (str(stats.spins), "plaat gedraaid" if stats.spins == 1 else "platen gedraaid", 160),
            (str(stats.songs), "nummer" if stats.songs == 1 else "nummers", 110),
            (amount, f"{unit} muziek", 140),
        ]
        x = self.LEFT
        for number, name, width in tiles:
            self.paint_total(painter, x, width, number, name)
            x += width
        artist, _ = stats.artists[0]
        self.paint_total(painter, x, self.width() - self.LEFT - x, artist,
                         "meest gedraaide artiest")

    def paint_total(self, painter, x, width, value, name) -> None:
        self.text(painter, QRectF(x, 392, width - 12, 36), value, 26,
                  QFont.Weight.ExtraBold, theme.TEXT, (22, 19))
        self.text(painter, QRectF(x, 427, width - 12, 22), name, 15,
                  QFont.Weight.Medium, theme.MUTED)

    def paintEvent(self, event) -> None:
        if self.scene is None:
            self.scene = self.render_scene()
        QPainter(self).drawPixmap(0, 0, self.scene)
