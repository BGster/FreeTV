#!/bin/bash
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }
REPO=/tmp/freetv
STATE=/var/lib/freetv

mountpoint -q "$REPO" || { echo "repository is not mounted at $REPO" >&2; exit 1; }

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  alsa-utils ca-certificates curl dbus-x11 espeak-ng ffmpeg kodi libgl1-mesa-dri mpv \
  novnc python3 websockify x11vnc xauth xvfb
if apt-cache show kodi-webinterface-chorus2 >/dev/null 2>&1; then
  apt-get install -y --no-install-recommends kodi-webinterface-chorus2
fi
if ! apt-get install -y --no-install-recommends fcitx5; then
  echo "[provision] WARN: fcitx5 base package unavailable; install fcitx5 manually" >&2
fi

if ! id freetv >/dev/null 2>&1; then
  useradd --system --home-dir "$STATE" --create-home --shell /usr/sbin/nologin freetv
fi
mkdir -p "$STATE/media" "$STATE/state" "$STATE/iptv" "$STATE/.kodi/userdata"
rm -f "$STATE/iptv/sample.m3u"
touch "$STATE/state/Xauthority"
chown -R freetv:freetv "$STATE"
chmod 0600 "$STATE/state/Xauthority"

if [[ ! -f "$STATE/.asoundrc" ]]; then
  printf 'pcm.!default { type null }\nctl.!default { type null }\n' >"$STATE/.asoundrc"
  chown freetv:freetv "$STATE/.asoundrc"
fi

if [[ ! -f "$STATE/.kodi/userdata/guisettings.xml" ]]; then
  cat >"$STATE/.kodi/userdata/guisettings.xml" <<'XML'
<settings version="2">
  <setting id="services.webserver" type="bool">true</setting>
  <setting id="services.webserverport" type="integer">8080</setting>
  <setting id="services.webserverauthentication" type="bool">false</setting>
  <setting id="services.webserverusername" type="string">kodi</setting>
  <setting id="services.webserverpassword" type="string"></setting>
  <setting id="services.esenabled" type="bool">false</setting>
  <setting id="services.zeroconf" type="bool">false</setting>
  <setting id="audiooutput.audiodevice" type="string">ALSA:default</setting>
</settings>
XML
  chown freetv:freetv "$STATE/.kodi/userdata/guisettings.xml"
fi

# Low-latency live IPTV startup: fail fast on dead connections and keep the
# prebuffer small so channel switches render quickly. Written once so a local
# override in the VM survives reprovisioning.
if [[ ! -f "$STATE/.kodi/userdata/advancedsettings.xml" ]]; then
  cat >"$STATE/.kodi/userdata/advancedsettings.xml" <<'XML'
<advancedsettings>
  <network>
    <curlclienttimeout>5</curlclienttimeout>
    <curllowspeedtime>5</curllowspeedtime>
    <curlretries>1</curlretries>
  </network>
  <cache>
    <buffermode>1</buffermode>
    <memorysize>20971520</memorysize>
    <readfactor>2.0</readfactor>
  </cache>
</advancedsettings>
XML
  chown freetv:freetv "$STATE/.kodi/userdata/advancedsettings.xml"
fi

make_media() {
  local title=$1 frequency=$2 file="$STATE/media/$1.mp4"
  if [[ ! -s $file ]]; then
    sudo -u freetv ffmpeg -hide_banner -loglevel error -nostdin \
      -f lavfi -i "testsrc2=size=640x360:rate=24" \
      -f lavfi -i "sine=frequency=$frequency:sample_rate=44100" \
      -t 120 -c:v libx264 -preset veryfast -crf 30 -c:a aac -b:a 64k \
      -movflags +faststart -metadata "title=$title" -y "$file"
  fi
}
make_media 流浪地球 440
make_media 流浪地球-预告 554
make_media 星际穿越 659

install -m 0644 "$REPO/linux-vm/freetv-kodi.service" /etc/systemd/system/freetv-kodi.service
install -m 0644 "$REPO/linux-vm/freetv-web.service" /etc/systemd/system/freetv-web.service
install -m 0644 "$REPO/linux-vm/freetv-vnc.service" /etc/systemd/system/freetv-vnc.service
install -m 0755 "$REPO/linux-vm/freetv-vnc.sh" /usr/local/bin/freetv-vnc
install -d /opt/freetv/bin
cat >/opt/freetv/bin/freetv <<'EOF'
#!/bin/sh
export PYTHONPATH=/tmp/freetv FREETV_MEDIA_DIR=/var/lib/freetv/media
if [ -r /etc/freetv/freetv.env ]; then
  set -a
  . /etc/freetv/freetv.env
  set +a
fi
exec python3 -m freetv --backend linux --state-dir /var/lib/freetv/state "$@"
EOF
chmod 0755 /opt/freetv/bin/freetv
mkdir -p /etc/freetv
if [[ ! -f /etc/freetv/freetv.env ]]; then
  JELLYFIN_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
  cat >/etc/freetv/freetv.env <<EOF
FREETV_JELLYFIN_URL=http://127.0.0.1:8096
FREETV_JELLYFIN_API_KEY=$JELLYFIN_KEY
FREETV_ASR_BACKEND=command
FREETV_ASR_COMMAND="python3 /tmp/freetv/tests/fake_asr.py"
FREETV_TTS_BACKEND=auto
FREETV_AGENT_BACKEND=auto
EOF
  unset JELLYFIN_KEY
  chown root:freetv /etc/freetv/freetv.env
  chmod 0640 /etc/freetv/freetv.env
fi
if ! grep -q '^FREETV_AGENT_BACKEND=' /etc/freetv/freetv.env; then
  echo 'FREETV_AGENT_BACKEND=auto' >>/etc/freetv/freetv.env
fi

if [[ -x "$REPO/scripts/install-fcitx5-voice-input.sh" ]]; then
  VOICEINPUT_RC=0
  bash "$REPO/scripts/install-fcitx5-voice-input.sh" --install --home "$STATE" --user freetv || VOICEINPUT_RC=$?
  case "$VOICEINPUT_RC" in
    0) echo "[provision] fcitx5-voice-input: installed/configured" ;;
    3) echo "[provision] fcitx5-voice-input: plugin package unavailable upstream; config skeleton written, see manual build steps above" ;;
    *) echo "[provision] WARN: fcitx5-voice-input setup exited $VOICEINPUT_RC" >&2 ;;
  esac
fi
if [[ -f "$REPO/scripts/install-gaming.sh" ]]; then
  GAMING_RC=0
  bash "$REPO/scripts/install-gaming.sh" || GAMING_RC=$?
  if [[ "$GAMING_RC" != "0" ]]; then
    echo "[provision] WARN: gaming install exited $GAMING_RC (TV mode keeps working without RetroArch)" >&2
  fi
fi
if [[ -x "$REPO/scripts/install-agent-runtimes.sh" ]]; then
  AGENT_RC=0
  AGENT_ARGS=(--state-dir "$STATE" --user freetv)
  if [[ "${FREETV_INSTALL_AGENT_RUNTIMES:-0}" == "1" ]]; then
    AGENT_ARGS+=(--install)
  fi
  bash "$REPO/scripts/install-agent-runtimes.sh" "${AGENT_ARGS[@]}" || AGENT_RC=$?
  if [[ "$AGENT_RC" != "0" ]]; then
    echo "[provision] WARN: agent runtime probe exited $AGENT_RC (FreeTV keeps the rules fallback)" >&2
  fi
fi
systemctl daemon-reload

if [[ "${FREETV_SKIP_IPTV_SYNC:-0}" != "1" ]]; then
  echo "[provision] syncing live IPTV channels into $STATE/iptv/live.m3u"
  if ! sudo -u freetv /opt/freetv/bin/freetv iptv-sync \
      --max-channels "${FREETV_IPTV_MAX_CHANNELS:-15}" \
      --timeout "${FREETV_IPTV_TIMEOUT:-6}" \
      --max-probe-ms "${FREETV_IPTV_MAX_PROBE_MS:-4000}"; then
    echo "[provision] WARN: no playable IPTV channels found yet; retry with /opt/freetv/bin/freetv iptv-sync or configure a custom M3U" >&2
  fi
fi
