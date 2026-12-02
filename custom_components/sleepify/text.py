"""Playlist: an open.spotify.com playlist link or a spotify:playlist: URI."""
from homeassistant.components.text import TextEntity

from . import SleepifyEntity


async def async_setup_entry(hass, entry, add) -> None:
    add([SleepifyText(entry.runtime_data, "playlist", "Playlist")])


class SleepifyText(SleepifyEntity, TextEntity):
    _attr_native_max = 255

    @property
    def native_value(self) -> str:
        return self.ctrl.settings[self.key]

    async def async_set_value(self, value: str) -> None:
        await self.ctrl.set(self.key, value.strip())
