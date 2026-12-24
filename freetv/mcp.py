"""Minimal MCP stdio endpoint exposing exactly the same five gateway tools."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from .gateway import ToolGateway
from .util import dump_json, new_id


class McpServer:
    def __init__(self, gateway: ToolGateway) -> None:
        self.gateway = gateway
        self.session_id = new_id("mcp_session")
        self.export_to_canonical = {name.replace(".", "_"): name for name in gateway.manifest.names}

    def _tools(self) -> list[dict[str, Any]]:
        tools = []
        for canonical in self.gateway.manifest.names:
            definition = self.gateway.manifest.get(canonical)
            tools.append({
                "name": canonical.replace(".", "_"),
                "title": canonical,
                "description": definition["description"],
                "inputSchema": definition["input_schema"],
                "outputSchema": definition["output_schema"],
                "annotations": {"readOnlyHint": canonical == "screen.observe", "destructiveHint": False},
                "_meta": {"canonical_name": canonical, "version": definition["version"], "risk": definition["risk"]},
            })
        return tools

    def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        method = request.get("method")
        request_id = request.get("id")
        if method and method.startswith("notifications/"):
            return None
        if request.get("jsonrpc") != "2.0" or request_id is None:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32600, "message": "invalid JSON-RPC request"}}
        try:
            if method == "initialize":
                params = request.get("params") or {}
                result = {
                    "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "freetv-stage0", "version": "1.0.0"},
                    "instructions": f"Local FreeTV {self.gateway.transport.backend} tools; no cloud service.",
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self._tools()}
            elif method == "tools/call":
                params = request.get("params") or {}
                exported = params.get("name")
                canonical = self.export_to_canonical.get(exported)
                if canonical is None:
                    raise ValueError("unknown Stage 0 tool export")
                arguments = params.get("arguments") or {}
                meta = params.get("_meta") or {}
                call = self.gateway.call(
                    canonical, arguments,
                    call_id=meta.get("call_id"), session_id=meta.get("session_id", self.session_id),
                    trace_id=meta.get("trace_id"), actor=meta.get("actor", "orca-mcp"), source="orca",
                )
                result = {
                    "content": [{"type": "text", "text": dump_json(call)}],
                    "structuredContent": call,
                    "isError": not call["ok"],
                }
            else:
                return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "method not found"}}
            return {"jsonrpc": "2.0", "id": request_id, "result": result}
        except (ValueError, TypeError) as error:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32602, "message": str(error)}}

    def serve(self, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
        """MCP stdio uses one complete JSON-RPC object per line."""
        for line in stdin:
            if not line.strip():
                continue
            try:
                request = json.loads(line)
                if not isinstance(request, dict):
                    raise ValueError("request must be an object")
                response = self.handle(request)
            except (json.JSONDecodeError, ValueError) as error:
                response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(error)}}
            if response is not None:
                stdout.write(dump_json(response) + "\n")
                stdout.flush()
