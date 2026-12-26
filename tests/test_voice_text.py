from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.linux import LinuxDeviceTransport
from freetv.manifest import ToolManifest
from freetv.web import WebRemote, make_server
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]


class VoiceTextWebTests(unittest.TestCase):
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
        self.port = int(self.server.server_address[1])

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.kodi.close()
        self.temp.cleanup()

    def request(self, path: str, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        body = None if payload is None else json.dumps(payload).encode()
        headers = {"Content-Type": "application/json"} if body is not None else {}
        try:
            connection.request("POST" if body is not None else "GET", path, body=body, headers=headers)
            response = connection.getresponse()
            raw = response.read().decode("utf-8", "replace")
            status = response.status
            content_type = response.getheader("Content-Type", "")
        finally:
            connection.close()
        if "json" in content_type:
            return status, json.loads(raw)
        return status, raw

    def test_voice_text_input_page_and_autosend_query(self) -> None:
        status, page = self.request("/")
        self.assertEqual(status, 200)
        self.assertIsInstance(page, str)
        page_with_assets = str(page) + "".join(
            path.read_text(encoding="utf-8") for path in (ROOT / "freetv" / "static").glob("*.js")
        )
        for needle in (
            'id="voiceText"', 'id="autoSend"', 'id="sendVoiceText"',
            "autosend", "/api/command", "compositionstart", "voiceComposing",
        ):
            self.assertIn(needle, page_with_assets)

        status, auto_page = self.request("/?autosend=1")
        self.assertEqual(status, 200)
        self.assertIn('id="voiceText"', str(auto_page))

    def test_voice_text_does_not_leak_into_default_command_box(self) -> None:
        status, page = self.request("/")
        self.assertEqual(status, 200)
        text = str(page)
        self.assertIn('id="command"', text)
        self.assertIn("小飞，播放流浪地球", text)
        self.assertNotIn("autosend=1\" checked", text)

    def test_voice_text_submission_via_api_command(self) -> None:
        status, submitted = self.request(
            "/api/command", {"text": "小飞，播放流浪地球", "session_id": "web-voice-text"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(submitted["ok"], submitted)
        self.assertEqual(self.kodi.kodi.playing, str(Path(self.temp.name) / "流浪地球.mp4"))

        status, empty = self.request("/api/command", {"text": "   ", "session_id": "web-voice-text"})
        self.assertEqual(status, 400)
        self.assertEqual(empty["error"]["code"], "INVALID_REQUEST")

        status, status_payload = self.request("/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(status_payload["observation"]["page"]["state"], "playing")


if __name__ == "__main__":
    unittest.main()
