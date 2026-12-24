"""Read artwork that the integration serves itself."""

from pathlib import Path

from homeassistant.core import HomeAssistant


async def async_read_image(hass: HomeAssistant, source: bytes | str) -> bytes | None:
    """Return the bytes of a held image or cached file, or None if it is gone."""
    if isinstance(source, bytes):
        return source
    try:
        return await hass.async_add_executor_job(Path(source).read_bytes)
    except OSError:
        return None
