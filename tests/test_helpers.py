"""Tests for the pure selection, parsing and cache helpers."""

import os

from custom_components.media_player_proxy.art_providers.cache import PosterCache
from custom_components.media_player_proxy.art_providers.parsing import (
    kodi_image_url,
    normalize_title,
    pick_kodi_art,
    pick_kodi_player,
    pick_tmdb_poster,
    tmdb_searches,
)
from custom_components.media_player_proxy.selection import (
    SourceSnapshot as S,
    fallback_state,
    select_active,
)


def test_playing_beats_higher_priority_paused():
    assert select_active([S("a", "paused"), S("b", "playing")]) == "b"


def test_priority_beats_recency():
    assert select_active([S("a", "playing", 1), S("b", "playing", 9)]) == "a"
    assert select_active([S("a", "paused", 1), S("b", "paused", 9)]) == "a"


def test_no_active_source():
    sources = [S("a", "idle"), S("b", "off")]
    assert select_active(sources) is None
    assert fallback_state(sources) == "idle"
    assert fallback_state([S("a", "off"), S("b", "unavailable")]) == "off"


def test_kodi_art_preference():
    art = {"thumb": "t", "fanart": "f", "poster": "p"}
    assert pick_kodi_art({"art": art}) == "p"
    assert pick_kodi_art({"art": {"thumb": "t", "fanart": "f"}}) == "f"
    assert pick_kodi_art({"art": {"thumb": "t", "tvshow.poster": "s"}}) == "s"
    assert pick_kodi_art({"art": {}}) is None
    assert pick_kodi_art(None) is None


def test_kodi_player():
    players = [{"playerid": 0, "type": "audio"}, {"playerid": 1, "type": "video"}]
    assert pick_kodi_player(players) == 1
    assert pick_kodi_player([]) is None


def test_kodi_image_url():
    assert kodi_image_url("192.168.1.50", 8080, "image://http%3a%2f%2fx/a.jpg/") == (
        "http://192.168.1.50:8080/image/image%3A%2F%2Fhttp%253a%252f%252fx%2Fa.jpg%2F"
    )


def test_tmdb_match():
    payload = {
        "results": [
            {"title": "Heat Wave", "poster_path": "/no.jpg", "popularity": 99},
            {"title": "Heat", "poster_path": "/old.jpg", "popularity": 1},
            {"title": "HEAT!", "poster_path": "/yes.jpg", "popularity": 5},
            {"title": "Heat", "poster_path": None, "popularity": 50},
        ]
    }
    assert pick_tmdb_poster(payload, "Heat").endswith("/original/yes.jpg")
    assert pick_tmdb_poster(payload, "Nothing") is None
    assert pick_tmdb_poster({}, "Heat") is None
    assert normalize_title("Amélie & Co.") == "amelie and co"


def test_tmdb_searches():
    assert tmdb_searches("tvshow", "Ep 1", "Show") == [("tv", "Show")]
    assert tmdb_searches("movie", "Film", None) == [("movie", "Film")]
    assert tmdb_searches("video", "X", None) == [("movie", "X"), ("tv", "X")]
    assert tmdb_searches("music", "Song", None) == []
    assert tmdb_searches("video", None, None) == []


def test_poster_cache_evicts_least_recently_used(tmp_path):
    cache = PosterCache(tmp_path, max_bytes=10)
    old, used = cache.put("a", b"aaaa"), cache.put("b", b"bbbb")
    os.utime(old, (1, 1))
    os.utime(used, (2, 2))
    assert cache.get("a") == old  # now the most recently used
    assert cache.put("c", b"cccc")
    assert cache.get("b") is None
    assert cache.get("a") and cache.get("c")
    assert cache.put("big", b"x" * 11) is None
