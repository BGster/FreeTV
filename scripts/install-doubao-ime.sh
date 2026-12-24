#!/usr/bin/env bash
# Install the closed-source Doubao IME on a user-selected Android device.
set -euo pipefail

PACKAGE=com.bytedance.android.doubaoime
OFFICIAL_PAGE=https://shurufa.doubao.com/
METADATA_URL=https://shurufa.doubao.com/api/v1/app/download_url?platform=android
APK_INPUT=${DOUBAO_IME_APK:-}
APK_URL_OVERRIDE=${DOUBAO_IME_APK_URL:-}
EXPECTED_SHA256=${DOUBAO_IME_SHA256:-}
CACHE_DIR=${DOUBAO_IME_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/freetv/doubao-ime}
SERIAL=${ANDROID_SERIAL:-}
ADB=${ADB:-}
CURL=${CURL:-curl}
PYTHON=${PYTHON:-python3}
TEMP_FILE=

usage() {
  cat <<'EOF'
Usage: scripts/install-doubao-ime.sh [--serial SERIAL] [--apk FILE]

Download the current official Doubao IME APK, install it with adb, grant only
microphone access, then enable it and make it the default input method.

Options:
  --serial SERIAL  Android device serial (or set ANDROID_SERIAL)
  --apk FILE      Use a local APK instead of downloading (or DOUBAO_IME_APK)
  -h, --help      Show this help

Environment:
  ADB                    adb executable; common Android SDK paths are detected
  DOUBAO_IME_APK         Local APK path; same as --apk
  DOUBAO_IME_APK_URL     Explicit official HTTPS APK URL, bypassing metadata
  DOUBAO_IME_SHA256      Optional expected APK SHA-256 (64 hexadecimal digits)
  DOUBAO_IME_CACHE_DIR   Download cache (default: ~/.cache/freetv/doubao-ime)
  CURL, PYTHON           curl and Python 3 executables
EOF
}

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

official_fallback() {
  printf 'Download the Android APK manually from %s then rerun with --apk /path/to/doubao.apk.\n' \
    "$OFFICIAL_PAGE" >&2
}

cleanup() {
  if [[ -n $TEMP_FILE ]]; then
    rm -f -- "$TEMP_FILE"
  fi
}
trap cleanup EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --serial)
      [[ $# -ge 2 ]] || die '--serial needs a device serial'
      SERIAL=$2
      shift
      ;;
    --apk)
      [[ $# -ge 2 ]] || die '--apk needs a file path'
      APK_INPUT=$2
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      die "unknown option: $1"
      ;;
  esac
  shift
done

if [[ -n $EXPECTED_SHA256 && ! $EXPECTED_SHA256 =~ ^[0-9a-fA-F]{64}$ ]]; then
  die 'DOUBAO_IME_SHA256 must contain exactly 64 hexadecimal digits'
fi

if [[ -z $ADB ]]; then
  ADB=$(command -v adb 2>/dev/null || true)
fi
if [[ -z $ADB && -n ${ANDROID_SDK_ROOT:-} && -x ${ANDROID_SDK_ROOT}/platform-tools/adb ]]; then
  ADB=${ANDROID_SDK_ROOT}/platform-tools/adb
fi
if [[ -z $ADB && -n ${ANDROID_HOME:-} && -x ${ANDROID_HOME}/platform-tools/adb ]]; then
  ADB=${ANDROID_HOME}/platform-tools/adb
fi
if [[ -z $ADB && -x $HOME/Library/Android/sdk/platform-tools/adb ]]; then
  ADB=$HOME/Library/Android/sdk/platform-tools/adb
fi
[[ -n $ADB ]] || die 'adb not found; install Android platform-tools or set ADB=/path/to/adb'
if [[ $ADB == */* ]]; then
  [[ -x $ADB ]] || die "adb is not executable: $ADB"
else
  ADB=$(command -v "$ADB" 2>/dev/null || true)
  [[ -n $ADB ]] || die 'adb not found; install Android platform-tools or set ADB=/path/to/adb'
fi

ADB_COMMAND=("$ADB")
if [[ -n $SERIAL ]]; then
  ADB_COMMAND+=(-s "$SERIAL")
fi
adb_cmd() {
  "${ADB_COMMAND[@]}" "$@"
}

if ! DEVICE_STATE=$(adb_cmd get-state 2>&1); then
  printf 'error: no usable Android device: %s\n' "$DEVICE_STATE" >&2
  adb_cmd devices -l >&2 || true
  die 'connect and authorize one device; use --serial or ANDROID_SERIAL when several are attached'
fi
[[ $DEVICE_STATE == device ]] || die "device is not ready (adb get-state returned: $DEVICE_STATE)"

sha256() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  elif command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    return 1
  fi
}

verify_apk() {
  local file=$1
  local magic actual actual_lower expected_lower
  [[ -s $file ]] || {
    printf 'error: APK is missing or empty: %s\n' "$file" >&2
    return 1
  }
  magic=$(od -An -tx1 -N4 "$file" | tr -d '[:space:]')
  [[ $magic == 504b0304 ]] || {
    printf 'error: APK does not have a ZIP/APK file header: %s\n' "$file" >&2
    return 1
  }
  if [[ -n $EXPECTED_SHA256 ]]; then
    actual=$(sha256 "$file") || die 'SHA-256 verification needs shasum or sha256sum'
    actual_lower=$(printf '%s' "$actual" | tr '[:upper:]' '[:lower:]')
    expected_lower=$(printf '%s' "$EXPECTED_SHA256" | tr '[:upper:]' '[:lower:]')
    if [[ $actual_lower != "$expected_lower" ]]; then
      printf 'error: APK SHA-256 mismatch\nexpected: %s\nactual:   %s\n' \
        "$expected_lower" "$actual_lower" >&2
      return 1
    fi
  fi
}

resolve_url_key() {
  "$PYTHON" -c '
import hashlib
import sys
from urllib.parse import urlparse

url = sys.argv[1]
parsed = urlparse(url)
host = parsed.hostname or ""
official = ("doubao.com", "doubaocdn.com", "bytednsdoc.com")
if parsed.scheme != "https" or not any(host == d or host.endswith("." + d) for d in official):
    raise SystemExit("APK URL must be HTTPS on an official Doubao/ByteDance host: " + url)
print(hashlib.sha256(url.encode("utf-8")).hexdigest()[:16])
' "$1"
}

require_download_tools() {
  if [[ $CURL == */* ]]; then
    [[ -x $CURL ]] || die "curl is not executable: $CURL"
  else
    command -v "$CURL" >/dev/null 2>&1 || die 'curl is required for download; use --apk for a local APK'
  fi
  if [[ $PYTHON == */* ]]; then
    [[ -x $PYTHON ]] || die "Python 3 is not executable: $PYTHON"
  else
    command -v "$PYTHON" >/dev/null 2>&1 || die 'Python 3 is required for download; use --apk for a local APK'
  fi
}

APK_PATH=
APK_URL=
VERSION_NAME=
VERSION_CODE=
RELEASE_DATE=
if [[ -n $APK_INPUT ]]; then
  APK_PATH=$APK_INPUT
  [[ -f $APK_PATH ]] || die "local APK not found: $APK_PATH"
  verify_apk "$APK_PATH" || die 'local APK validation failed'
else
  require_download_tools
  mkdir -p "$CACHE_DIR"
  if [[ -n $APK_URL_OVERRIDE ]]; then
    APK_URL=$APK_URL_OVERRIDE
  else
    TEMP_FILE=$CACHE_DIR/.metadata.$$.json
    if ! "$CURL" --fail --silent --show-error --location --proto '=https' --tlsv1.2 \
      --connect-timeout 15 --max-time 60 --output "$TEMP_FILE" "$METADATA_URL"; then
      official_fallback
      die 'could not retrieve the official Doubao Android download metadata'
    fi
    if ! METADATA=$("$PYTHON" -c '
import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    payload = json.load(source)
if payload.get("code") != 0:
    raise SystemExit("official metadata returned an error: " + str(payload.get("msg", "unknown")))
data = payload.get("data") or {}
url = data.get("url") or ""
if not url:
    raise SystemExit("official metadata has no Android APK URL")
print("\t".join((
    url,
    str(data.get("version_name") or ""),
    str(data.get("version_code") or ""),
    str(data.get("release_date") or ""),
)))
' "$TEMP_FILE"); then
      official_fallback
      die 'could not parse the official Doubao Android download metadata'
    fi
    rm -f -- "$TEMP_FILE"
    TEMP_FILE=
    IFS=$'\t' read -r APK_URL VERSION_NAME VERSION_CODE RELEASE_DATE <<< "$METADATA"
  fi

  if ! URL_KEY=$(resolve_url_key "$APK_URL"); then
    official_fallback
    die 'refusing a non-HTTPS or unofficial APK source'
  fi
  APK_PATH=$CACHE_DIR/doubaoime-$URL_KEY.apk
  REUSED=0
  if [[ -f $APK_PATH ]]; then
    if verify_apk "$APK_PATH"; then
      REUSED=1
      printf 'Using cached APK: %s\n' "$APK_PATH"
    else
      printf 'Cached APK failed validation; downloading it again.\n' >&2
    fi
  fi
  if [[ $REUSED -eq 0 ]]; then
    TEMP_FILE=$APK_PATH.part.$$
    printf 'Downloading official Doubao APK: %s\n' "$APK_URL"
    if ! "$CURL" --fail --show-error --location --proto '=https' --tlsv1.2 \
      --connect-timeout 15 --max-time 600 --output "$TEMP_FILE" "$APK_URL"; then
      official_fallback
      die 'APK download failed'
    fi
    verify_apk "$TEMP_FILE" || die 'downloaded APK validation failed; no device changes were made'
    mv -- "$TEMP_FILE" "$APK_PATH"
    TEMP_FILE=
  fi
fi

if APK_DIGEST=$(sha256 "$APK_PATH"); then
  printf 'APK SHA-256: %s\n' "$APK_DIGEST"
fi
if [[ -n $VERSION_NAME ]]; then
  printf 'Official release: %s (%s), %s\n' "$VERSION_NAME" "$VERSION_CODE" "$RELEASE_DATE"
fi

if ! PREVIOUS_IME=$(adb_cmd shell settings get secure default_input_method | tr -d '\r'); then
  die 'could not read the current default input method; no installation was attempted'
fi
[[ $PREVIOUS_IME != null ]] || PREVIOUS_IME=
printf 'Current default IME: %s\n' "${PREVIOUS_IME:-<none>}"

printf 'Installing %s on %s\n' "$PACKAGE" "${SERIAL:-the selected device}"
if ! adb_cmd install -r "$APK_PATH"; then
  die 'adb install failed; check Android version, ABI, free space, and the APK source'
fi
if ! adb_cmd shell pm grant "$PACKAGE" android.permission.RECORD_AUDIO; then
  die 'installed, but microphone permission could not be granted; the previous default IME is unchanged'
fi

if ! IME_LIST=$(adb_cmd shell ime list -a -s | tr -d '\r'); then
  die 'installed, but could not list input methods; the previous default IME is unchanged'
fi
IME_COMPONENT=
while IFS= read -r CANDIDATE; do
  case "$CANDIDATE" in
    "$PACKAGE"/*)
      IME_COMPONENT=$CANDIDATE
      break
      ;;
  esac
done <<< "$IME_LIST"
[[ -n $IME_COMPONENT ]] || die 'installed, but no Doubao IME service was found; the previous default IME is unchanged'

restore_previous() {
  if [[ -n $PREVIOUS_IME && $PREVIOUS_IME != "$IME_COMPONENT" ]]; then
    printf 'Restoring previous default IME: %s\n' "$PREVIOUS_IME" >&2
    adb_cmd shell ime set "$PREVIOUS_IME" >&2 || \
      printf 'warning: automatic rollback failed; run adb shell ime set %s\n' "$PREVIOUS_IME" >&2
  fi
}

if ! adb_cmd shell ime enable "$IME_COMPONENT"; then
  die "could not enable $IME_COMPONENT; the previous default IME is unchanged"
fi
if ! adb_cmd shell ime set "$IME_COMPONENT"; then
  restore_previous
  die 'could not select Doubao IME; rollback of the previous default was attempted'
fi
if ! CURRENT_IME=$(adb_cmd shell settings get secure default_input_method | tr -d '\r'); then
  restore_previous
  die 'could not verify the selected IME; rollback of the previous default was attempted'
fi
if [[ $CURRENT_IME != "$IME_COMPONENT" ]]; then
  restore_previous
  die "IME verification returned $CURRENT_IME; rollback of the previous default was attempted"
fi

printf 'Doubao IME is enabled and selected: %s\n' "$IME_COMPONENT"
printf 'Microphone permission granted; speech recognition also needs network access.\n'
if [[ -n $PREVIOUS_IME && $PREVIOUS_IME != "$IME_COMPONENT" ]]; then
  printf 'To switch back: adb shell ime set %s\n' "$PREVIOUS_IME"
fi
printf 'Android TV D-pad, voice-button, microphone, and recognition behavior still require device testing.\n'
