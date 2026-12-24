"""Bausteine für die Tests der Auswertung."""

from __future__ import annotations

from typing import Any


def obj(object_id: str, name: str | None = None, **extra: Any) -> dict[str, Any]:
    """Vollständiges Objekt mit sinnvollen Vorgaben."""
    domain = object_id.split(".")[0].split(":")[0]
    kinds = {"automation", "script", "scene", "dashboard", "device"}
    kind = domain if domain in kinds else "external" if domain == "ext" else "entity"
    if domain.startswith(("input_", "timer")):
        kind = "helper"
    return {
        "id": object_id,
        "kind": kind,
        "name": name or object_id,
        "uid": f"reg:{object_id}",
        "area": None,
        "chapters": [],
        "state": "on" if kind == "automation" else None,
        "disabled": False,
        "last_triggered": "2026-01-01T00:00:00+00:00",
        "source": {"type": "ui", "file": None, "line": None, "blueprint": None},
        "link": f"/x/{object_id}",
        "summary": None,
        "hash": f"h-{object_id}",
        "description": None,
        "mode": None,
        "config": {},
        "yaml": None,
        "steps": [],
        "texts": [],
        "facts": {},
        "edges_out": [],
        "edges_in": [],
        "notes": [],
        "reasons": [],
        "findings": [],
        **extra,
    }


def edge(source: str, target: str, kind: str, where: str = "actions[0]") -> dict[str, Any]:
    """Verknüpfung."""
    return {"from": source, "to": target, "type": kind, "where": where, "certainty": "sure"}


def objects(*items: Any) -> dict[str, dict[str, Any]]:
    """Objekte nach ID, aus IDs oder fertigen Objekten."""
    made = [obj(i) if isinstance(i, str) else i for i in items]
    return {o["id"]: o for o in made}
