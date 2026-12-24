"""Linux TV transport backed by Kodi JSON-RPC, local media directories and IPTV M3U."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .jellyfin import JellyfinClient, JellyfinItem, JellyfinUnavailable
from .m3u import parse_m3u
from .transport import DeviceTransport, TransportError
from .util import utc_iso
from .voice import TtsConfig, safe_artifact_name, synthesize_speech

_MEDIA_SUFFIXES = {".avi", ".flac", ".m4a", ".mkv", ".mov", ".mp3", ".mp4", ".webm"}
_DEFAULT_MEDIA_DIR = Path("/var/lib/freetv/media")
_DEFAULT_IPTV_DIR = Path("/var/lib/freetv/iptv")


@dataclass(frozen=True)
class _Entry:
    provider: str
    title: str
    subtitle: str
    location: str
    aliases: tuple[str, ...] = ()


class LinuxDeviceTransport(DeviceTransport):
    backend = "linux"

    def __init__(
        self,
        kodi_url: str,
        media_dir: Path | None = None,
        *,
        media_dirs: Sequence[Path] | None = None,
        iptv_playlist: Path | Sequence[Path] | None = None,
        iptv_dir: Path | None = _DEFAULT_IPTV_DIR,
        jellyfin: JellyfinClient | None = None,
        state_dir: Path | None = None,
        tts: TtsConfig | None = None,
    ) -> None:
        self.kodi_url = kodi_url
        roots = list(media_dirs) if media_dirs is not None else ([media_dir] if media_dir is not None else [_DEFAULT_MEDIA_DIR])
        self.media_dirs = self._unique_paths(roots)
        self.iptv_playlists = self._unique_paths(
            [iptv_playlist] if isinstance(iptv_playlist, (str, Path))
            else list(iptv_playlist or [])
        )
        self.iptv_dir = iptv_dir
        self.jellyfin = jellyfin
        self.state_dir = state_dir
        self.tts = tts if tts is not None else TtsConfig.from_env()
        base = Path(state_dir) if state_dir is not None else Path(tempfile.gettempdir()) / "freetv-state"
        self.tts_dir = base / "tts"
        self._request_id = 0

    @staticmethod
    def _unique_paths(paths: Sequence[Path]) -> list[Path]:
        result: list[Path] = []
        seen: set[str] = set()
        for path in paths:
            item = Path(path).expanduser()
            key = str(item)
            if key not in seen:
                seen.add(key)
                result.append(item)
        return result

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
        return "".join(char for char in value.casefold() if char.isalnum())

    def _media_entries(self) -> list[_Entry]:
        entries: list[_Entry] = []
        seen: set[str] = set()
        for root in self.media_dirs:
            if root.is_symlink() or not root.is_dir():
                continue
            for current, dirs, files in os.walk(root, followlinks=False):
                dirs[:] = sorted(name for name in dirs if not (Path(current) / name).is_symlink())
                for name in sorted(files):
                    path = Path(current) / name
                    if path.is_symlink() or not path.is_file() or path.suffix.lower() not in _MEDIA_SUFFIXES:
                        continue
                    key = str(path)
                    if key not in seen:
                        seen.add(key)
                        entries.append(_Entry(
                            provider="local", title=path.stem,
                            subtitle=f"本地媒体 · {path.suffix[1:].upper()}", location=key,
                        ))
        entries.sort(key=lambda entry: (entry.title.casefold(), entry.location))
        return entries

    def _playlist_files(self) -> list[Path]:
        files = [path for path in self.iptv_playlists if not path.is_symlink() and path.is_file()]
        if self.iptv_dir is not None and not self.iptv_dir.is_symlink() and self.iptv_dir.is_dir():
            for pattern in ("*.m3u", "*.m3u8"):
                files.extend(sorted(self.iptv_dir.glob(pattern)))
        return self._unique_paths(files)

    def _iptv_entries(self) -> list[_Entry]:
        entries: list[_Entry] = []
        seen: set[tuple[str, str]] = set()
        for channel in parse_m3u(self._playlist_files()):
            title = channel.title or channel.tvg_name or channel.url
            key = (title, channel.url)
            if key in seen:
                continue
            seen.add(key)
            aliases = tuple(item for item in (channel.tvg_name, channel.group) if item)
            subtitle = f"IPTV · {channel.group}" if channel.group else "IPTV"
            entries.append(_Entry("iptv", title, subtitle, channel.url, aliases))
        entries.sort(key=lambda entry: (entry.title.casefold(), entry.location))
        return entries

    def _jellyfin_entries(self, query: str, *, explicit: bool) -> list[_Entry]:
        client = self.jellyfin
        if client is None or not client.configured:
            if explicit:
                raise TransportError("Jellyfin is not configured", "UNAVAILABLE")
            return []
        try:
            items = client.search(query, limit=20)
        except JellyfinUnavailable as error:
            if explicit:
                raise TransportError(str(error), "UNAVAILABLE") from None
            return []
        return [
            _Entry("jellyfin", item.title, item.subtitle, item.location, item.aliases)
            for item in items
        ]

    def _jellyfin_library(self) -> list[JellyfinItem]:
        client = self.jellyfin
        if client is None or not client.configured:
            return []
        try:
            return client.list(limit=50)
        except JellyfinUnavailable:
            return []

    def _entries(self, provider: str, query: str = "") -> list[_Entry]:
        if provider not in {"auto", "local", "iptv", "jellyfin"}:
            raise TransportError("media provider is not supported", "POLICY_BLOCKED")
        entries: list[_Entry] = []
        if provider in {"auto", "local"}:
            entries.extend(self._media_entries())
        if provider in {"auto", "iptv"}:
            entries.extend(self._iptv_entries())
        if provider in {"auto", "jellyfin"}:
            entries.extend(self._jellyfin_entries(query, explicit=provider == "jellyfin"))
        return entries

    def library(self) -> dict[str, Any]:
        media = self._media_entries()
        channels = self._iptv_entries()
        jellyfin = self._jellyfin_library()
        return {
            "media": [{"title": item.title, "subtitle": item.subtitle, "provider": item.provider} for item in media[:500]],
            "channels": [{"title": item.title, "subtitle": item.subtitle, "provider": item.provider} for item in channels[:500]],
            "jellyfin": [
                {"title": item.title, "subtitle": item.subtitle, "provider": "jellyfin"}
                for item in jellyfin[:500]
            ],
        }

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

    def _playback(self, player: dict[str, Any], fallback_title: str, *, prefer_title: bool = False) -> dict[str, Any]:
        properties = self._rpc("Player.GetProperties", {
            "playerid": player["playerid"], "properties": ["speed", "time"],
        })
        item = self._rpc("Player.GetItem", {
            "playerid": player["playerid"], "properties": ["file", "title"],
        }).get("item", {})
        position = properties.get("time", {})
        seconds = position.get("hours", 0) * 3600 + position.get("minutes", 0) * 60 + position.get("seconds", 0)
        state = "paused" if properties.get("speed") == 0 else "playing"
        title = fallback_title if prefer_title else (item.get("label") or item.get("title") or fallback_title)
        return {"state": state, "title": title, "position_sec": seconds}

    @staticmethod
    def _is_exact(entry: _Entry, query: str) -> bool:
        return query == LinuxDeviceTransport._normalize(entry.title) or any(
            query == LinuxDeviceTransport._normalize(alias) for alias in entry.aliases
        )

    @staticmethod
    def _same_media(selected_location: str, actual_file: Any) -> bool:
        if not isinstance(actual_file, str):
            return False
        if actual_file == selected_location:
            return True
        return actual_file.split("?", 1)[0] == selected_location.split("?", 1)[0]

    def search_play(
        self, query: str, provider: str, selection_index: int | None, autoplay: bool
    ) -> dict[str, Any]:
        normalized = self._normalize(query)
        if not normalized:
            raise TransportError("query has no searchable characters", "INVALID_ARGUMENT")
        entries = self._entries(provider, query)
        matches = [
            entry for entry in entries
            if entry.provider == "jellyfin"
            or any(normalized in self._normalize(term) for term in (entry.title, *entry.aliases))
        ]
        if not matches:
            raise TransportError(f"no {provider} media matches {query!r}", "NOT_FOUND")
        exact = next((entry for entry in matches if self._is_exact(entry, normalized)), None)
        selected: _Entry | None = None
        if selection_index is not None:
            if selection_index > len(matches):
                raise TransportError("selection_index has no matching media candidate", "NOT_FOUND")
            selected = matches[selection_index - 1]
        elif autoplay and (exact or len(matches) == 1):
            selected = exact or matches[0]
        if selected is None or not autoplay:
            providers = {entry.provider for entry in matches}
            if len(providers) == 1:
                output_provider = next(iter(providers))
            else:
                output_provider = provider if provider in {"local", "iptv", "jellyfin"} else "auto"
            return {
                "provider": output_provider, "query": query, "status": "candidates_required",
                "candidates": [
                    {"index": index, "title": entry.title, "subtitle": entry.subtitle}
                    for index, entry in enumerate(matches[:20], 1)
                ],
            }

        self._rpc("Player.Open", {"item": {"file": selected.location}})
        players: list[dict[str, Any]] = []
        for _ in range(40):
            players = self._players()
            if players:
                item = self._rpc("Player.GetItem", {
                    "playerid": players[0]["playerid"], "properties": ["file"],
                }).get("item", {})
                if self._same_media(selected.location, item.get("file")):
                    break
            time.sleep(0.1)
        if not players:
            raise TransportError("Kodi accepted the media but reported no active player", "UNAVAILABLE")
        return {
            "provider": selected.provider, "query": query, "status": "playing",
            "playback": self._playback(players[0], selected.title, prefer_title=True),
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

    def _speak(self, text: str, message_id: str) -> dict[str, Any]:
        name = safe_artifact_name(message_id)
        out_path = self.tts_dir / f"{name}.wav"
        result = synthesize_speech(text, out_path, self.tts)
        return {
            "spoke": result.spoke,
            "backend": result.backend,
            "artifact": f"tts/{name}.wav" if result.spoke else "",
            "bytes": result.bytes,
            "played": result.played,
        }

    def notify(self, text: str, speak: bool, kind: str, duration_ms: int, message_id: str) -> dict[str, Any]:
        self._rpc("GUI.ShowNotification", {
            "title": "小飞", "message": text, "displaytime": duration_ms,
        })
        output: dict[str, Any] = {
            "delivered": True, "kind": kind, "spoke": False, "sink": "kodi", "message_id": message_id,
        }
        if speak:
            tts = self._speak(text, message_id)
            output["spoke"] = tts["spoke"]
            output["tts"] = {
                "backend": tts["backend"], "artifact": tts["artifact"],
                "bytes": tts["bytes"], "played": tts["played"],
            }
        return output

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
