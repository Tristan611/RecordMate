import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audio.recorder import AudioError, AudioRecorder

LISTING = """**** List of CAPTURE Hardware Devices ****
card {number}: CODEC [USB Audio CODEC], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
"""


class RecorderTest(unittest.TestCase):
    """Gebruikt een nagemaakte arecord, zodat er geen geluidskaart nodig is."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.sample = str(self.folder / "sample.wav")

        path = f"{self.folder}{os.pathsep}{os.environ['PATH']}"
        patcher = patch.dict(os.environ, {"PATH": path})
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_arecord(self, recording: str, listing: str = "") -> None:
        script = self.folder / "arecord"
        script.write_text(
            f'#!/bin/sh\nif [ "$1" = "-l" ]; then\n'
            f"cat <<'EOF'\n{listing}\nEOF\nexit 0\nfi\n{recording}\n"
        )
        script.chmod(0o755)

    def test_finds_card_again_after_number_changed(self):
        self.fake_arecord("echo 'No such device' >&2; exit 1",
                          LISTING.format(number=3))
        recorder = AudioRecorder()

        with self.assertRaisesRegex(AudioError, "plughw:3,0: No such device"):
            recorder.record(self.sample, duration=1)

        self.fake_arecord('for f; do :; done; echo "$2" > "$f"',
                          LISTING.format(number=1))
        recorder.record(self.sample, duration=1)

        self.assertEqual(Path(self.sample).read_text().strip(), "plughw:1,0")

    def test_keeps_old_default_without_listing(self):
        self.fake_arecord("exit 1")
        self.assertEqual(AudioRecorder().find_device(), "plughw:3,0")

    def test_configured_device_is_kept_after_error(self):
        self.fake_arecord("exit 1", LISTING.format(number=1))
        recorder = AudioRecorder("plughw:7,0")

        with self.assertRaises(AudioError):
            recorder.record(self.sample, duration=1)

        self.assertEqual(recorder.device, "plughw:7,0")

    def test_hanging_arecord_is_stopped(self):
        self.fake_arecord("exec sleep 30")
        recorder = AudioRecorder()
        recorder.TIMEOUT_MARGIN_SECONDS = 0.2

        with self.assertRaises(AudioError):
            recorder.measure_level(duration=0)


if __name__ == "__main__":
    unittest.main()
