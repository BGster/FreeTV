#!/bin/bash
set -euo pipefail
VM_NAME=${FREETV_VM_NAME:-freetv-linux}
limactl list -f '{{.Name}} {{.Status}} {{.Arch}} {{.CPUs}} {{.Memory}} {{.Disk}}' | awk -v name="$VM_NAME" 'NR == 1 || $1 == name'
if [[ $(limactl list -f '{{.Name}} {{.Status}}' | awk -v name="$VM_NAME" '$1 == name {print $2}') == Running ]]; then
  curl --fail --silent --show-error http://127.0.0.1:8090/api/status
  echo
fi
