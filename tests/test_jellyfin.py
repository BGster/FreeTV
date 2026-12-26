from __future__ import annotations

import json
import socket
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.jellyfin import JellyfinClient, redact_secret
from freetv.linux_planner import LinuxScriptedPlanner
from freetv.linux import LinuxDeviceTransport
from freetv.manifest import ToolManifest
from freetv.session import Stage0Session
from freetv.voice import TtsConfig
from freetv.web import WebRemote, make_server
from tests.fake_jellyfin import FakeJellyfinServer
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]
LINUX_MANIFEST = ROOT / "freetv" / "manifest.linux.json"
# Synthetic test-only credential for the local FakeJellyfinServer; never a real secret.
TEST_API_KEY = "synthetic-jellyfin-secret-789"  # gitleaks:allow


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class JellyfinGatewayTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-jellyfin-test-")
        self.state_dir = Path(self.temporary.name)
        self.media_dir = self.state_dir / "media"
        self.media_dir.mkdir()
        (self.media_dir / "流浪地球.mp4").write_bytes(b"synthetic local media")
        self.kodi = FakeKodiServer()
        self.jellyfin = FakeJellyfinServer(TEST_API_KEY)
        self.transport = LinuxDeviceTransport(
            self.kodi.url,
            media_dirs=[self.media_dir],
            jellyfin=JellyfinClient(self.jellyfin.url, TEST_API_KEY, "demo-user", timeout=2),
            state_dir=self.state_dir / "state",
            tts=TtsConfig(backend="none"),
        )
        self.gateway = ToolGateway(
            self.transport, self.state_dir,
            audit=AuditLog(self.state_dir / "audit.jsonl"),
            manifest=ToolManifest(LINUX_MANIFEST),
        )

    def tearDown(self) -> None:
        self.gateway.executor.shutdown(wait=True, cancel_futures=True)
        self.jellyfin.close()
        self.kodi.close()
        self.temporary.cleanup()

    def audit_raw(self) -> str:
        path = self.state_dir / "audit.jsonl"
        return path.read_text(encoding="utf-8") if path.exists() else ""


class JellyfinAdapterTests(JellyfinGatewayTestCase):
    def test_manifest_exposes_jellyfin_provider_and_plays_direct_stream(self) -> None:
        enum = self.gateway.manifest.get("media.search_play")["input_schema"]["properties"]["provider"]["enum"]
        self.assertEqual(enum, ["auto", "local", "iptv", "jellyfin"])

        played = self.gateway.call(
            "media.search_play", {"query": "星际穿越", "provider": "jellyfin", "autoplay": True}
        )
        self.assertTrue(played["ok"], played)
        self.assertEqual(played["result"]["provider"], "jellyfin")
        self.assertEqual(played["result"]["status"], "playing")
        self.assertEqual(played["result"]["playback"]["title"], "星际穿越")
        self.assertIn("/Videos/jf-movie-1/stream?static=true&api_key=", self.kodi.kodi.playing or "")
        self.assertTrue(any(req["path"] == "/Users/demo-user/Items" and req["authorized"] for req in self.jellyfin.state.requests))
        search_terms = [req["query"].get("SearchTerm") for req in self.jellyfin.state.requests if req["authorized"]]
        self.assertIn(["星际穿越"], search_terms)

        self.assertNotIn(TEST_API_KEY, json.dumps(played, ensure_ascii=False))
        self.assertNotIn("api_key", json.dumps(played, ensure_ascii=False))
        self.assertNotIn(TEST_API_KEY, self.audit_raw())
        self.assertNotIn("api_key", self.audit_raw())

    def test_audio_item_uses_audio_stream_endpoint(self) -> None:
        played = self.gateway.call(
            "media.search_play", {"query": "小飞测试专辑", "provider": "jellyfin", "autoplay": True}
        )
        self.assertTrue(played["ok"], played)
        self.assertEqual(played["result"]["provider"], "jellyfin")
        self.assertIn("/Audio/jf-audio-1/stream?static=true&api_key=", self.kodi.kodi.playing or "")

    def test_multi_candidate_then_second_selects_jellyfin_item(self) -> None:
        session = Stage0Session(self.gateway, self.state_dir, planner=LinuxScriptedPlanner())
        self.addCleanup(session.close)
        first = session.run("小飞，播放 星际", session_id="jellyfin-turn")
        self.assertTrue(first["ok"], first)
        media = next(item for item in first["results"] if item["tool"] == "media.search_play")
        self.assertEqual(media["result"]["status"], "candidates_required")
        self.assertEqual(media["result"]["provider"], "jellyfin")
        self.assertEqual(
            [candidate["title"] for candidate in media["result"]["candidates"]],
            ["星际穿越", "星际穿越：幕后"],
        )
        self.assertIsNone(self.kodi.kodi.playing)

        second = session.run("第二个", session_id="jellyfin-turn")
        self.assertTrue(second["ok"], second)
        selected = next(item for item in second["results"] if item["tool"] == "media.search_play")
        self.assertEqual(selected["result"]["status"], "playing")
        self.assertEqual(selected["result"]["playback"]["title"], "星际穿越：幕后")
        self.assertIn("/Videos/jf-movie-2/stream", self.kodi.kodi.playing or "")
        self.assertNotIn(TEST_API_KEY, json.dumps(second, ensure_ascii=False))
        self.assertNotIn(TEST_API_KEY, self.audit_raw())

    def test_library_and_web_api_library_expose_jellyfin_without_secrets(self) -> None:
        library = self.transport.library()
        self.assertEqual(
            [item["title"] for item in library["jellyfin"]],
            ["星际穿越", "星际穿越：幕后", "小飞测试专辑"],
        )
        self.assertTrue(all(item["provider"] == "jellyfin" for item in library["jellyfin"]))
        self.assertNotIn(TEST_API_KEY, json.dumps(library, ensure_ascii=False))
        self.assertNotIn("api_key", json.dumps(library, ensure_ascii=False))

        remote = WebRemote(self.gateway, self.state_dir / "audit.jsonl")
        server = make_server(remote, "127.0.0.1", 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
            try:
                connection.request("GET", "/api/library")
                response = connection.getresponse()
                payload = json.loads(response.read())
            finally:
                connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.assertTrue(payload["ok"], payload)
        self.assertIn("jellyfin", payload)
        self.assertEqual([item["title"] for item in payload["jellyfin"]], ["星际穿越", "星际穿越：幕后", "小飞测试专辑"])
        self.assertEqual([item["title"] for item in payload["media"]], ["流浪地球"])
        self.assertNotIn(TEST_API_KEY, json.dumps(payload, ensure_ascii=False))

        title = payload["jellyfin"][0]["title"]
        played = self.gateway.call(
            "media.search_play", {"query": title, "provider": "jellyfin", "autoplay": True}
        )
        self.assertTrue(played["ok"], played)
        self.assertEqual(played["result"]["provider"], "jellyfin")

    def test_unreachable_jellyfin_degrades_in_auto_and_reports_unavailable_explicitly(self) -> None:
        dead_url = f"http://127.0.0.1:{free_port()}"
        transport = LinuxDeviceTransport(
            self.kodi.url,
            media_dirs=[self.media_dir],
            jellyfin=JellyfinClient(dead_url, TEST_API_KEY, timeout=0.5),
            state_dir=self.state_dir / "state-dead",
            tts=TtsConfig(backend="none"),
        )
        gateway = ToolGateway(
            transport, self.state_dir / "dead-gateway",
            audit=AuditLog(self.state_dir / "dead-gateway" / "audit.jsonl"),
            manifest=ToolManifest(LINUX_MANIFEST),
        )
        self.addCleanup(gateway.executor.shutdown, wait=True, cancel_futures=True)

        local = gateway.call("media.search_play", {"query": "流浪地球", "provider": "auto"})
        self.assertTrue(local["ok"], local)
        self.assertEqual(local["result"]["provider"], "local")
        self.assertEqual(local["result"]["playback"]["title"], "流浪地球")

        explicit = gateway.call(
            "media.search_play", {"query": "星际穿越", "provider": "jellyfin"}, call_id="jellyfin-dead"
        )
        self.assertFalse(explicit["ok"])
        self.assertEqual(explicit["error"]["code"], "UNAVAILABLE")
        self.assertIn("user_message", explicit["error"])
        self.assertNotIn(TEST_API_KEY, json.dumps(explicit, ensure_ascii=False))

        library = transport.library()
        self.assertEqual(library["jellyfin"], [])
        self.assertEqual([item["title"] for item in library["media"]], ["流浪地球"])
        self.assertNotIn(TEST_API_KEY, (self.state_dir / "dead-gateway" / "audit.jsonl").read_text(encoding="utf-8"))

    def test_unconfigured_jellyfin_is_unavailable_and_auto_still_works(self) -> None:
        transport = LinuxDeviceTransport(
            self.kodi.url, media_dirs=[self.media_dir], state_dir=self.state_dir / "state-none",
            tts=TtsConfig(backend="none"),
        )
        gateway = ToolGateway(
            transport, self.state_dir / "none-gateway",
            audit=AuditLog(self.state_dir / "none-gateway" / "audit.jsonl"),
            manifest=ToolManifest(LINUX_MANIFEST),
        )
        self.addCleanup(gateway.executor.shutdown, wait=True, cancel_futures=True)
        explicit = gateway.call("media.search_play", {"query": "星际穿越", "provider": "jellyfin"})
        self.assertFalse(explicit["ok"])
        self.assertEqual(explicit["error"]["code"], "UNAVAILABLE")
        self.assertEqual(transport.library()["jellyfin"], [])
        local = gateway.call("media.search_play", {"query": "流浪地球"})
        self.assertTrue(local["ok"], local)
        self.assertEqual(local["result"]["provider"], "local")

    def test_http_error_and_redaction_helper_never_leak_api_key(self) -> None:
        redacted = redact_secret(
            f"GET http://127.0.0.1/x/Videos/1/stream?static=true&api_key={TEST_API_KEY}&other=1 failed", TEST_API_KEY
        )
        self.assertNotIn(TEST_API_KEY, redacted)
        self.assertIn("api_key=<redacted>", redacted)
        self.assertIn("other=1", redacted)

        self.jellyfin.state.fail_status = 503
        failed = self.gateway.call(
            "media.search_play", {"query": "星际穿越", "provider": "jellyfin"}, call_id="jellyfin-503"
        )
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["error"]["code"], "UNAVAILABLE")
        self.assertIn("503", failed["error"]["message"])
        self.assertNotIn(TEST_API_KEY, json.dumps(failed, ensure_ascii=False))
        self.jellyfin.state.fail_status = None

        wrong = LinuxDeviceTransport(
            self.kodi.url, media_dirs=[self.media_dir],
            jellyfin=JellyfinClient(self.jellyfin.url, "wrong-key-value", timeout=2),
            state_dir=self.state_dir / "state-wrong", tts=TtsConfig(backend="none"),
        )
        wrong_gateway = ToolGateway(
            wrong, self.state_dir / "wrong-gateway",
            audit=AuditLog(self.state_dir / "wrong-gateway" / "audit.jsonl"),
            manifest=ToolManifest(LINUX_MANIFEST),
        )
        self.addCleanup(wrong_gateway.executor.shutdown, wait=True, cancel_futures=True)
        denied = wrong_gateway.call(
            "media.search_play", {"query": "星际穿越", "provider": "jellyfin"}, call_id="jellyfin-401"
        )
        self.assertFalse(denied["ok"])
        self.assertEqual(denied["error"]["code"], "UNAVAILABLE")
        self.assertIn("401", denied["error"]["message"])
        raw = (self.state_dir / "wrong-gateway" / "audit.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("wrong-key-value", raw)
        self.assertNotIn(TEST_API_KEY, raw)


if __name__ == "__main__":
    unittest.main()
