"""OAuth login with Spotify; reauth when the refresh token dies (6 months after authorization)."""
import logging
import time

from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.helpers import config_entry_oauth2_flow

from . import DOMAIN

SCOPES = ["user-read-playback-state", "user-modify-playback-state", "user-read-currently-playing",
          "user-read-recently-played", "playlist-read-private", "playlist-read-collaborative"]


class OAuth2FlowHandler(config_entry_oauth2_flow.AbstractOAuth2FlowHandler, domain=DOMAIN):
    DOMAIN = DOMAIN

    @property
    def logger(self) -> logging.Logger:
        return logging.getLogger(__name__)

    @property
    def extra_authorize_data(self) -> dict:
        return {"scope": " ".join(SCOPES)}

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_user()

    async def async_oauth_create_entry(self, data: dict):
        data["authorized_at"] = time.time()  # refresh tokens die 6 months after this
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="Sleepify", data=data)
