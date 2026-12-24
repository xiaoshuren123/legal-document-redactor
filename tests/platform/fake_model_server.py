# -*- coding: utf-8 -*-
"""Fake localhost model server that holds configurable RAM and latency."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time


class FakeModelServer:
    def __init__(self, *, memory_mb: int = 32, latency_s: float = 0.05, host: str = "127.0.0.1", port: int = 0) -> None:
        self.memory_mb = memory_mb
        self.latency_s = latency_s
        self._blob = bytearray(memory_mb * 1024 * 1024)
        self._httpd = ThreadingHTTPServer((host, port), self._handler())
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self.calls = 0

    def _handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A003
                return

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                outer.calls += 1
                time.sleep(outer.latency_s)
                body = json.dumps({"ok": True, "memory_mb": outer.memory_mb, "held": len(outer._blob)}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                body = b'{"status":"ok"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler

    def start(self) -> "FakeModelServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._blob = bytearray()
