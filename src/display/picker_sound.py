from math import exp, pi, sin
from pathlib import Path
from struct import pack
import wave

from PySide6.QtCore import QObject, QProcess, QTemporaryDir


SAMPLE_RATE = 44100


def write_tone(
    path: Path, notes: tuple[tuple[float, float, float], ...], gain: float = 0.35
) -> None:
    length = max(start + duration for start, duration, _ in notes)
    samples = [0.0] * round(length * SAMPLE_RATE)
    for start, duration, frequency in notes:
        offset = round(start * SAMPLE_RATE)
        for index in range(min(round(duration * SAMPLE_RATE), len(samples) - offset)):
            elapsed = index / SAMPLE_RATE
            envelope = min(elapsed / 0.003, 1.0) * exp(-5 * elapsed / duration)
            samples[offset + index] += gain * envelope * sin(2 * pi * frequency * elapsed)

    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        file.writeframes(pack(f"<{len(samples)}h", *(int(value * 32767) for value in samples)))


class PickerSound(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.directory = QTemporaryDir()
        self.pending_chime = False
        self.player = QProcess(self)
        self.player.setProgram("aplay")
        self.player.finished.connect(self.playback_finished)
        self.player.errorOccurred.connect(self.playback_error)

        self.tick = self.make_effect("tick", ((0.0, 0.035, 980),), 0.17)
        self.chime = self.make_effect(
            "chime", ((0.0, 0.15, 523.25), (0.075, 0.24, 783.99)), 0.35
        )

    def make_effect(self, name, notes, gain) -> Path | None:
        if not self.directory.isValid():
            return None

        path = Path(self.directory.filePath(f"{name}.wav"))
        try:
            write_tone(path, notes, gain)
        except OSError as error:
            print(f"[PICKER AUDIO] Kon {name} niet maken: {error}", flush=True)
            return None
        return path

    def play(self, path: Path | None) -> None:
        if path is not None:
            self.player.setArguments(["-q", str(path)])
            self.player.start()

    def card_passed(self) -> None:
        if self.player.state() == QProcess.ProcessState.NotRunning:
            self.play(self.tick)

    def selected(self) -> None:
        if self.player.state() == QProcess.ProcessState.NotRunning:
            self.play(self.chime)
        else:
            self.pending_chime = True

    def playback_finished(self, exit_code, exit_status) -> None:
        details = bytes(self.player.readAllStandardError()).decode(errors="replace").strip()
        if exit_status == QProcess.ExitStatus.NormalExit and exit_code:
            print(f"[PICKER AUDIO] aplay: {details or exit_code}", flush=True)
        if self.pending_chime:
            self.pending_chime = False
            self.play(self.chime)

    def playback_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self.pending_chime = False
            print(f"[PICKER AUDIO] aplay kon niet starten: {self.player.errorString()}", flush=True)

    def stop(self) -> None:
        self.pending_chime = False
        if self.player.state() != QProcess.ProcessState.NotRunning:
            self.player.kill()
