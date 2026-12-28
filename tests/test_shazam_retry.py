import unittest
from time import monotonic
from unittest.mock import patch

from aiohttp import web

from recognition.shazam import ShazamRecognizer


class ShazamRetryTest(unittest.IsolatedAsyncioTestCase):
    """Tegen een eigen server die storingen nadoet."""

    async def ask(self, statuses):
        remaining = iter(statuses)
        self.requests = 0

        async def handle(_):
            self.requests += 1
            return web.json_response({"ok": True}, status=next(remaining))

        app = web.Application()
        app.router.add_post("/", handle)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]

        client = ShazamRecognizer().shazam.http_client
        with patch("builtins.print") as self.log:
            return await client.request("POST", f"http://127.0.0.1:{port}/")

    async def test_short_outage_is_retried_and_logged(self):
        self.assertEqual(await self.ask([503, 200]), {"ok": True})
        self.log.assert_called_once()

    async def test_gives_up_quickly(self):
        started_at = monotonic()
        await self.ask([429] * 20)
        self.assertEqual(self.requests, 3)
        self.assertLess(monotonic() - started_at, 2)


if __name__ == "__main__":
    unittest.main()
