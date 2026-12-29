"""De Discogs-collectie, op de Pi bewaard zodat opzoeken meteen kan."""

import asyncio
import json
import threading
from pathlib import Path
from time import time
from urllib.parse import quote

import requests

from discogs.sides import (
    Placement,
    Record,
    find_on_record,
    is_same_artist,
    is_various,
    parse_sides,
    parse_songs,
)


class LookupIncomplete(Exception):
    """Nog niet alle platen konden worden bekeken; later opnieuw proberen."""


class DiscogsLibrary:
    API = "https://api.discogs.com"
    HEADERS = {"User-Agent": "RecordMate/1.0 +https://github.com/Tristan611/RecordMate"}
    FOLDER = Path.home() / ".cache" / "recordmate" / "discogs"

    COLLECTION_MAX_AGE_SECONDS = 3600
    # Ruim onder de limiet, zodat ook de Record Picker nog bij Discogs kan.
    PAUSE_SECONDS = 3
    RETRY_SECONDS = 600

    def __init__(self, username: str, token: str, folder: Path | None = None):
        self.username = username
        self.token = token
        self.folder = folder or self.FOLDER
        self.lock = threading.Lock()
        # Release-id met titel en artiesten; None zolang er nog niets is.
        self.collection: dict[int, dict] | None = None
        self.records: dict[int, Record] = {}
        # Wordt aangeroepen als de collectie en alle nummerlijsten er zijn.
        self.on_update = None

    # --- opzoeken ---------------------------------------------------------

    def find(self, track) -> list[Placement]:
        """
        Alle plekken in de collectie waar een herkend nummer (titel en artiest)
        staat. Kan het internet op, dus aanroepen via asyncio.to_thread.
        Geeft LookupIncomplete als niet elke mogelijke plaat te bekijken was.
        """
        if not self.username:
            return []
        with self.lock:
            if self.collection is None:
                self._read_collection()
            if self.collection is None:
                raise LookupIncomplete("collectie nog niet opgehaald")

            placements = []
            for release_id, info in self.collection.items():
                artists = tuple(info["artists"])
                if is_same_artist(track.artist, artists) or is_various(artists):
                    record = self._record(release_id)
                    placements += find_on_record(record, track.title, track.artist)
            return placements

    def all_records(self) -> list[Record]:
        """
        Elke vinylplaat uit de collectie, met grote hoes maar zonder kanten.
        Leeg zolang de collectie nog niet is opgehaald. Leest alleen van schijf.
        """
        with self.lock:
            if self.collection is None:
                self._read_collection()
            return [
                Record(key, info["title"], tuple(info["artists"]), cover_url=info["cover_url"])
                for key, info in (self.collection or {}).items()
            ]

    def saved_records(self) -> list[Record]:
        """
        Als all_records, met nummers voor zover hun lijst al bewaard is. Leest
        alleen van schijf. Dezelfde plaat blijft hetzelfde object.
        """
        with self.lock:
            if self.collection is None:
                self._read_collection()
            records = []
            for key, info in (self.collection or {}).items():
                if key not in self.records:
                    tracklist = self._read(self._release_path(key))
                    if tracklist is None:
                        records.append(Record(
                            key, info["title"], tuple(info["artists"]),
                            cover_url=info["cover_url"],
                        ))
                        continue
                    self._keep(key, tracklist)
                records.append(self.records[key])
            return records

    def _record(self, release_id: int) -> Record:
        if release_id not in self.records:
            tracklist = self._read(self._release_path(release_id))
            if tracklist is None:
                try:
                    tracklist = self._download_tracklist(release_id)
                except (requests.RequestException, ValueError) as error:
                    raise LookupIncomplete(type(error).__name__) from error
            self._keep(release_id, tracklist)
        return self.records[release_id]

    def _keep(self, release_id: int, tracklist: list[dict]) -> None:
        info = self.collection[release_id]
        self.records[release_id] = Record(
            release_id, info["title"], tuple(info["artists"]), parse_sides(tracklist),
            info["cover_url"], parse_songs(tracklist),
        )

    # --- bijhouden --------------------------------------------------------

    async def keep_up_to_date(self) -> None:
        """Haalt elk uur de collectie op, en daarna rustig elke nieuwe nummerlijst."""
        if not self.username:
            print("[DISCOGS] Geen DISCOGS_USERNAME in .env, dus geen seintje om te draaien.")
            return
        if not self.token:
            print("[DISCOGS] Zonder DISCOGS_TOKEN in .env geeft Discogs geen nummerlijsten.")
        while True:
            try:
                await self._update()
                # Na een herstart telt de leeftijd van de bewaarde lijst mee.
                age = await asyncio.to_thread(self._age)
                pause = min(max(60, self.COLLECTION_MAX_AGE_SECONDS - age),
                            self.COLLECTION_MAX_AGE_SECONDS)
            except Exception as error:
                status = getattr(getattr(error, "response", None), "status_code", "")
                print(f"[DISCOGS] Bijwerken mislukt ({type(error).__name__} {status}), later opnieuw.")
                pause = self.RETRY_SECONDS
            await asyncio.sleep(pause)

    async def _update(self) -> None:
        if not await asyncio.to_thread(self._is_fresh):
            await asyncio.to_thread(self._download_collection)

        missing = [
            release_id for release_id in self.collection
            if not self._release_path(release_id).exists()
        ]
        for release_id in missing:
            await asyncio.to_thread(self._download_tracklist, release_id)
            await asyncio.sleep(self.PAUSE_SECONDS)
        usable = await asyncio.to_thread(self._count_usable)
        print(
            f"[DISCOGS] {len(self.collection)} platen klaar, {len(missing)} nieuw "
            f"opgehaald, {usable} met kantindeling."
        )
        if self.on_update is not None:
            self.on_update()

    def _count_usable(self) -> int:
        with self.lock:
            return sum(bool(self._record(release_id).sides) for release_id in self.collection)

    def _age(self) -> float:
        with self.lock:
            return time() - self._read_collection()

    def _is_fresh(self) -> bool:
        return 0 <= self._age() < self.COLLECTION_MAX_AGE_SECONDS

    def _download_collection(self) -> None:
        collection, page, pages = {}, 1, 1
        while page <= pages:
            data = self._get(
                f"/users/{quote(self.username, safe='')}/collection/folders/0/releases",
                page=page, per_page=100,
            )
            for item in data["releases"]:
                info = item["basic_information"]
                if any(part["name"] == "Vinyl" for part in info.get("formats") or []):
                    collection[item["id"]] = {
                        "title": info["title"],
                        "artists": [artist["name"] for artist in info["artists"]],
                        "cover_url": info.get("cover_image") or info.get("thumb") or "",
                    }
            pages = data["pagination"]["pages"]
            page += 1

        with self.lock:
            self.collection = collection
            self._write(self.folder / "collectie.json", {
                "username": self.username,
                "saved_at": time(),
                "releases": {str(key): value for key, value in collection.items()},
            })

    def _download_tracklist(self, release_id: int) -> list[dict]:
        try:
            tracklist = self._get(f"/releases/{release_id}").get("tracklist") or []
        except requests.HTTPError as error:
            if error.response.status_code != 404:
                raise
            # Van Discogs verwijderd: niet steeds opnieuw proberen.
            tracklist = []
        self._write(self._release_path(release_id), tracklist)
        return tracklist

    def _get(self, path: str, **params) -> dict:
        headers = dict(self.HEADERS)
        if self.token:
            headers["Authorization"] = f"Discogs token={self.token}"
        response = requests.get(self.API + path, headers=headers, params=params, timeout=15)
        response.raise_for_status()
        return response.json()

    # --- bestanden --------------------------------------------------------

    def _release_path(self, release_id: int) -> Path:
        return self.folder / "platen" / f"{release_id}.json"

    def _read_collection(self) -> float:
        """Leest de bewaarde collectie en geeft terug van wanneer die is."""
        saved = self._read(self.folder / "collectie.json")
        if not saved or saved.get("username") != self.username:
            return 0.0
        self.collection = {int(key): value for key, value in saved["releases"].items()}
        return saved["saved_at"]

    @staticmethod
    def _read(path: Path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @staticmethod
    def _write(path: Path, data) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Eerst los wegschrijven: stroomuitval laat dan geen half bestand achter.
            temporary = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
        except OSError as error:
            print(f"[DISCOGS] Bewaren mislukt: {error}")
