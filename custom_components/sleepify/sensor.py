"""Read-only Sleepify sensors. Values are computed by the control loop (Sleepify._publish)."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass as D, SensorEntity, SensorStateClass as S

from . import SleepifyEntity

MIN, DAYS = "min", "d"
# key, name, unit, device class, state class, enum options
SENSORS = [
    ("state", "State", None, D.ENUM, None, ["running", "idle", "yielded", "paused", "error"]),
    ("now_playing", "Now playing", None, None, None, None),
    ("next_window_start", "Next window start", None, D.TIMESTAMP, None, None),
    ("last_poll", "Last poll", None, D.TIMESTAMP, None, None),
    ("token_health", "Token health", None, D.ENUM, None, ["ok", "expiring_soon", "reauth_required", "error"]),
    ("reauth_days_left", "Re-auth days left", DAYS, None, S.MEASUREMENT, None),
    ("counted_minutes", "Counted minutes", MIN, None, S.MEASUREMENT, None),
    ("total_listened_minutes", "Total listened minutes", MIN, None, S.MEASUREMENT, None),
    ("remaining_minutes", "Remaining minutes", MIN, None, S.MEASUREMENT, None),
    ("progress_percent", "Progress", "%", None, S.MEASUREMENT, None),
    ("days_to_cutoff", "Days to cutoff", DAYS, None, None, None),
    ("pace", "Pace", None, D.ENUM, None, ["on_track", "behind", "infeasible"]),
    ("tonight_quota", "Tonight quota", MIN, None, None, None),
    ("bot_minutes_tonight", "Bot minutes tonight", MIN, None, None, None),
    ("last_night", "Last night", MIN, None, None, None),
    ("bot_minutes_today", "Bot minutes today", MIN, None, S.TOTAL_INCREASING, None),
    ("own_minutes_today", "Own minutes today", MIN, None, S.TOTAL_INCREASING, None),
    ("projected_total", "Projected total", MIN, None, None, None),
    ("self_test", "Self-test", None, None, None, None),
]


async def async_setup_entry(hass, entry, add) -> None:
    add([SleepifySensor(entry.runtime_data, *s) for s in SENSORS])


class SleepifySensor(SleepifyEntity, SensorEntity):
    def __init__(self, ctrl, key, name, unit, device_class, state_class, options) -> None:
        super().__init__(ctrl, key, name)
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        self._attr_options = options

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.key == "state":
            self.ctrl.state_entity_id = self.entity_id  # logbook entries attach to this entity

    @property
    def native_value(self):
        return self.ctrl.values.get(self.key)

    @property
    def extra_state_attributes(self):
        return self.ctrl.attrs.get(self.key)
