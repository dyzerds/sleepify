#!/bin/sh
# Runs Spotify Soloist, Spotify's official headless Connect receiver.
# The binary is fetched from Spotify's CDN at every start and never stored in this repository,
# because Spotify does not allow redistributing it. Builds expire 90 days after their build date
# (exit code 10); the loop then fetches a fresh build and starts again.
set -u
KEY=$(jq -r '.api_key // ""' /data/options.json)
[ -n "$KEY" ] || { echo "ERROR: set api_key in the add-on configuration (developer.spotify.com/dashboard/soloist)"; exit 1; }
case "$(uname -m)" in
  x86_64) ARCH=x86_64 ;;
  aarch64) ARCH=arm64 ;;
  *) echo "ERROR: unsupported architecture $(uname -m)"; exit 1 ;;
esac
BIN=/data/soloist

# Output goes to a PulseAudio null sink in HA's audio plugin: silent, yet consumed in real time
# like a sound card, so playback runs at normal speed.
SINK=sleepify_null
pactl list short sinks | grep -q "$SINK" \
  || pactl load-module module-null-sink sink_name=$SINK sink_properties=device.description=Sleepify-null >/dev/null \
  || echo "WARN: could not create the null sink"
export PULSE_SINK=$SINK

while :; do
  mkdir -p /tmp/dl
  if curl -sf -L -o /tmp/dl/s.tgz "https://soloist-builds.spotifycdn.com/soloist_release_$ARCH.tar.gz" \
     && tar -xzf /tmp/dl/s.tgz -C /tmp/dl && [ -x /tmp/dl/soloist ]; then
    mv /tmp/dl/soloist "$BIN"
  else
    echo "WARN: download failed, using the existing build"
  fi
  rm -rf /tmp/dl
  "$BIN" --version
  ldd "$BIN" | grep "not found"
  "$BIN" --device-name Sleepify --api-key "$KEY" --data-dir /data/state --cache-dir /tmp/cache --cache-size 100
  rc=$?
  [ "$rc" -eq 10 ] || exit "$rc"
  echo "Build expired, fetching a new one"
  sleep 60
done
