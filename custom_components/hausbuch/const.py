"""Konstanten der Integration Hausbuch."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any, Final

DOMAIN: Final = "hausbuch"
VERSION: Final = "0.7.2"
SCHEMA_VERSION: Final = 1

PANEL_URL: Final = "hausbuch"
PANEL_COMPONENT: Final = "hausbuch-panel"
PANEL_ICON: Final = "mdi:book-open-variant"
STATIC_URL: Final = "/hausbuch_static"

CONF_DAY: Final = "day"
CONF_TIME: Final = "time"
CONF_AI_ENABLED: Final = "ai_enabled"
CONF_AI_ENTITY: Final = "ai_entity"
CONF_AI_LEVEL: Final = "ai_level"
CONF_LANGUAGE: Final = "language"

DEFAULT_DAY: Final = 1
DEFAULT_TIME: Final = "04:20:00"
LANGUAGE_AUTO: Final = "auto"
LEVEL_OWNER: Final = "owner"
LEVEL_PUBLIC: Final = "public"

LOGIC_KINDS: Final = ("automation", "script", "scene")

# Helfer, die HA selbst verwaltet (Oberfläche oder YAML).
HELPER_DOMAINS: Final = frozenset(
    {
        "counter",
        "group",
        "input_boolean",
        "input_button",
        "input_datetime",
        "input_number",
        "input_select",
        "input_text",
        "schedule",
        "timer",
    }
)
# Davon solche, deren Einträge unter .storage/<domain> liegen.
STORAGE_HELPERS: Final = HELPER_DOMAINS - {"group"}

# Ab dieser Dauer lohnt der Hinweis, dass ein Neustart die Wartezeit verwirft.
LONG_WAIT_SECONDS: Final = 15 * 60


def uptime(states: Iterable[Any], now: datetime) -> float:
    """Sekunden seit dem Start: So alt ist der älteste Zustand, denn jeder entsteht beim Start neu."""
    changed = [s.last_changed for s in states if getattr(s, "last_changed", None)]
    return max(0.0, (now - min(changed)).total_seconds()) if changed else 0.0


# Steht überall, wo ein Geheimnis stand.
REDACTED = "•••••"
