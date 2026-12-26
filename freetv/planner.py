"""Deterministic Chinese Stage 0 planner used directly and as an offline fallback."""

from __future__ import annotations

import re
from typing import Any

from .errors import user_message_for_error


class PlannerError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.user_message = user_message_for_error(code)


_SEARCH = re.compile(r"(?:打开|启动)\s*(?:B\s*站|bilibili|mock_bilibili)\s*(?:搜|搜索)\s*(?P<query>.+)$", re.IGNORECASE)
_OPEN = re.compile(r"(?:打开|启动)\s*(?:B\s*站|bilibili|mock_bilibili)\s*$", re.IGNORECASE)
_SECOND = re.compile(r"^\s*(?:播放|选择|选|看)?\s*第?\s*(?:2|二|两)\s*个?\s*[。！!]?\s*$")


class ScriptedPlanner:
    """Only proposes calls from the five-tool manifest; no session memory tools."""

    def plan(self, text: str, session: dict[str, Any]) -> dict[str, Any]:
        normalized = text.strip()
        if _SECOND.match(normalized):
            pending = session.get("pending_media")
            if pending:
                return {
                    "calls": [{"tool": "media.search_play", "arguments": {
                        "query": pending["query"], "provider": "mock_bilibili", "selection_index": 2, "autoplay": True,
                    }}],
                    "kind": "media",
                }
            return {"calls": [], "kind": "message", "message": "当前没有待选择的 mock 媒体候选。"}

        match = _SEARCH.search(normalized)
        if match:
            query = match.group("query").strip(" \t。！？!?")
            if not query:
                return {"calls": [], "kind": "message", "message": "请告诉我要搜索的内容。"}
            return {
                "calls": [
                    {"tool": "app.launch", "arguments": {"app_id": "mock_bilibili", "route": "search"}},
                    {"tool": "media.search_play", "arguments": {"query": query, "provider": "mock_bilibili", "autoplay": True}},
                ],
                "kind": "media",
            }
        if _OPEN.search(normalized):
            return {
                "calls": [{"tool": "app.launch", "arguments": {"app_id": "mock_bilibili", "route": "home"}}],
                "kind": "launch",
            }
        return {
            "calls": [], "kind": "message",
            "message": "阶段 0 只支持打开 B 站、搜索 mock 媒体，或从候选中选择第二个。",
        }

    @staticmethod
    def response_text(kind: str, last_result: dict[str, Any] | None, fallback: str | None = None) -> str:
        if kind == "launch":
            return "已打开 B 站"
        if kind == "media" and last_result:
            output = last_result.get("result") or {}
            if output.get("status") == "playing":
                return f"已在 B 站播放{output['playback']['title']}"
            if output.get("status") == "candidates_required":
                return f"找到 {len(output.get('candidates', []))} 个候选，请说‘第二个’或提供序号。"
        return fallback or "没有可执行的 mock 媒体动作。"
