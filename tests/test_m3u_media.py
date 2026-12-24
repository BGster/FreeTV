from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.linux import LinuxDeviceTransport
from freetv.linux_planner import LinuxScriptedPlanner
from freetv.m3u import parse_m3u_text
from freetv.manifest import ToolManifest
from freetv.session import Stage0Session
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]


class M3uParserTests(unittest.TestCase):
    def test_parses_extinf_attributes_title_comments_and_relative_urls(self) -> None:
        text = '\ufeff#EXTM3U\n# comment\n#EXTINF:-1 tvg-id="cctv1" tvg-name="CCTV-1" group-title="央视,综合",CCTV-1 综合\nhttp://example.test/cctv1.m3u8\n#EXTINF:-1 tvg-name="Local" group-title="本地",\nmedia/local.mp4\n'
        channels = parse_m3u_text(text, base=Path("iptv-fixture"))
        self.assertEqual(len(channels), 2)
        self.assertEqual(channels[0].title, "CCTV-1 综合")
        self.assertEqual(channels[0].tvg_name, "CCTV-1")
        self.assertEqual(channels[0].group, "央视,综合")
        self.assertEqual(channels[0].url, "http://example.test/cctv1.m3u8")
        self.assertEqual(channels[1].title, "Local")
        self.assertTrue(channels[1].url.endswith("/iptv-fixture/media/local.mp4"))

    def test_ignores_orphan_urls_and_lines_without_title(self) -> None:
        channels = parse_m3u_text("#EXTM3U\nhttp://orphan.test/stream\n#EXTINF:-1,\nhttp://empty.test/stream\n")
        self.assertEqual(channels, [])


class LinuxMediaSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-media-test-")
        root = Path(self.temporary.name)
        self.state_dir = root / "state"
        self.media_root = root / "media"
        self.media_root.mkdir()
        (self.media_root / "流浪地球.mp4").write_bytes(b"synthetic")
        (self.media_root / "流浪地球-预告.mp4").write_bytes(b"synthetic")
        nested = root / "user-library" / "电影" / "科幻"
        nested.mkdir(parents=True)
        (nested / "科幻片.mkv").write_bytes(b"synthetic")
        (self.media_root / "notes.txt").write_text("ignored", encoding="utf-8")
        outside = root / "outside.mp4"
        outside.write_bytes(b"must stay outside")
        (self.media_root / "outside.mp4").symlink_to(outside)
        (self.media_root / "linked-dir").symlink_to(nested)
        self.iptv_dir = root / "iptv"
        self.iptv_dir.mkdir()
        self.playlist = self.iptv_dir / "sample.m3u"
        self.playlist.write_text(
            "#EXTM3U\n"
            '#EXTINF:-1 tvg-id="cctv1" tvg-name="CCTV-1" group-title="央视",CCTV-1 综合\n'
            "http://127.0.0.1:9999/cctv1.mp4\n"
            '#EXTINF:-1 tvg-id="cctv2" tvg-name="CCTV-2" group-title="央视",CCTV-2 财经\n'
            "http://127.0.0.1:9999/cctv2.mp4\n"
            '#EXTINF:-1 tvg-id="science" tvg-name="科幻影院" group-title="电影",科幻影院\n'
            "http://127.0.0.1:9999/science.mp4\n",
            encoding="utf-8",
        )
        self.kodi = FakeKodiServer()
        self.transport = LinuxDeviceTransport(
            self.kodi.url, self.media_root,
            media_dirs=[self.media_root, root / "user-library"],
            iptv_dir=self.iptv_dir,
        )
        self.gateway = ToolGateway(
            self.transport, self.state_dir,
            audit=AuditLog(self.state_dir / "audit.jsonl"),
            manifest=ToolManifest(ROOT / "freetv" / "manifest.linux.json"),
        )

    def tearDown(self) -> None:
        self.gateway.executor.shutdown(wait=True, cancel_futures=True)
        self.kodi.close()
        self.temporary.cleanup()

    def test_multi_dir_recursive_library_and_nested_playback(self) -> None:
        library = self.transport.library()
        self.assertEqual([item["title"] for item in library["media"]], ["流浪地球", "流浪地球-预告", "科幻片"])
        self.assertEqual([item["title"] for item in library["channels"]], ["CCTV-1 综合", "CCTV-2 财经", "科幻影院"])
        self.assertNotIn("outside", json.dumps(library))
        found = self.gateway.call("media.search_play", {"query": "科幻片", "provider": "local"})
        self.assertTrue(found["ok"], found)
        self.assertEqual(found["result"]["provider"], "local")
        self.assertEqual(found["result"]["playback"]["title"], "科幻片")

    def test_iptv_exact_channel_plays_and_ambiguous_channel_returns_candidates(self) -> None:
        played = self.gateway.call("media.search_play", {"query": "CCTV-1"})
        self.assertTrue(played["ok"], played)
        self.assertEqual(played["result"]["provider"], "iptv")
        self.assertEqual(played["result"]["status"], "playing")
        self.assertEqual(played["result"]["playback"]["title"], "CCTV-1 综合")
        self.assertEqual(self.kodi.kodi.playing, "http://127.0.0.1:9999/cctv1.mp4")

        ambiguous = self.gateway.call("media.search_play", {"query": "CCTV"})
        self.assertTrue(ambiguous["ok"], ambiguous)
        self.assertEqual(ambiguous["result"]["status"], "candidates_required")
        self.assertEqual(ambiguous["result"]["provider"], "iptv")
        self.assertEqual([item["title"] for item in ambiguous["result"]["candidates"]], ["CCTV-1 综合", "CCTV-2 财经"])
        self.assertEqual(ambiguous["result"]["candidates"][0]["subtitle"], "IPTV · 央视")
        selected = self.gateway.call("media.search_play", {"query": "CCTV", "selection_index": 2})
        self.assertTrue(selected["ok"], selected)
        self.assertEqual(selected["result"]["playback"]["title"], "CCTV-2 财经")
        self.assertEqual(self.kodi.kodi.playing, "http://127.0.0.1:9999/cctv2.mp4")

    def test_provider_filter_and_missing_iptv_source(self) -> None:
        local_only = self.gateway.call("media.search_play", {"query": "CCTV-1", "provider": "local"})
        self.assertFalse(local_only["ok"])
        self.assertEqual(local_only["error"]["code"], "NOT_FOUND")
        iptv_only = self.gateway.call("media.search_play", {"query": "流浪地球", "provider": "iptv"})
        self.assertFalse(iptv_only["ok"])
        self.assertEqual(iptv_only["error"]["code"], "NOT_FOUND")

    def test_chinese_planner_commands_and_multi_turn_channel_selection(self) -> None:
        session = Stage0Session(self.gateway, self.state_dir, planner=LinuxScriptedPlanner())
        self.addCleanup(session.close)

        channel = session.run("播放 CCTV-1", session_id="media-session")
        self.assertTrue(channel["ok"], channel)
        self.assertEqual(channel["response"], "已在 Kodi 播放CCTV-1 综合")

        ambiguous = session.run("播放 CCTV", session_id="media-session")
        self.assertTrue(ambiguous["ok"], ambiguous)
        self.assertIn("2 个候选", ambiguous["response"])
        media = next(item for item in ambiguous["results"] if item["tool"] == "media.search_play")
        self.assertEqual(media["result"]["provider"], "iptv")
        self.assertEqual(len(media["result"]["candidates"]), 2)

        selected = session.run("播放第二个", session_id="media-session")
        self.assertTrue(selected["ok"], selected)
        self.assertEqual(selected["response"], "已在 Kodi 播放CCTV-2 财经")

        movie = session.run("打开科幻片", session_id="media-session")
        self.assertTrue(movie["ok"], movie)
        self.assertEqual(movie["response"], "已在 Kodi 播放科幻片")

    def test_cli_reads_media_dirs_and_iptv_playlist_from_environment(self) -> None:
        environment = {
            "PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), "LANG": "C.UTF-8",
            "FREETV_KODI_URL": self.kodi.url, "FREETV_MEDIA_DIR": str(self.media_root),
            "FREETV_MEDIA_DIRS": str(Path(self.temporary.name) / "user-library"),
            "FREETV_IPTV_PLAYLIST": str(self.playlist),
            "FREETV_IPTV_DIR": str(Path(self.temporary.name) / "missing-iptv"),
        }
        base = [sys.executable, "-m", "freetv", "--backend", "linux", "--state-dir", str(self.state_dir)]
        completed = subprocess.run(
            base + ["run", "--text", "播放 CCTV-2"],
            cwd=ROOT, env=environment, text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["response"], "已在 Kodi 播放CCTV-2 财经")
        self.assertEqual(self.kodi.kodi.playing, "http://127.0.0.1:9999/cctv2.mp4")


if __name__ == "__main__":
    unittest.main()
