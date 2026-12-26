#!/bin/bash
# Install the RetroArch gaming stack for the FreeTV Linux VM: retroarch,
# apt-available libretro cores, xdotool for XTEST input injection, the
# in-repo open-source homebrew NES ROM (no third-party copyright), and a
# tuned headless retroarch.cfg for the shared Xvfb :99 display.
set -euo pipefail

STATE=/var/lib/freetv
USER_NAME=freetv
GAMES_DIR=$STATE/games
CONFIG_DIR=$STATE/.config/retroarch
CONFIG=$CONFIG_DIR/retroarch.cfg
REPO=$(cd "$(dirname "$0")/.." && pwd)

if [[ "${1:-}" == "--check" ]]; then
  RC=0
  command -v retroarch >/dev/null || RC=1
  ls "$GAMES_DIR"/*.nes >/dev/null 2>&1 || RC=1
  [[ -f $CONFIG ]] || RC=1
  exit $RC
fi

[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
# Base + every libretro core Ubuntu 24.04 arm64 ships in universe. Individual
# cores may vanish upstream; a missing one degrades the library but never the
# base install.
apt-get install -y --no-install-recommends retroarch xdotool libretro-core-info
for core in libretro-nestopia libretro-gambatte libretro-mgba libretro-snes9x libretro-genesisplusgx; do
  if apt-cache show "$core" >/dev/null 2>&1; then
    apt-get install -y --no-install-recommends "$core" || echo "[install-gaming] WARN: $core failed to install" >&2
  else
    echo "[install-gaming] WARN: $core is not available in this apt mirror" >&2
  fi
done

install -d -o "$USER_NAME" -g "$USER_NAME" -m 0755 "$GAMES_DIR" "$CONFIG_DIR"
if [[ ! -s "$GAMES_DIR/freetv-homebrew.nes" ]]; then
  python3 "$REPO/scripts/make-homebrew-rom.py" "$GAMES_DIR/freetv-homebrew.nes"
fi
chown "$USER_NAME":"$USER_NAME" "$GAMES_DIR/freetv-homebrew.nes"
chmod 0644 "$GAMES_DIR/freetv-homebrew.nes"

# Managed defaults. RetroArch rewrites the whole file on exit unless
# config_save_on_exit is false, which is what keeps our tuning authoritative.
cat >"$CONFIG" <<'EOF'
config_save_on_exit = "false"
# Headless Xvfb :99: GLX on Mesa software rendering is the only video driver
# that creates a real fullscreen window without a window manager (sdl2 ends up
# as a 1x1 window, vulkan has no ICD in the VM).
video_driver = "gl"
video_fullscreen = "true"
video_vsync = "false"
video_smooth = "false"
video_threaded = "true"
video_scale_integer = "false"
video_frame_delay = "0"
audio_driver = "alsa"
audio_latency = "128"
audio_sync = "false"
fastforward_ratio = "0"
rewind_enable = "false"
network_cmd_enable = "true"
network_cmd_port = "55355"
input_player1_up = "up"
input_player1_down = "down"
input_player1_left = "left"
input_player1_right = "right"
input_player1_a = "x"
input_player1_b = "z"
input_player1_x = "s"
input_player1_y = "a"
input_player1_l = "q"
input_player1_r = "w"
input_player1_start = "return"
input_player1_select = "backspace"
EOF
chown "$USER_NAME":"$USER_NAME" "$CONFIG"
chmod 0644 "$CONFIG"
echo "[install-gaming] retroarch + cores + homebrew rom installed (config: $CONFIG)"
