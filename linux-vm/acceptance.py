#!/usr/bin/env python3
"""Live Linux VM acceptance; requires provisioned Kodi and FreeTV services."""

from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path("/tmp/freetv")
STATE = Path("/var/lib/freetv/state")
ENV_FILE = Path("/etc/freetv/freetv.env")
KODI_URL = os.environ.get("FREETV_KODI_URL", "http://127.0.0.1:8080/jsonrpc")
WEB_PORT = int(os.environ.get("FREETV_WEB_PORT", "8090"))
BASE = [sys.executable, "-m", "freetv", "--backend", "linux", "--state-dir", str(STATE)]


def read_env_file() -> dict[str, str]:
    values: dict[str, str] = {}
    if not ENV_FILE.is_file():
        return values
    for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key.strip()] = value
    return values


def apply_env_file() -> None:
    for key, value in read_env_file().items():
        os.environ.setdefault(key, value)


def rpc(method: str, params: dict[str, Any] | None = None) -> Any:
    body = json.dumps({"jsonrpc": "2.0", "id": method, "method": method, "params": params or {}}).encode()
    request = urllib.request.Request(KODI_URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        payload = json.loads(response.read())
    if "error" in payload:
        raise AssertionError(f"Kodi {method}: {payload['error']}")
    return payload["result"]


def cli(
    *arguments: str, check: bool = True, env_extra: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    env = dict(os.environ, PYTHONPATH=str(ROOT), FREETV_MEDIA_DIR="/var/lib/freetv/media")
    if env_extra:
        env.update(env_extra)
    result = subprocess.run(
        [*BASE, *arguments], cwd=ROOT, env=env, text=True, capture_output=True, timeout=40, check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"CLI failed: {result.args}\n{result.stdout}\n{result.stderr}")
    return result, json.loads(result.stdout)


def web_request(
    method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None
) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", WEB_PORT, timeout=15)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def web_json(method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any], str]:
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if body else {}
    status, raw = web_request(method, path, body, headers)
    text = raw.decode("utf-8")
    return status, json.loads(text), text


def active_player() -> dict[str, Any]:
    players = rpc("Player.GetActivePlayers")
    assert players, "Kodi has no active player"
    return players[0]


def player_file(player_id: int) -> str:
    item = rpc("Player.GetItem", {"playerid": player_id, "properties": ["file"]}).get("item", {})
    return str(item.get("file", ""))


def wait_player_file(player_id: int, needle: str, seconds: float = 15) -> str:
    """Wait until the active player reports the expected media (Kodi switches
    players asynchronously, so the previous channel can still be active right
    after a Player.Open round trip)."""
    deadline = time.monotonic() + seconds
    file_url = player_file(player_id)
    while needle not in file_url and time.monotonic() < deadline:
        time.sleep(0.2)
        file_url = player_file(player_id)
    return file_url


def player_speed(player_id: int) -> int:
    return rpc("Player.GetProperties", {"playerid": player_id, "properties": ["speed"]})["speed"]


def player_position(player_id: int) -> float:
    clock = rpc("Player.GetProperties", {"playerid": player_id, "properties": ["time"]})["time"]
    return clock["hours"] * 3600 + clock["minutes"] * 60 + clock["seconds"] + clock["milliseconds"] / 1000


def wait_position(player_id: int, minimum: float, seconds: float = 15) -> float:
    deadline = time.monotonic() + seconds
    position = player_position(player_id)
    while position < minimum and time.monotonic() < deadline:
        time.sleep(0.2)
        position = player_position(player_id)
    return position


def wav_header_ok(payload: bytes) -> bool:
    return len(payload) > 44 and payload[:4] == b"RIFF" and payload[8:12] == b"WAVE"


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


def gaming_check() -> dict[str, Any]:
    """Real TV↔gaming mode switch on the shared Xvfb :99 display."""
    # Put Kodi into a known playing state so launch can pause it and stop can resume it.
    _, played = cli(
        "call", "media.search_play", "--args",
        '{"query":"流浪地球","provider":"local","autoplay":true}', "--session-id", "live-gaming",
    )
    assert played["ok"] and played["result"]["status"] == "playing", played
    player = active_player()
    assert player_speed(player["playerid"]) == 1, "Kodi is not playing before gaming mode"

    status, gaming_status, _ = web_json("GET", "/api/gaming/status")
    # Start from a clean TV state even if an older game process is still alive.
    if gaming_status.get("mode") == "gaming":
        web_json("POST", "/api/gaming/stop", {})
        time.sleep(0.5)
        status, gaming_status, _ = web_json("GET", "/api/gaming/status")
    assert status == 200 and gaming_status["ok"], gaming_status
    assert gaming_status["retroarch"]["installed"], gaming_status
    assert gaming_status["retroarch"]["version"], gaming_status
    cores = gaming_status["cores"]
    assert cores, "no libretro cores installed"
    games = gaming_status["games"]
    assert any(game["id"] == "freetv-homebrew" for game in games), games
    assert gaming_status["mode"] == "tv", gaming_status

    status, launched, _ = web_json("POST", "/api/gaming/launch", {"game": "freetv-homebrew"})
    assert status == 200 and launched["ok"] and launched["mode"] == "gaming", launched
    assert launched["core"] == "nestopia", launched
    assert launched["kodi"]["paused"] is True, launched
    gaming_now = {}
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        status, gaming_now, _ = web_json("GET", "/api/gaming/status")
        if gaming_now.get("mode") == "gaming" and gaming_now["running"].get("window_ready"):
            break
        time.sleep(0.3)
    assert gaming_now.get("mode") == "gaming", gaming_now

    # The Xvfb :99 frame must show the real game, not a black screen.
    game_png = STATE / "game-screen.png"
    display_env = dict(os.environ, DISPLAY=":99", XAUTHORITY=str(STATE / "Xauthority"), HOME="/var/lib/freetv")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "x11grab", "-video_size", "1280x720",
         "-i", ":99", "-frames:v", "1", str(game_png)],
        env=display_env, check=True, timeout=30,
    )
    assert game_png.stat().st_size > 10_000, game_png
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(game_png), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, timeout=60, check=False,
    ).stdout
    mean = sum(raw) / max(1, len(raw))
    assert len(raw) > 1_000_000 and mean > 5.0, f"game frame looks black (mean={mean:.2f})"

    input_results = {}
    for action in ("right", "down", "a", "pause", "pause"):
        status, result, _ = web_json("POST", "/api/gaming/input", {"action": action, "hold_ms": 120})
        assert status == 200 and result["ok"], result
        input_results[action] = result["method"]

    status, config, _ = web_json("POST", "/api/gaming/config", {"updates": {"video_vsync": "false"}})
    assert status == 200 and config["ok"] and config["updated"] == {"video_vsync": "false"}, config
    status, config_read, _ = web_json("POST", "/api/gaming/config", {})
    assert status == 200 and config_read["config"]["video_vsync"] == "false", config_read
    assert config_read["config"]["config_save_on_exit"] == "false", config_read

    status, stopped, _ = web_json("POST", "/api/gaming/stop", {})
    assert status == 200 and stopped["ok"] and stopped["mode"] == "tv", stopped
    assert stopped["stopped"] is True, stopped
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        status, gaming_now, _ = web_json("GET", "/api/gaming/status")
        if gaming_now.get("mode") == "tv":
            break
        time.sleep(0.3)
    assert gaming_now.get("mode") == "tv", gaming_now
    assert rpc("JSONRPC.Ping") == "pong"
    restored_player = active_player()
    deadline = time.monotonic() + 15
    speed = player_speed(restored_player["playerid"])
    while speed != 1 and time.monotonic() < deadline:
        time.sleep(0.2)
        speed = player_speed(restored_player["playerid"])
    assert speed == 1, "Kodi playback was not resumed after gaming mode"
    # RetroArch must not rewrite the managed config on exit.
    status, config_after, _ = web_json("POST", "/api/gaming/config", {})
    assert status == 200 and config_after["config"]["config_save_on_exit"] == "false", config_after
    assert config_after["config"]["input_player1_start"] == "return", config_after

    return {
        "ok": True,
        "game": "freetv-homebrew",
        "core": launched["core"],
        "pid": launched["pid"],
        "cores": [core["name"] for core in cores],
        "game_frame_mean": round(mean, 2),
        "inputs": input_results,
        "config_updated": config["updated"],
        "kodi_resumed": speed == 1,
        "stopped": True,
    }


def main() -> None:
    apply_env_file()
    jellyfin_key = os.environ.get("FREETV_JELLYFIN_API_KEY", "")
    assert jellyfin_key, "FREETV_JELLYFIN_API_KEY is not configured in /etc/freetv/freetv.env"
    audit = STATE / "audit.jsonl"
    previous = len(audit.read_text().splitlines()) if audit.exists() else 0
    assert rpc("JSONRPC.Ping") == "pong"
    kodi = rpc("Application.GetProperties", {"properties": ["name", "version"]})

    _, launched_played = cli("run", "--text", "小飞，打开 Kodi 搜流浪地球", "--session-id", "live-acceptance")
    assert launched_played["ok"], launched_played
    media = next(item for item in launched_played["results"] if item["tool"] == "media.search_play")
    assert media["result"]["status"] == "playing", media
    auto_notify = next(item for item in launched_played["results"] if item["tool"] == "ui.notify")
    assert auto_notify["result"]["spoke"] is True, auto_notify
    assert auto_notify["result"]["tts"]["artifact"].startswith("tts/"), auto_notify
    player = active_player()
    assert player_speed(player["playerid"]) == 1
    playback_position = wait_position(player["playerid"], 1.0)
    assert playback_position >= 1, "Kodi playback did not advance"

    _, ambiguous = cli("run", "--text", "小飞，播放流浪", "--session-id", "live-acceptance-ambig")
    assert ambiguous["ok"], ambiguous
    ambiguous_media = next(item for item in ambiguous["results"] if item["tool"] == "media.search_play")
    assert ambiguous_media["result"]["status"] == "candidates_required", ambiguous_media
    assert len(ambiguous_media["result"]["candidates"]) >= 2, ambiguous_media
    expected_title = ambiguous_media["result"]["candidates"][1]["title"]
    _, selected = cli("run", "--text", "第二个", "--session-id", "live-acceptance-ambig")
    assert selected["ok"], selected
    selected_media = next(item for item in selected["results"] if item["tool"] == "media.search_play")
    assert selected_media["result"]["status"] == "playing", selected_media
    assert selected_media["result"]["playback"]["title"] == expected_title, selected_media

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

    # Exercise a real probed channel from /var/lib/freetv/iptv/live.m3u.
    live_path = Path("/var/lib/freetv/iptv/live.m3u")
    assert live_path.is_file() and "#EXTINF" in live_path.read_text(encoding="utf-8"), "no live IPTV playlist"
    _, host_library, _ = web_json("GET", "/api/library")
    real_channels = host_library.get("channels", [])
    assert real_channels, "no real IPTV channels in /api/library"
    channel_expected = real_channels[0]["title"]
    channel_args = json.dumps({"query": channel_expected, "provider": "iptv", "autoplay": True}, ensure_ascii=False)
    _, channel = cli("call", "media.search_play", "--args", channel_args, "--session-id", "live-acceptance")
    assert channel["ok"], channel
    channel_result = channel["result"]
    assert channel_result["status"] == "playing", channel_result
    assert channel_result["provider"] == "iptv", channel_result
    assert channel_result["playback"]["title"] == channel_expected, channel_result
    channel_player = active_player()
    assert player_speed(channel_player["playerid"]) == 1
    channel_position = wait_position(channel_player["playerid"], 1.0)
    assert channel_position >= 1, "IPTV channel playback did not advance"
    channel_media = {"result": channel_result}
    remote_results = {}
    for action, method in (("home", "Input.Home"), ("right", "Input.Right"), ("select", "Input.Select")):
        remote_status, remote_payload, _ = web_json(
            "POST", "/api/remote", {"action": action, "session_id": "live-remote"},
        )
        assert remote_status == 200 and remote_payload.get("ok"), remote_payload
        assert remote_payload["remote"]["method"] == method, remote_payload
        assert remote_payload["remote"]["result"] == "OK", remote_payload
        remote_results[action] = remote_payload["remote"]
    for _ in range(2):
        mute_status, mute_payload, _ = web_json("POST", "/api/remote", {"action": "mute", "session_id": "live-remote"})
        assert mute_status == 200 and mute_payload.get("ok"), mute_payload
        remote_results.setdefault("mute_states", []).append(mute_payload["remote"]["muted"])

    _, notification = cli(
        "call", "ui.notify", "--args", '{"text":"FreeTV VM 验收通过","kind":"toast","speak":false}',
        "--session-id", "live-acceptance",
    )
    assert notification["ok"] and notification["result"]["delivered"], notification
    _, observed = cli("call", "screen.observe", "--args", '{"detail":"summary"}', "--session-id", "live-acceptance")
    assert observed["ok"] and observed["result"]["page"]["state"] == "playing", observed
    mcp = mcp_check()

    # Jellyfin thin adapter against the local fake Jellyfin HTTP server.
    _, jellyfin_played = cli(
        "call", "media.search_play", "--args",
        '{"query":"星际穿越","provider":"jellyfin","autoplay":true}', "--session-id", "live-jellyfin",
    )
    assert jellyfin_played["ok"], jellyfin_played
    jellyfin_result = jellyfin_played["result"]
    assert jellyfin_result["provider"] == "jellyfin", jellyfin_result
    assert jellyfin_result["status"] == "playing", jellyfin_result
    assert jellyfin_result["playback"]["title"] == "星际穿越", jellyfin_result
    jellyfin_player = active_player()
    stream_url = wait_player_file(jellyfin_player["playerid"], "/Videos/jf-movie-1/stream")
    assert player_speed(jellyfin_player["playerid"]) == 1
    assert "/Videos/jf-movie-1/stream" in stream_url, stream_url
    # Kodi may normalize Player.GetItem's file URL to drop the query after opening; the
    # fake Jellyfin server rejects stream requests without api_key, so advancing playback
    # still proves the authenticated stream URL was used.
    if "?" in stream_url:
        assert "static=true" in stream_url and "api_key=" in stream_url, stream_url
    jellyfin_position = wait_position(jellyfin_player["playerid"], 0.5)
    assert jellyfin_position >= 0.5, "Jellyfin stream playback did not advance"
    jellyfin_stdout = json.dumps(jellyfin_played, ensure_ascii=False)
    assert jellyfin_key not in jellyfin_stdout and "api_key" not in jellyfin_stdout
    stream_redacted = stream_url.replace(jellyfin_key, "<redacted>")
    assert jellyfin_key not in stream_redacted

    status, library, library_raw = web_json("GET", "/api/library")
    assert status == 200 and library.get("ok"), library
    jellyfin_library = library.get("jellyfin", [])
    assert any(item["title"] == "星际穿越" for item in jellyfin_library), library
    assert jellyfin_key not in library_raw and "api_key" not in library_raw

    # Real offline TTS: espeak-ng synthesizes a WAV under the state dir.
    espeak = shutil.which("espeak-ng")
    assert espeak, "espeak-ng is not installed"
    espeak_version = subprocess.run([espeak, "--version"], text=True, capture_output=True, timeout=10, check=False)
    tts_text = json.dumps({"text": "小飞语音反馈验收", "speak": True}, ensure_ascii=False)
    _, tts_notice = cli(
        "call", "ui.notify", "--args", tts_text, "--session-id", "live-voice", "--call-id", "live-tts-proof"
    )
    assert tts_notice["ok"], tts_notice
    assert tts_notice["result"]["spoke"] is True, tts_notice
    tts_info = tts_notice["result"]["tts"]
    assert tts_info["backend"] in {"espeak", "command"}, tts_notice
    assert tts_info["artifact"].startswith("tts/"), tts_notice
    tts_wav = STATE / tts_info["artifact"]
    assert tts_wav.is_file(), tts_info
    tts_bytes = tts_wav.read_bytes()
    assert wav_header_ok(tts_bytes), tts_info
    assert tts_info["bytes"] == len(tts_bytes), tts_info

    # Offline voice loop: real WAV -> command ASR -> session(source="voice").
    voice_wav = STATE / "voice-input.wav"
    synth = subprocess.run(
        [espeak, "-w", str(voice_wav), "--stdin"], input="FreeTV voice acceptance",
        text=True, capture_output=True, timeout=20, check=False,
    )
    assert synth.returncode == 0, synth.stderr
    voice_payload = voice_wav.read_bytes()
    assert wav_header_ok(voice_payload)
    fake_asr = ROOT / "tests" / "fake_asr.py"
    voice_env = {
        "FREETV_ASR_BACKEND": "command",
        "FREETV_ASR_COMMAND": f"{sys.executable} {fake_asr}",
        "FREETV_FAKE_ASR_TEXT": "小飞，播放 星际穿越",
    }
    _, voice_result = cli(
        "voice", "--wav", str(voice_wav), "--session-id", "live-voice-cli", env_extra=voice_env
    )
    assert voice_result["ok"], voice_result
    assert voice_result["transcript"] == "小飞，播放 星际穿越", voice_result
    assert voice_result["voice"]["backend"] == "command", voice_result
    assert voice_result["response"] == "已在 Kodi 播放星际穿越", voice_result
    voice_media = next(item for item in voice_result["results"] if item["tool"] == "media.search_play")
    assert voice_media["result"]["status"] == "playing", voice_media
    assert voice_media["result"]["playback"]["title"] == "星际穿越", voice_media

    bad_wav = STATE / "bad-voice.wav"
    bad_wav.write_bytes(b"not a wav")
    bad_cli, bad_result = cli(
        "voice", "--wav", str(bad_wav), "--session-id", "live-voice-bad", env_extra=voice_env, check=False
    )
    assert bad_cli.returncode == 1 and bad_result["error"]["code"] == "INVALID_ARGUMENT", bad_result

    # Web Remote /api/voice accepts the same raw WAV and runs the voice pipeline.
    voice_status, voice_raw = web_request(
        "POST", "/api/voice?session_id=live-web-voice", voice_payload, {"Content-Type": "audio/wav"}
    )
    assert voice_status == 200, voice_raw
    web_voice = json.loads(voice_raw)
    assert web_voice["ok"], web_voice
    assert web_voice["transcript"] == "小飞，打开 Kodi", web_voice
    assert web_voice["response"] == "已打开 Kodi", web_voice
    web_notify = next(item for item in web_voice["results"] if item["tool"] == "ui.notify")
    assert web_notify["result"]["spoke"] is True, web_voice
    assert jellyfin_key not in voice_raw.decode("utf-8") and "api_key" not in voice_raw.decode("utf-8")

    gaming = gaming_check()

    lines = audit.read_text().splitlines()[previous:]
    events = [json.loads(line) for line in lines]
    new_audit_text = "\n".join(lines)
    assert jellyfin_key not in new_audit_text, "Jellyfin API key leaked into audit log"
    assert "api_key" not in new_audit_text, "api_key query leaked into audit log"
    assert any(event["event"] == "input.received" for event in events)
    assert any(
        event["event"] == "input.received" and event.get("args_redacted", {}).get("source") == "voice"
        for event in events
    ), "voice source audit event missing"
    tts_events = [
        event for event in events
        if event["event"] == "feedback.tts" and event.get("args_redacted", {}).get("spoke") is True
    ]
    assert tts_events, "feedback.tts audit event with spoke=True missing"
    completed = {
        event["tool"] for event in events
        if event["event"] == "tool.result" and event.get("result_status") == "ok"
    }
    assert {"app.launch", "media.search_play", "device.set_volume", "ui.notify", "screen.observe"} <= completed
    assert all(event.get("backend") in {None, "linux"} for event in events)

    evidence = {
        "ok": True, "kodi": kodi, "playback": media["result"]["playback"],
        "playback_position_sec": playback_position,
        "ambiguous_candidates": ambiguous_media["result"]["candidates"],
        "ambiguous_selected": selected_media["result"]["playback"],
        "iptv_channel": channel_media["result"]["playback"],
        "iptv_playback_position_sec": channel_position,
        "remote": remote_results,
        "volume_readback": 37, "r2_fail_closed": True, "pause_speed": 0, "resume_speed": 1,
        "notification": notification["result"], "observation": observed["result"],
        "mcp": mcp,
        "jellyfin": {
            "playback": jellyfin_result["playback"],
            "position_sec": jellyfin_position,
            "stream_redacted": stream_redacted,
            "library_titles": [item["title"] for item in jellyfin_library],
            "redaction_ok": True,
        },
        "tts": {
            "backend": tts_info["backend"], "artifact": tts_info["artifact"],
            "bytes": tts_info["bytes"], "played": tts_info["played"],
            "espeak_version": (espeak_version.stdout or espeak_version.stderr).strip(),
            "auto_notify_spoke": auto_notify["result"]["spoke"],
            "web_voice_spoke": web_notify["result"]["spoke"],
        },
        "voice_cli": {
            "transcript": voice_result["transcript"],
            "response": voice_result["response"],
            "voice": voice_result["voice"],
            "played_title": voice_media["result"]["playback"]["title"],
            "invalid_wav_code": bad_result["error"]["code"],
        },
        "voice_web": {
            "transcript": web_voice["transcript"], "response": web_voice["response"],
            "spoke": web_notify["result"]["spoke"],
        },
        "gaming": gaming,
        "new_audit_events": len(events), "audit_path": str(audit),
        "audit_redaction_ok": True,
    }
    serialized = json.dumps(evidence, ensure_ascii=False)
    assert jellyfin_key not in serialized, "API key leaked into acceptance evidence"
    (STATE / "acceptance.json").write_text(serialized + "\n")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
