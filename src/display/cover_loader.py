"""Zoekt de hoes bij precies één nummer. Antwoorden voor een ouder nummer vervallen."""

import json
import re

from PySide6.QtCore import QObject, QTimer, QUrl, QUrlQuery, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from display.theme import read_cover

SIZE_IN_URL = re.compile(r"/\d+x\d+(?=[a-z]*(?:-\d+)?\.(?:jpg|jpeg|png|webp))", re.IGNORECASE)


def cover_urls(url: str) -> list[str]:
    """Eerst een scherpe versie, daarna het origineel."""
    if not url:
        return []
    sharp = SIZE_IN_URL.sub("/800x800", url) if "mzstatic.com" in url else url
    return list(dict.fromkeys((sharp, url)))


def _plain(text: str) -> str:
    text = re.sub(r"[(\[].*?[)\]]", " ", text.casefold())
    text = re.split(r"\s(?:feat|ft|featuring)\b\.?", text)[0]
    return " ".join(re.findall(r"\w+", text))


def match_search(results: list[dict], title: str, artist: str, album: str) -> str:
    """Alleen een hoes waarvan titel en artiest echt kloppen; liefst hetzelfde album."""
    if not _plain(title) or not _plain(artist):
        return ""
    matches = [
        item for item in results
        if item.get("artworkUrl100")
        and _plain(item.get("trackName", "")) == _plain(title)
        and _plain(item.get("artistName", "")) == _plain(artist)
    ]
    if album:
        matches = [
            item for item in matches
            if _plain(item.get("collectionName", "")) == _plain(album)
        ]
    return matches[0]["artworkUrl100"] if matches else ""


class CoverLoader(QObject):
    loaded = Signal(object, object, str)
    RETRY_SECONDS = (3, 10, 30, 60, 300)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.on_finished)
        self.request_id = 0
        self.track = None
        self.queue: list[str] = []
        self.attempt = 0
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.begin)

    def load(self, track) -> None:
        self.cancel()
        self.track = track
        self.begin()

    def cancel(self) -> None:
        self.request_id += 1
        self.retry.stop()
        self.attempt = 0
        self.track = None
        self.queue = []

    def begin(self) -> None:
        self.queue = cover_urls(self.track.cover_url)
        self.next_url()

    def next_url(self) -> None:
        if self.queue:
            self.get(QUrl(self.queue.pop(0)), "cover")
        else:
            url = QUrl("https://itunes.apple.com/search")
            query = QUrlQuery()
            term = QUrl.toPercentEncoding(f"{self.track.artist} {self.track.title}")
            query.addQueryItem("term", bytes(term).decode())
            query.addQueryItem("entity", "song")
            query.addQueryItem("country", "NL")
            query.addQueryItem("limit", "25")
            url.setQuery(query)
            self.get(url, "search")

    def get(self, url: QUrl, kind: str) -> None:
        request = QNetworkRequest(url)
        request.setTransferTimeout(8000)
        request.setRawHeader(b"User-Agent", b"RecordMate/1.0")
        reply = self.network.get(request)
        reply.setProperty("request_id", self.request_id)
        reply.setProperty("kind", kind)

    def on_finished(self, reply: QNetworkReply) -> None:
        reply.deleteLater()
        if reply.property("request_id") != self.request_id:
            return
        failed = reply.error() != QNetworkReply.NetworkError.NoError
        self.handle(reply.property("kind"), b"" if failed else bytes(reply.readAll()))

    def handle(self, kind: str, data: bytes) -> None:
        if kind == "cover" or kind == "found":
            result = read_cover(data) if data else None
            if result is not None:
                self.loaded.emit(*result)
            elif kind == "cover":
                self.next_url()
            else:
                self.schedule_retry()
            return
        try:
            results = json.loads(data).get("results", []) if data else []
        except (ValueError, AttributeError):
            results = []
        found = match_search(
            results, self.track.title, self.track.artist, getattr(self.track, "album", "")
        )
        if found:
            self.get(QUrl(cover_urls(found)[0]), "found")
        else:
            self.schedule_retry()

    def schedule_retry(self) -> None:
        """Blijft proberen zolang dit nummer speelt, met steeds langere pauzes."""
        delay = self.RETRY_SECONDS[min(self.attempt, len(self.RETRY_SECONDS) - 1)]
        self.attempt += 1
        print(f"[DISPLAY] Nog geen juiste hoes; nieuwe poging over {delay} s.")
        self.retry.start(delay * 1000)
