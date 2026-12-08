"""The live viewer must serve only its own pages and outputs, and only to itself."""
from __future__ import annotations

import http.client
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402


class ViewerServerSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def request(self, method: str, path: str, headers: dict | None = None, body: str | None = None) -> int:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            response.read()
            return response.status
        finally:
            conn.close()

    def test_viewer_page_is_served(self) -> None:
        self.assertEqual(self.request("GET", "/web/"), 200)

    def test_secrets_and_source_are_never_served(self) -> None:
        for path in ("/.env", "/.env.example", "/.git/config", "/src/players.py", "/server.py",
                     "/results/../.env", "/web/../.env", "/web/%2e%2e/.env", "/results/.hidden"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path), 403)

    def test_foreign_host_header_is_refused(self) -> None:
        self.assertEqual(self.request("GET", "/web/", {"Host": "evil.example"}), 403)

    def test_foreign_origin_cannot_start_a_run(self) -> None:
        headers = {"Content-Type": "application/json", "Origin": "http://evil.example"}
        self.assertEqual(self.request("POST", "/api/runs", headers, "{}"), 403)

    def test_run_request_must_be_json(self) -> None:
        self.assertEqual(self.request("POST", "/api/runs", {"Content-Type": "text/plain"}, "{}"), 415)

    def test_own_origin_reaches_validation(self) -> None:
        headers = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"}
        self.assertEqual(self.request("POST", "/api/runs", headers, "{}"), 400)  # passes the gate; rejected as an invalid game


if __name__ == "__main__":
    unittest.main()
