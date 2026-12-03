"""Sleepify: plays a playlist on the "Sleepify" Spotify Connect device during a nightly window, so that
Spotify Wrapped minutes reach a target. Spotify's recently-played log is the only ground truth."""
from __future__ import annotations

import json
import logging
import random
import time as _time
# Aliased: the date.py and time.py platform modules become package attributes named date and time on import.
from datetime import date as Date, datetime, time as Time, timedelta

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import logic

_LOGGER = logging.getLogger(__name__)
DOMAIN = "sleepify"
PLATFORMS = ["sensor", "number", "time", "date", "text", "switch", "button"]
SIGNAL = f"{DOMAIN}_update"
API = "https://api.spotify.com/v1"
DEVICE_NAME = "Sleepify"  # device name set in the Sleepify Player add-on
TICK_S = 15
POLL_S = 8 * 60  # FINDINGS P6: 50 entries / (max(playlist peak 21.4/h, 120/h skip spree) x 3) = 8.3 min
GRACE_S, TEST_GRACE_S = 300, 30
MISSING_S = 300  # notify when the player device is missing this long while it should play
TOKEN_LIFE_S = 182 * 86400  # Spotify refresh tokens die 6 months after authorization
DEFAULTS = {"target": 0, "starting_minutes": 0, "buffer_days": 21, "window_start": "01:00:00",
            "window_end": "08:00:00", "cutoff": "2027-11-15", "playlist": "", "paused": False,
            "manual": False}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    impl = await config_entry_oauth2_flow.async_get_config_entry_implementation(hass, entry)
    ctrl = Sleepify(hass, entry, config_entry_oauth2_flow.OAuth2Session(hass, entry, impl))
    await ctrl.async_load()
    entry.runtime_data = ctrl
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_track_time_interval(hass, ctrl.tick, timedelta(seconds=TICK_S)))
    entry.async_on_unload(ctrl.async_save_now)
    hass.async_create_task(ctrl.tick())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


class SpotifyBusy(Exception):
    """Rate limited (429): skip API calls until Retry-After passes."""


class Sleepify:
    """The control loop: one tick every 15 s, state machine, ledger, quota."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, session) -> None:
        self.hass, self.entry, self.session = hass, entry, session
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.data: dict = {}
        self.state, self.reason = "idle", "starting"
        self.player: dict | None = None
        self.bot_playing = True  # unknown after a (re)start: forces one /me/player read, so a bot left playing past the window is stopped
        self.other_device: str | None = None
        self.last_other_ts = 0.0
        self.last_tick_ts = _time.time()
        self.last_poll_ts = 0.0
        self.last_poll: datetime | None = None
        self.backoff_until = 0.0
        self.missing_since: float | None = None
        self.auth_failed = False
        self.token_error = False
        self.test: dict | None = None  # self-test window override
        self.test_observed = 0.0
        self.starts = 0  # playback start commands sent (self-test checks none happen while you play)
        self.selftest: dict = {"state": "never run"}
        self.values: dict = {}
        self.attrs: dict = {}
        self.state_entity_id: str | None = None
        self._busy = False
        self._notified: dict = {}

    # ---------- persistence ----------
    async def async_load(self) -> None:
        self.data = await self.store.async_load() or {}
        self.data.setdefault("settings", {})
        for k, v in DEFAULTS.items():
            self.data["settings"].setdefault(k, v)
        self.data.setdefault("ledger", {})
        self.data.setdefault("nights", {})
        t = self.data.get("test_window")  # a self-test window outlives an HA restart (proof 4b); its report does not
        if t and t[1] > _time.time():
            s, e = dt_util.utc_from_timestamp(t[0]), dt_util.utc_from_timestamp(t[1])
            self.test = {"night": s.astimezone(dt_util.get_default_time_zone()).date(), "start": s, "end": e,
                         "restored": True}

    def save(self) -> None:
        self.store.async_delay_save(lambda: self.data, 30)

    async def async_save_now(self) -> None:
        await self.store.async_save(self.data)

    @property
    def settings(self) -> dict:
        return self.data["settings"]

    async def set(self, key: str, value) -> None:
        self.settings[key] = value
        if key not in ("paused", "playlist", "manual"):
            # quota inputs changed: recompute tonight's quota on the next tick
            for rec in self.data["nights"].values():
                rec.pop("quota", None)
        self.save()
        await self.tick()

    @property
    def window(self) -> tuple[Time, Time]:
        return Time.fromisoformat(self.settings["window_start"]), Time.fromisoformat(self.settings["window_end"])

    def skip_tonight(self) -> None:
        night, _, _ = logic.current_or_next_window(dt_util.utcnow(), *self.window, dt_util.get_default_time_zone())
        self.data["skip_night"] = night.isoformat()
        self.save()
        self.hass.async_create_task(self.tick())

    # ---------- Spotify Web API ----------
    async def api(self, method: str, path: str, params: dict | None = None, body: dict | None = None):
        if _time.time() < self.backoff_until:
            raise SpotifyBusy
        try:
            await self.session.async_ensure_token_valid()
        except Exception as err:  # refresh failed: invalid_grant (expired/revoked) means re-login
            if (getattr(err, "status", None) in (400, 401) or "invalid_grant" in str(err)
                    or "Reauth" in type(err).__name__):
                self.auth_failed = True
                raise ConfigEntryAuthFailed(str(err)) from err
            self.token_error = True
            raise
        self.auth_failed = self.token_error = False
        resp = await self.session.async_request(method, API + path, params=params, json=body)
        if resp.status == 429:
            self.backoff_until = _time.time() + int(resp.headers.get("Retry-After", "5"))
            raise SpotifyBusy
        raw = await resp.text()
        try:
            return resp.status, (json.loads(raw) if raw.strip() else None)
        except ValueError:  # some player endpoints answer 200 with a bare snapshot id
            return resp.status, None

    async def force_refresh(self) -> None:
        """Expire the stored access token, then refresh it (self-test: proves refresh recovery)."""
        token = {**self.entry.data["token"], "expires_at": 0}
        self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "token": token})
        await self.session.async_ensure_token_valid()

    async def read_player(self) -> dict | None:
        status, p = await self.api("GET", "/me/player")
        if status != 200 or not p:
            return None
        dev, item = p.get("device") or {}, p.get("item") or {}
        return {"device": dev.get("name"), "device_id": dev.get("id"), "is_playing": bool(p.get("is_playing")),
                "changed_ts": (p.get("timestamp") or 0) / 1000 or None,  # when Spotify last saw play/pause/skip
                "track": item.get("name"), "artists": ", ".join(a["name"] for a in item.get("artists", []))}

    async def bot_device_id(self) -> str | None:
        _, d = await self.api("GET", "/me/player/devices")
        return next((x["id"] for x in (d or {}).get("devices", []) if x["name"] == DEVICE_NAME), None)

    async def start_playback(self, uri: str) -> bool:
        dev = await self.bot_device_id()
        now = _time.time()
        if not dev:
            self.missing_since = self.missing_since or now
            if now - self.missing_since > MISSING_S:
                self.notify("missing", f"The Spotify device '{DEVICE_NAME}' is not available. "
                            "Check that the Sleepify Player add-on is running.")
            return False
        self.missing_since = None
        body = {"context_uri": uri}
        status, d = await self.api("GET", f"/playlists/{uri.rsplit(':', 1)[1]}/items", {"limit": 1, "fields": "total"})
        if status == 200 and (d or {}).get("total"):
            body["offset"] = {"position": random.randrange(d["total"])}  # vary where each session starts
        self.starts += 1
        status, _ = await self.api("PUT", "/me/player/play", {"device_id": dev}, body)
        if status not in (200, 202, 204):
            _LOGGER.warning("play on %s returned HTTP %s", DEVICE_NAME, status)
            return False
        await self.api("PUT", "/me/player/shuffle", {"state": "true", "device_id": dev})  # 403 before play (P2b)
        return True

    async def poll_recent(self, now: datetime, tz, playlist: str | None) -> None:
        status, d = await self.api("GET", "/me/player/recently-played", {"limit": 50})
        if status != 200 or not d:
            return
        items = [{"played_at": datetime.fromisoformat(x["played_at"]),
                  "duration_s": x["track"]["duration_ms"] / 1000,
                  "context_uri": (x.get("context") or {}).get("uri")}
                 for x in d.get("items", []) if x.get("track")]
        r = logic.ingest(items, self.data["ledger"], playlist or "", tz, now)
        self.last_poll_ts, self.last_poll = _time.time(), now
        if r["gap"]:
            self.notify("gap", "More than 50 plays happened between two checks of recently-played; "
                        "some plays may be missing from the totals.", daily=True)
        if r["new"]:
            self.save()

    # ---------- notifications / logbook ----------
    def notify(self, key: str, message: str, daily: bool = False) -> None:
        stamp = dt_util.now().date().isoformat() if daily else message
        if self._notified.get(key) == stamp:
            return
        self._notified[key] = stamp
        persistent_notification.async_create(self.hass, message, title="Sleepify", notification_id=f"sleepify_{key}")

    def logbook(self, message: str) -> None:
        try:
            from homeassistant.components.logbook import async_log_entry
            async_log_entry(self.hass, "Sleepify", message, DOMAIN, self.state_entity_id)
        except Exception:  # logbook not loaded
            _LOGGER.info(message)

    # ---------- the loop ----------
    async def tick(self, _now=None) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            await self._step()
        except SpotifyBusy:
            pass
        except ConfigEntryAuthFailed:
            self._set_state("error", "Spotify login expired: re-authenticate Sleepify")
            self.entry.async_start_reauth(self.hass)
        except Exception as err:  # keep the loop alive; the state shows the problem
            _LOGGER.exception("Sleepify tick failed")
            self._set_state("error", f"{type(err).__name__}: {err}")
        finally:
            self._busy = False
            self.last_tick_ts = _time.time()
            async_dispatcher_send(self.hass, SIGNAL)

    def _set_state(self, state: str, reason: str) -> None:
        if state != self.state:
            self.logbook(f"{self.state} → {state}: {reason}")
            if self.test is not None:
                self.test.setdefault("transitions", []).append((_time.time(), self.state, state, reason))
        self.state, self.reason = state, reason

    def _roll_year(self, today: Date) -> None:
        st = self.settings
        cutoff = Date.fromisoformat(st["cutoff"])
        if today.year > cutoff.year:
            st["cutoff"] = cutoff.replace(year=today.year).isoformat()
            st["starting_minutes"] = 0
            days = self.data["ledger"].get("days", {})
            for k in [k for k in days if k < f"{today.year - 1}-12-01"]:
                del days[k]
            self.notify("year", f"New Wrapped year {today.year}: the cutoff moved to {st['cutoff']} and starting "
                        "minutes were reset to 0. Review both.")
            self.save()

    async def _step(self) -> None:
        now, tz = dt_util.utcnow(), dt_util.get_default_time_zone()
        ts, today = now.timestamp(), now.astimezone(tz).date()
        self._roll_year(today)
        st = self.settings
        w_start, w_end = self.window
        cutoff = Date.fromisoformat(st["cutoff"])
        playlist = logic.playlist_uri(st["playlist"])
        test = self.test
        if test and test.get("restored") and now >= test["end"]:
            self.test = test = None
            self.data.pop("test_window", None)
        if test:
            night, ws, we = test["night"], test["start"], test["end"]
        else:
            night, ws, we = logic.current_or_next_window(now, w_start, w_end, tz)
        in_window = ws <= now < we
        manual = st["manual"] and not test  # Play now: plays outside the window and past the quota

        if ts - self.last_poll_ts >= POLL_S:
            await self.poll_recent(now, tz, playlist)

        # /me/player only while it matters: window open or the bot may still be playing
        if in_window or manual or self.bot_playing or self.state == "yielded":
            self.player = await self.read_player()
        else:
            self.player = None
        p = self.player
        bot_active = bool(p) and p["device"] == DEVICE_NAME
        was_playing, self.bot_playing = self.bot_playing, bot_active and p["is_playing"]
        self.other_device = p["device"] if p and not bot_active and p["is_playing"] else None
        if self.other_device:
            self.last_other_ts = ts

        led = self.data["ledger"]
        sessions = led.setdefault("sessions", [])
        if self.bot_playing and not (sessions and sessions[-1][1] is None):
            sessions.append([ts, None])
        elif not self.bot_playing and sessions and sessions[-1][1] is None:
            sessions[-1][1] = ts
            self.save()

        # observed bot time (fast signal for tonight's stop; Spotify's log closes the loop the next day)
        dt = min(ts - self.last_tick_ts, 2 * TICK_S)
        rec = self.data["nights"].setdefault(night.isoformat(), {}) if in_window and not test else None
        if was_playing and self.bot_playing and self.state == "running":
            if test:
                self.test_observed += dt
            elif rec is not None:
                rec["observed"] = rec.get("observed", 0) + dt

        tot = logic.totals(led.get("days", {}), st["starting_minutes"], cutoff)
        target_s = st["target"] * 60
        until = logic.deadline(cutoff, int(st["buffer_days"]))
        q = logic.quota(night, target_s - tot["counted"], until, w_start, w_end, tz)  # tonight, or the next night
        if rec is not None and "quota" not in rec:
            rec["quota"] = q["quota"]
            self.save()
        if st["target"] and q["infeasible"]:
            self.notify("infeasible", f"Target {st['target']:.0f} min is out of reach: "
                        f"{(target_s - tot['counted']) / 60:.0f} min remain but only {q['capacity'] / 60:.0f} min "
                        "of window time is left before the deadline.", daily=True)

        ys, ye = logic.year_span(cutoff, tz)
        idle = None
        if not playlist:
            idle = "playlist not set" if not st["playlist"] else "playlist link not recognized"
        elif test:
            idle = None if in_window else "outside self-test window"
        elif now < ys:
            idle = f"Wrapped {cutoff.year} counting starts on Jan 1"
        elif now >= ye:
            idle = "Wrapped window closed"
        elif manual:
            pass  # ignores the target, the window, the quota deadline and Skip tonight
        elif not st["target"]:
            idle = "target not set"
        elif tot["counted"] >= target_s:
            idle = "target reached"
        elif not in_window:
            idle = "outside window"
        elif night >= until:
            idle = "past the quota deadline"
        elif self.data.get("skip_night") == night.isoformat():
            idle = "skipping tonight"
        quota_met = not manual and rec is not None and rec.get("observed", 0) >= rec.get("quota", 0)
        state, reason = logic.decide(
            config_error=logic.cutoff_error(cutoff), paused=st["paused"] and not test, idle_reason=idle,
            quota_met=quota_met, other_device=self.other_device, since_other_s=ts - self.last_other_ts,
            grace_s=TEST_GRACE_S if test else GRACE_S)
        if state == "running" and manual:
            reason = "Play now is on"

        if state == "running" and not self.bot_playing:
            if not await self.start_playback(playlist):
                reason = f"waiting for the '{DEVICE_NAME}' device"
        elif state != "running" and self.bot_playing:
            await self.api("PUT", "/me/player/pause", {"device_id": p["device_id"]})  # only ever the bot
        if state == "error" and "cutoff" in reason:
            self.notify("cutoff", reason)
        self._set_state(state, reason)
        self._publish(tz, today, night, ws, we, in_window, rec, tot, target_s, until, q, cutoff)

    def _publish(self, tz, today, night, ws, we, in_window, rec, tot, target_s, until, q, cutoff) -> None:
        led = self.data["ledger"]
        entries, days = led.get("entries", {}), led.get("days", {})
        w_start, w_end = self.window
        nxt = logic.window_for(night + timedelta(days=1), w_start, w_end, tz)[0] if in_window else ws
        last_night = night - timedelta(days=1)
        lw = logic.window_for(last_night, w_start, w_end, tz)
        last_rec = self.data["nights"].get(last_night.isoformat(), {})
        pc = logic.pace(tot["counted"], target_s, days, today, until, q["capacity"])
        authorized = self.entry.data.get("authorized_at")
        days_left = (authorized + TOKEN_LIFE_S - _time.time()) / 86400 if authorized else None
        if self.auth_failed:
            health = "reauth_required"
        elif self.token_error:
            health = "error"
        elif days_left is not None and days_left < 14:
            health = "expiring_soon"
            self.notify("reauth", f"Sleepify's Spotify login expires in {days_left:.0f} days. Re-authenticate "
                        "from Settings > Devices & services > Sleepify.", daily=True)
        else:
            health = "ok"
        today_rec = days.get(today.isoformat(), [0, 0])
        p = self.player
        m = lambda s: round(s / 60, 1)
        self.values = {
            "state": self.state,
            "now_playing": f"{p['track']} – {p['artists']}" if p and p["device"] == DEVICE_NAME and p["track"] else None,
            "next_window_start": nxt,
            "last_poll": self.last_poll,
            "token_health": health,
            "reauth_days_left": round(days_left, 1) if days_left is not None else None,
            "counted_minutes": m(tot["counted"]),
            "total_listened_minutes": m(tot["total"]),
            "remaining_minutes": m(max(0, target_s - tot["counted"])),
            "progress_percent": round(100 * tot["counted"] / target_s, 1) if target_s else None,
            "days_to_cutoff": (cutoff - max(today, Date(cutoff.year, 1, 1))).days,  # Wrapped counts from Jan 1
            "pace": pc["status"] if target_s else None,
            "tonight_quota": m(rec["quota"]) if rec and "quota" in rec else m(q["quota"]),
            "bot_minutes_tonight": m(sum(logic.logged(entries, ws, we))),
            "last_night": m(sum(logic.logged(entries, *lw))),
            "bot_minutes_today": m(today_rec[0]),
            "own_minutes_today": m(today_rec[1]),
            "projected_total": m(pc["projected"]) if target_s else None,
            "self_test": self.selftest.get("state"),
        }
        self.attrs = {
            "state": {"reason": self.reason},
            "tonight_quota": {"nights_left": q["nights_left"], "deadline": until.isoformat(),
                              "infeasible": q["infeasible"]},
            "bot_minutes_tonight": {"observed_minutes": m((rec or {}).get("observed", 0)),
                                    "window_start": ws.isoformat(), "window_end": we.isoformat()},
            "last_night": {"quota_minutes": m(last_rec.get("quota", 0)),
                           "observed_minutes": m(last_rec.get("observed", 0))},
            "self_test": {k: v for k, v in self.selftest.items() if k != "state"},
        }


class SleepifyEntity(Entity):
    """Base for all Sleepify entities: one device, pushed updates from the control loop."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, ctrl: Sleepify, key: str, name: str) -> None:
        self.ctrl, self.key = ctrl, key
        self._attr_unique_id = f"{ctrl.entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, ctrl.entry.entry_id)}, name="Sleepify")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL, self.async_write_ha_state))
