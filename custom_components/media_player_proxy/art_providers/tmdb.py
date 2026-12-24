"""Look up posters on The Movie Database."""

from collections.abc import Awaitable, Callable
import logging
from typing import Any

import aiohttp

from ..const import TMDB_TTL
from .base import ArtProvider, ArtQuery, ArtResult
from .cache import PosterCache
from .parsing import pick_tmdb_poster, tmdb_searches

_LOGGER = logging.getLogger(__name__)

_API = "https://api.themoviedb.org/3/search"
_TIMEOUT = aiohttp.ClientTimeout(total=10)
_DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=30)
_MAX_IMAGE_BYTES = 30 * 1024 * 1024


class TmdbArtProvider(ArtProvider):
    """Fill gaps with TMDB posters."""

    name = "tmdb"
    ttl = TMDB_TTL

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        cache: PosterCache | None,
        run_in_executor: Callable[..., Awaitable[Any]],
    ) -> None:
        """Initialize."""
        self._session = session
        self._api_key = api_key
        self._cache = cache
        self._run = run_in_executor

    def supports(self, query: ArtQuery) -> bool:
        """Respect Apple TV app rules."""
        return query.rule is None or query.rule.lookups

    async def async_get_art(self, query: ArtQuery) -> ArtResult | None:
        """Return the poster URL for an exact title match."""
        searches = tmdb_searches(query.content_type, query.title, query.series_title)
        for kind, text in searches:
            params = {"query": text}
            headers = {}
            # Accept both a v3 API key and a v4 read access token.
            if self._api_key.startswith("eyJ"):
                headers["Authorization"] = f"Bearer {self._api_key}"
            else:
                params["api_key"] = self._api_key
            # Exception text can contain the request URL, so log only its type.
            try:
                async with self._session.get(
                    f"{_API}/{kind}",
                    params=params,
                    headers=headers,
                    timeout=_TIMEOUT,
                ) as response:
                    if response.status != 200:
                        _LOGGER.warning("TMDB search failed: HTTP %s", response.status)
                        return None
                    payload = await response.json()
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                _LOGGER.warning("TMDB search failed: %s", type(err).__name__)
                return None
            if url := pick_tmdb_poster(payload, text):
                return await self._async_result(url)
        return None

    async def _async_result(self, url: str) -> ArtResult:
        """Serve the poster from disk, or fall back to the CDN URL."""
        if self._cache is None:
            return ArtResult(self.name, url=url)
        path = await self._run(self._cache.get, url)
        if path is None and (content := await self._async_download(url)):
            path = await self._run(self._cache.put, url, content)
        if path is None:
            return ArtResult(self.name, url=url)
        return ArtResult(
            self.name,
            url=url,
            path=str(path),
            key=path.stem[:24],
            content_type="image/png" if path.suffix == ".png" else "image/jpeg",
        )

    async def _async_download(self, url: str) -> bytes | None:
        content = bytearray()
        try:
            async with self._session.get(url, timeout=_DOWNLOAD_TIMEOUT) as response:
                if response.status != 200:
                    _LOGGER.debug("Poster download failed: HTTP %s", response.status)
                    return None
                async for chunk in response.content.iter_chunked(65536):
                    content.extend(chunk)
                    if len(content) > _MAX_IMAGE_BYTES:
                        return None
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Poster download failed: %s", type(err).__name__)
            return None
        return bytes(content)
