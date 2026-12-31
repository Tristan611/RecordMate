"""Kies een plaat: je Discogs-platen rollen voorbij tot er één overblijft."""

import asyncio
import math
import os
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

import requests
from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QUrl, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkDiskCache, QNetworkRequest
from PySide6.QtWidgets import QPushButton, QWidget

from display import theme
from display.picker_sound import PickerSound
from display.record_reel import GOLD, RecordReel, SpinPath, genre_color, landing_offset
from display.vinyl import LABEL_SHARE, SHADOW, render_disc, render_label


@dataclass(frozen=True)
class Record:
    title: str
    artist: str
    cover_url: str = ""
    large_cover_url: str = ""
    genre: str = ""
    year: int = 0


# Na zoveel seconden eerst weer bij Discogs kijken of er platen bij zijn gekomen.
COLLECTION_MAX_AGE = 600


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
                        # Discogs nummert artiesten met dezelfde naam: "Nirvana (2)".
                        ", ".join(
                            re.sub(r" \(\d+\)$", "", artist["name"])
                            for artist in info["artists"]
                        ),
                        info.get("thumb") or info.get("cover_image") or "",
                        info.get("cover_image") or info.get("thumb") or "",
                        next(iter(info.get("genres") or []), ""),
                        info.get("year") or 0,
                    )
            if page >= data["pagination"]["pages"]:
                return list(records.values())
            page += 1


def part(value: float, start: float, end: float) -> float:
    """Voortgang van een onderdeel dat tussen start en end beweegt, zacht uitlopend."""
    share = min(1.0, max(0.0, (value - start) / (end - start)))
    return 1 - (1 - share) ** 3


class RecordPicker(QWidget):
    LEAD_IN = 3
    WINNER = 40
    LEAD_OUT = 4
    GOLD_CHANCE = 1 / 12
    TEASE_CHANCE = 0.35
    COVER_WAIT = 2200
    SETTLE = 380
    HOLD = 260
    REVEAL = 1700
    REEL_TOP = 96
    SLEEVE = 250
    DISC = 244
    SLEEVE_TOP = 78
    COVER_DIR = Path.home() / ".cache" / "recordmate" / "discogs" / "hoezen"

    def __init__(self, back_to_menu):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.sound: PickerSound | None = None
        self.collection: list[Record] | None = None
        self.checked_at = time.monotonic()
        self.winner: Record | None = None
        self.last_pick: Record | None = None
        self.golden = False
        self.loading_task: asyncio.Task | None = None
        self.message = ""
        self.path = SpinPath(0, 1)

        # Hoezen: als bestand op de Pi, en het rauwe beeld van deze ronde hier.
        self.image_manager = QNetworkAccessManager(self)
        cache = QNetworkDiskCache(self)
        cache.setCacheDirectory(str(self.COVER_DIR))
        cache.setMaximumCacheSize(80 * 1024 * 1024)
        self.image_manager.setCache(cache)
        self.image_manager.finished.connect(self.cover_loaded)
        self.covers: dict[str, QPixmap] = {}
        self.large_cover: tuple[str, bytes] = ("", b"")
        self.pending_covers: set[str] = set()

        self.revealed = False
        self.progress = 0.0
        self.base: QPixmap | None = None
        self.before: QPixmap | None = None
        self.scene: QPixmap | None = None
        self.words: QPixmap | None = None
        self.sleeve: QPixmap | None = None
        self.disc: QPixmap | None = None
        self.label: QPixmap | None = None
        self.start_rect = QRectF()
        self.sparks: list[tuple] = []

        self.reel = RecordReel(self)
        self.back = self.button("Terug", "rgba(255, 255, 255, 28)", theme.TEXT)
        self.back.clicked.connect(back_to_menu)
        self.again = self.button("Nog een keer", theme.ACCENT, "#20140c")
        self.again.clicked.connect(self.spin)

        self.cover_wait = QTimer(self)
        self.cover_wait.setSingleShot(True)
        self.cover_wait.setInterval(self.COVER_WAIT)
        self.cover_wait.timeout.connect(self.start_spin)
        self.hold = QTimer(self)
        self.hold.setSingleShot(True)
        self.hold.setTimerType(Qt.TimerType.PreciseTimer)
        self.hold.setInterval(self.HOLD)
        self.hold.timeout.connect(self.start_reveal)
        self.spin_animation = self.animation(SpinPath.DURATION, self.move_reel, self.settle)
        self.settle_animation = self.animation(self.SETTLE, self.center_winner, self.settled)
        self.settle_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.reveal_animation = self.animation(self.REVEAL, self.set_progress, self.reveal_done)

    def button(self, text: str, background: str, ink: str) -> QPushButton:
        button = QPushButton(text, self)
        button.setFont(theme.font(18, QFont.Weight.Bold))
        button.setStyleSheet(
            f"QPushButton {{ background: {background}; color: {ink}; border: none;"
            " border-radius: 26px; }"
            "QPushButton:pressed { background: #b98459; }"
            "QPushButton:disabled { background: rgba(255, 255, 255, 16); color: #7d726b; }"
        )
        return button

    def animation(self, duration, slot, finished) -> QVariantAnimation:
        animation = QVariantAnimation(self)
        animation.setDuration(duration)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.valueChanged.connect(slot)
        animation.finished.connect(finished)
        return animation

    # --- collectie --------------------------------------------------------

    def spin(self) -> None:
        self.stop_all()
        self.again.setEnabled(False)
        if self.collection and time.monotonic() - self.checked_at < COLLECTION_MAX_AGE:
            self.prepare_spin()
        elif self.loading_task is None or self.loading_task.done():
            self.loading_task = asyncio.create_task(self.fetch_collection())

    async def fetch_collection(self) -> None:
        username = os.getenv("DISCOGS_USERNAME", "").strip()
        token = os.getenv("DISCOGS_TOKEN", "").strip()
        if not username:
            self.show_message("Vul DISCOGS_USERNAME in je .env-bestand in.")
            self.again.setEnabled(True)
            return

        self.show_message("Je platen ophalen bij Discogs…")
        try:
            self.collection = await asyncio.to_thread(load_collection, username, token)
        except (requests.RequestException, KeyError, TypeError, ValueError) as error:
            print(f"[PICKER] Collectie ophalen mislukt: {type(error).__name__}", flush=True)
            # Lukt bijwerken niet, dan is de vorige lijst nog prima.
            if not self.collection:
                self.show_message(self.explain(error))
        else:
            if not self.collection:
                self.show_message("Er staan geen vinylplaten in deze Discogs-collectie.")
        self.checked_at = time.monotonic()
        if self.collection and self.isVisible():
            self.prepare_spin()
        else:
            self.again.setEnabled(True)

    @staticmethod
    def explain(error: Exception) -> str:
        if isinstance(error, requests.HTTPError):
            status = error.response.status_code
            messages = {
                401: "Discogs weigert de toegang. Controleer je token.",
                403: "Discogs weigert de toegang. Controleer je token en collectie-instellingen.",
                404: "Discogs-gebruiker niet gevonden. Controleer je gebruikersnaam.",
                429: "Discogs ontvangt te veel aanvragen. Probeer het zo opnieuw.",
            }
            return messages.get(status, f"Discogs gaf een fout terug ({status}).")
        return "Je Discogs-collectie kon niet worden opgehaald."

    def show_message(self, text: str) -> None:
        self.message = text
        self.base = None
        self.update()

    # --- hoezen -----------------------------------------------------------

    def fetch_covers(self, records: list[Record]) -> None:
        self.get_cover(self.winner.large_cover_url)
        # De platen rond het eindpunt eerst: die komen het langzaamst voorbij.
        for record in reversed(records):
            if record.cover_url not in self.covers:
                self.get_cover(record.cover_url)

    def get_cover(self, url: str) -> None:
        target = QUrl(url)
        if target.scheme() != "https" or not target.host() or url in self.pending_covers:
            return
        request = QNetworkRequest(target)
        request.setTransferTimeout(8000)
        request.setRawHeader(b"User-Agent", b"RecordMate/1.0")
        request.setAttribute(
            QNetworkRequest.Attribute.CacheLoadControlAttribute,
            QNetworkRequest.CacheLoadControl.PreferCache,
        )
        reply = self.image_manager.get(request)
        reply.setProperty("cover_url", url)
        self.pending_covers.add(url)

    def cover_loaded(self, reply) -> None:
        url = reply.property("cover_url")
        self.pending_covers.discard(url)
        self.store_cover(url, bytes(reply.readAll()))
        reply.deleteLater()
        if self.cover_wait.isActive() and not self.pending_covers:
            self.start_spin()

    def store_cover(self, url: str, data: bytes) -> None:
        cover = QPixmap()
        if not data or not cover.loadFromData(data):
            return
        if self.winner is not None and url == self.winner.large_cover_url:
            self.large_cover = (url, data)
            if self.revealed:
                # Te laat voor de onthulling: de scherpe hoes er alsnog in zetten.
                self.build_reveal()
                self.update()
        if any(record.cover_url == url for record in self.reel.records):
            self.covers[url] = cover
            self.reel.set_cover(url, cover)

    # --- draaien ----------------------------------------------------------

    def prepare_spin(self) -> None:
        choices = [record for record in self.collection if record != self.last_pick]
        self.winner = random.choice(choices or self.collection)
        self.golden = random.random() < self.GOLD_CHANCE
        records = random.choices(self.collection, k=self.WINNER + self.LEAD_OUT + 1)
        records[self.WINNER] = self.winner

        golden = {random.randrange(8, self.WINNER - 6)}
        if self.golden:
            golden.add(self.WINNER)
        elif random.random() < self.TEASE_CHANCE:
            golden.add(self.WINNER + random.choice((-1, 1)))

        shown = {record.cover_url for record in records}
        self.covers = {url: cover for url, cover in self.covers.items() if url in shown}
        self.show_message("Platen klaarzetten…")
        self.reel.position = float(self.LEAD_IN)
        self.reel.set_records(records, golden, self.covers)
        self.reel.show()
        self.path = SpinPath(self.LEAD_IN, self.WINNER + landing_offset())
        self.fetch_covers(records)
        if self.pending_covers:
            self.cover_wait.start()
        else:
            self.start_spin()

    def start_spin(self) -> None:
        self.cover_wait.stop()
        self.show_message("Welke plaat wordt het?")
        if self.sound is None:
            self.sound = PickerSound(self)
        stop = SpinPath.DURATION / 1000
        self.sound.play(
            self.path.crossings(), stop, stop + (self.SETTLE + self.HOLD) / 1000, self.golden
        )
        self.spin_animation.start()

    def move_reel(self, progress: float) -> None:
        self.reel.move_to(self.path.position(progress))

    def settle(self) -> None:
        self.settle_animation.start()

    def center_winner(self, progress: float) -> None:
        self.reel.position = self.path.end + (self.WINNER - self.path.end) * progress
        self.reel.set_focus(progress)

    def settled(self) -> None:
        # Het rekenwerk valt in de stilte, zodat de onthulling zelf vloeiend is.
        self.hold.start()
        self.before = self.grab()
        self.start_rect = self.reel.cover_rect(self.WINNER).translated(0, self.reel.y())
        self.build_reveal()

    # --- onthullen --------------------------------------------------------

    def start_reveal(self) -> None:
        self.last_pick = self.winner
        self.revealed = True
        self.progress = 0.0
        self.make_sparks()
        self.reel.hide()
        self.reveal_animation.start()

    def set_progress(self, value: float) -> None:
        self.progress = value
        self.update()

    def reveal_done(self) -> None:
        self.before = None
        self.again.setEnabled(True)
        self.update()

    def make_sparks(self) -> None:
        colors = (GOLD, "#fff0b8", "#f2a93c") if self.golden else (
            self.accent, theme.TEXT, theme.ACCENT)
        self.sparks = [
            (
                random.uniform(0, 2 * math.pi),
                random.uniform(120, 430 if self.golden else 300),
                random.uniform(1.6, 4.2),
                QColor(random.choice(colors)),
            )
            for _ in range(90 if self.golden else 34)
        ]

    def sleeve_rect(self) -> QRectF:
        return QRectF(self.width() / 2 - 362, self.SLEEVE_TOP, self.SLEEVE, self.SLEEVE)

    def build_reveal(self) -> None:
        """Tekent alle onderdelen van de onthulling één keer."""
        url, data = self.large_cover
        found = theme.read_cover(data) if url and url == self.winner.large_cover_url else None
        cover, backdrop, accent = found or (
            self.covers.get(self.winner.cover_url), None, genre_color(self.winner.genre))
        self.accent = GOLD if self.golden else accent

        self.scene = theme.canvas(self, self.width(), self.height())
        painter = QPainter(self.scene)
        theme.smooth(painter)
        theme.paint_backdrop(painter, QRectF(self.rect()), backdrop)
        painter.end()

        size = self.SLEEVE + 2 * SHADOW
        self.sleeve = theme.canvas(self, size, size)
        painter = QPainter(self.sleeve)
        theme.smooth(painter)
        square = QRectF(SHADOW, SHADOW, self.SLEEVE, self.SLEEVE)
        painter.setPen(Qt.PenStyle.NoPen)
        for spread in range(18, 0, -2):
            painter.setBrush(QColor(0, 0, 0, 14))
            painter.drawRoundedRect(
                square.adjusted(-spread, -spread + 6, spread, spread + 6), spread, spread)
        if cover is not None:
            theme.draw_cropped(painter, square, cover)
        else:
            self.reel.paint_sleeve(painter, square, self.winner)
        painter.setPen(QPen(QColor(GOLD), 3) if self.golden else QPen(QColor(255, 255, 255, 38), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(square.adjusted(0.5, 0.5, -0.5, -0.5))
        painter.end()

        self.disc = render_disc(self, self.DISC, self.accent)
        self.label = render_label(self, self.DISC * LABEL_SHARE, self.accent, cover)
        self.words = self.render_words()

    def render_words(self) -> QPixmap:
        width = self.words_width()
        words = theme.canvas(self, width, self.SLEEVE)
        painter = QPainter(words)
        theme.smooth(painter)

        chosen, lines = self.wrap_title(self.winner.title, width)
        line_height = QFontMetricsF(chosen).height()
        details = "  ·  ".join(
            str(value) for value in (self.winner.genre, self.winner.year) if value)
        y = (self.SLEEVE - (30 + line_height * len(lines) + 38 + (28 if details else 0))) / 2

        def write(text, font, color, height):
            nonlocal y
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(QRectF(0, y, width, height), Qt.AlignmentFlag.AlignVCenter, text)
            y += height

        write("Gouden plaat!" if self.golden else "Deze wordt het",
              theme.font(16, QFont.Weight.Bold), GOLD if self.golden else theme.MUTED, 30)
        for line in lines:
            write(line, chosen, theme.TEXT, line_height)
        artist_font, artist = theme.fit_text(
            self.winner.artist, width, (21, 19, 17), QFont.Weight.Bold)
        write(artist, artist_font, self.accent, 38)
        if details:
            detail_font, details = theme.fit_text(details, width, (15,), QFont.Weight.Medium)
            write(details, detail_font, theme.MUTED, 28)
        painter.end()
        return words

    def words_left(self) -> float:
        return self.sleeve_rect().right() + self.DISC * 0.43 + 32

    def words_width(self) -> float:
        return self.width() - self.words_left() - 28

    @staticmethod
    def wrap_title(title: str, width: float) -> tuple[QFont, list[str]]:
        """De titel over hoogstens drie regels, met de grootste letter die past."""
        for size in (36, 32, 28, 25):
            chosen = theme.font(size, QFont.Weight.ExtraBold)
            metrics = QFontMetricsF(chosen)
            lines = [""]
            for word in title.split():
                longer = f"{lines[-1]} {word}".strip()
                if lines[-1] and metrics.horizontalAdvance(longer) > width:
                    lines.append(word)
                else:
                    lines[-1] = longer
            if len(lines) <= 3 and all(metrics.horizontalAdvance(line) <= width for line in lines):
                return chosen, lines
        lines = lines[:2] + ([" ".join(lines[2:])] if len(lines) > 2 else [])
        return chosen, [
            metrics.elidedText(line, Qt.TextElideMode.ElideRight, width) for line in lines
        ]

    # --- tekenen ----------------------------------------------------------

    def render_base(self) -> QPixmap:
        """Alles wat stilstaat terwijl de band rolt."""
        base = theme.canvas(self, self.width(), self.height())
        painter = QPainter(base)
        theme.smooth(painter)
        theme.paint_backdrop(painter, QRectF(self.rect()), None)
        count = len(self.collection or ())
        room = self.width() - 72
        message_font, message = theme.fit_text(
            self.message, room, (18, 16, 14), QFont.Weight.Bold)
        for text, y, height, font, color in (
            ("Kies een plaat", 22, 40, theme.font(28, QFont.Weight.ExtraBold), theme.TEXT),
            (f"{count} {'plaat' if count == 1 else 'platen'} in je kast" if count else "",
             60, 24, theme.font(15), theme.MUTED),
            (message, 344, 32, message_font, theme.MUTED),
        ):
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(QRectF(36, y, room, height), Qt.AlignmentFlag.AlignCenter, text)
        painter.end()
        return base

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if not self.revealed:
            if self.base is None:
                self.base = self.render_base()
            painter.drawPixmap(0, 0, self.base)
            return

        theme.smooth(painter)
        time = self.progress * self.REVEAL
        fade = part(time, 0, 420)
        if fade < 1 and self.before is not None:
            painter.drawPixmap(0, 0, self.before)
            painter.setOpacity(fade)
        painter.drawPixmap(0, 0, self.scene)
        painter.setOpacity(1)

        end = self.sleeve_rect()
        self.paint_sparks(painter, time)
        out = part(time, 560, 1350)
        if out > 0:
            self.paint_disc(painter, end, out)
        self.paint_sleeve(painter, end, time)
        painter.setOpacity(part(time, 620, 1150))
        painter.drawPixmap(QPointF(self.words_left(), self.SLEEVE_TOP), self.words)

    def paint_disc(self, painter: QPainter, sleeve: QRectF, out: float) -> None:
        inside = sleeve.center().x()
        center = QPointF(
            inside + (sleeve.right() - self.DISC * 0.07 - inside) * out, sleeve.center().y())
        half, radius = self.DISC / 2 + SHADOW, self.DISC * LABEL_SHARE / 2
        painter.drawPixmap(QPointF(center.x() - half, center.y() - half), self.disc)
        painter.save()
        painter.translate(center)
        painter.rotate(-150 * (1 - out))
        painter.drawPixmap(QPointF(-radius, -radius), self.label)
        painter.restore()

    def paint_sleeve(self, painter: QPainter, end: QRectF, time: float) -> None:
        move = part(time, 0, 640)
        start = self.start_rect
        side = start.width() + (end.width() - start.width()) * move
        center = start.center() + (end.center() - start.center()) * move
        # Onderweg even groter, alsof de hoes uit de bak wordt getild.
        side *= 1 + 0.12 * math.sin(math.pi * move)
        turn = 1.0
        if self.golden:
            # De gouden kaart draait om en dan pas zie je welke plaat het is.
            turn = math.cos(math.pi * part(time, 60, 700))
        painter.save()
        painter.translate(center)
        painter.scale(max(0.01, abs(turn)), 1)
        square = QRectF(-side / 2, -side / 2, side, side)
        if turn > 0 and self.golden:
            card = self.reel.golden_card()
            pixels = self.reel.CARD * card.devicePixelRatio()
            painter.drawPixmap(square, card, QRectF(0, 0, pixels, pixels))
        else:
            edge = SHADOW * side / self.SLEEVE
            painter.drawPixmap(
                square.adjusted(-edge, -edge, edge, edge), self.sleeve, QRectF(self.sleeve.rect()))
        painter.restore()

    def paint_sparks(self, painter: QPainter, time: float) -> None:
        flight = part(time, 120, self.REVEAL)
        if not 0 < flight < 1:
            return
        center = self.sleeve_rect().center()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setOpacity(min(1.0, 2.5 * (1 - flight)))
        for angle, distance, size, color in self.sparks:
            reach = 90 + distance * flight
            painter.setBrush(color)
            painter.drawEllipse(
                QPointF(center.x() + math.cos(angle) * reach,
                        center.y() + math.sin(angle) * reach + 70 * flight * flight),
                size, size)
        painter.setOpacity(1)

    # --- venster ----------------------------------------------------------

    def stop_all(self) -> None:
        for running in (self.cover_wait, self.hold, self.spin_animation,
                        self.settle_animation, self.reveal_animation):
            running.stop()
        if self.sound is not None:
            self.sound.stop()
        self.revealed = False
        self.before = None
        self.reel.focus = 0.0
        self.reel.show()

    def hideEvent(self, event) -> None:
        self.stop_all()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        self.base = None
        self.reel.setGeometry(0, self.REEL_TOP, self.width(), self.reel.HEIGHT)
        middle = self.width() // 2
        self.back.setGeometry(middle - 188, 400, 150, 52)
        self.again.setGeometry(middle - 22, 400, 210, 52)
        if self.revealed:
            self.build_reveal()
        super().resizeEvent(event)
