"""Diagnosedaten ohne Inhalte der Anlage."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from .const import CONF_AI_ENABLED, CONF_DAY, CONF_TIME

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from . import HausbuchConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HausbuchConfigEntry
) -> dict[str, Any]:
    """Nur Zähler und Zustände, keine Namen, Entitäten oder Texte."""
    runner = entry.runtime_data
    status = runner.status()
    result: dict[str, Any] = {
        "options": {key: entry.options.get(key) for key in (CONF_DAY, CONF_TIME, CONF_AI_ENABLED)},
        "running": status["running"],
        "last_run": status["last_run"],
        "last_error": status["last_error"],
        "ai_available": status["ai"]["available"],
    }
    if (data := runner.data) is None:
        return result
    book = data.book
    meta = book["meta"]
    return result | {
        "ha_version": meta["ha_version"],
        "complete": meta["complete"],
        "duration_ms": meta["duration_ms"],
        "counts": meta["counts"],
        "book_bytes": len(data.payload),
        "objects": len(data.objects),
        "chapters": dict(Counter(c["suggested_by"] for c in book["chapters"])),
        "findings": dict(Counter(f["rule"] for f in book["findings"])),
        "coverage": [
            {"source": c["source"], "status": c["status"], "count": c["count"]}
            for c in book["coverage"]
        ],
    }
