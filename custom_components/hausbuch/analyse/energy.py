"""Energie-Dashboard: welche Werte es benutzt und woraus sie entstehen."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from ..collect.refs import ENTITY_RE
from ..models import Ref, RefResult
from .graph import Graph

ENERGY_ID = "dashboard:energy"
_MAX_DEPTH = 6
_MAX_NODES = 40


def _items(value: Any) -> list[Mapping[str, Any]]:
    return [x for x in value if isinstance(x, Mapping)] if isinstance(value, list) else []


def _values(node: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
    """Alle eingetragenen Werte, auch die aus ``power_config`` und alten Netzeinträgen."""
    for key, value in node.items():
        if key in ("type", "name", "cost_adjustment_day") or value in (None, "", [], {}, 0):
            continue
        if isinstance(value, Mapping):
            yield from _values(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, Mapping):
                    yield from _values(item)
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            yield str(key), value


def sources(config: Any) -> list[dict[str, Any]]:
    """Quellen und Verbraucher; ohne Liste bekannter Arten, damit neue mit erscheinen."""
    if not isinstance(config, Mapping):
        return []
    found = []
    for section, content in config.items():
        for item in _items(content):
            kind = str(item.get("type") or section)
            rows = []
            for key, value in _values(item):
                is_id = isinstance(value, str)
                rows.append({"role": key, "id": value if is_id else None, "value": value})
            if rows:
                name = item.get("name")
                found.append({"type": kind, "name": str(name) if name else None, "rows": rows})
    return found


def refs(found: list[dict[str, Any]]) -> RefResult:
    """Das Energie-Dashboard zeigt diese Entitäten."""
    result = RefResult()
    seen: set[str] = set()
    for number, source in enumerate(found):
        for row in source["rows"]:
            entity_id = row["id"]
            # Statistiken wie „tibber:verbrauch“ gehören zu keiner Entität.
            if entity_id and ENTITY_RE.match(entity_id) and entity_id not in seen:
                seen.add(entity_id)
                result.refs.append(Ref(entity_id, "shows", f"{source['type']}[{number}]"))
    return result


def lineage(entity_id: str, graph: Graph) -> dict[str, Any]:
    """Woraus ein Wert berechnet wird, Schritt für Schritt bis zur Quelle."""
    left = _MAX_NODES
    path: set[str] = set()

    def visit(node: str, depth: int) -> dict[str, Any]:
        nonlocal left
        left -= 1
        kids: list[dict[str, Any]] = []
        path.add(node)
        if depth < _MAX_DEPTH:
            wanted = dict.fromkeys(
                e["to"]
                for e in graph.out.get(node, ())
                if e["type"] in ("reads", "contains", "triggers") and not e["to"].startswith("ext:")
            )
            for target in wanted:
                if target not in path and left > 0:
                    kids.append(visit(target, depth + 1))
        path.discard(node)
        return {"id": node, "kids": kids}

    return visit(entity_id, 0)
