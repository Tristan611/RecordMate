"""
Geluid bij "Kies een plaat". Alles wordt hier zelf berekend, dus er zijn geen
geluidsbestanden van anderen nodig.
"""

import wave
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QProcess, QTemporaryDir

SAMPLE_RATE = 44100


def _time(seconds: float) -> np.ndarray:
    return np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE


def _noise(seconds: float, smoothing: int, seed: int) -> np.ndarray:
    """Ruis; hoe meer smoothing, hoe doffer."""
    noise = np.random.default_rng(seed).uniform(-1, 1, round(seconds * SAMPLE_RATE))
    window = np.hanning(smoothing + 2)
    noise = np.convolve(noise, window / window.sum(), "same")
    return noise / np.abs(noise).max()


def flip(seed: int) -> np.ndarray:
    """Een kartonnen hoes die in de bak tegen de volgende valt."""
    t = _time(0.06)
    card = _noise(0.06, 9 + 3 * seed, seed) * np.exp(-t * 130)
    knock = np.sin(2 * np.pi * (330 + 14 * seed) * t) * np.exp(-t * 75)
    return (0.55 * card + 0.5 * knock) * np.minimum(t / 0.0008, 1)


def landing() -> np.ndarray:
    """Doffe bons als de band stilstaat."""
    t = _time(0.5)
    drop = np.sin(2 * np.pi * (52 * t + 4.5 * (1 - np.exp(-t * 26)))) * np.exp(-t * 9)
    return drop * np.minimum(t / 0.002, 1)


def note(frequency: float, seconds: float) -> np.ndarray:
    """Warme toon, als een elektrische piano."""
    t = _time(seconds)
    tone = sum(
        level * np.sin(2 * np.pi * frequency * multiple * t) * np.exp(-t * decay)
        for multiple, level, decay in ((1, 1, 2.4), (2, 0.35, 4), (3, 0.12, 7), (7, 0.05, 16))
    )
    return tone * np.minimum(t / 0.004, 1) * np.minimum((seconds - t) / 0.08, 1)


def crackle(seconds: float) -> np.ndarray:
    """De naald die in de groef zakt."""
    random = np.random.default_rng(33)
    track = 0.02 * _noise(seconds, 5, 34)
    for start in random.integers(0, len(track) - 90, round(seconds * 26)):
        track[start:start + 90] += (
            random.uniform(0.05, 0.3) * random.choice((-1, 1)) * np.exp(-np.arange(90) / 12)
        )
    fade = np.linspace(0, 1, len(track))
    return track * np.minimum(fade / 0.05, 1) * (1 - fade)


# (begin in seconden, toonhoogte)
CHORD = ((0, 146.83), (0.07, 220.0), (0.14, 293.66), (0.21, 369.99), (0.28, 440.0), (0.35, 659.26))
FANFARE = (
    (0, 146.83), (0, 293.66), (0.13, 369.99), (0.26, 440.0), (0.39, 587.33),
    (0.62, 196.0), (0.62, 493.88), (0.62, 739.99), (0.75, 880.0), (0.88, 1174.66), (1.01, 1479.98),
)


def reveal(golden: bool) -> np.ndarray:
    melody = FANFARE if golden else CHORD
    length = 2.6 if golden else 1.8
    track = np.zeros(round((melody[-1][0] + length + 0.1) * SAMPLE_RATE))
    for start, frequency in melody:
        add(track, start, note(frequency, length), 0.2)
    add(track, 0, crackle(len(track) / SAMPLE_RATE), 0.5)
    return track


def add(track: np.ndarray, start: float, sound: np.ndarray, gain: float) -> None:
    offset = round(start * SAMPLE_RATE)
    sound = sound[:max(0, len(track) - offset)]
    track[offset:offset + len(sound)] += gain * sound


class PickerSound(QObject):
    """
    Maakt per keer één geluidsspoor: tikken, bons en slotakkoord. Eén keer
    aplay starten is voor de Pi veel lichter dan een programma per tik.
    """

    def __init__(self, parent):
        super().__init__(parent)
        self.directory = QTemporaryDir()
        self.player = QProcess(self)
        self.player.setProgram("aplay")
        self.player.finished.connect(self.playback_finished)
        self.player.errorOccurred.connect(self.playback_error)
        self.flips = [flip(seed) for seed in range(4)]
        self.landing = landing()
        self.reveals = {golden: reveal(golden) for golden in (False, True)}

    def render(self, ticks: list[float], stop: float, shown: float, golden: bool) -> np.ndarray:
        ending = self.reveals[golden]
        track = np.zeros(round(shown * SAMPLE_RATE) + len(ending))
        previous = 0.0
        for index, moment in enumerate(ticks):
            # Snel achter elkaar zachter, de laatste losse tikken juist duidelijk.
            gap = min(moment - previous, 0.4) if index else 0.04
            add(track, moment, self.flips[index * 7 % 4], 0.26 + 0.9 * gap)
            previous = moment
        add(track, stop, self.landing, 0.5)
        add(track, shown, ending, 1.0)
        return np.tanh(track)

    def play(self, ticks: list[float], stop: float, shown: float, golden: bool) -> None:
        self.stop()
        if not self.directory.isValid():
            return
        path = Path(self.directory.filePath("kies-een-plaat.wav"))
        samples = (self.render(ticks, stop, shown, golden) * 0.8 * 32767).astype("<i2")
        try:
            with wave.open(str(path), "wb") as file:
                file.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
                file.writeframes(samples.tobytes())
        except OSError as error:
            print(f"[PICKER AUDIO] Kon het geluid niet maken: {error}", flush=True)
            return
        self.player.setArguments(["-q", str(path)])
        self.player.start()

    def playback_finished(self, exit_code, exit_status) -> None:
        details = bytes(self.player.readAllStandardError()).decode(errors="replace").strip()
        if exit_status == QProcess.ExitStatus.NormalExit and exit_code:
            print(f"[PICKER AUDIO] aplay: {details or exit_code}", flush=True)

    def playback_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            print(f"[PICKER AUDIO] aplay kon niet starten: {self.player.errorString()}", flush=True)

    def stop(self) -> None:
        if self.player.state() != QProcess.ProcessState.NotRunning:
            self.player.kill()
            self.player.waitForFinished(300)
