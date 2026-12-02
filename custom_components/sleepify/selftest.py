"""Self-test (proofs 1-4): a live 15-minute window starting 2 minutes after the button press.

T+0 start (running within 60 s) | T+4 yield: you play on another device | T+11 add-on restart and forced
token refresh | T+15 end (idle within 60 s) | +10 min: compare Spotify's log with observed playback.
Results go to sensor.sleepify_self_test (attributes), a notification and the logbook.
"""
from __future__ import annotations

import asyncio
import time as _time
from datetime import timedelta

from homeassistant.components import persistent_notification
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from . import SIGNAL, TEST_GRACE_S, TICK_S, logic

LEAD_S, LENGTH_S, YIELD_AT_S, RESTART_AT_S, LAG_S = 120, 900, 240, 660, 600


async def _until(cond, deadline: float, step: float = 1.0) -> float | None:
    """Time when cond() first holds, or None if the deadline passes."""
    while _time.time() < deadline:
        if cond():
            return _time.time()
        await asyncio.sleep(step)
    return None


def _addon_slug(hass) -> str | None:
    try:
        from homeassistant.components.hassio import get_addons_info
        return next((s for s in (get_addons_info(hass) or {}) if s.endswith("sleepify_player")), None)
    except Exception:
        return None


async def run(ctrl) -> None:
    if ctrl.test is not None:
        return
    hass = ctrl.hass
    now = dt_util.utcnow()
    start, end = now + timedelta(seconds=LEAD_S), now + timedelta(seconds=LEAD_S + LENGTH_S)
    s0, e0 = start.timestamp(), end.timestamp()
    ctrl.test = {"night": start.astimezone(dt_util.get_default_time_zone()).date(), "start": start, "end": end}
    ctrl.test_observed = 0.0
    ctrl.data["test_window"] = [s0, e0]
    await ctrl.async_save_now()
    r = ctrl.selftest = {"state": "running", "window_start": start.isoformat(), "window_end": end.isoformat()}
    running = lambda: ctrl.state == "running" and ctrl.bot_playing

    def phase(text: str) -> None:
        r["state"] = f"running: {text}"
        async_dispatcher_send(hass, SIGNAL)

    try:
        # Proof 1+2: starts at the window start
        phase("waiting for the window start")
        t = await _until(running, s0 + 90)
        r["start_delay_s"] = round(t - s0, 1) if t else None
        r["start_pass"] = t is not None and t - s0 <= 60

        # Proof 3: yield to your playback, no restart while you play, resume after you stop
        await asyncio.sleep(max(0, s0 + YIELD_AT_S - _time.time()))
        phase("yield: play something on another device now")
        persistent_notification.async_create(
            hass, "Self-test: play any song on your phone now, let it play about 1 minute, then pause it.",
            title="Sleepify self-test", notification_id="sleepify_selftest_yield")
        t_seen = await _until(lambda: ctrl.other_device is not None, _time.time() + 180)
        if t_seen is None:
            r["yield"] = "skipped: no playback on another device within 3 minutes"
        else:
            device, changed = ctrl.other_device, (ctrl.player or {}).get("changed_ts") or t_seen
            starts = ctrl.starts
            t_yield = await _until(lambda: ctrl.state == "yielded", t_seen + 60)
            t_free = await _until(lambda: ctrl.other_device is None, t_seen + 300)
            restarted = ctrl.starts != starts
            stopped = (ctrl.player or {}).get("changed_ts") or t_free
            t_back = await _until(running, (t_free or _time.time()) + TEST_GRACE_S + 3 * TICK_S) if t_free else None
            r["yield"] = {
                "device": device,
                "yield_s": round(t_yield - changed, 1) if t_yield else None,
                "started_while_you_played": restarted,
                "resume_s_after_you_stopped": round(t_back - stopped, 1) if t_back and stopped else None,
            }
            r["yield_pass"] = bool(t_yield and t_yield - changed <= 30 and not restarted and t_back)
        persistent_notification.async_dismiss(hass, "sleepify_selftest_yield")

        # Proof 4: player add-on restart and forced token refresh; time until playing again
        await asyncio.sleep(max(0, s0 + RESTART_AT_S - _time.time()))
        phase("restarting the player add-on")
        slug = _addon_slug(hass)
        t_r = _time.time()
        if slug:
            await hass.services.async_call("hassio", "addon_restart", {"addon": slug}, blocking=True)
        try:
            await ctrl.force_refresh()
            r["token_refresh"] = "ok"
        except Exception as err:
            r["token_refresh"] = f"failed: {err}"
        t_back = await _until(running, min(e0, t_r + 180))
        r["restart"] = {"addon": slug or "not found", "back_playing_s": round(t_back - t_r, 1) if t_back else None}
        r["restart_pass"] = bool(slug and t_back and r["token_refresh"] == "ok")

        # Proof 2: stops at the window end
        phase("waiting for the window end")
        await asyncio.sleep(max(0, e0 - _time.time()))
        t = await _until(lambda: ctrl.state != "running" and not ctrl.bot_playing, e0 + 90)
        r["end_delay_s"] = round(t - e0, 1) if t else None
        r["end_pass"] = t is not None and t - e0 <= 60
    except Exception as err:
        r["error"] = repr(err)
    # Not in a finally: on CancelledError (HA stopping) the stored window must survive so the test window
    # resumes after the restart (proof 4b).
    r["observed_minutes"] = round(ctrl.test_observed / 60, 1)
    r["transitions"] = [f"{dt_util.utc_from_timestamp(ts).isoformat(timespec='seconds')} {a} → {b}: {why}"
                        for ts, a, b, why in ctrl.test.get("transitions", [])]
    ctrl.test = None
    ctrl.data.pop("test_window", None)
    await ctrl.tick()

    # Proof 1: what Spotify logged for the window (recently-played lags, so wait)
    phase("waiting 10 minutes for Spotify's log")
    await asyncio.sleep(LAG_S)
    ctrl.last_poll_ts = 0
    await ctrl.tick()
    entries = ctrl.data["ledger"].get("entries", {})
    lo, hi = start.isoformat(), (end + timedelta(seconds=logic.BOT_SLACK_S)).isoformat()
    logged = [k for k, v in entries.items() if lo <= k <= hi and v[1] == "bot"]
    r["spotify_entries"] = len(logged)
    r["spotify_minutes"] = round(logic.logged_between(entries, start, end) / 60, 1)
    r["gap_minutes"] = round(r["spotify_minutes"] - r["observed_minutes"], 1)
    checks = [r.get("start_pass"), r.get("end_pass"), r.get("restart_pass"), r["spotify_entries"] > 0]
    if "yield_pass" in r:
        checks.append(r["yield_pass"])
    r["state"] = "passed" if all(checks) else "failed"
    summary = (f"Self-test {r['state']}: start {r.get('start_delay_s')} s, end {r.get('end_delay_s')} s, "
               f"yield {r.get('yield')}, restart {r.get('restart')}, Spotify logged {r['spotify_entries']} plays / "
               f"{r['spotify_minutes']} min vs {r['observed_minutes']} min observed.")
    ctrl.logbook(summary)
    persistent_notification.async_create(hass, summary, title="Sleepify self-test", notification_id="sleepify_selftest")
    async_dispatcher_send(hass, SIGNAL)
