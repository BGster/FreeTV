from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from freetv.linux import LinuxDeviceTransport
from freetv.manifest import ToolManifest
from freetv.session import Stage0Session
from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.web import WebRemote, make_server

from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]


class WebRemoteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        (root / "流浪地球.mp4").write_bytes(b"synthetic")
        self.kodi = FakeKodiServer()
        state = root / "state"
        gateway = ToolGateway(
            LinuxDeviceTransport(self.kodi.url, root), state,
            audit=AuditLog(state / "audit.jsonl"),
            manifest=ToolManifest(ROOT / "freetv/manifest.linux.json"),
        )
        self.remote = WebRemote(gateway, state / "audit.jsonl")
        self.server = make_server(self.remote, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.base = f"http://{host}:{port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.kodi.close()
        self.temp.cleanup()

    def request(self, path: str, payload: dict | None = None) -> tuple[int, dict | str]:
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(self.base + path, data=data)
        if data:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                body = response.read().decode()
                return response.status, json.loads(body) if "json" in response.headers.get("Content-Type", "") else body
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def test_mobile_page_command_playback_and_real_audit(self) -> None:
        status, page = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn('name="viewport"', page)
        self.assertIn("小飞", page)
        self.assertNotIn("http://", page.split("</head>")[0])

        status, played = self.request("/api/command", {"text": "小飞，播放流浪地球", "session_id": "web-test"})
        self.assertEqual(status, 200)
        self.assertTrue(played["ok"], played)
        self.assertEqual(self.kodi.kodi.playing, str(Path(self.temp.name) / "流浪地球.mp4"))

        status, observed = self.request("/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(observed["ok"])
        self.assertEqual(observed["observation"]["page"]["state"], "playing")

        status, audit = self.request("/api/audit?limit=50")
        self.assertEqual(status, 200)
        self.assertTrue(any(event["event"] == "tool.result" for event in audit["events"]))
        self.assertTrue(any(event["event"] == "session.idle" for event in audit["events"]))

    def test_controls_policy_failure_and_invalid_requests(self) -> None:
        status, changed = self.request("/api/tool", {"tool": "device.set_volume", "arguments": {"volume": 24}})
        self.assertEqual(status, 200)
        self.assertTrue(changed["ok"])
        self.assertEqual(self.kodi.kodi.volume, 24)

        status, confirmation = self.request("/api/command", {"text": "音量调到 90"})
        self.assertEqual(status, 200)
        self.assertFalse(confirmation["ok"])
        self.assertEqual(confirmation["results"][0]["meta"]["risk"], "R2")
        self.assertEqual(confirmation["results"][0]["error"]["code"], "CONFIRM_REQUIRED")
        self.assertEqual(self.kodi.kodi.volume, 24)

        status, direct_confirmation = self.request("/api/tool", {"tool": "device.set_volume", "arguments": {"volume": 91}})
        self.assertEqual(status, 200)
        self.assertFalse(direct_confirmation["ok"])
        self.assertEqual(direct_confirmation["error"]["code"], "CONFIRM_REQUIRED")
        self.assertTrue(direct_confirmation["error"]["details"]["confirm_id"])
        self.assertEqual(self.kodi.kodi.volume, 24)

        status, unknown = self.request("/api/tool", {"tool": "system.shell", "arguments": {}})
        self.assertEqual(status, 200)
        self.assertFalse(unknown["ok"])
        self.assertEqual(unknown["error"]["code"], "POLICY_BLOCKED")
        for payload in ({}, {"text": 42}):
            status, error = self.request("/api/command", payload)
            self.assertEqual(status, 400)
            self.assertEqual(error["error"]["code"], "INVALID_REQUEST")


class WebCliTests(unittest.TestCase):
    def test_web_help_and_linux_service_command(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "freetv", "--backend", "linux", "web", "--help"],
            cwd=ROOT, capture_output=True, text=True, timeout=10, check=True,
        )
        self.assertIn("--host", result.stdout)
        self.assertIn("--port", result.stdout)


if __name__ == "__main__":
    unittest.main()
