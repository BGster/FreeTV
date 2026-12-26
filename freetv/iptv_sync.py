"""Fetch, probe and persist genuinely playable public IPTV channels."""

from __future__ import annotations

import concurrent.futures
import contextlib
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .m3u import parse_m3u_text

DEFAULT_SOURCE_URLS = (
    "https://iptv-org.github.io/iptv/languages/zho.m3u",
    "https://iptv-org.github.io/iptv/countries/cn.m3u",
    "https://iptv-org.github.io/iptv/index.m3u",
)
DEFAULT_OUTPUT = Path("/var/lib/freetv/iptv/live.m3u")
SOURCE_URL_ENV = "FREETV_IPTV_SOURCE_URLS"
MAX_PROBE_MS_ENV = "FREETV_IPTV_MAX_PROBE_MS"
DEFAULT_MAX_PROBE_MS = 4000.0
USER_AGENT = "FreeTV/1.0 (+https://github.com/freetv)"
_MAX_PLAYLIST_BYTES = 8_000_000

_NEWS_WORDS = (
    "新闻", "news", "cctv", "央视", "cgtn", "cgtv", "新华社", "凤凰", "东方", "北京",
    "上海", "广东", "深圳", "浙江", "江苏", "湖南", "湖北", "四川", "天津", "重庆",
    "国际", "world", "资讯", "综合", "财经",
)
_DOC_WORDS = (
    "纪录", "documentary", "discovery", "国家地理", "national geographic", "探索",
    "科教", "文化", "自然", "历史", "纪实",
)
_INTERNATIONAL_WORDS = (
    "cgtn", "cgtv", "dw", "france 24", "nhk", "kbs", "al jazeera", "bloomberg",
    "euronews", "taiwan", "台湾", "香港", "hong kong", "bbc", "abc",
)
_BAD_WORDS = (
    "测试", "test", "加密", "付费", "成人", "xxx", "demo", "sample", "backup", "备用", "m3u8 test",
)


@dataclass(frozen=True)
class IptvChannel:
    title: str
    tvg_name: str
    group: str
    url: str
    source: str = ""
    score: int = 0
    probe_ms: int = 0


@dataclass(frozen=True)
class ProbeResult:
    url: str
    ok: bool
    http_status: int = 0
    media_types: tuple[str, ...] = ()
    error: str = ""
    elapsed_ms: float = 0.0


def stream_type(url: str) -> str:
    """Classify a channel URL for display without opening it."""
    path = re.split(r"[?#]", url, maxsplit=1)[0].lower()
    if path.endswith(".m3u8"):
        return "hls"
    if path.endswith(".mpd"):
        return "dash"
    if path.endswith((".mp4", ".mkv", ".webm", ".mov", ".avi", ".ts")):
        return "file"
    if re.match(r"^https?://", url, re.IGNORECASE):
        return "http"
    if path.startswith("/"):
        return "file"
    return "other"


def source_urls_from_env() -> list[str]:
    raw = os.environ.get(SOURCE_URL_ENV, "")
    return [item for item in re.split(r"[\s,]+", raw.strip()) if item]


def source_urls_or_default(values: Sequence[str] | None = None) -> list[str]:
    if values:
        return [item.strip() for item in values if item.strip()]
    configured = source_urls_from_env()
    return configured or list(DEFAULT_SOURCE_URLS)


def default_http_probe(url: str, timeout: float) -> tuple[int, str, str]:
    if not _is_http_url(url):
        return 0, "", "unsupported scheme"
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-4095", "Accept": "*/*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310  # nosec B310
            status = int(getattr(response, "status", 200))
            content_type = response.headers.get("Content-Type", "")
            response.read(4096)
        return status, content_type, ""
    except urllib.error.HTTPError as error:
        return error.code, "", f"HTTP {error.code}"
    except (OSError, ValueError, urllib.error.URLError) as error:
        return 0, "", str(error)[:200]


def default_ffprobe(url: str, timeout: float) -> tuple[tuple[str, ...], str]:
    command = [
        "ffprobe", "-v", "error", "-rw_timeout", str(int(max(timeout, 1.0) * 1_000_000)),
        "-user_agent", USER_AGENT, "-show_entries", "stream=codec_type", "-of", "csv=p=0", url,
    ]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout + 2, check=False,
        )
    except FileNotFoundError:
        return (), "ffprobe not found"
    except subprocess.TimeoutExpired:
        return (), "ffprobe timeout"
    if completed.returncode != 0:
        lines = [line.strip() for line in (completed.stderr or "").splitlines() if line.strip()]
        return (), (lines[-1] if lines else f"ffprobe exit {completed.returncode}")[:200]
    types = tuple(dict.fromkeys(
        line.strip() for line in completed.stdout.splitlines()
        if line.strip() in {"video", "audio", "subtitle"}
    ))
    if not types:
        return (), "no media streams"
    return types, ""


def max_probe_ms_from_env(default: float = DEFAULT_MAX_PROBE_MS) -> float:
    raw = os.environ.get(MAX_PROBE_MS_ENV, "")
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def probe_channel(
    url: str,
    timeout: float = 6.0,
    *,
    http_probe: Callable[[str, float], tuple[int, str, str]] = default_http_probe,
    ffprobe: Callable[[str, float], tuple[tuple[str, ...], str]] = default_ffprobe,
) -> ProbeResult:
    started = time.monotonic()
    status, content_type, error = http_probe(url, timeout)
    if status not in {200, 201, 206}:
        return ProbeResult(url, False, status, (), error or f"HTTP {status}",
                           elapsed_ms=(time.monotonic() - started) * 1000)
    if content_type.lower().startswith("text/html"):
        return ProbeResult(url, False, status, (), "playlist URL returned HTML",
                           elapsed_ms=(time.monotonic() - started) * 1000)
    media_types, error = ffprobe(url, timeout)
    elapsed_ms = (time.monotonic() - started) * 1000
    if not media_types or not ({"video", "audio"} & set(media_types)):
        return ProbeResult(url, False, status, media_types, error or "no playable streams",
                           elapsed_ms=elapsed_ms)
    return ProbeResult(url, True, status, media_types, "", elapsed_ms=elapsed_ms)


def fetch_playlist(url: str, timeout: float, *, opener: Callable[[urllib.request.Request, float], Any] | None = None) -> str:
    if not _is_http_url(url):
        raise ValueError("source URL must be http(s)")
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "audio/x-mpegurl, application/x-mpegURL, text/plain, */*"},
    )
    if opener is not None:
        raw = opener(request, timeout)
    else:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310  # nosec B310
            if int(getattr(response, "status", 200)) != 200:
                raise OSError(f"HTTP {getattr(response, 'status', 0)}")
            raw = response.read(_MAX_PLAYLIST_BYTES)
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    if "#EXTINF" not in text:
        raise ValueError("source did not contain an M3U playlist")
    return text


def _normalize(value: str) -> str:
    return "".join(char for char in value.casefold() if char.isalnum())


def _contains_any(text: str, words: Iterable[str]) -> bool:
    lowered = text.casefold()
    return any(word.casefold() in lowered for word in words)


def score_channel(title: str, group: str, source: str, source_order: int) -> int:
    text = f"{title} {group}"
    if _contains_any(text, _BAD_WORDS):
        return -10_000
    score = max(0, 30 - source_order * 10)
    if "zho" in source or "cn.m3u" in source:
        score += 15
    if _contains_any(text, _NEWS_WORDS):
        score += 30
    if _contains_any(text, _DOC_WORDS):
        score += 20
    if _contains_any(text, _INTERNATIONAL_WORDS):
        score += 15
    if "cctv" in title.casefold() or "央视" in title:
        score += 10
    return score


def _is_http_url(url: str) -> bool:
    return re.match(r"^https?://", url, re.IGNORECASE) is not None


def _usable_url(url: str) -> bool:
    if not _is_http_url(url):
        return False
    host = re.split(r"[/:?#]", url.split("://", maxsplit=1)[1], maxsplit=1)[0].casefold()
    return host not in {"", "localhost", "127.0.0.1", "::1"}


def collect_candidates(playlists: Iterable[tuple[str, str]]) -> list[IptvChannel]:
    ranked: list[tuple[int, int, str, IptvChannel]] = []
    for order, (source, text) in enumerate(playlists):
        for channel in parse_m3u_text(text):
            url = channel.url.strip()
            if not _usable_url(url):
                continue
            title = (channel.title or channel.tvg_name or url).strip()
            if not title or _contains_any(f"{title} {channel.group}", _BAD_WORDS):
                continue
            score = score_channel(title, channel.group, source, order)
            if score < 0:
                continue
            candidate = IptvChannel(
                title=title, tvg_name=channel.tvg_name or title,
                group=channel.group, url=url, source=source, score=score,
            )
            ranked.append((-score, order, title.casefold(), candidate))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    result: list[IptvChannel] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    for _, _, _, candidate in ranked:
        normalized_title = _normalize(candidate.title)
        if candidate.url in seen_urls or (normalized_title and normalized_title in seen_titles):
            continue
        seen_urls.add(candidate.url)
        if normalized_title:
            seen_titles.add(normalized_title)
        result.append(IptvChannel(
            title=candidate.title, tvg_name=candidate.tvg_name, group=candidate.group,
            url=candidate.url, source=candidate.source, score=candidate.score,
        ))
    return result


def _escape_attr(value: str) -> str:
    return re.sub(r"[\r\n\t]", " ", value).replace('"', "'").strip()


def _escape_title(value: str) -> str:
    return re.sub(r"[\r\n]+", " ", value).strip()


def write_playlist_atomic(path: Path, channels: Sequence[IptvChannel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".live-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write("#EXTM3U\n")
            for channel in channels:
                group = _escape_attr(channel.group)
                latency = f' probe-ms="{int(channel.probe_ms)}"' if channel.probe_ms > 0 else ""
                handle.write(
                    f'#EXTINF:-1 tvg-name="{_escape_attr(channel.tvg_name)}"'
                    + (f' group-title="{group}"' if group else "")
                    + latency
                    + f",{_escape_title(channel.title)}\n{channel.url}\n"
                )
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def _probe_batch(
    batch: Sequence[IptvChannel], timeout: float, workers: int,
    probe_fn: Callable[[str, float], ProbeResult],
) -> list[tuple[IptvChannel, ProbeResult]]:
    def run(channel: IptvChannel) -> tuple[IptvChannel, ProbeResult]:
        try:
            return channel, probe_fn(channel.url, timeout)
        except Exception as error:  # noqa: BLE001 - a probe failure must not abort the sync
            return channel, ProbeResult(channel.url, False, 0, (), str(error)[:200])

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(workers, len(batch)))) as executor:
        return list(executor.map(run, batch))


def sync_iptv(
    output: Path = DEFAULT_OUTPUT,
    *,
    source_urls: Sequence[str] | None = None,
    max_channels: int = 15,
    timeout: float = 6.0,
    workers: int = 12,
    probe_limit: int = 120,
    batch_size: int = 24,
    max_probe_ms: float | None = None,
    fetch_fn: Callable[[str, float], str] | None = None,
    probe_fn: Callable[[str, float], ProbeResult] | None = None,
) -> dict[str, Any]:
    """Fetch public playlists, keep only live channels and atomically write M3U.

    Channels are sorted by measured probe latency (fastest first); sources slower
    than ``max_probe_ms`` (default ``FREETV_IPTV_MAX_PROBE_MS`` or 4000) are only
    used as backfill when not enough fast channels were found.
    """
    if max_channels < 1 or max_channels > 100:
        raise ValueError("max_channels must be between 1 and 100")
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    if probe_limit < max_channels:
        probe_limit = max_channels
    sources = source_urls_or_default(source_urls)
    fetch = fetch_fn or fetch_playlist
    probe = probe_fn or probe_channel
    fetch_timeout = max(10.0, timeout * 2)

    source_reports: list[dict[str, Any]] = []
    playlists: list[tuple[str, str]] = []
    for source in sources:
        try:
            text = fetch(source, fetch_timeout)
            channel_count = len(parse_m3u_text(text))
            playlists.append((source, text))
            source_reports.append({"url": source, "ok": True, "channels": channel_count, "error": ""})
        except Exception as error:  # noqa: BLE001 - degrade to remaining sources
            source_reports.append({"url": source, "ok": False, "channels": 0, "error": str(error)[:200]})

    base = {"output": str(output), "sources": source_reports, "max_channels": max_channels}
    if not playlists:
        return {**base, "ok": False, "count": 0, "channels": [], "probed": 0, "failed": 0,
                "error": {"code": "NO_SOURCE", "message": "无法获取公共 IPTV 播放列表；请检查网络、运行 freetv iptv-sync 或配置自定义 M3U"}}

    candidates = collect_candidates(playlists)
    if not candidates:
        return {**base, "ok": False, "count": 0, "channels": [], "probed": 0, "failed": 0,
                "error": {"code": "NO_CHANNELS", "message": "播放列表中未找到可探测的网络频道；请配置自定义 M3U"}}

    threshold = max_probe_ms if max_probe_ms is not None else max_probe_ms_from_env()
    fast: list[tuple[IptvChannel, ProbeResult]] = []
    slow: list[tuple[IptvChannel, ProbeResult]] = []
    probed = 0
    failed = 0
    for start in range(0, min(len(candidates), probe_limit), max(1, batch_size)):
        batch = candidates[start:start + max(1, batch_size)]
        if not batch:
            break
        results = _probe_batch(batch, timeout, workers, probe)
        for channel, result in results:
            probed += 1
            if result.ok:
                bucket = fast if result.elapsed_ms <= threshold else slow
                bucket.append((channel, result))
            else:
                failed += 1
            if len(fast) >= max_channels:
                break
        if len(fast) >= max_channels or start + max(1, batch_size) >= probe_limit:
            break

    fast.sort(key=lambda pair: (pair[1].elapsed_ms, pair[0].title.casefold()))
    selected = fast[:max_channels]
    if len(selected) < max_channels:
        slow.sort(key=lambda pair: (pair[1].elapsed_ms, pair[0].title.casefold()))
        selected.extend(slow[:max_channels - len(selected)])

    if not selected:
        return {**base, "ok": False, "count": 0, "channels": [], "probed": probed, "failed": failed,
                "error": {"code": "NO_PLAYABLE_CHANNELS", "message": "当前网络未探测到可播放的 IPTV 频道；请运行 freetv iptv-sync 或配置自定义 M3U"}}

    chosen = [
        IptvChannel(
            title=channel.title, tvg_name=channel.tvg_name, group=channel.group,
            url=channel.url, source=channel.source, score=channel.score,
            probe_ms=round(result.elapsed_ms),
        )
        for channel, result in selected
    ]
    try:
        write_playlist_atomic(output, chosen)
    except OSError as error:
        return {**base, "ok": False, "count": 0, "channels": [], "probed": probed, "failed": failed,
                "error": {"code": "WRITE_FAILED", "message": f"无法写入 IPTV 播放列表：{error}"}}

    reported = [
        {
            "title": channel.title, "name": channel.title, "tvg_name": channel.tvg_name,
            "group": channel.group or "未分组", "url": channel.url, "stream": stream_type(channel.url),
            "source": channel.source, "media_types": list(result.media_types),
            "probe_ms": channel.probe_ms, "latency_ms": channel.probe_ms,
        }
        for channel, (_, result) in zip(chosen, selected, strict=True)
    ]
    return {
        **base, "ok": True, "count": len(chosen), "channels": reported,
        "probed": probed, "failed": failed,
        "message": f"已同步 {len(chosen)} 个可播放 IPTV 频道到 {output}",
    }
