"""Paused: while on, the bot does not play (and stops if it is playing).
Play now: while on, the bot plays outside the window and past the quota, until turned off."""
from homeassistant.components.switch import SwitchEntity

from . import SleepifyEntity


async def async_setup_entry(hass, entry, add) -> None:
    add([SleepifySwitch(entry.runtime_data, "paused", "Paused"), SleepifySwitch(entry.runtime_data, "manual", "Play now")])


class SleepifySwitch(SleepifyEntity, SwitchEntity):
    @property
    def is_on(self) -> bool:
        return self.ctrl.settings[self.key]

    async def async_turn_on(self, **kwargs) -> None:
        await self.ctrl.set(self.key, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.ctrl.set(self.key, False)
