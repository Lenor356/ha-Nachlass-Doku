"""Einrichtung mit Zugangsdaten und einem Feld, das niemand kennt."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

FIELDS = {"host": str, "geheimwort": str, "etage": int}


class NeulandFlow(ConfigFlow, domain="hb_neuland"):
    """Ein Schritt."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Alles in einem Formular."""
        if user_input is None:
            schema = vol.Schema({vol.Required(k): v for k, v in FIELDS.items()})
            return self.async_show_form(step_id="user", data_schema=schema)
        return self.async_create_entry(
            title="Neuland im Keller",
            data={**user_input, "sitzung": user_input["geheimwort"]},
            options={"takt": 45},
        )
