#!/bin/bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
VM_NAME=${FREETV_VM_NAME:-freetv-linux}

if [[ $(uname -s) == Linux && -x /opt/freetv/bin/freetv ]]; then
  exec /opt/freetv/bin/freetv iptv-sync "$@"
fi

command -v limactl >/dev/null || { echo "limactl is required on the host; run this script inside the VM or install Lima" >&2; exit 1; }
if [[ $(limactl list -f '{{.Name}} {{.Status}}' | awk -v name="$VM_NAME" '$1 == name {print $2}') != Running ]]; then
  echo "Lima VM $VM_NAME is not running; start it with $ROOT/scripts/linux-vm-start.sh" >&2
  exit 1
fi
limactl shell --workdir /tmp "$VM_NAME" -- sudo -u freetv /opt/freetv/bin/freetv iptv-sync "$@"
