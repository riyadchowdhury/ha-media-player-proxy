"""Constants for the Media Player Proxy integration."""

from typing import Final

DOMAIN: Final = "media_player_proxy"

CONF_SOURCES: Final = "sources"
CONF_PLAYERS: Final = "players"
CONF_TYPE: Final = "type"
CONF_TMDB_API_KEY: Final = "tmdb_api_key"
CONF_PLEX_URL: Final = "plex_url"
CONF_PLEX_TOKEN: Final = "plex_token"
CONF_CACHE_SIZE: Final = "poster_cache_mb"

TYPE_AUTO: Final = "auto"
TYPE_KODI: Final = "kodi"

DEFAULT_NAME: Final = "Media Player Proxy"
DEFAULT_CACHE_SIZE: Final = 200
DEFAULT_KODI_PORT: Final = 8080
DEFAULT_KODI_USERNAME: Final = "kodi"

ATTR_ACTIVE_SOURCE: Final = "active_source"
ATTR_ART_SOURCE: Final = "art_source"
ATTR_TITLE_SOURCE: Final = "title_source"
ATTR_APP_RULE: Final = "app_rule"
ATTR_PLEX_RATING_KEY: Final = "plex_rating_key"

POSITIVE_TTL: Final = 6 * 60 * 60
# A title keeps the same TMDB poster, unlike a Kodi library item.
TMDB_TTL: Final = 90 * 24 * 60 * 60
NEGATIVE_TTL: Final = 5 * 60
