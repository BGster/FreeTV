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

    def _get(self, params: dict[str, str]) -> dict[str, Any]:
        if not self.configured:
            raise JellyfinUnavailable("Jellyfin is not configured")
        parts = urllib.parse.urlsplit(self.url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise JellyfinUnavailable("Jellyfin URL must be an http(s) URL")
        query = urllib.parse.urlencode(params)
        request_path = f"{parts.path.rstrip('/')}{self._items_path()}?{query}"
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
        if not isinstance(payload, dict) or not isinstance(payload.get("Items", []), list):
            raise JellyfinUnavailable("Jellyfin returned an invalid response")
        return payload

    def _stream_url(self, item_id: str, media_type: str) -> str:
        encoded_id = urllib.parse.quote(item_id, safe="")
        encoded_key = urllib.parse.quote(self.api_key, safe="")
        segment = "Audio" if media_type == "audio" else "Videos"
        return f"{self.url}/{segment}/{encoded_id}/stream?static=true&api_key={encoded_key}"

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

    def _items(self, params: dict[str, str], limit: int) -> list[JellyfinItem]:
        request_params = {
            "IncludeItemTypes": _INCLUDE_TYPES,
            "Recursive": "true",
            "Limit": str(max(1, min(limit, 100))),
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

    def search(self, query: str, limit: int = 20) -> list[JellyfinItem]:
        return self._items({"SearchTerm": query}, limit)

    def list(self, limit: int = 50) -> list[JellyfinItem]:
        return self._items({}, limit)
