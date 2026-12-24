"""Tests for the Apple TV app rules, using the measured app behaviour."""

import re

from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.media_player_proxy.app_rules import (
    is_menu_preview,
    match_rule,
    resolve_title,
)
from custom_components.media_player_proxy.art_providers.image_size import (
    image_size,
    passes_gate,
)

from .test_integration import (
    POSTER,
    PROXY,
    TV,
    make_entry,
    mock_search,
    set_state,
    setup,
)


def png(width: int, height: int) -> bytes:
    header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
    return header + width.to_bytes(4) + height.to_bytes(4) + b"rest"


def jpeg(width: int, height: int) -> bytes:
    app0 = b"\xff\xe0\x00\x04ab"
    frame = b"\xff\xc2\x00\x11\x08" + height.to_bytes(2) + width.to_bytes(2)
    return b"\xff\xd8" + app0 + frame + b"\x03" + bytes(9)


@pytest.mark.parametrize(
    ("app_id", "rule"),
    [
        ("com.netflix.Netflix", "netflix"),
        ("com.wbd.stream", "hbo_max"),
        ("com.cbsvideo.app", "paramount_plus"),
        ("com.disney.disneyplus", "disney_plus"),
        ("com.google.ios.youtube", "youtube"),
        ("com.plexapp.plex", "plex"),
        ("com.amazon.aiv.AIVApp", "prime_video"),
        ("com.apple.TVWatchList", "apple_tv_app"),
        ("com.cnn.iphone", "generic"),
        (None, "generic"),
    ],
)
def test_rule_matching(app_id, rule):
    assert match_rule(app_id).name == rule


def test_titles():
    assert resolve_title("T", "A", "App") == ("T", "native")
    assert resolve_title("", "Batman", "HBO Max") == ("Batman", "artist")
    assert resolve_title(None, None, "CNN") == ("CNN", "app_name")
    assert resolve_title(None, None, None) == (None, None)
    netflix = match_rule("com.netflix.Netflix")
    assert resolve_title("x", None, None, netflix) == ("Netflix", "app_name")


@pytest.mark.parametrize(
    ("size", "passes"),
    [
        ((200, 200), False),
        ((600, 338), False),
        ((600, 450), False),
        ((450, 600), False),
        ((1365, 2048), True),
        ((1000, 1500), True),
    ],
)
def test_art_gate(size, passes):
    for make in (png, jpeg):
        assert image_size(make(*size)) == size
        assert passes_gate(image_size(make(*size))) is passes


@pytest.mark.parametrize("data", [b"", b"GIF89a", b"\xff\xd8\x00", b"\xff\xd8\xff\xc0"])
def test_unmeasurable(data):
    assert image_size(data) is None
    assert not passes_gate(None)


def test_menu_preview():
    assert is_menu_preview(46, None, None)
    assert not is_menu_preview(46, "Short video", None)
    assert not is_menu_preview(None, None, None)
    assert not is_menu_preview(7000, None, "Artist")


def test_bundled_assets(request):
    assets = request.path.parent.parent / "custom_components/media_player_proxy/assets"
    for name in ("netflix", "youtube", "apple_tv"):
        assert image_size((assets / f"{name}.jpg").read_bytes()) == (1000, 1500)


@pytest.fixture
def apple_tv(hass):
    er.async_get(hass).async_get_or_create(
        "media_player", "apple_tv", "atv", suggested_object_id="tv"
    )


def mock_picture(aioclient_mock, width, height):
    aioclient_mock.get(
        re.compile(r"http://ha.test:8123/pic.*"), content=png(width, height)
    )


async def play(hass, app_id, app_name, **attributes):
    return await set_state(
        hass, TV, "playing", app_id=app_id, app_name=app_name, **attributes
    )


def urls(aioclient_mock):
    return [str(call[1]) for call in aioclient_mock.mock_calls]


@pytest.mark.parametrize(
    ("app_id", "name", "title", "source", "rule"),
    [
        ("com.netflix.Netflix", "Netflix", "Netflix", "app_name", "netflix"),
        ("com.google.ios.youtube", "YouTube", "Film", "native", "youtube"),
        ("com.cnn.iphone", "CNN", "CNN", "app_name", "generic"),
    ],
)
async def test_asset_apps_never_search(
    hass,
    aioclient_mock,
    apple_tv,
    hass_client_no_auth,
    app_id,
    name,
    title,
    source,
    rule,
):
    await setup(hass)
    attributes = {"media_title": "Film"} if rule == "youtube" else {}
    state = await play(hass, app_id, name, media_artist=None, **attributes)
    assert state.attributes["media_title"] == title
    assert state.attributes["title_source"] == source
    assert state.attributes["app_rule"] == rule
    assert state.attributes["art_source"] == "asset"
    client = await hass_client_no_auth()
    response = await client.get(state.attributes["entity_picture"])
    assert (await response.read()).startswith(b"\xff\xd8")
    assert not urls(aioclient_mock)


async def test_hbo_artist_title_gets_tmdb_poster(hass, aioclient_mock, apple_tv):
    mock_search(aioclient_mock)
    mock_picture(aioclient_mock, 200, 200)
    aioclient_mock.get(POSTER, content=b"tmdb")
    await setup(hass)
    for position in (1, 2):
        state = await play(
            hass,
            "com.wbd.stream",
            "HBO Max",
            media_title="",
            media_artist="Film",
            media_content_type="music",
            media_position=position,
            entity_picture="/pic?token=a&cache=1",
        )
    assert state.attributes["media_title"] == "Film"
    assert state.attributes["media_artist"] == "Film"
    assert state.attributes["title_source"] == "artist"
    assert state.attributes["art_source"] == "tmdb"
    assert sum("ha.test" in url for url in urls(aioclient_mock)) == 1


async def test_good_art_passes(hass, aioclient_mock, apple_tv):
    mock_picture(aioclient_mock, 1365, 2048)
    await setup(hass)
    state = await play(
        hass,
        "com.plexapp.plex",
        "Plex",
        media_title="Film",
        entity_picture="/pic?token=a&cache=1",
    )
    assert state.attributes["art_source"] == "native"
    assert not any("themoviedb" in url for url in urls(aioclient_mock))


async def test_failed_art_is_served_when_tmdb_has_nothing(
    hass, aioclient_mock, apple_tv
):
    aioclient_mock.get(re.compile(r".*themoviedb.*"), json={"results": []})
    mock_picture(aioclient_mock, 600, 450)
    await setup(hass)
    state = await play(
        hass,
        "com.disney.disneyplus",
        "Disney+",
        media_title="Film",
        entity_picture="/pic?token=a&cache=1",
    )
    assert state.attributes["art_source"] == "native"
    assert any("themoviedb" in url for url in urls(aioclient_mock))


async def test_placeholder_is_never_searched(hass, aioclient_mock, apple_tv):
    entry = make_entry()
    await setup(hass, entry)
    state = await play(hass, "com.wbd.stream", "HBO Max")
    assert state.attributes["media_title"] == "HBO Max"
    assert state.attributes["art_source"] == "none"
    assert not urls(aioclient_mock)


async def test_menu_preview_goes_idle(hass, aioclient_mock, apple_tv):
    await setup(hass)
    state = await set_state(hass, TV, "paused", media_duration=46, media_position=0)
    assert state.state == "idle"
    assert state.attributes["active_source"] is None
    assert state.attributes["app_rule"] == "none"
    state = await set_state(hass, TV, "paused", media_duration=46, media_title="Clip")
    assert hass.states.get(PROXY).state == "paused"


async def test_rules_ignore_other_players(hass, aioclient_mock):
    await setup(hass, make_entry(tmdb=""))
    state = await set_state(hass, TV, "paused", media_duration=46)
    assert state.state == "paused"
    assert state.attributes["app_rule"] == "none"
