"""Offline push-to-talk voice loop: WAV validation, pluggable ASR and local TTS.

There is no resident microphone or keyword-spotting daemon.  A WAV file (CLI or
Web Remote upload) goes through a configured local ASR command, then the
transcript enters the same Planner/Gateway/Session path with ``source="voice"``.
Feedback TTS uses a local tool such as ``espeak-ng`` or a configured command.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .session import Stage0Session
from .transport import TransportError

MAX_WAV_BYTES = 5 * 1024 * 1024
MAX_WAV_SECONDS = 30.0
MAX_TTS_SECONDS = 60.0
_AUTO_ASR_BINARIES = ("whisper-cli", "sherpa-onnx")
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_SAFE_ID = re.compile(r"[^A-Za-z0-9._-]+")


class VoiceError(RuntimeError):
    def __init__(self, message: str, code: str = "INVALID_ARGUMENT") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class WavInfo:
    sample_rate: int
    channels: int
    bits_per_sample: int
    frames: int
    duration_s: float
    size_bytes: int


def validate_wav(
    data: bytes | bytearray,
    *,
    max_bytes: int = MAX_WAV_BYTES,
    max_seconds: float = MAX_WAV_SECONDS,
) -> WavInfo:
    """Validate an uncompressed RIFF/WAVE payload and return its format summary."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise VoiceError("audio payload is empty", "INVALID_ARGUMENT")
    payload = bytes(data)
    if len(payload) > max_bytes:
        raise VoiceError(f"audio payload exceeds {max_bytes} bytes", "INVALID_ARGUMENT")
    if len(payload) < 44 or payload[:4] != b"RIFF" or payload[8:12] != b"WAVE":
        raise VoiceError("audio must be a RIFF/WAVE file", "INVALID_ARGUMENT")
    try:
        with wave.open(io.BytesIO(payload), "rb") as handle:
            if handle.getcomptype() != "NONE":
                raise VoiceError("compressed WAV audio is not supported", "INVALID_ARGUMENT")
            channels = handle.getnchannels()
            sample_width = handle.getsampwidth()
            sample_rate = handle.getframerate()
            frames = handle.getnframes()
            expected_bytes = frames * channels * sample_width
            actual_bytes = len(handle.readframes(frames))
    except VoiceError:
        raise
    except (wave.Error, EOFError, OSError) as error:
        raise VoiceError(f"invalid WAV audio: {error}", "INVALID_ARGUMENT") from None
    if channels < 1 or channels > 8 or sample_width not in {1, 2, 3, 4}:
        raise VoiceError("WAV audio has an unsupported channel or sample width", "INVALID_ARGUMENT")
    if sample_rate < 8000 or sample_rate > 384000 or frames <= 0:
        raise VoiceError("WAV audio has an invalid sample rate or no frames", "INVALID_ARGUMENT")
    if actual_bytes != expected_bytes:
        raise VoiceError("WAV audio data is truncated or corrupt", "INVALID_ARGUMENT")
    duration_s = frames / float(sample_rate)
    if duration_s > max_seconds:
        raise VoiceError(f"WAV audio exceeds {max_seconds:g} seconds", "INVALID_ARGUMENT")
    return WavInfo(
        sample_rate=sample_rate,
        channels=channels,
        bits_per_sample=sample_width * 8,
        frames=frames,
        duration_s=duration_s,
        size_bytes=len(payload),
    )


@dataclass(frozen=True)
class AsrConfig:
    backend: str = "auto"
    command: str = ""
    timeout_s: float = 60.0

    @classmethod
    def from_env(cls) -> AsrConfig:
        raw_timeout = os.environ.get("FREETV_ASR_TIMEOUT", "60")
        try:
            timeout_s = float(raw_timeout)
        except ValueError:
            timeout_s = 60.0
        return cls(
            backend=(os.environ.get("FREETV_ASR_BACKEND", "auto").strip().lower() or "auto"),
            command=os.environ.get("FREETV_ASR_COMMAND", "").strip(),
            timeout_s=timeout_s,
        )


@dataclass(frozen=True)
class TtsConfig:
    backend: str = "auto"
    command: str = ""
    play: bool = True
    timeout_s: float = 3.0
    espeak_voice: str = "cmn"

    @classmethod
    def from_env(cls) -> TtsConfig:
        play_raw = os.environ.get("FREETV_TTS_PLAY", "1").strip().lower()
        try:
            timeout_s = float(os.environ.get("FREETV_TTS_TIMEOUT", "3"))
        except ValueError:
            timeout_s = 3.0
        return cls(
            backend=(os.environ.get("FREETV_TTS_BACKEND", "auto").strip().lower() or "auto"),
            command=os.environ.get("FREETV_TTS_COMMAND", "").strip(),
            play=play_raw not in {"0", "false", "no", "off"},
            timeout_s=timeout_s,
            espeak_voice=(os.environ.get("FREETV_TTS_VOICE", "cmn").strip() or "cmn"),
        )


@dataclass(frozen=True)
class TtsResult:
    spoke: bool
    backend: str
    bytes: int
    played: bool
    error: str | None = None


def _split_command(template: str) -> list[str]:
    try:
        argv = shlex.split(template)
    except ValueError as error:
        raise VoiceError(f"invalid command template: {error}", "UNAVAILABLE") from None
    if not argv:
        raise VoiceError("command template is empty", "UNAVAILABLE")
    return argv


def _render_argv(
    template: str, values: dict[str, str], append: tuple[tuple[str, str], ...]
) -> tuple[list[str], set[str]]:
    argv = _split_command(template)
    used: set[str] = set()

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in values:
            used.add(key)
            return values[key]
        return match.group(0)

    rendered = [_PLACEHOLDER.sub(replace, token) for token in argv]
    for key, value in append:
        if key not in used:
            rendered.append(value)
    return rendered, used


def _resolve_asr(config: AsrConfig) -> tuple[str, str]:
    backend = config.backend
    if backend == "none":
        raise VoiceError("ASR is disabled", "UNAVAILABLE")
    if backend == "command":
        if not config.command:
            raise VoiceError("FREETV_ASR_COMMAND is not configured", "UNAVAILABLE")
        return config.command, "command"
    if backend == "auto":
        if config.command:
            return config.command, "command"
        for name in _AUTO_ASR_BINARIES:
            path = shutil.which(name)
            if path:
                return path, name
        raise VoiceError("no offline ASR command is available", "UNAVAILABLE")
    raise VoiceError(f"unsupported ASR backend: {backend}", "UNAVAILABLE")


def _find_espeak() -> str | None:
    for name in ("espeak-ng", "espeak"):
        path = shutil.which(name)
        if path:
            return path
    return None


def _run_command(
    argv: list[str], *, stdin_text: str | None, timeout_s: float, label: str = "command"
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            argv,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise VoiceError(f"{label} command timed out", "TIMEOUT") from None
    except OSError as error:
        raise VoiceError(f"command unavailable: {error}", "UNAVAILABLE") from None


class VoicePipeline:
    """WAV -> ASR transcript -> ``Stage0Session.run(source="voice")``."""

    def __init__(
        self, session: Stage0Session, asr: AsrConfig | None = None, *, work_dir: Path | None = None
    ) -> None:
        self.session = session
        self.asr = asr or AsrConfig.from_env()
        self.work_dir = work_dir

    def _run_asr(self, wav: bytes | bytearray) -> tuple[str, str, WavInfo]:
        info = validate_wav(wav)
        template, backend = _resolve_asr(self.asr)
        if self.work_dir is not None:
            self.work_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix="freetv-voice-", suffix=".wav", dir=self.work_dir, delete=False
        ) as handle:
            path = Path(handle.name)
            handle.write(bytes(wav))
        try:
            argv, _ = _render_argv(template, {"wav": str(path)}, (("wav", str(path)),))
            process = _run_command(
                argv, stdin_text=None, timeout_s=self.asr.timeout_s, label="asr"
            )
        finally:
            with contextlib.suppress(OSError):
                path.unlink()
        if process.returncode != 0:
            raise VoiceError(f"ASR command exited with status {process.returncode}", "UNAVAILABLE")
        lines = [line.strip() for line in process.stdout.splitlines() if line.strip()]
        transcript = " ".join(lines).strip()
        if not transcript:
            raise VoiceError("ASR produced an empty transcript", "UNAVAILABLE")
        return transcript, backend, info

    def transcribe(self, wav: bytes | bytearray) -> dict[str, Any]:
        transcript, backend, info = self._run_asr(wav)
        return {
            "transcript": transcript,
            "backend": backend,
            "duration_s": round(info.duration_s, 3),
            "wav_bytes": info.size_bytes,
            "sample_rate": info.sample_rate,
            "channels": info.channels,
        }

    def run(
        self, wav: bytes | bytearray, *, session_id: str | None = None
    ) -> dict[str, Any]:
        transcript, backend, info = self._run_asr(wav)
        try:
            result = self.session.run(transcript, session_id=session_id, source="voice")
        except TransportError as error:
            raise VoiceError(str(error), error.code) from None
        result["transcript"] = transcript
        result["voice"] = {
            "backend": backend,
            "duration_s": round(info.duration_s, 3),
            "wav_bytes": info.size_bytes,
            "sample_rate": info.sample_rate,
            "channels": info.channels,
        }
        return result


def _play_audio(path: Path, play: bool) -> bool:
    if not play:
        return False
    binary = shutil.which("aplay")
    if not binary:
        return False
    try:
        process = subprocess.Popen(
            [binary, "-q", str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    threading.Thread(target=process.wait, daemon=True).start()
    return True


def synthesize_speech(text: str, out_path: Path, config: TtsConfig) -> TtsResult:
    """Synthesize ``text`` to ``out_path`` using a local TTS tool; never raises."""
    if not isinstance(text, str) or not text.strip():
        return TtsResult(False, "none", 0, False, "speech text is empty")
    out_path = Path(out_path)
    backend = config.backend
    if backend == "none":
        return TtsResult(False, "none", 0, False, "tts disabled")
    if backend not in {"auto", "espeak", "command"}:
        return TtsResult(False, "none", 0, False, f"unsupported tts backend: {backend}")
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return TtsResult(False, "none", 0, False, f"cannot create tts directory: {error}")

    attempts: list[tuple[str, list[str], str | None]] = []
    if backend == "command" or (backend == "auto" and config.command):
        if not config.command:
            return TtsResult(False, "none", 0, False, "FREETV_TTS_COMMAND is not configured")
        try:
            argv, used = _render_argv(
                config.command,
                {"text": text, "out": str(out_path)},
                (("out", str(out_path)),),
            )
        except VoiceError as error:
            return TtsResult(False, "command", 0, False, str(error))
        attempts.append(("command", argv, None if "text" in used else text))
    else:
        binary = _find_espeak()
        if binary is None:
            return TtsResult(False, "none", 0, False, "no local TTS tool is available")
        attempts.append(("espeak", [binary, "-v", config.espeak_voice, "-w", str(out_path), "--stdin"], text))
        if config.espeak_voice:
            attempts.append(("espeak", [binary, "-w", str(out_path), "--stdin"], text))

    last_error = "tts failed"
    for label, argv, stdin_text in attempts:
        with contextlib.suppress(OSError):
            if out_path.exists():
                out_path.unlink()
        try:
            process = _run_command(
                argv, stdin_text=stdin_text, timeout_s=config.timeout_s, label="tts"
            )
        except VoiceError as error:
            last_error = str(error)
            continue
        if process.returncode != 0:
            last_error = f"tts command exited with status {process.returncode}"
            continue
        try:
            payload = out_path.read_bytes()
        except OSError as error:
            last_error = f"tts output is unreadable: {error}"
            continue
        try:
            validate_wav(payload, max_seconds=MAX_TTS_SECONDS)
        except VoiceError as error:
            last_error = f"tts output is not valid WAV: {error}"
            with contextlib.suppress(OSError):
                out_path.unlink()
            continue
        played = _play_audio(out_path, config.play)
        return TtsResult(True, label, len(payload), played, None)
    return TtsResult(False, "none", 0, False, last_error)


def safe_artifact_name(message_id: str) -> str:
    cleaned = _SAFE_ID.sub("_", (message_id or "").strip())[:80].strip("._")
    return cleaned or "notice"
