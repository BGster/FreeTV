"""Thin Jellyfin REST client used by the Linux media transport.

The API key is only ever sent in the ``X-Emby-Token`` header or embedded in the
direct stream URL handed to Kodi.  It is redacted from every error message and
never returned in tool/library output or audit records.
"""

from __future__ import annotations

import http.client
import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any

_INCLUDE_TYPES = "Movie,Episode,Video,Audio"
_API_KEY_QUERY = re.compile(r"(api_key=)[^&\s\"'<>]+", re.IGNORECASE)


class JellyfinUnavailable(RuntimeError):
    """Raised when the configured Jellyfin host cannot serve a request."""


def redact_secret(text: str, secret: str) -> str:
    """Remove an API key or any ``api_key=`` query value from text."""
    cleaned = _API_KEY_QUERY.sub(r"\1<redacted>", text)
    if secret:
        cleaned = cleaned.replace(secret, "<redacted>")
        quoted = urllib.parse.quote(secret, safe="")
        if quoted != secret:
            cleaned = cleaned.replace(quoted, "<redacted>")
    return cleaned


@dataclass(frozen=True)
class JellyfinItem:
    item_id: str
    title: str
    subtitle: str
    media_type: str
    location: str
    year: int | None = None
    aliases: tuple[str, ...] = ()


class JellyfinClient:
    """Small subset of the Jellyfin REST API: item search/listing and stream URLs."""

    def __init__(
        self,
        url: str,
        api_key: str,
        user_id: str | None = None,
        *,
        timeout: float = 2.5,
    ) -> None:
        self.url = (url or "").strip().rstrip("/")
        self.api_key = (api_key or "").strip()
        self.user_id = (user_id or "").strip() or None
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        if not (self.url and self.api_key):
            return False
        parts = urllib.parse.urlsplit(self.url)
        return parts.scheme in {"http", "https"} and bool(parts.netloc)

    def _items_path(self) -> str:
        if self.user_id:
            return f"/Users/{urllib.parse.quote(self.user_id, safe='')}/Items"
        return "/Items"

    def _request_json(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        if not self.configured:
            raise JellyfinUnavailable("Jellyfin is not configured")
        parts = urllib.parse.urlsplit(self.url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise JellyfinUnavailable("Jellyfin URL must be an http(s) URL")
        query = urllib.parse.urlencode(params)
        request_path = f"{parts.path.rstrip('/')}{path}"
        if query:
            request_path = f"{request_path}?{query}"
        connection_type = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(parts.hostname, parts.port, timeout=self.timeout)
        try:
            connection.request(
                "GET", request_path,
                headers={"Accept": "application/json", "X-Emby-Token": self.api_key},
            )
            response = connection.getresponse()
            status = response.status
            body = response.read()
        except (OSError, http.client.HTTPException) as error:
            raise JellyfinUnavailable(
                redact_secret(f"Jellyfin unavailable: {error}", self.api_key)
            ) from None
        finally:
            connection.close()
        if status >= 400:
            raise JellyfinUnavailable(redact_secret(f"Jellyfin HTTP {status}", self.api_key))
        try:
            payload = json.loads(body)
        except ValueError:
            raise JellyfinUnavailable("Jellyfin returned an invalid response") from None
        if not isinstance(payload, dict):
            raise JellyfinUnavailable("Jellyfin returned an invalid response")
        return payload

    def _get(self, params: dict[str, str]) -> dict[str, Any]:
        payload = self._request_json(self._items_path(), params)
        if not isinstance(payload.get("Items", []), list):
            raise JellyfinUnavailable("Jellyfin returned an invalid response")
        return payload

    def build_stream_url(
        self,
        item_id: str,
        media_type: str = "video",
        *,
        audio_stream_index: int | None = None,
        subtitle_stream_index: int | None = None,
    ) -> str:
        """Build a direct stream URL with optional audio/subtitle track selection."""
        item_id = (item_id or "").strip()
        if not item_id:
            raise ValueError("item_id is required")
        for label, value in (
            ("audio_stream_index", audio_stream_index),
            ("subtitle_stream_index", subtitle_stream_index),
        ):
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < -1:
                raise ValueError(f"{label} must be a non-negative integer")
        encoded_id = urllib.parse.quote(item_id, safe="")
        segment = "Audio" if media_type == "audio" else "Videos"
        query_items: list[tuple[str, str]] = [("static", "true")]
        if audio_stream_index is not None:
            query_items.append(("AudioStreamIndex", str(audio_stream_index)))
        if subtitle_stream_index is not None:
            query_items.append(("SubtitleStreamIndex", str(subtitle_stream_index)))
        query_items.append(("api_key", self.api_key))
        query = urllib.parse.urlencode(query_items)
        return f"{self.url}/{segment}/{encoded_id}/stream?{query}"

    def _stream_url(self, item_id: str, media_type: str) -> str:
        return self.build_stream_url(item_id, media_type)

    def _parse_item(self, raw: Any) -> JellyfinItem | None:
        if not isinstance(raw, dict):
            return None
        item_id = str(raw.get("Id") or raw.get("id") or "").strip()
        title = str(raw.get("Name") or raw.get("Title") or "").strip()
        if not item_id or not title:
            return None
        raw_type = str(raw.get("MediaType") or raw.get("Type") or "Video").strip().lower()
        media_type = "audio" if raw_type == "audio" else "video"
        year_raw = raw.get("ProductionYear")
        year = year_raw if isinstance(year_raw, int) and not isinstance(year_raw, bool) else None
        label = "音乐" if media_type == "audio" else "视频"
        subtitle = f"Jellyfin · {label}" + (f" · {year}" if year else "")
        aliases_raw = raw.get("OriginalTitle")
        aliases = (str(aliases_raw),) if isinstance(aliases_raw, str) and aliases_raw.strip() else ()
        return JellyfinItem(
            item_id=item_id,
            title=title,
            subtitle=subtitle,
            media_type=media_type,
            location=self._stream_url(item_id, media_type),
            year=year,
            aliases=aliases,
        )

    def _items(self, params: dict[str, str], limit: int, start_index: int = 0) -> list[JellyfinItem]:
        request_params = {
            "IncludeItemTypes": _INCLUDE_TYPES,
            "Recursive": "true",
            "Limit": str(max(1, min(limit, 100))),
            "StartIndex": str(max(0, start_index)),
            "Fields": "ProductionYear,MediaType",
            "SortBy": "SortName",
            **params,
        }
        payload = self._get(request_params)
        items: list[JellyfinItem] = []
        for raw in payload.get("Items", []):
            parsed = self._parse_item(raw)
            if parsed is not None:
                items.append(parsed)
        return items

    @staticmethod
    def _public_item(item: JellyfinItem) -> dict[str, Any]:
        return {
            "item_id": item.item_id,
            "title": item.title,
            "subtitle": item.subtitle,
            "media_type": item.media_type,
            "year": item.year,
            "aliases": list(item.aliases),
        }

    def browse_library(
        self,
        limit: int = 20,
        start_index: int = 0,
        media_type: str | None = None,
        search: str | None = None,
    ) -> dict[str, Any]:
        """Return one redacted page of the Jellyfin library plus pagination metadata."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if isinstance(start_index, bool) or not isinstance(start_index, int) or start_index < 0:
            raise ValueError("start_index must be a non-negative integer")
        normalized_type = (media_type or "").strip().lower() or None
        if normalized_type not in {None, "video", "audio", "movie", "episode"}:
            raise ValueError("media_type must be 'video' or 'audio'")
        params: dict[str, str] = {}
        if normalized_type in {"audio"}:
            params["IncludeItemTypes"] = "Audio"
        elif normalized_type in {"video", "movie", "episode"}:
            params["IncludeItemTypes"] = "Movie,Episode,Video"
        query = (search or "").strip()
        if query:
            params["SearchTerm"] = query
        request_params = {
            "IncludeItemTypes": _INCLUDE_TYPES,
            "Recursive": "true",
            "Limit": str(limit),
            "StartIndex": str(start_index),
            "Fields": "ProductionYear,MediaType",
            "SortBy": "SortName",
            **params,
        }
        payload = self._get(request_params)
        items: list[dict[str, Any]] = []
        for raw in payload.get("Items", []):
            parsed = self._parse_item(raw)
            if parsed is not None:
                items.append(self._public_item(parsed))
        total_raw = payload.get("TotalRecordCount")
        total_count = total_raw if isinstance(total_raw, int) and not isinstance(total_raw, bool) and total_raw >= 0 else len(items)
        return {
            "items": items,
            "total_count": total_count,
            "start_index": start_index,
            "limit": limit,
        }

    @staticmethod
    def _normalize_stream(raw: Any, stream_type: str) -> dict[str, Any] | None:
        if not isinstance(raw, dict):
            return None
        index_raw = raw.get("Index")
        if isinstance(index_raw, bool) or not isinstance(index_raw, int):
            return None
        index = index_raw
        language = str(raw.get("Language") or "").strip()
        codec = str(raw.get("Codec") or "").strip()
        name = str(raw.get("Name") or "").strip()
        display_title = str(raw.get("DisplayTitle") or raw.get("DisplayName") or "").strip()
        if not display_title:
            display_title = name or f"{stream_type} {index}"
        if not name:
            name = display_title
        stream: dict[str, Any] = {
            "index": index,
            "type": stream_type,
            "language": language,
            "codec": codec,
            "name": name,
            "display_title": display_title,
            "is_default": bool(raw.get("IsDefault", False)),
            "is_forced": bool(raw.get("IsForced", False)),
        }
        channels = raw.get("Channels")
        if isinstance(channels, int) and not isinstance(channels, bool) and channels > 0:
            stream["channels"] = channels
        return stream

    def get_media_streams(self, item_id: str) -> dict[str, Any]:
        """Return audio and subtitle tracks parsed from MediaSources[].MediaStreams."""
        item_id = (item_id or "").strip()
        if not item_id:
            raise ValueError("item_id is required")
        encoded_id = urllib.parse.quote(item_id, safe="")
        if self.user_id:
            path = f"/Users/{urllib.parse.quote(self.user_id, safe='')}/Items/{encoded_id}"
        else:
            path = f"/Items/{encoded_id}"
        payload = self._request_json(path, {"Fields": "MediaSources,MediaStreams"})
        audio_streams: list[dict[str, Any]] = []
        subtitle_streams: list[dict[str, Any]] = []
        sources = payload.get("MediaSources")
        if isinstance(sources, list):
            for source in sources:
                if not isinstance(source, dict):
                    continue
                streams = source.get("MediaStreams")
                if not isinstance(streams, list):
                    continue
                for raw in streams:
                    if not isinstance(raw, dict):
                        continue
                    raw_type = str(raw.get("Type") or "").strip()
                    if raw_type.casefold() == "audio":
                        normalized = self._normalize_stream(raw, "Audio")
                        if normalized is not None:
                            audio_streams.append(normalized)
                    elif raw_type.casefold() == "subtitle":
                        normalized = self._normalize_stream(raw, "Subtitle")
                        if normalized is not None:
                            subtitle_streams.append(normalized)
        return {
            "item_id": item_id,
            "audio_streams": audio_streams,
            "subtitle_streams": subtitle_streams,
            "streams": [*audio_streams, *subtitle_streams],
        }

    def search(self, query: str, limit: int = 20) -> list[JellyfinItem]:
        return self._items({"SearchTerm": query}, limit)

    def list(self, limit: int = 50) -> list[JellyfinItem]:
        return self._items({}, limit)
