#!/bin/bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
VM_NAME=${FREETV_VM_NAME:-freetv-linux}
EVIDENCE_DIR=${FREETV_EVIDENCE_DIR:-$ROOT/.freetv-evidence}
mkdir -p "$EVIDENCE_DIR"

stop_fake_jellyfin() {
  limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv sh -c 'if [ -f /var/lib/freetv/state/fake-jellyfin.pid ]; then kill "$(cat /var/lib/freetv/state/fake-jellyfin.pid)" 2>/dev/null || true; rm -f /var/lib/freetv/state/fake-jellyfin.pid; fi' >/dev/null 2>&1 || true
}
trap stop_fake_jellyfin EXIT

for attempt in {1..90}; do
  if curl --fail --silent --max-time 2 http://127.0.0.1:8090/api/status >/dev/null 2>&1 \
    && curl --fail --silent --max-time 2 -H 'Content-Type: application/json' \
      -d '{"jsonrpc":"2.0","id":"ready","method":"JSONRPC.Ping"}' \
      http://127.0.0.1:8080/jsonrpc 2>/dev/null | grep -q pong; then
    break
  fi
  sleep 1
done
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8090/api/status >"$EVIDENCE_DIR/web-ready.json"

# Real TV screen: noVNC endpoint on the host and both services active in the VM.
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:6080/vnc.html >"$EVIDENCE_DIR/host-novnc.html"
limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv sh -c 'systemctl is-active freetv-kodi freetv-vnc freetv-web' >"$EVIDENCE_DIR/guest-services-active.txt"
limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv sh -c 'systemctl status freetv-kodi freetv-vnc --no-pager -l' >"$EVIDENCE_DIR/guest-services-status.txt" 2>&1 || true

stop_fake_jellyfin
curl --fail --silent --show-error --max-time 10 http://127.0.0.1:8090/api/library >"$EVIDENCE_DIR/host-web-library-degraded.json"
python3 - "$EVIDENCE_DIR/host-web-library-degraded.json" <<'PY'
import json
import sys
from pathlib import Path

raw = Path(sys.argv[1]).read_text(encoding="utf-8")
data = json.loads(raw)
assert data["ok"], data
assert data.get("jellyfin") == [], data
assert "api_key" not in raw, "api_key leaked in degraded /api/library"
summary = {
    "ok": True,
    "degraded_jellyfin": data.get("jellyfin"),
    "media_titles": [item["title"] for item in data.get("media", [])],
}
print(json.dumps(summary, ensure_ascii=False))
PY

limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv sh -c 'cd /tmp/freetv && PYTHONPATH=/tmp/freetv nohup python3 -m tests.fake_jellyfin --port 8096 --env-file /etc/freetv/freetv.env --media "/var/lib/freetv/media/星际穿越.mp4" </dev/null >/var/lib/freetv/state/fake-jellyfin.log 2>&1 & echo $! > /var/lib/freetv/state/fake-jellyfin.pid'
fake_code=""
for attempt in {1..30}; do
  fake_code=$(limactl shell --workdir /tmp "$VM_NAME" -- curl --silent --output /dev/null --write-out '%{http_code}' --max-time 2 http://127.0.0.1:8096/Items || true)
  if [[ $fake_code == "401" ]]; then
    break
  fi
  sleep 0.5
done
if [[ $fake_code != "401" ]]; then
  echo "fake Jellyfin server did not become ready (last status: $fake_code)" >&2
  limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv cat /var/lib/freetv/state/fake-jellyfin.log >&2 || true
  exit 1
fi

limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv env \
  PYTHONPATH=/tmp/freetv FREETV_MEDIA_DIR=/var/lib/freetv/media \
  python3 /tmp/freetv/linux-vm/acceptance.py | tee "$EVIDENCE_DIR/guest-acceptance.json"

DOCTOR_RC=0
limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv env HOME=/var/lib/freetv \
  /opt/freetv/bin/freetv doctor --json >"$EVIDENCE_DIR/guest-doctor.json" 2>"$EVIDENCE_DIR/guest-doctor.stderr" || DOCTOR_RC=$?
printf '%s\n' "$DOCTOR_RC" >"$EVIDENCE_DIR/guest-doctor-exit.txt"
{
  limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv env HOME=/var/lib/freetv \
    bash /tmp/freetv/scripts/install-fcitx5-voice-input.sh --check --home /var/lib/freetv 2>&1 || true
  limactl shell --workdir /tmp "$VM_NAME" -- sh -c 'fcitx5 --version 2>&1 || true; ls -l /usr/lib/*/fcitx5/voice-input-addon.so 2>&1 || true; ls -l /usr/share/fcitx5/addon/voiceinput.conf 2>&1 || true' 2>&1 || true
} >"$EVIDENCE_DIR/guest-fcitx5-check.txt"

curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"host-ping","method":"JSONRPC.Ping"}' \
  http://127.0.0.1:8080/jsonrpc | tee "$EVIDENCE_DIR/host-kodi-ping.json"

curl --fail --silent --show-error --max-time 10 \
  http://127.0.0.1:8090/api/library >"$EVIDENCE_DIR/host-web-library.json"
IPTV_CHANNEL=$(python3 - "$EVIDENCE_DIR/host-web-library.json" <<'CHANNEL'
import json
import sys
from pathlib import Path

library = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
channels = library.get("channels", [])
if not channels:
    raise SystemExit("no real IPTV channels in /api/library")
print(channels[0]["title"])
CHANNEL
)
printf '%s\n' "$IPTV_CHANNEL" >"$EVIDENCE_DIR/host-iptv-channel.txt"
PLAY_PAYLOAD=$(python3 - "$IPTV_CHANNEL" <<'PAYLOAD'
import json
import sys
print(json.dumps({
    "tool": "media.search_play",
    "arguments": {"query": sys.argv[1], "provider": "iptv", "autoplay": True},
    "session_id": "host-library",
}, ensure_ascii=False))
PAYLOAD
)
curl --fail --silent --show-error --max-time 15 \
  -H 'Content-Type: application/json' \
  -d "$PLAY_PAYLOAD" \
  http://127.0.0.1:8090/api/tool | tee "$EVIDENCE_DIR/host-web-iptv-play.json"

for action in home right select; do
  curl --fail --silent --show-error --max-time 10 \
    -H 'Content-Type: application/json' \
    -d "{\"action\":\"$action\",\"session_id\":\"host-remote\"}" \
    "http://127.0.0.1:8090/api/remote" >"$EVIDENCE_DIR/host-remote-$action.json"
done

# Capture a real frame from Xvfb :99 for the playing TV picture.
limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv sh -c \
  'DISPLAY=:99 XAUTHORITY=/var/lib/freetv/state/Xauthority ffmpeg -y -loglevel error -f x11grab -video_size 1280x720 -i :99 -frames:v 1 /var/lib/freetv/state/tv-evidence.png'
limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv cat /var/lib/freetv/state/tv-evidence.png >"$EVIDENCE_DIR/tv-screen.png"

# Gaming mode evidence: the guest acceptance captures the real RetroArch frame
# from Xvfb :99 into game-screen.png; copy it out and record the gaming status.
limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv cat /var/lib/freetv/state/game-screen.png >"$EVIDENCE_DIR/game-screen.png"
curl --fail --silent --show-error --max-time 10 \
  http://127.0.0.1:8090/api/gaming/status >"$EVIDENCE_DIR/host-web-gaming-status.json"

curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' \
  -d '{"text":"现在播放状态","session_id":"host-acceptance"}' \
  http://127.0.0.1:8090/api/command | tee "$EVIDENCE_DIR/host-web-command.json"

curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' \
  -d '{"text":"小飞，播放流浪地球","session_id":"host-voice-text"}' \
  http://127.0.0.1:8090/api/command | tee "$EVIDENCE_DIR/host-web-voice-text.json"

curl --fail --silent --show-error --max-time 10 \
  http://127.0.0.1:8090/api/status >"$EVIDENCE_DIR/host-web-status.json"

curl --fail --silent --show-error --max-time 10 \
  http://127.0.0.1:8090/api/agent/status >"$EVIDENCE_DIR/host-web-agent-status.json"
curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' -d '{"backend":"rules"}' \
  http://127.0.0.1:8090/api/agent/backend >"$EVIDENCE_DIR/host-web-agent-rules.json"
curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' -d '{"backend":"auto"}' \
  http://127.0.0.1:8090/api/agent/backend >"$EVIDENCE_DIR/host-web-agent-auto.json"

curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' \
  -d '{"tool":"media.search_play","arguments":{"query":"星际穿越","provider":"jellyfin","autoplay":true},"session_id":"host-jellyfin"}' \
  http://127.0.0.1:8090/api/tool | tee "$EVIDENCE_DIR/host-web-jellyfin-play.json"

limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv cat /var/lib/freetv/state/voice-input.wav >"$EVIDENCE_DIR/voice-input.wav"
curl --fail --silent --show-error --max-time 30 -X POST -H 'Content-Type: audio/wav' \
  --data-binary @"$EVIDENCE_DIR/voice-input.wav" \
  'http://127.0.0.1:8090/api/voice?session_id=host-voice' | tee "$EVIDENCE_DIR/host-web-voice.json"

curl --fail --silent --show-error --max-time 10 \
  'http://127.0.0.1:8090/api/audit?limit=100' >"$EVIDENCE_DIR/host-web-audit.json"

python3 - "$EVIDENCE_DIR" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
ping = json.loads((root / "host-kodi-ping.json").read_text())
library_raw = (root / "host-web-library.json").read_text()
library = json.loads(library_raw)
degraded_raw = (root / "host-web-library-degraded.json").read_text()
degraded = json.loads(degraded_raw)
iptv_play_raw = (root / "host-web-iptv-play.json").read_text()
iptv_play = json.loads(iptv_play_raw)
jellyfin_play_raw = (root / "host-web-jellyfin-play.json").read_text()
jellyfin_play = json.loads(jellyfin_play_raw)
voice_raw = (root / "host-web-voice.json").read_text()
voice = json.loads(voice_raw)
command = json.loads((root / "host-web-command.json").read_text())
voice_text = json.loads((root / "host-web-voice-text.json").read_text())
doctor = json.loads((root / "guest-doctor.json").read_text())
doctor_checks = {check["name"]: check for check in doctor["checks"]}
fcitx5_check = (root / "guest-fcitx5-check.txt").read_text()
status = json.loads((root / "host-web-status.json").read_text())
agent_status = json.loads((root / "host-web-agent-status.json").read_text())
agent_rules = json.loads((root / "host-web-agent-rules.json").read_text())
agent_auto = json.loads((root / "host-web-agent-auto.json").read_text())
audit = json.loads((root / "host-web-audit.json").read_text())
gaming_status = json.loads((root / "host-web-gaming-status.json").read_text())
guest = json.loads((root / "guest-acceptance.json").read_text())
voice_wav = (root / "voice-input.wav").read_bytes()
assert ping["result"] == "pong", ping
novnc = (root / "host-novnc.html").read_text(encoding="utf-8")
assert "noVNC" in novnc or "vnc.html" in novnc, "noVNC page missing"
services = (root / "guest-services-active.txt").read_text(encoding="utf-8").split()
assert services == ["active", "active", "active"], services
for action in ("home", "right", "select"):
    remote = json.loads((root / f"host-remote-{action}.json").read_text(encoding="utf-8"))
    assert remote.get("ok") and remote["remote"]["result"] == "OK", remote
png = (root / "tv-screen.png").read_bytes()
assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 10_000, "tv screenshot invalid"
game_png = (root / "game-screen.png").read_bytes()
assert game_png[:8] == b"\x89PNG\r\n\x1a\n" and len(game_png) > 10_000, "game screenshot invalid"
assert guest["gaming"]["ok"] and guest["gaming"]["game"] == "freetv-homebrew", guest["gaming"]
assert guest["gaming"]["core"] == "nestopia" and guest["gaming"]["kodi_resumed"], guest["gaming"]
assert guest["gaming"]["game_frame_mean"] > 5.0, guest["gaming"]
assert set(guest["gaming"]["inputs"].values()) <= {"xdotool", "retroarch-udp"}, guest["gaming"]
assert gaming_status["ok"] and gaming_status["mode"] == "tv", gaming_status
assert gaming_status["retroarch"]["installed"], gaming_status
assert gaming_status["cores"], gaming_status
assert any(game["id"] == "freetv-homebrew" for game in gaming_status["games"]), gaming_status
assert degraded["ok"] and degraded.get("jellyfin") == [], degraded
assert library["ok"] and library["media"] and library["channels"], library
iptv_channel = (root / "host-iptv-channel.txt").read_text(encoding="utf-8").strip()
assert any(item["title"] == iptv_channel for item in library["channels"]), library
assert any(item["title"] == "星际穿越" for item in library.get("jellyfin", [])), library
for raw in (library_raw, degraded_raw, iptv_play_raw, jellyfin_play_raw, voice_raw):
    assert "api_key" not in raw, "api_key leaked into host web response"
assert iptv_play["ok"] and iptv_play["result"]["provider"] == "iptv", iptv_play
assert iptv_play["result"]["playback"]["title"] == iptv_channel, iptv_play
assert jellyfin_play["ok"] and jellyfin_play["result"]["provider"] == "jellyfin", jellyfin_play
assert jellyfin_play["result"]["status"] == "playing", jellyfin_play
assert jellyfin_play["result"]["playback"]["title"] == "星际穿越", jellyfin_play
assert len(voice_wav) > 44 and voice_wav[:4] == b"RIFF" and voice_wav[8:12] == b"WAVE", "voice input wav invalid"
assert voice["ok"] and voice.get("transcript"), voice
assert voice["response"] == "已打开 Kodi", voice
voice_notify = next((item for item in voice["results"] if item["tool"] == "ui.notify"), None)
assert voice_notify and voice_notify["result"]["spoke"] is True, voice
assert command["ok"], command
assert voice_text["ok"], voice_text
voice_play = next(
    (
        item["result"]["playback"]
        for item in voice_text.get("results", [])
        if item.get("ok") and isinstance(item.get("result"), dict) and item["result"].get("playback")
    ),
    None,
)
assert voice_play and voice_play["title"] == "流浪地球", voice_text
assert doctor["ok"], doctor
assert (root / "guest-doctor-exit.txt").read_text().strip() == "0"
for name in ("kodi", "web", "jellyfin", "tts", "asr", "systemd"):
    assert doctor_checks[name]["status"] == "ok", doctor_checks[name]
assert doctor_checks["fcitx5"]["status"] in {"ok", "warn"}, doctor_checks["fcitx5"]
assert "config_main=present" in fcitx5_check and "config_volcengine=present" in fcitx5_check, fcitx5_check
assert "api_key" not in json.dumps(doctor), "api_key leaked into doctor report"
assert status["ok"] and status["observation"]["page"]["state"] == "playing", status
assert set(agent_status["backends"]) >= {"rules", "orca", "pi", "magpie"}, agent_status
assert agent_status["active_backend"] in {"rules", "orca", "pi", "magpie"}, agent_status
assert agent_status["mcp_tool_count"] > 0, agent_status
assert agent_rules["active_backend"] == "rules", agent_rules
assert agent_auto["active_backend"] in {"rules", "orca", "pi", "magpie"}, agent_auto
assert command.get("planner", {}).get("used") in {"rules", "orca", "pi", "magpie"}, command
assert agent_status.get("config_path")
assert any(event["event"] == "tool.result" for event in audit["events"])
assert any(
    event["event"] == "feedback.tts" and event.get("args_redacted", {}).get("spoke") is True
    for event in audit["events"]
), "host audit has no spoken feedback.tts event"
summary = {
    "ok": True,
    "host_kodi_ping": ping["result"],
    "host_library_degraded_jellyfin": degraded.get("jellyfin"),
    "host_library_media": [item["title"] for item in library["media"]],
    "host_library_channels": [item["title"] for item in library["channels"]],
    "host_library_jellyfin": [item["title"] for item in library.get("jellyfin", [])],
    "host_web_iptv_channel": iptv_channel,
    "host_web_iptv_playback": iptv_play["result"]["playback"],
    "host_novnc": True,
    "guest_services_active": services,
    "host_remote": "home/right/select OK",
    "tv_screen_png_bytes": len(png),
    "game_screen_png_bytes": len(game_png),
    "gaming": {
        "ok": guest["gaming"]["ok"], "game": guest["gaming"]["game"],
        "core": guest["gaming"]["core"], "game_frame_mean": guest["gaming"]["game_frame_mean"],
        "inputs": guest["gaming"]["inputs"], "kodi_resumed": guest["gaming"]["kodi_resumed"],
        "host_mode": gaming_status["mode"],
        "cores": [core["name"] for core in gaming_status["cores"]],
    },
    "host_web_jellyfin_playback": jellyfin_play["result"]["playback"],
    "host_web_voice_transcript": voice["transcript"],
    "host_web_voice_response": voice["response"],
    "host_web_voice_spoke": voice_notify["result"]["spoke"],
    "host_web_command": command["response"],
    "host_web_voice_text": voice_play,
    "guest_doctor_ok": doctor["ok"],
    "guest_doctor_checks": {name: check["status"] for name, check in doctor_checks.items()},
    "guest_fcitx5": doctor_checks["fcitx5"],
    "agent_active_backend": agent_status["active_backend"],
    "agent_mcp_tool_count": agent_status["mcp_tool_count"],
    "host_web_player": status["observation"]["page"],
    "audit_events_returned": len(audit["events"]),
}
(root / "host-acceptance.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(summary, ensure_ascii=False, indent=2))
PY

{
  limactl list
  limactl shell --workdir /tmp "$VM_NAME" -- kodi --version
  limactl shell --workdir /tmp "$VM_NAME" -- mpv --version
  limactl shell --workdir /tmp "$VM_NAME" -- ffmpeg -version
  limactl shell --workdir /tmp "$VM_NAME" -- espeak-ng --version
  limactl shell --workdir /tmp "$VM_NAME" -- fcitx5 --version || true
} >"$EVIDENCE_DIR/vm-versions.txt" 2>&1
limactl shell --workdir /tmp "$VM_NAME" -- sudo journalctl \
  -u freetv-kodi.service -u freetv-web.service -n 160 --no-pager \
  >"$EVIDENCE_DIR/service-journal.log" 2>&1

echo "Acceptance evidence: $EVIDENCE_DIR"
