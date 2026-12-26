"""Deterministic local fake Jellyfin HTTP server used by tests and VM acceptance."""

from __future__ import annotations

import argparse
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

DEFAULT_ITEMS: list[dict[str, Any]] = [
    {"Name": "星际穿越", "ProductionYear": 2014, "Type": "Movie", "MediaType": "Video", "Id": "jf-movie-1"},
    {"Name": "星际穿越：幕后", "ProductionYear": 2015, "Type": "Movie", "MediaType": "Video", "Id": "jf-movie-2"},
    {"Name": "小飞测试专辑", "ProductionYear": 2024, "Type": "Audio", "MediaType": "Audio", "Id": "jf-audio-1"},
]
_STREAM = re.compile(r"^/(Videos|Audio)/([^/]+)/stream$")
_ITEM = re.compile(r"^/(?:Users/([^/]+)/)?Items/([^/]+)$")


class FakeJellyfinState:
    def __init__(
        self,
        api_key: str,
        *,
        media_path: Path | None = None,
        items: list[dict[str, Any]] | None = None,
        user_id: str | None = "demo-user",
    ) -> None:
        self.api_key = api_key
        self.media_path = Path(media_path) if media_path else None
        self.items = [dict(item) for item in (items or DEFAULT_ITEMS)]
        self.user_id = user_id or "demo-user"
        self.requests: list[dict[str, Any]] = []
        self.fail_status: int | None = None
        self.lock = threading.Lock()

    def search(self, path: str, query: dict[str, list[str]], token: str | None) -> tuple[int, dict[str, Any]]:
        with self.lock:
            self.requests.append({
                "path": path, "query": {key: list(value) for key, value in query.items()},
                "authorized": token == self.api_key,
            })
            if self.fail_status:
                return self.fail_status, {"error": "synthetic jellyfin failure"}
            if token != self.api_key:
                return 401, {"error": "unauthorized"}
        terms = [part for part in " ".join(query.get("SearchTerm", [])).split() if part]
        limit = 20
        start_index = 0
        try:
            limit = max(1, min(int(query.get("Limit", ["20"])[0]), 100))
        except ValueError:
            limit = 20
        try:
            start_index = max(0, int(query.get("StartIndex", ["0"])[0]))
        except ValueError:
            start_index = 0
        include_types = {
            part.strip().casefold()
            for value in query.get("IncludeItemTypes", [])
            for part in value.split(",") if part.strip()
        }
        matched: list[dict[str, Any]] = []
        for item in self.items:
            haystack = f"{item.get('Name', '')} {item.get('OriginalTitle', '')}".casefold()
            if terms and not all(term.casefold() in haystack for term in terms):
                continue
            if include_types:
                item_types = {
                    str(item.get('Type') or '').casefold(),
                    str(item.get('MediaType') or '').casefold(),
                }
                if not (item_types & include_types):
                    continue
            matched.append(item)
        page = matched[start_index:start_index + limit]
        return 200, {"Items": page, "TotalRecordCount": len(matched), "StartIndex": start_index}

    def get_item(self, path: str, item_id: str, query: dict[str, list[str]], token: str | None) -> tuple[int, dict[str, Any]]:
        with self.lock:
            self.requests.append({
                "path": path, "query": {key: list(value) for key, value in query.items()},
                "authorized": token == self.api_key,
            })
            if self.fail_status:
                return self.fail_status, {"error": "synthetic jellyfin failure"}
            if token != self.api_key:
                return 401, {"error": "unauthorized"}
        item = next((row for row in self.items if row.get("Id") == item_id), None)
        if item is None:
            return 404, {"error": "unknown item"}
        return 200, dict(item)


class _Handler(BaseHTTPRequestHandler):
    server_version = "FakeJellyfin/1.0"

    @property
    def state(self) -> FakeJellyfinState:
        return self.server.state  # type: ignore[attr-defined]

    def _send(self, status: int, body: bytes, content_type: str = "application/json", extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def _handle(self) -> None:
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        for prefix in ("/Users/",):
            if parsed.path.startswith(prefix) and parsed.path.endswith("/Items"):
                parts = parsed.path.split("/")
                if len(parts) == 4 and parts[2] == self.state.user_id:
                    status, payload = self.state.search(parsed.path, query, self.headers.get("X-Emby-Token"))
                    self._json(status, payload)
                    return
        if parsed.path == "/Items":
            status, payload = self.state.search(parsed.path, query, self.headers.get("X-Emby-Token"))
            self._json(status, payload)
            return
        detail = _ITEM.match(parsed.path)
        if detail:
            user_id, item_id = detail.group(1), detail.group(2)
            if user_id is not None and user_id != self.state.user_id:
                self._json(404, {"error": "unknown user"})
                return
            status, payload = self.state.get_item(parsed.path, item_id, query, self.headers.get("X-Emby-Token"))
            self._json(status, payload)
            return
        stream = _STREAM.match(parsed.path)
        if stream:
            self._stream(stream.group(2), query)
            return
        self._json(404, {"error": "not found"})

    def _stream(self, item_id: str, query: dict[str, list[str]]) -> None:
        if query.get("api_key", [None])[0] != self.state.api_key:
            self._json(401, {"error": "unauthorized"})
            return
        item = next((row for row in self.state.items if row.get("Id") == item_id), None)
        if item is None:
            self._json(404, {"error": "unknown item"})
            return
        if self.state.media_path is None or not self.state.media_path.is_file():
            self._json(404, {"error": "no media file configured"})
            return
        payload = self.state.media_path.read_bytes()
        total = len(payload)
        content_type = "audio/mpeg" if item.get("MediaType") == "Audio" else "video/mp4"
        start, end = 0, total - 1
        status = 200
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            first, _, last = range_header[6:].partition("-")
            try:
                start = int(first) if first else 0
                end = int(last) if last else total - 1
            except ValueError:
                start, end = 0, total - 1
            start = max(0, min(start, total - 1))
            end = max(start, min(end, total - 1))
            status = 206
        chunk = payload[start:end + 1]
        extra = {"Accept-Ranges": "bytes"}
        if status == 206:
            extra["Content-Range"] = f"bytes {start}-{end}/{total}"
        self._send(status, chunk, content_type, extra)

    def do_GET(self) -> None:
        self._handle()

    def do_HEAD(self) -> None:
        self._handle()

    def log_message(self, format: str, *args: Any) -> None:
        pass


class FakeJellyfinServer:
    def __init__(
        self,
        api_key: str = "test-jellyfin-key",
        *,
        media_path: Path | None = None,
        items: list[dict[str, Any]] | None = None,
    ) -> None:
        self.state = FakeJellyfinState(api_key, media_path=media_path, items=items)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.state = self.state  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        address = self.server.server_address
        return f"http://{address[0]}:{address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def _read_env_file(path: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key.strip()] = value
    return values


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="run a local fake Jellyfin HTTP server")
    parser.add_argument("--port", type=int, default=8096)
    parser.add_argument("--api-key", default="")
    parser.add_argument("--env-file", default="", help="read FREETV_JELLYFIN_API_KEY from this env file")
    parser.add_argument("--media", type=Path, default=None, help="media file served for stream URLs")
    parser.add_argument("--user-id", default="demo-user")
    args = parser.parse_args(argv)
    api_key = args.api_key
    if args.env_file:
        api_key = _read_env_file(args.env_file).get("FREETV_JELLYFIN_API_KEY", api_key)
    if not api_key:
        parser.error("an API key is required via --api-key or --env-file")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), _Handler)
    server.state = FakeJellyfinState(api_key, media_path=args.media, user_id=args.user_id)  # type: ignore[attr-defined]
    print(f"fake jellyfin listening on http://127.0.0.1:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
