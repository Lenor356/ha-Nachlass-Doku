"""Nur für Tests: eine Integration, die das Hausbuch nicht kennen kann."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Ein Schalter und eine Aktion."""

    async def spring(call: ServiceCall) -> None:
        """Tut nichts."""

    hass.services.async_register("hb_neuland", "springen", spring)
    await hass.config_entries.async_forward_entry_setups(entry, ["switch"])
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Wieder abmelden."""
    return await hass.config_entries.async_unload_platforms(entry, ["switch"])
