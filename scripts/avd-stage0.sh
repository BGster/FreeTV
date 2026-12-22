#!/bin/sh
# One-key Android TV AVD demo when an SDK, emulator, and TV image are already present.
# By default this script never downloads SDK packages. Use --install-image explicitly.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SDK=${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$HOME/Library/Android/sdk}}
AVD_NAME=${AVD_NAME:-FreeTV_Stage0_API_36}
ARCH=$(uname -m)
if [ "$ARCH" = "arm64" ] || [ "$ARCH" = "aarch64" ]; then
  DEFAULT_ABI=arm64-v8a
else
  DEFAULT_ABI=x86_64
fi
IMAGE=${IMAGE:-"system-images;android-36;android-tv;$DEFAULT_ABI"}
APK=${APK:-"$ROOT/android-demo/app/build/outputs/apk/debug/app-debug.apk"}
STATE_DIR=${STATE_DIR:-"$ROOT/.freetv/avd-demo"}
SERIAL=${SERIAL:-emulator-5554}
HEADLESS=0
INSTALL_IMAGE=0
SKIP_BUILD=0
KEEP_RUNNING=0

usage() {
  printf '%s\n' "Usage: scripts/avd-stage0.sh [--headless] [--keep-running] [--skip-build] [--apk FILE] [--install-image]"
  printf '%s\n' "Environment: ANDROID_SDK_ROOT, AVD_NAME, IMAGE, APK, STATE_DIR, SERIAL, GRADLE, GRADLE_OFFLINE"
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --headless) HEADLESS=1 ;;
    --keep-running) KEEP_RUNNING=1 ;;
    --skip-build) SKIP_BUILD=1 ;;
    --apk) shift; APK=${1:?--apk needs a file} ;;
    --install-image) INSTALL_IMAGE=1 ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'Unknown option: %s\n' "$1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

ADB="$SDK/platform-tools/adb"
EMULATOR="$SDK/emulator/emulator"
AVDMANAGER="$SDK/cmdline-tools/latest/bin/avdmanager"
SDKMANAGER="$SDK/cmdline-tools/latest/bin/sdkmanager"
[ -x "$ADB" ] || ADB=$(command -v adb 2>/dev/null || true)
[ -x "$EMULATOR" ] || EMULATOR=$(command -v emulator 2>/dev/null || true)
[ -x "$AVDMANAGER" ] || AVDMANAGER=$(command -v avdmanager 2>/dev/null || true)
[ -x "$SDKMANAGER" ] || SDKMANAGER=$(command -v sdkmanager 2>/dev/null || true)

missing=""
[ -n "$ADB" ] || missing="$missing adb"
[ -n "$EMULATOR" ] || missing="$missing emulator"
[ -n "$AVDMANAGER" ] || missing="$missing avdmanager"
if [ -n "$missing" ]; then
  printf 'Missing Android tools:%s (ANDROID_SDK_ROOT=%s)\n' "$missing" "$SDK" >&2
  printf '%s\n' "Install Android cmdline-tools, platform-tools, and emulator, then rerun." >&2
  exit 3
fi
PATH=$(dirname "$ADB"):$PATH
export PATH

if [ "$SKIP_BUILD" -eq 0 ]; then
  if [ ! -f "$APK" ]; then
    GRADLE=${GRADLE:-gradle}
    if command -v "$GRADLE" >/dev/null 2>&1 || [ -x "$GRADLE" ]; then
      if [ "${GRADLE_OFFLINE:-1}" -eq 1 ]; then
        (cd "$ROOT/android-demo" && "$GRADLE" --offline :app:assembleDebug)
      else
        (cd "$ROOT/android-demo" && "$GRADLE" :app:assembleDebug)
      fi
    elif [ -x "$ROOT/android-demo/gradlew" ]; then
      (cd "$ROOT/android-demo" && ./gradlew --offline :app:assembleDebug)
    else
      printf '%s\n' "No cached APK and no gradle command; build android-demo once or pass --apk FILE." >&2
      exit 4
    fi
  fi
fi
[ -f "$APK" ] || { printf 'APK not found: %s\n' "$APK" >&2; exit 4; }

mkdir -p "$STATE_DIR"
LOG="$STATE_DIR/avd-demo.log"
exec >>"$LOG" 2>&1
printf '=== Stage 0 AVD run %s ===\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"

if ! "$AVDMANAGER" list avd -c | grep -qx "$AVD_NAME"; then
  if [ "$INSTALL_IMAGE" -eq 0 ]; then
    printf 'AVD %s is absent; create it with Android Studio or rerun with --install-image.\n' "$AVD_NAME" >&2
    exit 5
  fi
  [ -n "$SDKMANAGER" ] || { printf '%s\n' "sdkmanager is missing" >&2; exit 3; }
  yes | "$SDKMANAGER" --sdk_root="$SDK" "$IMAGE"
  printf 'no\n' | "$AVDMANAGER" create avd --force --name "$AVD_NAME" --package "$IMAGE" --device "tv_1080p"
fi

started_emulator=0
cleanup() {
  if [ "$started_emulator" -eq 1 ] && [ "$KEEP_RUNNING" -eq 0 ]; then
    "$ADB" -s "$SERIAL" emu kill >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT INT TERM

if ! "$ADB" -s "$SERIAL" get-state >/dev/null 2>&1; then
  args="-avd $AVD_NAME -no-snapshot -no-boot-anim -no-metrics -no-ethernet -port ${SERIAL#emulator-}"
  [ "$HEADLESS" -eq 1 ] && args="$args -no-window -no-audio"
  # shellcheck disable=SC2086
  "$EMULATOR" $args &
  started_emulator=1
fi

waited=0
until [ "$("$ADB" -s "$SERIAL" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; do
  waited=$((waited + 1))
  [ "$waited" -lt 180 ] || { printf '%s\n' "AVD boot timed out after 180s" >&2; exit 6; }
  sleep 1
done

"$ADB" -s "$SERIAL" shell svc wifi disable || true
"$ADB" -s "$SERIAL" shell svc data disable || true
"$ADB" -s "$SERIAL" shell cmd connectivity airplane-mode enable || true
"$ADB" -s "$SERIAL" install -r "$APK"
"$ADB" -s "$SERIAL" shell run-as org.freetv.demo rm -f files/stage0-result.json files/stage0-state.json || true

"$ROOT/bin/freetv-tool" --state-dir "$STATE_DIR" --backend adb --serial "$SERIAL" demo --wake-key enter
printf '%s\n' "AVD demo completed; log: $LOG"
