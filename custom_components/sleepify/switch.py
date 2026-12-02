"""Pause switch: while on, the bot does not play (and stops if it is playing)."""
from homeassistant.components.switch import SwitchEntity

from . import SleepifyEntity


async def async_setup_entry(hass, entry, add) -> None:
    add([SleepifySwitch(entry.runtime_data, "paused", "Paused")])


class SleepifySwitch(SleepifyEntity, SwitchEntity):
    @property
    def is_on(self) -> bool:
        return self.ctrl.settings[self.key]

    async def async_turn_on(self, **kwargs) -> None:
        await self.ctrl.set(self.key, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.ctrl.set(self.key, False)
