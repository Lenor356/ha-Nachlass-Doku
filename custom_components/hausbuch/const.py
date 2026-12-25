"""Konstanten der Integration Hausbuch."""

from __future__ import annotations

import time
from typing import Final

DOMAIN: Final = "hausbuch"
VERSION: Final = "0.6.0"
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

_LOADED = time.monotonic()


def uptime() -> float:
    """Sekunden, seit Home Assistant das Hausbuch geladen hat, also etwa seit dem Start."""
    return time.monotonic() - _LOADED


# Steht überall, wo ein Geheimnis stand.
REDACTED = "•••••"
