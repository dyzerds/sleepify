#!/bin/sh
# /data survives add-on restarts and updates; go-librespot keeps credentials in /data/state.json.
# device_auth = headless login: the log prints a code to enter at spotify.com/pair (first start only).
cat > /data/config.yml <<'YAML'
device_name: Sleepify
device_type: computer
audio_backend: pulseaudio
zeroconf_enabled: false
credentials:
  type: device_auth
YAML
exec /usr/bin/go-librespot --config_dir /data
