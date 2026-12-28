import asyncio
import os
import random
from dataclasses import dataclass
from urllib.parse import quote

import requests
from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, Qt, QTimer, QUrl, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


from display.picker_sound import PickerSound


@dataclass(frozen=True)
class Record:
    title: str
    artist: str
    cover_url: str = ""
    large_cover_url: str = ""


def load_collection(username: str, token: str) -> list[Record]:
    url = f"https://api.discogs.com/users/{quote(username, safe='')}/collection/folders/0/releases"
    headers = {"User-Agent": "RecordMate/1.0 +https://github.com/Tristan611/RecordMate"}
    if token:
        headers["Authorization"] = f"Discogs token={token}"

    records = {}
    page = 1
    with requests.Session() as session:
        while True:
            response = session.get(
                url, headers=headers, params={"page": page, "per_page": 100}, timeout=8
            )
            response.raise_for_status()
            data = response.json()
            for item in data["releases"]:
                info = item["basic_information"]
                if any(fmt["name"] == "Vinyl" for fmt in info.get("formats", [])):
                    records[item["id"]] = Record(
                        info["title"],
                        ", ".join(artist["name"] for artist in info["artists"]),
                        info.get("thumb") or info.get("cover_image") or "",
                        info.get("cover_image") or info.get("thumb") or "",
                    )
            if page >= data["pagination"]["pages"]:
                return list(records.values())
            page += 1


class RecordReel(QWidget):
    STRIDE = 156
    CARD_WIDTH = 142
    CARD_HEIGHT = 174
    SLEEVE_COLORS = ("#674435", "#3b4e56", "#625345", "#504459", "#45564c")

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(224)
        self.cards: list[QPixmap] = []
        self.records: list[Record] = []
        self.position = 0.0
        self.reveal_progress = 0.0

    def set_records(self, records: list[Record]) -> None:
        self.records = records
        self.cards = [self.render_card(record) for record in records]
        self.reveal_progress = 0.0

    def set_cover(self, url: str, cover: QPixmap) -> None:
        for index, record in enumerate(self.records):
            if record.cover_url == url:
                self.cards[index] = self.render_card(record, cover)
        self.update()

    def render_card(self, record: Record, cover: QPixmap | None = None) -> QPixmap:
        ratio = self.devicePixelRatioF()
        card = QPixmap(round(self.CARD_WIDTH * ratio), round(self.CARD_HEIGHT * ratio))
        card.setDevicePixelRatio(ratio)
        card.fill(Qt.GlobalColor.transparent)
        painter = QPainter(card)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#211b19"))
        painter.drawRoundedRect(QRectF(0, 0, self.CARD_WIDTH, self.CARD_HEIGHT), 12, 12)

        if cover is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            side = min(cover.width(), cover.height())
            source = QRectF((cover.width() - side) / 2, (cover.height() - side) / 2, side, side)
            painter.drawPixmap(QRectF((self.CARD_WIDTH - 108) / 2, 8, 108, 108), cover, source)
        else:
            sleeve = self.SLEEVE_COLORS[sum(map(ord, record.artist + record.title)) % len(self.SLEEVE_COLORS)]
            painter.setBrush(QColor(sleeve))
            painter.drawRoundedRect(QRectF(8, 8, self.CARD_WIDTH - 16, 108), 8, 8)
            center = QPointF(self.CARD_WIDTH / 2, 62)
            painter.setBrush(QColor("#171517"))
            painter.drawEllipse(center, 32, 32)
            painter.setPen(QColor("#3a3536"))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for radius in (22, 27):
                painter.drawEllipse(center, radius, radius)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#d4a47b"))
            painter.drawEllipse(center, 10, 10)
            painter.setBrush(QColor("#171517"))
            painter.drawEllipse(center, 2, 2)

        for text, y, size, color in (
            (record.title, 121, 15, "#fff3e8"),
            (record.artist, 146, 13, "#c8bbb2"),
        ):
            font = QFont(self.font())
            font.setPixelSize(size)
            font.setBold(y == 121)
            painter.setFont(font)
            painter.setPen(QColor(color))
            label = painter.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, self.CARD_WIDTH - 20
            )
            painter.drawText(QRect(10, y, self.CARD_WIDTH - 20, 20),
                             Qt.AlignmentFlag.AlignCenter, label)
        painter.end()
        return card

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        center = self.width() / 2
        y = (self.height() - self.CARD_HEIGHT) / 2
        if not self.cards:
            painter.setPen(QPen(QColor("#372c26"), 1))
            for offset in (-1, 0, 1):
                painter.drawRoundedRect(
                    QRectF(center + offset * self.STRIDE - self.CARD_WIDTH / 2,
                           y, self.CARD_WIDTH, self.CARD_HEIGHT), 12, 12
                )
            return

        for index, card in enumerate(self.cards):
            distance = index - self.position
            x = center + distance * self.STRIDE - self.CARD_WIDTH / 2
            if x + self.CARD_WIDTH < 0 or x > self.width():
                continue
            painter.drawPixmap(QPointF(x, y), card)
        painter.setOpacity(1.0)

        fade = QLinearGradient(0, 0, self.width(), 0)
        for stop, color in ((0, "#100d0d"), (0.17, "#00100d0d"),
                            (0.83, "#00100d0d"), (1, "#100d0d")):
            fade.setColorAt(stop, QColor(color))
        painter.fillRect(self.rect(), fade)

        accent = QColor("#d7a47a")
        painter.setOpacity(1.0 - self.reveal_progress)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawPolygon(QPolygonF([
            QPointF(center - 6, y - 11), QPointF(center + 6, y - 11), QPointF(center, y - 3)
        ]))

        if self.reveal_progress > 0:
            progress = self.reveal_progress
            painter.setOpacity(progress)
            painter.fillRect(self.rect(), QColor("#100d0d"))
            painter.setOpacity(1.0)
            card = self.cards[round(self.position)]
            ratio = card.devicePixelRatio()
            source = QRectF((self.CARD_WIDTH - 108) / 2 * ratio, 8 * ratio,
                            108 * ratio, 108 * ratio)
            side = 108 + 90 * progress
            top = y + 8 + ((self.height() - 198) / 2 - y - 8) * progress
            target = QRectF(center - side / 2, top, side, side)
            painter.drawPixmap(target, card, source)
            painter.setPen(QPen(accent, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(target)


class RecordPicker(QWidget):
    def __init__(self, back_to_menu):
        super().__init__()
        self.setObjectName("recordPicker")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet("""
            QWidget#recordPicker { background: #100d0d; }
            QLabel { color: #fff3e8; }
            QLabel#pickerHeading { font-size: 30px; font-weight: 700; }
            QLabel#pickerTitle { font-size: 24px; font-weight: 700; }
            QLabel#pickerArtist { color: #c4b1a3; font-size: 16px; }
            QPushButton { color: #fff3e8; background: #29211e; padding: 8px 18px;
                          border: 1px solid #554336; border-radius: 20px;
                          font-size: 16px; min-height: 32px; }
            QPushButton#spinAgain { color: #1d1510; background: #d7a47a; font-weight: 700; }
            QPushButton:pressed { background: #564032; color: #fff3e8; }
            QPushButton#spinAgain:disabled { color: #9c8b80; background: #302622; }
        """)
        self.sound: PickerSound | None = None
        self.collection: list[Record] | None = None
        self.last_pick: Record | None = None
        self.loading_task: asyncio.Task | None = None
        self.reel = RecordReel()
        self.image_manager = QNetworkAccessManager(self)
        self.image_manager.finished.connect(self.cover_loaded)
        self.covers: dict[str, QPixmap] = {}
        self.pending_covers: set[str] = set()
        self.cover_wait = QTimer(self)
        self.cover_wait.setSingleShot(True)
        self.cover_wait.setInterval(850)
        self.cover_wait.timeout.connect(self.animation_start)
        heading = QLabel("Kies een plaat")
        heading.setObjectName("pickerHeading")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.result = self.result_label("pickerTitle")
        self.artist = self.result_label("pickerArtist")
        self.again = QPushButton("Nog een keer")
        self.again.setObjectName("spinAgain")
        self.again.clicked.connect(self.spin)
        back = QPushButton("Terug naar menu")
        back.clicked.connect(back_to_menu)
        back.setMinimumWidth(166)
        self.again.setMinimumWidth(166)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        actions.addStretch()
        actions.addWidget(back)
        actions.addWidget(self.again)
        actions.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)
        layout.addStretch()
        layout.addWidget(heading)
        layout.addWidget(self.reel)
        layout.addWidget(self.result)
        layout.addWidget(self.artist)
        layout.addStretch()
        layout.addLayout(actions)

        self.animation = QVariantAnimation(self)
        self.animation.setDuration(2700)
        easing = QEasingCurve(QEasingCurve.Type.BezierSpline)
        easing.addCubicBezierSegment(QPointF(0.16, 0.05), QPointF(0.28, 1.0), QPointF(1.0, 1.0))
        self.animation.setEasingCurve(easing)
        self.animation.valueChanged.connect(self.move_reel)
        self.animation.finished.connect(self.reveal)

        self.reveal_animation = QVariantAnimation(self)
        self.reveal_animation.setDuration(360)
        self.reveal_animation.setStartValue(0.0)
        self.reveal_animation.setEndValue(1.0)
        self.reveal_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.reveal_animation.valueChanged.connect(self.update_reveal)
        self.reveal_animation.finished.connect(lambda: self.again.setEnabled(True))

    @staticmethod
    def result_label(name):
        label = QLabel(" ")
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        return label

    def hideEvent(self, event):
        self.cover_wait.stop()
        self.animation.stop()
        self.reveal_animation.stop()
        if self.sound is not None:
            self.sound.stop()
        super().hideEvent(event)

    def spin(self):
        if self.sound is None:
            self.sound = PickerSound(self)
        self.sound.stop()
        self.again.setEnabled(False)
        self.artist.setText(" ")
        if self.collection:
            self.animate_pick()
        elif self.loading_task is None or self.loading_task.done():
            self.loading_task = asyncio.create_task(self.fetch_collection())

    async def fetch_collection(self):
        username = os.getenv("DISCOGS_USERNAME", "").strip()
        token = os.getenv("DISCOGS_TOKEN", "").strip()
        if not username:
            self.result.setText("Vul DISCOGS_USERNAME in je .env-bestand in.")
            return

        self.result.setText("Discogs-collectie ophalen…")
        try:
            self.collection = await asyncio.to_thread(load_collection, username, token)
        except requests.HTTPError as error:
            status = error.response.status_code
            messages = {
                401: "Discogs weigert de toegang. Controleer je token.",
                403: "Discogs weigert de toegang. Controleer je token en collectie-instellingen.",
                404: "Discogs-gebruiker niet gevonden. Controleer je gebruikersnaam.",
                429: "Discogs ontvangt te veel aanvragen. Probeer het zo opnieuw.",
            }
            self.result.setText(messages.get(status, f"Discogs gaf een fout terug ({status})."))
        except (requests.RequestException, KeyError, TypeError, ValueError):
            self.result.setText("Je Discogs-collectie kon niet worden opgehaald.")
        else:
            if self.collection and self.isVisible():
                self.animate_pick()
                return
            if not self.collection:
                self.result.setText("Er staan geen vinylplaten in deze Discogs-collectie.")
        self.again.setEnabled(True)

    def animate_pick(self):
        choices = [record for record in self.collection if record != self.last_pick]
        winner = random.choice(choices or self.collection)
        reel = random.choices(self.collection, k=15)
        reel.extend([winner, *random.choices(self.collection, k=4)])
        self.winner = winner
        self.reel.set_records(reel)
        self.result.setText("Een plaat kiezen…")
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(15.0)
        self.move_reel(0.0)
        self.prepare_covers(reel)
        if self.pending_covers.intersection(record.cover_url for record in reel):
            self.cover_wait.start()
        else:
            self.animation_start()

    def prepare_covers(self, records: list[Record]) -> None:
        for url in dict.fromkeys(record.cover_url for record in records):
            target = QUrl(url)
            if target.scheme() != "https" or not target.host():
                continue
            if url in self.covers:
                self.reel.set_cover(url, self.covers[url])
            elif url not in self.pending_covers:
                request = QNetworkRequest(target)
                request.setTransferTimeout(4000)
                request.setRawHeader(b"User-Agent", b"RecordMate/1.0")
                reply = self.image_manager.get(request)
                reply.setProperty("cover_url", url)
                self.pending_covers.add(url)

    def cover_loaded(self, reply):
        url = reply.property("cover_url")
        self.pending_covers.discard(url)
        cover = QPixmap()
        if cover.loadFromData(reply.readAll()):
            if len(self.covers) >= 96:
                self.covers.pop(next(iter(self.covers)))
            self.covers[url] = cover
            self.reel.set_cover(url, cover)
        reply.deleteLater()
        if self.cover_wait.isActive() and not self.pending_covers.intersection(
            record.cover_url for record in self.reel.records
        ):
            self.animation_start()

    def animation_start(self):
        self.cover_wait.stop()
        self.animation.start()

    def move_reel(self, position):
        crossed_card = round(position) > round(self.reel.position)
        if crossed_card and position < self.animation.endValue() and self.sound is not None:
            self.sound.card_passed()
        self.reel.position = position
        self.reel.update()

    def update_reveal(self, progress):
        self.reel.reveal_progress = progress
        self.reel.update()

    def reveal(self):
        if self.sound is not None:
            self.sound.selected()
        self.last_pick = self.winner
        self.result.setText(self.winner.title)
        self.artist.setText(self.winner.artist)
        self.reveal_animation.start()
