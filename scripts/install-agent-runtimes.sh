#!/usr/bin/env bash
set -euo pipefail

REPO="${FREETV_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
MODE="probe"
STATE_DIR="/var/lib/freetv/state"
RUN_USER=""
WITH_MAGPIE=0

usage() {
  cat <<'EOF'
Usage: scripts/install-agent-runtimes.sh [--probe|--install] [--state-dir DIR] [--user USER] [--with-magpie]

Probes (or attempts to install) the optional FreeTV agent runtimes:
  pi      Pi Agent CLI (@earendil-works/pi-coding-agent; needs Node.js >= 22.19)
  orca    Orca CLI + opencode runner (existing OrcaPlanner integration)
  magpie  Magpie local AI gateway adapter (FREETV_MAGPIE_COMMAND or gateway HTTP endpoint)

The script always exits 0 when agents are unavailable: FreeTV degrades to the
built-in `rules` planner. Set FREETV_INSTALL_PI=1 / FREETV_PI_VERSION to install
Pi with npm, and pass --with-magpie (or FREETV_INSTALL_MAGPIE=1) to install the
Magpie CLI when the environment allows it.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --probe) MODE="probe" ;;
    --install) MODE="install" ;;
    --state-dir)
      STATE_DIR="${2:?--state-dir requires a path}"
      shift
      ;;
    --user)
      RUN_USER="${2:?--user requires a user name}"
      shift
      ;;
    --with-magpie) WITH_MAGPIE=1 ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[agent-runtimes] unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

log() { echo "[agent-runtimes] $*"; }
warn() { echo "[agent-runtimes] WARN: $*" >&2; }

node_major() {
  if command -v node >/dev/null 2>&1; then
    node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0
  else
    echo 0
  fi
}

node_version() {
  if command -v node >/dev/null 2>&1; then
    node --version 2>/dev/null || true
  else
    echo "missing"
  fi
}

install_pi() {
  local major
  major="$(node_major)"
  if [[ "$major" -lt 22 ]]; then
    warn "Pi Agent requires Node.js >= 22.19 (found $(node_version)); skipping npm install"
    cat <<'EOF' >&2
[agent-runtimes] Pi install guidance:
  1. Install Node.js >= 22.19 (for example via nodesource or nvm)
  2. curl -fsSL https://pi.dev/install.sh | sh
     or: npm install -g --ignore-scripts @earendil-works/pi-coding-agent
  3. Authenticate Pi (pi login) or configure ~/.pi/agent/auth.json, then set
     FREETV_AGENT_BACKEND=pi (or auto) for the freetv service user.
EOF
    return 0
  fi
  local version="${FREETV_PI_VERSION:-latest}"
  log "installing Pi Agent (@earendil-works/pi-coding-agent@${version}) via npm"
  if command -v npm >/dev/null 2>&1; then
    npm install -g --ignore-scripts "@earendil-works/pi-coding-agent@${version}" || warn "npm install failed; see guidance above"
  else
    warn "npm is missing; cannot install Pi Agent automatically"
  fi
}

install_magpie() {
  if command -v magpie >/dev/null 2>&1; then
    log "magpie CLI already installed: $(command -v magpie)"
    return 0
  fi
  if [[ "${FREETV_INSTALL_MAGPIE:-0}" != "1" && "$WITH_MAGPIE" != "1" ]]; then
    return 0
  fi
  log "attempting Magpie CLI install via usemagpie.ai install script"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL https://usemagpie.ai/install.sh | sh || warn "Magpie install failed; FreeTV keeps the standardized Magpie gateway adapter and reports the backend unavailable"
  else
    warn "curl is missing; cannot install Magpie automatically"
  fi
}

if [[ "$MODE" == "install" ]]; then
  if [[ "${FREETV_INSTALL_PI:-1}" == "1" ]]; then
    install_pi
  fi
  install_magpie
fi

if [[ ! -d "$STATE_DIR" ]]; then
  log "state dir $STATE_DIR does not exist yet; probes use an isolated temporary HOME semantics"
fi

probe_cmd=(python3 -m freetv.agent_runtime_probe --state-dir "$STATE_DIR")
if [[ -n "$RUN_USER" ]] && id "$RUN_USER" >/dev/null 2>&1; then
  if [[ "$(id -u)" == "0" ]]; then
    runuser -u "$RUN_USER" -- env PYTHONPATH="$REPO" FREETV_MEDIA_DIR="/var/lib/freetv/media" "${probe_cmd[@]}" --env-file /etc/freetv/freetv.env
  else
    env PYTHONPATH="$REPO" "${probe_cmd[@]}"
  fi
else
  env PYTHONPATH="$REPO" "${probe_cmd[@]}"
fi

log "Pi install guidance: curl -fsSL https://pi.dev/install.sh | sh (or npm install -g --ignore-scripts @earendil-works/pi-coding-agent; Node.js >= 22.19)"
log "Orca guidance: install Orca desktop/CLI on the host and point FREETV_ORCA_CLI at it, or set FREETV_ORCA_COMMAND (for example the opencode CLI) for the existing OrcaPlanner runner."
log "Magpie guidance: install from https://usemagpie.ai (curl -fsSL https://usemagpie.ai/install.sh | sh), start the gateway, then set FREETV_MAGPIE_COMMAND or FREETV_MAGPIE_GATEWAY_URL + FREETV_MAGPIE_MODEL + FREETV_MAGPIE_API_KEY."
