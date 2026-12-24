"""Offline deterministic Chinese planner for the Linux Kodi backend."""

from __future__ import annotations

import re
from typing import Any


_WAKE = re.compile(r"^\s*小飞\s*[,，、:：]?\s*")
_SEARCH = re.compile(r"(?:打开|启动)\s*kodi\s*(?:搜索|搜)\s*(?P<query>.+)$", re.IGNORECASE)
_OPEN = re.compile(r"(?:打开|启动)\s*kodi\s*$", re.IGNORECASE)
_PLAY = re.compile(r"(?:播放|搜索|搜)\s*(?P<query>.+)$")
_VOLUME = re.compile(r"(?:把)?音量(?:调到|设为|设置为|调整为)?\s*(?P<volume>\d{1,3})\s*%?")
_SECOND = re.compile(r"^\s*(?:播放|选择|选|看)?\s*第?\s*(?:2|二|两)\s*个?\s*[。！!]?\s*$")


class LinuxScriptedPlanner:
    def _media(self, query: str) -> dict[str, Any]:
        query = query.strip(" \t。！？!?")
        if not query:
            return {"calls": [], "kind": "message", "message": "请告诉我要搜索的本地媒体。"}
        if len(query) > 80:
            return {"calls": [], "kind": "message", "message": "媒体名称不能超过 80 个字符。"}
        return {
            "calls": [
                {"tool": "app.launch", "arguments": {"app_id": "kodi", "route": "search"}},
                {"tool": "media.search_play", "arguments": {"query": query, "provider": "local", "autoplay": True}},
            ],
            "kind": "media",
        }

    def plan(self, text: str, session: dict[str, Any]) -> dict[str, Any]:
        normalized = _WAKE.sub("", text.strip())
        if _SECOND.match(normalized):
            pending = session.get("pending_media")
            if pending:
                return {
                    "calls": [{"tool": "media.search_play", "arguments": {
                        "query": pending["query"], "provider": "local", "selection_index": 2, "autoplay": True,
                    }}],
                    "kind": "media",
                }
            return {"calls": [], "kind": "message", "message": "当前没有待选择的本地媒体候选。"}
        match = _SEARCH.search(normalized)
        if match:
            return self._media(match.group("query"))
        if "状态" in normalized and any(word in normalized for word in ("播放", "屏幕", "当前", "现在")):
            return {"calls": [{"tool": "screen.observe", "arguments": {"detail": "summary"}}], "kind": "observe"}
        match = _PLAY.search(normalized)
        if match:
            return self._media(match.group("query"))
        if _OPEN.search(normalized):
            return {
                "calls": [{"tool": "app.launch", "arguments": {"app_id": "kodi", "route": "home"}}],
                "kind": "launch",
            }
        match = _VOLUME.search(normalized)
        if match:
            volume = int(match.group("volume"))
            if volume > 100:
                return {"calls": [], "kind": "message", "message": "音量范围是 0 到 100。"}
            return {
                "calls": [{"tool": "device.set_volume", "arguments": {"volume": volume, "stream": "media"}}],
                "kind": "volume",
            }
        return {
            "calls": [], "kind": "message",
            "message": "本地模式支持打开 Kodi、搜索或播放本地媒体、调节音量和查询播放状态。",
        }

    @staticmethod
    def response_text(kind: str, last_result: dict[str, Any] | None, fallback: str | None = None) -> str:
        output = (last_result or {}).get("result") or {}
        if kind == "launch":
            return "已打开 Kodi"
        if kind == "media":
            if output.get("status") == "playing":
                return f"已在 Kodi 播放{output['playback']['title']}"
            if output.get("status") == "candidates_required":
                return f"找到 {len(output.get('candidates', []))} 个候选，请说‘第二个’或提供序号。"
        if kind == "volume" and "volume" in output:
            return f"音量已调到 {output['volume']}%"
        if kind == "observe" and output:
            page = output.get("page", {})
            if page.get("state") == "playing":
                return f"当前 Kodi 正在播放{page.get('title', '未知媒体')}"
            if page.get("state") == "paused":
                return f"当前 Kodi 已暂停{page.get('title', '未知媒体')}"
            return "当前 Kodi 空闲"
        return fallback or "没有可执行的本地 TV 动作。"
