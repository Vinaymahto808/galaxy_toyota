import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from llm import knowledge  # noqa: E402


class KbBreakerTests(unittest.TestCase):
    """A stuck kb must not cost every model turn the full lookup timeout (2026-11-30 latency pass)."""

    def setUp(self):
        self.saved = (knowledge.KB_URL, dict(knowledge._STATUS))
        knowledge.KB_URL = "http://127.0.0.1:9"     # nothing listens: refused at once
        knowledge._STATUS["fails"] = 0

    def tearDown(self):
        knowledge.KB_URL = self.saved[0]
        knowledge._STATUS.clear()
        knowledge._STATUS.update(self.saved[1])

    def test_failures_shorten_the_timeout_and_a_success_restores_it(self):
        self.assertEqual(knowledge.current_timeout(), knowledge.KB_TIMEOUT_S)
        for _ in range(knowledge.KB_TRIP_AFTER):
            self.assertEqual(knowledge.retrieve("site", "pickup free hai"), [])
        knowledge._STATUS["probe_at"] = time.monotonic()   # the periodic full-timeout probe just ran
        self.assertLessEqual(knowledge.current_timeout(), knowledge.KB_DEGRADED_TIMEOUT_S)
        knowledge._STATUS["probe_at"] = 0.0               # probe due: one lookup gets the full timeout again
        self.assertEqual(knowledge.current_timeout(), knowledge.KB_TIMEOUT_S)
        knowledge._STATUS["fails"] = 0               # what a successful lookup does
        self.assertEqual(knowledge.current_timeout(), knowledge.KB_TIMEOUT_S)


if __name__ == "__main__":
    unittest.main()


class GzipStaticTests(unittest.TestCase):
    def test_compressed_once_per_version(self):
        import gzip
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
        import app  # noqa: PLC0415
        body = b"<html>" + b"x" * 5000
        a = app.gzip_static("k-test", '"1"', body)
        self.assertEqual(gzip.decompress(a), body)
        self.assertIs(app.gzip_static("k-test", '"1"', body), a)            # same version: the cached bytes
        self.assertEqual(gzip.decompress(app.gzip_static("k-test", '"2"', b"y" * 3000)), b"y" * 3000)   # new version
