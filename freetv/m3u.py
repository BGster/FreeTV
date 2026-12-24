"""Minimal M3U/M3U8 playlist parser for local IPTV channel sources."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

_ATTR = re.compile(r'([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


@dataclass(frozen=True)
class M3uChannel:
    title: str
    tvg_name: str
    group: str
    url: str


def _split_extinf(line: str) -> tuple[str, str]:
    """Split the EXTINF header into metadata before the first unquoted comma and its title."""
    metadata: list[str] = []
    quote = ""
    for index, char in enumerate(line):
        if quote:
            metadata.append(char)
            if char == quote:
                quote = ""
            continue
        if char in {'"', "'"}:
            quote = char
            metadata.append(char)
        elif char == ",":
            return "".join(metadata), line[index + 1:].strip()
        else:
            metadata.append(char)
    return "".join(metadata), ""


def _attributes(metadata: str) -> dict[str, str]:
    body = metadata[len("#EXTINF:"):] if metadata.startswith("#EXTINF:") else metadata
    body = re.sub(r"^\s*-?\d+(?:\.\d+)?", "", body)
    return {
        match.group(1).casefold(): (match.group(2) if match.group(2) is not None else match.group(3))
        for match in _ATTR.finditer(body)
    }


def _resolve_url(url: str, base: Path | None) -> str:
    if _SCHEME.match(url) or url.startswith("/") or base is None:
        return url
    return str((base / url).resolve())


def parse_m3u_text(text: str, base: Path | None = None) -> list[M3uChannel]:
    channels: list[M3uChannel] = []
    pending: dict[str, str] | None = None
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            metadata, title = _split_extinf(line)
            attrs = _attributes(metadata)
            pending = {
                "title": title or attrs.get("tvg-name", "").strip(),
                "tvg_name": attrs.get("tvg-name", "").strip(),
                "group": attrs.get("group-title", "").strip(),
            }
            continue
        if line.startswith("#"):
            continue
        if pending is None:
            continue
        if pending["title"]:
            channels.append(M3uChannel(
                title=pending["title"], tvg_name=pending["tvg_name"],
                group=pending["group"], url=_resolve_url(line, base),
            ))
        pending = None
    return channels


def parse_m3u(paths: Iterable[Path]) -> list[M3uChannel]:
    channels: list[M3uChannel] = []
    for path in paths:
        if not path.is_file() or path.is_symlink():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        channels.extend(parse_m3u_text(text, base=path.parent))
    return channels
