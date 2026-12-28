import math
import os
import re
import subprocess
import wave
from array import array
from pathlib import Path


class AudioError(Exception):
    """Opnemen lukte niet, bijvoorbeeld omdat de geluidskaart weg is."""


class AudioRecorder:
    DEFAULT_CARD = "3"

    # Extra tijd bovenop de opnameduur voordat arecord als vastgelopen geldt.
    TIMEOUT_MARGIN_SECONDS = 5

    def __init__(self, device: str | None = None):
        self.configured_device = device or None
        self.device = self.configured_device

    def find_device(self) -> str:
        """
        Zoekt de geluidskaart op. Het kaartnummer kan veranderen na een
        herstart of als de USB-kabel los is geweest.
        """
        try:
            listing = subprocess.run(
                ["arecord", "-l"],
                capture_output=True,
                text=True,
                timeout=self.TIMEOUT_MARGIN_SECONDS,
                env={**os.environ, "LC_ALL": "C"},
            ).stdout
        except (OSError, subprocess.TimeoutExpired):
            listing = ""

        cards = re.findall(
            r"^card (\d+): (.*), device (\d+):", listing, re.MULTILINE
        )

        def preference(card) -> int:
            number, name, _ = card
            if "USB Audio CODEC" in name:  # zo meldt de UCA202 zich
                return 0
            if number == self.DEFAULT_CARD:
                return 1
            return 2 if "USB" in name else 3

        if not cards:
            return f"plughw:{self.DEFAULT_CARD},0"

        number, _, subdevice = min(cards, key=preference)
        return f"plughw:{number},{subdevice}"

    def _capture(self, path: Path, duration: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)

        if self.device is None:
            self.device = self.find_device()
            print(f"[AUDIO] Geluidskaart: {self.device}")

        command = [
            "arecord",
            "-D", self.device,
            "-f", "cd",
            "-d", str(duration),
            str(path),
        ]

        try:
            subprocess.run(
                command,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=duration + self.TIMEOUT_MARGIN_SECONDS,
            )
        except (OSError, subprocess.SubprocessError) as error:
            device = self.device
            # Volgende keer opnieuw zoeken, tenzij de kaart vast is ingesteld.
            self.device = self.configured_device

            reason = str(error)
            if isinstance(error, subprocess.CalledProcessError):
                reason = error.stderr.decode(errors="replace").strip() or reason
            raise AudioError(f"{device}: {reason}") from error

    def record(
        self,
        output_path="recordings/latest.wav",
        duration=3,
    ) -> Path:
        path = Path(output_path)
        self._capture(path, duration)

        if not path.exists():
            raise AudioError(f"Audiobestand niet gevonden: {path}")

        return path

    def measure_level(
        self,
        duration: int = 1,
        output_path: str = "recordings/level_probe.wav",
    ) -> float:
        path = Path(output_path)
        self._capture(path, duration)

        with wave.open(str(path), "rb") as wav_file:
            sample_width = wav_file.getsampwidth()

            if sample_width != 2:
                raise ValueError(
                    f"Onverwachte samplebreedte: {sample_width} bytes"
                )

            frames = wav_file.readframes(wav_file.getnframes())

        samples = array("h")
        samples.frombytes(frames)

        if not samples:
            return 0.0

        sum_of_squares = sum(sample * sample for sample in samples)

        return math.sqrt(sum_of_squares / len(samples))
