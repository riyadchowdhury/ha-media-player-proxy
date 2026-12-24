"""Interface shared by all artwork providers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..app_rules import AppRule
from ..const import POSITIVE_TTL


@dataclass(frozen=True)
class ArtQuery:
    """What the active source is playing."""

    entity_id: str
    title: str | None
    series_title: str | None
    content_id: str | None
    content_type: str | None
    season: str | None
    episode: str | None
    entity_picture: str | None
    app_id: str | None = None
    # Set for Apple TV sources only.
    rule: AppRule | None = None

    @property
    def cache_key(self) -> tuple[str | None, ...]:
        """Key identifying the playing item on a source."""
        return (
            self.entity_id,
            self.title,
            self.content_id,
            self.series_title,
            self.season,
            self.episode,
            self.app_id,
        )


@dataclass(frozen=True)
class ArtResult:
    """Artwork to show.

    ``content`` (bytes) or ``path`` (a local file) are served by Home Assistant.
    With only ``url``, Home Assistant fetches it. With ``path``, ``url`` is the
    fallback should the file disappear.
    """

    art_source: str
    url: str | None = None
    content: bytes | None = None
    content_type: str | None = None
    key: str | None = None
    path: str | None = None


class ArtProvider(ABC):
    """An artwork source.

    Local providers do no I/O: they are evaluated on every state update and
    never cached. All others are looked up in the background and cached.
    """

    name: str
    local: bool = False
    ttl: int = POSITIVE_TTL

    def supports(self, query: ArtQuery) -> bool:
        """Return whether this provider applies to the query."""
        return True

    def cache_key(self, query: ArtQuery) -> tuple:
        """Key under which this provider's answer is cached."""
        return query.cache_key

    def present(self, query: ArtQuery, result: ArtResult) -> ArtResult:
        """Turn a cached answer into the one to show now."""
        return result

    async def async_get_year(self, query: ArtQuery) -> int | None:
        """Return the release year of the playing item, if this provider knows."""
        return None

    def peek(self, query: ArtQuery) -> ArtResult | None:
        """Return the answer of a local provider."""
        return None

    @abstractmethod
    async def async_get_art(self, query: ArtQuery) -> ArtResult | None:
        """Return artwork, or None when this provider has none."""
