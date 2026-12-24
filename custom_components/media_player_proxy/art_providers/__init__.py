"""Artwork providers and the resolver that chains them."""

from collections import OrderedDict
from collections.abc import Sequence
import logging
import time

from ..const import NEGATIVE_TTL
from .base import ArtProvider, ArtQuery, ArtResult

__all__ = ["ArtProvider", "ArtQuery", "ArtResolver", "ArtResult"]

_LOGGER = logging.getLogger(__name__)
_MAX_ENTRIES = 64


class ArtResolver:
    """Ask providers in order, stopping at the first hit."""

    def __init__(self, providers: Sequence[ArtProvider]) -> None:
        """Initialize."""
        self._providers = providers
        self._cache: OrderedDict[tuple, tuple[float, ArtResult | None]] = OrderedDict()

    def peek(self, query: ArtQuery) -> tuple[ArtResult | None, bool]:
        """Answer without I/O.

        Returns (result, pending). ``pending`` means a lookup is still needed.
        """
        for provider in self._providers:
            if not provider.supports(query):
                continue
            if provider.local:
                if result := provider.peek(query):
                    return result, False
                continue
            cached = self._cache.get((provider.name, *provider.cache_key(query)))
            if cached is None or cached[0] <= time.monotonic():
                return None, True
            if cached[1]:
                return provider.present(query, cached[1]), False
        return None, False

    async def async_resolve(self, query: ArtQuery) -> None:
        """Run the lookups needed to answer ``peek`` for this query."""
        for provider in self._providers:
            if not provider.supports(query):
                continue
            if provider.local:
                if provider.peek(query):
                    return
                continue
            key = (provider.name, *provider.cache_key(query))
            cached = self._cache.get(key)
            if cached is None or cached[0] <= time.monotonic():
                try:
                    result = await provider.async_get_art(query)
                except Exception:
                    # A provider must never break the entity.
                    _LOGGER.exception("Artwork provider %s failed", provider.name)
                    result = None
                ttl = provider.ttl if result else NEGATIVE_TTL
                cached = (time.monotonic() + ttl, result)
                self._cache[key] = cached
                while len(self._cache) > _MAX_ENTRIES:
                    self._cache.popitem(last=False)
            if cached[1]:
                return
