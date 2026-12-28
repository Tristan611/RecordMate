import audioop
import io
import math
import os
import queue
import re
import subprocess
import threading
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from core.config import Config

RATE = 44100
CHANNELS = 2
SAMPLE_WIDTH = 2
CHUNK_SECONDS = 0.5
CHUNK_BYTES = int(RATE * CHUNK_SECONDS) * CHANNELS * SAMPLE_WIDTH

TARGET_LEVEL = 2000
MAX_GAIN = 32


class AudioError(Exception):
    """Opnemen lukt niet, bijvoorbeeld omdat de geluidskaart weg is."""


@dataclass
class Chunk:
    """Een halve seconde geluid."""

    data: bytes
    ended_at: float  # time.monotonic()

    @property
    def level(self) -> float:
        """Geluidsniveau (RMS). Eén op de vijf samples is daarvoor genoeg."""
        samples = array("h", self.data)[::5]
        return math.sqrt(sum(s * s for s in samples) / len(samples))


def amplify(data: bytes) -> bytes:
    """
    Versterkt zacht geluid. Shazam negeert heel zwakke tonen, waardoor er van
    een zacht begin te weinig overblijft om te herkennen.
    """
    level = audioop.rms(data, SAMPLE_WIDTH)
    if level == 0 or level >= TARGET_LEVEL:
        return data
    return audioop.mul(data, SAMPLE_WIDTH, min(TARGET_LEVEL / level, MAX_GAIN))


def to_wav(chunks: list[Chunk]) -> bytes:
    data = amplify(b"".join(chunk.data for chunk in chunks))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(RATE)
        wav_file.writeframes(data)
    return buffer.getvalue()


class AudioListener:
    """
    Luistert doorlopend mee. Een eigen thread leest arecord uit, zodat er
    geen geluid verloren gaat als het scherm even druk is.
    """

    CARDS_DIR = Path("/proc/asound")
    # USB-nummer van de chipfamilie in de UCA202 (Burr-Brown PCM29xx).
    UCA202_CHIP = "08bb:29"
    # Zo lang mag arecord niets leveren voordat het als vastgelopen geldt.
    TIMEOUT_SECONDS = 5

    def __init__(self, device: str | None = None):
        self.configured_device = device or Config().audio_device or None
        self.process: subprocess.Popen | None = None
        self.chunks: queue.Queue[Chunk | None] = queue.Queue()

    def find_device(self) -> str:
        """
        Zoekt de UCA202 op. Kaartnummers kunnen wisselen na een herstart, en
        een microfoon mag nooit voor de platenspeler worden aangezien.
        """
        try:
            listing = subprocess.run(
                ["arecord", "-l"],
                capture_output=True,
                text=True,
                timeout=self.TIMEOUT_SECONDS,
                env={**os.environ, "LC_ALL": "C"},
            ).stdout
        except (OSError, subprocess.TimeoutExpired) as error:
            raise AudioError(f"arecord -l lukt niet: {error}") from error

        cards = re.findall(
            r"^card (\d+): (.*), device (\d+):", listing, re.MULTILINE
        )

        for number, name, subdevice in cards:
            if "USB Audio CODEC" in name or self.has_uca202_chip(number):
                return f"plughw:{number},{subdevice}"

        found = ", ".join(name for _, name, _ in cards) or "niets"
        raise AudioError(
            f"geluidskaart van de platenspeler niet gevonden (wel: {found}). "
            "Een andere kaart kiezen kan met AUDIO_DEVICE in .env"
        )

    def has_uca202_chip(self, number: str) -> bool:
        try:
            usb_id = (self.CARDS_DIR / f"card{number}" / "usbid").read_text()
        except OSError:
            return False
        return usb_id.startswith(self.UCA202_CHIP)

    def start(self) -> None:
        self.stop()

        device = self.configured_device or self.find_device()
        print(f"[AUDIO] Geluidskaart: {device}")

        try:
            # Foutmeldingen van arecord gaan rechtstreeks naar het logboek.
            self.process = subprocess.Popen(
                ["arecord", "-q", "-D", device, "-f", "cd", "-t", "raw"],
                stdout=subprocess.PIPE,
            )
        except OSError as error:
            raise AudioError(f"arecord start niet: {error}") from error

        self.chunks = queue.Queue()
        threading.Thread(
            target=self._collect,
            args=(self.process.stdout, self.chunks),
            daemon=True,
        ).start()

    @staticmethod
    def _collect(stream, chunks) -> None:
        with stream:
            while len(data := stream.read(CHUNK_BYTES)) == CHUNK_BYTES:
                chunks.put(Chunk(data, monotonic()))
        chunks.put(None)

    def read(self) -> Chunk:
        """Wacht op de volgende halve seconde geluid."""
        try:
            chunk = self.chunks.get(timeout=self.TIMEOUT_SECONDS)
        except queue.Empty:
            raise AudioError("arecord levert geen geluid meer") from None

        if chunk is None:
            raise AudioError("arecord is gestopt")

        return chunk

    def stop(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            self.process = None
