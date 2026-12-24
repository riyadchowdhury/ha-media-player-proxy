"""Tests for Plex ratingKey resolution with a mocked Plex server."""

import re

from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.media_player_proxy.art_providers.base import (
    ArtProvider,
    ArtQuery,
)
from custom_components.media_player_proxy.art_providers.plex_matching import (
    looks_like_rating_key,
    match_movie,
    plex_items,
)
from custom_components.media_player_proxy.art_providers.plex_resolver import (
    PlexResolver,
)
from custom_components.media_player_proxy.const import DOMAIN

from .test_integration import KODI, PROXY, RPC, TV, make_entry, set_state, setup

PLEX = "http://plex.test:32400"
SEARCH = re.compile(r".*/library/search.*")


def movie(key, title, year=None):
    return {"ratingKey": key, "type": "movie", "title": title, "year": year}


def show(key, title, year=None):
    return {"ratingKey": key, "type": "show", "title": title, "year": year}


def episode(key, series, season, number, year=None):
    return {
        "ratingKey": key,
        "type": "episode",
        "grandparentTitle": series,
        "parentIndex": season,
        "index": number,
        "year": year,
    }


def found(*items):
    return {"MediaContainer": {"Metadata": list(items)}}


class Year(ArtProvider):
    name = "year"

    def __init__(self, year):
        self.year = year

    async def async_get_year(self, query):
        return self.year

    async def async_get_art(self, query):
        return None


def query(title="Dune", series=None, season=None, number=None):
    return ArtQuery(TV, title, series, "app-id", "video", season, number, None)


@pytest.fixture
def lookup(hass, aioclient_mock):
    async def run(what, payload, year=None, leaves=None):
        aioclient_mock.clear_requests()
        aioclient_mock.get(SEARCH, json=payload)
        for key, items in (leaves or {}).items():
            aioclient_mock.get(f"{PLEX}/library/metadata/{key}/allLeaves", json=items)
        resolver = PlexResolver(
            async_get_clientsession(hass), PLEX, "tok-en", [Year(year)]
        )
        assert resolver.peek(what) == (None, True)
        await resolver.async_resolve(what)
        key, pending = resolver.peek(what)
        assert not pending
        return key

    return run


async def test_movies(lookup, aioclient_mock):
    assert (
        await lookup(query(), found(movie("1", "DUNE!"), movie("2", "Dune 2"))) == "1"
    )
    both = found(movie("1", "Dune", 1984), movie("2", "Dune", 2021))
    assert await lookup(query(), both, year=2021) == "2"
    assert await lookup(query(), both) is None
    assert await lookup(query(), both, year=1999) is None
    # A single candidate from the wrong year is a remake, not a match.
    assert await lookup(query(), found(movie("1", "Dune", 1984)), year=2021) is None
    url, headers = aioclient_mock.mock_calls[0][1], aioclient_mock.mock_calls[0][3]
    assert headers["X-Plex-Token"] == "tok-en"
    assert "tok-en" not in str(url)


async def test_episodes(lookup):
    what = query("Pilot", "The Show", "1", "2")
    hits = found(show("10", "The Show"), episode("11", "The Show", 1, 2))
    assert await lookup(what, hits) == "11"

    only_show = found(show("10", "The Show", 2010))
    leaves = {"10": found(episode("12", "x", 1, 2, 2011), episode("13", "x", 1, 3))}
    assert await lookup(what, only_show, leaves=leaves) == "12"
    # Episode missing from the library: fall back to the show.
    assert await lookup(what, only_show, leaves={"10": found()}) == "10"
    # Episode from another year means another show of the same name.
    assert await lookup(what, only_show, year=2024, leaves=leaves) is None
    # No numbers at all: the show.
    assert await lookup(query("Pilot", "The Show"), only_show) == "10"
    two = found(show("10", "The Show"), show("20", "The Show"))
    assert await lookup(what, two, leaves={"10": found(), "20": found()}) is None


@pytest.mark.parametrize(
    "payload", [{}, [], "junk", {"MediaContainer": {"Metadata": [None, 5, {}]}}]
)
async def test_garbage(lookup, payload):
    assert await lookup(query(), payload) is None


def test_response_shapes_and_keys():
    item = movie("5", "Dune")
    for container in (
        {"Metadata": [item]},
        {"SearchResult": [{"Metadata": item}]},
        {"Hub": [{"Metadata": [item]}]},
    ):
        assert (
            match_movie(plex_items({"MediaContainer": container}), "Dune", None) == "5"
        )
    assert looks_like_rating_key("123")
    assert looks_like_rating_key("plex://movie/abc")
    assert not looks_like_rating_key("/media/film.mkv")
    assert not looks_like_rating_key(None)


def plex_entry():
    base = make_entry(tmdb="")
    return MockConfigEntry(
        domain=DOMAIN,
        title=base.title,
        data={**base.data, "plex_url": PLEX, "plex_token": "tok-en"},
    )


async def test_proxy_presents_rating_key(hass, aioclient_mock, caplog):
    aioclient_mock.get(SEARCH, json=found(movie("77", "Film")))
    await setup(hass, plex_entry())
    attrs = {"media_title": "Film", "entity_picture": "/pic.jpg"}
    before = await set_state(hass, TV, "playing", media_content_id="app-1", **attrs)
    for position in (1, 2):
        state = await set_state(
            hass,
            TV,
            "playing",
            media_content_id="app-1",
            media_position=position,
            **attrs,
        )
    assert state.attributes["media_content_id"] == "77"
    assert state.attributes["plex_rating_key"] == "77"
    assert len(aioclient_mock.mock_calls) == 1
    assert before.attributes["entity_picture"] == state.attributes["entity_picture"]

    # A source that already has a ratingKey is left alone.
    state = await set_state(hass, TV, "playing", media_content_id="555", **attrs)
    assert state.attributes["media_content_id"] == "555"
    assert state.attributes["plex_rating_key"] is None
    plain = state.attributes["entity_picture"]
    state = await set_state(hass, TV, "playing", media_content_id="app-1", **attrs)
    assert state.attributes["entity_picture"] != plain  # tells Showtime to reload
    assert len(aioclient_mock.mock_calls) == 1
    assert "tok-en" not in caplog.text


async def test_plex_down_keeps_source_id(hass, aioclient_mock, caplog):
    aioclient_mock.get(SEARCH, status=401)
    await setup(hass, plex_entry())
    state = await set_state(
        hass, TV, "playing", media_title="Film", media_content_id="app-1"
    )
    assert state.state == "playing"
    assert state.attributes["media_content_id"] == "app-1"
    assert state.attributes["plex_rating_key"] is None
    assert "tok-en" not in caplog.text


async def test_kodi_year_disambiguates(hass, aioclient_mock):
    from pytest_homeassistant_custom_component.test_util.aiohttp import (
        AiohttpClientMockResponse,
    )

    async def rpc(method, url, data):
        result = (
            [{"playerid": 1, "type": "video"}]
            if data["method"] == "Player.GetActivePlayers"
            else {"item": {"title": "Dune", "year": 2021, "art": {}}}
        )
        return AiohttpClientMockResponse(method, url, json={"result": result})

    aioclient_mock.post(RPC, side_effect=rpc)
    aioclient_mock.get(
        SEARCH, json=found(movie("1", "Dune", 1984), movie("2", "Dune", 2021))
    )
    await setup(hass, plex_entry())
    # Kodi ids are never Plex ratingKeys, even when numeric.
    state = await set_state(
        hass, KODI, "playing", media_title="Dune", media_content_id="42"
    )
    assert state.attributes["media_content_id"] == "2"
    assert hass.states.get(PROXY).attributes["active_source"] == KODI
