from __future__ import annotations

import json
import mimetypes
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from typing import Any
from urllib.parse import parse_qs, urlparse

from .snapshot_review import ReviewError, ReviewRepo


class ReviewHTTPServer(ThreadingHTTPServer):
    def __init__(self, server_address: tuple[str, int], repo: ReviewRepo):
        super().__init__(server_address, ReviewRequestHandler)
        self.repo = repo


class ReviewRequestHandler(BaseHTTPRequestHandler):
    server: ReviewHTTPServer

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path in {"/", "/index.html"}:
                self._send_static("index.html")
                return
            if parsed.path == "/api/status":
                self._send_json(self.server.repo.status_payload())
                return
            if parsed.path == "/api/file":
                query = parse_qs(parsed.query)
                path = query.get("path", [""])[0]
                self._send_json(self.server.repo.get_file_review(path))
                return
        except (ReviewError, TypeError, ValueError) as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, str(exc))
            return

        self._send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/accept":
                payload = self._read_json()
                self.server.repo.accept_file(str(payload.get("path", "")))
                self._send_json(self.server.repo.status_payload())
                return
            if parsed.path == "/api/accept-block":
                payload = self._read_json()
                self.server.repo.accept_block(str(payload.get("path", "")), int(payload.get("blockId", -1)))
                self._send_json(self.server.repo.status_payload())
                return
            if parsed.path == "/api/discard":
                payload = self._read_json()
                self.server.repo.discard_file(str(payload.get("path", "")))
                self._send_json(self.server.repo.status_payload())
                return
            if parsed.path == "/api/discard-block":
                payload = self._read_json()
                self.server.repo.discard_block(str(payload.get("path", "")), int(payload.get("blockId", -1)))
                self._send_json(self.server.repo.status_payload())
                return
            if parsed.path == "/api/accept-all":
                self.server.repo.accept_all()
                self._send_json(self.server.repo.status_payload())
                return
            if parsed.path == "/api/discard-all":
                self.server.repo.discard_all()
                self._send_json(self.server.repo.status_payload())
                return
            if parsed.path == "/api/shutdown":
                self._send_json({"ok": True})
                self._shutdown_server()
                return
        except (ReviewError, TypeError, ValueError) as exc:
            self._send_error(HTTPStatus.BAD_REQUEST, str(exc))
            return

        self._send_error(HTTPStatus.NOT_FOUND, "Not found")

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _send_static(self, name: str) -> None:
        resource = files("better_code_review").joinpath("static", name)
        try:
            data = resource.read_bytes()
        except FileNotFoundError:
            self._send_error(HTTPStatus.NOT_FOUND, "Not found")
            return

        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_error(self, status: HTTPStatus, message: str) -> None:
        payload = {"error": message}
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _shutdown_server(self) -> None:
        thread = threading.Thread(target=self.server.shutdown, daemon=True)
        thread.start()


def serve(repo: ReviewRepo, host: str, port: int) -> None:
    server = ReviewHTTPServer((host, port), repo)
    try:
        server.serve_forever()
    finally:
        server.server_close()
