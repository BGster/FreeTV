from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path
from unittest import mock

from freetv.mcp import McpServer
from freetv.session import Stage0Session

from tests.helpers import GatewayTestCase, REQUIRED_AUDIT_FIELDS


ROOT = Path(__file__).resolve().parents[1]


class OfflineAcceptanceTests(GatewayTestCase):
    def test_main_chain_has_required_events_media_tts_and_latency(self) -> None:
        session = Stage0Session(self.gateway, self.state_dir)
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network is forbidden")):
            result = session.run("小飞，打开 B 站搜流浪地球")
        self.addCleanup(session.close)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["response"], "已在 B 站播放流浪地球")
        self.assertLess(result["latency_ms"], 2000)
        self.assertEqual(result["state"], "idle")
        media = next(item for item in result["results"] if item["tool"] == "media.search_play")
        self.assertEqual(media["result"]["status"], "playing")
        self.assertEqual(media["result"]["playback"]["title"], "流浪地球")
        self.assertEqual(self.transport.read_state()["playback"]["title"], "流浪地球")
        self.assertEqual(self.transport.read_state()["notifications"][-1]["text"], "已在 B 站播放流浪地球")
        notify = next(item for item in result["results"] if item["tool"] == "ui.notify")
        self.assertEqual(notify["result"]["sink"], "host-log")
        self.assertFalse(notify["result"]["spoke"])

        events = [record["event"] for record in self.audit_records()]
        for expected in ("input.received", "session.created", "planner.tool_calls", "policy.allow", "tool.result", "feedback.tts"):
            self.assertIn(expected, events)
        self.assertLess(events.index("input.received"), events.index("session.created"))
        self.assertLess(events.index("session.created"), events.index("planner.tool_calls"))
        self.assertEqual(events[-1], "session.idle")

    def test_mcp_lists_exactly_five_and_disconnect_does_not_affect_script(self) -> None:
        server = McpServer(self.gateway)
        initialized = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(initialized["result"]["serverInfo"]["name"], "freetv-stage0")
        listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = listed["result"]["tools"]
        self.assertEqual([tool["name"] for tool in tools], [
            "app_launch", "media_search_play", "device_set_volume", "ui_notify", "screen_observe",
        ])
        self.assertEqual({tool["_meta"]["canonical_name"] for tool in tools}, set(self.gateway.manifest.names))
        for request_id, name, arguments in [
            (3, "app_launch", {"app_id": "mock_bilibili", "route": "search"}),
            (4, "media_search_play", {"query": "流浪地球"}),
            (5, "ui_notify", {"text": "已在 B 站播放流浪地球", "speak": True}),
        ]:
            response = server.handle({"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
            self.assertFalse(response["result"]["isError"], response)
            self.assertEqual(response["result"]["structuredContent"]["meta"]["source"], "orca")
        del server

        scripted = Stage0Session(self.gateway, self.state_dir).run("小飞，打开 B 站搜流浪地球")
        self.assertTrue(scripted["ok"], scripted)

    def test_real_mcp_stdio_process_runs_same_tool_semantics(self) -> None:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "app_launch", "arguments": {"app_id": "mock_bilibili"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "media_search_play", "arguments": {"query": "流浪地球"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "ui_notify", "arguments": {"text": "已在 B 站播放流浪地球", "speak": True}}},
        ]
        completed = subprocess.run(
            [sys.executable, "-m", "freetv", "--state-dir", str(self.state_dir), "mcp"],
            cwd=ROOT, input="".join(json.dumps(item) + "\n" for item in requests),
            text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        responses = [json.loads(line) for line in completed.stdout.splitlines()]
        self.assertEqual(len(responses), 5)
        self.assertEqual(len(responses[1]["result"]["tools"]), 5)
        self.assertEqual(responses[-2]["result"]["structuredContent"]["result"]["playback"]["title"], "流浪地球")
        self.assertFalse(responses[-1]["result"]["structuredContent"]["result"]["spoke"])
        self.assertEqual(responses[-1]["result"]["structuredContent"]["result"]["sink"], "host-log")

    def test_ambiguous_query_then_second_uses_pending_candidate(self) -> None:
        session = Stage0Session(self.gateway, self.state_dir)
        self.addCleanup(session.close)
        first = session.run("小飞，打开 B 站搜科幻", session_id="clarify-session")
        self.assertTrue(first["ok"], first)
        media = next(item for item in first["results"] if item["tool"] == "media.search_play")
        self.assertEqual(media["result"]["status"], "candidates_required")
        self.assertEqual(len(media["result"]["candidates"]), 2)

        second = session.run("第二个", session_id="clarify-session")
        self.assertTrue(second["ok"], second)
        selected = next(item for item in second["results"] if item["tool"] == "media.search_play")
        self.assertEqual(selected["result"]["status"], "playing")
        self.assertEqual(selected["result"]["playback"]["title"], "科幻：正片")
        self.assertEqual(self.transport.read_state()["playback"]["content_id"], "mock:科幻:2")
        self.assertEqual(second["response"], "已在 B 站播放科幻：正片")

    def test_screen_observe_is_text_only_and_truncates(self) -> None:
        launched = self.gateway.call("app.launch", {"app_id": "mock_bilibili"})
        self.assertTrue(launched["ok"])
        played = self.gateway.call("media.search_play", {"query": "流浪地球"})
        self.assertTrue(played["ok"])
        observed = self.gateway.call("screen.observe", {"detail": "ui_text", "max_nodes": 2})
        self.assertTrue(observed["ok"])
        self.assertEqual(observed["result"]["page"]["state"], "playing")
        self.assertEqual(len(observed["result"]["ui_text"]), 2)
        self.assertTrue(observed["result"]["truncated"])
        self.assertNotIn("screenshot", json.dumps(observed).lower())
        self.assertFalse(list(self.state_dir.glob("**/*.png")))

    def test_audit_has_required_fields_and_redacts_secrets_media_and_uri_query(self) -> None:
        secret_values = ["synthetic-token-123", "synthetic-password-456", "synthetic-image-789"]
        result = self.gateway.call("app.launch", {
            "app_id": "mock_bilibili", "token": secret_values[0], "password": secret_values[1],
            "screenshot": secret_values[2], "url": "mock://device/path?token=query-secret#fragment",
        })
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INVALID_ARGUMENT")
        raw = (self.state_dir / "audit.jsonl").read_text(encoding="utf-8")
        for secret in secret_values + ["query-secret"]:
            self.assertNotIn(secret, raw)
        self.assertIn("<redacted>", raw)
        for record in self.audit_records():
            self.assertTrue(REQUIRED_AUDIT_FIELDS.issubset(record), record)
