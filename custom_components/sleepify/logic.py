"""Pure Sleepify logic (no Home Assistant imports): windows, Wrapped year, ledger, quota, pace, state.

All instants are timezone-aware datetimes in UTC; `tz` is the Home Assistant zone (ZoneInfo).
Durations are seconds (float). Persisted structures are plain JSON-able dicts/lists.
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta

BOT_SLACK_S = 300  # a logged play belongs to a bot session if played_at is within this of it
KEEP_DAYS = 7  # raw entries and sessions kept for dedup/attribution


# ---------- Wrapped calendar ----------

def last_wednesday_of_november(year: int) -> date:
    d = date(year, 11, 30)
    return d - timedelta(days=(d.weekday() - 2) % 7)


def cutoff_error(cutoff: date) -> str | None:
    """Launch is only a sanity bound: the cutoff must fall before the earliest plausible launch."""
    bound = last_wednesday_of_november(cutoff.year)
    if cutoff >= bound:
        return f"Estimated cutoff {cutoff} must be before {bound} (last Wednesday of November)"
    return None


def deadline(cutoff: date, buffer_days: int) -> date:
    """Quota deadline: nights starting on or after this local date get no quota."""
    return cutoff - timedelta(days=buffer_days)


def year_span(cutoff: date, tz) -> tuple[datetime, datetime]:
    """Wrapped year Y = cutoff.year: [Jan 1 Y 00:00 local, end of the cutoff day)."""
    start = datetime(cutoff.year, 1, 1, tzinfo=tz)
    end = datetime.combine(cutoff + timedelta(days=1), time(0), tzinfo=tz)
    return start.astimezone(UTC), end.astimezone(UTC)


# ---------- windows (DST-correct) ----------

def window_for(night: date, start: time, end: time, tz) -> tuple[datetime, datetime]:
    """Window starting on local date `night`; ends the next day when end <= start.
    Nonexistent/ambiguous local times resolve with fold=0 (PEP 495). Length comes from UTC subtraction."""
    s = datetime.combine(night, start, tzinfo=tz)
    e = datetime.combine(night + timedelta(days=1) if end <= start else night, end, tzinfo=tz)
    return s.astimezone(UTC), e.astimezone(UTC)


def current_or_next_window(now: datetime, start: time, end: time, tz) -> tuple[date, datetime, datetime]:
    """(night, start, end) of the window containing `now`, else the next one."""
    today = now.astimezone(tz).date()
    for d in (today - timedelta(days=1), today, today + timedelta(days=1)):
        s, e = window_for(d, start, end, tz)
        if now < e:
            return d, s, e


def nights(first: date, until: date, start: time, end: time, tz):
    """Windows of the nights in [first, until)."""
    d = first
    while d < until:
        yield (d, *window_for(d, start, end, tz))
        d += timedelta(days=1)


# ---------- quota and pace ----------

def quota(night: date, remaining_s: float, until: date, start: time, end: time, tz) -> dict:
    """Tonight's quota = remaining / nights left before the deadline, capped at tonight's window length.
    Infeasible when remaining exceeds the summed length of every window left.
    Nights before Jan 1 of the deadline's year are not counted: Wrapped counts from Jan 1."""
    wins = list(nights(max(night, date(until.year, 1, 1)), until, start, end, tz))
    lengths = [(e - s).total_seconds() for _, s, e in wins]
    remaining_s = max(0.0, remaining_s)
    q = min(remaining_s / len(wins), lengths[0]) if wins else 0.0
    capacity = sum(lengths)
    return {"quota": q, "nights_left": len(wins), "capacity": capacity,
            "infeasible": remaining_s > capacity}


def pace(counted_s: float, target_s: float, days: dict, today: date, until: date, capacity_s: float) -> dict:
    """projected = counted + average daily bot seconds (last 7 full days) x days left to the deadline."""
    week = [days.get((today - timedelta(days=i)).isoformat(), [0, 0])[0] for i in range(1, 8)]
    days_left = max(0, (until - max(today, date(until.year, 1, 1))).days)  # Wrapped counts from Jan 1
    projected = counted_s + sum(week) / 7 * days_left
    if target_s - counted_s > capacity_s:
        status = "infeasible"
    elif projected >= target_s:
        status = "on_track"
    else:
        status = "behind"
    return {"status": status, "projected": projected}


# ---------- ledger (Spotify's recently-played is the only ground truth) ----------

def entry_seconds(duration_s: float, played_at: datetime, prev_played_at: datetime | None) -> float:
    """Minutes rule: a play counts for at most its duration and at most the time since the previous play
    ended (played_at marks the end of a play; see FINDINGS P3)."""
    if prev_played_at is None:
        return duration_s
    return max(0.0, min(duration_s, (played_at - prev_played_at).total_seconds()))


def in_session(t: datetime, sessions: list, now: datetime) -> bool:
    ts = t.timestamp()
    return any(s - BOT_SLACK_S <= ts <= (e if e is not None else now.timestamp()) + BOT_SLACK_S
               for s, e in sessions)


def ingest(items: list, led: dict, playlist_uri: str, tz, now: datetime) -> dict:
    """Add recently-played items to the ledger once each.

    items: [{"played_at": datetime, "duration_s": float, "context_uri": str|None}] in any order.
    led: {"entries": {iso: [seconds, "bot"|"own"|"seed"]},"days": {date: [bot_s, own_s]}, "sessions": [[start, end|None]]}
    A play is the bot's when it came from the configured playlist inside a recorded bot session.
    Returns {"new": n, "gap": bool}; gap means all items are newer than the newest known entry, so plays
    between polls may have been missed.
    """
    entries, days = led.setdefault("entries", {}), led.setdefault("days", {})
    sessions = led.setdefault("sessions", [])
    seeding = not led.get("seeded")  # first poll: plays from before install are already in starting minutes
    led["seeded"] = True
    gap = bool(entries) and len(items) >= 50 and min(i["played_at"] for i in items).isoformat() > max(entries)
    new = 0
    for it in sorted(items, key=lambda i: i["played_at"]):
        key = it["played_at"].isoformat()
        if key in entries:
            continue
        if seeding:
            entries[key] = [0.0, "seed"]
            continue
        # ponytail: linear scan over <=7 days of entries; bisect if the ledger ever grows large
        prev = max((k for k in entries if k < key), default=None)
        secs = entry_seconds(it["duration_s"], it["played_at"], datetime.fromisoformat(prev) if prev else None)
        who = "bot" if it.get("context_uri") == playlist_uri and in_session(it["played_at"], sessions, now) else "own"
        entries[key] = [secs, who]
        day = days.setdefault(it["played_at"].astimezone(tz).date().isoformat(), [0.0, 0.0])
        day[0 if who == "bot" else 1] += secs
        new += 1
    old = (now - timedelta(days=KEEP_DAYS)).isoformat()
    for k in [k for k in entries if k < old]:
        del entries[k]
    led["sessions"] = [s for s in sessions if s[1] is None or s[1] > now.timestamp() - KEEP_DAYS * 86400]
    return {"new": new, "gap": gap}


def totals(days: dict, starting_min: float, cutoff: date) -> dict:
    """counted = starting + bot (drives the quota); total = starting + bot + own (tracked only)."""
    lo, hi = date(cutoff.year, 1, 1).isoformat(), cutoff.isoformat()
    bot = sum(v[0] for k, v in days.items() if lo <= k <= hi)
    own = sum(v[1] for k, v in days.items() if lo <= k <= hi)
    return {"counted": starting_min * 60 + bot, "total": starting_min * 60 + bot + own}


def logged(entries: dict, start: datetime, end: datetime, who: str = "bot") -> list:
    """Seconds of each play Spotify logged for `who` with played_at in [start, end + slack]."""
    lo, hi = start.isoformat(), (end + timedelta(seconds=BOT_SLACK_S)).isoformat()
    return [v[0] for k, v in entries.items() if lo <= k <= hi and v[1] == who]


# ---------- state ----------

def decide(*, config_error, paused, idle_reason, quota_met, other_device, since_other_s, grace_s):
    """Top rule wins. Never takes playback from another device: it yields while one plays, and for
    `grace_s` after it last played."""
    if config_error:
        return "error", config_error
    if paused:
        return "paused", "paused by switch"
    if idle_reason:
        return "idle", idle_reason
    if quota_met:
        return "idle", "tonight's quota met"
    if other_device:
        return "yielded", f"'{other_device}' is playing"
    if since_other_s < grace_s:
        return "yielded", f"your playback stopped {since_other_s:.0f} s ago, waiting {grace_s} s"
    return "running", "playing toward tonight's quota"


# ---------- input ----------

def playlist_uri(text: str) -> str | None:
    """Accept an open.spotify.com playlist link or a spotify:playlist: URI."""
    m = re.search(r"playlist[/:]([A-Za-z0-9]{22})", text or "")
    return f"spotify:playlist:{m.group(1)}" if m else None
