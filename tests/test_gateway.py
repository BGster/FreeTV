from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from freetv.session import Stage0Session

from tests.helpers import GatewayTestCase


ROOT = Path(__file__).resolve().parents[1]


class GatewayBehaviorTests(GatewayTestCase):
    def test_schema_defaults_and_invalid_arguments(self) -> None:
        launched = self.gateway.call("app.launch", {"app_id": "mock_bilibili"})
        self.assertTrue(launched["ok"])
        self.assertEqual(self.transport.read_state()["route"], "home")
        for tool, arguments in [
            ("app.launch", {"app_id": "real_bilibili"}),
            ("device.set_volume", {"volume": True}),
            ("device.set_volume", {"volume": 101}),
            ("media.search_play", {"query": ""}),
            ("ui.notify", {"text": "x", "unknown": 1}),
            ("screen.observe", {"max_nodes": 0}),
        ]:
            with self.subTest(tool=tool, arguments=arguments):
                result = self.gateway.call(tool, arguments)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["code"], "INVALID_ARGUMENT")

    def test_notify_same_call_id_has_one_notification_and_one_tts_event(self) -> None:
        first = self.gateway.call("ui.notify", {"text": "合成通知", "speak": True}, call_id="notify-once")
        second = self.gateway.call("ui.notify", {"text": "合成通知", "speak": True}, call_id="notify-once")
        self.assertTrue(first["ok"])
        self.assertTrue(second["meta"]["deduplicated"])
        self.assertEqual(len(self.transport.read_state()["notifications"]), 1)
        tts = [record for record in self.audit_records() if record["event"] == "feedback.tts"]
        self.assertEqual(len(tts), 1)

    def test_tool_timeout_stops_subsequent_calls_and_does_not_replay_write(self) -> None:
        self.gateway.manifest.get("app.launch")["timeout_ms"] = 20
        self.transport.delays["app.launch"] = 0.08
        session = Stage0Session(self.gateway, self.state_dir)
        result = session.run("小飞，打开 B 站搜流浪地球")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "idle")
        self.assertEqual(result["results"][0]["error"]["code"], "TIMEOUT")
        self.assertEqual(len(result["results"]), 1)
        records = self.audit_records()
        self.assertNotIn("media.search_play", [record["tool"] for record in records])
        self.assertNotIn("ui.notify", [record["tool"] for record in records])
        self.assertIn("session.stopped", [record["event"] for record in records])
        self.gateway.executor.shutdown(wait=True)
        allows = [record for record in records if record["event"] == "policy.allow" and record["tool"] == "app.launch"]
        self.assertEqual(len(allows), 1)

    def test_planner_timeout_returns_idle_without_tool_calls(self) -> None:
        class SlowPlanner:
            def plan(self, text, session):
                time.sleep(0.08)
                return {"calls": []}

        session = Stage0Session(self.gateway, self.state_dir, planner=SlowPlanner(), planner_timeout_s=0.01)
        result = session.run("任意输入")
        session._planner_executor.shutdown(wait=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "TIMEOUT")
        self.assertEqual(result["state"], "idle")
        self.assertEqual(result["results"], [])
        events = [record["event"] for record in self.audit_records()]
        self.assertIn("planner.timeout", events)
        self.assertEqual(events[-1], "session.idle")
        self.assertNotIn("policy.allow", events)

    def test_active_cancel_after_first_tool_stops_remaining_plan(self) -> None:
        session = Stage0Session(self.gateway, self.state_dir)
        self.transport.on_action = lambda action: session.cancel() if action == "app.launch" else None
        result = session.run("小飞，打开 B 站搜流浪地球")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "idle")
        self.assertEqual([item["tool"] for item in result["results"]], ["app.launch"])
        events = [record["event"] for record in self.audit_records()]
        self.assertIn("session.cancelled", events)
        self.assertEqual(events[-1], "session.idle")
        self.assertNotIn("media.search_play", [record["tool"] for record in self.audit_records()])

    def test_one_key_cli_demo_replays_with_minimal_environment(self) -> None:
        for run_index in range(2):
            state_dir = self.state_dir / f"replay-{run_index}"
            environment = {"PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), "LANG": "C.UTF-8"}
            completed = subprocess.run(
                [sys.executable, "-m", "freetv", "--state-dir", str(state_dir), "demo", "--wake-key", "enter"],
                cwd=ROOT, env=environment, text=True, capture_output=True, timeout=10, check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            result = json.loads(completed.stdout)
            self.assertTrue(result["ok"])
            self.assertEqual(result["response"], "已在 B 站播放流浪地球")
            self.assertEqual(result["results"][-1]["tool"], "screen.observe")
            self.assertIn("TTS/host-log: 已在 B 站播放流浪地球", completed.stderr)
            self.assertTrue((state_dir / "audit.jsonl").is_file())
            self.assertEqual(json.loads((state_dir / "device.json").read_text(encoding="utf-8"))["wake_events"], ["enter"])
