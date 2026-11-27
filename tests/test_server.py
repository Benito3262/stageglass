"""Loopback server tests. Secrets here are fake."""

from __future__ import annotations

import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from feed import Feed  # noqa: E402
from server import LOOPBACK, OverlayServer, allowed_host, assert_loopback  # noqa: E402
from tests.test_redact import FIXTURES  # noqa: E402


class ServerTests(unittest.TestCase):
    def test_refuses_non_loopback(self) -> None:
        with self.assertRaises(RuntimeError):
            assert_loopback("0.0.0.0")
        assert_loopback(LOOPBACK)

    def test_allowed_host_requires_loopback_and_port(self) -> None:
        self.assertTrue(allowed_host("127.0.0.1:8765", 8765))
        self.assertTrue(allowed_host("localhost:8765", 8765))
        self.assertTrue(allowed_host("LOCALHOST:8765", 8765))
        self.assertFalse(allowed_host("127.0.0.1", 8765))
        self.assertFalse(allowed_host("localhost", 8765))
        self.assertFalse(allowed_host("127.0.0.1:8766", 8765))
        self.assertFalse(allowed_host("evil.example:8765", 8765))
        self.assertFalse(allowed_host("0.0.0.0:8765", 8765))
        self.assertFalse(allowed_host("[::1]:8765", 8765))
        self.assertFalse(allowed_host("", 8765))
        self.assertFalse(allowed_host(None, 8765))

    def test_rejects_non_local_host_header(self) -> None:
        feed = Feed()
        server = OverlayServer(feed)
        server.port = 0
        try:
            server.start()
            port = server.port
            for path in ("/", "/snapshot", "/events"):
                status, _body = _request(port, path, host="evil.example:80")
                self.assertEqual(status, 400, path)
            status, _body = _request(port, "/snapshot", host="127.0.0.1")
            self.assertEqual(status, 400)
            status, _body = _request(port, "/snapshot", host=f"127.0.0.1:{port + 1}")
            self.assertEqual(status, 400)
            status, body = _request(port, "/snapshot", host=f"127.0.0.1:{port}")
            self.assertEqual(status, 200)
            self.assertIn('"mode"', body)
            status, body = _request(port, "/snapshot", host=f"localhost:{port}")
            self.assertEqual(status, 200)
            self.assertIn('"mode"', body)
        finally:
            server.stop()

    def test_live_page_and_sse_exclude_fixtures(self) -> None:
        feed = Feed()
        feed.set_user_mode("on")
        feed.note_user_ask(" | ".join(FIXTURES))
        server = OverlayServer(feed)
        server.port = 0
        try:
            server.start()
            self.assertTrue(server.url.startswith("http://127.0.0.1:"))
            host = server.url.split("//", 1)[1].split(":", 1)[0]
            self.assertEqual(host, "127.0.0.1")
            port = server.port
            html = _get(port, "/")
            snapshot = _get(port, "/snapshot")
            sse = _read_sse(port)
            blob = html + snapshot + sse
            for secret in FIXTURES:
                self.assertNotIn(secret, blob, secret)
            self.assertNotIn("FAKESTAGEGLASS", blob)
            self.assertIn("ON AIR", html)
            self.assertIn("[REDACTED]", html)
            self.assertIn("event: feed", sse)
        finally:
            server.stop()


def _request(port: int, path: str, host: str | None = None) -> tuple[int, str]:
    if host is None:
        host = f"127.0.0.1:{port}"
    sock = socket.create_connection((LOOPBACK, port), timeout=3)
    try:
        sock.sendall(
            f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode()
        )
        chunks = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    finally:
        sock.close()
    raw = b"".join(chunks)
    head, _, body = raw.partition(b"\r\n\r\n")
    status_line = head.split(b"\r\n", 1)[0].decode("ascii", "replace")
    parts = status_line.split(" ", 2)
    status = int(parts[1]) if len(parts) >= 2 else 0
    return status, body.decode("utf-8", "replace")


def _get(port: int, path: str) -> str:
    status, body = _request(port, path)
    if status != 200:
        raise AssertionError(f"HTTP {status}")
    return body


def _read_sse(port: int) -> str:
    sock = socket.create_connection((LOOPBACK, port), timeout=3)
    sock.settimeout(2)
    try:
        sock.sendall(f"GET /events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode())
        chunks = []
        while True:
            try:
                data = sock.recv(65536)
            except TimeoutError:
                break
            if not data:
                break
            chunks.append(data)
            if b"\n\n" in b"".join(chunks).split(b"\r\n\r\n", 1)[-1]:
                break
    finally:
        sock.close()
    return b"".join(chunks).decode("utf-8", "replace")


if __name__ == "__main__":
    unittest.main()
