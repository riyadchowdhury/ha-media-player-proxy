"""Resolve the playing item to a Plex ratingKey. Metadata only, no artwork."""

from collections import OrderedDict
from collections.abc import Sequence
import logging
import time
from typing import Any

import aiohttp

from ..const import NEGATIVE_TTL, POSITIVE_TTL
from .base import ArtProvider, ArtQuery
from .plex_matching import (
    episode_candidates,
    match_movie,
    pick_episode,
    plex_items,
    show_candidates,
)

_LOGGER = logging.getLogger(__name__)

_TIMEOUT = aiohttp.ClientTimeout(total=10)
_MAX_ENTRIES = 64
_MAX_SHOWS = 5
_NOT_VIDEO = {"music", "playlist", "channel", "podcast"}


def _key(query: ArtQuery) -> tuple[str | None, ...]:
    # The content id separates, say, two films that share a title.
    return (
        query.entity_id,
        query.title,
        query.series_title,
        query.season,
        query.episode,
        query.content_id,
    )


def _number(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


class PlexResolver:
    """Look items up on one Plex server, caching hits and misses."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        token: str,
        providers: Sequence[ArtProvider],
    ) -> None:
        """Initialize. ``providers`` may know the year of a playing item."""
        url = url.strip().rstrip("/")
        self._url = url if "://" in url else f"http://{url}"
        self._token = token
        self._session = session
        self._providers = providers
        self._cache: OrderedDict[tuple, tuple[float, str | None]] = OrderedDict()

    def peek(self, query: ArtQuery) -> tuple[str | None, bool]:
        """Return (ratingKey, pending) without doing I/O."""
        if query.content_type in _NOT_VIDEO or not (query.series_title or query.title):
            return None, False
        cached = self._cache.get(_key(query))
        if cached is None or cached[0] <= time.monotonic():
            return None, True
        return cached[1], False

    async def async_resolve(self, query: ArtQuery) -> None:
        """Search Plex and cache the outcome."""
        try:
            rating_key = await self._async_find(query)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            # Exception text can hold the server address, so log only its type.
            _LOGGER.debug("Plex lookup failed: %s", type(err).__name__)
            rating_key = None
        except Exception:
            _LOGGER.debug("Plex lookup failed", exc_info=True)
            rating_key = None
        ttl = POSITIVE_TTL if rating_key else NEGATIVE_TTL
        self._cache[_key(query)] = (time.monotonic() + ttl, rating_key)
        while len(self._cache) > _MAX_ENTRIES:
            self._cache.popitem(last=False)

    async def _async_year(self, query: ArtQuery) -> int | None:
        for provider in self._providers:
            if provider.supports(query) and (
                year := await provider.async_get_year(query)
            ):
                return year
        return None

    async def _async_find(self, query: ArtQuery) -> str | None:
        series = query.series_title
        year = await self._async_year(query)
        items = plex_items(
            await self._async_get(
                "/library/search",
                {
                    "query": series or query.title or "",
                    "searchTypes": "movies,tv",
                    "limit": "50",
                },
            )
        )
        if not series:
            return match_movie(items, query.title or "", year)

        season, episode = _number(query.season), _number(query.episode)
        numbers = (
            (season, episode) if season is not None and episode is not None else None
        )
        if numbers and (found := episode_candidates(items, series, *numbers)):
            return pick_episode(found, year)

        shows = show_candidates(items, series, year)
        if numbers and shows:
            if len(shows) > _MAX_SHOWS:
                return None
            episodes: list[dict[str, Any]] = []
            for show in shows:
                leaves = await self._async_get(
                    f"/library/metadata/{show['ratingKey']}/allLeaves", {}
                )
                episodes += episode_candidates(plex_items(leaves), None, *numbers)
            if episodes:
                # A year that disagrees means the wrong show: no fallback.
                return pick_episode(episodes, year)
        return str(shows[0]["ratingKey"]) if len(shows) == 1 else None

    async def _async_get(self, path: str, params: dict[str, str]) -> Any:
        async with self._session.get(
            f"{self._url}{path}",
            params=params,
            headers={"X-Plex-Token": self._token, "Accept": "application/json"},
            timeout=_TIMEOUT,
            # A redirect must not carry the token somewhere else.
            allow_redirects=False,
        ) as response:
            if response.status != 200:
                raise ValueError(f"HTTP {response.status}")
            return await response.json(content_type=None)
