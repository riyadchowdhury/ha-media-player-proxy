"""Pass through the source entity's own picture."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .base import ArtProvider, ArtQuery, ArtResult


def absolute_url(hass: HomeAssistant, path: str) -> str:
    """Make a Home Assistant relative path absolute when a base URL is known."""
    if not path.startswith("/"):
        return path
    try:
        return f"{get_url(hass)}{path}"
    except NoURLAvailableError:
        return path


class NativeArtProvider(ArtProvider):
    """Use the source's ``entity_picture``."""

    name = "native"
    local = True

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self._hass = hass

    def peek(self, query: ArtQuery) -> ArtResult | None:
        """Return the source picture as an absolute URL."""
        if not query.entity_picture:
            return None
        return ArtResult(self.name, url=absolute_url(self._hass, query.entity_picture))

    async def async_get_art(self, query: ArtQuery) -> ArtResult | None:
        """Return the source picture."""
        return self.peek(query)
