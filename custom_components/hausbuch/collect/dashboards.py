"""Dashboards als Objekte: welche Karte zeigt was."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..models import Known, RefResult
from .redact import RedactionContext, redact
from .refs import dashboard_refs


def read_dashboard(
    entry: dict[str, Any], known: Known, context: RedactionContext, language: str
) -> tuple[str, Any, RefResult, dict[str, dict[str, str]]]:
    """Objekt-ID, geschwärzte Konfiguration, Verknüpfungen und Ansichten eines Dashboards."""
    if entry["title"] == "lovelace":
        entry["title"] = "Übersicht" if language == "de" else "Overview"
    object_id = f"dashboard:{entry['url_path']}"
    config = redact(entry["config"], context=context) if entry["config"] is not None else None
    result, places = dashboard_refs(config, known, object_id)
    views: dict[str, dict[str, str]] = {}
    for where, value in places.items():
        title, _, path = value.partition("\n")
        views[where] = {"title": title, "link": f"/{quote(entry['url_path'])}/{quote(path)}"}
    return object_id, config, result, views


def uses_strategy(config: Any) -> bool:
    """Automatisch erzeugte Ansichten lassen sich nicht einzeln auswerten."""
    if not isinstance(config, dict):
        return False
    return "strategy" in config or any(
        isinstance(view, dict) and "strategy" in view for view in config.get("views") or ()
    )
