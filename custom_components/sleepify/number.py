"""Numeric settings: target, starting minutes, buffer days."""
from homeassistant.components.number import NumberEntity, NumberMode

from . import SleepifyEntity

# key, name, max, unit
NUMBERS = [
    ("target", "Target minutes", 525600, "min"),
    ("starting_minutes", "Starting minutes", 525600, "min"),
    ("buffer_days", "Buffer days", 90, "d"),
]


async def async_setup_entry(hass, entry, add) -> None:
    add([SleepifyNumber(entry.runtime_data, *n) for n in NUMBERS])


class SleepifyNumber(SleepifyEntity, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_step = 1

    def __init__(self, ctrl, key, name, maximum, unit) -> None:
        super().__init__(ctrl, key, name)
        self._attr_native_max_value = maximum
        self._attr_native_unit_of_measurement = unit

    @property
    def native_value(self):
        return self.ctrl.settings[self.key]

    async def async_set_native_value(self, value: float) -> None:
        await self.ctrl.set(self.key, int(value))
