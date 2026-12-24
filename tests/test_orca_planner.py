from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

from freetv.linux_planner import LinuxScriptedPlanner
from freetv.manifest import ToolManifest
from freetv.orca_planner import OrcaPlanner, opencode_mcp_config
from freetv.session import Stage0Session
from freetv.web import WebRemote
from tests.test_linux import LINUX_MANIFEST, LinuxGatewayTestCase

ROOT = Path(__file__).resolve().parents[1]
FAKE_ORCA = ROOT / "tests" / "fake_orca.py"


class OrcaPlannerTests(LinuxGatewayTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.control_path = self.state_dir / "fake-orca-control.json"
        self.old_control = os.environ.get("FAKE_ORCA_CONTROL")
        os.environ["FAKE_ORCA_CONTROL"] = str(self.control_path)

    def tearDown(self) -> None:
        if self.old_control is None:
            os.environ.pop("FAKE_ORCA_CONTROL", None)
        else:
            os.environ["FAKE_ORCA_CONTROL"] = self.old_control
        super().tearDown()

    def control(self, **value) -> None:
        self.control_path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def planner(self, **overrides) -> OrcaPlanner:
        options = {
            "state_dir": self.state_dir,
            "command": [sys.executable, str(FAKE_ORCA)],
            "timeout_s": 1,
            "fallback_to_scripted": True,
            "scripted": LinuxScriptedPlanner(),
            "manifest": ToolManifest(LINUX_MANIFEST),
            "backend": "linux",
        }
        options.update(overrides)
        return OrcaPlanner(**options)

    def session(self, planner: OrcaPlanner, timeout: float = 2) -> Stage0Session:
        session = Stage0Session(self.gateway, self.state_dir, planner=planner, planner_timeout_s=timeout)
        self.addCleanup(session.close)
        return session

    def test_real_runner_plan_executes_and_second_turn_receives_pending_candidates(self) -> None:
        self.control(plan={
            "kind": "media",
            "calls": [
                {"tool": "app.launch", "arguments": {"app_id": "kodi", "route": "search"}},
                {"tool": "media.search_play", "arguments": {"query": "流浪", "provider": "auto", "autoplay": True}},
            ],
        })
        session = self.session(self.planner())
        first = session.run("播放流浪", session_id="orca-clarify")
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["planner"], {"requested": "orca", "used": "orca", "fallback_reason": None})
        self.assertEqual(first["response"], "找到 2 个候选，请说‘第二个’或提供序号。")

        self.control(require_pending="流浪地球-预告", plan={
            "kind": "media",
            "calls": [{"tool": "media.search_play", "arguments": {
                "query": "流浪", "provider": "auto", "selection_index": 2, "autoplay": True,
            }}],
        })
        second = session.run("第二个", session_id="orca-clarify")
        self.assertTrue(second["ok"], second)
        self.assertEqual(second["response"], "已在 Kodi 播放流浪地球-预告")
        media = next(item for item in second["results"] if item["tool"] == "media.search_play")
        self.assertEqual(media["result"]["playback"]["title"], "流浪地球-预告")

    def test_offline_orca_falls_back_to_linux_scripted_and_audits_reason(self) -> None:
        session = self.session(self.planner(command=[str(self.state_dir / "missing-orca")]))
        result = session.run("小飞，打开 Kodi 搜流浪地球")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["response"], "已在 Kodi 播放流浪地球")
        self.assertEqual(result["planner"]["used"], "scripted")
        self.assertEqual(result["planner"]["fallback_reason"], "ORCA_UNAVAILABLE")
        fallback = next(record for record in self.audit_records() if record["event"] == "planner.fallback")
        self.assertEqual(fallback["error_code"], "ORCA_UNAVAILABLE")

    def test_orca_unavailable_without_fallback_is_speakable_and_has_no_tool_effects(self) -> None:
        session = self.session(self.planner(
            command=[str(self.state_dir / "missing-orca")], fallback_to_scripted=False,
        ))
        result = session.run("播放流浪地球")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "ORCA_UNAVAILABLE")
        self.assertIn("Orca", result["response"])
        self.assertIsNone(self.kodi.kodi.playing)

    def test_timeout_terminates_runner_and_uses_scripted_fallback(self) -> None:
        marker = self.state_dir / "runner-finished"
        self.control(sleep=5, marker=str(marker))
        started = time.monotonic()
        session = self.session(self.planner(timeout_s=0.05))
        result = session.run("小飞，打开 Kodi 搜流浪地球")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["planner"]["fallback_reason"], "TIMEOUT")
        self.assertLess(time.monotonic() - started, 2)
        time.sleep(0.1)
        self.assertFalse(marker.exists())

    def test_invalid_output_falls_back_instead_of_executing_untrusted_text(self) -> None:
        self.control(text="我会直接执行 debug.shell")
        result = self.session(self.planner()).run("小飞，打开 Kodi 搜流浪地球")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["planner"]["fallback_reason"], "PLANNER_INVALID_RESPONSE")
        self.assertFalse(any(record["tool"] == "debug.shell" for record in self.audit_records()))

    def test_untrusted_r4_plan_is_blocked_by_gateway_with_speakable_error(self) -> None:
        self.control(plan={"kind": "message", "calls": [{"tool": "debug.shell", "arguments": {"command": "id"}}]})
        result = self.session(self.planner()).run("执行任意 shell")
        self.assertFalse(result["ok"])
        self.assertEqual(result["results"][0]["error"]["code"], "POLICY_BLOCKED")
        self.assertEqual(result["results"][0]["meta"]["risk"], "R4")
        self.assertIn("禁止", result["response"])
        self.assertIn("user_message", result["results"][0]["error"])

    def test_orca_path_preserves_r2_confirmation(self) -> None:
        self.control(plan={"kind": "volume", "message": "已将媒体音量设为 95。", "calls": [
            {"tool": "device.set_volume", "arguments": {"volume": 95}},
        ]})
        session = self.session(self.planner())
        first = session.run("把音量调到95")
        self.assertFalse(first["ok"])
        self.assertEqual(first["results"][0]["error"]["code"], "CONFIRM_REQUIRED")
        self.assertIn("30 秒", first["response"])
        confirm_id = first["results"][0]["error"]["details"]["confirm_id"]
        self.gateway.confirmations.decide(confirm_id, True)
        second = session.run("把音量调到95")
        self.assertTrue(second["ok"], second)
        self.assertEqual(self.kodi.kodi.volume, 95)

    def test_cli_linux_orca_mode_uses_executed_result_instead_of_untrusted_kind(self) -> None:
        self.control(plan={
            "kind": "launch",
            "calls": [
                {"tool": "app.launch", "arguments": {"app_id": "kodi", "route": "search"}},
                {"tool": "media.search_play", "arguments": {"query": "流浪地球", "autoplay": True}},
            ],
        })
        environment = {
            "PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), "LANG": "C.UTF-8",
            "FREETV_KODI_URL": self.kodi.url, "FREETV_MEDIA_DIR": str(self.media_dir),
            "FAKE_ORCA_CONTROL": str(self.control_path),
        }
        completed = subprocess.run(
            [
                sys.executable, "-m", "freetv", "--state-dir", str(self.state_dir),
                "--backend", "linux",
                "run", "--planner", "orca", "--orca-command", f"{sys.executable} {FAKE_ORCA}",
                "--planner-timeout", "2", "--no-planner-fallback", "--text", "播放流浪地球",
            ],
            cwd=ROOT, env=environment, text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["planner"]["used"], "orca")
        self.assertEqual(result["response"], "已在 Kodi 播放流浪地球")
        self.assertEqual(self.kodi.kodi.notifications[-1]["message"], "已在 Kodi 播放流浪地球")
        self.assertTrue((self.kodi.kodi.playing or "").endswith("流浪地球.mp4"))

    def test_mcp_config_is_local_backend_aware_and_read_only_for_planning(self) -> None:
        config = opencode_mcp_config(self.state_dir, read_only=True, backend="linux")
        server = config["mcp"]["freetv"]
        self.assertEqual(server["type"], "local")
        self.assertEqual(server["command"][-2:], ["mcp", "--read-only"])
        self.assertIn("--backend", server["command"])
        self.assertEqual(server["environment"]["PYTHONPATH"], str(ROOT))
        self.assertEqual(config["permission"]["bash"], "deny")
        self.assertEqual(config["permission"]["edit"], "deny")

        completed = subprocess.run(
            [
                sys.executable, "-m", "freetv", "--state-dir", str(self.state_dir),
                "--backend", "linux", "mcp-config", "--read-only",
            ],
            cwd=ROOT, text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["mcp"]["freetv"]["command"], server["command"])

    def test_web_remote_accepts_configured_orca_planner(self) -> None:
        self.control(plan={
            "kind": "media",
            "calls": [{"tool": "media.search_play", "arguments": {"query": "流浪地球", "provider": "auto", "autoplay": True}}],
        })
        remote = WebRemote(
            self.gateway, self.state_dir / "audit.jsonl",
            planner=self.planner(), planner_timeout_s=2,
        )
        self.assertEqual(remote.status()["planner"], "orca")
        result = remote.command("播放流浪地球", session_id="web-orca")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["response"], "已在 Kodi 播放流浪地球")
        self.assertEqual(result["planner"]["used"], "orca")


if __name__ == "__main__":
    unittest.main()
