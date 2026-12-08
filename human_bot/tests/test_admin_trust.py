"""2026-11-30 pre-launch audit: behind a proxy, "loopback" must never grant admin. Any visitor could send
X-Forwarded-For: 127.0.0.1 (client_ip() reads its first entry) and read GET /conversations, every customer's name,
phone and transcript; a same-host tunnel (cloudflared) made every request loopback by socket address."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))


def _handler(app, addr, headers):
    h = app.Handler.__new__(app.Handler)   # no socket: only the trust helpers are exercised
    h.client_address = (addr, 50000)
    h.headers = headers
    return h


class AdminTrust(unittest.TestCase):
    def setUp(self):
        import app  # noqa: PLC0415
        self.app = app

    def test_spoofed_forwarded_for_is_not_admin_behind_proxy(self):
        app = self.app
        with patch.object(app, "BEHIND_PROXY", True), patch.object(app, "ADMIN_KEY", "s3cret"):
            h = _handler(app, "10.0.0.5", {"X-Forwarded-For": "127.0.0.1"})
            self.assertEqual(h.client_ip(), "127.0.0.1")   # the rate-limit key may be spoofed; trust must not
            self.assertFalse(h._is_local())
            self.assertFalse(h._admin_ok())

    def test_same_host_tunnel_is_not_admin(self):
        app = self.app
        with patch.object(app, "BEHIND_PROXY", True), patch.object(app, "ADMIN_KEY", ""):
            h = _handler(app, "127.0.0.1", {})
            self.assertFalse(h._is_local())
            self.assertFalse(h._admin_ok())   # no key configured: nobody is admin off the box

    def test_admin_key_works_behind_proxy(self):
        app = self.app
        with patch.object(app, "BEHIND_PROXY", True), patch.object(app, "ADMIN_KEY", "s3cret"):
            self.assertTrue(_handler(app, "10.0.0.5", {"X-Admin-Key": "s3cret"})._admin_ok())
            self.assertFalse(_handler(app, "10.0.0.5", {"X-Admin-Key": "wrong"})._admin_ok())
            self.assertFalse(_handler(app, "10.0.0.5", {})._admin_ok())

    def test_loopback_without_proxy_stays_admin(self):
        app = self.app
        with patch.object(app, "BEHIND_PROXY", False), patch.object(app, "ADMIN_KEY", ""):
            self.assertTrue(_handler(app, "127.0.0.1", {})._admin_ok())
            self.assertFalse(_handler(app, "192.168.1.9", {"X-Forwarded-For": "127.0.0.1"})._admin_ok())


if __name__ == "__main__":
    unittest.main()
