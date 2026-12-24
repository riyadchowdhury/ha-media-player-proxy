"""Config and options flows."""

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryBaseFlow,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er, selector
import voluptuous as vol

from .const import (
    CONF_CACHE_SIZE,
    CONF_PLAYERS,
    CONF_PLEX_TOKEN,
    CONF_PLEX_URL,
    CONF_SOURCES,
    CONF_TMDB_API_KEY,
    CONF_TYPE,
    DEFAULT_CACHE_SIZE,
    DEFAULT_KODI_PORT,
    DEFAULT_KODI_USERNAME,
    DEFAULT_NAME,
    DOMAIN,
    TYPE_AUTO,
    TYPE_KODI,
)

_PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)


class _ProxySteps(ConfigEntryBaseFlow):
    """Steps shared by the config and options flows.

    Main form, then the type of each source, then each Kodi connection.
    """

    _main_step: str
    _previous: Mapping[str, Any] = {}

    def _async_finish(self, data: dict[str, Any]) -> ConfigFlowResult:
        raise NotImplementedError

    async def _async_main(self, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input.get(CONF_SOURCES):
                self._data: dict[str, Any] = {
                    CONF_NAME: user_input[CONF_NAME].strip() or DEFAULT_NAME,
                    CONF_SOURCES: list(dict.fromkeys(user_input[CONF_SOURCES])),
                    CONF_TMDB_API_KEY: user_input.get(CONF_TMDB_API_KEY, "").strip(),
                    CONF_CACHE_SIZE: user_input[CONF_CACHE_SIZE],
                    CONF_PLEX_URL: user_input.get(CONF_PLEX_URL, "").strip(),
                    CONF_PLEX_TOKEN: user_input.get(CONF_PLEX_TOKEN, "").strip(),
                    CONF_PLAYERS: {},
                }
                self._queue = list(self._data[CONF_SOURCES])
                return await self.async_step_player()
            errors[CONF_SOURCES] = "no_sources"

        registry = er.async_get(self.hass)
        proxies = [
            item.entity_id
            for item in registry.entities.values()
            if item.platform == DOMAIN
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
                vol.Required(CONF_SOURCES): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="media_player",
                        multiple=True,
                        reorder=True,
                        exclude_entities=proxies,
                    )
                ),
                vol.Optional(CONF_TMDB_API_KEY): _PASSWORD,
                vol.Required(CONF_CACHE_SIZE, default=DEFAULT_CACHE_SIZE): vol.All(
                    selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=10000,
                            unit_of_measurement="MB",
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Coerce(int),
                ),
                vol.Optional(CONF_PLEX_URL): str,
                vol.Optional(CONF_PLEX_TOKEN): _PASSWORD,
            }
        )
        return self.async_show_form(
            step_id=self._main_step,
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self._previous
            ),
            errors=errors,
        )

    async def async_step_player(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the type of the next source."""
        if not self._queue:
            return self._async_finish(self._data)
        source = self._queue[0]
        if user_input is not None:
            if user_input[CONF_TYPE] == TYPE_KODI:
                return await self.async_step_kodi()
            self._data[CONF_PLAYERS][source] = {CONF_TYPE: TYPE_AUTO}
            self._queue.pop(0)
            return await self.async_step_player()

        if previous := self._previous.get(CONF_PLAYERS, {}).get(source):
            default = previous[CONF_TYPE]
        else:
            item = er.async_get(self.hass).async_get(source)
            default = TYPE_KODI if item and item.platform == "kodi" else TYPE_AUTO
        return self.async_show_form(
            step_id="player",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TYPE, default=default): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[TYPE_AUTO, TYPE_KODI],
                            translation_key="player_type",
                        )
                    )
                }
            ),
            description_placeholders={"source": source},
        )

    async def async_step_kodi(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Kodi connection of the current source."""
        source = self._queue[0]
        if user_input is not None:
            self._data[CONF_PLAYERS][source] = {
                CONF_TYPE: TYPE_KODI,
                CONF_HOST: user_input[CONF_HOST].strip(),
                CONF_PORT: int(user_input[CONF_PORT]),
                CONF_USERNAME: user_input.get(CONF_USERNAME, ""),
                CONF_PASSWORD: user_input.get(CONF_PASSWORD, ""),
            }
            self._queue.pop(0)
            return await self.async_step_player()

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_KODI_PORT): vol.All(
                    selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=1, max=65535, mode=selector.NumberSelectorMode.BOX
                        )
                    ),
                    vol.Coerce(int),
                ),
                vol.Optional(CONF_USERNAME): str,
                vol.Optional(CONF_PASSWORD): _PASSWORD,
            }
        )
        suggested = self._previous.get(CONF_PLAYERS, {}).get(source, {})
        return self.async_show_form(
            step_id="kodi",
            data_schema=self.add_suggested_values_to_schema(
                schema, {CONF_USERNAME: DEFAULT_KODI_USERNAME, **suggested}
            ),
            description_placeholders={"source": source},
        )


class ProxyConfigFlow(_ProxySteps, ConfigFlow, domain=DOMAIN):
    """Create a proxy."""

    VERSION = 1
    _main_step = "user"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the first step."""
        return await self._async_main(user_input)

    def _async_finish(self, data: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(title=data[CONF_NAME], data=data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return ProxyOptionsFlow()


class ProxyOptionsFlow(_ProxySteps, OptionsFlow):
    """Edit a proxy. Values stay in entry data, where the secrets live."""

    _main_step = "init"

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the first step."""
        self._previous = self.config_entry.data
        return await self._async_main(user_input)

    def _async_finish(self, data: dict[str, Any]) -> ConfigFlowResult:
        self.hass.config_entries.async_update_entry(
            self.config_entry, data=data, title=data[CONF_NAME]
        )
        return self.async_create_entry(data={})
