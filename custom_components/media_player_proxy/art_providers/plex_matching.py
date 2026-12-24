"""Pure, conservative matching of Plex results (no Home Assistant imports).

The rule throughout: when in doubt, return nothing. No badges beat wrong ones.
"""

from collections.abc import Iterable
from typing import Any

from .parsing import normalize_title


def looks_like_rating_key(content_id: str | None) -> bool:
    """Return whether a content id is already a Plex ratingKey."""
    if not content_id:
        return False
    return content_id.startswith("plex://") or (
        content_id.isascii() and content_id.isdigit()
    )


def plex_items(payload: Any) -> list[dict[str, Any]]:
    """Return the metadata entries of a Plex response, without duplicates."""
    container = payload.get("MediaContainer") if isinstance(payload, dict) else None
    if not isinstance(container, dict):
        return []
    raw: list[Any] = []

    def collect(value: Any) -> None:
        raw.extend(value if isinstance(value, list) else [value])

    collect(container.get("Metadata"))
    # Library search and hub search nest their entries one level down.
    for group_name in ("SearchResult", "Hub"):
        groups = container.get(group_name)
        for group in groups if isinstance(groups, list) else []:
            if isinstance(group, dict):
                collect(group.get("Metadata"))

    items: dict[str, dict[str, Any]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        key = str(item.get("ratingKey") or "")
        if key.isascii() and key.isdigit():
            items[key] = item
    return list(items.values())


def _same(left: Any, right: str) -> bool:
    wanted = normalize_title(right)
    return bool(wanted) and normalize_title(str(left or "")) == wanted


def _number(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _year_conflicts(item: dict[str, Any], year: int | None) -> bool:
    found = _number(item.get("year"))
    return year is not None and found is not None and found != year


def _only(items: Iterable[dict[str, Any]], year: int | None) -> str | None:
    """Return the ratingKey if exactly one candidate survives the year check."""
    candidates = list(items)
    if year is not None and len(candidates) > 1:
        candidates = [i for i in candidates if _number(i.get("year")) == year]
    if len(candidates) != 1 or _year_conflicts(candidates[0], year):
        return None
    return str(candidates[0]["ratingKey"])


def match_movie(
    items: list[dict[str, Any]], title: str, year: int | None
) -> str | None:
    """Return the ratingKey of the one movie with this title."""
    return _only(
        (i for i in items if i.get("type") == "movie" and _same(i.get("title"), title)),
        year,
    )


def episode_candidates(
    items: list[dict[str, Any]], series: str | None, season: int, episode: int
) -> list[dict[str, Any]]:
    """Return episodes with these numbers. ``series`` None skips the show check."""
    return [
        i
        for i in items
        if i.get("type") == "episode"
        and (series is None or _same(i.get("grandparentTitle"), series))
        and _number(i.get("parentIndex")) == season
        and _number(i.get("index")) == episode
    ]


def pick_episode(candidates: list[dict[str, Any]], year: int | None) -> str | None:
    """Return the ratingKey of the single matching episode."""
    return _only(candidates, year)


def show_candidates(
    items: list[dict[str, Any]], series: str, year: int | None
) -> list[dict[str, Any]]:
    """Return shows with this title.

    ``year`` is the year of the playing episode, so a show that started later
    cannot be the right one.
    """
    return [
        i
        for i in items
        if i.get("type") == "show"
        and _same(i.get("title"), series)
        and not (year is not None and (_number(i.get("year")) or 0) > year)
    ]
