"""End to end tests inside a test Home Assistant with mocked Kodi and TMDB."""

from pathlib import Path
import re

from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.media_player_proxy.const import DOMAIN

TV = "media_player.tv"
KODI = "media_player.box"
PROXY = "media_player.media_player_proxy"
RPC = "http://kodi.test:8080/jsonrpc"


def make_entry(tmdb: str = "k3y") -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Media Player Proxy",
        data={
            "name": "Media Player Proxy",
            "sources": [TV, KODI],
            "tmdb_api_key": tmdb,
            "players": {
                TV: {"type": "auto"},
                KODI: {
                    "type": "kodi",
                    "host": "kodi.test",
                    "port": 8080,
                    "username": "kodi",
                    "password": "test-password",
                },
            },
        },
    )


POSTER = "https://image.tmdb.org/t/p/original/p.jpg"


@pytest.fixture(autouse=True)
def config_dir(hass, tmp_path):
    """Keep the poster cache out of the shared test config directory."""
    hass.config.config_dir = str(tmp_path)


def mock_search(aioclient_mock):
    aioclient_mock.get(
        re.compile(r".*search/movie.*"),
        json={"results": [{"title": "Film", "poster_path": "/p.jpg"}]},
    )


async def setup(hass, entry=None):
    hass.config.internal_url = "http://ha.test:8123"
    assert await async_setup_component(hass, "http", {})
    entry = entry or make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def set_state(hass, entity_id, state, **attributes):
    hass.states.async_set(entity_id, state, attributes)
    await hass.async_block_till_done(wait_background_tasks=True)
    return hass.states.get(PROXY)


def mock_kodi(aioclient_mock, art):
    async def rpc(method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        result = (
            [{"playerid": 1, "type": "video"}]
            if data["method"] == "Player.GetActivePlayers"
            else {"item": {"art": art}}
        )
        return AiohttpClientMockResponse(method, url, json={"result": result})

    aioclient_mock.post(RPC, side_effect=rpc)


async def test_idle_off_and_mirroring(hass, aioclient_mock):
    await setup(hass, make_entry(tmdb=""))
    assert hass.states.get(PROXY).state == "off"
    state = await set_state(hass, TV, "idle")
    assert state.state == "idle"
    assert state.attributes["active_source"] is None
    state = await set_state(
        hass,
        TV,
        "playing",
        media_title="Film",
        volume_level=0.4,
        supported_features=16385 | 2,  # pause, play, seek
        entity_picture="/api/media_player_proxy/media_player.tv?token=x",
    )
    assert state.state == "playing"
    assert state.attributes["media_title"] == "Film"
    assert state.attributes["volume_level"] == 0.4
    assert state.attributes["supported_features"] == 16385  # seek is not forwarded
    assert state.attributes["art_source"] == "native"
    assert state.attributes["active_source"] == TV
    assert not aioclient_mock.mock_calls


async def test_tmdb_fallback_and_cache(hass, aioclient_mock, hass_client_no_auth):
    mock_search(aioclient_mock)
    aioclient_mock.get(POSTER, content=b"tmdb-bytes")
    entry = await setup(hass)
    for position in (1, 2, 3):
        state = await set_state(
            hass, TV, "playing", media_title="Film", media_position=position
        )
    assert state.attributes["art_source"] == "tmdb"
    assert state.attributes["entity_picture"].startswith("/api/media_player_proxy/")
    assert len(aioclient_mock.mock_calls) == 2  # one search, one download

    client = await hass_client_no_auth()
    response = await client.get(state.attributes["entity_picture"])
    assert await response.read() == b"tmdb-bytes"
    cached = list(Path(hass.config.path(".cache", DOMAIN, entry.entry_id)).iterdir())
    assert [file.read_bytes() for file in cached] == [b"tmdb-bytes"]

    # A reload searches again but takes the poster from disk.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(aioclient_mock.mock_calls) == 3

    assert await hass.config_entries.async_remove(entry.entry_id)
    assert not cached[0].exists()


@pytest.mark.parametrize("size", [0, 200])
async def test_tmdb_uses_cdn_url_without_a_cached_file(hass, aioclient_mock, size):
    mock_search(aioclient_mock)
    aioclient_mock.get(POSTER, status=500)
    entry = make_entry()
    entry = MockConfigEntry(
        domain=DOMAIN, title=entry.title, data={**entry.data, "poster_cache_mb": size}
    )
    await setup(hass, entry)
    state = await set_state(hass, TV, "playing", media_title="Film")
    assert state.attributes["art_source"] == "tmdb"
    proxy = hass.data["entity_components"]["media_player"].get_entity(PROXY)
    assert proxy.media_image_url == POSTER


async def test_kodi_art_served(hass, aioclient_mock, hass_client_no_auth):
    mock_kodi(aioclient_mock, {"poster": "image://p/", "thumb": "image://t/"})
    aioclient_mock.get(
        "http://kodi.test:8080/image/image%3A%2F%2Fp%2F",
        content=b"poster-bytes",
        headers={"Content-Type": "image/png"},
    )
    entry = await setup(hass)
    state = await set_state(
        hass, KODI, "playing", media_title="Film", entity_picture="/frame.jpg"
    )
    assert state.attributes["art_source"] == "kodi"
    assert all(
        call[3]["Authorization"].startswith("Basic ")
        for call in aioclient_mock.mock_calls
    )

    token = entry.runtime_data.token
    key = next(iter(entry.runtime_data.images))
    client = await hass_client_no_auth()
    response = await client.get(f"/api/media_player_proxy_art/{token}/{key}")
    assert response.status == 200
    assert await response.read() == b"poster-bytes"
    assert (await client.get(f"/api/media_player_proxy_art/bad/{key}")).status == 404
    # The entity picture Home Assistant hands out returns the same bytes.
    response = await client.get(state.attributes["entity_picture"])
    assert await response.read() == b"poster-bytes"


async def test_kodi_401_falls_back_to_native(hass, aioclient_mock, caplog):
    aioclient_mock.post(RPC, status=401)
    await setup(hass)
    state = await set_state(
        hass, KODI, "playing", media_title="Film", entity_picture="/frame.jpg"
    )
    assert state.state == "playing"
    assert state.attributes["art_source"] == "native"
    assert "HTTP 401" in caplog.text
    assert "test-password" not in caplog.text


async def test_broken_providers_mean_no_picture(hass, aioclient_mock, caplog):
    aioclient_mock.post(RPC, exc=TimeoutError())
    aioclient_mock.get(re.compile(r".*themoviedb.*"), status=500)
    await setup(hass)
    state = await set_state(hass, KODI, "playing", media_title="Film")
    assert state.state == "playing"
    assert state.attributes["art_source"] == "none"
    assert "entity_picture" not in state.attributes
    assert "k3y" not in caplog.text


async def test_commands(hass, aioclient_mock):
    entry = await setup(hass, make_entry(tmdb=""))
    proxy = hass.data["entity_components"]["media_player"].get_entity(PROXY)
    calls = {
        name: async_mock_service(hass, "media_player", name)
        for name in ("turn_on", "turn_off", "media_pause", "volume_mute")
    }
    await proxy.async_turn_on()
    await proxy.async_turn_off()
    assert calls["turn_on"][-1].data["entity_id"] == TV
    assert calls["turn_off"][-1].data["entity_id"] == [TV, KODI]
    await set_state(hass, KODI, "paused")
    await proxy.async_media_pause()
    await proxy.async_mute_volume(True)
    assert calls["media_pause"][-1].data["entity_id"] == KODI
    assert calls["volume_mute"][-1].data["is_volume_muted"] is True
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_config_and_options_flow(hass):
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(
        result["flow_id"],
        {"name": "Proxy", "sources": [TV, KODI], "poster_cache_mb": 50},
    )
    assert result["step_id"] == "player"
    result = await flow.async_configure(result["flow_id"], {"type": "auto"})
    result = await flow.async_configure(result["flow_id"], {"type": "kodi"})
    assert result["step_id"] == "kodi"
    result = await flow.async_configure(
        result["flow_id"],
        {"host": "kodi.test", "port": 8080, "username": "kodi", "password": "pw"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.data["players"][KODI]["port"] == 8080

    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(
        result["flow_id"],
        {
            "name": "Renamed",
            "sources": [KODI],
            "tmdb_api_key": "abc",
            "plex_url": "http://plex.test:32400",
            "plex_token": "tok",
        },
    )
    result = await options.async_configure(result["flow_id"], {"type": "auto"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.title == "Renamed"
    assert entry.data["sources"] == [KODI]
    assert entry.data["tmdb_api_key"] == "abc"
    assert entry.data["plex_url"] == "http://plex.test:32400"
    assert entry.data["plex_token"] == "tok"
    assert not entry.options
