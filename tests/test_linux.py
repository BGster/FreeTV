from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from freetv.audit import AuditLog
from freetv.confirmations import CONFIRM_TTL_SECONDS, ConfirmationStore
from freetv.gateway import ToolGateway
from freetv.linux import LinuxDeviceTransport
from freetv.manifest import ToolManifest
from freetv.voice import TtsConfig

from tests.helpers import REQUIRED_AUDIT_FIELDS
from tests.kodi_fake import FakeKodiServer


ROOT = Path(__file__).resolve().parents[1]
LINUX_MANIFEST = ROOT / "freetv" / "manifest.linux.json"


class LinuxGatewayTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-linux-test-")
        self.state_dir = Path(self.temporary.name)
        self.media_dir = self.state_dir / "media"
        self.media_dir.mkdir()
        for title in ("流浪地球.mp4", "流浪地球-预告.mp4", "星际穿越.mp4", "notes.txt"):
            (self.media_dir / title).write_bytes(b"synthetic test media")
        self.kodi = FakeKodiServer()
        self.transport = LinuxDeviceTransport(self.kodi.url, self.media_dir, tts=TtsConfig(backend="none"))
        self.gateway = ToolGateway(
            self.transport, self.state_dir,
            audit=AuditLog(self.state_dir / "audit.jsonl"),
            manifest=ToolManifest(LINUX_MANIFEST),
        )

    def tearDown(self) -> None:
        self.gateway.executor.shutdown(wait=True, cancel_futures=True)
        self.kodi.close()
        self.temporary.cleanup()

    def audit_records(self) -> list[dict]:
        path = self.state_dir / "audit.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class LinuxTransportTests(LinuxGatewayTestCase):
    def test_manifest_is_linux_and_launch_activates_real_kodi_window(self) -> None:
        self.assertEqual(self.gateway.manifest.backend, "linux")
        self.assertEqual(self.gateway.manifest.get("app.launch")["input_schema"]["properties"]["app_id"]["enum"], ["kodi", "mpv"])
        result = self.gateway.call("app.launch", {"app_id": "kodi", "route": "search"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["result"], {
            "launched": True, "app_id": "kodi", "display_name": "Kodi",
            "package": "org.xbmc.kodi", "foreground": True,
        })
        self.assertEqual(self.kodi.kodi.windows, ["videos"])

    def test_exact_local_match_plays_file_and_observes_playback(self) -> None:
        played = self.gateway.call("media.search_play", {"query": "流浪地球"})
        self.assertTrue(played["ok"], played)
        self.assertEqual(played["result"]["provider"], "local")
        self.assertEqual(played["result"]["status"], "playing")
        self.assertEqual(played["result"]["playback"]["title"], "流浪地球")
        self.assertEqual(Path(self.kodi.kodi.playing or "").name, "流浪地球.mp4")
        observed = self.gateway.call("screen.observe", {"detail": "ui_text"})
        self.assertTrue(observed["ok"], observed)
        self.assertEqual(observed["result"]["current_app"]["app_id"], "kodi")
        self.assertEqual(observed["result"]["page"]["state"], "playing")
        self.assertIn("正在播放 流浪地球", observed["result"]["ui_text"])
        self.assertNotIn("screenshot", json.dumps(observed).lower())

        self.kodi.kodi.handle("Input.ExecuteAction", {"action": "pause"})
        paused = self.gateway.call("screen.observe", {"detail": "ui_text"})
        self.assertEqual(paused["result"]["page"]["state"], "paused")
        self.assertIn("已暂停 流浪地球", paused["result"]["ui_text"])

    def test_ambiguous_search_returns_sorted_candidates_and_second_plays(self) -> None:
        found = self.gateway.call("media.search_play", {"query": "流浪"})
        self.assertTrue(found["ok"], found)
        self.assertEqual(found["result"]["status"], "candidates_required")
        self.assertEqual([item["title"] for item in found["result"]["candidates"]], ["流浪地球", "流浪地球-预告"])
        self.assertIsNone(self.kodi.kodi.playing)
        selected = self.gateway.call("media.search_play", {"query": "流浪", "selection_index": 2})
        self.assertTrue(selected["ok"], selected)
        self.assertEqual(selected["result"]["playback"]["title"], "流浪地球-预告")
        self.assertEqual(Path(self.kodi.kodi.playing or "").name, "流浪地球-预告.mp4")

    def test_search_autoplay_false_and_missing_selection_have_no_playback_side_effect(self) -> None:
        found = self.gateway.call("media.search_play", {"query": "流浪地球", "autoplay": False})
        self.assertTrue(found["ok"], found)
        self.assertEqual(found["result"]["status"], "candidates_required")
        missing = self.gateway.call("media.search_play", {"query": "流浪", "selection_index": 3})
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"]["code"], "NOT_FOUND")
        outside = self.state_dir / "outside.mp4"
        outside.write_bytes(b"must stay outside the media root")
        (self.media_dir / "outside.mp4").symlink_to(outside)
        escaped = self.gateway.call("media.search_play", {"query": "outside"})
        self.assertFalse(escaped["ok"])
        self.assertEqual(escaped["error"]["code"], "NOT_FOUND")
        self.assertIsNone(self.kodi.kodi.playing)

    def test_volume_readback_notification_dedup_and_audit(self) -> None:
        volume = self.gateway.call("device.set_volume", {"volume": 35})
        self.assertTrue(volume["ok"], volume)
        self.assertEqual(volume["result"], {"volume": 35, "previous_volume": 30, "stream": "media", "muted": False})
        first = self.gateway.call("ui.notify", {"text": "小飞已就绪", "speak": True}, call_id="linux-notice")
        duplicate = self.gateway.call("ui.notify", {"text": "小飞已就绪", "speak": True}, call_id="linux-notice")
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["result"]["sink"], "kodi")
        self.assertFalse(first["result"]["spoke"])
        self.assertTrue(duplicate["meta"]["deduplicated"])
        self.assertEqual(len(self.kodi.kodi.notifications), 1)
        self.assertEqual(self.kodi.kodi.notifications[0]["message"], "小飞已就绪")
        for record in self.audit_records():
            self.assertTrue(REQUIRED_AUDIT_FIELDS.issubset(record), record)
            self.assertEqual(record["backend"], "linux")

    def test_r2_confirmation_denial_and_expiry_never_touch_kodi_volume(self) -> None:
        denied = self.gateway.call("device.set_volume", {"volume": 95}, call_id="linux-denied")
        self.gateway.confirmations.decide(denied["error"]["details"]["confirm_id"], False)
        retry = self.gateway.call("device.set_volume", {"volume": 95}, call_id="linux-denied")
        self.assertEqual(retry["error"]["code"], "CONFIRM_DENIED")
        self.assertEqual(self.kodi.kodi.volume, 30)

        now = [1_800_000_000.0]
        self.gateway.confirmations = ConfirmationStore(self.state_dir / "confirmations.json", clock=lambda: now[0])
        expired = self.gateway.call("device.set_volume", {"volume": 96}, call_id="linux-expired")
        record = self.gateway.confirmations._records()[expired["error"]["details"]["confirm_id"]]
        self.assertEqual(record["expires_epoch"] - record["created_epoch"], CONFIRM_TTL_SECONDS)
        now[0] += 31
        retry = self.gateway.call("device.set_volume", {"volume": 96}, call_id="linux-expired")
        self.assertEqual(retry["error"]["code"], "CONFIRM_EXPIRED")
        self.assertEqual(self.kodi.kodi.volume, 30)

    def test_transport_timeout_and_rpc_failure_return_audited_errors(self) -> None:
        self.gateway.manifest.get("screen.observe")["timeout_ms"] = 10
        original = self.kodi.kodi.handle

        def slow(method, params):
            if method == "Player.GetActivePlayers":
                time.sleep(0.05)
            return original(method, params)

        self.kodi.kodi.handle = slow
        timed_out = self.gateway.call("screen.observe", {})
        self.assertFalse(timed_out["ok"])
        self.assertEqual(timed_out["error"]["code"], "TIMEOUT")
        self.kodi.kodi.handle = original
        self.kodi.kodi.fail_methods.add("JSONRPC.Ping")
        failed = self.gateway.call("screen.observe", {})
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["error"]["code"], "UNAVAILABLE")
        self.assertTrue(all(REQUIRED_AUDIT_FIELDS.issubset(record) for record in self.audit_records()))


if __name__ == "__main__":
    unittest.main()


class IptvPlaylistCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-iptv-cache-")
        self.iptv_dir = Path(self.temporary.name)
        self.playlist = self.iptv_dir / "live.m3u"
        self.kodi = FakeKodiServer()

    def tearDown(self) -> None:
        self.kodi.close()
        self.temporary.cleanup()

    def _transport(self) -> LinuxDeviceTransport:
        return LinuxDeviceTransport(
            self.kodi.url, self.iptv_dir, iptv_dir=self.iptv_dir, tts=TtsConfig(backend="none"),
        )

    def test_library_channels_expose_probe_latency(self) -> None:
        self.playlist.write_text(
            '#EXTM3U\n#EXTINF:-1 tvg-name="CGTN" group-title="新闻" probe-ms="1234",CGTN\n'
            "https://cdn.example/cgtn.m3u8\n",
            encoding="utf-8",
        )
        transport = self._transport()
        library = transport.library()
        self.assertEqual(library["channels"][0]["latency_ms"], 1234)
        entries = transport._iptv_entries()
        self.assertEqual(entries[0].latency_ms, 1234)

    def test_iptv_entries_cache_reuses_and_invalidates_on_playlist_change(self) -> None:
        self.playlist.write_text(
            '#EXTM3U\n#EXTINF:-1 tvg-name="A" probe-ms="10",A\nhttps://cdn.example/a.m3u8\n',
            encoding="utf-8",
        )
        transport = self._transport()
        first = transport._iptv_entries()
        self.assertEqual([entry.title for entry in first], ["A"])
        # Unchanged playlist state serves the cached entries (same object contents).
        second = transport._iptv_entries()
        self.assertEqual([entry.title for entry in second], ["A"])
        # Changing the playlist invalidates the cache by (mtime, size).
        future = time.time() + 5
        os.utime(self.playlist, (future, future))
        self.playlist.write_text(
            '#EXTM3U\n#EXTINF:-1 tvg-name="B" probe-ms="20",B\nhttps://cdn.example/b.m3u8\n',
            encoding="utf-8",
        )
        third = transport._iptv_entries()
        self.assertEqual([entry.title for entry in third], ["B"])
        self.assertEqual(third[0].latency_ms, 20)


class IptvSwitchLatencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-iptv-switch-")
        self.iptv_dir = Path(self.temporary.name)
        self.kodi = FakeKodiServer()
        self.playlist = self.iptv_dir / "live.m3u"
        self.playlist.write_text(
            '#EXTM3U\n#EXTINF:-1 tvg-name="CGTN" probe-ms="100",CGTN\nhttps://cdn.example/cgtn.m3u8\n',
            encoding="utf-8",
        )
        self.transport = LinuxDeviceTransport(
            self.kodi.url, self.iptv_dir, iptv_dir=self.iptv_dir, tts=TtsConfig(backend="none"),
        )

    def tearDown(self) -> None:
        self.kodi.close()
        self.temporary.cleanup()

    def test_repeat_switch_to_same_channel_skips_player_open(self) -> None:
        opens = []
        original = self.kodi.kodi.handle

        def counting(method, params):
            if method == "Player.Open":
                opens.append(params)
            return original(method, params)

        self.kodi.kodi.handle = counting
        first = self.transport.search_play("CGTN", "iptv", None, True)
        self.assertTrue(first["status"] == "playing", first)
        self.assertEqual(len(opens), 1)
        again = self.transport.search_play("CGTN", "iptv", None, True)
        self.assertTrue(again["status"] == "playing", again)
        self.assertEqual(len(opens), 1, "same channel must not trigger a second Player.Open")

    def test_switch_to_other_channel_issues_player_open(self) -> None:
        opens = []
        original = self.kodi.kodi.handle

        def counting(method, params):
            if method == "Player.Open":
                opens.append(params)
            return original(method, params)

        self.kodi.kodi.handle = counting
        played = self.transport.search_play("CGTN", "iptv", None, True)
        self.assertTrue(played["status"] == "playing", played)
        self.kodi.kodi.playing = "https://cdn.example/other.m3u8"
        switched = self.transport.search_play("CGTN", "iptv", None, True)
        self.assertTrue(switched["status"] == "playing", switched)
        self.assertEqual(len(opens), 2)

    def test_slow_source_switch_gets_extra_startup_timeout(self) -> None:
        self.playlist.write_text(
            '#EXTM3U\n#EXTINF:-1 tvg-name="Slow" probe-ms="9000",Slow\n'
            "https://cdn.example/slow.m3u8\n",
            encoding="utf-8",
        )
        seen: list[float] = []
        original = self.transport._wait_for_player

        def spy(location, title, timeout=7.0):
            seen.append(timeout)
            return original(location, title, timeout)

        self.transport._wait_for_player = spy
        played = self.transport.search_play("Slow", "iptv", None, True)
        self.assertTrue(played["status"] == "playing", played)
        self.assertEqual(len(seen), 1)
        self.assertAlmostEqual(seen[0], 14.0)


if __name__ == "__main__":
    unittest.main()
