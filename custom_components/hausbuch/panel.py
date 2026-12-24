"""Seite in der Seitenleiste."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.util.hass_dict import HassKey

from .const import PANEL_COMPONENT, PANEL_ICON, PANEL_URL, STATIC_URL, VERSION

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
_FOLDER = Path(__file__).parent / "frontend"
_MODULE = "hausbuch-panel.js"
_FILES: HassKey[str] = HassKey("hausbuch_files")
_REGISTERED: HassKey[tuple[str, str, str]] = HassKey("hausbuch_panel")


async def async_register_files(hass: HomeAssistant) -> None:
    """Ordner ``frontend`` ausliefern.

    Die Prüfsumme steht im Pfad, nicht nur hinter dem Fragezeichen: So gilt sie auch für die
    Dateien, die das Modul selbst nachlädt, und nach einem Update passt alles zusammen.
    """
    tag = await hass.async_add_executor_job(_checksum)
    if tag is None:
        _LOGGER.error("Der Ordner frontend fehlt, bitte Hausbuch neu installieren")
        return
    hass.data[_FILES] = url = f"{STATIC_URL}/{tag}"
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(url, str(_FOLDER), False),
            StaticPathConfig(STATIC_URL, str(_FOLDER), False),
        ]
    )


def _checksum() -> str | None:
    """Prüfsumme über Namen und Inhalt aller Dateien der Oberfläche."""
    if not _FOLDER.is_dir():
        return None
    digest = hashlib.sha256()
    for path in sorted(p for p in _FOLDER.rglob("*") if p.is_file()):
        content = path.read_bytes()
        digest.update(f"{path.relative_to(_FOLDER).as_posix()}\0{len(content)}\0".encode())
        digest.update(content)
    return digest.hexdigest()[:12]


async def async_register_panel(hass: HomeAssistant, entry: ConfigEntry, language: str) -> None:
    """Eintrag in der Seitenleiste, nur für Administratoren."""
    url = hass.data.get(_FILES, STATIC_URL)
    wanted = (url, language, entry.entry_id)
    if hass.data.get(_REGISTERED) == wanted and frontend.async_panel_exists(hass, PANEL_URL):
        return  # nach dem Neuladen ist alles noch da
    async_remove_panel(hass)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL,
        webcomponent_name=PANEL_COMPONENT,
        sidebar_title="Hausbuch" if language == "de" else "House book",
        sidebar_icon=PANEL_ICON,
        module_url=f"{url}/{_MODULE}",
        require_admin=True,
        config={"static_url": url, "version": VERSION, "entry_id": entry.entry_id},
    )
    hass.data[_REGISTERED] = wanted


def async_remove_panel(hass: HomeAssistant) -> None:
    """Eintrag entfernen, falls vorhanden."""
    hass.data.pop(_REGISTERED, None)
    frontend.async_remove_panel(hass, PANEL_URL, warn_if_unknown=False)
