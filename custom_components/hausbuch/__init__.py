"""Hausbuch: macht aus einer Home-Assistant-Installation ein verständliches Handbuch.

Die Integration liest nur. Geschrieben wird ausschließlich unter ``.storage/hausbuch.*``.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from . import panel, websocket
from .const import DOMAIN, uptime
from .runner import Runner
from .store import HausbuchStore

type HausbuchConfigEntry = ConfigEntry[Runner]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Einmal je HA-Start: Befehle und Dateien lassen sich nicht wieder abmelden."""
    websocket.async_register(hass)
    await panel.async_register_files(hass)
    return True


# So viele Sekunden nach dem Start gelten die Werte der Anlage als vollständig.
_SETTLE = 900


async def async_setup_entry(hass: HomeAssistant, entry: HausbuchConfigEntry) -> bool:
    """Buch laden, Seitenleiste und Zeitplan einrichten."""
    store = HausbuchStore(hass)
    runner = Runner(hass, entry, store)
    runner.data = await store.async_load()
    entry.runtime_data = runner
    await panel.async_register_panel(hass, entry, runner.language)

    day, hour, minute = runner.schedule()

    @callback
    def scheduled(now: datetime) -> None:
        if dt_util.as_local(now).day == day:
            runner.start()

    entry.async_on_unload(
        async_track_time_change(hass, scheduled, hour=hour, minute=minute, second=0)
    )

    async def flush(_event: Event) -> None:
        runner.cancel()
        await runner.async_flush()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_FINAL_WRITE, flush))

    @callback
    def started(_hass: HomeAssistant) -> None:
        # Erster Lauf, oder der Monatslauf fiel aus, weil HA zu der Zeit nicht lief.
        first = runner.data is None
        if first:
            runner.start()
        wait = _SETTLE - uptime(hass.states.async_all(), dt_util.utcnow())

        @callback
        def later(_now: datetime | None = None) -> None:
            if runner.running:  # Ein Lauf mit KI kann Stunden dauern, danach nachsehen.
                entry.async_on_unload(async_call_later(hass, 60, later))
                return
            runner.reread_at = None
            if runner.is_overdue(dt_util.now()):
                runner.start()
            elif runner.reread_reason():
                # Nach einem Update neu lesen, sonst stünden alte Fehler bis zum Monatslauf da.
                # Ebenso, wenn zu früh nach dem Start gelesen wurde.
                runner.start(ai=False)

        # Direkt nach dem Start fehlen viele Werte noch, das gäbe lauter falsche Befunde.
        if wait > 0:
            runner.reread_at = dt_util.now() + timedelta(seconds=wait)
            entry.async_on_unload(async_call_later(hass, wait, later))
        elif not first:
            later()

    entry.async_on_unload(async_at_started(hass, started))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HausbuchConfigEntry) -> bool:
    """Lauf beenden.

    Beim Neuladen bleibt die Seite angemeldet. Sonst steht jemand, der sie gerade offen hat,
    vor einer leeren Seite, und Home Assistant meldet einen Fehler in der Oberfläche.
    """
    await entry.runtime_data.async_stop()
    if entry.disabled_by:
        panel.async_remove_panel(hass)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: HausbuchConfigEntry) -> None:
    """Seite abmelden, Buch und Verlauf löschen. Eigene Texte bleiben liegen."""
    panel.async_remove_panel(hass)
    await HausbuchStore(hass).async_remove()
