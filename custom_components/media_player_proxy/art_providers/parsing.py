"""Pure helpers for Kodi and TMDB responses (no Home Assistant imports)."""

from typing import Any
import unicodedata
from urllib.parse import quote

TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/original"

# Episodes have no "poster" of their own in Kodi; the season and show posters
# come first so that a video frame grab ("thumb") is the last resort.
KODI_ART_PREFERENCE = (
    "poster",
    "season.poster",
    "tvshow.poster",
    "fanart",
    "tvshow.fanart",
    "thumb",
)


def pick_kodi_art(item: Any) -> str | None:
    """Return the preferred art reference from a Player.GetItem item."""
    art = item.get("art") if isinstance(item, dict) else None
    if not isinstance(art, dict):
        return None
    for key in KODI_ART_PREFERENCE:
        if isinstance(value := art.get(key), str) and value:
            return value
    return None


def pick_kodi_player(players: Any) -> int | None:
    """Return the playerid to query, preferring the video player."""
    if not isinstance(players, list):
        return None
    valid = [
        p for p in players if isinstance(p, dict) and isinstance(p.get("playerid"), int)
    ]
    if not valid:
        return None
    video = [p for p in valid if p.get("type") == "video"]
    return (video or valid)[0]["playerid"]


def pick_kodi_year(item: Any, title: str | None) -> int | None:
    """Return the year of a Player.GetItem item, if it is the expected item."""
    if not isinstance(item, dict):
        return None
    found = str(item.get("title") or item.get("label") or "")
    # Kodi may already have moved on to the next item.
    if title and normalize_title(found) != normalize_title(title):
        return None
    for key in ("firstaired", "premiered"):
        text = str(item.get(key) or "")[:4]
        if text.isdigit() and int(text) > 1800:
            return int(text)
    year = item.get("year")
    return year if isinstance(year, int) and year > 1800 else None


def kodi_base_url(host: str, port: int) -> str:
    """Return the base URL of the Kodi web server."""
    host = host.strip().removeprefix("http://").rstrip("/")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}"


def kodi_image_url(host: str, port: int, art: str) -> str:
    """Return the web server URL for a Kodi ``image://`` art reference."""
    return f"{kodi_base_url(host, port)}/image/{quote(art, safe='')}"


def normalize_title(title: str) -> str:
    """Normalize a title for exact comparison, ignoring case and punctuation."""
    text = unicodedata.normalize("NFKD", title).casefold().replace("&", " and ")
    kept = "".join(
        c if c.isalnum() else " " for c in text if not unicodedata.combining(c)
    )
    return " ".join(kept.split())


def pick_tmdb_poster(payload: Any, title: str) -> str | None:
    """Return the poster URL of the most popular exact-title match."""
    results = payload.get("results") if isinstance(payload, dict) else None
    wanted = normalize_title(title)
    if not wanted or not isinstance(results, list):
        return None
    matches = [
        r
        for r in results
        if isinstance(r, dict)
        and r.get("poster_path")
        and wanted
        in {
            normalize_title(str(r.get(key) or ""))
            for key in ("title", "name", "original_title", "original_name")
        }
    ]
    if not matches:
        return None
    best = max(matches, key=lambda r: r.get("popularity") or 0)
    return f"{TMDB_IMAGE_BASE}{best['poster_path']}"


def tmdb_searches(
    content_type: str | None, title: str | None, series_title: str | None
) -> list[tuple[str, str]]:
    """Return the (kind, query) TMDB searches to try, in order."""
    if content_type in {"music", "playlist", "channel", "podcast"}:
        return []
    if series_title:
        return [("tv", series_title)]
    if not title:
        return []
    if content_type in {"tvshow", "episode"}:
        return [("tv", title)]
    if content_type == "movie":
        return [("movie", title)]
    # Apps such as Netflix often report only a title with a generic type.
    return [("movie", title), ("tv", title)]
