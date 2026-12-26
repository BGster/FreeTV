"""Kodi JSON-RPC media controls: seek, audio tracks and subtitles.

Kept separate from :mod:`freetv.linux` so player controls can evolve without
touching the Linux device transport.  All calls raise ``TransportError`` on
transport or JSON-RPC failures, matching the rest of the runtime.
"""

from __future__ import annotations

import json
import math
import threading
import urllib.error
import urllib.request
from typing import Any

from .transport import TransportError

_ALL_STATE_PROPERTIES = ["time", "totaltime", "percentage", "audiostreams", "subtitles"]
_PROGRESS_PROPERTIES = ["time", "totaltime", "percentage", "speed"]


def _time_dict_to_seconds(value: Any) -> float:
    if not isinstance(value, dict):
        return 0.0
    hours = value.get("hours", 0)
    minutes = value.get("minutes", 0)
    seconds = value.get("seconds", 0)
    milliseconds = value.get("milliseconds", 0)
    parts = [hours, minutes, seconds, milliseconds]
    if any(isinstance(part, bool) or not isinstance(part, (int, float)) for part in parts):
        return 0.0
    return max(0.0, hours * 3600 + minutes * 60 + seconds + milliseconds / 1000)


def _normalize_time(value: Any) -> dict[str, int]:
    total_ms = int(round(_time_dict_to_seconds(value) * 1000))
    return {
        "hours": total_ms // 3_600_000,
        "minutes": (total_ms // 60_000) % 60,
        "seconds": (total_ms // 1000) % 60,
        "milliseconds": total_ms % 1000,
    }


def seconds_to_kodi_time(seconds: float) -> dict[str, int]:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        raise ValueError("seek position must be a number of seconds")
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("seek position must be a finite non-negative number")
    return _normalize_time({"seconds": seconds})


def _normalize_stream(raw: Any, kind: str) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    index_raw = raw.get("index")
    if isinstance(index_raw, bool) or not isinstance(index_raw, int):
        return None
    stream: dict[str, Any] = {
        "index": index_raw,
        "name": str(raw.get("name") or raw.get("label") or "").strip(),
        "language": str(raw.get("language") or "").strip(),
        "codec": str(raw.get("codec") or "").strip(),
    }
    channels = raw.get("channels")
    if isinstance(channels, int) and not isinstance(channels, bool) and channels > 0:
        stream["channels"] = channels
    if kind == "subtitle":
        stream["is_default"] = bool(raw.get("isdefault", False))
        stream["is_forced"] = bool(raw.get("isforced", False))
    return stream


class MediaControls:
    """Thin Kodi JSON-RPC wrapper for progress, seeking and stream switching."""

    def __init__(self, kodi_url: str, *, timeout: float = 3.0) -> None:
        self.kodi_url = (kodi_url or "").strip()
        if not self.kodi_url:
            raise ValueError("kodi_url is required")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout
        self._request_id = 0
        self._request_id_lock = threading.Lock()

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        with self._request_id_lock:
            self._request_id += 1
            request_id = self._request_id
        body = json.dumps({
            "jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {},
        }).encode()
        request = urllib.request.Request(  # noqa: S310  # nosec B310
            self.kodi_url, data=body, headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310  # nosec B310
                payload = json.loads(response.read())
        except (OSError, ValueError, urllib.error.URLError) as error:
            raise TransportError(f"Kodi JSON-RPC unavailable: {error}", "UNAVAILABLE") from error
        if not isinstance(payload, dict) or payload.get("id") != request_id or "error" in payload:
            detail = payload.get("error", "invalid response") if isinstance(payload, dict) else "invalid response"
            raise TransportError(f"Kodi JSON-RPC error: {detail}", "UNAVAILABLE")
        return payload.get("result")

    def _player_id(self, player_id: int | None) -> int:
        if player_id is not None:
            if isinstance(player_id, bool) or not isinstance(player_id, int) or player_id < 0:
                raise ValueError("player_id must be a non-negative integer")
            return player_id
        active = self._rpc("Player.GetActivePlayers")
        if isinstance(active, list):
            for player in active:
                if isinstance(player, dict):
                    candidate = player.get("playerid")
                    if isinstance(candidate, int) and not isinstance(candidate, bool):
                        return candidate
        raise TransportError("Kodi has no active player", "UNAVAILABLE")

    @staticmethod
    def _progress_payload(player_id: int, raw: Any) -> dict[str, Any]:
        raw = raw if isinstance(raw, dict) else {}
        time_value = _normalize_time(raw.get("time"))
        total_value = _normalize_time(raw.get("totaltime"))
        percentage = raw.get("percentage")
        if isinstance(percentage, bool) or not isinstance(percentage, (int, float)):
            duration = _time_dict_to_seconds(total_value)
            position = _time_dict_to_seconds(time_value)
            percentage = (position / duration * 100.0) if duration > 0 else 0.0
        speed = raw.get("speed")
        return {
            "player_id": player_id,
            "time": time_value,
            "totaltime": total_value,
            "percentage": round(max(0.0, min(100.0, float(percentage))), 2),
            "speed": speed if isinstance(speed, int) and not isinstance(speed, bool) else 0,
            "position_seconds": round(_time_dict_to_seconds(time_value), 3),
            "duration_seconds": round(_time_dict_to_seconds(total_value), 3),
        }

    def get_progress(self, player_id: int | None = None) -> dict[str, Any]:
        resolved = self._player_id(player_id)
        raw = self._rpc("Player.GetProperties", {
            "playerid": resolved, "properties": list(_PROGRESS_PROPERTIES),
        })
        return self._progress_payload(resolved, raw)

    def get_audio_streams(self, player_id: int | None = None) -> list[dict[str, Any]]:
        resolved = self._player_id(player_id)
        raw = self._rpc("Player.GetProperties", {"playerid": resolved, "properties": ["audiostreams"]})
        streams = raw.get("audiostreams") if isinstance(raw, dict) else None
        if not isinstance(streams, list):
            return []
        return [item for raw_stream in streams if (item := _normalize_stream(raw_stream, "audio")) is not None]

    def get_subtitles(self, player_id: int | None = None) -> list[dict[str, Any]]:
        resolved = self._player_id(player_id)
        raw = self._rpc("Player.GetProperties", {"playerid": resolved, "properties": ["subtitles"]})
        streams = raw.get("subtitles") if isinstance(raw, dict) else None
        if not isinstance(streams, list):
            return []
        return [item for raw_stream in streams if (item := _normalize_stream(raw_stream, "subtitle")) is not None]

    def get_state(self, player_id: int | None = None) -> dict[str, Any]:
        resolved = self._player_id(player_id)
        raw = self._rpc("Player.GetProperties", {
            "playerid": resolved, "properties": list(_ALL_STATE_PROPERTIES),
        })
        payload = self._progress_payload(resolved, raw)
        raw_audio = raw.get("audiostreams") if isinstance(raw, dict) else None
        raw_subtitles = raw.get("subtitles") if isinstance(raw, dict) else None
        audio_streams = [
            item for entry in (raw_audio if isinstance(raw_audio, list) else [])
            if (item := _normalize_stream(entry, "audio")) is not None
        ]
        subtitle_streams = [
            item for entry in (raw_subtitles if isinstance(raw_subtitles, list) else [])
            if (item := _normalize_stream(entry, "subtitle")) is not None
        ]
        return {
            **payload,
            "audio_streams": audio_streams,
            "subtitle_streams": subtitle_streams,
        }

    def seek(self, seconds: float, player_id: int | None = None) -> dict[str, Any]:
        target = seconds_to_kodi_time(seconds)
        resolved = self._player_id(player_id)
        raw = self._rpc("Player.Seek", {
            "playerid": resolved, "value": {"time": target},
        })
        return {
            "ok": True,
            "player_id": resolved,
            "position_seconds": round(_time_dict_to_seconds(target), 3),
            "time": target,
            "result": raw,
        }

    def set_audio_stream(self, index: int, player_id: int | None = None) -> dict[str, Any]:
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("audio stream index must be a non-negative integer")
        resolved = self._player_id(player_id)
        raw = self._rpc("Player.SetAudioStream", {"playerid": resolved, "index": index})
        return {"ok": True, "player_id": resolved, "index": index, "result": raw}

    def set_subtitle(
        self,
        index: int,
        player_id: int | None = None,
        *,
        enable: bool | None = None,
    ) -> dict[str, Any]:
        if isinstance(index, bool) or not isinstance(index, int) or index < -1:
            raise ValueError("subtitle stream index must be an integer >= -1")
        if enable is not None and not isinstance(enable, bool):
            raise ValueError("enable must be a boolean when provided")
        resolved = self._player_id(player_id)
        params: dict[str, Any] = {"playerid": resolved, "index": index}
        if enable is not None:
            params["enable"] = enable
        raw = self._rpc("Player.SetSubtitle", params)
        return {"ok": True, "player_id": resolved, "index": index, "result": raw}
