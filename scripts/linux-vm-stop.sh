#!/bin/bash
set -euo pipefail
VM_NAME=${FREETV_VM_NAME:-freetv-linux}
limactl stop "$VM_NAME"
