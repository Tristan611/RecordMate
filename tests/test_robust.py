"""Fouten die pas na lang draaien of bij een storing opvallen."""

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import requests
import spotipy
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from display.cover_loader import CoverStore
from display.gems import Gem
from display.idle_page import IdlePage
from display.stats_page import StatsPage
from spotify.auth import make_session

SRC = Path(__file__).resolve().parents[1] / "src"


class CrashTest(unittest.TestCase):
    def test_app_stops_with_an_error_code(self):
        """Alleen dan start start_recordmate.sh de app opnieuw."""
        code = (
            "import runpy, sys, recordmate\n"
            "def broken(*_): raise RuntimeError('kapot')\n"
            "recordmate.RecordMate.__init__ = broken\n"
            f"sys.argv = [{str(SRC / 'app.py')!r}]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n"
        )
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run(
                [sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
                env={**os.environ, "PYTHONPATH": str(SRC), "HOME": home,
                     "QT_SCALE_FACTOR": "1"},
            )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("kapot", result.stderr)


class SpotifyLimitTest(unittest.TestCase):
    def test_too_many_requests_fails_at_once(self):
        class Limited(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(429)
                self.send_header("Retry-After", "3")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Limited)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        session = make_session()
        session.trust_env = False
        # Lokaal is er geen https, dus dezelfde instelling ook voor http.
        session.mount("http://", session.get_adapter("https://api.spotify.com"))
        spotify = spotipy.Spotify(auth="test", requests_session=session)
        spotify.prefix = f"http://127.0.0.1:{server.server_port}/"

        started_at = time.monotonic()
        with self.assertRaises(spotipy.SpotifyException) as caught:
            spotify.current_playback()
        self.assertEqual(caught.exception.http_status, 429)
        self.assertLess(time.monotonic() - started_at, 2)


class ScreenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def wait_for(condition) -> bool:
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(20)
        return condition()

    def test_single_photo_returns_after_a_forgotten_record(self):
        with tempfile.TemporaryDirectory() as folder:
            image = QImage(60, 60, QImage.Format.Format_RGB32)
            image.fill(QColor("blue"))
            image.save(str(Path(folder) / "foto.jpg"))
            page = IdlePage(Path(folder), "Hier")
            shown = []
            page.photo_ready.connect(shown.append)
            page.resize(800, 480)
            page.show()
            self.assertTrue(self.wait_for(lambda: len(shown) == 1))
            page.show_gem(Gem("Titel", "Artiest", image))
            page.next_gem()
            self.assertTrue(self.wait_for(lambda: len(shown) == 2))
            page.close()

    def test_failed_cover_is_tried_again(self):
        with tempfile.TemporaryDirectory() as folder:
            page = StatsPage(CoverStore(Path(folder)), None)
            record = SimpleNamespace(id=7, title="Plaat")
            page.requested.add(record.id)
            with patch("display.stats_page.download_cover",
                       side_effect=requests.ConnectionError):
                page.fetch_cover(record)
            self.assertNotIn(record.id, page.requested)


if __name__ == "__main__":
    unittest.main()
