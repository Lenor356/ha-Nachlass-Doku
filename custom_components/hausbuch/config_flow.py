"""Einrichtung mit einem Klick und Optionen."""

from __future__ import annotations

from typing import Any, override

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AI_ENABLED,
    CONF_AI_ENTITY,
    CONF_AI_LEVEL,
    CONF_DAY,
    CONF_LANGUAGE,
    CONF_TIME,
    DEFAULT_DAY,
    DEFAULT_TIME,
    DOMAIN,
    LANGUAGE_AUTO,
    LEVEL_OWNER,
    LEVEL_PUBLIC,
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_DAY, default=DEFAULT_DAY): vol.All(
            selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=28, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Coerce(int),
        ),
        vol.Required(CONF_TIME, default=DEFAULT_TIME): selector.TimeSelector(),
        vol.Required(CONF_LANGUAGE, default=LANGUAGE_AUTO): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[LANGUAGE_AUTO, "de", "en"], translation_key="language"
            )
        ),
        vol.Required(CONF_AI_ENABLED, default=False): selector.BooleanSelector(),
        vol.Optional(CONF_AI_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="ai_task")
        ),
        vol.Required(CONF_AI_LEVEL, default=LEVEL_PUBLIC): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[LEVEL_PUBLIC, LEVEL_OWNER], translation_key="ai_level"
            )
        ),
    }
)


class HausbuchConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einrichtung ohne Pflichtfelder."""

    VERSION = 1

    @override
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Nur bestätigen. Mehr als ein Eintrag ist im Manifest ausgeschlossen."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="Hausbuch", data={})

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Optionen."""
        return HausbuchOptionsFlow()


class HausbuchOptionsFlow(OptionsFlowWithReload):
    """Zeitplan und KI."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ein Formular für alles."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )
