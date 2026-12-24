#!/usr/bin/env bash
# Install and configure fcitx5 + fcitx5-voice-input (Volcengine Doubao streaming ASR).
# Idempotent: existing config files are kept unless --force-config is passed.
# Secrets are read from environment variables and never printed or committed.
set -euo pipefail

RELEASE_REPO="devcxl/fcitx5-voice-input"
RELEASES_URL="https://github.com/${RELEASE_REPO}"
API_BASE="${FREETV_GITHUB_API:-https://api.github.com}"
MODE="install"
TARGET_HOME="${HOME:-}"
TARGET_USER=""
DEB_FILE=""
FORCE_CONFIG=0
NO_APT=0
VERSION="${FREETV_FCITX5_VOICEINPUT_VERSION:-}"

usage() {
  cat <<'EOF'
Usage: scripts/install-fcitx5-voice-input.sh [options]

Modes:
  --install       Install fcitx5 + plugin (when a matching Release exists) and write config skeleton (default)
  --config-only   Only write config skeleton
  --check         Print detection results (arch, fcitx5 version, plugin, addon conf, configs)

Options:
  --home DIR        Target user home for config files (default: $HOME)
  --user NAME       Target user (used for home lookup and file ownership)
  --deb FILE        Install a local fcitx5-voice-input .deb instead of downloading
  --force-config    Overwrite existing voiceinput.conf / voiceinput-volcengine.conf
  --no-apt          Do not run apt-get (detect only; useful for unprivileged checks)
  -h, --help        Show this help

Environment (keys only; values are never written to logs or the repository):
  FREETV_FCITX5_VOICEINPUT_VERSION  Release tag to install (default: latest)
  FREETV_GITHUB_API                 GitHub API base URL override
  FREETV_VOLC_AUTH_MODE             api_key (default) or app_access_key
  FREETV_VOLC_API_KEY               Volcengine API key (when auth mode is api_key)
  FREETV_VOLC_APP_KEY               Volcengine AppKey (when auth mode is app_access_key)
  FREETV_VOLC_ACCESS_KEY            Volcengine AccessKey (when auth mode is app_access_key)
  FREETV_VOLC_RESOURCE_ID           default: volc.seedasr.sauc.duration
  FREETV_VOLC_ENDPOINT              default: wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async

Exit codes: 0 ok, 2 fcitx5 missing, 3 voice-input plugin unavailable (manual build required), 1 other error.
EOF
}

log() { printf '[fcitx5-voice-input] %s\n' "$*"; }
warn() { printf '[fcitx5-voice-input] WARN: %s\n' "$*" >&2; }
die() { printf '[fcitx5-voice-input] ERROR: %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install) MODE="install"; shift ;;
    --config-only) MODE="config-only"; shift ;;
    --check) MODE="check"; shift ;;
    --home)
      [[ $# -ge 2 ]] || die "--home requires a directory"
      TARGET_HOME="$2"; shift 2 ;;
    --user)
      [[ $# -ge 2 ]] || die "--user requires a user name"
      TARGET_USER="$2"; shift 2 ;;
    --deb)
      [[ $# -ge 2 ]] || die "--deb requires a file path"
      DEB_FILE="$2"; shift 2 ;;
    --force-config) FORCE_CONFIG=1; shift ;;
    --no-apt) NO_APT=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1 (use --help)" ;;
  esac
done

if [[ -n "$TARGET_USER" ]]; then
  resolved_home="$(getent passwd "$TARGET_USER" 2>/dev/null | cut -d: -f6 || true)"
  if [[ -z "$resolved_home" ]]; then
    die "cannot resolve home for user: $TARGET_USER"
  fi
  if [[ -z "${TARGET_HOME}" || "$TARGET_HOME" == "$HOME" ]]; then
    TARGET_HOME="$resolved_home"
  fi
fi
[[ -n "$TARGET_HOME" ]] || die "target home is empty (pass --home DIR)"
CONF_DIR="$TARGET_HOME/.config/fcitx5/conf"

case "$(uname -m)" in
  x86_64|amd64) ARCH="amd64" ;;
  aarch64|arm64) ARCH="arm64" ;;
  *) ARCH="$(uname -m)" ;;
esac

detect_platform() {
  if [[ -r /etc/os-release ]]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    local id="${ID:-}" version_id="${VERSION_ID:-}"
    case "${id}:${version_id}" in
      ubuntu:24.04*) printf 'ubuntu-24.04' ;;
      ubuntu:26.04*) printf 'ubuntu-26.04' ;;
      debian:12*) printf 'debian-12' ;;
      debian:13*) printf 'debian-13' ;;
      ubuntu:*) printf 'ubuntu-%s' "$version_id" ;;
      debian:*) printf 'debian-%s' "$version_id" ;;
      *) printf '' ;;
    esac
  fi
}

PLATFORM="$(detect_platform)"

run_privileged() {
  if [[ "${EUID}" -eq 0 ]]; then
    "$@"
    return $?
  fi
  if command -v sudo >/dev/null 2>&1; then
    sudo "$@"
    return $?
  fi
  return 1
}

find_plugin() {
  local candidate
  for candidate in \
    /usr/lib/*/fcitx5/voice-input-addon.so \
    /usr/lib/fcitx5/voice-input-addon.so \
    /usr/local/lib/*/fcitx5/voice-input-addon.so \
    /usr/local/lib/fcitx5/voice-input-addon.so; do
    if [[ -f "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

ensure_fcitx5() {
  if command -v fcitx5 >/dev/null 2>&1; then
    return 0
  fi
  if [[ "$NO_APT" -eq 1 || "$MODE" == "config-only" ]]; then
    warn "fcitx5 is not installed (skipped apt-get)"
    return 2
  fi
  if ! command -v apt-get >/dev/null 2>&1; then
    warn "apt-get not available; install fcitx5 manually"
    return 2
  fi
  log "Installing fcitx5 base package"
  if ! run_privileged env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends fcitx5; then
    warn "failed to install fcitx5 via apt-get; install it manually"
    return 2
  fi
  command -v fcitx5 >/dev/null 2>&1
}

manual_install_steps() {
  cat >&2 <<EOF
[fcitx5-voice-input] 未找到匹配当前架构/系统的预编译包（arch=${ARCH}, platform=${PLATFORM:-unknown}）。
[fcitx5-voice-input] 上游 Release 仅提供部分发行版/架构的 DEB/RPM；可按以下步骤从源码编译安装：
  sudo apt-get install -y build-essential cmake git libfcitx5core-dev libfcitx5config-dev libfcitx5utils-dev libjsoncpp-dev libcurl4-openssl-dev zlib1g-dev libssl-dev libpulse-dev gettext libarchive-dev
  git clone --recursive ${RELEASES_URL}.git /tmp/fcitx5-voice-input
  cd /tmp/fcitx5-voice-input
  cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DBUILD_TESTS=OFF -DENABLE_MODEL_MANAGER_GUI=OFF
  cmake --build build -j"\$(nproc)"
  sudo cmake --install build --prefix /usr
  fcitx5 -r -d
[fcitx5-voice-input] 若系统缺少 ONNX Runtime 1.28.0，请按 ${RELEASES_URL}/blob/main/docs/installation.md 安装匹配架构的运行时。
[fcitx5-voice-input] Release 资产列表：${RELEASES_URL}/releases
EOF
}

resolve_download_url() {
  if ! command -v curl >/dev/null 2>&1 || ! command -v python3 >/dev/null 2>&1; then
    return 1
  fi
  local endpoint
  if [[ -n "$VERSION" ]]; then
    endpoint="${API_BASE}/repos/${RELEASE_REPO}/releases/tags/${VERSION}"
  else
    endpoint="${API_BASE}/repos/${RELEASE_REPO}/releases/latest"
  fi
  local payload
  if ! payload="$(curl -fsSL --connect-timeout 15 --max-time 30 -H 'Accept: application/vnd.github+json' "$endpoint")"; then
    return 1
  fi
  printf '%s' "$payload" | python3 -c '
import json
import sys

arch = sys.argv[1]
platform = sys.argv[2]
try:
    payload = json.load(sys.stdin)
except Exception:
    sys.exit(2)
for asset in payload.get("assets", []):
    name = asset.get("name", "")
    if not name.endswith(".deb"):
        continue
    if arch == "arm64":
        if "arm64" not in name and "aarch64" not in name:
            continue
    elif arch == "amd64":
        if not any(token in name for token in ("_amd64", "-amd64", "amd64.deb")):
            continue
    else:
        if arch not in name:
            continue
    if platform and platform not in name:
        continue
    url = asset.get("browser_download_url", "")
    if url:
        print(url)
        sys.exit(0)
sys.exit(2)
' "$ARCH" "$PLATFORM"
}

install_deb_file() {
  local deb="$1"
  [[ -f "$deb" ]] || die "DEB file not found: $deb"
  log "Installing DEB: $deb"
  if run_privileged env DEBIAN_FRONTEND=noninteractive apt-get install -y "$deb"; then
    return 0
  fi
  warn "apt-get install failed; falling back to dpkg"
  run_privileged dpkg -i "$deb" || {
    run_privileged apt-get -f install -y || true
    run_privileged dpkg -i "$deb"
  }
}

install_plugin() {
  local existing
  if existing="$(find_plugin)"; then
    log "voice-input plugin already installed: $existing"
    return 0
  fi
  if [[ -n "$DEB_FILE" ]]; then
    install_deb_file "$DEB_FILE"
  else
    if [[ "$NO_APT" -eq 1 || "$MODE" == "config-only" ]]; then
      return 3
    fi
    local url
    if ! url="$(resolve_download_url)" || [[ -z "$url" ]]; then
      return 3
    fi
    local tmp_dir
    tmp_dir="$(mktemp -d)"
    local deb="${tmp_dir}/fcitx5-voice-input-${ARCH}.deb"
    log "Downloading ${url##*/}"
    if ! curl -fsSL --connect-timeout 20 --max-time 180 -o "$deb" "$url"; then
      rm -rf "$tmp_dir"
      return 3
    fi
    install_deb_file "$deb" || { rm -rf "$tmp_dir"; return 1; }
    rm -rf "$tmp_dir"
  fi
  if find_plugin >/dev/null; then
    log "voice-input plugin installed: $(find_plugin)"
    return 0
  fi
  warn "installer finished but voice-input-addon.so was not found"
  return 1
}

ensure_dir() {
  mkdir -p "$1" 2>/dev/null || run_privileged mkdir -p "$1"
}

write_config_file() {
  local path="$1" content="$2" mode="$3" tmp
  if [[ -f "$path" && "$FORCE_CONFIG" -ne 1 ]]; then
    log "Keeping existing config: $path"
    return 0
  fi
  tmp="${path}.tmp.$$"
  ( umask 077; printf '%s\n' "$content" > "$tmp" )
  chmod "$mode" "$tmp"
  mv "$tmp" "$path"
  if [[ "${EUID}" -eq 0 && -n "$TARGET_USER" ]]; then
    chown "$TARGET_USER:$TARGET_USER" "$path" 2>/dev/null || true
  fi
  log "Wrote $path"
}

validate_value() {
  local name="$1" value="$2"
  case "$value" in
    *$'\n'*|*$'\r'*) die "environment variable ${name} must not contain newlines" ;;
  esac
}

write_config_files() {
  local auth_mode api_key app_key access_key resource_id endpoint
  auth_mode="${FREETV_VOLC_AUTH_MODE:-api_key}"
  api_key="${FREETV_VOLC_API_KEY:-}"
  app_key="${FREETV_VOLC_APP_KEY:-}"
  access_key="${FREETV_VOLC_ACCESS_KEY:-}"
  resource_id="${FREETV_VOLC_RESOURCE_ID:-volc.seedasr.sauc.duration}"
  endpoint="${FREETV_VOLC_ENDPOINT:-wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async}"
  validate_value FREETV_VOLC_AUTH_MODE "$auth_mode"
  validate_value FREETV_VOLC_API_KEY "$api_key"
  validate_value FREETV_VOLC_APP_KEY "$app_key"
  validate_value FREETV_VOLC_ACCESS_KEY "$access_key"
  validate_value FREETV_VOLC_RESOURCE_ID "$resource_id"
  validate_value FREETV_VOLC_ENDPOINT "$endpoint"
  case "$auth_mode" in
    api_key|app_access_key) ;;
    *) die "FREETV_VOLC_AUTH_MODE must be api_key or app_access_key" ;;
  esac
  ensure_dir "$CONF_DIR"
  if [[ "${EUID}" -eq 0 && -n "$TARGET_USER" && -d "$TARGET_HOME" ]]; then
    chown "$TARGET_USER:$TARGET_USER" "$TARGET_HOME/.config" 2>/dev/null || true
    chown "$TARGET_USER:$TARGET_USER" "$CONF_DIR" 2>/dev/null || true
  fi
  local main_conf=$'# Generated by scripts/install-fcitx5-voice-input.sh\nActiveBackend=volcengine\nVADThreshold=20\nSilenceThresholdMs=800\nStartFrames=2\nPreRollMs=300\nMinSpeechMs=300\nMaxSpeechMs=30000'
  local volc_conf
  volc_conf="$(printf '%s\n' \
    '# Generated by scripts/install-fcitx5-voice-input.sh' \
    '# Values may be filled from environment variables; keep secrets out of git and logs.' \
    "Endpoint=${endpoint}" \
    "AuthMode=${auth_mode}" \
    "ApiKey=${api_key}" \
    "AppKey=${app_key}" \
    "AccessKey=${access_key}" \
    "ResourceId=${resource_id}" \
    'ChunkMs=200' \
    'EnableITN=True' \
    'EnablePunc=True' \
    'EnableDDC=False' \
    'EnableNonstream=True' \
    'EndWindowMs=800')"
  write_config_file "$CONF_DIR/voiceinput.conf" "$main_conf" 644
  write_config_file "$CONF_DIR/voiceinput-volcengine.conf" "$volc_conf" 600
  if [[ -z "$api_key" && "$auth_mode" == "api_key" ]]; then
    log "ApiKey left empty; export FREETV_VOLC_API_KEY or fill it in fcitx5-configtool before use"
  fi
}

print_check() {
  local binary="" plugin="" version="" addon_conf="missing" main_conf="missing" volc_conf="missing"
  binary="$(command -v fcitx5 || true)"
  plugin="$(find_plugin || true)"
  if [[ -n "$binary" ]]; then
    version="$("$binary" --version 2>/dev/null | head -n 1 || true)"
  fi
  if [[ -f /usr/share/fcitx5/addon/voiceinput.conf ]]; then
    addon_conf="present"
  fi
  if [[ -f "$CONF_DIR/voiceinput.conf" ]]; then
    main_conf="present"
  fi
  if [[ -f "$CONF_DIR/voiceinput-volcengine.conf" ]]; then
    volc_conf="present"
  fi
  printf 'arch=%s\n' "$ARCH"
  printf 'platform=%s\n' "${PLATFORM:-unknown}"
  printf 'fcitx5=%s\n' "${binary:-missing}"
  printf 'version=%s\n' "${version:-unknown}"
  printf 'plugin=%s\n' "${plugin:-missing}"
  printf 'addon_conf=%s\n' "$addon_conf"
  printf 'config_main=%s\n' "$main_conf"
  printf 'config_volcengine=%s\n' "$volc_conf"
  printf 'config_dir=%s\n' "$CONF_DIR"
  if [[ -n "$binary" && -n "$plugin" ]]; then
    return 0
  elif [[ -n "$binary" ]]; then
    return 3
  fi
  return 2
}

if [[ "$MODE" == "check" ]]; then
  status=0
  print_check || status=$?
  exit "$status"
fi

if [[ "$MODE" == "config-only" ]]; then
  write_config_files
  print_check || true
  exit 0
fi

fcitx_status=0
ensure_fcitx5 || fcitx_status=$?

plugin_status=0
install_plugin || plugin_status=$?
if [[ "$plugin_status" -eq 3 ]]; then
  manual_install_steps
elif [[ "$plugin_status" -ne 0 ]]; then
  warn "voice-input plugin installation failed (exit ${plugin_status})"
fi

write_config_files

check_status=0
print_check || check_status=$?

if [[ "$plugin_status" -eq 3 ]]; then
  exit 3
fi
if [[ "$plugin_status" -ne 0 ]]; then
  exit "$plugin_status"
fi
if [[ "$check_status" -eq 2 && "$fcitx_status" -eq 2 ]]; then
  exit 2
fi
exit 0
