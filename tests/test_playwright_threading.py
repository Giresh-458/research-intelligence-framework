"""Playwright thread safety, without depending on a public website.

The previous version rendered https://example.com from three threads. That host now
sits behind a Cloudflare challenge and answers the headless browser with HTTP 403
("Just a moment..."), and ``_render_with_browser`` correctly returns None for a
non-2xx response -- so the test failed for an environment reason, not a threading
bug. (Verified: the same page returns 200 to a plain HTTP request but 403 to the
browser, and neither this test nor core/web_collection.py had changed.)

Serving the page from a local HTTP server keeps the test about thread safety.
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.web_collection import _render_with_browser


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - stdlib naming
        body = (
            b"<!doctype html><html><head><title>RIF threading check</title></head>"
            b"<body><h1>RIF threading check</h1><p>local page</p></body></html>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep the test output clean
        return


@pytest.fixture()
def local_site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_playwright_multiple_worker_threads(local_site):
    results: list[object] = []
    errors: list[BaseException] = []

    def worker():
        try:
            results.append(_render_with_browser(local_site, allow_loopback=True))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors, f"Errors occurred: {errors}"
    assert len(results) == 3
    assert all(result is not None for result in results), (
        "a concurrent browser render returned None; this is a real threading failure"
    )
