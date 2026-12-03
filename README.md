# Sleepify

A personal Home Assistant project. It plays a Spotify playlist on your own account during a nightly window, so that your Spotify Wrapped minutes reach a target you set. It counts only what Spotify itself logs (`/me/player/recently-played`). It recomputes each night's quota, steps aside when you start listening yourself, and exposes everything as entities.

> **Warning:** Spotify's User Guidelines prohibit "artificially increasing play counts … using any bot, script or other automated process". Using this can get your account suspended, and Spotify may filter the plays out of Wrapped. Use it on your own account only, and at your own risk.

## Requirements
- Home Assistant OS (amd64 or aarch64) with Marketplace or HACS.
- Spotify Premium.
- A Spotify developer app with the redirect URI `https://my.home-assistant.io/redirect/oauth`.
- A Spotify Soloist API key, from developer.spotify.com/dashboard/soloist.

## Install
1. **Player:**
   1. Go to Settings → Add-ons → Add-on Store → ⋮ → Repositories, and add this repository's URL.
   2. Install **Sleepify Player**, put your Soloist API key in its Configuration tab, and start it.
   3. Pair once: in the Spotify app on the same network, open the device picker, select **Sleepify**, and start playback.
2. **Integration:** in Marketplace (or HACS), add this URL as a custom repository with category *Integration*, then download **Sleepify** and restart Home Assistant.
3. Go to Settings → Devices & services → Add integration → **Sleepify**. Enter the Spotify app's client ID and secret, then log in to Spotify. If the login ends on an unreachable `homeassistant.local:8123` page, set your Home Assistant address at my.home-assistant.io and try again.
4. On the **Sleepify** device, set **Target minutes**, **Starting minutes** and **Playlist**. The window (01:00–08:00), **Buffer days** (21) and **Estimated cutoff** have defaults.

## How it works
- During the window it plays the playlist on the **Sleepify** device until tonight's quota is met. Quota = minutes remaining ÷ nights left before (cutoff − buffer), capped at the window length. Nights count from Jan 1, because Wrapped counts from Jan 1; the bot does not play in December.
- It never takes playback from another device. While you play elsewhere it waits, and it resumes 5 minutes after you stop.
- Minutes come only from Spotify's recently-played log. Bot plays count toward the target. Your own listening is tracked in **Total listened minutes** but does not lower the quota.
- Spotify logins expire 6 months after authorization. **Re-auth days left** counts down, and Home Assistant asks you to log in again when needed.
- **Play now** makes the bot play outside the window and past tonight's quota, until you turn it off. It still yields to your own listening and does not play before Jan 1.
- **Run self-test** runs a 15-minute live test window (start, yield to your phone, player restart, end) and reports in the **Self-test** sensor.

## Layout
- `sleepify_player/`: the add-on. It fetches [Spotify Soloist](https://developer.spotify.com/documentation/soloist) from Spotify's CDN at start; the binary is not part of this repository.
- `custom_components/sleepify/`: the integration.
