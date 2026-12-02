"""Estimated Wrapped cutoff. Must fall before the last Wednesday of November (checked by the loop)."""
from datetime import date

from homeassistant.components.date import DateEntity

from . import SleepifyEntity


async def async_setup_entry(hass, entry, add) -> None:
    add([SleepifyDate(entry.runtime_data, "cutoff", "Estimated cutoff")])


class SleepifyDate(SleepifyEntity, DateEntity):
    @property
    def native_value(self) -> date:
        return date.fromisoformat(self.ctrl.settings[self.key])

    async def async_set_value(self, value: date) -> None:
        await self.ctrl.set(self.key, value.isoformat())
