"""Fetch artwork straight from Kodi's web server."""

import base64
from collections import OrderedDict
import hashlib
import logging
from typing import Any

import aiohttp

from .base import ArtProvider, ArtQuery, ArtResult
from .parsing import (
    kodi_base_url,
    kodi_image_url,
    pick_kodi_art,
    pick_kodi_player,
    pick_kodi_year,
)

_LOGGER = logging.getLogger(__name__)

_TIMEOUT = aiohttp.ClientTimeout(total=10)
_MAX_IMAGE_BYTES = 15 * 1024 * 1024
_MAX_CACHED_IMAGES = 16


class KodiError(Exception):
    """Kodi could not be queried."""


class KodiArtProvider(ArtProvider):
    """Ask one Kodi instance for the art of the playing item."""

    name = "kodi"

    def __init__(
        self,
        session: aiohttp.ClientSession,
        entity_id: str,
        host: str,
        port: int,
        username: str,
        password: str,
    ) -> None:
        """Initialize."""
        self._session = session
        self._entity_id = entity_id
        self._host = host
        self._port = port
        self._headers: dict[str, str] = {}
        if username or password:
            token = base64.b64encode(f"{username}:{password}".encode()).decode()
            self._headers["Authorization"] = f"Basic {token}"
        self._images: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._failing = False

    def supports(self, query: ArtQuery) -> bool:
        """Only answer for the source this connection belongs to."""
        return query.entity_id == self._entity_id

    async def async_get_art(self, query: ArtQuery) -> ArtResult | None:
        """Return the poster bytes of the playing item."""
        try:
            art = await self._async_current_art()
            if art is None:
                self._failing = False
                return None
            url = kodi_image_url(self._host, self._port, art)
            content, content_type = await self._async_image(url)
        except (KodiError, aiohttp.ClientError, TimeoutError, ValueError) as err:
            reason = str(err) if isinstance(err, KodiError) else type(err).__name__
            log = _LOGGER.debug if self._failing else _LOGGER.warning
            log("Kodi artwork unavailable for %s: %s", self._entity_id, reason)
            self._failing = True
            return None
        self._failing = False
        return ArtResult(
            self.name,
            content=content,
            content_type=content_type,
            key=hashlib.sha256(url.encode()).hexdigest()[:24],
        )

    async def async_get_year(self, query: ArtQuery) -> int | None:
        """Return the year of the playing item."""
        try:
            item = await self._async_current_item(
                ["title", "year", "premiered", "firstaired"], ["title", "year"]
            )
        except (KodiError, aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.debug("Kodi year unavailable: %s", type(err).__name__)
            return None
        return pick_kodi_year(item, query.title)

    async def _async_current_art(self) -> str | None:
        return pick_kodi_art(
            await self._async_current_item(
                ["art", "title", "mediatype"], ["art", "title"]
            )
        )

    async def _async_current_item(
        self, properties: list[str], fallback: list[str]
    ) -> Any:
        players = await self._async_rpc("Player.GetActivePlayers", {})
        if (player_id := pick_kodi_player(players)) is None:
            return None
        params: dict[str, Any] = {"playerid": player_id, "properties": properties}
        try:
            result = await self._async_rpc("Player.GetItem", params)
        except KodiError as err:
            if "Invalid params" not in str(err):
                raise
            # Some Kodi versions do not accept every property.
            params["properties"] = fallback
            result = await self._async_rpc("Player.GetItem", params)
        return result.get("item") if isinstance(result, dict) else None

    async def _async_rpc(self, method: str, params: dict[str, Any]) -> Any:
        async with self._session.post(
            f"{kodi_base_url(self._host, self._port)}/jsonrpc",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            headers=self._headers,
            timeout=_TIMEOUT,
        ) as response:
            self._check(response.status)
            payload = await response.json(content_type=None)
        if not isinstance(payload, dict) or "error" in payload:
            error = payload.get("error") if isinstance(payload, dict) else None
            message = error.get("message") if isinstance(error, dict) else None
            raise KodiError(f"{method} failed: {message or 'bad response'}")
        return payload.get("result")

    async def _async_image(self, url: str) -> tuple[bytes, str]:
        if cached := self._images.get(url):
            self._images.move_to_end(url)
            return cached
        async with self._session.get(
            url, headers=self._headers, timeout=_TIMEOUT
        ) as response:
            self._check(response.status)
            content_type = response.content_type or "image/jpeg"
            content = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                content.extend(chunk)
                if len(content) > _MAX_IMAGE_BYTES:
                    raise KodiError("image too large")
        if not content:
            raise KodiError("empty image")
        if not content_type.startswith("image/"):
            content_type = "image/jpeg"
        image = (bytes(content), content_type)
        self._images[url] = image
        while len(self._images) > _MAX_CACHED_IMAGES:
            self._images.popitem(last=False)
        return image

    @staticmethod
    def _check(status: int) -> None:
        if status == 401:
            raise KodiError("HTTP 401, check the Kodi username and password")
        if status != 200:
            raise KodiError(f"HTTP {status}")
