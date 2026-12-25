#!/bin/bash
set -euo pipefail

AUTH=${FREETV_XAUTHORITY:-/var/lib/freetv/state/Xauthority}
DISPLAY_NUM=${FREETV_KODI_DISPLAY:-99}

for _ in $(seq 1 60); do
  if [[ -S "/tmp/.X11-unix/X${DISPLAY_NUM}" && -s "$AUTH" ]]; then
    break
  fi
  sleep 0.5
done
if [[ ! -S "/tmp/.X11-unix/X${DISPLAY_NUM}" ]]; then
  echo "Xvfb :${DISPLAY_NUM} is not ready" >&2
  exit 1
fi

# Low-latency screen polling: -wait/-defer control how long x11vnc waits before
# sending screen updates (defaults 20/30ms batch changes into ~50ms frames).
# 5/5 halves the perceived refresh lag at modest extra CPU on the small Xvfb.
/usr/bin/x11vnc -display ":${DISPLAY_NUM}" -auth "$AUTH" -forever -shared -localhost \
  -rfbport 5900 -noxdamage -quiet -wait 5 -defer 5 &
X11VNC_PID=$!

/usr/bin/websockify --web=/usr/share/novnc 0.0.0.0:6080 127.0.0.1:5900 &
WEBSOCKIFY_PID=$!

cleanup() {
  kill "$X11VNC_PID" "$WEBSOCKIFY_PID" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

wait -n "$X11VNC_PID" "$WEBSOCKIFY_PID"
