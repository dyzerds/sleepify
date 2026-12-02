"""Buttons: skip tonight, run the self-test."""
from homeassistant.components.button import ButtonEntity

from . import SleepifyEntity, selftest


async def async_setup_entry(hass, entry, add) -> None:
    c = entry.runtime_data
    add([SleepifyButton(c, "skip_tonight", "Skip tonight"), SleepifyButton(c, "self_test_run", "Run self-test")])


class SleepifyButton(SleepifyEntity, ButtonEntity):
    async def async_press(self) -> None:
        if self.key == "skip_tonight":
            self.ctrl.skip_tonight()
        else:  # selftest.run returns at once while a test window is active
            self.hass.async_create_background_task(selftest.run(self.ctrl), "sleepify_selftest")
