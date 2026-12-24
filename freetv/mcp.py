"""Standards-compliant MCP stdio transport over the Stage 0 Tool Gateway."""

from __future__ import annotations

import copy
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TextIO

from .gateway import ToolGateway

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
PROTOCOL_VERSION = PROTOCOL_VERSIONS[-1]


class McpServer:
    def __init__(self, gateway: ToolGateway, read_only: bool = False) -> None:
        self.gateway = gateway
        self.read_only = read_only
        self._canonical_names = {name.replace(".", "_"): name for name in gateway.manifest.names}
        self._canonical_names.update({name: name for name in gateway.manifest.names})
        self._lock = threading.Lock()
        self._cancel_events: dict[Any, threading.Event] = {}
        self._cancelled: set[Any] = set()

    def _tool_schema(self, tool: str) -> dict[str, Any]:
        definition = self.gateway.manifest.get(tool)
        return {
            "name": tool.replace(".", "_"),
            "description": definition["description"],
            "_meta": {"canonical_name": tool},
            "inputSchema": copy.deepcopy(definition["input_schema"]),
            "annotations": {
                "title": definition["description"],
                "readOnlyHint": tool == "screen.observe",
                "destructiveHint": False,
                "idempotentHint": tool == "screen.observe",
                "openWorldHint": tool == "screen.observe",
            },
        }

    def handle(self, request: Any) -> dict[str, Any] | None:
        if not isinstance(request, dict):
            return self._error(None, -32600, "Invalid Request")
        request_id = request.get("id")
        if request.get("jsonrpc") != "2.0":
            return self._error(request_id, -32600, "Invalid Request")
        method = request.get("method")
        if not isinstance(method, str):
            return self._error(request_id, -32600, "Invalid Request")

        if method == "notifications/cancelled":
            self._handle_cancel(request.get("params"))
            return None
        if method.startswith("notifications/") or "id" not in request:
            return None

        if method == "initialize":
            params = request.get("params", {})
            if not isinstance(params, dict):
                return self._error(request_id, -32600, "Invalid Request")
            requested = params.get("protocolVersion")
            version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSION
            return self._result(request_id, {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "freetv-stage0", "version": "1.0.0"},
                "instructions": f"Local FreeTV {self.gateway.transport.backend} tools; no cloud service.",
            })

        if method == "ping":
            return self._result(request_id, {})

        if method == "tools/list":
            return self._result(request_id, {"tools": [self._tool_schema(tool) for tool in self.gateway.manifest.names]})

        if method == "tools/call":
            return self._tools_call(request_id, request.get("params"))

        return self._error(request_id, -32601, "Method not found")

    def _handle_cancel(self, params: Any) -> None:
        if not isinstance(params, dict):
            return
        request_id = params.get("requestId")
        if not isinstance(request_id, (str, int)) or isinstance(request_id, bool):
            return
        with self._lock:
            self._cancelled.add(request_id)
            event = self._cancel_events.get(request_id)
            if event:
                event.set()

    def _tools_call(self, request_id: Any, params: Any) -> dict[str, Any]:
        if not isinstance(params, dict):
            return self._error(request_id, -32602, "Invalid params")
        tool = params.get("name")
        arguments = params.get("arguments", {})
        meta = params.get("_meta", {})
        if not isinstance(tool, str) or not tool or not isinstance(arguments, dict) or not isinstance(meta, dict):
            return self._error(request_id, -32602, "Invalid params")

        def optional_text(key: str) -> str | None:
            value = meta.get(key)
            return value if isinstance(value, str) and value else None

        cancel_event = self._register_cancel(request_id)
        try:
            result = self.gateway.call(
                self._canonical_names.get(tool, tool), arguments,
                call_id=optional_text("call_id"),
                session_id=optional_text("session_id"),
                trace_id=optional_text("trace_id"),
                actor=optional_text("actor") or "mcp-client",
                source="orca",
                cancel_event=cancel_event,
                planner_read_only=self.read_only,
            )
        finally:
            self._finish_cancel(request_id)
        error = result.get("error")
        return self._result(request_id, {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
            "structuredContent": result,
            "isError": not result["ok"],
            **({"user_message": error["user_message"]} if error else {}),
        })

    def _register_cancel(self, request_id: Any) -> threading.Event:
        event = threading.Event()
        with self._lock:
            self._cancel_events[request_id] = event
            if request_id in self._cancelled:
                event.set()
        return event

    def _finish_cancel(self, request_id: Any) -> None:
        with self._lock:
            self._cancel_events.pop(request_id, None)
            self._cancelled.discard(request_id)

    @staticmethod
    def _result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

    def _respond(self, request: Any) -> dict[str, Any] | None:
        try:
            return self.handle(request)
        except Exception:
            request_id = request.get("id") if isinstance(request, dict) else None
            return self._error(request_id, -32603, "Internal error")

    @staticmethod
    def _write(stdout: TextIO, response: dict[str, Any]) -> None:
        stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        stdout.flush()

    def serve(self, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
        write_lock = threading.Lock()
        pending = []

        def write_response(response: dict[str, Any]) -> None:
            with write_lock:
                self._write(stdout, response)

        def process(request: Any) -> None:
            response = self._respond(request)
            if response is not None:
                write_response(response)

        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage0-mcp") as executor:
                for line in stdin:
                    if not line.strip():
                        continue
                    try:
                        request = json.loads(line)
                    except json.JSONDecodeError:
                        pending.append(executor.submit(write_response, self._error(None, -32700, "Parse error")))
                        continue
                    if isinstance(request, dict) and isinstance(request.get("method"), str) and request["method"].startswith("notifications/"):
                        with write_lock:
                            self.handle(request)
                        continue
                    pending.append(executor.submit(process, request))
                for future in pending:
                    future.result()
        except BrokenPipeError:
            return
