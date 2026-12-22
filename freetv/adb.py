"""Fixed-template ADB/Intent transport; no arbitrary shell or root escape hatch."""

from __future__ import annotations

import json
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from .transport import DeviceTransport, TransportError
from .util import new_id, utc_iso


PACKAGE = "org.freetv.demo"
ACTIVITY = f"{PACKAGE}/.MainActivity"
RECEIVER = f"{PACKAGE}/.ActionReceiver"
RESULT_FILE = "files/stage0-result.json"
STATE_FILE = "files/stage0-state.json"
Runner = Callable[..., subprocess.CompletedProcess[str]]


class AdbIntentTransport(DeviceTransport):
    """Talk only to the debuggable Stage 0 Demo package through fixed intents."""

    backend = "android-adb"

    def __init__(
        self,
        serial: str | None = None,
        adb_path: str = "adb",
        runner: Runner = subprocess.run,
        poll_attempts: int = 50,
        poll_interval: float = 0.1,
    ) -> None:
        self.base = [adb_path]
        if serial:
            self.base.extend(["-s", serial])
        self.runner = runner
        self.poll_attempts = poll_attempts
        self.poll_interval = poll_interval

    def _run(self, arguments: list[str], timeout: float = 8) -> subprocess.CompletedProcess[str]:
        try:
            completed = self.runner(self.base + arguments, capture_output=True, text=True, timeout=timeout, check=False)
        except FileNotFoundError as error:
            raise TransportError("adb is not installed or not on PATH", "UNSUPPORTED_BACKEND") from error
        except subprocess.TimeoutExpired as error:
            raise TransportError("adb command timed out", "TIMEOUT") from error
        return completed

    @staticmethod
    def _decode(completed: subprocess.CompletedProcess[str]) -> dict[str, Any] | None:
        if completed.returncode != 0:
            return None
        try:
            value = json.loads(completed.stdout)
        except (json.JSONDecodeError, TypeError):
            return None
        return value if isinstance(value, dict) else None

    def _read_file(self, name: str) -> dict[str, Any] | None:
        return self._decode(self._run(["shell", "run-as", PACKAGE, "cat", name], timeout=3))

    def _request(self, action: str, extras: list[str], foreground: bool) -> dict[str, Any]:
        request_id = new_id("adb")
        target = ["shell", "am", "start", "-S", "-W", "-n", ACTIVITY] if foreground else ["shell", "am", "broadcast", "-n", RECEIVER]
        command = ["--es", "stage0_action", shlex.quote(action), "--es", "stage0_request_id", shlex.quote(request_id)]
        for index in range(0, len(extras), 3):
            flag, key, value = extras[index:index + 3]
            command.extend([flag, key, shlex.quote(value)])
        completed = self._run(target + command)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "ADB intent failed").strip()
            raise TransportError(detail[:300], "INTERNAL")
        for attempt in range(self.poll_attempts):
            result = self._read_file(RESULT_FILE)
            if result and result.get("request_id") == request_id:
                if result.get("error"):
                    raise TransportError(str(result["error"]), str(result.get("error_code", "INTERNAL")))
                output = result.get("output")
                if isinstance(output, dict):
                    return output
                raise TransportError("Demo returned an invalid result", "INTERNAL")
            if attempt + 1 < self.poll_attempts and self.poll_interval:
                time.sleep(self.poll_interval)
        raise TransportError("Demo did not return the requested state", "TIMEOUT")

    def launch(self, app_id: str, route: str) -> dict[str, Any]:
        return self._request("app.launch", ["--es", "app_id", app_id, "--es", "route", route], foreground=True)

    def search_play(self, query: str, provider: str, selection_index: int | None, autoplay: bool) -> dict[str, Any]:
        extras = ["--es", "query", query, "--es", "provider", provider, "--ez", "autoplay", str(autoplay).lower()]
        if selection_index is not None:
            extras.extend(["--ei", "selection_index", str(selection_index)])
        return self._request("media.search_play", extras, foreground=True)

    def set_volume(self, volume: int, stream: str) -> dict[str, Any]:
        return self._request("device.set_volume", ["--ei", "volume", str(volume), "--es", "stream", stream], foreground=False)

    def notify(self, text: str, speak: bool, kind: str, duration_ms: int, message_id: str) -> dict[str, Any]:
        extras = [
            "--es", "text", text, "--ez", "speak", str(speak).lower(), "--es", "kind", kind,
            "--ei", "duration_ms", str(duration_ms), "--es", "message_id", message_id,
        ]
        return self._request("ui.notify", extras, foreground=False)

    def observe(self, detail: str, max_nodes: int) -> dict[str, Any]:
        state = self._read_file(STATE_FILE)
        if state is None:
            raise TransportError("Demo state is unavailable; start the Demo Activity first", "NOT_FOUND")
        nodes = state.get("nodes", [])
        if not isinstance(nodes, list) or any(not isinstance(node, dict) for node in nodes):
            raise TransportError("Demo state nodes are invalid", "INTERNAL")
        page = str(state.get("page", "launcher"))
        if detail == "summary":
            playback = next((node for node in nodes if node.get("id") == "stage0.playback"), None)
            texts = [f"正在播放 {playback['text']}" if playback else f"页面 {page}"]
        else:
            texts = [str(node.get("text", "")) for node in nodes]
        package = str(state.get("package", PACKAGE))
        current_app = {"package": package}
        if package:
            current_app.update(app_id="mock_bilibili", display_name="B站 mock")
        return {
            "current_app": current_app,
            "page": {"title": page, "state": page},
            "ui_text": texts[:max_nodes],
            "node_count": len(texts[:max_nodes]),
            "truncated": len(texts) > max_nodes,
            "captured_at": utc_iso(),
        }

    def wake(self, key: str) -> None:
        keycodes = {"wakeup": "224", "dpad_center": "23", "enter": "66"}
        if key not in keycodes:
            raise TransportError("unsupported wake key", "INVALID_ARGUMENT")
        completed = self._run(["shell", "input", "keyevent", keycodes[key]])
        if completed.returncode != 0:
            raise TransportError("ADB key injection failed", "INTERNAL")
