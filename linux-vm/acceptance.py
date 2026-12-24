#!/usr/bin/env python3
"""Live Linux VM acceptance; requires provisioned Kodi and FreeTV services."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path("/tmp/freetv")
STATE = Path("/var/lib/freetv/state")
KODI_URL = os.environ.get("FREETV_KODI_URL", "http://127.0.0.1:8080/jsonrpc")
BASE = [sys.executable, "-m", "freetv", "--backend", "linux", "--state-dir", str(STATE)]


def rpc(method: str, params: dict[str, Any] | None = None) -> Any:
    body = json.dumps({"jsonrpc": "2.0", "id": method, "method": method, "params": params or {}}).encode()
    request = urllib.request.Request(KODI_URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        payload = json.loads(response.read())
    if "error" in payload:
        raise AssertionError(f"Kodi {method}: {payload['error']}")
    return payload["result"]


def cli(*arguments: str, check: bool = True) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    env = dict(os.environ, PYTHONPATH=str(ROOT), FREETV_MEDIA_DIR="/var/lib/freetv/media")
    result = subprocess.run(
        [*BASE, *arguments], cwd=ROOT, env=env, text=True, capture_output=True, timeout=40, check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"CLI failed: {result.args}\n{result.stdout}\n{result.stderr}")
    return result, json.loads(result.stdout)


def active_player() -> dict[str, Any]:
    players = rpc("Player.GetActivePlayers")
    assert players, "Kodi has no active player"
    return players[0]


def player_speed(player_id: int) -> int:
    return rpc("Player.GetProperties", {"playerid": player_id, "properties": ["speed"]})["speed"]


def player_position(player_id: int) -> float:
    clock = rpc("Player.GetProperties", {"playerid": player_id, "properties": ["time"]})["time"]
    return clock["hours"] * 3600 + clock["minutes"] * 60 + clock["seconds"] + clock["milliseconds"] / 1000


def mcp_check() -> list[dict[str, Any]]:
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "screen_observe", "arguments": {"detail": "summary"},
            "_meta": {"session_id": "mcp-live-acceptance"},
        }},
    ]
    env = dict(os.environ, PYTHONPATH=str(ROOT), FREETV_MEDIA_DIR="/var/lib/freetv/media")
    result = subprocess.run(
        [*BASE, "mcp"], cwd=ROOT, env=env, input="".join(json.dumps(item) + "\n" for item in requests),
        text=True, capture_output=True, timeout=30, check=True,
    )
    responses = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(responses) == 3, responses
    assert responses[0]["result"]["instructions"].startswith("Local FreeTV linux")
    names = {tool["name"] for tool in responses[1]["result"]["tools"]}
    assert names == {"app_launch", "media_search_play", "device_set_volume", "ui_notify", "screen_observe"}
    assert responses[2]["result"]["structuredContent"]["ok"], responses[2]
    return responses


def main() -> None:
    audit = STATE / "audit.jsonl"
    previous = len(audit.read_text().splitlines()) if audit.exists() else 0
    assert rpc("JSONRPC.Ping") == "pong"
    kodi = rpc("Application.GetProperties", {"properties": ["name", "version"]})

    _, launched_played = cli("run", "--text", "小飞，打开 Kodi 搜流浪地球", "--session-id", "live-acceptance")
    assert launched_played["ok"], launched_played
    media = next(item for item in launched_played["results"] if item["tool"] == "media.search_play")
    assert media["result"]["status"] == "playing", media
    player = active_player()
    assert player_speed(player["playerid"]) == 1
    deadline = time.monotonic() + 10
    playback_position = player_position(player["playerid"])
    while playback_position < 1 and time.monotonic() < deadline:
        time.sleep(0.2)
        playback_position = player_position(player["playerid"])
    assert playback_position >= 1, "Kodi playback did not advance"

    _, volume = cli("call", "device.set_volume", "--args", '{"volume":37}', "--session-id", "live-acceptance")
    assert volume["ok"] and volume["result"]["volume"] == 37, volume
    assert rpc("Application.GetProperties", {"properties": ["volume"]})["volume"] == 37

    blocked, high_volume = cli(
        "call", "device.set_volume", "--args", '{"volume":90}', "--session-id", "live-acceptance", check=False,
    )
    assert blocked.returncode == 1 and high_volume["error"]["code"] in {
        "CONFIRM_REQUIRED", "CONFIRM_DENIED", "CONFIRM_EXPIRED",
    }, high_volume
    assert rpc("Application.GetProperties", {"properties": ["volume"]})["volume"] == 37

    assert rpc("Input.ExecuteAction", {"action": "pause"}) == "OK"
    deadline = time.monotonic() + 10
    while player_speed(player["playerid"]) != 0 and time.monotonic() < deadline:
        time.sleep(0.2)
    assert player_speed(player["playerid"]) == 0, "Kodi did not pause"
    _, paused_observation = cli(
        "call", "screen.observe", "--args", '{"detail":"summary"}', "--session-id", "live-acceptance",
    )
    assert paused_observation["result"]["page"]["state"] == "paused", paused_observation
    assert rpc("Input.ExecuteAction", {"action": "play"}) == "OK"
    deadline = time.monotonic() + 10
    while player_speed(player["playerid"]) != 1 and time.monotonic() < deadline:
        time.sleep(0.2)
    assert player_speed(player["playerid"]) == 1, "Kodi did not resume"

    _, notification = cli(
        "call", "ui.notify", "--args", '{"text":"FreeTV VM 验收通过","kind":"toast","speak":false}',
        "--session-id", "live-acceptance",
    )
    assert notification["ok"] and notification["result"]["delivered"], notification
    _, observed = cli("call", "screen.observe", "--args", '{"detail":"summary"}', "--session-id", "live-acceptance")
    assert observed["ok"] and observed["result"]["page"]["state"] == "playing", observed
    mcp = mcp_check()

    lines = audit.read_text().splitlines()[previous:]
    events = [json.loads(line) for line in lines]
    assert any(event["event"] == "input.received" for event in events)
    completed = {
        event["tool"] for event in events
        if event["event"] == "tool.result" and event.get("result_status") == "ok"
    }
    assert {"app.launch", "media.search_play", "device.set_volume", "ui.notify", "screen.observe"} <= completed
    assert all(event.get("backend") in {None, "linux"} for event in events)

    evidence = {
        "ok": True, "kodi": kodi, "playback": media["result"]["playback"],
        "playback_position_sec": playback_position,
        "volume_readback": 37, "r2_fail_closed": True, "pause_speed": 0, "resume_speed": 1,
        "notification": notification["result"], "observation": observed["result"],
        "mcp": mcp, "new_audit_events": len(events), "audit_path": str(audit),
    }
    (STATE / "acceptance.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
