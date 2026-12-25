from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from freetv import iptv_sync
from freetv.iptv_sync import (
    DEFAULT_SOURCE_URLS,
    IptvChannel,
    ProbeResult,
    collect_candidates,
    fetch_playlist,
    probe_channel,
    source_urls_or_default,
    stream_type,
    sync_iptv,
    write_playlist_atomic,
)


def playlist(*entries: tuple[str, str]) -> str:
    lines = ["#EXTM3U"]
    for title, url in entries:
        lines.append(f'#EXTINF:-1 group-title="新闻",{title}')
        lines.append(url)
    return "\n".join(lines) + "\n"


class IptvSyncHelperTests(unittest.TestCase):
    def test_source_urls_env_override_and_defaults(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(iptv_sync.SOURCE_URL_ENV, None)
            self.assertEqual(source_urls_or_default(), list(DEFAULT_SOURCE_URLS))
        with mock.patch.dict(os.environ, {iptv_sync.SOURCE_URL_ENV: "https://a.example/a.m3u, https://b.example/b.m3u"}):
            self.assertEqual(source_urls_or_default(), ["https://a.example/a.m3u", "https://b.example/b.m3u"])
            self.assertEqual(source_urls_or_default(["https://custom.example/x.m3u"]), ["https://custom.example/x.m3u"])

    def test_stream_type_classification(self) -> None:
        self.assertEqual(stream_type("https://cdn.example/live/channel.m3u8?token=1"), "hls")
        self.assertEqual(stream_type("https://cdn.example/live/manifest.mpd"), "dash")
        self.assertEqual(stream_type("https://cdn.example/vod/movie.mp4"), "file")
        self.assertEqual(stream_type("rtmp://cdn.example/live/stream"), "other")

    def test_probe_accepts_playable_and_rejects_bad_sources(self) -> None:
        ok = probe_channel(
            "https://cdn.example/news.m3u8", 2,
            http_probe=lambda url, timeout: (200, "application/vnd.apple.mpegurl", ""),
            ffprobe=lambda url, timeout: (("video", "audio"), ""),
        )
        self.assertTrue(ok.ok)
        self.assertEqual(ok.media_types, ("video", "audio"))

        forbidden = probe_channel(
            "https://cdn.example/geo.m3u8", 2,
            http_probe=lambda url, timeout: (403, "", "HTTP 403"),
            ffprobe=lambda url, timeout: (("video",), ""),
        )
        self.assertFalse(forbidden.ok)
        self.assertEqual(forbidden.http_status, 403)

        html = probe_channel(
            "https://cdn.example/page", 2,
            http_probe=lambda url, timeout: (200, "text/html; charset=utf-8", ""),
            ffprobe=lambda url, timeout: (("video",), ""),
        )
        self.assertFalse(html.ok)
        self.assertIn("HTML", html.error)

        no_streams = probe_channel(
            "https://cdn.example/audio.m3u8", 2,
            http_probe=lambda url, timeout: (200, "application/vnd.apple.mpegurl", ""),
            ffprobe=lambda url, timeout: (("subtitle",), ""),
        )
        self.assertFalse(no_streams.ok)

    def test_fetch_playlist_requires_http_and_m3u_content(self) -> None:
        with self.assertRaises(ValueError):
            fetch_playlist("file:///etc/passwd", 1, opener=lambda request, timeout: b"#EXTINF:-1,x\nhttp://x\n")
        with self.assertRaises(ValueError):
            fetch_playlist("https://example.com/x.m3u", 1, opener=lambda request, timeout: b"<html>no</html>")
        text = fetch_playlist("https://example.com/x.m3u", 1, opener=lambda request, timeout: playlist(("CCTV-1", "https://cdn.example/1.m3u8")).encode())
        self.assertIn("CCTV-1", text)

    def test_collect_candidates_filters_local_and_bad_entries(self) -> None:
        text = playlist(
            ("CCTV-1 综合", "https://cdn.example/cctv1.m3u8"),
            ("CCTV-1 综合 备用", "https://cdn.example/cctv1-alt.m3u8"),
            ("本地假台", "http://127.0.0.1:9999/fake.mp4"),
            ("localhost demo", "http://localhost:9999/demo.mp4"),
            ("测试频道", "https://cdn.example/test.m3u8"),
            ("CGTN Documentary", "https://cdn.example/cgtn.m3u8"),
        )
        candidates = collect_candidates([("https://iptv-org.github.io/iptv/languages/zho.m3u", text)])
        urls = [item.url for item in candidates]
        self.assertIn("https://cdn.example/cctv1.m3u8", urls)
        self.assertIn("https://cdn.example/cgtn.m3u8", urls)
        self.assertNotIn("http://127.0.0.1:9999/fake.mp4", urls)
        self.assertNotIn("http://localhost:9999/demo.mp4", urls)
        self.assertNotIn("https://cdn.example/test.m3u8", urls)
        self.assertNotIn("https://cdn.example/cctv1-alt.m3u8", urls)

    def test_write_playlist_atomic_leaves_no_temp_file(self) -> None:
        with tempfile.TemporaryDirectory(prefix="freetv-iptv-atomic-") as temporary:
            path = Path(temporary) / "iptv" / "live.m3u"
            channels = [
                IptvChannel(title="CCTV-1 综合", tvg_name="CCTV-1", group="央视", url="https://cdn.example/1.m3u8"),
                IptvChannel(title="CGTN", tvg_name="CGTN", group="新闻", url="https://cdn.example/2.m3u8"),
            ]
            write_playlist_atomic(path, channels)
            self.assertTrue(path.exists())
            self.assertEqual(sorted(item.name for item in path.parent.iterdir()), ["live.m3u"])
            content = path.read_text(encoding="utf-8")
            self.assertIn('#EXTINF:-1 tvg-name="CCTV-1" group-title="央视",CCTV-1 综合', content)
            self.assertIn("https://cdn.example/2.m3u8", content)


class IptvSyncFlowTests(unittest.TestCase):
    def test_sync_filters_dead_links_and_atomically_writes_playable_channels(self) -> None:
        with tempfile.TemporaryDirectory(prefix="freetv-iptv-sync-") as temporary:
            output = Path(temporary) / "live.m3u"
            source_text = playlist(
                ("CCTV-1 综合", "https://cdn.example/dead.m3u8"),
                ("CCTV-2 财经", "https://cdn.example/cctv2.m3u8"),
                ("CGTN Documentary", "https://cdn.example/cgtn.m3u8"),
                ("本地假台", "http://127.0.0.1/fake.mp4"),
                ("CCTV-13 新闻", "https://cdn.example/cctv13.m3u8"),
            )

            def fake_probe(url: str, timeout: float) -> ProbeResult:
                if url.endswith("dead.m3u8"):
                    return ProbeResult(url, False, 403, (), "HTTP 403")
                return ProbeResult(url, True, 200, ("video", "audio"), "")

            result = sync_iptv(
                output, source_urls=["https://iptv-org.github.io/iptv/languages/zho.m3u"],
                max_channels=2, timeout=1, workers=2, batch_size=4,
                fetch_fn=lambda url, timeout: source_text, probe_fn=fake_probe,
            )
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["count"], 2)
            self.assertEqual(result["probed"], 3)
            self.assertEqual(result["failed"], 1)
            self.assertEqual(result["channels"][0]["stream"], "hls")
            self.assertEqual(result["sources"][0]["channels"], 5)
            content = output.read_text(encoding="utf-8")
            self.assertIn("CCTV-13 新闻", content)
            self.assertIn("CGTN", content)
            self.assertNotIn("dead.m3u8", content)
            self.assertNotIn("127.0.0.1", content)
            self.assertEqual([item.name for item in output.parent.iterdir()], ["live.m3u"])

    def test_sync_degrades_when_one_source_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="freetv-iptv-degrade-") as temporary:
            output = Path(temporary) / "live.m3u"

            def fake_fetch(url: str, timeout: float) -> str:
                if "bad" in url:
                    raise OSError("network down")
                return playlist(("CCTV-1 综合", "https://cdn.example/1.m3u8"))

            result = sync_iptv(
                output, source_urls=["https://bad.example/x.m3u", "https://good.example/x.m3u"],
                max_channels=5, timeout=1,
                fetch_fn=fake_fetch,
                probe_fn=lambda url, timeout: ProbeResult(url, True, 200, ("video",), ""),
            )
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["count"], 1)
            self.assertEqual([item["ok"] for item in result["sources"]], [False, True])

    def test_no_sources_or_no_playable_channels_preserves_existing_playlist(self) -> None:
        with tempfile.TemporaryDirectory(prefix="freetv-iptv-fail-") as temporary:
            output = Path(temporary) / "live.m3u"
            output.write_text("#EXTM3U\n# existing\n", encoding="utf-8")

            no_source = sync_iptv(
                output, source_urls=["https://bad.example/x.m3u"], max_channels=2, timeout=1,
                fetch_fn=lambda url, timeout: (_ for _ in ()).throw(OSError("offline")),
            )
            self.assertFalse(no_source["ok"])
            self.assertEqual(no_source["error"]["code"], "NO_SOURCE")
            self.assertEqual(output.read_text(encoding="utf-8"), "#EXTM3U\n# existing\n")

            no_playable = sync_iptv(
                output, source_urls=["https://good.example/x.m3u"], max_channels=2, timeout=1,
                fetch_fn=lambda url, timeout: playlist(("CCTV-1 综合", "https://cdn.example/1.m3u8")),
                probe_fn=lambda url, timeout: ProbeResult(url, False, 0, (), "timeout"),
            )
            self.assertFalse(no_playable["ok"])
            self.assertEqual(no_playable["error"]["code"], "NO_PLAYABLE_CHANNELS")
            self.assertEqual(output.read_text(encoding="utf-8"), "#EXTM3U\n# existing\n")
            self.assertEqual([item.name for item in output.parent.iterdir()], ["live.m3u"])

    def test_invalid_bounds_raise_value_error(self) -> None:
        with self.assertRaises(ValueError):
            sync_iptv(Path("unused.m3u"), max_channels=0)
        with self.assertRaises(ValueError):
            sync_iptv(Path("unused.m3u"), timeout=0)


if __name__ == "__main__":
    unittest.main()


class IptvLatencyRankingTests(unittest.TestCase):
    @staticmethod
    def probe(url: str, timeout: float) -> ProbeResult:
        elapsed = {"https://cdn.example/fast.m3u8": 120.0, "https://cdn.example/mid.m3u8": 900.0}
        if "slow" in url:
            return ProbeResult(url, True, 200, ("video", "audio"), "", elapsed_ms=6000.0)
        if "dead" in url:
            return ProbeResult(url, False, 403, (), "HTTP 403", elapsed_ms=50.0)
        return ProbeResult(url, True, 200, ("video", "audio"), "", elapsed_ms=elapsed[url])

    def source_text(self) -> str:
        return playlist(
            ("慢速频道", "https://cdn.example/slow.m3u8"),
            ("死链频道", "https://cdn.example/dead.m3u8"),
            ("快速频道", "https://cdn.example/fast.m3u8"),
            ("中速频道", "https://cdn.example/mid.m3u8"),
        )

    def test_sync_sorts_by_probe_latency_and_filters_slow_sources(self) -> None:
        with tempfile.TemporaryDirectory(prefix="freetv-iptv-latency-") as temporary:
            output = Path(temporary) / "live.m3u"
            result = sync_iptv(
                output, source_urls=["https://iptv-org.github.io/iptv/languages/zho.m3u"],
                max_channels=2, timeout=1, workers=2, batch_size=4, max_probe_ms=4000.0,
                fetch_fn=lambda url, timeout: self.source_text(),
                probe_fn=self.probe,
            )
            self.assertTrue(result["ok"], result)
            self.assertEqual([item["title"] for item in result["channels"]], ["快速频道", "中速频道"])
            self.assertEqual(result["channels"][0]["probe_ms"], 120)
            self.assertEqual(result["channels"][0]["latency_ms"], 120)
            content = output.read_text(encoding="utf-8")
            fast_index = content.index("快速频道")
            mid_index = content.index("中速频道")
            self.assertLess(fast_index, mid_index, "playlist must be sorted fastest first")
            self.assertIn('probe-ms="120"', content)
            self.assertNotIn("慢速频道", content)

    def test_slow_sources_are_backfill_when_fast_channels_are_scarce(self) -> None:
        with tempfile.TemporaryDirectory(prefix="freetv-iptv-backfill-") as temporary:
            output = Path(temporary) / "live.m3u"

            def slow_probe(url: str, timeout: float) -> ProbeResult:
                elapsed = {"https://cdn.example/slow.m3u8": 8000.0, "https://cdn.example/mid.m3u8": 6000.0}
                return ProbeResult(url, True, 200, ("video",), "", elapsed_ms=elapsed[url])

            result = sync_iptv(
                output, source_urls=["https://iptv-org.github.io/iptv/languages/zho.m3u"],
                max_channels=2, timeout=1, workers=2, batch_size=4, max_probe_ms=4000.0,
                fetch_fn=lambda url, timeout: self.source_text(),
                probe_fn=slow_probe,
            )
            self.assertTrue(result["ok"], result)
            self.assertEqual([item["title"] for item in result["channels"]], ["中速频道", "慢速频道"])

    def test_probe_ms_env_override_marks_default_threshold(self) -> None:
        with mock.patch.dict(os.environ, {iptv_sync.MAX_PROBE_MS_ENV: "500"}):
            self.assertEqual(iptv_sync.max_probe_ms_from_env(), 500.0)
        with mock.patch.dict(os.environ, {iptv_sync.MAX_PROBE_MS_ENV: "bogus"}):
            self.assertEqual(iptv_sync.max_probe_ms_from_env(), iptv_sync.DEFAULT_MAX_PROBE_MS)

    def test_probe_channel_measures_elapsed_ms(self) -> None:
        result = probe_channel(
            "https://cdn.example/news.m3u8", 2,
            http_probe=lambda url, timeout: (200, "application/vnd.apple.mpegurl", ""),
            ffprobe=lambda url, timeout: (("video", "audio"), ""),
        )
        self.assertTrue(result.ok)
        self.assertGreaterEqual(result.elapsed_ms, 0.0)

    def test_write_playlist_omits_probe_ms_when_unknown(self) -> None:
        with tempfile.TemporaryDirectory(prefix="freetv-iptv-noprobe-") as temporary:
            path = Path(temporary) / "live.m3u"
            write_playlist_atomic(path, [
                IptvChannel(title="CCTV-1", tvg_name="CCTV-1", group="央视", url="https://cdn.example/1.m3u8"),
            ])
            self.assertNotIn("probe-ms", path.read_text(encoding="utf-8"))
