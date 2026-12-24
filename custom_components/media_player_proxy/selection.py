"""Pure active-source selection logic (no Home Assistant imports)."""

from collections.abc import Sequence
from dataclasses import dataclass

# Buffering is a transient part of playback, so it ranks with playing.
_STATE_RANK = {"playing": 0, "buffering": 0, "paused": 1}
_INACTIVE = {"off", "unavailable"}


@dataclass(frozen=True)
class SourceSnapshot:
    """State of one configured source."""

    entity_id: str
    state: str
    last_changed: float = 0.0


def select_active(sources: Sequence[SourceSnapshot]) -> str | None:
    """Return the entity_id to mirror, or None.

    ``sources`` is in configured (priority) order. Playing beats paused, then
    priority, then the most recent state change.
    """
    candidates = [
        (_STATE_RANK[src.state], index, -src.last_changed, src.entity_id)
        for index, src in enumerate(sources)
        if src.state in _STATE_RANK
    ]
    return min(candidates)[3] if candidates else None


def fallback_state(sources: Sequence[SourceSnapshot]) -> str:
    """Return the proxy state when no source is active."""
    if all(src.state in _INACTIVE for src in sources):
        return "off"
    return "idle"
