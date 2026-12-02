"""Window start and end (local time, DST-aware)."""
from datetime import time

from homeassistant.components.time import TimeEntity

from . import SleepifyEntity


async def async_setup_entry(hass, entry, add) -> None:
    c = entry.runtime_data
    add([SleepifyTime(c, "window_start", "Window start"), SleepifyTime(c, "window_end", "Window end")])


class SleepifyTime(SleepifyEntity, TimeEntity):
    @property
    def native_value(self) -> time:
        return time.fromisoformat(self.ctrl.settings[self.key])

    async def async_set_value(self, value: time) -> None:
        await self.ctrl.set(self.key, value.replace(microsecond=0).isoformat())
