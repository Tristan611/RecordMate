import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audio.listener import (
    CHUNK_BYTES,
    AudioError,
    AudioListener,
    Chunk,
    amplify,
)

LISTING = """**** List of CAPTURE Hardware Devices ****
card {number}: CODEC [USB Audio CODEC], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
"""
MICROPHONE = "card {}: Device [USB PnP Sound Device], device 0: USB Audio\n"


class ListenerTest(unittest.TestCase):
    """Gebruikt een nagemaakte arecord, zodat er geen geluidskaart nodig is."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

        path = f"{self.folder}{os.pathsep}{os.environ['PATH']}"
        for patcher in (
            patch.dict(os.environ, {"PATH": path}), patch("builtins.print")
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.listener = AudioListener()
        self.addCleanup(self.listener.stop)

    def fake_arecord(
        self, recording: str, number: int = 3, listing: str = LISTING
    ) -> None:
        script = self.folder / "arecord"
        script.write_text(
            f'#!/bin/sh\nif [ "$1" = "-l" ]; then\n'
            f"cat <<'EOF'\n{listing.format(number=number)}\nEOF\nexit 0\nfi\n"
            f'echo "$3" > "{self.folder}/device"\n{recording}\n'
        )
        script.chmod(0o755)

    def test_reads_chunks_until_the_card_disappears(self):
        self.fake_arecord(f"head -c {CHUNK_BYTES * 2} /dev/zero")
        self.listener.start()

        self.assertEqual(self.listener.read().level, 0)
        self.assertEqual(self.listener.read().level, 0)
        with self.assertRaises(AudioError):
            self.listener.read()

    def test_finds_card_again_after_number_changed(self):
        self.fake_arecord("exit 1", number=3)
        self.listener.start()
        with self.assertRaises(AudioError):
            self.listener.read()

        self.fake_arecord("exec cat /dev/zero", number=1)
        self.listener.start()
        self.listener.read()
        self.assertEqual(
            (self.folder / "device").read_text().strip(), "plughw:1,0"
        )

    def test_never_takes_the_microphone(self):
        for listing, expected in (
            (MICROPHONE.format(1) + LISTING, "plughw:3,0"),
            (LISTING + MICROPHONE.format(4), "plughw:3,0"),
        ):
            self.fake_arecord("exit 1", listing=listing)
            self.assertEqual(self.listener.find_device(), expected)

        # Ook niet op het oude nummer van de UCA202, of als die los is.
        self.fake_arecord("exit 1", listing=MICROPHONE.format(3))
        with self.assertRaisesRegex(AudioError, "USB PnP Sound Device"):
            self.listener.start()

    def test_recognizes_chip_when_name_differs(self):
        self.listener.CARDS_DIR = self.folder
        (self.folder / "card3").mkdir()
        (self.folder / "card3" / "usbid").write_text("08bb:2902\n")
        self.fake_arecord(
            "exit 1", listing=MICROPHONE.format(1) + MICROPHONE.format(3)
        )
        self.assertEqual(self.listener.find_device(), "plughw:3,0")

    def test_hanging_arecord_is_noticed(self):
        self.fake_arecord("exec sleep 30")
        self.listener.TIMEOUT_SECONDS = 0.2
        self.listener.start()
        with self.assertRaises(AudioError):
            self.listener.read()

    def test_amplifies_only_soft_sound(self):
        def sound(level):
            return Chunk(level.to_bytes(2, "little") * 1000, 0)

        soft = Chunk(amplify(sound(120).data), 0)
        self.assertAlmostEqual(soft.level, 2000, delta=20)
        self.assertEqual(amplify(sound(5000).data), sound(5000).data)
        self.assertEqual(amplify(bytes(100)), bytes(100))

    def test_level_is_rms(self):
        chunk = Chunk((1000).to_bytes(2, "little") * 1000, 0)
        self.assertAlmostEqual(chunk.level, 1000)


if __name__ == "__main__":
    unittest.main()
