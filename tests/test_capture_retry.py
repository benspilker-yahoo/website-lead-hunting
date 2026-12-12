import asyncio
import unittest
from pathlib import Path

from tools.capture_human_high_calibration import SiteCaptureHTTPError, capture


class Response:
    def __init__(self, status, retry_after=""):
        self.status = status
        self.headers = {"retry-after": retry_after} if retry_after else {}


class RateLimitedPage:
    def __init__(self, retry_after="", status=429):
        self.retry_after = retry_after
        self.status = status
        self.navigation_attempts = 0
        self.waits = []

    async def set_viewport_size(self, _viewport):
        pass

    async def goto(self, *_args, **_kwargs):
        self.navigation_attempts += 1
        return Response(self.status, self.retry_after)

    async def wait_for_timeout(self, milliseconds):
        self.waits.append(milliseconds)


class CaptureRetryTests(unittest.TestCase):
    def test_retries_429_with_bounded_exponential_backoff(self):
        page = RateLimitedPage()

        with self.assertRaises(SiteCaptureHTTPError) as raised:
            asyncio.run(capture(page, "https://example.com", Path("unused.png"), 1440, 1000))

        self.assertEqual(raised.exception.status, 429)
        self.assertEqual(raised.exception.attempt, 3)
        self.assertEqual(page.navigation_attempts, 3)
        self.assertEqual(page.waits, [1000, 2000])

    def test_honors_short_retry_after(self):
        page = RateLimitedPage(retry_after="7")

        with self.assertRaises(SiteCaptureHTTPError):
            asyncio.run(capture(page, "https://example.com", Path("unused.png"), 1440, 1000))

        self.assertEqual(page.navigation_attempts, 3)
        self.assertEqual(page.waits, [7000, 7000])

    def test_stops_when_retry_after_exceeds_the_budget(self):
        page = RateLimitedPage(retry_after="120")

        with self.assertRaises(SiteCaptureHTTPError) as raised:
            asyncio.run(capture(page, "https://example.com", Path("unused.png"), 1440, 1000))

        self.assertEqual(raised.exception.retry_after_seconds, 120)
        self.assertEqual(page.navigation_attempts, 1)
        self.assertEqual(page.waits, [])

    def test_stops_on_site_403_without_retrying_a_block_page(self):
        page = RateLimitedPage(status=403)

        with self.assertRaises(SiteCaptureHTTPError) as raised:
            asyncio.run(capture(page, "https://example.com", Path("unused.png"), 1440, 1000))

        self.assertEqual(raised.exception.status, 403)
        self.assertEqual(raised.exception.attempt, 1)
        self.assertEqual(page.navigation_attempts, 1)
        self.assertEqual(page.waits, [])


if __name__ == "__main__":
    unittest.main()
