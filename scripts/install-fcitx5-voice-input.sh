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
DRY_RUN=0
BUILD_FROM_SOURCE=0
VERSION="${FREETV_FCITX5_VOICEINPUT_VERSION:-}"

usage() {
  cat <<'EOF'
Usage: scripts/install-fcitx5-voice-input.sh [options]

Modes:
  --install             Install fcitx5 + plugin (prebuilt DEB when available, else guide --build-from-source) and write config skeleton (default)
  --build-from-source   Build fcitx5-voice-input locally for this arch (installs apt build deps + matching ONNX Runtime, creates reusable DEB)
  --config-only         Only write config skeleton
  --check               Print detection results (arch, fcitx5 version, plugin, addon conf, configs)
  --validate-config     Validate voiceinput.conf / voiceinput-volcengine.conf without printing credential values

Options:
  --home DIR            Target user home for config files (default: $HOME)
  --user NAME           Target user (used for home lookup and file ownership)
  --deb PATH_OR_URL     Install a local or remote fcitx5-voice-input .deb instead of downloading from Release
  --dry-run             Print the full install/build plan without mutating the system
  --force-config        Overwrite existing voiceinput.conf / voiceinput-volcengine.conf
  --no-apt              Do not run apt-get (detect only; useful for unprivileged checks)
  -h, --help            Show this help

Environment (keys only; values are never written to logs or the repository):
  FREETV_FCITX5_VOICEINPUT_VERSION  Release tag to install (default: latest)
  FREETV_GITHUB_API                 GitHub API base URL override
  FREETV_VOLC_AUTH_MODE             api_key (default) or app_access_key
  FREETV_VOLC_API_KEY               Volcengine API key (when auth mode is api_key)
  FREETV_VOLC_APP_KEY               Volcengine AppKey (when auth mode is app_access_key)
  FREETV_VOLC_ACCESS_KEY            Volcengine AccessKey (when auth mode is app_access_key)
  FREETV_VOLC_RESOURCE_ID           default: volc.seedasr.sauc.duration
  FREETV_VOLC_ENDPOINT              default: wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async
  FREETV_ONNXRUNTIME_VERSION        ONNX Runtime version for source builds (default: 1.28.0)
  FREETV_ONNXRUNTIME_URL            ONNX Runtime tarball URL override for source builds
  FREETV_ONNXRUNTIME_ROOT           Existing ONNX Runtime root override for source builds
  FREETV_FCITX5_SOURCE_DIR          Source checkout directory override for source builds
  FREETV_FCITX5_BUILD_DIR           Build/staging directory override for source builds
  FREETV_FCITX5_DEB_DIR             Directory for the reusable built DEB (default: ~/.cache/freetv)
  FREETV_FCITX5_PLATFORM            Override detected distro platform tag (set empty to disable platform filter)

Exit codes: 0 ok, 2 fcitx5 missing, 3 voice-input plugin unavailable (use --build-from-source or --deb), 4 config validation failed, 1 other error.
EOF
}

log() { printf '[fcitx5-voice-input] %s\n' "$*"; }
warn() { printf '[fcitx5-voice-input] WARN: %s\n' "$*" >&2; }
diag() { printf '[fcitx5-voice-input] CONFIG: %s\n' "$*" >&2; }
die() { printf '[fcitx5-voice-input] ERROR: %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install) MODE="install"; shift ;;
    --build-from-source) BUILD_FROM_SOURCE=1; MODE="install"; shift ;;
    --config-only) MODE="config-only"; shift ;;
    --check) MODE="check"; shift ;;
    --validate-config) MODE="validate-config"; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --home)
      [[ $# -ge 2 ]] || die "--home requires a directory"
      TARGET_HOME="$2"; shift 2 ;;
    --user)
      [[ $# -ge 2 ]] || die "--user requires a user name"
      TARGET_USER="$2"; shift 2 ;;
    --deb)
      [[ $# -ge 2 ]] || die "--deb requires a file path or URL"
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

if [[ -n "${FREETV_FCITX5_PLATFORM+x}" ]]; then
  PLATFORM="$FREETV_FCITX5_PLATFORM"
else
  PLATFORM="$(detect_platform)"
fi

is_url() {
  case "$1" in
    http://*|https://*) return 0 ;;
    *) return 1 ;;
  esac
}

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
  if [[ -n "${FREETV_FCITX5_VOICEINPUT_PLUGIN_PATH:-}" && -f "$FREETV_FCITX5_VOICEINPUT_PLUGIN_PATH" ]]; then
    printf '%s\n' "$FREETV_FCITX5_VOICEINPUT_PLUGIN_PATH"
    return 0
  fi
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
[fcitx5-voice-input] 原因：Ubuntu 官方 apt 源不包含 fcitx5-voice-input（这是第三方输入法插件）；
[fcitx5-voice-input] 上游 ${RELEASE_REPO} v0.8.0 Release 仅发布 Ubuntu/Debian amd64 的 .deb（以及部分 RPM），没有 arm64/aarch64 的 .deb。
[fcitx5-voice-input] 无需手工逐步编译，以下两种方式可直接接管（任选其一）：
  1) 一键源码构建（自动 apt 依赖 + arm64 ONNX Runtime + cmake + 生成本地 .deb）：
     bash scripts/install-fcitx5-voice-input.sh --build-from-source
     仅查看完整构建计划而不执行破坏性操作：
     bash scripts/install-fcitx5-voice-input.sh --build-from-source --dry-run
  2) 使用已有的本地或远端 arm64 .deb：
     bash scripts/install-fcitx5-voice-input.sh --deb /path/to/fcitx5-voice-input_*_arm64.deb
     bash scripts/install-fcitx5-voice-input.sh --deb https://example.com/fcitx5-voice-input_arm64.deb
[fcitx5-voice-input] 等价手工步骤参考：
  sudo apt-get install -y build-essential cmake git extra-cmake-modules gettext fcitx5 libfcitx5core-dev libfcitx5config-dev libfcitx5utils-dev fcitx5-modules-dev libjsoncpp-dev libcurl4-openssl-dev zlib1g-dev libssl-dev libarchive-dev libpulse-dev
  git clone --recursive ${RELEASES_URL}.git /tmp/fcitx5-voice-input
  cd /tmp/fcitx5-voice-input
  cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DBUILD_TESTS=OFF -DENABLE_MODEL_MANAGER_GUI=OFF -DONNXRUNTIME_ROOT=/path/to/onnxruntime
  cmake --build build -j"\$(nproc)"
  sudo cmake --install build --prefix /usr
  fcitx5 -r -d
[fcitx5-voice-input] ONNX Runtime 1.28.0 需匹配当前架构（arm64 使用 onnxruntime-linux-aarch64-1.28.0.tgz），详见 ${RELEASES_URL}/blob/main/docs/installation.md 。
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
  local deb_dir deb_name
  [[ -f "$deb" ]] || die "DEB file not found: $deb"
  log "Installing DEB: $deb"
  deb_dir="$(cd "$(dirname "$deb")" && pwd)"
  deb_name="$(basename "$deb")"
  if ( cd "$deb_dir" && run_privileged env DEBIAN_FRONTEND=noninteractive apt-get install -y "./${deb_name}" ); then
    return 0
  fi
  warn "apt-get install failed; falling back to dpkg"
  run_privileged dpkg -i "$deb" || {
    run_privileged apt-get -f install -y || true
    run_privileged dpkg -i "$deb"
  }
}

download_deb_url() {
  local url="$1" dest_dir="$2"
  local base
  base="${url##*/}"
  base="${base%%\?*}"
  base="${base//%20/_}"
  [[ -n "$base" ]] || base="fcitx5-voice-input-${ARCH}.deb"
  local deb="${dest_dir}/${base}"
  if ! command -v curl >/dev/null 2>&1; then
    warn "curl not available; cannot download DEB"
    return 1
  fi
  log "Downloading ${base}" >&2
  if ! curl -fsSL --connect-timeout 20 --max-time 180 -o "$deb" "$url"; then
    warn "failed to download DEB"
    return 1
  fi
  printf '%s\n' "$deb"
}

install_plugin() {
  local existing
  if existing="$(find_plugin)"; then
    log "voice-input plugin already installed: $existing"
    return 0
  fi
  if [[ -n "$DEB_FILE" ]]; then
    local deb_path="$DEB_FILE" tmp_dir=""
    if is_url "$deb_path"; then
      tmp_dir="$(mktemp -d)"
      if ! deb_path="$(download_deb_url "$DEB_FILE" "$tmp_dir")"; then
        rm -rf "$tmp_dir"
        return 1
      fi
    fi
    if ! install_deb_file "$deb_path"; then
      [[ -n "$tmp_dir" ]] && rm -rf "$tmp_dir"
      return 1
    fi
    [[ -n "$tmp_dir" ]] && rm -rf "$tmp_dir"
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
    local deb
    if ! deb="$(download_deb_url "$url" "$tmp_dir")"; then
      rm -rf "$tmp_dir"
      return 3
    fi
    if ! install_deb_file "$deb"; then
      rm -rf "$tmp_dir"
      return 1
    fi
    rm -rf "$tmp_dir"
  fi
  if find_plugin >/dev/null; then
    log "voice-input plugin installed: $(find_plugin)"
    return 0
  fi
  warn "installer finished but voice-input-addon.so was not found"
  return 1
}

onnxruntime_arch() {
  case "$ARCH" in
    arm64) printf 'aarch64' ;;
    amd64) printf 'x86_64' ;;
    *) return 1 ;;
  esac
}

multiarch_triplet() {
  case "$ARCH" in
    arm64) printf 'aarch64-linux-gnu' ;;
    amd64) printf 'x86_64-linux-gnu' ;;
    *) printf '%s-linux-gnu' "$ARCH" ;;
  esac
}

cpu_count() {
  nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || printf '2'
}

print_build_plan() {
  local ort_version="${FREETV_ONNXRUNTIME_VERSION:-1.28.0}"
  local ort_arch build_root src_dir build_dir deb_dir ort_url deb_name
  ort_arch="$(onnxruntime_arch || printf '%s' "$ARCH")"
  build_root="${FREETV_FCITX5_BUILD_DIR:-/tmp/freetv-fcitx5-voice-input-build}"
  src_dir="${FREETV_FCITX5_SOURCE_DIR:-${build_root}/source}"
  build_dir="${src_dir}/build"
  deb_dir="${FREETV_FCITX5_DEB_DIR:-${TARGET_HOME}/.cache/freetv}"
  ort_url="${FREETV_ONNXRUNTIME_URL:-https://github.com/microsoft/onnxruntime/releases/download/v${ort_version}/onnxruntime-linux-${ort_arch}-${ort_version}.tgz}"
  local deb_version="${VERSION#v}"
  deb_version="${deb_version:-0.8.0}"
  deb_name="fcitx5-voice-input_${deb_version}_${ARCH}.deb"

  log "dry-run: --build-from-source plan (no changes made)"
  printf 'plan: arch=%s platform=%s onnxruntime_arch=%s\n' "$ARCH" "${PLATFORM:-unknown}" "$ort_arch"
  printf 'plan: explain apt: Ubuntu official apt repo has no fcitx5-voice-input package; upstream %s v0.8.0 Release publishes amd64 .deb only\n' "$RELEASE_REPO"
  printf 'plan: apt-get update\n'
  printf 'plan: apt-get install -y build-essential cmake git extra-cmake-modules gettext fcitx5 libfcitx5core-dev libfcitx5config-dev libfcitx5utils-dev fcitx5-modules-dev libjsoncpp-dev libcurl4-openssl-dev zlib1g-dev libssl-dev libarchive-dev libpulse-dev\n'
  if [[ -n "${FREETV_ONNXRUNTIME_ROOT:-}" ]]; then
    printf 'plan: ONNX Runtime reuse existing root=%s (version=%s, arch=%s)\n' "$FREETV_ONNXRUNTIME_ROOT" "$ort_version" "$ort_arch"
  else
    printf 'plan: fetch ONNX Runtime %s for %s: %s\n' "$ort_version" "$ort_arch" "$ort_url"
    printf 'plan: extract ONNX Runtime tarball onnxruntime-linux-%s-%s.tgz\n' "$ort_arch" "$ort_version"
  fi
  printf 'plan: clone --recursive %s.git -> %s\n' "$RELEASES_URL" "$src_dir"
  printf 'plan: cmake -S %s -B %s -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DBUILD_TESTS=OFF -DENABLE_MODEL_MANAGER_GUI=OFF -DONNXRUNTIME_ROOT=<onnxruntime_root> -DCMAKE_PREFIX_PATH=<onnxruntime_root>\n' "$src_dir" "$build_dir"
  printf 'plan: cmake --build %s -j%s\n' "$build_dir" "$(cpu_count)"
  printf 'plan: stage DESTDIR + bundle ONNX Runtime shared libraries into /usr/lib/%s
' "$(multiarch_triplet)"
  printf 'plan: build reusable DEB with dpkg-deb --build -> %s/%s\n' "$deb_dir" "$deb_name"
  printf 'plan: apt-get install -y ./%s (with dpkg -i fallback; or cmake --install --prefix /usr if dpkg-deb unavailable)\n' "$deb_name"
  printf 'plan: fcitx5 -r -d\n'
  printf 'plan: write config skeleton under %s (voiceinput.conf mode 644, voiceinput-volcengine.conf mode 600; credentials read from env and never printed)\n' "$CONF_DIR"
  printf 'plan: validate with: bash scripts/install-fcitx5-voice-input.sh --validate-config --home %s\n' "$TARGET_HOME"
}

build_from_source() {
  if [[ "$DRY_RUN" -eq 1 ]]; then
    print_build_plan
    return 0
  fi
  if ! command -v apt-get >/dev/null 2>&1; then
    die "apt-get is required for --build-from-source"
  fi
  if ! command -v git >/dev/null 2>&1 || ! command -v cmake >/dev/null 2>&1; then
    log "Installing build dependencies via apt-get (cmake/git may be added now)"
  fi
  local ort_version="${FREETV_ONNXRUNTIME_VERSION:-1.28.0}"
  local ort_arch
  if ! ort_arch="$(onnxruntime_arch)"; then
    die "unsupported architecture for ONNX Runtime build: ${ARCH}"
  fi
  local build_root="${FREETV_FCITX5_BUILD_DIR:-/tmp/freetv-fcitx5-voice-input-build}"
  local src_dir="${FREETV_FCITX5_SOURCE_DIR:-${build_root}/source}"
  local build_dir="${src_dir}/build"
  local deb_dir="${FREETV_FCITX5_DEB_DIR:-${TARGET_HOME}/.cache/freetv}"
  local ort_url="${FREETV_ONNXRUNTIME_URL:-https://github.com/microsoft/onnxruntime/releases/download/v${ort_version}/onnxruntime-linux-${ort_arch}-${ort_version}.tgz}"
  local deb_version="${VERSION#v}"
  deb_version="${deb_version:-0.8.0}"
  local deb_name="fcitx5-voice-input_${deb_version}_${ARCH}.deb"

  log "Installing build dependencies for ${ARCH}/${PLATFORM:-unknown}"
  if ! run_privileged env DEBIAN_FRONTEND=noninteractive apt-get update; then
    warn "apt-get update failed; continuing with existing package lists"
  fi
  if ! run_privileged env DEBIAN_FRONTEND=noninteractive apt-get install -y \
    build-essential cmake git extra-cmake-modules gettext fcitx5 \
    libfcitx5core-dev libfcitx5config-dev libfcitx5utils-dev fcitx5-modules-dev \
    libjsoncpp-dev libcurl4-openssl-dev zlib1g-dev libssl-dev libarchive-dev libpulse-dev; then
    die "failed to install build dependencies via apt-get"
  fi

  mkdir -p "$build_root"
  if [[ -d "$src_dir/.git" ]]; then
    log "Reusing source checkout: $src_dir"
    if [[ -n "$VERSION" ]]; then
      git -C "$src_dir" checkout --recurse-submodules "$VERSION" || warn "could not checkout ${VERSION}; using existing source"
    fi
  elif [[ -d "$src_dir" && -n "$(ls -A "$src_dir" 2>/dev/null || true)" ]]; then
    log "Using existing source directory: $src_dir"
  else
    log "Cloning ${RELEASE_REPO} (recursive submodules) into $src_dir"
    if [[ -n "$VERSION" ]]; then
      git clone --recursive --branch "$VERSION" "${RELEASES_URL}.git" "$src_dir" || die "git clone failed"
    else
      git clone --recursive "${RELEASES_URL}.git" "$src_dir" || die "git clone failed"
    fi
  fi

  local ort_root="${FREETV_ONNXRUNTIME_ROOT:-}"
  if [[ -z "$ort_root" ]]; then
    local ort_extract="${build_root}/onnxruntime"
    local ort_tgz="${build_root}/onnxruntime-linux-${ort_arch}-${ort_version}.tgz"
    mkdir -p "$ort_extract"
    if [[ ! -d "${ort_extract}/onnxruntime-linux-${ort_arch}-${ort_version}/lib" ]]; then
      log "Downloading ONNX Runtime ${ort_version} for ${ort_arch}"
      command -v curl >/dev/null 2>&1 || die "curl is required to download ONNX Runtime"
      curl -fsSL --connect-timeout 20 --max-time 300 -o "$ort_tgz" "$ort_url" || die "failed to download ONNX Runtime"
      tar -xzf "$ort_tgz" -C "$ort_extract" || die "failed to extract ONNX Runtime"
    fi
    ort_root="${ort_extract}/onnxruntime-linux-${ort_arch}-${ort_version}"
    if [[ ! -d "$ort_root/lib" ]]; then
      ort_root="$(find "$ort_extract" -maxdepth 2 -type d -name lib | head -n 1 | sed 's#/lib$##')"
    fi
  fi
  [[ -d "$ort_root/lib" ]] || die "ONNX Runtime root does not contain lib/: ${ort_root}"

  log "Configuring cmake build in $build_dir"
  cmake -S "$src_dir" -B "$build_dir" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=/usr \
    -DBUILD_TESTS=OFF \
    -DENABLE_MODEL_MANAGER_GUI=OFF \
    -DONNXRUNTIME_ROOT="$ort_root" \
    -DCMAKE_PREFIX_PATH="$ort_root" || die "cmake configure failed"
  log "Building fcitx5-voice-input"
  cmake --build "$build_dir" -j"$(cpu_count)" || die "cmake build failed"

  if command -v dpkg-deb >/dev/null 2>&1; then
    local stage="${build_root}/deb-stage"
    rm -rf "$stage"
    mkdir -p "$stage/DEBIAN"
    DESTDIR="$stage" cmake --install "$build_dir" --prefix /usr || die "cmake install staging failed"
    local libdir="${stage}/usr/lib/$(multiarch_triplet)"
    mkdir -p "$libdir"
    local lib
    for lib in "$ort_root"/lib/*.so*; do
      [[ -f "$lib" ]] || continue
      cp -a "$lib" "$libdir/"
    done
    cat > "$stage/DEBIAN/control" <<EOF
Package: fcitx5-voice-input
Version: ${deb_version}
Architecture: ${ARCH}
Maintainer: FreeTV <freetv@localhost>
Depends: fcitx5
Description: Fcitx5 voice input plugin with Volcengine Doubao ASR (local ${ARCH} build)
EOF
    chmod 0644 "$stage/DEBIAN/control"
    mkdir -p "$deb_dir"
    local deb_out="${deb_dir}/${deb_name}"
    dpkg-deb --build "$stage" "$deb_out" || die "dpkg-deb build failed"
    log "Built reusable DEB: $deb_out"
    install_deb_file "$deb_out" || die "failed to install built DEB"
  else
    warn "dpkg-deb not available; installing directly into /usr instead of building a DEB"
    run_privileged cmake --install "$build_dir" --prefix /usr || die "cmake install failed"
    local libdir="/usr/lib/$(multiarch_triplet)"
    run_privileged mkdir -p "$libdir"
    local lib
    for lib in "$ort_root"/lib/*.so*; do
      [[ -f "$lib" ]] || continue
      run_privileged cp -a "$lib" "$libdir/"
    done
  fi
  run_privileged ldconfig || true
  log "Source build completed for ${ARCH}"
  return 0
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

config_get() {
  local file="$1" key="$2"
  [[ -f "$file" ]] || return 0
  awk -v key="$key" '
    /^[[:space:]]*#/ { next }
    {
      line = $0
      idx = index(line, "=")
      if (idx == 0) next
      name = substr(line, 1, idx - 1)
      gsub(/^[[:space:]]+/, "", name)
      gsub(/[[:space:]]+$/, "", name)
      if (name == key) {
        val = substr(line, idx + 1)
        gsub(/^[[:space:]]+/, "", val)
        gsub(/[[:space:]]+$/, "", val)
        print val
        exit
      }
    }' "$file"
}

file_mode() {
  stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1" 2>/dev/null || true
}

validate_config() {
  local main_conf="${CONF_DIR}/voiceinput.conf"
  local volc_conf="${CONF_DIR}/voiceinput-volcengine.conf"
  local main_present=missing volc_present=missing
  local active_backend="" active_status=missing
  local endpoint="" endpoint_present=missing endpoint_valid=missing
  local auth_mode="" auth_mode_valid=missing
  local env_creds=missing file_creds=missing credentials=missing credential_source=none
  local volc_mode="unknown" permissions=missing
  local error_count=0

  record_issue() {
    error_count=$((error_count + 1))
    diag "ISSUE: $1"
  }

  if [[ -f "$main_conf" ]]; then
    main_present=present
  else
    record_issue "voiceinput.conf is missing: ${main_conf}"
  fi
  if [[ -f "$volc_conf" ]]; then
    volc_present=present
  else
    record_issue "voiceinput-volcengine.conf is missing: ${volc_conf}"
  fi

  active_backend="$(config_get "$main_conf" ActiveBackend)"
  if [[ -z "$active_backend" ]]; then
    if [[ "$main_present" == "present" ]]; then
      record_issue "ActiveBackend is missing in voiceinput.conf"
    fi
  elif [[ "$active_backend" == "volcengine" ]]; then
    active_status=ok
  else
    active_status=invalid
    record_issue "ActiveBackend is '${active_backend}' (expected volcengine)"
  fi

  endpoint="$(config_get "$volc_conf" Endpoint)"
  if [[ -n "$endpoint" ]]; then
    endpoint_present=present
    case "$endpoint" in
      wss://*|ws://*) endpoint_valid=ok ;;
      *)
        endpoint_valid=invalid
        record_issue "Endpoint must start with wss:// or ws://"
        ;;
    esac
  elif [[ "$volc_present" == "present" ]]; then
    record_issue "Endpoint is missing in voiceinput-volcengine.conf"
  fi

  auth_mode="$(config_get "$volc_conf" AuthMode)"
  if [[ "$auth_mode" == "api_key" || "$auth_mode" == "app_access_key" ]]; then
    auth_mode_valid=ok
  elif [[ -n "$auth_mode" ]]; then
    auth_mode_valid=invalid
    record_issue "unsupported AuthMode: '${auth_mode}'"
  elif [[ "$volc_present" == "present" ]]; then
    record_issue "AuthMode is missing in voiceinput-volcengine.conf"
  fi

  case "$auth_mode" in
    api_key)
      if [[ -n "${FREETV_VOLC_API_KEY:-}" ]]; then env_creds=present; else env_creds=missing; fi
      if [[ -n "$(config_get "$volc_conf" ApiKey)" ]]; then file_creds=present; else file_creds=missing; fi
      ;;
    app_access_key)
      if [[ -n "${FREETV_VOLC_APP_KEY:-}" && -n "${FREETV_VOLC_ACCESS_KEY:-}" ]]; then
        env_creds=present
      else
        env_creds=missing
      fi
      if [[ -n "$(config_get "$volc_conf" AppKey)" && -n "$(config_get "$volc_conf" AccessKey)" ]]; then
        file_creds=present
      else
        file_creds=missing
      fi
      ;;
  esac
  if [[ "$env_creds" == "present" ]]; then
    credentials=ok
    credential_source=env
  elif [[ "$file_creds" == "present" ]]; then
    credentials=ok
    credential_source=config
    diag "WARN: credentials are present in config file but FREETV_VOLC_* environment variables are not exported"
  elif [[ "$auth_mode_valid" == "ok" ]]; then
    record_issue "credentials are missing for AuthMode=${auth_mode} (export FREETV_VOLC_* or run --config-only)"
  fi

  if [[ "$volc_present" == "present" ]]; then
    volc_mode="$(file_mode "$volc_conf")"
    [[ -n "$volc_mode" ]] || volc_mode=unknown
    if [[ "$volc_mode" == "600" ]]; then
      permissions=ok
    else
      permissions=bad
      record_issue "voiceinput-volcengine.conf permissions are ${volc_mode} (expected 600)"
    fi
  fi

  printf 'arch=%s\n' "$ARCH"
  printf 'config_dir=%s\n' "$CONF_DIR"
  printf 'main_conf=%s\n' "$main_present"
  printf 'volc_conf=%s\n' "$volc_present"
  printf 'active_backend=%s\n' "${active_backend:-missing}"
  printf 'active_backend_valid=%s\n' "$active_status"
  printf 'endpoint=%s\n' "$endpoint_present"
  printf 'endpoint_valid=%s\n' "$endpoint_valid"
  printf 'auth_mode=%s\n' "${auth_mode:-missing}"
  printf 'auth_mode_valid=%s\n' "$auth_mode_valid"
  printf 'credential_env=%s\n' "$env_creds"
  printf 'credential_file=%s\n' "$file_creds"
  printf 'credentials=%s\n' "$credentials"
  printf 'credential_source=%s\n' "$credential_source"
  printf 'volc_mode=%s\n' "${volc_mode:-unknown}"
  printf 'permissions=%s\n' "$permissions"
  if [[ "$error_count" -eq 0 ]]; then
    printf 'status=ok\n'
    return 0
  fi
  printf 'status=invalid\n'
  printf 'issue_count=%s\n' "$error_count"
  return 4
}

dry_run_install() {
  log "dry-run: install plan (no changes made)"
  printf 'plan: arch=%s platform=%s\n' "$ARCH" "${PLATFORM:-unknown}"
  if [[ -n "$(find_plugin || true)" ]]; then
    printf 'plan: voice-input plugin already installed: %s\n' "$(find_plugin)"
  elif [[ -n "$DEB_FILE" ]]; then
    if is_url "$DEB_FILE"; then
      printf 'plan: download DEB from %s\n' "$DEB_FILE"
      printf 'plan: apt-get install -y ./%s\n' "${DEB_FILE##*/}"
    else
      [[ -f "$DEB_FILE" ]] || die "DEB file not found: $DEB_FILE"
      printf 'plan: apt-get install -y ./%s (local DEB: %s)\n' "$(basename "$DEB_FILE")" "$DEB_FILE"
    fi
  else
    if command -v fcitx5 >/dev/null 2>&1; then
      printf 'plan: fcitx5 already present\n'
    else
      printf 'plan: apt-get install -y --no-install-recommends fcitx5\n'
    fi
    local url
    if ! url="$(resolve_download_url)" || [[ -z "$url" ]]; then
      manual_install_steps
      return 3
    fi
    printf 'plan: download %s from %s\n' "${url##*/}" "$url"
    printf 'plan: apt-get install -y ./%s (with dpkg -i fallback)\n' "${url##*/}"
  fi
  printf 'plan: write config skeleton under %s (voiceinput.conf mode 644, voiceinput-volcengine.conf mode 600; secrets from env only)\n' "$CONF_DIR"
  printf 'plan: validate with: bash scripts/install-fcitx5-voice-input.sh --validate-config --home %s\n' "$TARGET_HOME"
  return 0
}

if [[ "$MODE" == "validate-config" ]]; then
  status=0
  validate_config || status=$?
  exit "$status"
fi

if [[ "$MODE" == "check" ]]; then
  status=0
  print_check || status=$?
  exit "$status"
fi

if [[ "$MODE" == "config-only" ]]; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    log "dry-run: would write config skeleton under ${CONF_DIR} (voiceinput.conf mode 644, voiceinput-volcengine.conf mode 600)"
    exit 0
  fi
  write_config_files
  print_check || true
  exit 0
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  if [[ "$BUILD_FROM_SOURCE" -eq 1 ]]; then
    print_build_plan
    exit 0
  fi
  status=0
  dry_run_install || status=$?
  exit "$status"
fi

fcitx_status=0
ensure_fcitx5 || fcitx_status=$?

plugin_status=0
if [[ "$BUILD_FROM_SOURCE" -eq 1 ]]; then
  if build_from_source; then
    plugin_status=0
  else
    plugin_status=1
  fi
else
  install_plugin || plugin_status=$?
fi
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
