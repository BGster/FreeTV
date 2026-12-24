"""Minimal loopback Web Remote for the Linux TV runtime."""

from __future__ import annotations

import json
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

from .gateway import ToolGateway
from .linux_planner import LinuxScriptedPlanner
from .session import Stage0Session


class WebRemote:
    def __init__(
        self, gateway: ToolGateway, audit_path: Path,
        planner: Any | None = None, planner_timeout_s: float = 15,
    ) -> None:
        self.session = Stage0Session(
            gateway, audit_path.parent,
            planner=planner or LinuxScriptedPlanner(), planner_timeout_s=planner_timeout_s,
        )
        self.audit_path = audit_path
        self.history: deque[dict[str, Any]] = deque(maxlen=30)
        self.lock = threading.Lock()

    def command(self, text: Any, session_id: Any = "web") -> dict[str, Any]:
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            raise ValueError("text must be a non-empty string of at most 500 characters")
        if not isinstance(session_id, str) or not session_id or len(session_id) > 100:
            raise ValueError("invalid session_id")
        with self.lock:
            result = self.session.run(text.strip(), session_id=session_id, source="web")
            self.history.append(result)
        return result

    def call(
        self, tool: Any, arguments: Any, session_id: Any = "web", *, record: bool = True,
    ) -> dict[str, Any]:
        if not isinstance(tool, str) or not isinstance(arguments, dict) or not isinstance(session_id, str):
            raise ValueError("tool, arguments and session_id have invalid types")
        with self.lock:
            item = self.session.gateway.call(tool, arguments, session_id=session_id, source="web")
            result = {
                "ok": item["ok"],
                "results": [item],
                "result": item.get("result"),
            }
            if "error" in item:
                result["error"] = item["error"]
            if record:
                self.history.append(result)
        return result

    def status(self) -> dict[str, Any]:
        result = self.call("screen.observe", {"detail": "summary"}, session_id="web-status", record=False)
        result["observation"] = result.pop("result")
        result["backend"] = "linux"
        result["planner"] = getattr(self.session.planner, "name", "scripted")
        result["history"] = list(self.history)[-10:]
        return result

    def library(self) -> dict[str, Any]:
        reader = getattr(self.session.gateway.transport, "library", None)
        items = reader() if callable(reader) else {}
        if not isinstance(items, dict):
            items = {}
        return {
            "ok": True,
            "media": items.get("media", []),
            "channels": items.get("channels", []),
        }

    def audit(self, limit: int) -> list[dict[str, Any]]:
        if not self.audit_path.exists():
            return []
        events = []
        for line in self.audit_path.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return events[-limit:]


class RemoteHandler(BaseHTTPRequestHandler):
    server_version = "FreeTV/1.0"

    @property
    def remote(self) -> WebRemote:
        return cast(RemoteServer, self.server).remote

    def _json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400) -> None:
        self._json({"ok": False, "error": {"code": "INVALID_REQUEST", "message": message}}, status)

    def _payload(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16_384:
                raise ValueError("request body is empty or too large")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("JSON body must be an object")
            return payload
        except (ValueError, json.JSONDecodeError) as error:
            raise ValueError(str(error)) from error

    def do_GET(self) -> None:
        path = urlsplit(self.path)
        if path.path == "/":
            body = Path(__file__).with_name("web.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
        elif path.path == "/api/status":
            self._json(self.remote.status())
        elif path.path == "/api/library":
            self._json(self.remote.library())
        elif path.path == "/api/audit":
            try:
                limit = min(100, max(1, int(parse_qs(path.query).get("limit", ["30"])[0])))
            except ValueError:
                self._error("limit must be an integer")
                return
            self._json({"ok": True, "events": self.remote.audit(limit)})
        else:
            self._error("not found", 404)

    def do_POST(self) -> None:
        try:
            payload = self._payload()
            path = urlsplit(self.path).path
            if path == "/api/command":
                result = self.remote.command(payload.get("text"), payload.get("session_id", "web"))
            elif path == "/api/tool":
                result = self.remote.call(
                    payload.get("tool"), payload.get("arguments"), payload.get("session_id", "web")
                )
            else:
                self._error("not found", 404)
                return
            self._json(result)
        except ValueError as error:
            self._error(str(error))

    def log_message(self, format: str, *args: Any) -> None:
        pass


class RemoteServer(ThreadingHTTPServer):
    daemon_threads = True
    remote: WebRemote


def make_server(remote: WebRemote, host: str, port: int) -> RemoteServer:
    server = RemoteServer((host, port), RemoteHandler)
    server.remote = remote
    return server
