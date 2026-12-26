from __future__ import annotations

import json
import time
import unittest
from urllib.parse import parse_qs, urlsplit

from freetv.jellyfin import JellyfinClient, JellyfinUnavailable
from freetv.media_controls import MediaControls, seconds_to_kodi_time
from freetv.transport import TransportError
from tests.fake_jellyfin import FakeJellyfinServer
from tests.kodi_fake import FakeKodiServer

TEST_API_KEY = "synthetic-p1b-jellyfin-key"  # gitleaks:allow

MEDIA_SOURCES_ITEM = {
    "Id": "jf-multi",
    "Name": "多音轨影片",
    "ProductionYear": 2023,
    "Type": "Movie",
    "MediaType": "Video",
    "MediaSources": [
        {
            "Id": "source-1",
            "MediaStreams": [
                {"Index": 0, "Type": "Video", "Codec": "h264", "DisplayTitle": "1080p H264"},
                {"Index": 1, "Type": "Audio", "Language": "eng", "Codec": "aac", "Name": "English 5.1", "Channels": 6, "IsDefault": True},
                {"Index": 2, "Type": "Subtitle", "Language": "chi", "Codec": "srt", "DisplayTitle": "简体中文", "IsDefault": True, "IsForced": False},
                {"Index": 3, "Type": "Subtitle", "Language": "eng", "Codec": "ass", "Name": "English ASS", "IsForced": True},
                {"Index": "bad", "Type": "Audio", "Codec": "mp3"},
            ],
        }
    ],
}


class JellyfinBrowsingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = FakeJellyfinServer(TEST_API_KEY)
        self.addCleanup(self.server.close)
        self.client = JellyfinClient(self.server.url, TEST_API_KEY, "demo-user", timeout=2)

    def test_browse_library_paginates_filters_and_redacts(self) -> None:
        first = self.client.browse_library(limit=1, start_index=0)
        self.assertEqual(first["total_count"], 3)
        self.assertEqual(first["start_index"], 0)
        self.assertEqual(first["limit"], 1)
        self.assertEqual([item["item_id"] for item in first["items"]], ["jf-movie-1"])
        self.assertNotIn("location", first["items"][0])
        serialized = json.dumps(first, ensure_ascii=False)
        self.assertNotIn(TEST_API_KEY, serialized)
        self.assertNotIn("api_key", serialized)

        second = self.client.browse_library(limit=1, start_index=1)
        self.assertEqual(second["total_count"], 3)
        self.assertEqual([item["item_id"] for item in second["items"]], ["jf-movie-2"])
        past_end = self.client.browse_library(limit=5, start_index=10)
        self.assertEqual(past_end["items"], [])
        self.assertEqual(past_end["total_count"], 3)
        self.assertEqual(past_end["start_index"], 10)

        audio = self.client.browse_library(media_type="audio")
        self.assertEqual([item["media_type"] for item in audio["items"]], ["audio"])
        self.assertEqual(audio["total_count"], 1)

        searched = self.client.browse_library(search="幕后")
        self.assertEqual([item["item_id"] for item in searched["items"]], ["jf-movie-2"])
        self.assertEqual(searched["total_count"], 1)

        requests = self.server.state.requests
        paged = [req for req in requests if req["query"].get("Limit") == ["1"]]
        self.assertTrue(any(req["query"].get("StartIndex") == ["1"] for req in paged))
        audio_requests = [
            req for req in requests
            if req["query"].get("IncludeItemTypes") == ["Audio"]
        ]
        self.assertTrue(audio_requests)
        self.assertTrue(all(req["authorized"] for req in requests))

    def test_browse_library_validates_arguments(self) -> None:
        with self.assertRaises(ValueError):
            self.client.browse_library(limit=0)
        with self.assertRaises(ValueError):
            self.client.browse_library(limit=101)
        with self.assertRaises(ValueError):
            self.client.browse_library(limit=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            self.client.browse_library(start_index=-1)
        with self.assertRaises(ValueError):
            self.client.browse_library(media_type="playlist")

    def test_get_media_streams_parses_audio_and_subtitle_tracks(self) -> None:
        structured = FakeJellyfinServer(TEST_API_KEY, items=[MEDIA_SOURCES_ITEM])
        self.addCleanup(structured.close)
        client = JellyfinClient(structured.url, TEST_API_KEY, "demo-user", timeout=2)
        streams = client.get_media_streams("jf-multi")
        self.assertEqual(streams["item_id"], "jf-multi")
        self.assertEqual([stream["index"] for stream in streams["audio_streams"]], [1])
        audio = streams["audio_streams"][0]
        self.assertEqual(audio["type"], "Audio")
        self.assertEqual(audio["language"], "eng")
        self.assertEqual(audio["codec"], "aac")
        self.assertEqual(audio["name"], "English 5.1")
        self.assertEqual(audio["display_title"], "English 5.1")
        self.assertEqual(audio["channels"], 6)
        self.assertTrue(audio["is_default"])

        self.assertEqual([stream["index"] for stream in streams["subtitle_streams"]], [2, 3])
        chinese, english = streams["subtitle_streams"]
        self.assertEqual(chinese["type"], "Subtitle")
        self.assertEqual(chinese["display_title"], "简体中文")
        self.assertEqual(chinese["codec"], "srt")
        self.assertEqual(chinese["language"], "chi")
        self.assertTrue(chinese["is_default"])
        self.assertFalse(chinese["is_forced"])
        self.assertEqual(english["name"], "English ASS")
        self.assertTrue(english["is_forced"])
        self.assertEqual(streams["streams"], [audio, chinese, english])
        self.assertNotIn(TEST_API_KEY, json.dumps(streams, ensure_ascii=False))

        self.assertEqual(
            structured.state.requests[-1]["query"].get("Fields"), ["MediaSources,MediaStreams"],
        )
        with self.assertRaises(ValueError):
            client.get_media_streams("  ")

    def test_build_stream_url_with_optional_tracks_and_redacted_errors(self) -> None:
        plain = self.client.build_stream_url("jf-movie-1")
        self.assertIn("/Videos/jf-movie-1/stream?", plain)
        plain_query = parse_qs(urlsplit(plain).query)
        self.assertEqual(plain_query["static"], ["true"])
        self.assertEqual(plain_query["api_key"], [TEST_API_KEY])
        self.assertNotIn("AudioStreamIndex", plain_query)
        self.assertNotIn("SubtitleStreamIndex", plain_query)

        selected = self.client.build_stream_url(
            "jf-multi", audio_stream_index=1, subtitle_stream_index=2,
        )
        query = parse_qs(urlsplit(selected).query)
        self.assertEqual(query["static"], ["true"])
        self.assertEqual(query["AudioStreamIndex"], ["1"])
        self.assertEqual(query["SubtitleStreamIndex"], ["2"])
        self.assertEqual(query["api_key"], [TEST_API_KEY])

        audio = self.client.build_stream_url("jf-audio-1", "audio", audio_stream_index=0)
        self.assertIn("/Audio/jf-audio-1/stream?", audio)
        self.assertEqual(parse_qs(urlsplit(audio).query)["AudioStreamIndex"], ["0"])

        disabled = self.client.build_stream_url("jf-multi", subtitle_stream_index=-1)
        self.assertEqual(parse_qs(urlsplit(disabled).query)["SubtitleStreamIndex"], ["-1"])

        for kwargs in (
            {"audio_stream_index": -2},
            {"subtitle_stream_index": "1"},
            {"audio_stream_index": True},
        ):
            with self.assertRaises(ValueError):
                self.client.build_stream_url("jf-multi", **kwargs)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            self.client.build_stream_url("   ")

        self.server.state.fail_status = 500
        with self.assertRaises(JellyfinUnavailable) as context:
            self.client.browse_library()
        self.assertNotIn(TEST_API_KEY, str(context.exception))
        with self.assertRaises(JellyfinUnavailable) as context:
            self.client.get_media_streams("jf-movie-1")
        self.assertNotIn(TEST_API_KEY, str(context.exception))

    def test_unconfigured_or_unreachable_errors_stay_redacted(self) -> None:
        client = JellyfinClient("http://127.0.0.1:1", TEST_API_KEY, timeout=0.2)
        with self.assertRaises(JellyfinUnavailable) as context:
            client.browse_library()
        self.assertNotIn(TEST_API_KEY, str(context.exception))
        with self.assertRaises(JellyfinUnavailable):
            JellyfinClient("", TEST_API_KEY).browse_library()


class MediaControlsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.kodi = FakeKodiServer()
        self.addCleanup(self.kodi.close)
        self.controls = MediaControls(self.kodi.url, timeout=2)
        self.kodi.kodi.playing = "http://kodi.test/movie.mkv"
        self.kodi.kodi.speed = 1
        self.kodi.kodi.started_at = time.monotonic() - 125.0

    def test_progress_and_state_report_position_and_streams(self) -> None:
        progress = self.controls.get_progress()
        self.assertEqual(progress["player_id"], 1)
        self.assertEqual(progress["duration_seconds"], 3600.0)
        self.assertAlmostEqual(progress["position_seconds"], 125.0, delta=2.0)
        self.assertAlmostEqual(progress["percentage"], 3.47, delta=0.1)
        self.assertEqual(progress["speed"], 1)
        self.assertEqual(progress["time"]["minutes"], progress["position_seconds"] // 60 % 60)

        state = self.controls.get_state()
        self.assertEqual(state["player_id"], 1)
        self.assertEqual(len(state["audio_streams"]), 2)
        self.assertEqual(len(state["subtitle_streams"]), 2)
        self.assertEqual(state["audio_streams"][1]["language"], "jpn")
        self.assertEqual(state["subtitle_streams"][1]["name"], "简体中文")
        self.assertEqual(state["subtitle_streams"][0]["index"], 0)

        audio = self.controls.get_audio_streams()
        self.assertEqual([stream["index"] for stream in audio], [0, 1])
        subtitles = self.controls.get_subtitles()
        self.assertEqual([stream["index"] for stream in subtitles], [0, 1])
        self.assertTrue(subtitles[0]["is_default"])

    def test_seek_audio_and_subtitle_rpc_round_trip(self) -> None:
        self.assertEqual(
            seconds_to_kodi_time(3661.5),
            {"hours": 1, "minutes": 1, "seconds": 1, "milliseconds": 500},
        )
        seeked = self.controls.seek(600.0)
        self.assertTrue(seeked["ok"])
        self.assertEqual(seeked["position_seconds"], 600.0)
        self.assertEqual(seeked["time"]["minutes"], 10)
        self.assertEqual(self.kodi.kodi.seeked_to, 600)
        self.assertAlmostEqual(self.controls.get_progress()["position_seconds"], 600.0, delta=2.0)

        switched = self.controls.set_audio_stream(1)
        self.assertEqual(switched["index"], 1)
        self.assertEqual(self.kodi.kodi.selected_audio_index, 1)

        subtitle = self.controls.set_subtitle(1)
        self.assertEqual(subtitle["index"], 1)
        self.assertEqual(self.kodi.kodi.selected_subtitle_index, 1)
        disabled = self.controls.set_subtitle(-1)
        self.assertEqual(disabled["index"], -1)
        self.assertEqual(self.kodi.kodi.selected_subtitle_index, -1)
        enabled = self.controls.set_subtitle(0, enable=True)
        self.assertTrue(enabled["ok"])

        for bad in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.controls.seek(bad)
        with self.assertRaises(ValueError):
            self.controls.set_audio_stream(-1)
        with self.assertRaises(ValueError):
            self.controls.set_audio_stream(True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            self.controls.set_subtitle(-2)
        with self.assertRaises(ValueError):
            self.controls.set_subtitle(0, enable="yes")  # type: ignore[arg-type]

        with self.assertRaises(TransportError):
            self.controls.set_audio_stream(9)
        with self.assertRaises(TransportError):
            self.controls.set_subtitle(9)

    def test_no_active_player_and_unreachable_kodi_raise_transport_error(self) -> None:
        self.kodi.kodi.playing = None
        with self.assertRaises(TransportError) as context:
            self.controls.get_progress()
        self.assertIn("no active player", str(context.exception))

        dead = MediaControls("http://127.0.0.1:1/jsonrpc", timeout=0.2)
        with self.assertRaises(TransportError):
            dead.get_progress(1)


if __name__ == "__main__":
    unittest.main()
