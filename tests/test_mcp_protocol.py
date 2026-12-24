from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from freetv.confirmations import ConfirmationStore
from freetv.mcp import McpServer
from tests.helpers import GatewayTestCase

ROOT = Path(__file__).resolve().parents[1]


class McpProtocolTests(GatewayTestCase):
    def call(self, server: McpServer, request_id: int, name: str, arguments: dict, meta: dict | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"name": name, "arguments": arguments}
        if meta is not None:
            params["_meta"] = meta
        response = server.handle({"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": params})
        assert response is not None
        return response

    def test_advertises_input_schemas_and_structured_speakable_errors(self) -> None:
        server = McpServer(self.gateway)
        listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        assert listed is not None
        for tool in listed["result"]["tools"]:
            canonical = tool["_meta"]["canonical_name"]
            self.assertEqual(tool["inputSchema"], self.gateway.manifest.get(canonical)["input_schema"])
            self.assertNotIn("outputSchema", tool)

        invalid = self.call(server, 2, "device_set_volume", {"volume": 101})
        self.assertTrue(invalid["result"]["isError"])
        error = invalid["result"]["structuredContent"]["error"]
        self.assertEqual(error["code"], "INVALID_ARGUMENT")
        self.assertIn("user_message", error)

    def test_read_only_planning_mcp_blocks_all_device_effects(self) -> None:
        server = McpServer(self.gateway, read_only=True)
        response = self.call(server, 1, "app_launch", {"app_id": "mock_bilibili"})
        result = response["result"]["structuredContent"]
        self.assertTrue(response["result"]["isError"])
        self.assertEqual(result["error"]["code"], "POLICY_BLOCKED")
        self.assertFalse((self.state_dir / "device.json").exists())
        block = next(record for record in self.audit_records() if record["event"] == "policy.block")
        self.assertEqual(block["decision"], "deny:planner_read_only")

    def test_mcp_r2_approve_deny_and_30_second_timeout(self) -> None:
        now = [1_800_000_000.0]
        self.gateway.confirmations = ConfirmationStore(self.state_dir / "confirmations.json", clock=lambda: now[0])
        server = McpServer(self.gateway)

        pending = self.call(server, 1, "device_set_volume", {"volume": 95}, {"call_id": "mcp-volume-95"})
        self.assertEqual(pending["result"]["structuredContent"]["error"]["code"], "CONFIRM_REQUIRED")
        confirm_id = pending["result"]["structuredContent"]["error"]["details"]["confirm_id"]
        self.gateway.confirmations.decide(confirm_id, True)
        approved = self.call(server, 2, "device_set_volume", {"volume": 95}, {"call_id": "mcp-volume-95"})
        self.assertFalse(approved["result"]["isError"], approved)

        pending = self.call(server, 3, "device_set_volume", {"volume": 96})
        confirm_id = pending["result"]["structuredContent"]["error"]["details"]["confirm_id"]
        self.gateway.confirmations.decide(confirm_id, False)
        denied = self.call(server, 4, "device_set_volume", {"volume": 96})
        self.assertEqual(denied["result"]["structuredContent"]["error"]["code"], "CONFIRM_DENIED")

        pending = self.call(server, 5, "device_set_volume", {"volume": 97})
        self.assertEqual(pending["result"]["structuredContent"]["error"]["code"], "CONFIRM_REQUIRED")
        now[0] += 31
        expired = self.call(server, 6, "device_set_volume", {"volume": 97})
        self.assertEqual(expired["result"]["structuredContent"]["error"]["code"], "CONFIRM_EXPIRED")
        self.assertEqual(self.transport.read_state()["volume"]["media"], 95)

    def test_cancellation_notification_prevents_queued_call(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 9}},
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {
                "name": "app_launch", "arguments": {"app_id": "mock_bilibili"},
            }},
        ]
        completed = subprocess.run(
            [sys.executable, "-m", "freetv", "--state-dir", str(self.state_dir), "mcp"],
            cwd=ROOT, input="".join(json.dumps(item) + "\n" for item in requests),
            text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        response = json.loads(completed.stdout)
        self.assertEqual(response["id"], 9)
        self.assertEqual(response["result"]["structuredContent"]["error"]["code"], "CANCELLED")
        self.assertFalse((self.state_dir / "device.json").exists())

    def test_parse_error_and_unknown_method_are_json_rpc_errors(self) -> None:
        completed = subprocess.run(
            [sys.executable, "-m", "freetv", "--state-dir", str(self.state_dir), "mcp"],
            cwd=ROOT,
            input='not-json\n{"jsonrpc":"2.0","id":7,"method":"unknown/method"}\n',
            text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        responses = [json.loads(line) for line in completed.stdout.splitlines()]
        self.assertEqual(responses[0]["error"]["code"], -32700)
        self.assertEqual(responses[1]["error"]["code"], -32601)
