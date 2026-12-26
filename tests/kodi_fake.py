from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


class KodiState:
    def __init__(self) -> None:
        self.volume = 30
        self.muted = False
        self.playing: str | None = None
        self.speed = 1
        self.started_at = 0.0
        self.notifications: list[dict[str, Any]] = []
        self.windows: list[str] = []
        self.actions: list[str] = []
        self.inputs: list[str] = []
        self.seeked_to: int | None = None
        self.audio_streams: list[dict[str, Any]] = [
            {"index": 0, "name": "English", "language": "eng", "codec": "aac", "channels": 2},
            {"index": 1, "name": "Japanese", "language": "jpn", "codec": "ac3", "channels": 6},
        ]
        self.subtitle_streams: list[dict[str, Any]] = [
            {"index": 0, "name": "English", "language": "eng", "codec": "srt", "isdefault": True, "isforced": False},
            {"index": 1, "name": "简体中文", "language": "chi", "codec": "ass", "isdefault": False, "isforced": False},
        ]
        self.selected_audio_index = 0
        self.selected_subtitle_index = 0
        self.fail_methods: set[str] = set()
        self.lock = threading.Lock()

    def position(self) -> int:
        return int(time.monotonic() - self.started_at) if self.playing else 0

    def handle(self, method: str, params: dict[str, Any]) -> Any:
        with self.lock:
            if method in self.fail_methods:
                raise RuntimeError("synthetic Kodi failure")
            if method == "JSONRPC.Ping":
                return "pong"
            if method == "Application.GetProperties":
                values = {
                    "volume": self.volume, "muted": self.muted,
                    "name": "Kodi", "version": {"major": 20, "minor": 2, "tag": "stable"},
                }
                return {key: values[key] for key in params.get("properties", [])}
            if method == "Application.SetVolume":
                self.volume = params["volume"]
                return self.volume
            if method == "Application.SetMute":
                mute = params.get("mute", "toggle")
                self.muted = (not self.muted) if mute == "toggle" else bool(mute)
                return self.muted
            if method == "GUI.ActivateWindow":
                self.windows.append(params["window"])
                return "OK"
            if method == "GUI.ShowNotification":
                self.notifications.append(params)
                return "OK"
            if method == "Player.Open":
                self.playing = params["item"]["file"]
                self.speed = 1
                self.started_at = time.monotonic()
                return "OK"
            if method == "Player.Stop":
                if not self.playing:
                    raise RuntimeError("no active player")
                self.playing = None
                self.speed = 0
                return "OK"
            if method == "Player.Seek":
                target = params["value"]["time"]
                seconds = (target.get("hours", 0) * 3600 + target.get("minutes", 0) * 60
                           + target.get("seconds", 0))
                self.seeked_to = seconds
                self.started_at = time.monotonic() - seconds
                return "OK"
            if method in {
                "Input.Up", "Input.Down", "Input.Left", "Input.Right",
                "Input.Select", "Input.Back", "Input.Home",
                "Input.ContextMenu", "Input.Info",
            }:
                self.inputs.append(method)
                return "OK"
            if method == "Player.GetActivePlayers":
                return [{"playerid": 1, "type": "video"}] if self.playing else []
            if method == "Player.GetProperties":
                seconds = self.position()
                total = 3600
                values = {
                    "speed": self.speed if self.playing else 0,
                    "time": {"hours": seconds // 3600, "minutes": seconds // 60 % 60, "seconds": seconds % 60, "milliseconds": 0},
                    "totaltime": {"hours": total // 3600, "minutes": total // 60 % 60, "seconds": total % 60, "milliseconds": 0},
                    "percentage": round(seconds / total * 100.0, 2) if self.playing else 0.0,
                    "audiostreams": [dict(stream) for stream in self.audio_streams],
                    "subtitles": [dict(stream) for stream in self.subtitle_streams],
                    "currentaudiostream": {"index": self.selected_audio_index},
                    "currentsubtitle": {"index": self.selected_subtitle_index},
                }
                requested = params.get("properties") or ["speed", "time", "totaltime"]
                return {key: values[key] for key in requested if key in values}
            if method == "Player.SetAudioStream":
                index = params.get("index")
                if not any(stream["index"] == index for stream in self.audio_streams):
                    raise RuntimeError("unknown audio stream")
                self.selected_audio_index = index
                return "OK"
            if method == "Player.SetSubtitle":
                index = params.get("index")
                if index != -1 and not any(stream["index"] == index for stream in self.subtitle_streams):
                    raise RuntimeError("unknown subtitle stream")
                self.selected_subtitle_index = index
                return "OK"
            if method == "Player.GetItem":
                return {"item": {"label": Path(self.playing or "").stem, "file": self.playing, "type": "movie"}}
            if method == "Input.ExecuteAction":
                self.actions.append(params["action"])
                if params["action"] == "pause":
                    self.speed = 0
                elif params["action"] == "play":
                    self.speed = 1
                return "OK"
            raise ValueError(f"unsupported fake Kodi method: {method}")


class KodiHTTPServer(ThreadingHTTPServer):
    kodi: KodiState


class KodiRequestHandler(BaseHTTPRequestHandler):
    @property
    def kodi_state(self) -> KodiState:
        return self.server.kodi  # type: ignore[attr-defined]

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        request = json.loads(self.rfile.read(length))
        response: dict[str, Any] = {"jsonrpc": "2.0", "id": request.get("id")}
        try:
            response["result"] = self.kodi_state.handle(request["method"], request.get("params") or {})
        except Exception as error:
            response["error"] = {"code": -32603, "message": str(error)}
        body = json.dumps(response, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


class FakeKodiServer:
    def __init__(self) -> None:
        self.kodi = KodiState()
        self.server = KodiHTTPServer(("127.0.0.1", 0), KodiRequestHandler)
        self.server.kodi = self.kodi
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/jsonrpc"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
