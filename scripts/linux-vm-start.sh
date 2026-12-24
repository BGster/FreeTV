#!/bin/bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
VM_NAME=${FREETV_VM_NAME:-freetv-linux}

command -v limactl >/dev/null || { echo "limactl is required" >&2; exit 1; }

if ! limactl list -q | grep -Fxq "$VM_NAME"; then
  limactl start --name "$VM_NAME" \
    --set ".mounts[0].location = \"$ROOT\"" "$ROOT/linux-vm/freetv.yaml"
elif [[ $(limactl list -f '{{.Name}} {{.Status}}' | awk -v name="$VM_NAME" '$1 == name {print $2}') != Running ]]; then
  limactl start "$VM_NAME"
fi

limactl shell --workdir /tmp "$VM_NAME" -- sudo /tmp/freetv/linux-vm/provision.sh
limactl shell --workdir /tmp "$VM_NAME" -- sudo systemctl enable freetv-kodi.service freetv-web.service
limactl shell --workdir /tmp "$VM_NAME" -- sudo systemctl restart freetv-kodi.service
limactl shell --workdir /tmp "$VM_NAME" -- sudo systemctl restart freetv-web.service

if [[ ${1:-} != --skip-acceptance ]]; then
  "$ROOT/scripts/linux-vm-acceptance.sh"
fi
