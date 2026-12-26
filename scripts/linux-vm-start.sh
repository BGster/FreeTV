#!/bin/bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
VM_NAME=${FREETV_VM_NAME:-freetv-linux}

command -v limactl >/dev/null || { echo "limactl is required" >&2; exit 1; }

if ! limactl list -q | grep -Fxq "$VM_NAME"; then
  limactl start --name "$VM_NAME" \
    --set ".mounts[0].location = \"$ROOT\"" "$ROOT/linux-vm/freetv.lima.yaml"
else
  status=$(limactl list -f '{{.Name}} {{.Status}}' | awk -v name="$VM_NAME" '$1 == name {print $2}')
  config_flags=$(limactl list --json "$VM_NAME" | python3 -c '
import json, sys
vm = json.load(sys.stdin)
cfg = vm.get("config", vm)
root = sys.argv[1]
mount_ok = any(m.get("location") == root and m.get("mountPoint") == "/tmp/freetv" for m in cfg.get("mounts", []))
port_ok = any(p.get("hostPort") == 6080 and p.get("guestPort") == 6080 for p in cfg.get("portForwards", []))
print(int(mount_ok), int(port_ok))
' "$ROOT")
  read -r mount_ok port_ok <<<"$config_flags"
  if [[ "$mount_ok" != 1 || "$port_ok" != 1 ]]; then
    if [[ "$status" == Running ]]; then
      limactl stop "$VM_NAME"
    fi
    if [[ "$mount_ok" != 1 ]]; then
      limactl edit "$VM_NAME" -y --set ".mounts[0].location = \"$ROOT\""
    fi
    if [[ "$port_ok" != 1 ]]; then
      limactl edit "$VM_NAME" -y --set '.portForwards += [{"guestIP":"0.0.0.0","guestPort":6080,"hostIP":"127.0.0.1","hostPort":6080}]'
    fi
  fi
  if [[ $(limactl list -f '{{.Name}} {{.Status}}' | awk -v name="$VM_NAME" '$1 == name {print $2}') != Running ]]; then
    limactl start "$VM_NAME"
  fi
fi

limactl shell --workdir /tmp "$VM_NAME" -- sudo /tmp/freetv/linux-vm/provision.sh
limactl shell --workdir /tmp "$VM_NAME" -- sudo systemctl enable freetv-kodi.service freetv-vnc.service freetv-web.service
limactl shell --workdir /tmp "$VM_NAME" -- sudo systemctl restart freetv-kodi.service
limactl shell --workdir /tmp "$VM_NAME" -- sudo systemctl restart freetv-vnc.service
limactl shell --workdir /tmp "$VM_NAME" -- sudo systemctl restart freetv-web.service

if [[ ${1:-} != --skip-acceptance ]]; then
  "$ROOT/scripts/linux-vm-acceptance.sh"
fi
