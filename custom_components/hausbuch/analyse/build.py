"""Baut aus dem Schnappschuss das Buch. Läuft vollständig im Executor, ohne ``hass``."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
import logging
import re
from typing import Any

from ..collect import access, ha_internals, logic
from ..collect.dashboards import read_dashboard, uses_strategy
from ..collect.redact import Pseudonymizer, RedactionContext, SecretIndex, redact, scrub_text
from ..collect.refs import config_refs, knx_addresses, logic_refs, pyscript_functions
from ..collect.registries import Index, object_link
from ..const import LOGIC_KINDS, SCHEMA_VERSION, VERSION, uptime
from ..models import Ref, RefResult, Snapshot, coverage, edges_from, short_hash, stable_id
from . import changes as change_rules, chapters as chapter_rules, emergency, energy, moved
from .findings import _SETTLED, FindingBuilder
from .graph import Graph
from .i18n import coverage_name, t
from .moved import question_id
from .parts import PartBuilder

_LOGGER = logging.getLogger(__name__)
_MEMBER_PLATFORMS = frozenset({"group", "min_max"})
_CATEGORY_SCOPE = {"automation": "automation", "script": "script", "scene": "scene"}
_EXTERNAL_LOGIC = ("nodered", "esphome", "appdaemon")
_REQUIRED = frozenset(
    {"states", "entities", "devices", "automation", "script", "dashboards", "yaml", "apps"}
)

Progress = Callable[[str, float], None]


class Cancelled(Exception):
    """Der Nutzer hat abgebrochen."""


@dataclass
class Memory:
    """Was frühere Läufe und der Nutzer hinterlassen haben."""

    user: dict[str, Any] = field(default_factory=dict)
    baseline: dict[str, Any] | None = None
    baseline_date: str | None = None
    version: str | None = None  # Fassung des Hausbuchs, die den Vergleichsstand schrieb
    chapters: dict[str, Any] = field(default_factory=dict)
    unavailable_since: dict[str, str] = field(default_factory=dict)
    change_log: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Result:
    """Ergebnis eines Laufs."""

    book: dict[str, Any]
    full: dict[str, dict[str, Any]]
    entities: list[dict[str, Any]]
    baseline: dict[str, Any]
    chapters: dict[str, Any]
    unavailable_since: dict[str, str]
    context: RedactionContext
    # Für die Angaben des Nutzers: alter → neuer Schlüssel, ausgeblendete Befunde ebenso.
    moves: dict[str, str] = field(default_factory=dict)
    moved_findings: dict[str, str] = field(default_factory=dict)


def _engine() -> Any:
    """Erklärtexte sind ein eigener Teil. Fehlt er, entsteht das Buch ohne Sätze."""
    try:
        from ..explain import engine
    except Exception:
        _LOGGER.warning("Erklärtexte sind nicht verfügbar", exc_info=True)
        return None
    return engine


def _safe(function: Any, *args: Any) -> Any:
    try:
        return function(*args)
    except Exception:
        _LOGGER.debug("Erklärung fehlgeschlagen", exc_info=True)
        return None


class Builder:
    """Ein Lauf der Auswertung."""

    def __init__(
        self,
        snap: Snapshot,
        memory: Memory,
        *,
        now: datetime,
        progress: Progress,
        cancelled: Callable[[], bool],
    ) -> None:
        """``now`` mit Zeitzone; ``cancelled`` wird zwischen den Objekten gefragt."""
        self.snap = snap
        self.memory = memory
        self.language = snap.language
        self.now = now
        self.progress = progress
        self.cancelled = cancelled
        self.context = RedactionContext()
        self.full: dict[str, dict[str, Any]] = {}
        self.results: dict[str, RefResult] = {}
        self.views: dict[str, dict[str, dict[str, str]]] = {}
        self.commands: dict[str, list[str]] = {}
        self.packages: dict[str, str] = {}
        self.dynamic: dict[str, list[str]] = {}
        self.mentions: set[str] = set()
        self.broken: set[str] = set()
        self.errors: list[str] = []
        self.energy: list[dict[str, Any]] = []
        self.graph = Graph()

    def _check(self) -> None:
        if self.cancelled():
            raise Cancelled

    def run(self) -> Result:
        """Alle Schritte der Reihe nach."""
        snap = self.snap
        self.progress("yaml", 0.05)
        snap.yaml = ha_internals.load_yaml_tree(snap.config_dir)
        self._check()
        self.index = Index(snap)
        snap.storage |= ha_internals.read_storage(snap.config_dir)
        snap.pyscript = ha_internals.read_pyscript(snap.config_dir)
        self.definitions = logic.DefinitionIndex(snap, self.index)
        files = {i.file for i in snap.logic if i.file} | {
            d.file
            for pool in (
                self.definitions.scenes,
                self.definitions.helpers.values(),
                self.definitions.entities.values(),
                self.definitions.external.values(),
            )
            for d in pool
            if d.file
        }
        ha_internals.read_texts(snap.config_dir, files, snap.yaml)
        self.context = RedactionContext(
            SecretIndex(
                snap.yaml.secret_values,
                self.index.vocabulary(),
                # Ohne zweite Ladung ist die Herkunft von Zahlen unbekannt.
                strict=any(name == "configuration.yaml" for name, _r in snap.yaml.errors),
            )
        )
        self._check()

        self.progress("logic", 0.2)
        self._logic()
        self.progress("helpers", 0.4)
        self._helpers()
        self._definitions()
        self._external()
        self.progress("dashboards", 0.5)
        self._dashboards()
        self._mentions()
        self._entities()
        self._runtime()
        self._edges()
        self._parts()
        self.progress("explain", 0.6)
        self._explain()
        self.progress("chapters", 0.8)
        return self._assemble()

    # ---- Objekte ------------------------------------------------------------------------

    def _add(
        self,
        object_id: str,
        kind: str,
        name: str,
        *,
        config: Any = None,
        source: str = "integration",
        file: str | None = None,
        line: int | None = None,
        blueprint: str | None = None,
        unique_id: Any = None,
        uid: str | None = None,
        link: str | None = None,
        area: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        entry = self.index.entries.get(object_id)
        state = self.index.states.get(object_id)
        shown_state = None
        last_triggered = None
        if kind in ("automation", "script") and state is not None:
            shown_state = state.state if state.state in ("on", "off", "unavailable") else None
            moment = state.attributes.get("last_triggered")
            last_triggered = moment.isoformat() if hasattr(moment, "isoformat") else moment
        description = config.get("description") if isinstance(config, Mapping) else None
        mode = config.get("mode") if isinstance(config, Mapping) and kind in LOGIC_KINDS else None
        if kind in ("automation", "script") and isinstance(config, Mapping):
            mode = mode or "single"
        obj = {
            "id": object_id,
            "kind": kind,
            "name": scrub_text(str(name), self.context),
            "uid": uid or self.index.uid_of(object_id),
            "area": area if area is not None else self.index.area_of(object_id),
            "chapters": [],
            "state": shown_state,
            "disabled": bool(entry is not None and entry.disabled_by),
            "last_triggered": last_triggered,
            "source": {"type": source, "file": file, "line": line, "blueprint": blueprint},
            "link": link or object_link(kind, object_id, unique_id, file),
            "summary": None,
            "hash": short_hash([kind, config]),
            "description": str(description) if description else None,
            "mode": mode,
            "mode_text": None,
            "config": config,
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
        self.full[object_id] = obj
        return obj

    def _remember(self, object_id: str, result: RefResult) -> None:
        self.results[object_id] = result
        self.mentions |= result.mentions - {object_id}
        # Auch am Objekt ablegen, damit ein Kapitel später einzeln neu gebaut werden kann.
        if result.commands:
            self.commands[object_id] = self.full[object_id]["commands"] = result.commands
        if result.dynamic:
            patterns = list(dict.fromkeys(p for p, _w in result.dynamic))
            self.dynamic[object_id] = self.full[object_id]["dynamic"] = patterns

    def _comments(self, file: str | None, line: int | None) -> list[str]:
        lines = self.snap.yaml.texts.get(file or "")
        if not lines or not line or file in ("automations.yaml", "scripts.yaml", "scenes.yaml"):
            return []
        return logic.comments_for(lines, line, self.context)

    def _reasons(self, obj: dict[str, Any], config: Any, description: str | None) -> None:
        def reason(text: str, source: str) -> None:
            if text not in [r["text"] for r in obj["reasons"]]:
                obj["reasons"].append(make_reason(stable_id("r-", source, text), text, source))

        if description:
            reason(description, "ha_description")
        for note in logic.step_notes(config):
            reason(note, "ha_note")
        for comment in self._comments(obj["source"]["file"], obj["source"]["line"]):
            reason(comment, "yaml_comment")

    def _logic(self) -> None:
        self.snap.logic += logic.switched_off(
            self.index, self.definitions, {i.entity_id for i in self.snap.logic}
        )
        scenes = logic.scenes(self.snap, self.index, self.definitions)
        self.snap.coverage.append(coverage("scene", "ok", "", len(scenes)))
        unreadable = 0
        for item in [*self.snap.logic, *scenes]:
            self._check()
            try:
                config, inputs = logic.redacted_config(item, self.definitions, self.context)
                has_config = isinstance(config, Mapping)
                unreadable += not has_config and item.kind != "scene"
                obj = self._add(
                    item.entity_id,
                    item.kind,
                    self.index.name_of(item.entity_id),
                    config=config,
                    source=logic.source_type(item.file, item.blueprint, has_config),
                    file=item.file,
                    line=item.line,
                    blueprint=item.blueprint,
                    unique_id=item.unique_id,
                )
                if inputs:
                    obj["blueprint_inputs"] = inputs
                    if isinstance(item.inputs, Mapping):
                        own = item.inputs.get("description")
                        obj["description"] = scrub_text(str(own), self.context) if own else None
                self._reasons(obj, config, obj["description"])
                if item.broken:
                    self.broken.add(item.entity_id)
                if package := logic.package_name(item.file):
                    self.packages[item.entity_id] = package
                self._remember(
                    item.entity_id,
                    logic_refs(item.kind, config, self.index.known, item.entity_id),
                )
            except Exception:
                _LOGGER.debug("Auswertung von %s fehlgeschlagen", item.entity_id, exc_info=True)
                self.errors.append(item.entity_id)
        if unreadable:
            self.snap.coverage.append(
                coverage("analysis", "partial", t(self.language, "cov.no_config", count=unreadable))
            )

    def _helpers(self) -> None:
        found = logic.helpers(self.snap, self.index, self.definitions)
        for entity_id, (definition, source) in sorted(found.items()):
            self._check()
            try:
                config = redact(
                    logic.helper_context(entity_id, definition.config), context=self.context
                )
                if "entity_id" not in definition.config:
                    config.pop("entity_id", None)
                obj = self._add(
                    entity_id,
                    "helper",
                    self.index.name_of(entity_id),
                    config=config,
                    source=source,
                    file=definition.file,
                    line=definition.line,
                    section=definition.section,
                )
                self._reasons(obj, None, None)
                if package := logic.package_name(definition.file):
                    self.packages[entity_id] = package
                section = definition.section
                kind = "contains" if section in _MEMBER_PLATFORMS else "reads"
                self._remember(entity_id, config_refs(config, self.index.known, entity_id, kind))
            except Exception:
                _LOGGER.debug("Helfer %s fehlgeschlagen", entity_id, exc_info=True)
                self.errors.append(entity_id)
        self.snap.coverage.append(coverage("helper", "ok", "", len(found)))

    def _definitions(self) -> None:
        """In YAML angelegte Entitäten (Template, MQTT, Modbus, KNX …) und KNX aus der Oberfläche."""
        for entity_id, definition in self.definitions.entities.items():
            if entity_id in self.full:
                continue
            self._check()
            try:
                config = redact(definition.config, context=self.context)
                obj = self._add(
                    entity_id,
                    "entity",
                    self.index.name_of(entity_id),
                    config=config,
                    source="yaml",
                    file=definition.file,
                    line=definition.line,
                    section=definition.section,
                )
                self._reasons(obj, None, None)
                result = config_refs(config, self.index.known, entity_id)
                if definition.section == "knx":
                    result.refs += [
                        Ref(f"ext:knx:{a}", "reads", "address") for a in knx_addresses(config)
                    ]
                self._remember(entity_id, result)
            except Exception:
                _LOGGER.debug("Entität %s fehlgeschlagen", entity_id, exc_info=True)
                self.errors.append(entity_id)
        for entity_id, found in self.definitions.unclear.items():
            if entity_id in self.full:
                continue
            first = found[0]
            obj = self._add(
                entity_id,
                "entity",
                self.index.name_of(entity_id),
                config={},
                source="yaml",
                file=first.file,
                section=first.section,
            )
            places = ", ".join(f"{d.file}:{d.line}" for d in found[:6])
            obj["description"] = t(self.language, "yaml.unclear", count=len(found), places=places)
        store = self.snap.storage.get("knx/config_store.json")
        entities = store.get("entities") if isinstance(store, Mapping) else None
        for domain, items in entities.items() if isinstance(entities, Mapping) else ():
            for unique_id, conf in items.items() if isinstance(items, Mapping) else ():
                entity_id = self.index.by_unique.get((str(domain), "knx", str(unique_id)))
                if entity_id:
                    self.snap.bindings.setdefault(
                        entity_id, [f"ext:knx:{a}" for a in knx_addresses(conf)]
                    )

    def _external(self) -> None:
        """Netzwerkaufrufe, Systembefehle, Sprachbefehle und pyscript."""

        def add(target: str, config: Any, file: str | None, line: int | None) -> dict[str, Any]:
            _, _, value = target.split(":", 2)
            return self._add(
                target,
                "external",
                value,
                config=config,
                source="yaml",
                file=file,
                line=line,
                uid=target,
            )

        for target, definition in self.definitions.external.items():
            config = redact(definition.config, context=self.context)
            obj = add(target, config, definition.file, definition.line)
            self._reasons(obj, None, None)
            self._remember(target, config_refs(config, self.index.known, target))
        for name, definition in self.definitions.intents.items():
            target = f"ext:intent:{name}"
            config = redact(definition.config, context=self.context)
            add(target, config, definition.file, definition.line)
            self._remember(
                target,
                logic_refs(
                    "automation",
                    {"actions": config.get("action")} if isinstance(config, Mapping) else {},
                    self.index.known,
                    target,
                ),
            )
        bad = 0
        for path, source in self.snap.pyscript.items():
            functions = pyscript_functions(source, self.index.known)
            if functions is None:
                bad += 1
                continue
            for function in functions:
                names = function["services"]
                if not names and function["triggered"]:
                    names = [f"{path}:{function['name']}"]
                for name in names:
                    target = f"ext:pyscript:{name}"
                    obj = add(target, None, path, function["line"])
                    if function["doc"]:
                        doc = scrub_text(function["doc"].strip()[:1000], self.context)
                        obj["description"] = doc
                        self._reasons(obj, None, doc)
                    self._remember(target, function["result"])
        if self.snap.pyscript:
            self.snap.coverage.append(
                coverage(
                    "pyscript",
                    "partial" if bad else "ok",
                    t(self.language, "cov.pyscript", count=bad) if bad else "",
                    len(self.snap.pyscript),
                )
            )

    def _dashboards(self) -> None:
        strategies: list[str] = []
        for entry in self.snap.dashboards:
            self._check()
            try:
                object_id, config, result, views = read_dashboard(
                    entry, self.index.known, self.context, self.language
                )
                if uses_strategy(config) or config is None:
                    strategies.append(str(entry["title"]))
                obj = self._add(
                    object_id,
                    "dashboard",
                    entry["title"],
                    config=config,
                    source="yaml" if entry["mode"] == "yaml" else "ui",
                    file=entry["file"],
                    uid=object_id,
                    link=f"/{entry['url_path']}",
                )
                self.views[object_id] = obj["views"] = views
                self._remember(object_id, result)
            except Exception:
                _LOGGER.debug("Dashboard %s fehlgeschlagen", entry["title"], exc_info=True)
                self.errors.append(str(entry["title"]))
        if strategies:
            for item in self.snap.coverage:
                if item["source"] == "dashboards":
                    text = t(self.language, "cov.strategy", names=", ".join(strategies))
                    failed = item["detail"] if item["status"] == "partial" else ""
                    item["detail"] = "; ".join(p for p in (text, failed) if p)

    def _mentions(self) -> None:
        """Übrige YAML-Abschnitte und das Energie-Dashboard: Nennung zählt als Verwendung."""
        for _name, value in self.definitions.leftovers:
            result = config_refs(value, self.index.known)
            self.mentions |= result.mentions | {r.to for r in result.refs}
        config = redact(self.snap.storage.get("energy"), context=self.context)
        self.energy = energy.sources(config)
        if self.energy:
            self._add(
                energy.ENERGY_ID,
                "dashboard",
                t(self.language, "energy"),
                config=config,
                source="ui",
                uid=energy.ENERGY_ID,
                link="/energy",
            )
            self._remember(energy.ENERGY_ID, energy.refs(self.energy))

    def _entities(self) -> None:
        """Alles, worauf verwiesen wird, als Objekt anlegen."""
        targets = {r.to for result in self.results.values() for r in result.refs}
        for entity_id in targets & self.snap.bindings.keys():
            result = self.results.setdefault(entity_id, RefResult())
            known = {r.to for r in result.refs}
            result.refs += [
                Ref(scrub_text(x, self.context), "reads", "binding")
                for x in self.snap.bindings[entity_id]
                if x not in known
            ]
            targets |= {r.to for r in result.refs}
        for target in sorted(targets):
            if target in self.full:
                continue
            if target.startswith("ext:"):
                _, art, value = target.split(":", 2)
                self._add(
                    target,
                    "external",
                    "Webhook" if art == "webhook" else value,
                    source="external",
                    uid=target,
                )
            elif target.startswith("device:"):
                device_id = target.removeprefix("device:")
                device = self.index.devices.get(device_id)
                obj = self._add(
                    target,
                    "device",
                    self.index.device_name(device_id),
                    uid=target,
                    area=device.area_id if device else None,
                    link=None if device else "",
                )
                if device is None:
                    obj |= {"missing": True, "link": None}
                else:
                    obj["disabled"] = bool(device.disabled_by)
            else:
                obj = self._add(target, "entity", self.index.name_of(target))
                if target not in self.index.known.entities:
                    obj["missing"] = True

    def _runtime(self) -> None:
        """Was ein Ablauf selbst anlegt (``scene.create``), fehlt nicht, solange er nicht lief."""
        patterns = {p for result in self.results.values() for p in result.creates}
        if not patterns:
            return
        created = re.compile("|".join(sorted(patterns)))
        for result in self.results.values():
            result.missing = [m for m in result.missing if not created.fullmatch(m.ref)]
        for target, obj in self.full.items():
            if obj.pop("missing", False):
                if created.fullmatch(target):
                    obj["runtime"] = True
                else:
                    obj["missing"] = True

    def _edges(self) -> None:
        for object_id, result in self.results.items():
            if object_id not in self.full:
                continue
            for edge in edges_from(object_id, result.refs):
                self.graph.add(edge)
        for object_id, obj in self.full.items():
            obj["edges_out"] = self.graph.out.get(object_id, [])
            obj["edges_in"] = self.graph.into.get(object_id, [])

    def _parts(self) -> None:
        """Integrationen und Apps als eigene Teile des Buchs."""
        builder = PartBuilder(
            self.snap,
            self.context,
            dict(self.full),
            self.graph.users,
            self.index.devices_by_domain(),
            lambda node: ha_internals.node_position(self.snap.config_dir, node),
        )
        jobs = [("integration", d, builder.integration, d) for d in builder.domains()]
        jobs += [("app", str(a["slug"]), builder.app, a) for a in self.snap.apps]
        for kind, key, make, source in jobs:
            self._check()
            object_id = f"{kind}:{key}"
            try:
                part = make(source)
            except Exception:
                _LOGGER.debug("%s konnte nicht beschrieben werden", object_id, exc_info=True)
                self.errors.append(key)
                continue
            place = next(iter(part["about"].get("yaml") or ()), {})
            obj = self._add(
                object_id,
                kind,
                part["name"],
                config=part["config"],
                source=kind,
                file=place.get("file"),
                line=place.get("line"),
                uid=object_id,
                link=part["link"],
                area="",
                about=part["about"],
            )
            obj["area"] = None
            obj["summary"] = part["summary"]
            obj["disabled"] = part["disabled"]

    # ---- Texte --------------------------------------------------------------------------

    def _explain(self) -> None:
        self.names = {k: scrub_text(v, self.context) for k, v in self.index.names().items()}
        self.names |= {o: obj["name"] for o, obj in self.full.items()}
        self.engine = _engine()
        if self.engine is None:
            return
        total = len(self.full) or 1
        for number, obj in enumerate(self.full.values()):
            if number % 50 == 0:
                self._check()
                self.progress("explain", 0.6 + 0.2 * number / total)
            if obj["kind"] in ("integration", "app") or (
                obj["kind"] in ("device", "external") and not obj["config"]
            ):
                continue
            explained = _safe(self.engine.explain_object, obj, self.names, self.language)
            if isinstance(explained, Mapping):
                obj["summary"] = explained.get("summary") or None
                obj["steps"] = explained.get("steps") or []
                obj["mode_text"] = explained.get("mode_text") or None
                if obj["source"]["blueprint"] and explained.get("never"):
                    self._mark_idle(obj, explained.get("named") or ())

    def _mark_idle(self, obj: dict[str, Any], named: Iterable[str]) -> None:
        """Verknüpfungen zu Schritten kennzeichnen, die mit den Einstellungen nie laufen."""
        shown = {x.lower() for x in named}
        shown |= {self.index.known.registry_ids.get(x, x) for x in named}
        for edge in obj["edges_out"]:
            if (
                edge["type"] in ("controls", "calls")
                # Über Räume oder Vorlagen Gefundenes steht nicht namentlich im Text.
                and edge["certainty"] == "sure"
                and not edge["to"].startswith(("ext:", "device:"))
                and edge["to"] not in shown
            ):
                edge["idle"] = True

    # ---- Zusammensetzen -----------------------------------------------------------------

    def _visible(self) -> dict[str, dict[str, Any]]:
        """Teile, die ins Buch gehören: Logik, Dashboards und was sie berühren.

        Tausende unbenutzter Entitäten bleiben außen vor, sie stehen im Nachschlagewerk.
        """
        start = [
            o
            for o, v in self.full.items()
            if v["kind"] in (*LOGIC_KINDS, "helper", "dashboard", "integration", "app")
            or o.startswith(("ext:pyscript:", "ext:intent:"))
            # Selbst Geschriebenes gehört immer ins Buch, auch wenn es niemand benutzt.
            or v.get("section")
        ]
        seen = set(start)
        while start:
            for edge in self.graph.out.get(start.pop(), ()):
                if edge["to"] not in seen:
                    seen.add(edge["to"])
                    start.append(edge["to"])
        return {o: v for o, v in self.full.items() if o in seen}

    def _categories(self) -> dict[str, tuple[str, str, str | None]]:
        result: dict[str, tuple[str, str, str | None]] = {}
        for object_id, obj in self.full.items():
            entry = self.index.entries.get(object_id)
            scope = _CATEGORY_SCOPE.get(obj["kind"], "helpers" if obj["kind"] == "helper" else "")
            if entry is None or not scope:
                continue
            category_id = entry.categories.get(scope)
            if category_id and (category := self.snap.categories.get(category_id)):
                result[object_id] = (category_id, category[0], category[1])
        return result

    def _coverage(self) -> tuple[list[dict[str, Any]], bool]:
        items = self.snap.coverage
        tree = self.snap.yaml
        if tree.errors:
            missing = any(reason == "missing" for _n, reason in tree.errors)
            text = (
                t(self.language, "cov.yaml_missing")
                if missing
                else t(self.language, "cov.yaml_error", error=tree.errors[0][1])
            )
            items.append(coverage("yaml", "missing" if missing else "partial", text))
        else:
            items.append(coverage("yaml", "ok", "", len(tree.texts)))
        if self.errors:
            names = ", ".join(self.errors[:10])
            text = t(self.language, "cov.object_errors", count=len(self.errors), names=names)
            items.append(coverage("analysis", "partial", text, len(self.errors)))
        complete = not self.errors and all(
            item["status"] == "ok" for item in items if item["source"] in _REQUIRED
        )
        for source, count in (
            ("entities", len(self.snap.entities)),
            ("devices", len(self.snap.devices)),
            ("areas", len(self.snap.areas)),
        ):
            if not any(i["source"] == source for i in items):
                items.append(coverage(source, "ok", "", count))
        for domain in _EXTERNAL_LOGIC:
            count = sum(1 for e in self.snap.entries if e.domain == domain)
            if count:
                name = self.snap.integration_names.get(domain, domain)
                items.append(coverage(name, "partial", t(self.language, "cov.external"), count))
        for item in items:
            item["source"] = coverage_name(self.language, item["source"])
        return items, complete

    def _areas(self, visible: Mapping[str, dict[str, Any]]) -> list[dict[str, Any]]:
        here: dict[str, list[str]] = defaultdict(list)
        also: dict[str, dict[str, list[str]]] = defaultdict(dict)
        for object_id, obj in visible.items():
            if obj["kind"] not in (*LOGIC_KINDS, "helper"):
                continue
            # Räume, in die ein Ablauf hineinwirkt, mit dem, was er dort anfasst
            reach: dict[str, dict[str, None]] = defaultdict(dict)
            for edge in obj["edges_out"]:
                if edge.get("idle"):
                    continue
                if edge["type"] in ("controls", "triggers") and edge["to"] in visible:
                    if area := visible[edge["to"]]["area"]:
                        reach[area][edge["to"]] = None
            # Zuhause ist er im Raum, der in HA eingetragen ist, sonst im einzigen, den er berührt.
            home = obj["area"] or (next(iter(reach)) if len(reach) == 1 else None)
            if home:
                here[home].append(object_id)
            for area, things in reach.items():
                if area != home:
                    entities = [x for x in things if not x.startswith("device:")]
                    also[area][object_id] = (entities or list(things))[:4]
        devices = Counter(d.area_id for d in self.snap.devices if d.area_id)
        things: dict[str, Counter[str]] = defaultdict(Counter)
        for entity_id in self.index.states:
            entry = self.index.entries.get(entity_id)
            if entry and (entry.hidden_by or entry.entity_category):
                continue
            domain = entity_id.split(".", 1)[0]
            if domain not in ("automation", "script", "scene", "update", "event") and (
                room := self.index.area_of(entity_id)
            ):
                things[room][domain] += 1
        result = []
        for area in self.snap.areas:
            floor = self.index.floors.get(area.floor_id or "")
            result.append(
                {
                    "id": area.id,
                    "name": scrub_text(area.name, self.context),
                    "floor": floor.name if floor else None,
                    "level": floor.level if floor else None,
                    "icon": area.icon,
                    "link": object_link("area", area.id, None, None),
                    "devices": devices.get(area.id, 0),
                    "entities": dict(things[area.id].most_common()),
                    "objects": here.get(area.id, []),
                    "also": [{"id": o, "via": via} for o, via in also.get(area.id, {}).items()],
                }
            )
        return sorted(
            result, key=lambda a: (a["level"] if a["level"] is not None else 99, a["name"].lower())
        )

    def _assemble(self) -> Result:
        user = self.memory.user
        moves = moved.find_moves(user, self.memory.baseline, self.full)
        for old, new in moves.items():
            moved.move(user, old, new)
        # Nach dem erneuten Einrichten kennt nur noch die Nutzerdatei die alten Kapitel.
        known = {
            key: settings["known"]
            for key, settings in (user.get("chapters") or {}).items()
            if isinstance(settings.get("known"), Mapping)
        }
        self.memory.chapters = {
            key: {**chapter, "members": [moves.get(u, u) for u in chapter.get("members") or ()]}
            for key, chapter in (known | self.memory.chapters).items()
        }
        apply_user_texts(self.full, user)
        items, complete = self._coverage()
        visible = self._visible()
        since: dict[str, str] = {}
        for object_id in visible:
            state = self.index.states.get(object_id)
            if state is not None and state.state == "unavailable":
                since[object_id] = min(
                    self.memory.unavailable_since.get(object_id) or self.now.isoformat(),
                    state.last_changed.isoformat(),
                )
        rules = FindingBuilder(
            visible,
            self.results,
            self.graph,
            language=self.language,
            now=self.now,
            disabled_entities={e.entity_id for e in self.snap.entities if e.disabled_by},
            states=self.index.states,
            unavailable_since=since,
            mentions=self.mentions,
            exposed={o for o in visible if self.index.is_exposed(o)},
            uptime=self._uptime(),
            hubs=self._modbus_names(),
            origin_of=self._origins(visible),
            sources_complete=complete
            and not any(e.domain in _EXTERNAL_LOGIC for e in self.snap.entries),
            configs={o: v["config"] for o, v in visible.items() if v["kind"] == "helper"},
            broken=self.broken,
            ignored=user.get("ignored") or {},
            former={new: old for old, new in moves.items()},
            device_of={
                e.entity_id: f"device:{e.device_id}" for e in self.snap.entities if e.device_id
            },
        )
        findings = rules.build()
        if rules.skipped:
            items.append(
                coverage(
                    coverage_name(self.language, "states"),
                    "partial",
                    t(self.language, "cov.just_started", count=rules.skipped),
                )
            )
        for finding in findings:
            self.full[finding["object"]]["findings"].append(finding["id"])
        self._check()

        chapterable = {o: v for o, v in visible.items() if v["kind"] in (*LOGIC_KINDS, "helper")}
        suggestions = chapter_rules.suggest(
            chapterable,
            self.graph,
            categories=self._categories(),
            packages=self.packages,
            language=self.language,
        )
        raw, chapter_memory = chapter_rules.settle(
            suggestions,
            chapterable,
            self.memory.chapters,
            user.get("chapters") or {},
            self.language,
        )
        questions = build_questions(self.full, raw, user, self.graph, self.language)
        area_of = {o: v["area"] for o, v in visible.items()}
        chapters = []
        for chapter in raw:
            self._check()
            done = chapter_rules.complete(
                chapter,
                visible,
                self.graph,
                views=self.views,
                dynamic=self.dynamic,
                commands=self.commands,
                questions=questions,
                area_of=area_of,
                language=self.language,
            )
            for object_id in done["objects"]:
                self.full[object_id]["chapters"].append(done["id"])
            chapters.append(done)
        chapter_rules.sort_chapters(chapters)
        explain_chapters(self.engine, chapters, self.full, self.names, self.language)

        new_baseline = change_rules.baseline(
            self.full, {o: v["config"] for o, v in self.full.items()}
        )
        old_baseline = self.memory.baseline
        if old_baseline and self.memory.version != VERSION:
            # Eine andere Fassung des Hausbuchs liest Integrationen anders aus. Das ist keine
            # Änderung am Haus.
            def fresh(entry: Mapping[str, Any]) -> bool:
                return entry["kind"] in ("integration", "app", "entity")

            for key, entry in old_baseline.items():
                if key in new_baseline:  # Die Fassung liest Namen vielleicht anders.
                    entry["name"] = new_baseline[key]["name"]
            known_kinds = {v["kind"] for v in old_baseline.values()}
            old_baseline = {k: v for k, v in old_baseline.items() if not fresh(v)} | {
                k: v
                for k, v in new_baseline.items()
                if fresh(v)
                or v["kind"] not in known_kinds
                or (k == energy.ENERGY_ID and k not in old_baseline)
            }
        changes = change_rules.compare(
            old_baseline, new_baseline, complete=complete, language=self.language
        )
        known_rows = {row["domain"]: row for row in self.index.integrations()}
        integrations = [
            {
                "domain": v["about"]["domain"],
                "entries": 0,
                "devices": 0,
                "entities": 0,
                **known_rows.get(v["about"]["domain"], {}),
                "name": v["name"],
                "link": v["link"],
                "id": o,
                "type": v["about"]["type"],
                "custom": v["about"]["custom"],
                "trouble": v["about"]["trouble"],
                "used": v["about"]["used_total"],
            }
            for o, v in self.full.items()
            if v["kind"] == "integration"
        ]
        apps = [
            {"id": o, "name": v["name"], "running": v["about"]["state"] == "loaded"}
            for o, v in self.full.items()
            if v["kind"] == "app"
        ]
        kinds = Counter(v["kind"] for v in self.full.values())
        # KNX, MQTT … laufen im Buch als „ext“, gezählt werden nur echte Teile der Anlage.
        counts = {
            "automation": kinds["automation"],
            "script": kinds["script"],
            "scene": kinds["scene"],
            "helper": kinds["helper"],
            "device": len(self.index.devices),
            "entity": len(self.index.known.entities),
            "area": len(self.index.areas),
            "integration": len(integrations),
            "app": kinds["app"],
            "dashboard": kinds["dashboard"],
            "finding": sum(1 for f in findings if not f["ignored"]),
            "question": len(questions),
        }
        change_log = list(self.memory.change_log)
        if changes:
            change_log = [{"date": self.now.isoformat(), "changes": changes[:200]}, *change_log]
        book = {
            "schema": SCHEMA_VERSION,
            "meta": {
                "created": self.now.isoformat(),
                "ha_version": self.snap.ha_version,
                "version": VERSION,
                "location": scrub_text(self.snap.location, self.context),
                "language": self.language,
                "complete": complete,
                # Zu kurz nach dem Start gelesen: Der Runner liest noch einmal nach.
                "early": rules.uptime < _SETTLED,
                "compared_to": self.memory.baseline_date,
                # Ohne Vergleichsstand sagt eine leere Liste der Änderungen nichts aus.
                "first_run": not self.memory.baseline,
                "duration_ms": 0,
                "ai_used": False,
                "counts": counts,
            },
            "chapters": chapters,
            "objects": {o: lite(v, o in self.mentions) for o, v in visible.items()},
            "energy": self._energy(),
            "yaml": self._yaml_sections(),
            "sections": {
                v["section"]: self.snap.integration_names.get(v["section"], v["section"])
                for v in visible.values()
                if v.get("section")
            },
            "areas": self._areas(visible),
            "integrations": integrations,
            "apps": apps,
            "findings": findings,
            "questions": questions,
            "closed_questions": closed_questions(user, visible, chapters, self.language),
            "changes": changes,
            "change_log": change_log[:12],
            "coverage": items,
            "orphans": moved.orphans(user, (v["uid"] for v in self.full.values())),
            "overview": None,
            "access": self._access(user),
            "emergency": emergency.page(
                self.snap.system,
                user,
                names=self.snap.integration_names,
                owners=[a["name"] for a in self.snap.accounts if a["owner"] and a["name"]],
                now=self.now,
                language=self.language,
            ),
        }
        if self.engine is not None:
            book["overview"] = _safe(self.engine.explain_house, book, self.language)
        return Result(
            book,
            self.full,
            self._entity_index(),
            new_baseline,
            chapter_memory,
            since,
            RedactionContext(self.context.secrets, Pseudonymizer(*self.index.persons_and_places())),
            moves,
            rules.moved,
        )

    def _uptime(self) -> float:
        now = self.now if self.now.tzinfo else self.now.astimezone()
        return uptime(self.snap.states, now)

    def _modbus_names(self) -> set[str] | None:
        """Alle Modbus-Verbindungen, oder nichts, wenn die YAML nicht ganz lesbar war."""
        if self.snap.yaml.errors:
            return None
        names = set()
        for _package, part in self.snap.yaml.parts:
            for key, value in part.items():
                if str(key).split(" ", 1)[0] == "modbus":
                    hubs = value if isinstance(value, list) else [value]
                    names |= {
                        str(x.get("name", "modbus_hub")) for x in hubs if isinstance(x, Mapping)
                    }
        return names

    def _origins(self, visible: Mapping[str, Any]) -> dict[str, tuple[str, bool, str]]:
        """Entität → Integration, ob deren Einrichtung läuft, und welche es ist."""
        loaded = {
            e.entry_id: str(getattr(e.state, "value", e.state)) == "loaded"
            for e in self.snap.entries
        }
        titles = {
            e.entry_id: scrub_text(str(e.title or ""), self.context) for e in self.snap.entries
        }
        many = Counter(e.domain for e in self.snap.entries)
        result = {}
        for entity_id in visible:
            entry = self.index.entries.get(entity_id)
            if entry is not None and entry.config_entry_id in loaded:
                setup = titles[entry.config_entry_id] if many[entry.platform] > 1 else ""
                result[entity_id] = (entry.platform, loaded[entry.config_entry_id], setup)
        return result

    def _energy(self) -> list[dict[str, Any]]:
        """Einträge des Energie-Dashboards samt Herkunft jedes Werts."""
        return [
            {
                **source,
                "rows": [
                    {**row, "from": energy.lineage(row["id"], self.graph)}
                    if row["id"] in self.full
                    else row
                    for row in source["rows"]
                ],
            }
            for source in self.energy
        ]

    def _yaml_sections(self) -> list[dict[str, Any]]:
        """Alle Abschnitte der YAML-Konfiguration, auch die ohne eigene Entitäten."""
        rows = []
        for package, part in self.snap.yaml.parts:
            for key, value in part.items():
                name = str(key).split(" ", 1)[0]
                place = ha_internals.node_position(self.snap.config_dir, {key: None})
                rows.append(
                    {
                        "section": scrub_text(name, self.context),
                        "name": self.snap.integration_names.get(name),
                        "package": scrub_text(package, self.context) or None,
                        "file": place[0],
                        "line": place[1],
                        "count": len(value) if isinstance(value, (list, Mapping)) else 0,
                    }
                )
        return rows

    def _access(self, user: Mapping[str, Any]) -> dict[str, Any]:
        """Wo Zugänge zu finden sind. Werte kommen hier nie vor."""
        spots = _safe(access.scan_files, self.snap.config_dir) or {"secrets": [], "plain": []}
        services = _safe(
            access.read_entries, self.snap.entries, self.snap.integration_names, self.context
        )
        return {
            **spots,
            "services": services or [],
            "accounts": self.snap.accounts,
            "own": own_access(user),
        }

    def _entity_index(self) -> list[dict[str, Any]]:
        rows = []
        for entity_id in sorted(self.index.known.entities):
            entry = self.index.entries.get(entity_id)
            device_id = entry.device_id if entry else None
            rows.append(
                {
                    "id": entity_id,
                    "name": self.names[entity_id],
                    "area": self.index.area_of(entity_id),
                    "platform": entry.platform if entry else entity_id.split(".", 1)[0],
                    "device": self.names.get(device_id) if device_id else None,
                    "used_by": len(self.graph.users(entity_id)),
                    "link": object_link("device", device_id, None, None) if device_id else None,
                }
            )
        return rows


_LITE_KEYS = (
    "id",
    "kind",
    "name",
    "uid",
    "area",
    "chapters",
    "state",
    "disabled",
    "last_triggered",
    "source",
    "link",
    "summary",
    "hash",
)


def lite(obj: Mapping[str, Any], mentioned: bool = False) -> dict[str, Any]:
    """Kurzfassung eines Objekts für das Buch; ``mentioned``: steht noch woanders."""
    result = {key: obj[key] for key in _LITE_KEYS}
    if obj.get("missing"):
        result["missing"] = True
    if section := obj.get("section"):
        result["section"] = section
        if (used := len({e["from"] for e in obj["edges_in"]})) or not mentioned:
            result["used"] = used
    return result


def explain_chapters(
    engine: Any,
    chapters: Iterable[dict[str, Any]],
    full: Mapping[str, dict[str, Any]],
    names: Mapping[str, str],
    language: str,
) -> None:
    """Zusammenfassungen der Kapitel aus den Regeln."""
    if engine is None:
        return
    for chapter in chapters:
        result = _safe(engine.explain_chapter, chapter, full, names, language)
        if isinstance(result, Mapping):
            chapter["summary"] = result.get("summary")


def make_reason(
    identifier: str, text: str, source: str, *, stale: bool = False, date: str | None = None
) -> dict[str, Any]:
    """Ein Grund. Ändern kann der Nutzer nur, was er selbst geschrieben hat."""
    return {
        "id": identifier,
        "text": text,
        "source": source,
        "editable": source == "owner",
        "stale": stale,
        "date": date,
    }


def own_access(user: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Vom Nutzer eingetragene Zugänge, nach Namen sortiert."""
    items = [{"id": key, **item} for key, item in (user.get("access") or {}).items()]
    return sorted(items, key=lambda i: str(i["title"]).casefold())


def closed_questions(
    user: Mapping[str, Any],
    objects: Mapping[str, Mapping[str, Any]],
    chapters: Iterable[Mapping[str, Any]],
    language: str,
) -> list[dict[str, Any]]:
    """Mit „weiß nicht“ oder „unwichtig“ beantwortete Fragen, damit man sie wieder öffnen kann."""
    by_uid = {obj["uid"]: (object_id, obj["name"]) for object_id, obj in objects.items()}
    titles = {question_id("chapter", c["id"]): (c["id"], c["title"]) for c in chapters}
    result = []
    for identifier, answer in (user.get("answers") or {}).items():
        if answer["answer"] not in ("unknown", "unimportant") or answer.get("via"):
            continue
        uid = answer.get("uid")
        found = by_uid.get(uid) if uid else titles.get(identifier)
        if found is None:
            continue
        kind = "chapter"
        if uid:
            kind = "ai_guess" if identifier == question_id("ai_guess", uid) else "reason"
        text = {"chapter": "question.chapter", "ai_guess": "question.guess"}.get(kind)
        result.append(
            {
                "id": identifier,
                "object": found[0],
                "text": t(language, text or "question.reason", name=found[1]),
                "kind": kind,
                "guess": answer.get("guess"),
                "answer": answer["answer"],
            }
        )
    return result


def apply_user_texts(full: Mapping[str, dict[str, Any]], user: Mapping[str, Any]) -> None:
    """Notizen und beantwortete Fragen des Nutzers einsetzen, veraltete kennzeichnen."""
    notes = user.get("notes") or {}
    answers: dict[str, list[tuple[str, Mapping[str, Any]]]] = defaultdict(list)
    for identifier, answer in (user.get("answers") or {}).items():
        if answer.get("text") and answer["answer"] in ("text", "confirm"):
            answers[answer.get("uid", "")].append((identifier, answer))
    for obj in full.values():
        obj["notes"] = [
            {
                "id": note["id"],
                "text": note["text"],
                "date": note["date"],
                "hash_at_writing": note["hash"],
                "stale": note["hash"] != obj["hash"],
            }
            for note in notes.get(obj["uid"], ())
        ]
        obj["reasons"] = [r for r in obj["reasons"] if r["source"] != "owner"]
        obj["reasons"][:0] = [
            make_reason(
                identifier,
                answer["text"],
                "owner",
                stale=answer.get("hash") != obj["hash"],
                date=answer["date"],
            )
            for identifier, answer in answers.get(obj["uid"], ())
        ]


def build_questions(
    full: Mapping[str, dict[str, Any]],
    chapters: Iterable[Mapping[str, Any]],
    user: Mapping[str, Any],
    graph: Graph,
    language: str,
) -> list[dict[str, Any]]:
    """Fragen an den Besitzer, die wichtigsten zuerst. Beantwortete kommen nicht wieder."""
    answered = user.get("answers") or {}
    ranked: list[tuple[int, dict[str, Any]]] = []
    for object_id, obj in full.items():
        if obj["kind"] not in ("automation", "script"):
            continue
        human = [r for r in obj["reasons"] if r["source"] != "ai_guess"]
        guess = next((r["text"] for r in obj["reasons"] if r["source"] == "ai_guess"), None)
        if human or obj["notes"]:
            continue
        if question_id("reason", obj["uid"]) in answered:
            continue
        kind = "ai_guess" if guess else "reason"
        identifier = question_id(kind, obj["uid"])
        if identifier in answered:
            continue
        text = "question.guess" if guess else "question.reason"
        weight = len(graph.out.get(object_id, ())) + 3 * len(graph.into.get(object_id, ()))
        ranked.append(
            (
                -weight,
                {
                    "id": identifier,
                    "object": object_id,
                    "text": t(language, text, name=obj["name"]),
                    "kind": kind,
                    "guess": guess,
                },
            )
        )
    ranked.sort(key=lambda item: (item[0], item[1]["object"]))
    questions = [q for _w, q in ranked]
    for chapter in chapters:
        identifier = question_id("chapter", chapter["id"])
        if (
            chapter["suggested_by"] == "rest"
            and len(chapter["objects"]) >= 4
            and identifier not in answered
        ):
            questions.append(
                {
                    "id": identifier,
                    "object": chapter["id"],
                    "text": t(language, "question.chapter", name=chapter["title"]),
                    "kind": "chapter",
                    "guess": None,
                }
            )
    return questions
