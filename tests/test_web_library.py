from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.linux import LinuxDeviceTransport
from freetv.manifest import ToolManifest
from freetv.web import WebRemote, make_server
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]


class WebLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-web-library-")
        root = Path(self.temp.name)
        media = root / "media"
        nested = media / "电影"
        nested.mkdir(parents=True)
        (nested / "流浪地球.mp4").write_bytes(b"synthetic")
        (nested / "流浪地球-预告.mp4").write_bytes(b"synthetic")
        iptv = root / "iptv"
        iptv.mkdir()
        (iptv / "sample.m3u").write_text(
            "#EXTM3U\n"
            '#EXTINF:-1 tvg-name="CCTV-1" group-title="央视",CCTV-1 综合\n'
            f"{nested / '流浪地球.mp4'}\n"
            '#EXTINF:-1 tvg-name="科幻影院" group-title="电影",科幻影院\n'
            f"{media / '流浪地球.mp4'}\n",
            encoding="utf-8",
        )
        self.kodi = FakeKodiServer()
        state = root / "state"
        self.transport = LinuxDeviceTransport(self.kodi.url, media_dirs=[media], iptv_dir=iptv)
        gateway = ToolGateway(
            self.transport, state,
            audit=AuditLog(state / "audit.jsonl"),
            manifest=ToolManifest(ROOT / "freetv/manifest.linux.json"),
        )
        self.remote = WebRemote(gateway, state / "audit.jsonl")
        self.server = make_server(self.remote, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.kodi.close()
        self.temp.cleanup()

    def request(self, path: str, payload: dict | None = None) -> dict:
        body = None if payload is None else json.dumps(payload).encode()
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            headers = {"Content-Type": "application/json"} if body else {}
            connection.request("POST" if body else "GET", path, body=body, headers=headers)
            response = connection.getresponse()
            return json.loads(response.read())
        finally:
            connection.close()

    def test_library_lists_nested_media_and_iptv_channels_and_plays_channel(self) -> None:
        library = self.request("/api/library")
        self.assertTrue(library["ok"])
        self.assertEqual({item["title"] for item in library["media"]}, {"流浪地球", "流浪地球-预告"})
        self.assertEqual([item["title"] for item in library["channels"]], ["CCTV-1 综合", "科幻影院"])
        self.assertEqual(library["channels"][0]["subtitle"], "IPTV · 央视")

        played = self.request("/api/tool", {
            "tool": "media.search_play",
            "arguments": {"query": "CCTV-1", "provider": "iptv", "autoplay": True},
            "session_id": "web-library",
        })
        self.assertTrue(played["ok"], played)
        self.assertEqual(played["result"]["provider"], "iptv")
        self.assertEqual(played["result"]["playback"]["title"], "CCTV-1 综合")
        self.assertTrue((self.kodi.kodi.playing or "").endswith("流浪地球.mp4"))

    def test_command_multiturn_selection_and_audit(self) -> None:
        ambiguous = self.request("/api/command", {"text": "播放 流浪", "session_id": "web-turn"})
        self.assertTrue(ambiguous["ok"], ambiguous)
        media = next(item for item in ambiguous["results"] if item["tool"] == "media.search_play")
        self.assertEqual(media["result"]["status"], "candidates_required")
        selected = self.request("/api/command", {"text": "第二个", "session_id": "web-turn"})
        self.assertTrue(selected["ok"], selected)
        self.assertTrue(selected["response"].startswith("已在 Kodi 播放流浪地球"), selected)

        screenshot = self.request("/api/status")
        self.assertEqual(screenshot["planner"], "scripted")
        self.assertEqual(screenshot["observation"]["page"]["state"], "playing")
        audit = self.request("/api/audit?limit=100")
        self.assertTrue(any(event["event"] == "tool.result" for event in audit["events"]))


if __name__ == "__main__":
    unittest.main()
