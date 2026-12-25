"""Verknüpfungen in beide Richtungen."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

# Bei diesen Arten wirkt das Ziel auf das Objekt, der Pfeil zeigt also zum Objekt hin.
INCOMING_TYPES = frozenset({"triggers", "checks", "reads"})
_FLOW_LIMIT = 15
_FLOW_LABEL = 60


class Graph:
    """Alle Kanten der Anlage. ``from`` ist immer das Objekt, in dem der Verweis steht."""

    def __init__(self, edges: Iterable[dict[str, Any]] = ()) -> None:
        """Kanten einsortieren."""
        self.out: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.into: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for edge in edges:
            self.add(edge)

    def add(self, edge: dict[str, Any]) -> None:
        """Eine Kante aufnehmen."""
        self.out[edge["from"]].append(edge)
        self.into[edge["to"]].append(edge)

    def users(self, object_id: str) -> list[str]:
        """Objekte, die auf dieses verweisen, ohne Doppelte."""
        return list(dict.fromkeys(e["from"] for e in self.into.get(object_id, ())))


def flow(
    members: Iterable[str],
    graph: Graph,
    objects: Mapping[str, dict[str, Any]],
    limit: int = _FLOW_LIMIT,
) -> tuple[dict[str, Any], int]:
    """Kleines Schaubild eines Kapitels und Gesamtzahl der beteiligten Teile.

    Hier zeigt der Pfeil in Wirkrichtung: Sensor → Automation → Lampe.
    """
    inside = [m for m in members if m in objects]
    member_set = set(inside)
    pairs: Counter[tuple[str, str, str]] = Counter()
    for member in inside:
        for edge in graph.out.get(member, ()):
            if edge.get("disabled") or edge.get("idle") or edge["type"] == "shows":
                continue
            if edge["type"] in INCOMING_TYPES:
                pairs[(edge["to"], edge["from"], edge["type"])] += 1
            else:
                pairs[(edge["from"], edge["to"], edge["type"])] += 1
    weight: Counter[str] = Counter()
    for source, target, kind in pairs:
        # Auslöser und Geschaltetes sagen mehr als nebenbei Gelesenes.
        value = 1 if kind in ("reads", "checks") else 3
        weight[source] += value
        weight[target] += value
    for member in inside:
        weight[member] += 2 if objects[member]["kind"] in ("automation", "script") else 0
    ranked = sorted((n for n in weight if weight[n]), key=lambda n: (-weight[n], n))
    core = [n for n in ranked if n in member_set][: max(limit // 2, 1)]
    chosen = set(core)
    neighbours = {b if a in chosen else a for a, b, _k in pairs if (a in chosen) != (b in chosen)}
    chosen |= set([n for n in ranked if n in neighbours][: limit - len(chosen)])
    chosen |= set([n for n in ranked if n not in chosen][: limit - len(chosen)])
    nodes = [
        {
            "id": n,
            "label": str(objects[n]["name"] if n in objects else n)[:_FLOW_LABEL],
            "kind": objects[n]["kind"] if n in objects else "entity",
        }
        for n in ranked
        if n in chosen
    ]
    edges = [
        {"from": a, "to": b, "type": k} for a, b, k in sorted(pairs) if a in chosen and b in chosen
    ]
    return {"nodes": nodes, "edges": edges}, len(ranked)
