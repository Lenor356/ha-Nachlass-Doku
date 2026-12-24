"""Ein Schalter."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback


class Pumpe(SwitchEntity):
    """Schaltet nichts."""

    _attr_name = "Neuland Pumpe"
    _attr_unique_id = "neuland_pumpe"
    _attr_is_on = False
    _attr_device_info = DeviceInfo(
        identifiers={("hb_neuland", "1")}, name="Neuland Zentrale", manufacturer="Muster"
    )


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Anlegen."""
    async_add_entities([Pumpe()])
