"""Media Player Proxy: one media_player that mirrors whichever player is active."""

from collections import OrderedDict
from dataclasses import dataclass, field
import secrets
import shutil

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .art_providers import ArtProvider, ArtResolver
from .art_providers.asset import AssetArtProvider
from .art_providers.cache import PosterCache
from .art_providers.kodi import KodiArtProvider
from .art_providers.native import GatedNativeArtProvider, NativeArtProvider
from .art_providers.plex_resolver import PlexResolver
from .art_providers.tmdb import TmdbArtProvider
from .const import (
    CONF_CACHE_SIZE,
    CONF_PLAYERS,
    CONF_PLEX_TOKEN,
    CONF_PLEX_URL,
    CONF_SOURCES,
    CONF_TMDB_API_KEY,
    CONF_TYPE,
    DEFAULT_CACHE_SIZE,
    DOMAIN,
    TYPE_KODI,
)
from .http import ArtView

PLATFORMS = [Platform.MEDIA_PLAYER]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class ProxyData:
    """Runtime data of one config entry."""

    resolver: ArtResolver
    plex: PlexResolver | None = None
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    # key -> (bytes or file path, content type, fallback URL)
    images: OrderedDict[str, tuple[bytes | str, str, str | None]] = field(
        default_factory=OrderedDict
    )


type ProxyConfigEntry = ConfigEntry[ProxyData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the artwork view once."""
    hass.http.register_view(ArtView())
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ProxyConfigEntry) -> bool:
    """Set up one proxy."""
    session = async_get_clientsession(hass)
    # Provider order is the artwork resolution order.
    providers: list[ArtProvider] = [
        KodiArtProvider(
            session,
            entity_id,
            player[CONF_HOST],
            player[CONF_PORT],
            player.get(CONF_USERNAME, ""),
            player.get(CONF_PASSWORD, ""),
        )
        for entity_id in entry.data[CONF_SOURCES]
        if (player := entry.data[CONF_PLAYERS].get(entity_id, {})).get(CONF_TYPE)
        == TYPE_KODI
    ]
    providers.append(GatedNativeArtProvider(hass))
    providers.append(NativeArtProvider(hass))
    if api_key := entry.data.get(CONF_TMDB_API_KEY):
        size = entry.data.get(CONF_CACHE_SIZE, DEFAULT_CACHE_SIZE) * 1024 * 1024
        cache = PosterCache(_cache_dir(hass, entry), size) if size else None
        providers.append(
            TmdbArtProvider(session, api_key, cache, hass.async_add_executor_job)
        )
    # Apple TV fallbacks, after TMDB has had its chance.
    providers.append(AssetArtProvider())
    providers.append(NativeArtProvider(hass, apple_tv=True))

    plex = None
    if (url := entry.data.get(CONF_PLEX_URL)) and (
        token := entry.data.get(CONF_PLEX_TOKEN)
    ):
        plex = PlexResolver(session, url, token, providers)

    entry.runtime_data = ProxyData(ArtResolver(providers), plex)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ProxyConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ProxyConfigEntry) -> bool:
    """Unload one proxy."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ProxyConfigEntry) -> None:
    """Delete the cached posters of a removed proxy."""
    await hass.async_add_executor_job(shutil.rmtree, _cache_dir(hass, entry), True)


def _cache_dir(hass: HomeAssistant, entry: ProxyConfigEntry) -> str:
    return hass.config.path(".cache", DOMAIN, entry.entry_id)
