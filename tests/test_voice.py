from __future__ import annotations

import base64
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from http.client import HTTPConnection
from pathlib import Path
from unittest import mock

from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.linux import LinuxDeviceTransport
from freetv.linux_planner import LinuxScriptedPlanner
from freetv.manifest import ToolManifest
from freetv.session import Stage0Session
from freetv.voice import (
    MAX_WAV_BYTES,
    AsrConfig,
    TtsConfig,
    VoiceError,
    VoicePipeline,
    safe_artifact_name,
    synthesize_speech,
    validate_wav,
)
from freetv.web import WebRemote, make_server
from tests.helpers import REQUIRED_AUDIT_FIELDS
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]
LINUX_MANIFEST = ROOT / "freetv" / "manifest.linux.json"
FAKE_ASR = ROOT / "tests" / "fake_asr.py"

TTS_STDIN_SCRIPT = """#!/usr/bin/env python3
import io, sys, wave
args = sys.argv[1:]
out = None
for index, arg in enumerate(args):
    if arg == "-w" and index + 1 < len(args):
        out = args[index + 1]
if out is None:
    out = args[0]
text = sys.stdin.read()
frames = 800 * max(1, min(len(text), 10))
buffer = io.BytesIO()
with wave.open(buffer, "wb") as handle:
    handle.setnchannels(1)
    handle.setsampwidth(2)
    handle.setframerate(8000)
    handle.writeframes(b"\\x00\\x00" * frames)
with open(out, "wb") as handle:
    handle.write(buffer.getvalue())
"""

TTS_ARG_SCRIPT = """#!/usr/bin/env python3
import io, sys, wave
if len(sys.argv) != 3 or not sys.argv[2]:
    sys.exit(3)
out, text = sys.argv[1], sys.argv[2]
buffer = io.BytesIO()
with wave.open(buffer, "wb") as handle:
    handle.setnchannels(1)
    handle.setsampwidth(2)
    handle.setframerate(8000)
    handle.writeframes(b"\\x00\\x00" * (400 * len(text)))
with open(out, "wb") as handle:
    handle.write(buffer.getvalue())
"""


def make_wav(duration_s: float = 0.2, sample_rate: int = 16000, channels: int = 1) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        frames = max(1, int(sample_rate * duration_s))
        handle.writeframes(b"\x00\x00" * frames * channels)
    return buffer.getvalue()


class VoiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="freetv-voice-test-")
        self.root = Path(self.temporary.name)
        self.state_dir = self.root / "state"
        self.media_dir = self.root / "media"
        self.media_dir.mkdir(parents=True)
        (self.media_dir / "流浪地球.mp4").write_bytes(b"synthetic local media")
        self.kodi = FakeKodiServer()
        self.transport = LinuxDeviceTransport(
            self.kodi.url,
            media_dirs=[self.media_dir],
            state_dir=self.state_dir,
            tts=TtsConfig(backend="none"),
        )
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


class WavValidationTests(unittest.TestCase):
    def test_valid_mono_and_stereo_wav(self) -> None:
        info = validate_wav(make_wav(0.25, 16000, 1))
        self.assertEqual(info.sample_rate, 16000)
        self.assertEqual(info.channels, 1)
        self.assertEqual(info.bits_per_sample, 16)
        self.assertAlmostEqual(info.duration_s, 0.25, places=2)
        stereo = validate_wav(make_wav(0.1, 8000, 2))
        self.assertEqual(stereo.channels, 2)

    def test_invalid_payloads_are_rejected(self) -> None:
        for payload in [b"", b"not a wav", b"RIFF\x00\x00\x00\x00WAVE"]:
            with self.assertRaises(VoiceError) as context:
                validate_wav(payload)
            self.assertEqual(context.exception.code, "INVALID_ARGUMENT")
        with self.assertRaises(VoiceError):
            validate_wav(make_wav(0.2), max_bytes=64)
        with self.assertRaises(VoiceError):
            validate_wav(make_wav(2.0), max_seconds=1.0)


class AsrVoicePipelineTests(VoiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.session = Stage0Session(self.gateway, self.state_dir, planner=LinuxScriptedPlanner())
        self.addCleanup(self.session.close)
        self.asr_command = shlex.join([sys.executable, str(FAKE_ASR)])
        self.wav = make_wav(0.3)

    def test_command_asr_runs_session_with_voice_source_and_plays_media(self) -> None:
        pipeline = VoicePipeline(
            self.session, AsrConfig(backend="command", command=self.asr_command), work_dir=self.root / "work"
        )
        with mock.patch.dict(os.environ, {"FREETV_FAKE_ASR_TEXT": "小飞，播放 流浪地球"}):
            result = pipeline.run(self.wav, session_id="voice-turn")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["transcript"], "小飞，播放 流浪地球")
        self.assertEqual(result["voice"]["backend"], "command")
        self.assertAlmostEqual(result["voice"]["duration_s"], 0.3, places=2)
        self.assertEqual(result["response"], "已在 Kodi 播放流浪地球")
        self.assertTrue((self.kodi.kodi.playing or "").endswith("流浪地球.mp4"))

        events = self.audit_records()
        received = [event for event in events if event["event"] == "input.received"]
        self.assertTrue(received, events)
        self.assertEqual(received[-1]["args_redacted"]["source"], "voice")
        created = [event for event in events if event["event"] == "session.created"]
        self.assertEqual(created[-1]["args_redacted"]["source"], "voice")
        self.assertEqual(list((self.root / "work").glob("*.wav")), [])

    def test_transcribe_only_does_not_touch_kodi(self) -> None:
        pipeline = VoicePipeline(
            self.session, AsrConfig(backend="command", command=self.asr_command), work_dir=self.root / "work"
        )
        with mock.patch.dict(os.environ, {"FREETV_FAKE_ASR_TEXT": "小飞，打开 Kodi"}):
            transcription = pipeline.transcribe(self.wav)
        self.assertEqual(transcription["transcript"], "小飞，打开 Kodi")
        self.assertEqual(transcription["sample_rate"], 16000)
        self.assertIsNone(self.kodi.kodi.playing)

    def test_asr_errors_are_structured(self) -> None:
        pipeline = VoicePipeline(self.session, AsrConfig(backend="none"), work_dir=self.root / "work")
        with self.assertRaises(VoiceError) as disabled:
            pipeline.transcribe(self.wav)
        self.assertEqual(disabled.exception.code, "UNAVAILABLE")

        missing = VoicePipeline(self.session, AsrConfig(backend="command", command=""), work_dir=self.root / "work")
        with self.assertRaises(VoiceError) as unconfigured:
            missing.transcribe(self.wav)
        self.assertEqual(unconfigured.exception.code, "UNAVAILABLE")

        failing = VoicePipeline(
            self.session,
            AsrConfig(backend="command", command=shlex.join([sys.executable, "-c", "import sys; sys.exit(3)"])),
            work_dir=self.root / "work",
        )
        with self.assertRaises(VoiceError) as failed:
            failing.transcribe(self.wav)
        self.assertEqual(failed.exception.code, "UNAVAILABLE")

        empty = VoicePipeline(
            self.session,
            AsrConfig(backend="command", command=shlex.join([sys.executable, "-c", "pass"])),
            work_dir=self.root / "work",
        )
        with self.assertRaises(VoiceError) as blank:
            empty.transcribe(self.wav)
        self.assertEqual(blank.exception.code, "UNAVAILABLE")

        slow = VoicePipeline(
            self.session,
            AsrConfig(backend="command", command=shlex.join([sys.executable, "-c", "import time; time.sleep(1)"]), timeout_s=0.1),
            work_dir=self.root / "work",
        )
        with self.assertRaises(VoiceError) as timed_out:
            slow.transcribe(self.wav)
        self.assertEqual(timed_out.exception.code, "TIMEOUT")

        with self.assertRaises(VoiceError) as invalid:
            pipeline.transcribe(b"not a wav")
        self.assertEqual(invalid.exception.code, "INVALID_ARGUMENT")

    def test_auto_backend_uses_configured_command(self) -> None:
        pipeline = VoicePipeline(
            self.session, AsrConfig(backend="auto", command=self.asr_command), work_dir=self.root / "work"
        )
        transcription = pipeline.transcribe(self.wav)
        self.assertEqual(transcription["transcript"], "小飞，打开 Kodi")
        self.assertEqual(transcription["backend"], "command")


class TtsTests(VoiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.tts_stdin = self.root / "tts_stdin.py"
        self.tts_stdin.write_text(TTS_STDIN_SCRIPT, encoding="utf-8")
        self.tts_stdin.chmod(0o755)
        self.tts_arg = self.root / "tts_arg.py"
        self.tts_arg.write_text(TTS_ARG_SCRIPT, encoding="utf-8")
        self.tts_arg.chmod(0o755)

    def command_template(self, script: Path) -> str:
        return shlex.join([sys.executable, str(script), "{out}"])

    def test_command_tts_synthesizes_wav_and_records_feedback_audit(self) -> None:
        self.transport.tts = TtsConfig(
            backend="command", command=self.command_template(self.tts_stdin), play=False
        )
        result = self.gateway.call(
            "ui.notify", {"text": "已在 Kodi 播放流浪地球", "speak": True}, call_id="tts-ok"
        )
        self.assertTrue(result["ok"], result)
        output = result["result"]
        self.assertTrue(output["delivered"])
        self.assertTrue(output["spoke"])
        self.assertEqual(output["sink"], "kodi")
        self.assertEqual(output["tts"]["backend"], "command")
        self.assertEqual(output["tts"]["artifact"], "tts/tts-ok.wav")
        self.assertGreater(output["tts"]["bytes"], 44)
        self.assertFalse(output["tts"]["played"])
        artifact = self.state_dir / "tts" / "tts-ok.wav"
        self.assertTrue(artifact.is_file())
        self.assertGreater(validate_wav(artifact.read_bytes()).frames, 0)
        self.assertEqual(len(self.kodi.kodi.notifications), 1)

        events = self.audit_records()
        tts_events = [event for event in events if event["event"] == "feedback.tts"]
        self.assertEqual(len(tts_events), 1)
        event = tts_events[0]
        self.assertEqual(event["decision"], "allow")
        self.assertTrue(event["args_redacted"]["spoke"])
        self.assertEqual(event["args_redacted"]["backend"], "command")
        self.assertEqual(event["args_redacted"]["artifact"], "tts/tts-ok.wav")
        self.assertGreater(event["args_redacted"]["bytes"], 44)
        for record in events:
            self.assertTrue(REQUIRED_AUDIT_FIELDS.issubset(record), record)

    def test_text_placeholder_and_espeak_backend(self) -> None:
        out = self.root / "arg.wav"
        result = synthesize_speech(
            "你好小飞",
            out,
            TtsConfig(backend="command", command=shlex.join([sys.executable, str(self.tts_arg), "{out}", "{text}"]), play=False),
        )
        self.assertTrue(result.spoke, result)
        self.assertEqual(result.backend, "command")
        self.assertEqual(validate_wav(out.read_bytes()).frames, 400 * len("你好小飞"))

        espeak_out = self.root / "espeak.wav"
        with mock.patch("freetv.voice._find_espeak", return_value=str(self.tts_stdin)):
            espeak = synthesize_speech(
                "小飞回复", espeak_out, TtsConfig(backend="espeak", play=False)
            )
        self.assertTrue(espeak.spoke, espeak)
        self.assertEqual(espeak.backend, "espeak")
        self.assertGreater(espeak.bytes, 44)

    def test_auto_prefers_configured_command_and_degrades_to_spoke_false(self) -> None:
        auto = synthesize_speech(
            "测试", self.root / "auto.wav",
            TtsConfig(backend="auto", command=self.command_template(self.tts_stdin), play=False),
        )
        self.assertTrue(auto.spoke, auto)
        self.assertEqual(auto.backend, "command")

        with mock.patch("freetv.voice.shutil.which", return_value=None):
            absent = synthesize_speech("测试", self.root / "absent.wav", TtsConfig(backend="auto", play=False))
        self.assertFalse(absent.spoke)
        self.assertEqual(absent.backend, "none")

        failing = synthesize_speech(
            "测试", self.root / "failing.wav",
            TtsConfig(backend="command", command=shlex.join([sys.executable, "-c", "import sys; sys.exit(4)"]), play=False),
        )
        self.assertFalse(failing.spoke)
        self.assertIn("exited with status 4", failing.error or "")

    def test_notify_with_unavailable_tts_still_delivers_kodi_notification(self) -> None:
        self.transport.tts = TtsConfig(
            backend="command", command="/nonexistent/freetv-tts-command {out}", play=False
        )
        result = self.gateway.call(
            "ui.notify", {"text": "无语音回退", "speak": True}, call_id="tts-fallback"
        )
        self.assertTrue(result["ok"], result)
        output = result["result"]
        self.assertTrue(output["delivered"])
        self.assertFalse(output["spoke"])
        self.assertEqual(output["tts"]["backend"], "none")
        self.assertEqual(output["tts"]["artifact"], "")
        self.assertEqual(len(self.kodi.kodi.notifications), 1)
        self.assertFalse((self.state_dir / "tts" / "tts-fallback.wav").exists())
        tts_event = next(event for event in self.audit_records() if event["event"] == "feedback.tts")
        self.assertEqual(tts_event["decision"], "fallback")
        self.assertFalse(tts_event["args_redacted"]["spoke"])

    def test_speak_false_skips_tts_and_sanitizes_artifact_names(self) -> None:
        self.transport.tts = TtsConfig(
            backend="command", command=self.command_template(self.tts_stdin), play=False
        )
        quiet = self.gateway.call("ui.notify", {"text": "静默", "speak": False}, call_id="tts-quiet")
        self.assertTrue(quiet["ok"], quiet)
        self.assertFalse(quiet["result"]["spoke"])
        self.assertNotIn("tts", quiet["result"])
        self.assertEqual(safe_artifact_name("../../etc/passwd"), "etc_passwd")
        weird = self.gateway.call("ui.notify", {"text": "路径测试", "speak": True}, call_id="../../evil")
        self.assertTrue(weird["ok"], weird)
        self.assertEqual(weird["result"]["tts"]["artifact"], "tts/evil.wav")
        self.assertTrue((self.state_dir / "tts" / "evil.wav").is_file())


class WebVoiceTests(VoiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.remote = WebRemote(self.gateway, self.state_dir / "audit.jsonl")
        self.server = make_server(self.remote, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.env = {
            "FREETV_ASR_BACKEND": "command",
            "FREETV_ASR_COMMAND": shlex.join([sys.executable, str(FAKE_ASR)]),
            "FREETV_FAKE_ASR_TEXT": "小飞，播放 流浪地球",
        }
        self.wav = make_wav(0.2)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        super().tearDown()

    def post(self, path: str, body: bytes, content_type: str) -> tuple[int, dict]:
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request("POST", path, body=body, headers={"Content-Type": content_type})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_raw_wav_upload_runs_voice_pipeline(self) -> None:
        with mock.patch.dict(os.environ, self.env, clear=False):
            status, payload = self.post("/api/voice?session_id=web-voice", self.wav, "audio/wav")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["transcript"], "小飞，播放 流浪地球")
        self.assertEqual(payload["response"], "已在 Kodi 播放流浪地球")
        self.assertTrue((self.kodi.kodi.playing or "").endswith("流浪地球.mp4"))
        received = [event for event in self.audit_records() if event["event"] == "input.received"]
        self.assertEqual(received[-1]["args_redacted"]["source"], "voice")

    def test_json_base64_upload_accepts_data_url(self) -> None:
        encoded = "data:audio/wav;base64," + base64.b64encode(self.wav).decode("ascii")
        body = json.dumps({"wav_base64": encoded, "session_id": "web-voice-json"}).encode("utf-8")
        with mock.patch.dict(os.environ, self.env, clear=False):
            status, payload = self.post("/api/voice", body, "application/json")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["transcript"], "小飞，播放 流浪地球")
        self.assertEqual(payload["session_id"], "web-voice-json")

    def test_invalid_and_oversized_uploads_are_rejected(self) -> None:
        with mock.patch.dict(os.environ, self.env, clear=False):
            status, payload = self.post("/api/voice", b"not a wav", "audio/wav")
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")

        with mock.patch.dict(os.environ, self.env, clear=False):
            status, payload = self.post("/api/voice", json.dumps({"wav_base64": "@@@"}).encode(), "application/json")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")

        with mock.patch("freetv.web.MAX_WAV_BYTES", 1024), mock.patch.dict(os.environ, self.env, clear=False):
            status, payload = self.post("/api/voice", b"x" * 2048, "audio/wav")
        self.assertEqual(status, 413)
        self.assertFalse(payload["ok"])
        self.assertIn("between 1 and", payload["error"]["message"])

        self.assertLess(len(self.wav), MAX_WAV_BYTES)


class CliVoiceTests(VoiceTestCase):
    def test_cli_voice_runs_asr_and_session(self) -> None:
        wav_path = self.root / "voice.wav"
        wav_path.write_bytes(make_wav(0.2))
        env = dict(
            os.environ,
            PYTHONPATH=str(ROOT),
            FREETV_ASR_BACKEND="command",
            FREETV_ASR_COMMAND=shlex.join([sys.executable, str(FAKE_ASR)]),
            FREETV_FAKE_ASR_TEXT="小飞，播放 流浪地球",
            FREETV_TTS_BACKEND="none",
        )
        completed = subprocess.run(
            [
                sys.executable, "-m", "freetv", "--backend", "linux",
                "--state-dir", str(self.state_dir), "--kodi-url", self.kodi.url,
                "--media-dir", str(self.media_dir), "voice", "--wav", str(wav_path),
                "--session-id", "cli-voice",
            ],
            cwd=ROOT, env=env, text=True, capture_output=True, timeout=30, check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        payload = json.loads(completed.stdout)
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(payload["transcript"], "小飞，播放 流浪地球")
        self.assertEqual(payload["response"], "已在 Kodi 播放流浪地球")
        self.assertTrue((self.kodi.kodi.playing or "").endswith("流浪地球.mp4"))
        received = [event for event in self.audit_records() if event["event"] == "input.received"]
        self.assertEqual(received[-1]["args_redacted"]["source"], "voice")

    def test_cli_voice_rejects_invalid_wav_and_unavailable_asr(self) -> None:
        bad = self.root / "bad.wav"
        bad.write_bytes(b"not a wav")
        base = [
            sys.executable, "-m", "freetv", "--backend", "linux",
            "--state-dir", str(self.state_dir), "--kodi-url", self.kodi.url,
            "--media-dir", str(self.media_dir), "voice", "--wav", str(bad),
        ]
        env = dict(os.environ, PYTHONPATH=str(ROOT), FREETV_TTS_BACKEND="none")
        invalid = subprocess.run(base, cwd=ROOT, env=env, text=True, capture_output=True, timeout=30, check=False)
        self.assertEqual(invalid.returncode, 1)
        payload = json.loads(invalid.stdout)
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")

        wav_path = self.root / "voice.wav"
        wav_path.write_bytes(make_wav(0.1))
        disabled = subprocess.run(
            [
                sys.executable, "-m", "freetv", "--backend", "linux",
                "--state-dir", str(self.state_dir), "--kodi-url", self.kodi.url,
                "--media-dir", str(self.media_dir), "voice", "--wav", str(wav_path),
            ],
            cwd=ROOT, env=dict(env, FREETV_ASR_BACKEND="none"), text=True, capture_output=True, timeout=30, check=False,
        )
        self.assertEqual(disabled.returncode, 1)
        payload = json.loads(disabled.stdout)
        self.assertEqual(payload["error"]["code"], "UNAVAILABLE")
        self.assertIn("user_message", payload["error"])


if __name__ == "__main__":
    unittest.main()
