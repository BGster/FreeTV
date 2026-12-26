"""Device boundary and the deterministic, file-backed Stage 0 fake device."""

from __future__ import annotations

import copy
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable

from .util import read_json, utc_iso, write_json_atomic


class TransportError(RuntimeError):
    def __init__(self, message: str, code: str = "INTERNAL") -> None:
        super().__init__(message)
        self.code = code


class DeviceTransport(ABC):
    """The only host-to-device boundary used by the tool gateway."""

    backend = "unknown"

    @abstractmethod
    def launch(self, app_id: str, route: str) -> dict[str, Any]: ...

    @abstractmethod
    def search_play(
        self, query: str, provider: str, selection_index: int | None, autoplay: bool
    ) -> dict[str, Any]: ...

    @abstractmethod
    def set_volume(self, volume: int, stream: str) -> dict[str, Any]: ...

    @abstractmethod
    def notify(self, text: str, speak: bool, kind: str, duration_ms: int, message_id: str) -> dict[str, Any]: ...

    @abstractmethod
    def observe(self, detail: str, max_nodes: int) -> dict[str, Any]: ...

    def wake(self, key: str) -> None:
        """Optional one-shot key injection; this is not a registered tool."""
        raise TransportError("wake key is unsupported by this transport", "UNSUPPORTED_BACKEND")


_INITIAL_STATE: dict[str, Any] = {
    "package": "",
    "foreground": False,
    "route": "home",
    "page": "launcher",
    "volume": {"media": 30, "notification": 30, "alarm": 30},
    "playback": None,
    "notifications": [],
    "wake_events": [],
}


class FakeDeviceTransport(DeviceTransport):
    """A deterministic mock TV with no network, account, or real media access."""

    backend = "fake"

    def __init__(
        self,
        state_dir: Path,
        delays: dict[str, float] | None = None,
        on_action: Callable[[str], None] | None = None,
    ) -> None:
        self.state_path = state_dir / "device.json"
        self.delays = delays or {}
        self.on_action = on_action

    def _state(self) -> dict[str, Any]:
        state = read_json(self.state_path, copy.deepcopy(_INITIAL_STATE))
        for key, value in _INITIAL_STATE.items():
            state.setdefault(key, copy.deepcopy(value))
        return state

    def _before(self, action: str) -> None:
        delay = self.delays.get(action, 0)
        if delay:
            time.sleep(delay)
        if self.on_action:
            self.on_action(action)

    def _save(self, state: dict[str, Any]) -> None:
        write_json_atomic(self.state_path, state)

    def read_state(self) -> dict[str, Any]:
        return copy.deepcopy(self._state())

    def wake(self, key: str) -> None:
        state = self._state()
        state["wake_events"].append(key)
        self._save(state)

    def launch(self, app_id: str, route: str) -> dict[str, Any]:
        self._before("app.launch")
        state = self._state()
        state.update(package="org.freetv.demo", foreground=True, route=route, page="home" if route == "home" else "search")
        self._save(state)
        return {
            "launched": True, "app_id": app_id, "display_name": "B站 mock",
            "package": state["package"], "foreground": True,
        }

    @staticmethod
    def _candidates(query: str) -> list[dict[str, Any]]:
        return [
            {"index": 1, "title": f"{query}：预告", "year": 2026, "subtitle": "本地 mock 候选 1"},
            {"index": 2, "title": f"{query}：正片", "year": 2026, "subtitle": "本地 mock 候选 2"},
        ]

    def search_play(
        self, query: str, provider: str, selection_index: int | None, autoplay: bool
    ) -> dict[str, Any]:
        self._before("media.search_play")
        normalized = "".join(query.split()).lower()
        exact = normalized in {"流浪地球", "thewanderingearth"}
        candidates = self._candidates(query)
        selected: dict[str, Any] | None = None
        if selection_index is not None:
            selected = next((item for item in candidates if item["index"] == selection_index), None)
            if selected is None:
                raise TransportError("selection_index has no matching mock candidate", "NOT_FOUND")
        elif exact and autoplay:
            selected = {"index": 1, "title": "流浪地球", "year": 2019, "subtitle": "本地 mock 正片"}

        state = self._state()
        state.update(package="org.freetv.demo", foreground=True, page="search")
        if selected is None or not autoplay:
            state["playback"] = None
            self._save(state)
            return {"provider": provider, "query": query, "status": "candidates_required", "candidates": candidates}

        title = selected["title"]
        playback = {"title": title, "year": selected["year"], "content_id": f"mock:{normalized}:{selected['index']}"}
        state.update(playback=playback, page="playing")
        self._save(state)
        return {
            "provider": provider, "query": query, "status": "playing",
            "playback": {"state": "playing", "title": title, "position_sec": 0},
        }

    def set_volume(self, volume: int, stream: str) -> dict[str, Any]:
        self._before("device.set_volume")
        state = self._state()
        previous = state["volume"][stream]
        state["volume"][stream] = volume
        self._save(state)
        return {"volume": volume, "previous_volume": previous, "stream": stream, "muted": volume == 0}

    def notify(self, text: str, speak: bool, kind: str, duration_ms: int, message_id: str) -> dict[str, Any]:
        self._before("ui.notify")
        state = self._state()
        if any(item["message_id"] == message_id for item in state["notifications"]):
            return {"delivered": True, "kind": kind, "spoke": False, "sink": "host-log", "message_id": message_id}
        state["notifications"].append(
            {"message_id": message_id, "text": text, "speak": speak, "kind": kind, "duration_ms": duration_ms}
        )
        self._save(state)
        return {"delivered": True, "kind": kind, "spoke": False, "sink": "host-log", "message_id": message_id}

    def observe(self, detail: str, max_nodes: int) -> dict[str, Any]:
        self._before("screen.observe")
        state = self._state()
        playback = state.get("playback")
        if detail == "summary":
            texts = [f"正在播放 {playback['title']}" if playback else f"页面 {state['page']}"]
        else:
            texts = [f"page={state['page']}", f"package={state['package'] or 'none'}"]
            if playback:
                texts.append(playback["title"])
            if state["notifications"]:
                texts.append(state["notifications"][-1]["text"])
        current_app = {"package": state["package"]}
        if state["package"]:
            current_app.update(app_id="mock_bilibili", display_name="B站 mock")
        return {
            "current_app": current_app,
            "page": {"title": state["page"], "state": state["page"]},
            "ui_text": texts[:max_nodes],
            "node_count": len(texts[:max_nodes]),
            "truncated": len(texts) > max_nodes,
            "captured_at": utc_iso(),
        }
