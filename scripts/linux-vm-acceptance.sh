#!/bin/bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
VM_NAME=${FREETV_VM_NAME:-freetv-linux}
EVIDENCE_DIR=${FREETV_EVIDENCE_DIR:-$ROOT/.freetv-evidence}
mkdir -p "$EVIDENCE_DIR"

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

limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv env \
  PYTHONPATH=/tmp/freetv FREETV_MEDIA_DIR=/var/lib/freetv/media \
  python3 /tmp/freetv/linux-vm/acceptance.py | tee "$EVIDENCE_DIR/guest-acceptance.json"

curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"host-ping","method":"JSONRPC.Ping"}' \
  http://127.0.0.1:8080/jsonrpc | tee "$EVIDENCE_DIR/host-kodi-ping.json"

curl --fail --silent --show-error --max-time 10 \
  http://127.0.0.1:8090/api/library >"$EVIDENCE_DIR/host-web-library.json"
curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' \
  -d '{"tool":"media.search_play","arguments":{"query":"CCTV-1","provider":"iptv","autoplay":true},"session_id":"host-library"}' \
  http://127.0.0.1:8090/api/tool | tee "$EVIDENCE_DIR/host-web-iptv-play.json"

curl --fail --silent --show-error --max-time 10 \
  -H 'Content-Type: application/json' \
  -d '{"text":"现在播放状态","session_id":"host-acceptance"}' \
  http://127.0.0.1:8090/api/command | tee "$EVIDENCE_DIR/host-web-command.json"

curl --fail --silent --show-error --max-time 10 \
  http://127.0.0.1:8090/api/status >"$EVIDENCE_DIR/host-web-status.json"
curl --fail --silent --show-error --max-time 10 \
  'http://127.0.0.1:8090/api/audit?limit=100' >"$EVIDENCE_DIR/host-web-audit.json"

python3 - "$EVIDENCE_DIR" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
ping = json.loads((root / "host-kodi-ping.json").read_text())
library = json.loads((root / "host-web-library.json").read_text())
iptv_play = json.loads((root / "host-web-iptv-play.json").read_text())
command = json.loads((root / "host-web-command.json").read_text())
status = json.loads((root / "host-web-status.json").read_text())
audit = json.loads((root / "host-web-audit.json").read_text())
assert ping["result"] == "pong", ping
assert library["ok"] and library["media"] and library["channels"], library
assert any(item["title"] == "CCTV-1 综合" for item in library["channels"]), library
assert iptv_play["ok"] and iptv_play["result"]["provider"] == "iptv", iptv_play
assert iptv_play["result"]["playback"]["title"] == "CCTV-1 综合", iptv_play
assert command["ok"], command
assert status["ok"] and status["observation"]["page"]["state"] == "playing", status
assert any(event["event"] == "tool.result" for event in audit["events"])
summary = {
    "ok": True,
    "host_kodi_ping": ping["result"],
    "host_library_media": [item["title"] for item in library["media"]],
    "host_library_channels": [item["title"] for item in library["channels"]],
    "host_web_iptv_playback": iptv_play["result"]["playback"],
    "host_web_command": command["response"],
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
} >"$EVIDENCE_DIR/vm-versions.txt" 2>&1
limactl shell --workdir /tmp "$VM_NAME" -- sudo journalctl \
  -u freetv-kodi.service -u freetv-web.service -n 160 --no-pager \
  >"$EVIDENCE_DIR/service-journal.log" 2>&1

echo "Acceptance evidence: $EVIDENCE_DIR"
