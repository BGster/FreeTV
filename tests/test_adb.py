from __future__ import annotations

import json
import subprocess
import unittest
from unittest import mock

from freetv.adb import ACTIVITY, PACKAGE, RECEIVER, RESULT_FILE, AdbIntentTransport
from freetv.manifest import ToolManifest
from freetv.transport import TransportError


class FakeAdbRunner:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        if "keyevent" in command:
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if "run-as" in command:
            request_id = self.last_request_id
            if self.last_action == "ui.notify":
                output = {"delivered": True, "kind": "card", "spoke": True, "sink": "android-tts", "message_id": "synthetic-message"}
            else:
                output = {"launched": True, "app_id": "mock_bilibili", "display_name": "B站 mock", "package": PACKAGE, "foreground": True}
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"request_id": request_id, "output": output}), stderr="")
        self.last_request_id = command[command.index("stage0_request_id") + 1]
        self.last_action = command[command.index("stage0_action") + 1]
        return subprocess.CompletedProcess(command, 0, stdout="Status: ok", stderr="")


class AdbContractTests(unittest.TestCase):
    def test_launch_uses_only_fixed_component_and_no_root(self) -> None:
        runner = FakeAdbRunner()
        transport = AdbIntentTransport(serial="synthetic-serial", runner=runner, poll_attempts=1, poll_interval=0)
        result = transport.launch("mock_bilibili", "home")
        self.assertTrue(result["foreground"])
        flattened = [item for command in runner.commands for item in command]
        self.assertIn(ACTIVITY, flattened)
        self.assertNotIn("root", flattened)
        self.assertNotIn("su", flattened)
        self.assertNotIn("shell", flattened[flattened.index("run-as"):])
        self.assertEqual(runner.commands[0][:3], ["adb", "-s", "synthetic-serial"])
        self.assertIn(RESULT_FILE, runner.commands[-1])

    def test_notify_targets_fixed_receiver_and_wake_is_one_shot(self) -> None:
        runner = FakeAdbRunner()
        transport = AdbIntentTransport(runner=runner, poll_attempts=1, poll_interval=0)
        transport.wake("dpad_center")
        self.assertEqual(runner.commands[-1][-4:], ["shell", "input", "keyevent", "23"])
        with self.assertRaises(TransportError):
            transport.wake("arbitrary-key")
        notified = transport.notify("合成通知", True, "card", 4000, "synthetic-message")
        self.assertTrue(notified["delivered"])
        self.assertIn(RECEIVER, runner.commands[-2])
        transport.notify("合成 通知", True, "card", 4000, "synthetic-message")
        self.assertIn("'合成 通知'", runner.commands[-2])

    def test_observe_summary_is_text_only(self) -> None:
        transport = AdbIntentTransport(runner=FakeAdbRunner(), poll_attempts=1, poll_interval=0)
        state = {
            "ok": True, "package": PACKAGE, "page": "playing", "truncated": False,
            "nodes": [{"id": "stage0.playback", "text": "流浪地球", "action": "none"}],
        }
        with mock.patch.object(transport, "_read_file", return_value=state):
            observed = transport.observe("summary", 40)
        self.assertEqual(observed["ui_text"], ["正在播放 流浪地球"])
        self.assertNotIn("screenshot", observed)

    def test_missing_adb_is_structured_unsupported_backend(self) -> None:
        def missing(*args, **kwargs):
            raise FileNotFoundError("adb")

        transport = AdbIntentTransport(runner=missing, poll_attempts=1, poll_interval=0)
        with self.assertRaises(TransportError) as caught:
            transport.launch("mock_bilibili", "home")
        self.assertEqual(caught.exception.code, "UNSUPPORTED_BACKEND")


class StaticManifestTests(unittest.TestCase):
    def test_only_five_fail_closed_schemas_are_registered(self) -> None:
        manifest = ToolManifest()
        self.assertEqual(manifest.names, (
            "app.launch", "media.search_play", "device.set_volume", "ui.notify", "screen.observe",
        ))
        self.assertEqual(len(manifest.as_dict()["tools"]), 5)
        for name in manifest.names:
            definition = manifest.get(name)
            self.assertFalse(definition["input_schema"]["additionalProperties"])
            self.assertEqual(definition["version"], "1.0.0")
            self.assertIn(definition["risk"], {"R0", "R1", "R2"})
            self.assertEqual(definition["cost"], {"cpu_ms": 10, "io": "local"})
        self.assertEqual(manifest.get("screen.observe")["risk"], "R0")
        self.assertEqual(manifest.get("device.set_volume")["risk"], "R1")
