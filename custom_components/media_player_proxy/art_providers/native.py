"""Pass through the source entity's own picture."""

import asyncio
from collections import OrderedDict
import logging
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import aiohttp
from homeassistant.components.media_player import DATA_COMPONENT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .base import ArtProvider, ArtQuery, ArtResult
from .image_size import image_size, passes_gate

_LOGGER = logging.getLogger(__name__)
_FETCH_SECONDS = 10
_MAX_MEASUREMENTS = 128


def absolute_url(hass: HomeAssistant, path: str) -> str:
    """Make a Home Assistant relative path absolute when a base URL is known."""
    if not path.startswith("/"):
        return path
    try:
        return f"{get_url(hass)}{path}"
    except NoURLAvailableError:
        return path


def picture_id(picture: str) -> str:
    """Identify a picture URL, ignoring the access token."""
    parts = urlsplit(picture)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k != "token"])
    return urlunsplit(parts._replace(query=query))


class NativeArtProvider(ArtProvider):
    """Use the source's ``entity_picture`` as it is.

    For most sources this is a first choice. For Apple TV apps that allow
    lookups it is the last resort, when TMDB has nothing better.
    """

    name = "native"
    local = True

    def __init__(self, hass: HomeAssistant, *, apple_tv: bool = False) -> None:
        """Initialize."""
        self._hass = hass
        self._apple_tv = apple_tv

    def supports(self, query: ArtQuery) -> bool:
        """Apply to the kind of source this instance was made for."""
        if self._apple_tv:
            return query.rule is not None and query.rule.lookups
        return query.rule is None

    def peek(self, query: ArtQuery) -> ArtResult | None:
        """Return the source picture as an absolute URL."""
        if not query.entity_picture:
            return None
        return ArtResult(self.name, url=absolute_url(self._hass, query.entity_picture))

    async def async_get_art(self, query: ArtQuery) -> ArtResult | None:
        """Return the source picture."""
        return self.peek(query)


class GatedNativeArtProvider(ArtProvider):
    """Use an Apple TV's picture only if it is a usable poster."""

    name = "gated_native"

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self._hass = hass
        self._measured: OrderedDict[tuple, bool] = OrderedDict()

    def supports(self, query: ArtQuery) -> bool:
        """Apply to gated Apple TV apps that have a picture."""
        return bool(query.rule and query.rule.gate and query.entity_picture)

    def cache_key(self, query: ArtQuery) -> tuple:
        """Each picture of an item is judged separately."""
        return (*query.cache_key, picture_id(query.entity_picture or ""))

    def present(self, query: ArtQuery, result: ArtResult) -> ArtResult:
        """Use the current URL, whose access token may have changed."""
        return ArtResult(
            "native", url=absolute_url(self._hass, query.entity_picture or "")
        )

    async def async_get_art(self, query: ArtQuery) -> ArtResult | None:
        """Measure the picture and accept it if it passes."""
        key = self.cache_key(query)
        if (passed := self._measured.get(key)) is None:
            if not (content := await self._async_fetch(query)):
                return None
            passed = passes_gate(image_size(content))
            self._measured[key] = passed
            while len(self._measured) > _MAX_MEASUREMENTS:
                self._measured.popitem(last=False)
        return self.present(query, ArtResult("native")) if passed else None

    async def _async_fetch(self, query: ArtQuery) -> bytes | None:
        try:
            async with asyncio.timeout(_FETCH_SECONDS):
                # Ask the source entity directly when possible: no HTTP round trip.
                component = self._hass.data.get(DATA_COMPONENT)
                if component and (player := component.get_entity(query.entity_id)):
                    content, _ = await player.async_get_media_image()
                    return content
                url = absolute_url(self._hass, query.entity_picture or "")
                session = async_get_clientsession(self._hass)
                async with session.get(url) as response:
                    if response.status != 200:
                        return None
                    return await response.read()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.debug("Could not read artwork: %s", type(err).__name__)
        except Exception:
            _LOGGER.debug("Could not read artwork", exc_info=True)
        return None
