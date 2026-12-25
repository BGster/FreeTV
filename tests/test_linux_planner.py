from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from freetv.linux_planner import LinuxScriptedPlanner
from freetv.session import Stage0Session

from tests.test_linux import LinuxGatewayTestCase, ROOT


class LinuxPlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.planner = LinuxScriptedPlanner()

    def test_chinese_commands_map_only_to_linux_manifest_tools(self) -> None:
        cases = [
            ("小飞，打开 Kodi 搜流浪地球", ["app.launch", "media.search_play"]),
            ("打开 Kodi", ["app.launch"]),
            ("播放星际穿越", ["app.launch", "media.search_play"]),
            ("换到 CCTV", ["app.launch", "media.search_play"]),
            ("音量调到 35", ["device.set_volume"]),
            ("现在播放状态", ["screen.observe"]),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                plan = self.planner.plan(text, {})
                self.assertEqual([call["tool"] for call in plan["calls"]], expected)
        media = self.planner.plan("小飞，打开 Kodi 搜流浪地球", {})["calls"][-1]
        self.assertEqual(media["arguments"], {"query": "流浪地球", "provider": "local", "autoplay": True})
        volume = self.planner.plan("音量调到 35", {})["calls"][0]
        self.assertEqual(volume["arguments"], {"volume": 35, "stream": "media"})
        switched = self.planner.plan("换到 CCTV", {})["calls"][-1]
        self.assertEqual(switched["arguments"], {"query": "CCTV", "provider": "auto", "autoplay": True, "selection_index": 1})

    def test_second_uses_pending_local_media_and_unknown_command_is_offline_message(self) -> None:
        pending = {"query": "流浪", "candidates": [{"index": 1, "title": "流浪地球"}, {"index": 2, "title": "流浪地球-预告"}]}
        plan = self.planner.plan("第二个", {"pending_media": pending})
        self.assertEqual(plan["calls"][0]["arguments"], {
            "query": "流浪", "provider": "local", "selection_index": 2, "autoplay": True,
        })
        unknown = self.planner.plan("帮我安装一个应用", {})
        self.assertEqual(unknown["calls"], [])
        self.assertIn("本地", unknown["message"])


class LinuxSessionAndEntryTests(LinuxGatewayTestCase):
    def test_session_play_volume_observe_and_candidate_selection(self) -> None:
        session = Stage0Session(self.gateway, self.state_dir, planner=LinuxScriptedPlanner())
        self.addCleanup(session.close)
        played = session.run("小飞，打开 Kodi 搜流浪地球", session_id="linux-session")
        self.assertTrue(played["ok"], played)
        self.assertEqual(played["response"], "已在 Kodi 播放流浪地球")
        self.assertEqual(self.kodi.kodi.notifications[-1]["message"], "已在 Kodi 播放流浪地球")

        volume = session.run("音量调到 35", session_id="linux-session")
        self.assertTrue(volume["ok"], volume)
        self.assertEqual(volume["response"], "音量已调到 35%")
        observed = session.run("现在播放状态", session_id="linux-session")
        self.assertTrue(observed["ok"], observed)
        self.assertEqual(observed["response"], "当前 Kodi 正在播放流浪地球")

        ambiguous = session.run("搜索流浪", session_id="linux-session")
        self.assertTrue(ambiguous["ok"], ambiguous)
        self.assertIn("2 个候选", ambiguous["response"])
        selected = session.run("第二个", session_id="linux-session")
        self.assertTrue(selected["ok"], selected)
        self.assertEqual(selected["response"], "已在 Kodi 播放流浪地球-预告")
        events = [record["event"] for record in self.audit_records()]
        for expected in ("input.received", "session.created", "planner.tool_calls", "policy.allow", "tool.result", "session.idle"):
            self.assertIn(expected, events)

    def test_linux_cli_and_real_mcp_stdio_share_the_same_backend(self) -> None:
        environment = {
            "PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), "LANG": "C.UTF-8",
            "FREETV_KODI_URL": self.kodi.url, "FREETV_MEDIA_DIR": str(self.media_dir),
        }
        base = [sys.executable, "-m", "freetv", "--backend", "linux", "--state-dir", str(self.state_dir)]
        listed = subprocess.run(base + ["list"], cwd=ROOT, env=environment, text=True, capture_output=True, timeout=10, check=False)
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertEqual(json.loads(listed.stdout)["backend"], "linux")

        completed = subprocess.run(base + ["run", "--text", "音量调到 35"], cwd=ROOT, env=environment, text=True, capture_output=True, timeout=10, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["response"], "音量已调到 35%")
        self.assertEqual(self.kodi.kodi.volume, 35)

        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "screen_observe", "arguments": {}}},
        ]
        mcp = subprocess.run(
            base + ["mcp"], cwd=ROOT, env=environment,
            input="".join(json.dumps(item) + "\n" for item in requests),
            text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(mcp.returncode, 0, mcp.stderr)
        responses = [json.loads(line) for line in mcp.stdout.splitlines()]
        self.assertEqual(len(responses[1]["result"]["tools"]), 5)
        self.assertFalse(responses[2]["result"]["isError"], responses[2])
        self.assertEqual(responses[2]["result"]["structuredContent"]["meta"]["backend"], "linux")


if __name__ == "__main__":
    unittest.main()
