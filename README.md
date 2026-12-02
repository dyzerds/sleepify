# Sleepify

A personal Home Assistant project. It plays a Spotify playlist on your own account during a nightly window, so that your Spotify Wrapped minutes reach a target you set. It counts only what Spotify itself logs (`/me/player/recently-played`). It recomputes each night's quota, steps aside when you start listening yourself, and exposes everything as entities.

> **Warning:** Spotify's User Guidelines prohibit "artificially increasing play counts … using any bot, script or other automated process". Using this can get your account suspended, and Spotify may filter the plays out of Wrapped. Use it on your own account only, and at your own risk.

## Requirements
- Home Assistant OS (amd64 or aarch64) with HACS.
- Spotify Premium.
- A Spotify developer app with the redirect URI `https://my.home-assistant.io/redirect/oauth`.
- A Spotify Soloist API key, from developer.spotify.com/dashboard/soloist.

## Install
1. **Player:**
   1. Go to Settings → Add-ons → Add-on Store → ⋮ → Repositories, and add this repository's URL.
   2. Install **Sleepify Player**, put your Soloist API key in its Configuration tab, and start it.
   3. Pair once: in the Spotify app on the same network, open the device picker, select **Sleepify**, and start playback.
2. **Integration:** in HACS, go to ⋮ → Custom repositories, add this URL with category *Integration*, then download **Sleepify** and restart Home Assistant. *(Not released yet.)*

## Layout
- `sleepify_player/`: the add-on. It fetches [Spotify Soloist](https://developer.spotify.com/documentation/soloist) from Spotify's CDN at start; the binary is not part of this repository.
- `custom_components/sleepify/`: the integration.
