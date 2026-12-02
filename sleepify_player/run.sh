#!/bin/sh
# /data survives add-on restarts and updates; go-librespot keeps credentials in /data/state.json.
# device_auth = headless login: the log prints a code to enter at spotify.com/pair (first start only).
# Output goes to a PulseAudio null sink in HA's audio plugin: silent, yet consumed in real time
# like a sound card, so playback runs at normal speed (a bare pipe to /dev/null would not).
SINK=sleepify_null
pactl list short sinks | grep -q "$SINK" \
  || pactl load-module module-null-sink sink_name=$SINK sink_properties=device.description=Sleepify-null >/dev/null \
  || { echo "WARN: could not create null sink, using default output"; SINK=default; }
echo "audio sink: $SINK"
cat > /data/config.yml <<YAML
device_name: Sleepify
device_type: computer
audio_backend: pulseaudio
audio_backend_runtime_socket: "${PULSE_SERVER:-}"
audio_device: $SINK
zeroconf_enabled: false
credentials:
  type: device_auth
YAML
exec /usr/bin/go-librespot --config_dir /data
