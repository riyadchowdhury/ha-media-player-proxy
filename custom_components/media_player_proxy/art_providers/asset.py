"""Bundled cards for apps that have no usable artwork."""

from pathlib import Path

from .base import ArtProvider, ArtQuery, ArtResult

_ASSETS = Path(__file__).parent.parent / "assets"


class AssetArtProvider(ArtProvider):
    """Serve the image named by the app rule."""

    name = "asset"
    local = True

    def supports(self, query: ArtQuery) -> bool:
        """Apply to rules that name a bundled image."""
        return bool(query.rule and query.rule.asset)

    def peek(self, query: ArtQuery) -> ArtResult | None:
        """Return the bundled image."""
        if not (query.rule and query.rule.asset):
            return None
        path = _ASSETS / query.rule.asset
        return ArtResult(
            self.name,
            path=str(path),
            key=f"asset-{path.stem}",
            content_type="image/jpeg",
        )

    async def async_get_art(self, query: ArtQuery) -> ArtResult | None:
        """Return the bundled image."""
        return self.peek(query)
