"""HTTP view serving artwork bytes that Home Assistant cannot fetch itself."""

from http import HTTPStatus
import secrets

from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.config_entries import ConfigEntryState

from .const import DOMAIN
from .files import async_read_image

ART_PATH = f"/api/{DOMAIN}_art"


class ArtView(HomeAssistantView):
    """Unauthenticated view, protected by an unguessable per-entry token."""

    url = ART_PATH + "/{token}/{key}"
    name = f"api:{DOMAIN}:art"
    requires_auth = False

    async def get(self, request: web.Request, token: str, key: str) -> web.Response:
        """Return cached artwork."""
        hass = request.app[KEY_HASS]
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is not ConfigEntryState.LOADED:
                continue
            data = entry.runtime_data
            if secrets.compare_digest(data.token.encode(), token.encode()):
                if image := data.images.get(key):
                    source, content_type, fallback = image
                    if (body := await async_read_image(hass, source)) is not None:
                        return web.Response(
                            body=body,
                            content_type=content_type,
                            headers={"Cache-Control": "max-age=3600"},
                        )
                    if fallback:
                        raise web.HTTPFound(fallback)
                break
        return web.Response(status=HTTPStatus.NOT_FOUND)
