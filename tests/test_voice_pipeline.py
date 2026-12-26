from __future__ import annotations

import base64
import io
import json
import os
import shlex
import struct
import sys
import tempfile
import textwrap
import threading
import unittest
import wave
from http.client import HTTPConnection
from pathlib import Path
from unittest import mock

from freetv import doctor
from freetv.audit import AuditLog
from freetv.gateway import ToolGateway
from freetv.linux import LinuxDeviceTransport
from freetv.manifest import ToolManifest
from freetv.voice import (
    AsrConfig,
    TtsConfig,
    VoiceError,
    VoicePipeline,
    synthesize_speech,
    validate_wav,
)
from freetv.voice_config import (
    probe_voice_pipeline,
    validate_fcitx5_config,
)
from freetv.web import WebRemote, make_server
from tests.kodi_fake import FakeKodiServer

ROOT = Path(__file__).resolve().parents[1]
FAKE_ASR = ROOT / "tests" / "fake_asr.py"
SECRET = "-".join(("synthetic", "voice", "secret", "value"))
ENDPOINT = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async"


def make_wav(duration_s: float = 0.2, sample_rate: int = 16000, channels: int = 1,
             sample_width: int = 2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(sample_width)
        handle.setframerate(sample_rate)
        frames = max(1, int(sample_rate * duration_s))
        handle.writeframes(b"\x00" * frames * channels * sample_width)
    return buffer.getvalue()


def write_executable(path: Path, content: str) -> Path:
    path.write_text("#!" + sys.executable + "\n" + textwrap.dedent(content), encoding="utf-8")
    path.chmod(0o755)
    return path


def write_config(conf_dir: Path, *, active_backend: str = "volcengine",
                 endpoint: str = ENDPOINT, auth_mode: str = "api_key",
                 api_key: str = "", mode: int = 0o600) -> None:
    conf_dir.mkdir(parents=True, exist_ok=True)
    (conf_dir / "voiceinput.conf").write_text(
        f"ActiveBackend={active_backend}\nVADThreshold=20\n", encoding="utf-8"
    )
    volc = conf_dir / "voiceinput-volcengine.conf"
    volc.write_text(
        "\n".join(
            [
                "# synthetic test config",
                f"Endpoint={endpoint}",
                f"AuthMode={auth_mode}",
                f"ApiKey={api_key}",
                "AppKey=",
                "AccessKey=",
                "ResourceId=volc.seedasr.sauc.duration",
            ]
        ) + "\n",
        encoding="utf-8",
    )
    volc.chmod(mode)


class VoiceConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-voice-config-")
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home"
        self.conf_dir = self.home / ".config" / "fcitx5" / "conf"

    def test_valid_config_with_env_secret_is_ok_and_never_returns_secret(self) -> None:
        write_config(self.conf_dir, api_key="")
        env = {"HOME": str(self.home), "FREETV_VOLC_API_KEY": SECRET}
        result = validate_fcitx5_config(env)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["credential_source"], "env")
        self.assertTrue(result["credential_env"])
        self.assertFalse(result["credential_file"])
        self.assertEqual(result["volc_mode"], "600")
        self.assertTrue(result["permissions_ok"])
        self.assertEqual(result["active_backend"], "volcengine")
        self.assertEqual(result["auth_mode"], "api_key")
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_file_credentials_are_ok_but_warn_when_env_missing(self) -> None:
        write_config(self.conf_dir, api_key=SECRET)
        result = validate_fcitx5_config({"HOME": str(self.home)})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["credential_source"], "config")
        self.assertTrue(result["credential_file"])
        self.assertFalse(result["credential_env"])
        self.assertTrue(any("environment variables" in item for item in result["warnings"]))
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_app_access_key_requires_both_env_values(self) -> None:
        write_config(self.conf_dir, auth_mode="app_access_key")
        partial = {
            "HOME": str(self.home),
            "FREETV_VOLC_APP_KEY": "synthetic-app",
        }
        result = validate_fcitx5_config(partial)
        self.assertFalse(result["ok"])
        self.assertTrue(any("credentials are missing" in item for item in result["issues"]))
        complete = dict(partial, FREETV_VOLC_ACCESS_KEY="synthetic-access")
        result = validate_fcitx5_config(complete)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["credential_source"], "env")
        self.assertNotIn("synthetic-app", json.dumps(result))
        self.assertNotIn("synthetic-access", json.dumps(result))

    def test_invalid_configs_report_structured_issues(self) -> None:
        cases: list[tuple[str, dict[str, str], object]] = [
            ("missing", {"HOME": str(self.home)}, "missing"),
            ("backend", {}, "ActiveBackend"),
            ("endpoint", {}, "Endpoint"),
            ("auth_mode", {}, "AuthMode"),
            ("credentials", {}, "credentials are missing"),
        ]
        for label, env, needle in cases:
            with self.subTest(label=label):
                if self.conf_dir.exists():
                    for child in self.conf_dir.iterdir():
                        child.unlink()
                if label == "missing":
                    result = validate_fcitx5_config(env)
                elif label == "backend":
                    write_config(self.conf_dir, active_backend="sherpa")
                    result = validate_fcitx5_config({"HOME": str(self.home), "FREETV_VOLC_API_KEY": SECRET})
                elif label == "endpoint":
                    write_config(self.conf_dir, endpoint="http://example.invalid")
                    result = validate_fcitx5_config({"HOME": str(self.home), "FREETV_VOLC_API_KEY": SECRET})
                elif label == "auth_mode":
                    write_config(self.conf_dir, auth_mode="unknown")
                    result = validate_fcitx5_config({"HOME": str(self.home), "FREETV_VOLC_API_KEY": SECRET})
                else:
                    write_config(self.conf_dir, api_key="")
                    result = validate_fcitx5_config({"HOME": str(self.home)})
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any(str(needle) in issue for issue in result["issues"]), result["issues"]
                )
                self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_bad_permissions_are_rejected_without_leaking_config_secret(self) -> None:
        write_config(self.conf_dir, api_key=SECRET, mode=0o644)
        result = validate_fcitx5_config({"HOME": str(self.home)})
        self.assertFalse(result["ok"])
        self.assertEqual(result["volc_mode"], "644")
        self.assertFalse(result["permissions_ok"])
        self.assertTrue(any("0600" in issue for issue in result["issues"]))
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_probe_voice_pipeline_reports_components_without_secrets(self) -> None:
        write_config(self.conf_dir, api_key="")
        env = {
            "HOME": str(self.home),
            "FREETV_VOLC_API_KEY": SECRET,
            "FREETV_ASR_BACKEND": "command",
            "FREETV_ASR_COMMAND": shlex.join([sys.executable, str(FAKE_ASR)]),
            "FREETV_TTS_BACKEND": "command",
            "FREETV_TTS_COMMAND": shlex.join([sys.executable, str(FAKE_ASR)]),
        }
        def fcitx_which(name: str) -> str | None:
            return "/usr/bin/fcitx5" if name == "fcitx5" else None

        with mock.patch("freetv.voice_config.find_voice_input_plugin",
                        return_value="/usr/lib/fcitx5/voice-input-addon.so"):
            result = probe_voice_pipeline(env, which=fcitx_which)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["fcitx5"]["binary"], "/usr/bin/fcitx5")
        self.assertTrue(result["fcitx5"]["config"]["ok"])
        self.assertEqual(result["asr"]["status"], "ok")
        self.assertEqual(result["asr"]["backend"], "command")
        self.assertEqual(result["tts"]["status"], "ok")
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_probe_flags_missing_asr_and_warns_missing_tts(self) -> None:
        write_config(self.conf_dir, api_key="")
        env = {
            "HOME": str(self.home),
            "FREETV_VOLC_API_KEY": SECRET,
            "FREETV_ASR_BACKEND": "command",
            "FREETV_ASR_COMMAND": "/definitely/missing/asr-binary",
            "FREETV_TTS_BACKEND": "auto",
        }
        result = probe_voice_pipeline(env, which=lambda name: None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["asr"]["status"], "fail")
        self.assertFalse(result["asr"]["available"])
        self.assertEqual(result["tts"]["status"], "warn")
        self.assertTrue(any("no local TTS" in item for item in result["warnings"]))
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False))

    def test_probe_skips_disabled_asr_and_tts(self) -> None:
        write_config(self.conf_dir, api_key="")
        env = {
            "HOME": str(self.home),
            "FREETV_VOLC_API_KEY": SECRET,
            "FREETV_ASR_BACKEND": "none",
            "FREETV_TTS_BACKEND": "none",
        }
        result = probe_voice_pipeline(env, which=lambda name: None)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["asr"]["status"], "skipped")
        self.assertEqual(result["tts"]["status"], "skipped")

    def test_probe_bad_template_and_auto_detection(self) -> None:
        write_config(self.conf_dir, api_key=SECRET)
        bad = probe_voice_pipeline(
            {"HOME": str(self.home), "FREETV_ASR_BACKEND": "command",
             "FREETV_ASR_COMMAND": '"unterminated', "FREETV_TTS_BACKEND": "none"},
            which=lambda name: None,
        )
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["asr"]["status"], "fail")
        auto = probe_voice_pipeline(
            {"HOME": str(self.home), "FREETV_ASR_BACKEND": "auto",
             "FREETV_TTS_BACKEND": "auto"},
            which=lambda name: "/usr/bin/" + name if name in {"whisper-cli", "espeak-ng"} else None,
        )
        self.assertTrue(auto["ok"], auto)
        self.assertEqual(auto["asr"]["backend"], "whisper-cli")
        self.assertEqual(auto["tts"]["backend"], "espeak-ng")
        self.assertNotIn(SECRET, json.dumps(auto))

    def test_doctor_fcitx5_includes_config_validation_without_secret(self) -> None:
        write_config(self.conf_dir, api_key=SECRET, mode=0o644)
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "")}
        with mock.patch("freetv.doctor.shutil.which", return_value="/usr/bin/fcitx5"), \
             mock.patch("freetv.doctor.subprocess.run") as run, \
             mock.patch("freetv.doctor._find_plugin", return_value="/usr/lib/fcitx5/voice-input-addon.so"):
            run.return_value = mock.Mock(returncode=0, stdout="fcitx5 5.1.7\n", stderr="")
            result = doctor.check_fcitx5(env)
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["config_valid"])
        self.assertTrue(any("0600" in issue for issue in result["config_issues"]))
        self.assertNotIn(SECRET, json.dumps(result, ensure_ascii=False, default=str))


class VoiceWavValidationTests(unittest.TestCase):
    def test_valid_mono_stereo_and_bytearray(self) -> None:
        mono = validate_wav(make_wav(0.25, 16000, 1))
        self.assertEqual((mono.sample_rate, mono.channels, mono.bits_per_sample), (16000, 1, 16))
        self.assertAlmostEqual(mono.duration_s, 0.25, places=2)
        stereo = validate_wav(bytearray(make_wav(0.1, 8000, 2)))
        self.assertEqual(stereo.channels, 2)
        wide = validate_wav(make_wav(0.1, 16000, 1, sample_width=3))
        self.assertEqual(wide.bits_per_sample, 24)

    def test_empty_wrong_type_magic_and_short_rejected(self) -> None:
        for payload in (b"", bytearray(), b"RIFF", b"x" * 100, "not-bytes"):
            with self.subTest(payload=type(payload).__name__ + str(len(payload) if isinstance(payload, (bytes, bytearray)) else payload)):
                with self.assertRaises(VoiceError) as caught:
                    validate_wav(payload)  # type: ignore[arg-type]
                self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")
        bad_magic = bytearray(make_wav(0.1))
        bad_magic[:4] = b"XXXX"
        with self.assertRaises(VoiceError) as caught:
            validate_wav(bytes(bad_magic))
        self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")

    def test_size_and_duration_limits(self) -> None:
        payload = make_wav(0.1)
        with self.assertRaises(VoiceError) as caught:
            validate_wav(payload, max_bytes=len(payload) - 1)
        self.assertIn("exceeds", str(caught.exception))
        with self.assertRaises(VoiceError) as caught:
            validate_wav(make_wav(1.0, 16000), max_seconds=0.5)
        self.assertIn("seconds", str(caught.exception))

    def test_truncated_data_chunk_rejected(self) -> None:
        payload = make_wav(0.2)
        with self.assertRaises(VoiceError) as caught:
            validate_wav(payload[:-4])
        self.assertIn("truncated", str(caught.exception))
        self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")

    def test_zero_frames_rejected(self) -> None:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
        with self.assertRaises(VoiceError) as caught:
            validate_wav(buffer.getvalue())
        self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")

    def test_bad_header_fields_rejected(self) -> None:
        base = make_wav(0.2)
        mutations = {
            "channels_zero": (22, "<H", 0),
            "channels_nine": (22, "<H", 9),
            "rate_low": (24, "<I", 4000),
            "rate_high": (24, "<I", 400000),
            "bits_64": (34, "<H", 64),
            "format_compressed": (20, "<H", 6),
        }
        for label, (offset, fmt, value) in mutations.items():
            with self.subTest(label=label):
                payload = bytearray(base)
                struct.pack_into(fmt, payload, offset, value)
                with self.assertRaises(VoiceError) as caught:
                    validate_wav(bytes(payload))
                self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")


class RecordingSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None, str]] = []

    def run(self, text: str, *, session_id: str | None = None, source: str = "web") -> dict:
        self.calls.append((text, session_id, source))
        return {"ok": True, "session_id": session_id or "generated", "events": []}


class VoiceAsrPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-voice-asr-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.wav = make_wav(0.2)

    def pipeline(self, script: str, *, timeout_s: float = 5.0, backend: str = "command",
                 work_dir: Path | None = None) -> tuple[VoicePipeline, RecordingSession]:
        path = write_executable(self.root / "asr.py", script)
        session = RecordingSession()
        config = AsrConfig(
            backend=backend,
            command=shlex.join([sys.executable, str(path), "{wav}"]),
            timeout_s=timeout_s,
        )
        return VoicePipeline(session, config, work_dir=work_dir), session  # type: ignore[arg-type]

    def test_command_asr_success_runs_session_with_voice_source(self) -> None:
        script = """
            import sys, wave
            with wave.open(sys.argv[1], "rb") as handle:
                assert handle.getnframes() > 0
            print("小飞，")
            print("播放 流浪地球")
        """
        pipeline, session = self.pipeline(script)
        result = pipeline.run(self.wav, session_id="voice-session")
        self.assertTrue(result["ok"])
        self.assertEqual(result["transcript"], "小飞， 播放 流浪地球")
        self.assertEqual(result["voice"]["backend"], "command")
        self.assertEqual(result["voice"]["sample_rate"], 16000)
        self.assertEqual(result["voice"]["wav_bytes"], len(self.wav))
        self.assertEqual(session.calls, [("小飞， 播放 流浪地球", "voice-session", "voice")])

    def test_auto_backend_uses_configured_command(self) -> None:
        pipeline, _ = self.pipeline('print("hello")', backend="auto")
        result = pipeline.transcribe(self.wav)
        self.assertEqual(result["transcript"], "hello")
        self.assertEqual(result["backend"], "command")

    def test_auto_backend_detects_whisper_cli(self) -> None:
        script = write_executable(self.root / "whisper-cli", 'print("detected")')
        session = RecordingSession()
        pipeline = VoicePipeline(session, AsrConfig(backend="auto"))  # type: ignore[arg-type]

        def fake_which(name: str) -> str | None:
            return str(script) if name == "whisper-cli" else None

        with mock.patch("freetv.voice.shutil.which", side_effect=fake_which):
            result = pipeline.transcribe(self.wav)
        self.assertEqual(result["backend"], "whisper-cli")
        self.assertEqual(result["transcript"], "detected")

    def test_auto_backend_missing_and_command_missing(self) -> None:
        session = RecordingSession()
        with mock.patch("freetv.voice.shutil.which", return_value=None):
            pipeline = VoicePipeline(session, AsrConfig(backend="auto"))  # type: ignore[arg-type]
            with self.assertRaises(VoiceError) as caught:
                pipeline.transcribe(self.wav)
        self.assertEqual(caught.exception.code, "UNAVAILABLE")
        pipeline = VoicePipeline(session, AsrConfig(backend="command", command=""))  # type: ignore[arg-type]
        with self.assertRaises(VoiceError) as caught:
            pipeline.transcribe(self.wav)
        self.assertEqual(caught.exception.code, "UNAVAILABLE")
        self.assertIn("not configured", str(caught.exception))

    def test_invalid_template_and_missing_executable(self) -> None:
        session = RecordingSession()
        for command, needle in (
            ('"unterminated', "invalid command template"),
            ("/definitely/missing/asr", "command unavailable"),
        ):
            with self.subTest(command=command):
                pipeline = VoicePipeline(
                    session, AsrConfig(backend="command", command=command)  # type: ignore[arg-type]
                )
                with self.assertRaises(VoiceError) as caught:
                    pipeline.transcribe(self.wav)
                self.assertEqual(caught.exception.code, "UNAVAILABLE")
                self.assertIn(needle, str(caught.exception))

    def test_asr_timeout(self) -> None:
        pipeline, _ = self.pipeline("import time; time.sleep(2)", timeout_s=0.1)
        with self.assertRaises(VoiceError) as caught:
            pipeline.transcribe(self.wav)
        self.assertEqual(caught.exception.code, "TIMEOUT")
        self.assertIn("asr command timed out", str(caught.exception))

    def test_asr_nonzero_exit(self) -> None:
        pipeline, _ = self.pipeline('import sys; print("boom", file=sys.stderr); sys.exit(7)')
        with self.assertRaises(VoiceError) as caught:
            pipeline.transcribe(self.wav)
        self.assertEqual(caught.exception.code, "UNAVAILABLE")
        self.assertIn("exited with status 7", str(caught.exception))

    def test_asr_empty_or_whitespace_transcript(self) -> None:
        for script in ('print("")', 'print("   \\n\\t")'):
            with self.subTest(script=script):
                pipeline, _ = self.pipeline(script)
                with self.assertRaises(VoiceError) as caught:
                    pipeline.transcribe(self.wav)
                self.assertEqual(caught.exception.code, "UNAVAILABLE")
                self.assertIn("empty transcript", str(caught.exception))

    def test_temp_wav_is_cleaned_up_after_success_and_error(self) -> None:
        work_dir = self.root / "voice-work"
        pipeline, _ = self.pipeline('print("ok")', work_dir=work_dir)
        pipeline.transcribe(self.wav)
        self.assertEqual(list(work_dir.glob("*.wav")), [])
        failing, _ = self.pipeline('import sys; sys.exit(2)', work_dir=work_dir)
        with self.assertRaises(VoiceError):
            failing.transcribe(self.wav)
        self.assertEqual(list(work_dir.glob("*.wav")), [])


class VoiceTtsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-voice-tts-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / "tts" / "out.wav"

    def tts_script(self, body: str) -> Path:
        return write_executable(self.root / "tts.py", body)

    def test_command_tts_success(self) -> None:
        script = self.tts_script("""
            import io, sys, wave
            out, text = sys.argv[1], sys.argv[2]
            assert text
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(16000)
                handle.writeframes(b"\\x00\\x00" * 1600)
            open(out, "wb").write(buffer.getvalue())
        """)
        config = TtsConfig(
            backend="command",
            command=shlex.join([sys.executable, str(script), "{out}", "{text}"]),
            play=False,
        )
        result = synthesize_speech("等你回来", self.out, config)
        self.assertTrue(result.spoke, result)
        self.assertEqual(result.backend, "command")
        self.assertEqual(result.bytes, len(make_wav(0.1, 16000)))
        self.assertFalse(result.played)
        self.assertIsNone(result.error)
        self.assertTrue(self.out.is_file())

    def test_tts_disabled_empty_text_and_missing_tool_degrade(self) -> None:
        disabled = synthesize_speech("hi", self.out, TtsConfig(backend="none"))
        self.assertFalse(disabled.spoke)
        self.assertEqual(disabled.error, "tts disabled")
        empty = synthesize_speech("   ", self.out, TtsConfig(backend="command", command="whatever"))
        self.assertFalse(empty.spoke)
        self.assertIn("empty", empty.error or "")
        with mock.patch("freetv.voice.shutil.which", return_value=None):
            degraded = synthesize_speech("hi", self.out, TtsConfig(backend="auto", play=False))
        self.assertFalse(degraded.spoke)
        self.assertEqual(degraded.backend, "none")
        self.assertIn("no local TTS", degraded.error or "")
        self.assertFalse(self.out.exists())

    def test_tts_command_failures_return_structured_result(self) -> None:
        cases = [
            ("missing_config", TtsConfig(backend="command", command=""), "not configured"),
            ("bad_template", TtsConfig(backend="command", command='"bad'), "invalid command template"),
        ]
        for label, config, needle in cases:
            with self.subTest(label=label):
                result = synthesize_speech("hi", self.out, config)
                self.assertFalse(result.spoke)
                self.assertIn(needle, result.error or "")

        failing = self.tts_script('import sys; sys.exit(5)')
        result = synthesize_speech(
            "hi", self.out,
            TtsConfig(backend="command",
                      command=shlex.join([sys.executable, str(failing), "{out}", "{text}"]),
                      timeout_s=5.0, play=False),
        )
        self.assertFalse(result.spoke)
        self.assertIn("exited with status 5", result.error or "")

        sleeper = self.tts_script("import time; time.sleep(2)")
        result = synthesize_speech(
            "hi", self.out,
            TtsConfig(backend="command",
                      command=shlex.join([sys.executable, str(sleeper), "{out}", "{text}"]),
                      timeout_s=0.1, play=False),
        )
        self.assertFalse(result.spoke)
        self.assertIn("tts command timed out", result.error or "")

    def test_tts_invalid_or_missing_output_degrades_and_cleans_artifact(self) -> None:
        bad = self.tts_script("""
            import sys
            open(sys.argv[1], "wb").write(b"not a wav")
        """)
        result = synthesize_speech(
            "hi", self.out,
            TtsConfig(backend="command",
                      command=shlex.join([sys.executable, str(bad), "{out}", "{text}"]),
                      play=False),
        )
        self.assertFalse(result.spoke)
        self.assertIn("not valid WAV", result.error or "")
        self.assertFalse(self.out.exists())

        noop = self.tts_script("pass")
        result = synthesize_speech(
            "hi", self.out,
            TtsConfig(backend="command",
                      command=shlex.join([sys.executable, str(noop), "{out}", "{text}"]),
                      play=False),
        )
        self.assertFalse(result.spoke)
        self.assertIn("unreadable", result.error or "")


class WebVoiceLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="freetv-web-voice-loop-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "流浪地球.mp4").write_bytes(b"synthetic local media")
        self.kodi = FakeKodiServer()
        self.addCleanup(self.kodi.close)
        state = self.root / "state"
        gateway = ToolGateway(
            LinuxDeviceTransport(self.kodi.url, self.root, state_dir=state),
            state,
            audit=AuditLog(state / "audit.jsonl"),
            manifest=ToolManifest(ROOT / "freetv" / "manifest.linux.json"),
        )
        self.remote = WebRemote(gateway, state / "audit.jsonl")
        self.server = make_server(self.remote, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)
        self.port = int(self.server.server_address[1])
        self.audit_path = state / "audit.jsonl"
        self.wav = make_wav(0.2)
        self.env = {
            "FREETV_ASR_BACKEND": "command",
            "FREETV_ASR_COMMAND": shlex.join([sys.executable, str(FAKE_ASR)]),
            "FREETV_FAKE_ASR_TEXT": "小飞，播放 流浪地球",
            "FREETV_TTS_BACKEND": "none",
        }

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path: str, body: bytes, content_type: str) -> tuple[int, dict]:
        connection = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request("POST", path, body=body, headers={"Content-Type": content_type})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def post_json(self, path: str, payload: dict) -> tuple[int, dict]:
        return self.request(path, json.dumps(payload).encode("utf-8"), "application/json")

    def audit_records(self) -> list[dict]:
        if not self.audit_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.audit_path.read_text(encoding="utf-8").splitlines()
            if line
        ]

    def test_api_voice_raw_and_base64_uploads_mark_source_voice(self) -> None:
        for label, body, content_type in (
            ("raw", self.wav, "audio/wav"),
            ("base64", json.dumps({
                "wav_base64": "data:audio/wav;base64," + base64.b64encode(self.wav).decode("ascii"),
                "session_id": "web-voice-json",
            }).encode("utf-8"), "application/json"),
        ):
            with self.subTest(label=label):
                with mock.patch.dict(os.environ, self.env, clear=False):
                    status, payload = self.request("/api/voice?session_id=web-voice", body, content_type)
                self.assertEqual(status, 200, payload)
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["transcript"], "小飞，播放 流浪地球")
                self.assertTrue((self.kodi.kodi.playing or "").endswith("流浪地球.mp4"))
                records = self.audit_records()
                received = [e for e in records if e["event"] == "input.received"]
                self.assertEqual(received[-1]["args_redacted"]["source"], "voice")
                created = [e for e in records if e["event"] == "session.created"]
                self.assertEqual(created[-1]["args_redacted"]["source"], "voice")

    def test_api_voice_empty_transcript_maps_to_503(self) -> None:
        silent = write_executable(self.root / "silent_asr.py", 'print("   ")')
        env = dict(
            self.env,
            FREETV_ASR_COMMAND=shlex.join([sys.executable, str(silent)]),
        )
        with mock.patch.dict(os.environ, env, clear=False):
            status, payload = self.request("/api/voice", self.wav, "audio/wav")
        self.assertEqual(status, 503, payload)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "UNAVAILABLE")
        self.assertIn("empty transcript", payload["error"]["message"])

    def test_api_voice_timeout_maps_to_504(self) -> None:
        sleeper = write_executable(self.root / "slow_asr.py", "import time; time.sleep(2)")
        env = dict(
            self.env,
            FREETV_ASR_COMMAND=shlex.join([sys.executable, str(sleeper)]),
            FREETV_ASR_TIMEOUT="0.1",
        )
        with mock.patch.dict(os.environ, env, clear=False):
            status, payload = self.request("/api/voice", self.wav, "audio/wav")
        self.assertEqual(status, 504, payload)
        self.assertEqual(payload["error"]["code"], "TIMEOUT")

    def test_api_voice_rejects_invalid_wav(self) -> None:
        with mock.patch.dict(os.environ, self.env, clear=False):
            status, payload = self.request("/api/voice", b"not a wav", "audio/wav")
        self.assertEqual(status, 400, payload)
        self.assertEqual(payload["error"]["code"], "INVALID_ARGUMENT")

    def test_api_command_source_voice_end_to_end(self) -> None:
        status, payload = self.post_json("/api/command", {
            "text": "小飞，播放流浪地球",
            "session_id": "web-voice-text",
            "source": "voice",
        })
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"], payload)
        self.assertTrue((self.kodi.kodi.playing or "").endswith("流浪地球.mp4"))
        records = self.audit_records()
        received = [e for e in records if e["event"] == "input.received"]
        self.assertEqual(received[-1]["args_redacted"]["source"], "voice")
        created = [e for e in records if e["event"] == "session.created"]
        self.assertEqual(created[-1]["args_redacted"]["source"], "voice")

    def test_api_command_rejects_unknown_source(self) -> None:
        status, payload = self.post_json("/api/command", {
            "text": "小飞，播放流浪地球",
            "session_id": "web-voice-bad-source",
            "source": "robot",
        })
        self.assertEqual(status, 400, payload)
        self.assertFalse(payload["ok"])


if __name__ == "__main__":
    unittest.main()
