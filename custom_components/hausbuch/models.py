"""Interne Datenstrukturen zwischen Einlesen und Auswerten.

Das nach außen sichtbare Format (Book, ObjectLite, ObjectFull …) besteht aus einfachen
Wörterbüchern und ist in docs/entwicklung/BAUVORGABE.md beschrieben.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, NamedTuple


class Ref(NamedTuple):
    """Eine erkannte Verknüpfung innerhalb eines Objekts."""

    to: str
    type: str
    where: str
    certainty: str = "sure"
    disabled: bool = False


class Missing(NamedTuple):
    """Ein Verweis auf etwas, das es nicht gibt."""

    ref: str
    kind: str  # entity | device | area | floor | label | script | service
    where: str
    certainty: str = "high"
    disabled: bool = False


class Wait(NamedTuple):
    """Eine Wartezeit, die nur im Arbeitsspeicher läuft."""

    kind: str  # delay | wait | for
    seconds: float
    where: str


@dataclass
class RefResult:
    """Alles, was refs.py aus einer Konfiguration herausliest."""

    refs: list[Ref] = field(default_factory=list)
    missing: list[Missing] = field(default_factory=list)
    mentions: set[str] = field(default_factory=set)
    dynamic: list[tuple[str, str]] = field(default_factory=list)  # (Muster, Stelle)
    commands: list[str] = field(default_factory=list)
    waits: list[Wait] = field(default_factory=list)
    trigger_keys: set[str] = field(default_factory=set)
    switches: set[tuple[str, str]] = field(default_factory=set)  # (Entität, on|off)
    has_start_trigger: bool = False
    # Szenen und Gruppen, die ein Ablauf erst beim Laufen anlegt, als Suchmuster.
    creates: set[str] = field(default_factory=set)


@dataclass
class Known:
    """Was es in der Anlage gibt. Grundlage für den Abgleich in refs.py."""

    entities: set[str] = field(default_factory=set)
    registry_ids: dict[str, str] = field(default_factory=dict)
    devices: set[str] = field(default_factory=set)
    areas: dict[str, set[str]] = field(default_factory=dict)
    floors: dict[str, set[str]] = field(default_factory=dict)
    labels: dict[str, set[str]] = field(default_factory=dict)
    services: set[str] = field(default_factory=set)
    domains: set[str] = field(default_factory=set)
    # Bei einem Ziel „Bereich“ oder „Label“ lässt HA versteckte, abgeschaltete und
    # Einstellungs-Entitäten aus.
    skipped: set[str] = field(default_factory=set)
    # Direkt mit dem Label versehen: Diese trifft HA auch, wenn es Einstellungen sind.
    labelled: dict[str, set[str]] = field(default_factory=dict)
    platforms: dict[str, str] = field(default_factory=dict)
    _sorted: list[str] | None = None

    def matching(self, prefix: str, suffix: str = "") -> list[str]:
        """Bekannte Entitäten mit dem angegebenen Anfang und Ende."""
        return [e for e in self.entities if e.startswith(prefix) and e.endswith(suffix)]


@dataclass
class Definition:
    """Eine Konfiguration samt Fundort."""

    config: Any
    file: str | None = None
    line: int | None = None
    section: str = ""


@dataclass
class LogicItem:
    """Automation, Skript oder Szene, wie HA sie geladen hat."""

    entity_id: str
    kind: str
    name: str
    unique_id: str | None
    config: Any
    inputs: Any = None
    blueprint: str | None = None
    file: str | None = None
    line: int | None = None
    broken: bool = False


@dataclass
class YamlTree:
    """Zweite Ladung der YAML-Konfiguration, Geheimnisse sind schon durch Marker ersetzt."""

    parts: list[tuple[str, Mapping[str, Any]]] = field(default_factory=list)
    secret_values: list[Any] = field(default_factory=list)
    texts: dict[str, list[str]] = field(default_factory=dict)
    errors: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Snapshot:
    """Alles, was aus HA stammt. Danach arbeitet die Auswertung ohne HA weiter."""

    language: str = "de"
    ha_version: str = ""
    location: str = ""
    config_dir: str = ""
    loaded_domains: set[str] = field(default_factory=set)
    helper_domains: set[str] = field(default_factory=set)
    integration_names: dict[str, str] = field(default_factory=dict)
    services: set[str] = field(default_factory=set)
    states: list[Any] = field(default_factory=list)
    entities: list[Any] = field(default_factory=list)
    devices: list[Any] = field(default_factory=list)
    areas: list[Any] = field(default_factory=list)
    floors: list[Any] = field(default_factory=list)
    labels: list[Any] = field(default_factory=list)
    categories: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    entries: list[Any] = field(default_factory=list)
    logic: list[LogicItem] = field(default_factory=list)
    dashboards: list[dict[str, Any]] = field(default_factory=list)
    bindings: dict[str, list[str]] = field(default_factory=dict)  # entity_id -> ext-Ziele
    coverage: list[dict[str, Any]] = field(default_factory=list)
    yaml: YamlTree = field(default_factory=YamlTree)
    storage: dict[str, Any] = field(default_factory=dict)
    pyscript: dict[str, str] = field(default_factory=dict)
    accounts: list[dict[str, Any]] = field(default_factory=list)
    integrations: dict[str, dict[str, Any]] = field(default_factory=dict)
    translations: dict[str, str] = field(default_factory=dict)
    apps: list[dict[str, Any]] = field(default_factory=list)
    system: dict[str, Any] = field(default_factory=dict)  # für die Notfallseite


def short_hash(value: Any) -> str:
    """Kurzer, von der Reihenfolge der Schlüssel unabhängiger Fingerabdruck."""
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def stable_id(prefix: str, *parts: Any) -> str:
    """Kennung, die bei gleichem Inhalt über Läufe hinweg gleich bleibt."""
    raw = "\x1f".join(str(p) for p in parts)
    return f"{prefix}{hashlib.sha256(raw.encode()).hexdigest()[:12]}"


def coverage(source: str, status: str, detail: str = "", count: int = 0) -> dict[str, Any]:
    """Eintrag für den Abschnitt „Was gelesen wurde“."""
    return {"source": source, "status": status, "detail": detail, "count": count}


def edges_from(source: str, refs: Iterable[Ref]) -> list[dict[str, Any]]:
    """Verknüpfungen in das Ausgabeformat bringen, ohne Doppelte."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for ref in refs:
        key = (ref.to, ref.type, ref.where)
        if key in seen or ref.to == source:
            continue
        seen.add(key)
        edge = {
            "from": source,
            "to": ref.to,
            "type": ref.type,
            "where": ref.where,
            "certainty": ref.certainty,
        }
        if ref.disabled:
            edge["disabled"] = True
        out.append(edge)
    return out
