"""Pytest test infrastructure: ephemeral in-process mock HTTP server and test fixtures."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import threading
import time
from typing import Dict, Generator, Tuple
from urllib.parse import parse_qs, urlparse

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class MockScrapeHandler(BaseHTTPRequestHandler):
    """Mock HTTP request handler simulating static web pages, error codes, and dynamic behaviors."""

    # Server state counters
    flaky_503_count = 0
    flaky_429_count = 0

    def log_message(self, format: str, *args: object) -> None:
        """Suppress standard HTTP server logging to keep test console clean."""
        pass

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        # 1. Custom status endpoints (e.g. /status/404, /status/500, /status/403)
        if path.startswith("/status/"):
            try:
                code = int(path.split("/status/")[1])
            except ValueError:
                code = 400
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            if code == 429:
                self.send_header("Retry-After", "1")
            self.end_headers()
            self.wfile.write(f"HTTP Status {code}\n".encode("utf-8"))
            return

        # 2. Flaky 503 recovery endpoint (fails once with 503, then succeeds with 200)
        if path == "/flaky-503":
            MockScrapeHandler.flaky_503_count += 1
            if MockScrapeHandler.flaky_503_count == 1:
                self.send_response(503)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"Temporary Service Unavailable")
                return
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<html><body><h1>Recovered from 503</h1></body></html>")
                return

        # 3. Flaky 429 recovery endpoint
        if path == "/flaky-429":
            MockScrapeHandler.flaky_429_count += 1
            if MockScrapeHandler.flaky_429_count == 1:
                self.send_response(429)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Retry-After", "1")
                self.end_headers()
                self.wfile.write(b"Rate Limit Exceeded")
                return
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<html><body><h1>Recovered from 429</h1></body></html>")
                return

        # 4. Slow endpoint testing timeouts
        if path == "/slow":
            delay_sec = float(query.get("delay", [2.0])[0])
            time.sleep(delay_sec)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Slow response completed")
            return

        # 5. Echo headers endpoint
        if path == "/echo-headers":
            headers_dict = {k: v for k, v in self.headers.items()}
            payload = json.dumps(headers_dict)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload.encode("utf-8"))
            return

        # 6. Pagination cycles
        if path == "/cycle-1":
            html = '<html><body><h1>Cycle Page 1</h1><a class="next" href="/cycle-2">Next</a></body></html>'
            self._send_html(html)
            return
        if path == "/cycle-2":
            html = '<html><body><h1>Cycle Page 2</h1><a class="next" href="/cycle-1">Next</a></body></html>'
            self._send_html(html)
            return

        # 7. URL template pagination endpoints (/template/page/1, 2, 3...)
        if path.startswith("/template/page/"):
            try:
                page_num = int(path.split("/template/page/")[1])
            except ValueError:
                page_num = 1
            if page_num > 3:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"No more pages")
                return
            html = f'<html><body><div class="item"><h3>Item Page {page_num}</h3></div></body></html>'
            self._send_html(html)
            return

        # 8. Static fixture files from tests/fixtures/
        filename = path.lstrip("/")
        if not filename:
            filename = "ecommerce_catalog.html"

        file_path = FIXTURES_DIR / filename
        if file_path.exists() and file_path.is_file():
            content = file_path.read_bytes()
            content_type = "text/html; charset=utf-8"
            if filename.endswith(".json"):
                content_type = "application/json"
            elif filename.endswith(".yaml") or filename.endswith(".yml"):
                content_type = "text/yaml"

            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        # Default 404
        self.send_response(404)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Not Found")

    def _send_html(self, html: str) -> None:
        content = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


@pytest.fixture(scope="session")
def mock_server() -> Generator[str, None, None]:
    """
    Session-scoped ephemeral mock HTTP server bound to 127.0.0.1:0 in a daemon thread.
    Yields base URL: http://127.0.0.1:<port>
    """
    server = HTTPServer(("127.0.0.1", 0), MockScrapeHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    yield base_url
    server.shutdown()


@pytest.fixture
def fixtures_path() -> Path:
    """Returns Path to fixtures directory."""
    return FIXTURES_DIR
