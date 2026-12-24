# Media Player Proxy

A Home Assistant custom integration that creates one virtual `media_player`
entity. It mirrors whichever of your real players is active and always supplies
the best artwork it can find. Point a "now playing" poster display at the proxy
and it needs no other changes.

It was made to work with poster display add-ons such as
[Showtime for Home Assistant (now-showing-ha)](https://github.com/rusty4444/now-showing-ha),
a full-screen cinema marquee. That add-on is a separate project by its own
author. The proxy is a standard `media_player` entity, so other displays can use
it too.

## Why

A poster display reads a single `media_player` entity and shows its artwork. Two
gaps make that unreliable:

1. **Apple TV.** The Apple TV integration reports title and playback state for
   apps such as Netflix, but some of those apps provide no artwork, so the
   entity has no picture even though something is clearly playing.
2. **Kodi.** The Kodi integration only exposes Kodi's `thumbnail` for the playing
   item, never the `art` map. When Kodi's thumbnail extraction has run, that
   thumbnail is a frame grab from the video file instead of the poster, even
   though Kodi's library has the correct poster.

## Requirements

Home Assistant 2025.8.0 or newer. No Python packages are installed.

## Installation

### HACS (custom repository)

1. In Home Assistant open **HACS**.
2. Open the menu in the top right and choose **Custom repositories**.
3. Add `https://github.com/riyadchowdhury/ha-media-player-proxy` with type
   **Integration**.
4. Search for **Media Player Proxy**, choose **Download**, then restart Home
   Assistant.

### Manual

1. Copy `custom_components/media_player_proxy` into the `custom_components`
   folder of your Home Assistant configuration directory.
2. Restart Home Assistant.

## Configuration

Go to **Settings > Devices & services > Add integration** and pick **Media
Player Proxy**. There is no YAML configuration.

1. **Name** of the proxy. The entity id follows from it.
2. **Source media players**, in priority order (drag to reorder).
3. **TMDB API key** (optional). A v3 API key or a v4 read access token from
   [themoviedb.org](https://www.themoviedb.org/settings/api).
4. **TMDB poster cache size** in MB (default 200, `0` disables the cache).
5. **Plex server URL** and **X-Plex-Token** (optional, both needed). See
   [Plex metadata](#plex-metadata).
6. For each source, its **type**: `Auto` or `Kodi`.
7. For each Kodi source: **host**, **port** (default 8080), **username** (default
   `kodi`) and **password**. In Kodi, "Allow remote control via HTTP" must be on
   (**Settings > Services > Control**).

Use **Configure** on the integration later to change any of these. Create the
integration again if you want a second proxy.

## Worked example

The names and address below are placeholders. Use your own entities and the
address of your own Kodi.

Sources, in order:

| Source | Type | Kodi settings |
| --- | --- | --- |
| `media_player.living_room_apple_tv` (Apple TV) | Auto | |
| `media_player.living_room_kodi` (CoreELEC or other Kodi box) | Kodi | host `192.168.1.50`, port `8080`, your username and password |

The result, `media_player.media_player_proxy`, shows:

* the Apple TV when it plays, with TMDB posters filling in for Netflix,
* the Kodi player when it plays, with real posters fetched from Kodi itself,
* `idle` otherwise.

A poster kiosk such as Showtime (now-showing-ha add-on, v3.0.1) is then pointed
at this single entity with its `player` pin, with no other changes.

## How it behaves

### Source selection

* A playing source beats a paused one. `buffering` counts as playing.
* Among sources in the same state, the one listed first wins.
* With nothing playing or paused the proxy is `idle`, or `off` when every source
  is off or unavailable.

State changes are followed as they happen. Nothing is polled.

### Controls

Commands go to the active source. With no active source, `turn_on` goes to the
first source and `turn_off` to all of them.

The proxy advertises the active source's features, limited to the commands it can
forward: power, play, pause, stop, next, previous, volume, mute, source selection
and play media. Seek, shuffle set, repeat set and media browsing are not offered.

### Artwork resolution order

For players other than Apple TV (see
[Apple TV app compatibility](#apple-tv-app-compatibility)) the first hit wins:

1. **Kodi** (Kodi sources only). The playing item's art is read over JSON-RPC, in
   this order: `poster`, `season.poster`, `tvshow.poster`, `fanart`,
   `tvshow.fanart`, `thumb`. The season and show entries let TV episodes show a
   poster instead of a frame grab.
2. **Native.** The source entity's own picture, if it has one.
3. **TMDB** (only with an API key). An exact title match, ignoring case and
   punctuation. TV episodes use the show poster. Music is never looked up.

The state is published at once and the artwork follows when a lookup finishes.
TMDB matches are remembered for 90 days, Kodi results for 6 hours, and
misses and failures for 5 minutes. These lookups are held in memory, so a restart
repeats them. Downloaded posters stay on disk (see below). A failed
lookup is retried at the next state change of the source after that.

The `active_source`, `art_source` (`native`, `kodi`, `tmdb`, `asset` or `none`),
`title_source` and `app_rule` attributes show what the proxy is doing.

### Plex metadata

Showtime's Plex features (ratings badges, genre chips, the codec and HDR box,
and fanart backdrops on pause) need a Plex ratingKey in the player's
`media_content_id`. Only Home Assistant's Plex integration provides one. When you
enter a Plex server URL and token, the proxy finds the playing item in your Plex
library and presents its ratingKey as its own `media_content_id`. Showtime needs
Plex configured on its side, and no other changes. Backdrops start working too.

Set the URL to your server's address, for example `http://192.168.1.60:32400`.
To find your token, see
[Plex's instructions](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/).

Leave either field empty and `media_content_id` always passes through unchanged.
The state is published with the source's own id first, and updated when the
lookup finishes. The `plex_rating_key` attribute shows the result.

**Matching is conservative.** No badges are better than wrong badges.

* Titles must match exactly, ignoring case and punctuation.
* For Kodi sources the year is read from Kodi and must agree with Plex.
* Movies are searched by title. Two candidates that the year cannot separate
  (for example the same film in two libraries) give no match.
* TV is searched by series title. The proxy uses the matching episode, found by
  season and episode number, and falls back to the show.
* Plex players are passed through untouched, as are numeric and `plex://` ids
  from any player other than Kodi and Apple TV.

Results are cached for 6 hours, misses and failures for 5 minutes.

**Note:** the codec, resolution and HDR details describe the copy in your Plex
library. They can differ from the copy another player actually played if the
libraries differ.

### Poster cache

TMDB posters are downloaded once, at original size, to
`.cache/media_player_proxy/` in your Home Assistant configuration directory and
served from there. They do not expire by age. When the cache is over its size limit the least recently used
posters are deleted. If a download fails, or the cache size is `0`, the public
TMDB image URL is used instead. Removing the integration deletes its cache.

### The artwork HTTP view

Kodi's web server is usually password protected, so Home Assistant could not
fetch a Kodi image URL itself. The integration downloads the image with your
credentials and serves it, like cached TMDB posters, at
`/api/media_player_proxy_art/<token>/<image id>`.

This view does **not** require authentication. It is protected by a random token
in the path, created for each proxy every time it loads, and it only serves the
few most recent posters. Anyone who can reach Home Assistant and has the full URL
can see that image. The URL appears in the entity's attributes in Home Assistant.

## Apple TV app compatibility

Apps report very different things through Home Assistant's Apple TV
integration. These were measured on a real Apple TV:

| App | `app_id` | Title | Native art | Plex lookup |
| --- | --- | --- | --- | --- |
| Netflix | `com.netflix.Netflix` | None. No title, artist, duration, position or content id | None | Not applicable |
| HBO Max | `com.wbd.stream` | `media_title` is empty, the title is in `media_artist` | 200x200 square app tile | Works once a title exists |
| Paramount+ | `com.cbsvideo.app` | Proper title | 600x338 landscape frame | Matched |
| Disney+ | `com.disney.disneyplus` | Proper title | 600x450 landscape frame | No match when not in the library (correct) |
| YouTube | `com.google.ios.youtube` | Video title, channel in `media_artist` | None | Never run |
| Plex | `com.plexapp.plex` | Proper title | 1365x2048 poster | Matched |
| Prime Video | `com.amazon.aiv.AIVApp` | Proper title | 450x600 poster, low resolution | Matched |
| Apple TV app | Various | Proper title | About 1000x1500 poster | Matched |

### What the proxy does

**Titles** (all sources): `media_title` if there is one, otherwise
`media_artist`, otherwise the app name. The app name is a placeholder for display
and is never searched for. `title_source` shows which was used (`native`,
`artist` or `app_name`).

**Art gate** (Apple TV only): the app's own picture is used only if it is a
portrait JPEG or PNG at least 500 px wide.

| Rule (`app_rule`) | Apps | Artwork | TMDB and Plex |
| --- | --- | --- | --- |
| `netflix` | Netflix | Bundled Netflix card, title "Netflix" | No |
| `youtube` | YouTube | Bundled YouTube card, real video title | No |
| `hbo_max`, `paramount_plus`, `disney_plus`, `prime_video`, `plex`, `apple_tv_app` | As named | Own art if it passes the gate, else TMDB, else own art anyway | Yes |
| `generic` | Everything else | Own art if it passes the gate, else bundled Apple TV card | No |

The Apple TV app's identifiers (`com.apple.TVWatchList`, `com.apple.TVMovies`,
`com.apple.TVShows`) were not part of the measurements. If yours reports a
different `app_id`, it gets the generic rule.

**Netflix limitation:** Netflix exposes no playback metadata to any third-party
client. The Netflix card is the intended display.

**Menu previews:** backing out of a movie can leave the Apple TV `paused` on a
short promo for the app's home page. An item shorter than 240 seconds with no
title and no artist is ignored, so the proxy goes `idle` unless something else is
playing.

Rules apply to sources provided by the Apple TV integration. Other players,
including Kodi, are not affected. Adding an app is one entry in `app_rules.py`.

The bundled cards are plain text cards, not official artwork. Netflix, YouTube
and Apple TV are trademarks of their owners, and this project is not affiliated
with them.

## Troubleshooting

| Symptom | Cause |
| --- | --- |
| Log says Kodi `HTTP 401` | Kodi username or password is missing or wrong. |
| Log says Kodi `ClientConnectorError` or `TimeoutError` | Kodi is off, or host or port is wrong. |
| A frame grab instead of a poster on Kodi | The Kodi lookup failed (check the log), or the library item has no poster. |
| No TMDB art | No API key is configured, or TMDB has no exact title match. |
| No Showtime badges, `plex_rating_key` is null | URL or token missing or wrong, Plex unreachable, or no confident match. Turn on debug logging. |

For more detail:

```yaml
logger:
  logs:
    custom_components.media_player_proxy: debug
```

Your Kodi password, TMDB key and Plex token are stored in the config entry and are never
logged.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

## Attribution

This product uses the TMDB API but is not endorsed or certified by TMDB.

## License

MIT
