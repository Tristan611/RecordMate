"""Zoekt de hoes bij precies één nummer. Antwoorden voor een ouder nummer vervallen."""

import hashlib
import json
import re
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl, QUrlQuery, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from display.theme import read_cover

SIZE_IN_URL = re.compile(r"/\d+x\d+(?=[a-z]*(?:-\d+)?\.(?:jpg|jpeg|png|webp))", re.IGNORECASE)
# Alleen toevoegingen waarbij de hoes gelijk blijft. "Live" of "Vol. 2" hoort hier niet bij.
EDITION = re.compile(
    r"[(\[][^)\]]*\b(?:deluxe|remaster(?:ed)?|expanded|bonus|explicit)\b[^)\]]*[)\]]"
    r"|\s-\s(?:single|ep)$"
)


def sharp_url(url: str) -> str:
    return SIZE_IN_URL.sub("/800x800", url) if "mzstatic.com" in url else url


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text))


def _plain(text: str) -> str:
    text = re.sub(r"[(\[].*?[)\]]", " ", text.casefold())
    return _words(re.split(r"\s(?:feat|ft|featuring)\b\.?", text)[0])


def _album(text: str) -> str:
    return _words(EDITION.sub(" ", text.casefold()))


def match_search(results: list[dict], title: str, artist: str, album: str) -> str:
    """Alleen een hoes waarvan titel, artiest en (als bekend) album echt kloppen."""
    if not _plain(title) or not _plain(artist):
        return ""
    for item in results:
        if (
            item.get("artworkUrl100")
            and _plain(item.get("trackName", "")) == _plain(title)
            and _plain(item.get("artistName", "")) == _plain(artist)
            and (not album or _album(item.get("collectionName", "")) == _album(album))
        ):
            return item["artworkUrl100"]
    return ""


def match_album(results: list[dict], album_id: str) -> str:
    """De hoes van precies het album dat Shazam noemt."""
    for item in results:
        if (
            album_id
            and item.get("wrapperType") == "collection"
            and str(item.get("collectionId")) == album_id
        ):
            return item.get("artworkUrl100") or ""
    return ""


class CoverStore:
    """Bewaart hoezen per artiest en album, zodat ze de volgende keer direct klaarstaan."""

    MAX_FILES = 500

    def __init__(self, folder: Path):
        self.folder = folder

    def path(self, track) -> Path | None:
        artist, album = track.artist.strip(), (getattr(track, "album", "") or "").strip()
        if not artist or not album:
            return None
        key = f"{artist}\n{album}".casefold().encode()
        return self.folder / hashlib.sha256(key).hexdigest()

    def read(self, track) -> bytes:
        path = self.path(track)
        try:
            return path.read_bytes() if path else b""
        except OSError:
            return b""

    def write(self, track, data: bytes) -> None:
        path = self.path(track)
        if path is None:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            # Eerst los wegschrijven: stroomuitval laat dan geen halve hoes achter.
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(data)
            temporary.replace(path)
            files = sorted(self.folder.iterdir(), key=lambda file: file.stat().st_mtime)
            for old in files[:-self.MAX_FILES]:
                old.unlink()
        except OSError as error:
            print(f"[DISPLAY] Hoes bewaren mislukt: {error}")


class CoverLoader(QObject):
    """
    Bronnen, in volgorde van voorkeur:

    1. eerder bewaarde hoes van hetzelfde album;
    2. de hoes van Shazam, scherp en gewoon tegelijk;
    3. Apple, als Shazam niets heeft of te lang doet over een antwoord.
    """

    loaded = Signal(object, object, str)
    RETRY_SECONDS = (2, 4, 8, 15, 30, 60, 300)
    BACKUP_AFTER_MS = 1200
    # Ruim: op een trage verbinding duurde een antwoord op de Pi tot 18 seconden.
    # De bronnen lopen tegelijk, dus lang wachten houdt niets anders tegen.
    TIMEOUT_MS = 25000

    def __init__(self, store: CoverStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.on_finished)
        self.request_id = 0
        self.track = None
        self.last_resort = ""
        self.shown = ""
        self.waiting = 0
        self.backup_started = False
        self.attempt = 0
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.begin)
        self.backup = QTimer(self)
        self.backup.setSingleShot(True)
        self.backup.setInterval(self.BACKUP_AFTER_MS)
        self.backup.timeout.connect(self.start_backup)

    def load(self, track, last_resort: str = "") -> None:
        """last_resort is een hoes voor als Shazam en Apple allebei niets hebben."""
        self.cancel()
        self.track = track
        self.last_resort = last_resort
        saved = self.store.read(track)
        if not (saved and self.show(saved, "bewaard")):
            self.begin()

    def cancel(self) -> None:
        self.request_id += 1
        self.retry.stop()
        self.backup.stop()
        self.attempt = 0
        self.track = None
        self.shown = ""

    def begin(self) -> None:
        self.request_id += 1
        self.waiting = 0
        self.backup_started = False
        url = self.track.cover_url
        if not url:
            self.start_backup()
            return
        if sharp_url(url) != url:
            self.get(QUrl(sharp_url(url)), "scherp")
        self.get(QUrl(url), "shazam")
        self.backup.start()

    def start_backup(self) -> None:
        if self.backup_started or self.shown:
            return
        self.backup_started = True
        self.backup.stop()
        ids = [
            value for name in ("apple_album_id", "apple_song_id")
            if (value := getattr(self.track, name, "")).isdigit()
        ]
        if ids:
            self.get(self.apple_url("lookup", id=",".join(ids)), "zoeken")
        self.get(
            self.apple_url(
                "search", term=f"{self.track.artist} {self.track.title}",
                entity="song", limit="50",
            ),
            "zoeken",
        )

    @staticmethod
    def apple_url(path: str, **values: str) -> QUrl:
        url = QUrl(f"https://itunes.apple.com/{path}")
        query = QUrlQuery()
        for name, value in {**values, "country": "NL"}.items():
            query.addQueryItem(name, bytes(QUrl.toPercentEncoding(value)).decode())
        url.setQuery(query)
        return url

    def get(self, url: QUrl, kind: str) -> None:
        self.waiting += 1
        request = QNetworkRequest(url)
        request.setTransferTimeout(self.TIMEOUT_MS)
        request.setRawHeader(b"User-Agent", b"RecordMate/1.0")
        reply = self.network.get(request)
        reply.setProperty("request_id", self.request_id)
        reply.setProperty("kind", kind)

    def on_finished(self, reply: QNetworkReply) -> None:
        reply.deleteLater()
        if reply.property("request_id") != self.request_id:
            return
        kind, data = reply.property("kind"), b""
        if reply.error() == QNetworkReply.NetworkError.NoError:
            data = bytes(reply.readAll())
        else:
            print(f"[DISPLAY] Hoes ({kind}) mislukt: {reply.errorString()}")
        self.handle(kind, data)

    def handle(self, kind: str, data: bytes) -> None:
        self.waiting -= 1
        if kind == "zoeken":
            found = "" if self.shown else self.find(data)
            if found:
                self.get(QUrl(sharp_url(found)), "apple")
            elif not self.shown and self.last_resort.startswith("https://"):
                self.get(QUrl(self.last_resort), "discogs")
        elif data and (not self.shown or (self.shown, kind) == ("shazam", "scherp")):
            if self.show(data, kind):
                self.store.write(self.track, data)

        if self.waiting or self.shown:
            return
        if not self.backup_started:
            self.start_backup()
        else:
            self.schedule_retry()

    def find(self, data: bytes) -> str:
        try:
            results = json.loads(data)["results"] if data else []
        except (ValueError, KeyError, TypeError):
            return ""
        return match_album(
            results, getattr(self.track, "apple_album_id", "")
        ) or match_search(
            results, self.track.title, self.track.artist, getattr(self.track, "album", "")
        )

    def show(self, data: bytes, kind: str) -> bool:
        result = read_cover(data)
        if result is None:
            return False
        self.shown = kind
        self.backup.stop()
        print(f"[DISPLAY] Hoes getoond (bron: {kind}).")
        self.loaded.emit(*result)
        return True

    def schedule_retry(self) -> None:
        """Blijft proberen zolang dit nummer speelt, met steeds langere pauzes."""
        delay = self.RETRY_SECONDS[min(self.attempt, len(self.RETRY_SECONDS) - 1)]
        self.attempt += 1
        print(
            f"[DISPLAY] Nog geen juiste hoes (Shazam gaf "
            f"{'wel' if self.track.cover_url else 'geen'} hoes door); "
            f"nieuwe poging over {delay} s."
        )
        self.retry.start(delay * 1000)
