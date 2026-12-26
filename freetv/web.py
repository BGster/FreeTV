"""Minimal loopback Web Remote for the Linux TV runtime."""

from __future__ import annotations

import base64
import binascii
import json
import os
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, unquote, urlsplit

from . import iptv_sync, peripherals
from .agent_runtime import AgentRuntime
from .errors import user_message_for_error
from .gateway import ToolGateway
from .linux_planner import LinuxScriptedPlanner
from .manifest import ToolManifest
from .session import Stage0Session
from .transport import TransportError
from .voice import MAX_WAV_BYTES, VoiceError, VoicePipeline

STATIC_DIR = Path(__file__).with_name("static")
STATIC_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


class WebRemote:
    def __init__(
        self,
        gateway: ToolGateway,
        audit_path: Path,
        planner: Any | None = None,
        planner_timeout_s: float = 15,
        sync_fn: Any | None = None,
        agent: AgentRuntime | None = None,
        gaming: Any | None = None,
    ) -> None:
        base_planner = planner or LinuxScriptedPlanner()
        self.session = Stage0Session(
            gateway,
            audit_path.parent,
            planner=base_planner,
            planner_timeout_s=planner_timeout_s,
        )
        self.audit_path = audit_path
        self.history: deque[dict[str, Any]] = deque(maxlen=30)
        self.lock = threading.Lock()
        self.sync_fn = sync_fn or iptv_sync.sync_iptv
        if agent is not None:
            self.agent = agent
        elif isinstance(base_planner, AgentRuntime):
            self.agent = base_planner
        else:
            scripted = (
                base_planner
                if isinstance(base_planner, LinuxScriptedPlanner)
                else LinuxScriptedPlanner()
            )
            manifest_path = Path(__file__).with_name("manifest.linux.json")
            self.agent = AgentRuntime(
                audit_path.parent,
                scripted=scripted,
                manifest=ToolManifest(manifest_path),
                backend="linux",
                timeout_s=planner_timeout_s,
                initial_backend=os.environ.get("FREETV_AGENT_BACKEND") or "stack",
            )
        if gaming is not None:
            self.gaming = gaming
        else:
            from .gaming import DEFAULT_KODI_URL, GamingManager

            transport_url = getattr(
                getattr(self.session.gateway, "transport", None), "kodi_url", None
            )
            self.gaming = GamingManager(
                state_dir=audit_path.parent,
                kodi_url=str(
                    transport_url
                    or os.environ.get("FREETV_KODI_URL")
                    or DEFAULT_KODI_URL
                ),
            )

    def gaming_status(self) -> dict[str, Any]:
        return self.gaming.status()

    def gaming_launch(self, game: Any = None, core: Any = None) -> dict[str, Any]:
        if game is not None and (
            not isinstance(game, str) or not game.strip() or len(game) > 200
        ):
            raise ValueError(
                "game must be a non-empty string of at most 200 characters"
            )
        if core is not None and (
            not isinstance(core, str) or not core.strip() or len(core) > 100
        ):
            raise ValueError(
                "core must be a non-empty string of at most 100 characters"
            )
        return self.gaming.launch(game, core)

    def gaming_stop(self) -> dict[str, Any]:
        return self.gaming.stop()

    def gaming_input(
        self, action: Any, hold_ms: Any = 120, session_id: Any = "web"
    ) -> dict[str, Any]:
        if not isinstance(session_id, str) or not session_id or len(session_id) > 100:
            raise ValueError("invalid session_id")
        return self.gaming.input(action, hold_ms, session_id)

    def gaming_config(self, updates: Any) -> dict[str, Any]:
        if updates is None:
            return self.gaming.get_config()
        return self.gaming.update_config(updates)

    def agent_status(self) -> dict[str, Any]:
        return self.agent.status()

    def set_agent_backend(self, backend: Any) -> dict[str, Any]:
        if not isinstance(backend, str) or not backend.strip():
            raise ValueError("backend must be a non-empty string")
        with self.lock:
            status = self.agent.set_backend(backend)
            self.session.planner = self.agent
        return status

    def command(self, text: Any, session_id: Any = "web", source: Any = "web") -> dict[str, Any]:
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            raise ValueError(
                "text must be a non-empty string of at most 500 characters"
            )
        if not isinstance(session_id, str) or not session_id or len(session_id) > 100:
            raise ValueError("invalid session_id")
        if source not in {"web", "voice"}:
            raise ValueError("source must be 'web' or 'voice'")
        with self.lock:
            result = self.session.run(text.strip(), session_id=session_id, source=source)
            self.history.append(result)
        return result

    def call(
        self,
        tool: Any,
        arguments: Any,
        session_id: Any = "web",
        *,
        record: bool = True,
    ) -> dict[str, Any]:
        if (
            not isinstance(tool, str)
            or not isinstance(arguments, dict)
            or not isinstance(session_id, str)
        ):
            raise ValueError("tool, arguments and session_id have invalid types")
        with self.lock:
            item = self.session.gateway.call(
                tool, arguments, session_id=session_id, source="web"
            )
            result = {
                "ok": item["ok"],
                "results": [item],
                "result": item.get("result"),
            }
            if "error" in item:
                result["error"] = item["error"]
            if record:
                self.history.append(result)
        return result

    def remote_action(
        self, action: Any, session_id: Any = "web", *, step: Any = 10
    ) -> dict[str, Any]:
        if not isinstance(action, str) or not action.strip() or len(action) > 40:
            raise ValueError(
                "action must be a non-empty string of at most 40 characters"
            )
        if not isinstance(session_id, str) or not session_id or len(session_id) > 100:
            raise ValueError("invalid session_id")
        if (
            not isinstance(step, int)
            or isinstance(step, bool)
            or step < 1
            or step > 120
        ):
            raise ValueError("step must be an integer between 1 and 120")
        transport = self.session.gateway.transport
        controller = getattr(transport, "remote_control", None)
        if not callable(controller):
            raise ValueError("remote control is not supported by this backend")
        with self.lock:
            output = controller(action.strip().lower(), step=step)
        return {"ok": True, "action": action.strip().lower(), "remote": output}

    def volume(
        self,
        *,
        volume: Any = None,
        delta: Any = None,
        direction: Any = None,
        step: Any = 5,
        session_id: Any = "web",
    ) -> dict[str, Any]:
        if not isinstance(session_id, str) or not session_id or len(session_id) > 100:
            raise ValueError("invalid session_id")
        if not isinstance(step, int) or isinstance(step, bool) or not 1 <= step <= 30:
            raise ValueError("step must be an integer between 1 and 30")
        if delta is not None and (
            not isinstance(delta, int)
            or isinstance(delta, bool)
            or not -30 <= delta <= 30
        ):
            raise ValueError("delta must be an integer between -30 and 30")
        if direction is not None and direction not in {"up", "down"}:
            raise ValueError("direction must be 'up' or 'down'")
        if volume is not None and (
            not isinstance(volume, int)
            or isinstance(volume, bool)
            or not 0 <= volume <= 100
        ):
            raise ValueError("volume must be an integer between 0 and 100")
        if volume is None:
            if delta is None and direction is not None:
                delta = step if direction == "up" else -step
            if delta is None:
                raise ValueError("volume, delta or direction is required")
            rpc = getattr(self.session.gateway.transport, "_rpc", None)
            if not callable(rpc):
                raise ValueError("volume deltas are not supported by this backend")
            properties = rpc("Application.GetProperties", {"properties": ["volume"]})
            if not isinstance(properties, dict) or not isinstance(
                properties.get("volume"), int
            ):
                raise TransportError(
                    "Kodi did not report the current volume", "INTERNAL"
                )
            volume = max(0, min(100, properties["volume"] + delta))
        result = self.call(
            "device.set_volume",
            {"volume": volume, "stream": "media"},
            session_id,
            record=True,
        )
        applied = result.get("result")
        if isinstance(applied, dict) and isinstance(applied.get("volume"), int):
            result["volume"] = applied["volume"]
        result["action"] = "volume"
        return result

    def _probe_ms_argument(self, max_probe_ms: Any) -> float | None:
        if max_probe_ms is None:
            return None
        if (
            not isinstance(max_probe_ms, (int, float))
            or isinstance(max_probe_ms, bool)
            or not 500 <= float(max_probe_ms) <= 30000
        ):
            raise ValueError("max_probe_ms must be a number between 500 and 30000")
        return float(max_probe_ms)

    def iptv_sync(
        self,
        *,
        max_channels: Any = 15,
        timeout: Any = 6.0,
        source_urls: Any = None,
        max_probe_ms: Any = None,
        session_id: Any = "web",
    ) -> dict[str, Any]:
        if (
            not isinstance(max_channels, int)
            or isinstance(max_channels, bool)
            or not 1 <= max_channels <= 30
        ):
            raise ValueError("max_channels must be an integer between 1 and 30")
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not 1 <= float(timeout) <= 30
        ):
            raise ValueError("timeout must be between 1 and 30 seconds")
        max_probe_ms = self._probe_ms_argument(max_probe_ms)
        if source_urls is not None:
            if not isinstance(source_urls, list) or not all(
                isinstance(item, str) for item in source_urls
            ):
                raise ValueError("source_urls must be an array of strings")
            source_urls = [item.strip() for item in source_urls if item.strip()]
            if not source_urls:
                source_urls = None
        if not isinstance(session_id, str) or not session_id or len(session_id) > 100:
            raise ValueError("invalid session_id")
        transport = self.session.gateway.transport
        iptv_dir = getattr(transport, "iptv_dir", None)
        output = (
            Path(iptv_dir) / "live.m3u"
            if iptv_dir is not None
            else iptv_sync.DEFAULT_OUTPUT
        )
        with self.lock:
            extra = {} if max_probe_ms is None else {"max_probe_ms": max_probe_ms}
            result = self.sync_fn(
                output,
                source_urls=source_urls,
                max_channels=max_channels,
                timeout=float(timeout),
                **extra,
            )
        return result

    def voice(
        self, wav: bytes | bytearray, session_id: Any = "web-voice"
    ) -> dict[str, Any]:
        if not isinstance(session_id, str) or not session_id or len(session_id) > 100:
            raise ValueError("invalid session_id")
        with self.lock:
            pipeline = VoicePipeline(
                self.session, work_dir=self.audit_path.parent / "voice"
            )
            result = pipeline.run(wav, session_id=session_id)
            self.history.append(result)
        return result

    def status(self) -> dict[str, Any]:
        result = self.call(
            "screen.observe",
            {"detail": "summary"},
            session_id="web-status",
            record=False,
        )
        result["observation"] = result.pop("result")
        result["backend"] = "linux"
        result["planner"] = getattr(self.session.planner, "name", "scripted")
        result["history"] = list(self.history)[-10:]
        reader = getattr(self.session.gateway.transport, "volume_state", None)
        if callable(reader):
            try:
                device_state = reader()
            except TransportError:
                device_state = {}
            if isinstance(device_state, dict):
                if "volume" in device_state:
                    result["volume"] = device_state["volume"]
                if "muted" in device_state:
                    result["muted"] = device_state["muted"]
        return result

    def peripherals_status(self) -> dict[str, Any]:
        return peripherals.hardware_readiness_probe()

    def library(self) -> dict[str, Any]:
        reader = getattr(self.session.gateway.transport, "library", None)
        items = reader() if callable(reader) else {}
        if not isinstance(items, dict):
            items = {}
        return {
            "ok": True,
            "media": items.get("media", []),
            "channels": items.get("channels", []),
            "jellyfin": items.get("jellyfin", []),
            "iptv": items.get("iptv", {}),
        }

    def audit(self, limit: int) -> list[dict[str, Any]]:
        if not self.audit_path.exists():
            return []
        events = []
        for line in self.audit_path.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return events[-limit:]


class RemoteHandler(BaseHTTPRequestHandler):
    server_version = "FreeTV/1.0"

    @property
    def remote(self) -> WebRemote:
        return cast(RemoteServer, self.server).remote

    def _json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400) -> None:
        self._json(
            {"ok": False, "error": {"code": "INVALID_REQUEST", "message": message}},
            status,
        )

    def _serve_static(self, raw_name: str) -> None:
        name = unquote(raw_name)
        if (
            not name
            or "/" in name
            or "\\" in name
            or ".." in name
            or name.startswith(".")
            or "\x00" in name
        ):
            self._error("invalid static asset path", 400)
            return
        base = STATIC_DIR.resolve()
        candidate = STATIC_DIR / name
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            self._error("static asset not found", 404)
            return
        if candidate.is_symlink() or resolved.parent != base or not resolved.is_file():
            self._error("static asset not found", 404)
            return
        body = resolved.read_bytes()
        content_type = STATIC_TYPES.get(
            resolved.suffix.lower(), "application/octet-stream"
        )
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _payload(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16_384:
                raise ValueError("request body is empty or too large")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("JSON body must be an object")
            return payload
        except (ValueError, json.JSONDecodeError) as error:
            raise ValueError(str(error)) from error

    def do_GET(self) -> None:
        path = urlsplit(self.path)
        if path.path == "/":
            body = Path(__file__).with_name("web.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
        elif path.path.startswith("/static/"):
            self._serve_static(path.path[len("/static/") :])
        elif path.path == "/api/status":
            self._json(self.remote.status())
        elif path.path == "/api/agent/status":
            self._json(self.remote.agent_status())
        elif path.path == "/api/library":
            self._json(self.remote.library())
        elif path.path == "/api/gaming/status":
            self._json(self.remote.gaming_status())
        elif path.path == "/api/peripherals":
            self._json(self.remote.peripherals_status())
        elif path.path == "/api/audit":
            try:
                limit = min(
                    100, max(1, int(parse_qs(path.query).get("limit", ["30"])[0]))
                )
            except ValueError:
                self._error("limit must be an integer")
                return
            self._json({"ok": True, "events": self.remote.audit(limit)})
        else:
            self._error("not found", 404)

    def _raw_body(self, limit: int) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("invalid Content-Length") from None
        if length <= 0 or length > limit:
            raise VoiceError(
                f"audio payload must be between 1 and {limit} bytes", "INVALID_ARGUMENT"
            )
        return self.rfile.read(length)

    def _voice_payload(self, path: Any) -> tuple[bytes, str]:
        query_session = parse_qs(path.query).get("session_id", [None])[0]
        content_type = (
            (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        )
        if content_type == "application/json":
            raw = self._raw_body(MAX_WAV_BYTES * 2 + 4096)
            try:
                payload = json.loads(raw)
            except ValueError:
                raise VoiceError("JSON body is invalid", "INVALID_ARGUMENT") from None
            if not isinstance(payload, dict):
                raise VoiceError("JSON body must be an object", "INVALID_ARGUMENT")
            encoded = payload.get("wav_base64", payload.get("audio_base64"))
            if not isinstance(encoded, str) or not encoded.strip():
                raise VoiceError("wav_base64 is required", "INVALID_ARGUMENT")
            if encoded.startswith("data:") and "," in encoded:
                encoded = encoded.split(",", 1)[1]
            try:
                wav = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                raise VoiceError(
                    "wav_base64 is not valid base64", "INVALID_ARGUMENT"
                ) from None
            session_id = payload.get("session_id") or query_session or "web-voice"
        else:
            wav = self._raw_body(MAX_WAV_BYTES)
            session_id = query_session or "web-voice"
        if not isinstance(session_id, str):
            raise ValueError("invalid session_id")
        return wav, session_id

    def _handle_voice(self, path: Any) -> None:
        try:
            wav, session_id = self._voice_payload(path)
            result = self.remote.voice(wav, session_id)
            self._json(result)
        except VoiceError as error:
            status = (
                413
                if "exceeds" in str(error) or "between 1 and" in str(error)
                else (
                    503
                    if error.code == "UNAVAILABLE"
                    else 504
                    if error.code == "TIMEOUT"
                    else 400
                )
            )
            self._json(
                {
                    "ok": False,
                    "error": {
                        "code": error.code,
                        "message": str(error),
                        "user_message": user_message_for_error(error.code),
                    },
                },
                status,
            )
        except ValueError as error:
            self._error(str(error))

    def do_POST(self) -> None:
        path = urlsplit(self.path)
        if path.path == "/api/voice":
            self._handle_voice(path)
            return
        try:
            payload = self._payload()
            if path.path == "/api/command":
                result = self.remote.command(
                    payload.get("text"), payload.get("session_id", "web"),
                    payload.get("source", "web"),
                )
            elif path.path == "/api/agent/backend":
                result = self.remote.set_agent_backend(payload.get("backend"))
            elif path.path == "/api/tool":
                result = self.remote.call(
                    payload.get("tool"),
                    payload.get("arguments"),
                    payload.get("session_id", "web"),
                )
            elif path.path == "/api/remote":
                result = self.remote.remote_action(
                    payload.get("action"),
                    payload.get("session_id", "web"),
                    step=payload.get("step", 10),
                )
            elif path.path == "/api/volume":
                result = self.remote.volume(
                    volume=payload.get("volume"),
                    delta=payload.get("delta"),
                    direction=payload.get("direction"),
                    step=payload.get("step", 5),
                    session_id=payload.get("session_id", "web"),
                )
            elif path.path == "/api/iptv/sync":
                result = self.remote.iptv_sync(
                    max_channels=payload.get("max_channels", 15),
                    timeout=payload.get("timeout", 6),
                    source_urls=payload.get("source_urls"),
                    max_probe_ms=payload.get("max_probe_ms"),
                    session_id=payload.get("session_id", "web"),
                )
            elif path.path == "/api/gaming/launch":
                result = self.remote.gaming_launch(
                    payload.get("game"), payload.get("core")
                )
            elif path.path == "/api/gaming/stop":
                result = self.remote.gaming_stop()
            elif path.path == "/api/gaming/input":
                result = self.remote.gaming_input(
                    payload.get("action"),
                    payload.get("hold_ms", 120),
                    payload.get("session_id", "web"),
                )
            elif path.path == "/api/gaming/config":
                result = self.remote.gaming_config(payload.get("updates"))
            else:
                self._error("not found", 404)
                return
            self._json(result)
        except ValueError as error:
            self._error(str(error))
        except TransportError as error:
            self._json(
                {"ok": False, "error": {"code": error.code, "message": str(error)}}, 503
            )

    def log_message(self, format: str, *args: Any) -> None:
        pass


class RemoteServer(ThreadingHTTPServer):
    daemon_threads = True
    remote: WebRemote


def make_server(remote: WebRemote, host: str, port: int) -> RemoteServer:
    server = RemoteServer((host, port), RemoteHandler)
    server.remote = remote
    return server
