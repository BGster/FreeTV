#!/usr/bin/env bash
set -euo pipefail

REPO="${FREETV_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
MODE="probe"
STATE_DIR="/var/lib/freetv/state"
RUN_USER=""
WITH_MAGPIE=0
DRY_RUN=0
MAGPIE_URL="${FREETV_MAGPIE_URL:-}"
MAGPIE_RELEASE_BASE="${FREETV_MAGPIE_RELEASE_BASE:-https://github.com/yetone/magpie/releases/latest/download}"
MAGPIE_BIN_DIR="${FREETV_MAGPIE_BIN_DIR:-/usr/local/bin}"
PI_CONFIG_DIR=""

usage() {
  cat <<'EOF'
Usage: scripts/install-agent-runtimes.sh [--probe|--check|--install] [--dry-run]
       [--state-dir DIR] [--user USER] [--with-magpie] [--magpie-url URL]

FreeTV agent stack (Magpie model gateway -> Pi runtime -> Orca wrapper -> rules fallback):

  magpie   Model subscription gateway. Installs the prebuilt zero-compile binary
           magpie-linux-arm64 / magpie-linux-amd64 from yetone/magpie GitHub Releases
           and verifies it against SHA256SUMS.
  pi       Agent runtime (@earendil-works/pi-coding-agent) consuming Magpie's local
           OpenAI-compatible endpoint (default http://127.0.0.1:3425/v1).
  orca     Agent wrapper/orchestration layer (Orca CLI when present, or FreeTV's
           lightweight direct wrapper around Pi + Magpie).

Flags:
  --probe        Read-only probe (default)
  --check        Alias of --probe; prints per-layer + agent_stack readiness
  --install      Install missing layers (prebuilt binaries first, zero Go compile)
  --dry-run      Print planned downloads/writes/commands without changing the host
  --with-magpie  Compatibility flag (Magpie is installed by default in --install mode)
  --magpie-url   Override the yetone/magpie release base URL or direct asset URL
  --state-dir    FreeTV state directory (Pi example config is written under DIR/pi-agent)
  --user         Probe as this user (via runuser when root)

Environment:
  FREETV_INSTALL_PI=0            Skip Pi npm install
  FREETV_INSTALL_MAGPIE=0        Skip Magpie binary install
  FREETV_PI_VERSION=latest       Pi npm package version
  FREETV_MAGPIE_GATEWAY          Local Magpie gateway, default http://127.0.0.1:3425/v1
  FREETV_MAGPIE_MODEL            Model id served by Magpie (written as a placeholder)
  MAGPIE_GATEWAY_KEY             Magpie gateway API key (never written to disk)

The script always exits 0 when layers are unavailable: FreeTV degrades to `rules`.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --probe) MODE="probe" ;;
    --check) MODE="check" ;;
    --install) MODE="install" ;;
    --dry-run) DRY_RUN=1 ;;
    --state-dir)
      STATE_DIR="${2:?--state-dir requires a path}"
      shift
      ;;
    --user)
      RUN_USER="${2:?--user requires a user name}"
      shift
      ;;
    --with-magpie) WITH_MAGPIE=1 ;;
    --magpie-url)
      MAGPIE_URL="${2:?--magpie-url requires a URL}"
      shift
      ;;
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

PI_CONFIG_DIR="${FREETV_PI_AGENT_DIR:-${STATE_DIR%/}/pi-agent}"

log() { echo "[agent-runtimes] $*"; }
warn() { echo "[agent-runtimes] WARN: $*" >&2; }
dry() { echo "[agent-runtimes] dry-run: $*"; }

node_major_minor() {
  if command -v node >/dev/null 2>&1; then
    node -p 'process.versions.node.split(".").slice(0, 2).join(" ")' 2>/dev/null || echo "0 0"
  else
    echo "0 0"
  fi
}

node_version() {
  if command -v node >/dev/null 2>&1; then
    node --version 2>/dev/null || true
  else
    echo "missing"
  fi
}

node_is_supported() {
  local major minor
  read -r major minor <<<"$(node_major_minor)"
  [[ "$major" -gt 22 || ( "$major" -eq 22 && "$minor" -ge 19 ) ]]
}

node_guidance() {
  local arch tarball_arch
  arch="$(uname -m 2>/dev/null || echo unknown)"
  case "$arch" in
    x86_64|amd64) tarball_arch="x64" ;;
    aarch64|arm64) tarball_arch="arm64" ;;
    *) tarball_arch="x64" ;;
  esac
  cat <<EOF >&2
[agent-runtimes] Pi install guidance (Node.js >= 22.19 required, found $(node_version)):
  1. NodeSource apt repository (Debian/Ubuntu):
       curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
       sudo apt-get install -y nodejs
  2. Or prebuilt tarball (zero compile):
       curl -fsSL https://nodejs.org/dist/v22.19.0/node-v22.19.0-linux-${tarball_arch}.tar.xz | sudo tar -xJf - -C /usr/local --strip-components=1
  3. Install Pi Agent:
       npm install -g @earendil-works/pi-coding-agent
  4. Authenticate Pi (pi login) or consume Magpie with generated models.json/mcp.json.
EOF
}

install_pi() {
  if ! node_is_supported; then
    warn "Node.js >= 22.19 is required for Pi Agent (found $(node_version)); skipping npm install"
    node_guidance
    return 0
  fi
  local version="${FREETV_PI_VERSION:-latest}"
  local command=(npm install -g "@earendil-works/pi-coding-agent@${version}")
  if [[ "$DRY_RUN" == "1" ]]; then
    dry "would run: ${command[*]}"
    return 0
  fi
  if ! command -v npm >/dev/null 2>&1; then
    warn "npm is missing; cannot install Pi Agent automatically"
    node_guidance
    return 0
  fi
  log "installing Pi Agent via npm: ${command[*]}"
  "${command[@]}" || {
    warn "npm install failed; see guidance above"
    node_guidance
  }
}

magpie_asset_name() {
  local arch
  arch="$(uname -m 2>/dev/null || echo unknown)"
  case "$arch" in
    x86_64|amd64) echo "magpie-linux-amd64" ;;
    aarch64|arm64) echo "magpie-linux-arm64" ;;
    *) return 1 ;;
  esac
}

magpie_urls() {
  local asset base
  asset="$(magpie_asset_name)" || return 1
  if [[ -n "$MAGPIE_URL" ]]; then
    if [[ "$MAGPIE_URL" == */magpie-linux-* ]]; then
      echo "$MAGPIE_URL"
      echo "${MAGPIE_URL%/*}/SHA256SUMS"
      return 0
    fi
    base="${MAGPIE_URL%/}"
  else
    base="${MAGPIE_RELEASE_BASE%/}"
  fi
  echo "${base}/${asset}"
  echo "${base}/SHA256SUMS"
}

sha256_of() {
  local file="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{print $1}'
  else
    return 1
  fi
}

verify_sha256sums() {
  local asset_path="$1" sums_path="$2"
  local name expected actual
  name="$(basename "$asset_path")"
  expected="$(awk -v f="$name" '$2 == f || $2 == ("*" f) {print $1; exit}' "$sums_path" 2>/dev/null || true)"
  if [[ -z "$expected" ]]; then
    warn "SHA256SUMS does not contain an entry for $name"
    return 1
  fi
  if ! actual="$(sha256_of "$asset_path")"; then
    warn "no sha256 tool (sha256sum/shasum) available to verify $name"
    return 1
  fi
  if [[ "$actual" != "$expected" ]]; then
    warn "sha256 mismatch for $name (expected $expected, got $actual)"
    return 1
  fi
  log "verified sha256 for $name"
  return 0
}

install_magpie() {
  local existing=""
  existing="$(command -v magpie 2>/dev/null || true)"
  if [[ -z "$existing" && -x "${MAGPIE_BIN_DIR}/magpie" ]]; then
    existing="${MAGPIE_BIN_DIR}/magpie"
  fi
  if [[ -n "$existing" ]]; then
    log "magpie already installed: $existing"
    return 0
  fi
  local urls asset_url sums_url asset_name target_dir
  if ! urls="$(magpie_urls)"; then
    warn "unsupported architecture $(uname -m 2>/dev/null || echo unknown); no prebuilt Magpie binary available"
    return 0
  fi
  asset_url="$(printf '%s\n' "$urls" | sed -n '1p')"
  sums_url="$(printf '%s\n' "$urls" | sed -n '2p')"
  asset_name="${asset_url##*/}"
  target_dir="$MAGPIE_BIN_DIR"
  if [[ "$DRY_RUN" == "1" ]]; then
    dry "would download prebuilt Magpie binary ${asset_url}"
    dry "would verify ${asset_name} against ${sums_url}"
    dry "would install ${asset_name} -> ${target_dir}/magpie"
    return 0
  fi
  if [[ ! -w "$target_dir" && "$(id -u)" != "0" ]]; then
    local fallback="${HOME:-/var/lib/freetv}/.local/bin"
    warn "${target_dir} is not writable; installing to ${fallback} instead"
    target_dir="$fallback"
    mkdir -p "$target_dir" || { warn "cannot create ${target_dir}"; return 0; }
  fi
  local tmp
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' RETURN
  if ! command -v curl >/dev/null 2>&1; then
    warn "curl is missing; cannot download prebuilt Magpie binary"
    return 0
  fi
  log "downloading prebuilt Magpie binary ${asset_url}"
  if ! curl -fsSL "$asset_url" -o "${tmp}/${asset_name}"; then
    warn "failed to download ${asset_url}; FreeTV keeps the rules fallback"
    return 0
  fi
  if ! curl -fsSL "$sums_url" -o "${tmp}/SHA256SUMS"; then
    warn "failed to download ${sums_url}; refusing to install unverified Magpie binary"
    return 0
  fi
  if ! verify_sha256sums "${tmp}/${asset_name}" "${tmp}/SHA256SUMS"; then
    warn "checksum verification failed; refusing to install Magpie"
    return 0
  fi
  install -m 0755 "${tmp}/${asset_name}" "${target_dir}/magpie" || {
    warn "failed to install Magpie to ${target_dir}/magpie"
    return 0
  }
  log "installed prebuilt Magpie binary to ${target_dir}/magpie"
}

generate_pi_stack_config() {
  local gateway="${FREETV_MAGPIE_GATEWAY:-http://127.0.0.1:3425/v1}"
  local model="${FREETV_MAGPIE_MODEL:-default}"
  local models_path="${PI_CONFIG_DIR}/models.json"
  local mcp_path="${PI_CONFIG_DIR}/mcp.json"
  if [[ "$DRY_RUN" == "1" ]]; then
    dry "would write Pi + Magpie example config: ${models_path}"
    dry "would write FreeTV MCP config: ${mcp_path}"
    return 0
  fi
  mkdir -p "$PI_CONFIG_DIR" || {
    warn "cannot create ${PI_CONFIG_DIR}; skipping example config generation"
    return 0
  }
  cat >"$models_path" <<EOF
{
  "\$schema": "https://pi.dev/schemas/models.schema.json",
  "providers": {
    "magpie": {
      "baseUrl": "${gateway}",
      "api": "openai-completions",
      "apiKey": "\${MAGPIE_GATEWAY_KEY}",
      "models": [
        { "id": "${model}", "name": "Magpie (${model})" }
      ]
    }
  }
}
EOF
  cat >"$mcp_path" <<EOF
{
  "mcpServers": {
    "freetv": {
      "command": "python3",
      "args": ["-m", "freetv", "--state-dir", "${STATE_DIR}", "mcp", "--read-only"],
      "env": {
        "PYTHONPATH": "${REPO}",
        "FREETV_STATE_DIR": "${STATE_DIR}",
        "MAGPIE_GATEWAY_KEY": "\${MAGPIE_GATEWAY_KEY}"
      }
    }
  }
}
EOF
  log "wrote Pi + Magpie example config (env placeholders only, no secrets): ${models_path}, ${mcp_path}"
}

if [[ "$MODE" == "install" ]]; then
  if [[ "${FREETV_INSTALL_PI:-1}" == "1" ]]; then
    install_pi
  fi
  if [[ "${FREETV_INSTALL_MAGPIE:-1}" == "1" || "$WITH_MAGPIE" == "1" ]]; then
    install_magpie
  fi
  generate_pi_stack_config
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

log "Node/Pi guidance: Node.js >= 22.19 via https://deb.nodesource.com/setup_22.x (or prebuilt tarball), then npm install -g @earendil-works/pi-coding-agent"
log "Orca guidance: install Orca desktop/CLI and point FREETV_ORCA_CLI at it, or keep FREETV_ORCA_WRAPPER_MODE=direct (lightweight wrapper around Pi + Magpie); FREETV_ORCA_COMMAND remains supported for --planner orca."
log "Magpie guidance: prebuilt binary from https://github.com/yetone/magpie/releases (magpie-linux-arm64 / magpie-linux-amd64, verify SHA256SUMS), start gateway on http://127.0.0.1:3425/v1, set FREETV_MAGPIE_MODEL and MAGPIE_GATEWAY_KEY."
