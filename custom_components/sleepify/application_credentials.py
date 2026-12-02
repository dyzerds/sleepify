"""Spotify OAuth endpoints for Home Assistant's application credentials."""
from homeassistant.components.application_credentials import AuthorizationServer


async def async_get_authorization_server(hass) -> AuthorizationServer:
    return AuthorizationServer(authorize_url="https://accounts.spotify.com/authorize",
                               token_url="https://accounts.spotify.com/api/token")
