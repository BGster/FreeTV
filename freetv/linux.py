"""Linux TV transport backed by Kodi JSON-RPC and a fixed local media root."""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .transport import DeviceTransport, TransportError
from .util import utc_iso


_MEDIA_SUFFIXES = {".avi", ".flac", ".m4a", ".mkv", ".mov", ".mp3", ".mp4", ".webm"}


class LinuxDeviceTransport(DeviceTransport):
    backend = "linux"

    def __init__(self, kodi_url: str, media_dir: Path) -> None:
        self.kodi_url = kodi_url
        self.media_dir = media_dir
        self._request_id = 0

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._request_id += 1
        body = json.dumps({
            "jsonrpc": "2.0", "id": self._request_id, "method": method, "params": params or {},
        }).encode()
        request = urllib.request.Request(
            self.kodi_url, data=body, headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                payload = json.loads(response.read())
        except (OSError, ValueError, urllib.error.URLError) as error:
            raise TransportError(f"Kodi JSON-RPC unavailable: {error}", "UNAVAILABLE") from error
        if payload.get("id") != self._request_id or "error" in payload:
            raise TransportError(f"Kodi JSON-RPC error: {payload.get('error', 'invalid response')}", "UNAVAILABLE")
        return payload.get("result")

    @staticmethod
    def _normalize(value: str) -> str:
        return "".join(value.split()).casefold()

    def _media(self) -> list[Path]:
        if not self.media_dir.is_dir():
            return []
        return sorted(
            (path for path in self.media_dir.iterdir() if path.is_file() and not path.is_symlink() and path.suffix.lower() in _MEDIA_SUFFIXES),
            key=lambda path: path.stem.casefold(),
        )

    def launch(self, app_id: str, route: str) -> dict[str, Any]:
        if app_id == "kodi":
            self._rpc("GUI.ActivateWindow", {"window": "videos" if route == "search" else "home"})
            package = "org.xbmc.kodi"
            display_name = "Kodi"
        elif app_id == "mpv":
            try:
                subprocess.Popen(
                    ["xvfb-run", "-a", "mpv", "--idle=yes", "--force-window=yes"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError as error:
                raise TransportError(f"mpv launch failed: {error}", "UNAVAILABLE") from error
            package = "mpv"
            display_name = "mpv"
        else:
            raise TransportError("application is not in the Linux whitelist", "POLICY_BLOCKED")
        return {
            "launched": True, "app_id": app_id, "display_name": display_name,
            "package": package, "foreground": True,
        }

    def _players(self) -> list[dict[str, Any]]:
        return self._rpc("Player.GetActivePlayers") or []

    def _playback(self, player: dict[str, Any], fallback_title: str) -> dict[str, Any]:
        properties = self._rpc("Player.GetProperties", {
            "playerid": player["playerid"], "properties": ["speed", "time"],
        })
        item = self._rpc("Player.GetItem", {
            "playerid": player["playerid"], "properties": ["file", "title"],
        }).get("item", {})
        position = properties.get("time", {})
        seconds = position.get("hours", 0) * 3600 + position.get("minutes", 0) * 60 + position.get("seconds", 0)
        state = "paused" if properties.get("speed") == 0 else "playing"
        return {
            "state": state, "title": item.get("label") or item.get("title") or fallback_title,
            "position_sec": seconds,
        }

    def search_play(
        self, query: str, provider: str, selection_index: int | None, autoplay: bool
    ) -> dict[str, Any]:
        normalized = self._normalize(query)
        matches = [path for path in self._media() if normalized in self._normalize(path.stem)]
        if not matches:
            raise TransportError(f"no local media matches {query!r}", "NOT_FOUND")
        exact = next((path for path in matches if self._normalize(path.stem) == normalized), None)
        selected: Path | None = None
        if selection_index is not None:
            if selection_index > len(matches):
                raise TransportError("selection_index has no matching local candidate", "NOT_FOUND")
            selected = matches[selection_index - 1]
        elif autoplay and (exact or len(matches) == 1):
            selected = exact or matches[0]
        if selected is None or not autoplay:
            return {
                "provider": provider, "query": query, "status": "candidates_required",
                "candidates": [
                    {"index": index, "title": path.stem, "subtitle": f"本地媒体 · {path.suffix[1:].upper()}"}
                    for index, path in enumerate(matches[:20], 1)
                ],
            }

        self._rpc("Player.Open", {"item": {"file": str(selected)}})
        players: list[dict[str, Any]] = []
        for _ in range(30):
            players = self._players()
            if players:
                break
            time.sleep(0.1)
        if not players:
            raise TransportError("Kodi accepted the file but reported no active player", "UNAVAILABLE")
        return {
            "provider": provider, "query": query, "status": "playing",
            "playback": self._playback(players[0], selected.stem),
        }

    def set_volume(self, volume: int, stream: str) -> dict[str, Any]:
        previous = self._rpc("Application.GetProperties", {"properties": ["volume", "muted"]})
        self._rpc("Application.SetVolume", {"volume": volume})
        current = self._rpc("Application.GetProperties", {"properties": ["volume", "muted"]})
        if current["volume"] != volume:
            raise TransportError("Kodi volume readback did not match the requested value", "INTERNAL")
        return {
            "volume": current["volume"], "previous_volume": previous["volume"],
            "stream": stream, "muted": current["muted"],
        }

    def notify(self, text: str, speak: bool, kind: str, duration_ms: int, message_id: str) -> dict[str, Any]:
        self._rpc("GUI.ShowNotification", {
            "title": "小飞", "message": text, "displaytime": duration_ms,
        })
        return {"delivered": True, "kind": kind, "spoke": False, "sink": "kodi", "message_id": message_id}

    def observe(self, detail: str, max_nodes: int) -> dict[str, Any]:
        self._rpc("JSONRPC.Ping")
        players = self._players()
        playback = self._playback(players[0], "未知媒体") if players else None
        title = playback["title"] if playback else "Kodi"
        state = playback["state"] if playback else "idle"
        if playback:
            texts = [f"{'已暂停' if state == 'paused' else '正在播放'} {title}"]
        else:
            texts = ["Kodi 空闲"]
        if detail == "ui_text":
            texts = ["Kodi", f"页面 {state}", *texts]
        visible = texts[:max_nodes]
        return {
            "current_app": {"app_id": "kodi", "display_name": "Kodi", "package": "org.xbmc.kodi"},
            "page": {"title": title, "state": state},
            "ui_text": visible, "node_count": len(visible), "truncated": len(texts) > len(visible),
            "captured_at": utc_iso(),
        }
