"""The proxy media_player entity."""

from datetime import datetime
from typing import Any

from homeassistant.components.media_player import (
    DOMAIN as MEDIA_PLAYER_DOMAIN,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from . import ProxyConfigEntry
from .art_providers import ArtQuery, ArtResult
from .art_providers.native import absolute_url
from .const import ATTR_ACTIVE_SOURCE, ATTR_ART_SOURCE, CONF_SOURCES, DOMAIN
from .files import async_read_image
from .http import ART_PATH
from .selection import SourceSnapshot, fallback_state, select_active

_MAX_SERVED_IMAGES = 4

# Only features whose commands the proxy can forward are mirrored.
_FORWARDED = (
    MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.PLAY_MEDIA
)

# Proxy property suffix (after "_attr_") to source state attribute.
_MIRRORED = {
    name: name
    for name in (
        "media_title",
        "media_series_title",
        "media_season",
        "media_episode",
        "media_content_type",
        "media_content_id",
        "media_duration",
        "media_position",
        "app_name",
        "app_id",
        "source",
        "source_list",
        "volume_level",
        "is_volume_muted",
        "shuffle",
        "repeat",
    )
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ProxyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the proxy entity."""
    async_add_entities([MediaPlayerProxy(entry)])


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


class MediaPlayerProxy(MediaPlayerEntity):
    """Mirror the active source and supply the best artwork for it."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False

    def __init__(self, entry: ProxyConfigEntry) -> None:
        """Initialize."""
        self._entry = entry
        self._data = entry.runtime_data
        self._source_ids: list[str] = []
        self._active: str | None = None
        self._art: ArtResult | None = None
        self._art_key: tuple | None = None
        self._lookups: set[tuple] = set()
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Community",
            model="Media Player Proxy",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Start following the sources."""
        registry = er.async_get(self.hass)
        own = {
            item.entity_id
            for item in er.async_entries_for_config_entry(
                registry, self._entry.entry_id
            )
        }
        # Mirroring ourselves would recurse.
        self._source_ids = [
            source for source in self._entry.data[CONF_SOURCES] if source not in own
        ]
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, self._source_ids, self._handle_source_change
            )
        )
        self._update_from_sources()

    @callback
    def _handle_source_change(self, event: Event[EventStateChangedData]) -> None:
        self._update_from_sources()
        self.async_write_ha_state()

    @callback
    def _update_from_sources(self) -> None:
        states = {
            source: state
            for source in self._source_ids
            if (state := self.hass.states.get(source))
        }
        snapshots = [
            SourceSnapshot(
                source,
                state.state if (state := states.get(source)) else "unavailable",
                state.last_changed.timestamp() if state else 0,
            )
            for source in self._source_ids
        ]
        self._active = select_active(snapshots)
        active = states.get(self._active) if self._active else None
        attributes = active.attributes if active else {}

        self._attr_state = MediaPlayerState(
            active.state if active else fallback_state(snapshots)
        )
        for name, source_attr in _MIRRORED.items():
            setattr(self, f"_attr_{name}", attributes.get(source_attr))
        updated_at = attributes.get("media_position_updated_at")
        if not isinstance(updated_at, datetime):
            updated_at = dt_util.parse_datetime(updated_at) if updated_at else None
        self._attr_media_position_updated_at = updated_at
        self._attr_supported_features = (
            MediaPlayerEntityFeature(attributes.get("supported_features") or 0)
            & _FORWARDED
            if active
            else MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF
        )
        self._update_art(active)

    @callback
    def _update_art(self, active: State | None) -> None:
        if active is None:
            self._set_art(None)
            self._art_key = None
            return
        attributes = active.attributes
        query = ArtQuery(
            entity_id=active.entity_id,
            title=_text(attributes.get("media_title")),
            series_title=_text(attributes.get("media_series_title")),
            content_id=_text(attributes.get("media_content_id")),
            content_type=_text(attributes.get("media_content_type")),
            season=_text(attributes.get("media_season")),
            episode=_text(attributes.get("media_episode")),
            entity_picture=attributes.get("entity_picture"),
        )
        result, pending = self._data.resolver.peek(query)
        # While refreshing an expired lookup for the same item, keep its picture.
        if not (pending and query.cache_key == self._art_key):
            self._set_art(result)
        self._art_key = query.cache_key
        if pending and query.cache_key not in self._lookups:
            self._lookups.add(query.cache_key)
            self._entry.async_create_background_task(
                self.hass, self._async_lookup(query), f"{DOMAIN}_art"
            )

    async def _async_lookup(self, query: ArtQuery) -> None:
        try:
            await self._data.resolver.async_resolve(query)
        finally:
            self._lookups.discard(query.cache_key)
        # Re-evaluate from current states: playback may have moved on.
        self._update_from_sources()
        self.async_write_ha_state()

    @callback
    def _set_art(self, art: ArtResult | None) -> None:
        self._art = art
        url = art.url if art else None
        held = (art.content or art.path) if art else None
        if art and held and art.key and art.content_type:
            images = self._data.images
            images[art.key] = (held, art.content_type, art.url)
            images.move_to_end(art.key)
            while len(images) > _MAX_SERVED_IMAGES:
                images.popitem(last=False)
            url = absolute_url(self.hass, f"{ART_PATH}/{self._data.token}/{art.key}")
        self._attr_media_image_url = url

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        """Return locally held bytes directly instead of fetching our own view."""
        if (art := self._art) and (held := art.content or art.path):
            if (content := await async_read_image(self.hass, held)) is not None:
                return content, art.content_type
            if art.url:  # The cached file is gone.
                return await self._async_fetch_image_from_cache(art.url)
        return await super().async_get_media_image()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return debugging attributes."""
        return {
            ATTR_ACTIVE_SOURCE: self._active,
            ATTR_ART_SOURCE: self._art.art_source if self._art else "none",
        }

    async def _async_forward(
        self, service: str, target: str | list[str] | None = None, **data: Any
    ) -> None:
        if not (target := target or self._active):
            return
        await self.hass.services.async_call(
            MEDIA_PLAYER_DOMAIN,
            service,
            {ATTR_ENTITY_ID: target, **data},
            blocking=True,
            context=self._context,
        )

    async def async_turn_on(self) -> None:
        """Turn on the active or first source."""
        await self._async_forward(
            "turn_on", self._active or next(iter(self._source_ids), None)
        )

    async def async_turn_off(self) -> None:
        """Turn off the active source, or all sources."""
        await self._async_forward("turn_off", self._active or self._source_ids)

    async def async_media_play(self) -> None:
        """Play."""
        await self._async_forward("media_play")

    async def async_media_pause(self) -> None:
        """Pause."""
        await self._async_forward("media_pause")

    async def async_media_play_pause(self) -> None:
        """Toggle play and pause."""
        await self._async_forward("media_play_pause")

    async def async_media_stop(self) -> None:
        """Stop."""
        await self._async_forward("media_stop")

    async def async_media_next_track(self) -> None:
        """Skip forward."""
        await self._async_forward("media_next_track")

    async def async_media_previous_track(self) -> None:
        """Skip back."""
        await self._async_forward("media_previous_track")

    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume."""
        await self._async_forward("volume_set", volume_level=volume)

    async def async_volume_up(self) -> None:
        """Raise the volume."""
        await self._async_forward("volume_up")

    async def async_volume_down(self) -> None:
        """Lower the volume."""
        await self._async_forward("volume_down")

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute."""
        await self._async_forward("volume_mute", is_volume_muted=mute)

    async def async_select_source(self, source: str) -> None:
        """Select an input or app."""
        await self._async_forward("select_source", source=source)

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Play a piece of media."""
        await self._async_forward(
            "play_media",
            media_content_type=media_type,
            media_content_id=media_id,
            **kwargs,
        )
