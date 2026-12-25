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
from freetv.transport import TransportError
from freetv.web import WebRemote, make_server
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]


class RemoteTransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-remote-")
        root = Path(self.temp.name)
        self.media = root / "media" / "movie.mp4"
        self.media.parent.mkdir(parents=True)
        self.media.write_bytes(b"synthetic")
        self.iptv = root / "iptv"
        self.iptv.mkdir()
        self.kodi = FakeKodiServer()
        self.transport = LinuxDeviceTransport(self.kodi.url, media_dirs=[self.media.parent], iptv_dir=self.iptv)

    def tearDown(self) -> None:
        self.kodi.close()
        self.temp.cleanup()

    def test_input_actions_map_to_kodi_input_methods(self) -> None:
        expected = {
            "up": "Input.Up", "down": "Input.Down", "left": "Input.Left", "right": "Input.Right",
            "select": "Input.Select", "ok": "Input.Select", "back": "Input.Back",
            "home": "Input.Home", "context_menu": "Input.ContextMenu", "info": "Input.Info",
        }
        for action, method in expected.items():
            result = self.transport.remote_control(action)
            self.assertEqual(result["method"], method)
            self.assertEqual(result["result"], "OK")
        self.assertEqual(
            self.kodi.kodi.inputs,
            ["Input.Up", "Input.Down", "Input.Left", "Input.Right", "Input.Select",
             "Input.Select", "Input.Back", "Input.Home", "Input.ContextMenu", "Input.Info"],
        )

    def test_play_pause_and_stop(self) -> None:
        self.transport.search_play("movie", "local", None, True)
        self.assertTrue(self.kodi.kodi.playing)
        paused = self.transport.remote_control("play_pause")
        self.assertEqual(paused["kodi_action"], "playpause")
        self.assertEqual(self.kodi.kodi.actions, ["playpause"])
        stopped = self.transport.remote_control("stop")
        self.assertEqual(stopped["method"], "Player.Stop")
        self.assertEqual(stopped["result"], "OK")
        self.assertFalse(stopped["playing"])
        self.assertIsNone(self.kodi.kodi.playing)
        idle_stop = self.transport.remote_control("stop")
        self.assertFalse(idle_stop["playing"])
        self.assertEqual(idle_stop["result"], "OK")

    def test_mute_toggles_and_reports_state(self) -> None:
        first = self.transport.remote_control("mute")
        self.assertEqual(first["method"], "Application.SetMute")
        self.assertTrue(first["muted"])
        second = self.transport.remote_control("mute")
        self.assertFalse(second["muted"])
        self.assertFalse(self.kodi.kodi.muted)

    def test_seek_forward_and_backward(self) -> None:
        self.transport.search_play("movie", "local", None, True)
        self.kodi.kodi.started_at -= 100
        forward = self.transport.remote_control("seek_forward", step=30)
        self.assertEqual(forward["method"], "Player.Seek")
        self.assertTrue(forward["seeked"])
        self.assertEqual(self.kodi.kodi.seeked_to, forward["position_sec"])
        self.assertGreaterEqual(forward["position_sec"], 130)
        backward = self.transport.remote_control("seek_backward", step=20)
        self.assertTrue(backward["seeked"])
        self.assertLess(backward["position_sec"], forward["position_sec"])
        idle = LinuxDeviceTransport(self.kodi.url, media_dirs=[self.media.parent], iptv_dir=self.iptv)
        self.kodi.kodi.playing = None
        no_player = idle.remote_control("seek_forward")
        self.assertFalse(no_player["seeked"])

    def test_unsupported_remote_action_fails(self) -> None:
        with self.assertRaises(TransportError) as raised:
            self.transport.remote_control("teleport")
        self.assertEqual(raised.exception.code, "INVALID_ARGUMENT")

    def test_library_exposes_group_and_stream_type(self) -> None:
        (self.iptv / "live.m3u").write_text(
            "#EXTM3U\n"
            '#EXTINF:-1 group-title="新闻",CCTV-13 新闻\nhttps://cdn.example/cctv13.m3u8\n',
            encoding="utf-8",
        )
        library = self.transport.library()
        self.assertEqual(library["channels"][0]["title"], "CCTV-13 新闻")
        self.assertEqual(library["channels"][0]["group"], "新闻")
        self.assertEqual(library["channels"][0]["stream"], "hls")
        self.assertEqual(library["media"][0]["stream"], "file")
        self.assertIn("live.m3u", library["iptv"]["playlists"][0])


class RemoteWebApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-remote-web-")
        root = Path(self.temp.name)
        media = root / "media"
        media.mkdir()
        (media / "movie.mp4").write_bytes(b"synthetic")
        iptv = root / "iptv"
        iptv.mkdir()
        (iptv / "live.m3u").write_text(
            "#EXTM3U\n"
            '#EXTINF:-1 group-title="新闻",CCTV-13 新闻\nhttps://cdn.example/cctv13.m3u8\n',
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
        self.sync_calls = []

        def fake_sync(output, *, source_urls=None, max_channels=15, timeout=6.0):
            self.sync_calls.append((output, source_urls, max_channels, timeout))
            output.write_text(
                "#EXTM3U\n#EXTINF:-1 group-title=\"纪录\",CGTN Documentary\n"
                "https://cdn.example/cgtn.m3u8\n",
                encoding="utf-8",
            )
            return {
                "ok": True, "count": 1, "probed": 2, "failed": 1,
                "message": "已同步 1 个可播放 IPTV 频道",
                "channels": [{"title": "CGTN Documentary", "stream": "hls", "group": "纪录"}],
            }

        self.remote = WebRemote(gateway, state / "audit.jsonl", sync_fn=fake_sync)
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

    def request(self, path: str, payload: dict | None = None) -> tuple[int, dict]:
        body = None if payload is None else json.dumps(payload).encode()
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            headers = {"Content-Type": "application/json"} if body else {}
            connection.request("POST" if body else "GET", path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_remote_endpoint_triggers_kodi_input_stop_mute_and_seek(self) -> None:
        for action, method in (
            ("home", "Input.Home"), ("right", "Input.Right"),
            ("select", "Input.Select"), ("back", "Input.Back"),
        ):
            status, result = self.request("/api/remote", {"action": action, "session_id": "web-remote"})
            self.assertEqual(status, 200)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["remote"]["method"], method)
            self.assertEqual(result["remote"]["result"], "OK")
        self.assertEqual(
            self.kodi.kodi.inputs,
            ["Input.Home", "Input.Right", "Input.Select", "Input.Back"],
        )

        played = self.request("/api/tool", {
            "tool": "media.search_play",
            "arguments": {"query": "CCTV-13", "provider": "iptv", "autoplay": True},
            "session_id": "web-remote",
        })
        self.assertTrue(played[1]["ok"], played[1])
        status, stopped = self.request("/api/remote", {"action": "stop"})
        self.assertEqual(status, 200)
        self.assertEqual(stopped["remote"]["method"], "Player.Stop")
        self.assertFalse(stopped["remote"]["playing"])
        status, muted = self.request("/api/remote", {"action": "mute"})
        self.assertEqual(status, 200)
        self.assertEqual(muted["remote"]["method"], "Application.SetMute")
        self.assertTrue(muted["remote"]["muted"])

        self.kodi.kodi.playing = "https://cdn.example/cctv13.m3u8"
        self.kodi.kodi.started_at = self.kodi.kodi.started_at or 0
        status, seeked = self.request("/api/remote", {"action": "seek_forward", "step": 15})
        self.assertEqual(status, 200)
        self.assertEqual(seeked["remote"]["method"], "Player.Seek")

    def test_remote_endpoint_validates_payload_and_step(self) -> None:
        status, result = self.request("/api/remote", {"action": ""})
        self.assertEqual(status, 400)
        self.assertFalse(result["ok"])
        status, result = self.request("/api/remote", {"action": "right", "step": 0})
        self.assertEqual(status, 400)
        status, result = self.request("/api/remote", {"action": "right", "step": True})
        self.assertEqual(status, 400)
        status, result = self.request("/api/remote", {"action": "warp"})
        self.assertEqual(status, 503)
        self.assertEqual(result["error"]["code"], "INVALID_ARGUMENT")

    def test_iptv_sync_endpoint_refreshes_library_channels(self) -> None:
        status, result = self.request("/api/iptv/sync", {
            "max_channels": 5, "timeout": 2, "source_urls": ["https://custom.example/list.m3u"],
            "session_id": "web-iptv",
        })
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["count"], 1)
        self.assertEqual(len(self.sync_calls), 1)
        output, sources, max_channels, timeout = self.sync_calls[0]
        self.assertEqual(output.name, "live.m3u")
        self.assertEqual(sources, ["https://custom.example/list.m3u"])
        self.assertEqual(max_channels, 5)
        self.assertEqual(timeout, 2.0)

        status, library = self.request("/api/library")
        self.assertEqual(status, 200)
        self.assertEqual([item["title"] for item in library["channels"]], ["CGTN Documentary"])
        self.assertEqual(library["channels"][0]["group"], "纪录")
        self.assertEqual(library["channels"][0]["stream"], "hls")

        status, invalid = self.request("/api/iptv/sync", {"max_channels": 99})
        self.assertEqual(status, 400)
        self.assertFalse(invalid["ok"])

    def test_console_markup_embeds_novnc_remote_and_keyboard(self) -> None:
        html = (ROOT / "freetv/web.html").read_text(encoding="utf-8")
        assets = "".join(path.read_text(encoding="utf-8") for path in (ROOT / "freetv" / "static").glob("*.js"))
        combined = html + assets
        for needle in (
            'id="tvFrame"', ":6080/vnc.html?autoconnect=true&resize=scale&view_only=false",
            'data-remote="up"', 'data-remote="select"', 'data-remote="home"', 'data-remote="mute"',
            'id="syncBtn"', "/api/remote", "/api/iptv/sync", "ArrowUp", "Escape",
            'id="voiceText"', 'id="wavFile"', "小飞，播放流浪地球",
        ):
            self.assertIn(needle, combined)


if __name__ == "__main__":
    unittest.main()
