from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from freetv.iptv_sync import (
    HEALTH_DEAD,
    HEALTH_DEGRADED,
    HEALTH_HEALTHY,
    IptvChannel,
    ProbeResult,
    check_channels_health,
    empty_health_cache,
    healthy_channels_from_cache,
    load_health_cache,
    save_health_cache,
    sync_iptv,
)


def channel(url: str, title: str = "Channel", score: int = 0) -> IptvChannel:
    return IptvChannel(title=title, tvg_name=title, group="测试", url=url, source="test", score=score)


def ok(url: str, ms: float = 50.0) -> ProbeResult:
    return ProbeResult(url=url, ok=True, http_status=200, media_types=("video",), elapsed_ms=ms)


def fail(url: str, error: str = "timeout") -> ProbeResult:
    return ProbeResult(url=url, ok=False, error=error)


class IptvHealthCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-iptv-health-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.cache_path = self.root / "state" / "iptv-health.json"

    def test_cache_round_trip_normalizes_records_and_creates_parent(self) -> None:
        cache = empty_health_cache()
        cache["updated_at"] = 123.0
        cache["channels"]["http://example.test/live"] = {
            "title": "示例台", "status": HEALTH_HEALTHY, "consecutive_failures": 0,
            "avg_latency_ms": 80.5, "latency_ms": 81.0, "quarantined": False,
            "last_ok": 122.0, "media_types": ["video"],
        }
        save_health_cache(self.cache_path, cache)
        loaded = load_health_cache(self.cache_path)
        self.assertEqual(loaded["updated_at"], 123.0)
        record = loaded["channels"]["http://example.test/live"]
        self.assertEqual(record["title"], "示例台")
        self.assertEqual(record["status"], HEALTH_HEALTHY)
        self.assertEqual(record["avg_latency_ms"], 80.5)
        self.assertEqual(record["media_types"], ["video"])

        self.cache_path.write_text("{not json", encoding="utf-8")
        self.assertEqual(load_health_cache(self.cache_path), empty_health_cache())
        self.assertEqual(load_health_cache(self.root / "missing.json"), empty_health_cache())

    def test_check_channels_health_tracks_latency_and_quarantines_then_recovers(self) -> None:
        channels = [channel("http://a.test/live", "A"), channel("http://b.test/live", "B")]
        state = {"a_ok": True, "b_ok": False}

        def probe(url: str, timeout: float) -> ProbeResult:
            if url == "http://a.test/live":
                return ok(url, 40.0) if state["a_ok"] else fail(url, "http 503")
            return ok(url, 150.0) if state["b_ok"] else fail(url, "connection refused")

        first = check_channels_health(
            channels, self.cache_path, probe_fn=probe, failure_threshold=2, now=1000.0,
        )
        self.assertEqual(first["checked"], 2)
        self.assertEqual(first["healthy"], 1)
        self.assertEqual(first["degraded"], 1)
        self.assertEqual(first["dead"], 0)
        by_url = {record["url"]: record for record in first["channels"]}
        self.assertEqual(by_url["http://a.test/live"]["avg_latency_ms"], 40.0)
        self.assertEqual(by_url["http://b.test/live"]["consecutive_failures"], 1)
        self.assertEqual(by_url["http://b.test/live"]["last_error"], "connection refused")

        second = check_channels_health(
            channels, self.cache_path, probe_fn=probe, failure_threshold=2, now=1010.0,
        )
        by_url = {record["url"]: record for record in second["channels"]}
        self.assertEqual(by_url["http://b.test/live"]["status"], HEALTH_DEAD)
        self.assertTrue(by_url["http://b.test/live"]["quarantined"])
        self.assertEqual(second["quarantined"], 1)

        cached = load_health_cache(self.cache_path)
        self.assertEqual(cached["updated_at"], 1010.0)
        healthy_urls = [item.url for item in healthy_channels_from_cache(cached)]
        self.assertEqual(healthy_urls, ["http://a.test/live"])

        state["b_ok"] = True
        third = check_channels_health(
            channels, self.cache_path, probe_fn=probe, failure_threshold=2, now=1020.0,
        )
        by_url = {record["url"]: record for record in third["channels"]}
        b_record = by_url["http://b.test/live"]
        self.assertEqual(b_record["status"], HEALTH_HEALTHY)
        self.assertFalse(b_record["quarantined"])
        self.assertEqual(b_record["consecutive_failures"], 0)
        self.assertEqual(b_record["avg_latency_ms"], 150.0)
        self.assertEqual(
            [item.url for item in healthy_channels_from_cache(load_health_cache(self.cache_path))],
            ["http://a.test/live", "http://b.test/live"],
        )

    def test_only_due_skips_fresh_channels_and_slow_sources_degrade(self) -> None:
        url = "http://slow.test/live"
        calls = 0

        def probe(_url: str, _timeout: float) -> ProbeResult:
            nonlocal calls
            calls += 1
            return ok(_url, 500.0)

        skipped = check_channels_health(
            [channel(url)], self.cache_path, probe_fn=probe, now=2000.0, max_probe_ms=400.0,
        )
        self.assertEqual(skipped["channels"][0]["status"], HEALTH_DEGRADED)
        again = check_channels_health(
            [channel(url)], self.cache_path, probe_fn=probe, now=2050.0,
            only_due=True, min_interval=120.0, max_probe_ms=400.0,
        )
        self.assertEqual(again["checked"], 0)
        self.assertEqual(again["skipped"], 1)
        self.assertEqual(calls, 1)
        due = check_channels_health(
            [channel(url)], self.cache_path, probe_fn=probe, now=2200.0,
            only_due=True, min_interval=120.0, max_probe_ms=400.0,
        )
        self.assertEqual(due["checked"], 1)
        self.assertEqual(calls, 2)

    def test_healthy_channels_sorted_by_average_latency_without_dead_sources(self) -> None:
        cache = empty_health_cache()
        records = cache["channels"]
        records["http://slow.test/live"] = {
            "title": "慢", "status": HEALTH_HEALTHY, "avg_latency_ms": 300.0, "score": 10,
        }
        records["http://fast.test/live"] = {
            "title": "快", "status": HEALTH_HEALTHY, "avg_latency_ms": 40.0, "score": 1,
        }
        records["http://mid.test/live"] = {
            "title": "中", "status": HEALTH_HEALTHY, "avg_latency_ms": 90.0, "score": 5,
        }
        records["http://dead.test/live"] = {
            "title": "挂", "status": HEALTH_DEAD, "avg_latency_ms": 1.0, "quarantined": True,
        }
        ordered = healthy_channels_from_cache(cache)
        self.assertEqual(
            [item.title for item in ordered], ["快", "中", "慢"],
        )
        self.assertEqual([item.title for item in healthy_channels_from_cache(cache, max_channels=2)], ["快", "中"])


class IptvHealthSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-iptv-sync-health-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / "live.m3u"
        self.cache_path = self.root / "iptv-health.json"
        self.playlist = (
            "#EXTM3U\n"
            "#EXTINF:-1 group-title=\"新闻\",Alpha\nhttp://alpha.test/live.m3u8\n"
            "#EXTINF:-1 group-title=\"新闻\",Beta\nhttp://beta.test/live.m3u8\n"
        )

    def test_upstream_failure_falls_back_to_cached_healthy_channels(self) -> None:
        cache = empty_health_cache()
        cache["channels"] = {
            "http://slow-cached.test/live.m3u8": {
                "title": "缓存慢台", "status": HEALTH_HEALTHY, "avg_latency_ms": 250.0,
                "quarantined": False, "group": "缓存",
            },
            "http://fast-cached.test/live.m3u8": {
                "title": "缓存快台", "status": HEALTH_HEALTHY, "avg_latency_ms": 35.0,
                "quarantined": False, "group": "缓存",
            },
            "http://dead-cached.test/live.m3u8": {
                "title": "缓存坏台", "status": HEALTH_DEAD, "avg_latency_ms": 10.0,
                "quarantined": True, "group": "缓存",
            },
        }
        save_health_cache(self.cache_path, cache)

        def broken_fetch(_url: str, _timeout: float) -> str:
            raise OSError("upstream timeout")

        result = sync_iptv(
            self.output, source_urls=["http://upstream.test/list.m3u"],
            max_channels=2, fetch_fn=broken_fetch, health_cache=self.cache_path,
        )
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["fallback"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(
            [item["url"] for item in result["channels"]],
            ["http://fast-cached.test/live.m3u8", "http://slow-cached.test/live.m3u8"],
        )
        self.assertTrue(all(item["cached"] for item in result["channels"]))
        written = self.output.read_text(encoding="utf-8")
        self.assertIn("http://fast-cached.test/live.m3u8", written)
        self.assertIn("http://slow-cached.test/live.m3u8", written)
        self.assertNotIn("dead-cached", written)

    def test_upstream_failure_without_healthy_cache_keeps_existing_playlist(self) -> None:
        self.output.write_text("#EXTM3U\n# existing\n", encoding="utf-8")

        def broken_fetch(_url: str, _timeout: float) -> str:
            raise OSError("upstream down")

        result = sync_iptv(
            self.output, source_urls=["http://upstream.test/list.m3u"],
            max_channels=2, fetch_fn=broken_fetch, health_cache=self.cache_path,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NO_SOURCE")
        self.assertEqual(self.output.read_text(encoding="utf-8"), "#EXTM3U\n# existing\n")
        self.assertFalse(self.cache_path.exists())

    def test_health_check_persists_failures_and_recovery_across_syncs(self) -> None:
        probe_state = {"ok": False}

        def probe(url: str, _timeout: float) -> ProbeResult:
            return ok(url, 60.0) if probe_state["ok"] else fail(url, "timeout")

        def fetch(_url: str, _timeout: float) -> str:
            return self.playlist

        first = sync_iptv(
            self.output, source_urls=["http://upstream.test/list.m3u"],
            max_channels=1, fetch_fn=fetch, probe_fn=probe,
            health_cache=self.cache_path, health_check=True, failure_threshold=2,
        )
        self.assertFalse(first["ok"])
        self.assertEqual(first["error"]["code"], "NO_PLAYABLE_CHANNELS")
        cached = load_health_cache(self.cache_path)["channels"]
        self.assertEqual(cached["http://alpha.test/live.m3u8"]["consecutive_failures"], 1)
        self.assertEqual(cached["http://alpha.test/live.m3u8"]["status"], HEALTH_DEGRADED)

        second = sync_iptv(
            self.output, source_urls=["http://upstream.test/list.m3u"],
            max_channels=1, fetch_fn=fetch, probe_fn=probe,
            health_cache=self.cache_path, health_check=True, failure_threshold=2,
        )
        self.assertFalse(second["ok"])
        cached = load_health_cache(self.cache_path)["channels"]
        self.assertTrue(cached["http://alpha.test/live.m3u8"]["quarantined"])
        self.assertEqual(cached["http://alpha.test/live.m3u8"]["consecutive_failures"], 2)

        probe_state["ok"] = True
        recovered = sync_iptv(
            self.output, source_urls=["http://upstream.test/list.m3u"],
            max_channels=1, fetch_fn=fetch, probe_fn=probe,
            health_cache=self.cache_path, health_check=True, failure_threshold=2,
        )
        self.assertTrue(recovered["ok"], recovered)
        self.assertEqual(recovered["count"], 1)
        record = load_health_cache(self.cache_path)["channels"]["http://alpha.test/live.m3u8"]
        self.assertFalse(record["quarantined"])
        self.assertEqual(record["status"], HEALTH_HEALTHY)
        self.assertEqual(record["consecutive_failures"], 0)
        self.assertIn("alpha.test", self.output.read_text(encoding="utf-8"))

    def test_cli_passes_health_check_and_cache_path(self) -> None:
        from freetv import cli

        cache_path = self.root / "custom-health.json"
        with mock.patch("freetv.iptv_sync.sync_iptv", return_value={"ok": True, "count": 0}) as patched:
            code = cli.main([
                "--iptv-dir", str(self.root),
                "iptv-sync", "--health-check", "--cache-path", str(cache_path),
                "--output", str(self.output),
            ])
        self.assertEqual(code, 0)
        self.assertTrue(patched.call_args.kwargs["health_check"])
        self.assertEqual(Path(patched.call_args.kwargs["health_cache"]), cache_path)
        self.assertEqual(Path(patched.call_args.args[0]), self.output)


if __name__ == "__main__":
    unittest.main()
