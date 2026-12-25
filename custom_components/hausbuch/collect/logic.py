"""Automationen, Skripte, Szenen und Helfer samt Fundort, Kommentaren und Schwärzung."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
import re
from typing import Any

from ..const import HELPER_DOMAINS, STORAGE_HELPERS
from ..models import Definition, LogicItem, Snapshot
from . import ha_internals
from .redact import (
    RedactionContext,
    SecretMarker,
    apply_markers,
    marked_values,
    redact,
    scrub_text,
    sensitive_inputs,
)
from .registries import Index

# Abschnitte in modbus:, die nicht nach der Entitätsdomäne heißen.
_PLURALS = {
    "binary_sensors": "binary_sensor",
    "climates": "climate",
    "covers": "cover",
    "fans": "fan",
    "lights": "light",
    "sensors": "sensor",
    "switches": "switch",
}
# Hier stehen Entitäten nur zum Filtern oder Umbenennen, das ist keine Verwendung.
_IGNORED_SECTIONS = frozenset({"recorder", "logbook", "history", "logger", "homeassistant"})
_HANDLED_SECTIONS = frozenset({"automation", "script", "scene"})
_UI_FILES = frozenset({"automations.yaml", "scripts.yaml", "scenes.yaml"})


def match_section(key: str, name: str) -> bool:
    """``automation manuell:`` gehört zu ``automation:``."""
    return key == name or key.startswith(f"{name} ")


class DefinitionIndex:
    """Durchsucht die zweite YAML-Ladung nach Definitionen."""

    def __init__(self, snap: Snapshot, index: Index) -> None:
        """Alle Abschnitte einmal durchgehen."""
        self.snap = snap
        self.index = index
        self.by_position: dict[tuple[str, int], list[Any]] = {}
        self.by_id: dict[tuple[str, str], Definition] = {}
        self.scenes: list[Definition] = []
        self.helpers: dict[str, Definition] = {}
        self.entities: dict[str, Definition] = {}
        self.external: dict[str, Definition] = {}
        self.intents: dict[str, Definition] = {}
        self.leftovers: list[tuple[str, Any]] = []
        self.unnamed: dict[tuple[str, str, str], list[Definition]] = {}
        self.unclear: dict[str, list[Definition]] = {}
        for package, part in snap.yaml.parts:
            for key, value in part.items():
                self._section(package, str(key).split(" ", 1)[0], value)
        self._by_name()

    def _by_name(self) -> None:
        """Definitionen ohne ``unique_id``: Solche Entitäten stehen nie in der Registrierung."""
        rivals: dict[tuple[str, str], list[Definition]] = {}
        for (domain, _platform, name), found in self.unnamed.items():
            rivals.setdefault((domain, name), []).extend(found)
        for (domain, platform, name), found in self.unnamed.items():
            free = self.index.unregistered(domain, name)
            free = [x for x in free if x not in self.entities]
            if not free:  # KNX & Co. vergeben die Kennung selbst
                named = self.index.resolve(domain, platform, None, name)
                free = [named] if named and named not in self.entities else []
            if len(found) == 1 and len(free) == 1:
                self.entities[free[0]] = found[0]
            elif len(both := rivals[domain, name]) > 1:
                for entity_id in free:
                    self.unclear[entity_id] = both

    def _position(self, node: Any) -> tuple[str | None, int | None]:
        return ha_internals.node_position(self.snap.config_dir, node)

    def _definition(self, key: Any, node: Any, section: str) -> Definition:
        file, line = self._position({key: None}) if key is not None else (None, None)
        if file is None:
            file, line = self._position(node)
        return Definition(node, file, line, section)

    def _section(self, package: str, section: str, value: Any) -> None:
        if section in _IGNORED_SECTIONS or value is None:
            return
        if section == "automation":
            for item in value if isinstance(value, list) else (value,):
                self._remember(item)
                if isinstance(item, Mapping) and item.get("id") is not None:
                    definition = self._definition(None, item, section)
                    self.by_id[(section, str(item["id"]))] = definition
        elif section == "script" and isinstance(value, Mapping):
            for key, item in value.items():
                self._remember(item)
                self.by_id[(section, str(key))] = self._definition(None, item, section)
        elif section == "scene":
            for item in value if isinstance(value, list) else (value,):
                if isinstance(item, Mapping) and isinstance(item.get("entities"), (Mapping, list)):
                    self.scenes.append(self._definition(None, item, section))
        elif section in HELPER_DOMAINS and isinstance(value, Mapping):
            for key, item in value.items():
                self.helpers[f"{section}.{key}"] = self._definition(key, item or {}, section)
        elif section in ("rest_command", "shell_command") and isinstance(value, Mapping):
            for key, item in value.items():
                target = (
                    f"ext:http:rest_command.{key}"
                    if section == "rest_command"
                    else (f"ext:shell:{key}")
                )
                config = item if isinstance(item, Mapping) else {"command": item}
                definition = self._definition(key, config, section)
                self.external[target] = definition
        elif section == "intent_script" and isinstance(value, Mapping):
            for key, item in value.items():
                self.intents[str(key)] = self._definition(key, item, section)
        else:
            found = False
            for entity_id, definition in self._entities(section, value):
                if isinstance(entity_id, tuple):
                    self.unnamed.setdefault(entity_id, []).append(definition)
                else:
                    self.entities.setdefault(entity_id, definition)
                found = True
            if not found or section not in ("template", "mqtt", "modbus", "knx"):
                self.leftovers.append((f"{package}:{section}" if package else section, value))

    def _remember(self, item: Any) -> None:
        # Jede Schlüsselzeile merken: HA kann die Reihenfolge der Schlüssel geändert haben.
        if not isinstance(item, Mapping):
            return
        for path, line in dict.fromkeys(ha_internals.positions(item)):
            file = ha_internals.relative_path(self.snap.config_dir, path)
            if line is not None:
                # Über einen YAML-Anker können sich mehrere Einträge eine Zeile teilen.
                self.by_position.setdefault((file, line), []).append(item)

    def written(self, item: LogicItem) -> Any:
        """Die zweite Ladung derselben Automation oder desselben Skripts."""
        config = item.config if isinstance(item.config, Mapping) else {}
        inputs = item.inputs if isinstance(item.inputs, Mapping) else {}
        found = self.by_position.get((item.file or "", item.line or 0)) or []
        if len(found) > 1:
            for key in ("id", "alias"):
                wanted = inputs.get(key, config.get(key))
                same = [f for f in found if wanted is not None and f.get(key) == wanted]
                if len(same) == 1:
                    return same[0]
        if len(found) != 1 and item.unique_id is not None:
            if definition := self.by_id.get((item.kind, str(item.unique_id))):
                return definition.config
        return found[0] if found else None

    def _entities(self, section: str, value: Any) -> Iterator[tuple[str, Definition]]:
        """Entitäten in ``template:``, ``mqtt:``, ``modbus:``, ``sensor:`` und so weiter."""
        domains = self.index.known.domains

        def visit(
            node: Any, domain: str | None, platform: str, prefix: Any, context: Mapping[str, Any]
        ) -> Iterator[tuple[str, Definition]]:
            if isinstance(node, list):
                for item in node:
                    yield from visit(item, domain, platform, prefix, context)
                return
            if not isinstance(node, Mapping):
                return
            platform = str(node.get("platform") or platform)
            if domain is not None and ("name" in node or "unique_id" in node):
                unique = node.get("unique_id")
                if unique is not None and prefix is not None:
                    unique = f"{prefix}-{unique}"
                name = node.get("name")
                entity_id = (
                    self.index.resolve(domain, platform, unique, name)
                    if unique is not None
                    else (domain, platform, name)
                    if isinstance(name, str) and name and "{" not in name
                    else None
                )
                if entity_id:
                    config = {**context, **node}
                    file, line = self._position(node)
                    yield entity_id, Definition(config, file, line, section)
                return
            here = node.get("unique_id") if section == "template" and domain is None else None
            shared = {
                k: node[k]
                for k in ("trigger", "triggers", "condition", "conditions", "action", "actions")
                if section == "template" and k in node
            }
            if section == "modbus" and domain is None and isinstance(node.get("name"), str):
                shared["hub"] = node["name"]
            for key, item in node.items():
                name = str(key)
                next_domain = _PLURALS.get(name, name)
                if name == platform or name in shared:
                    continue
                if next_domain in domains and isinstance(item, (list, Mapping)):
                    if domain == next_domain and isinstance(item, Mapping):
                        # Alte Schreibweise: sensor → platform: template → sensors: {name: {…}}
                        for object_id, conf in item.items():
                            entity_id = f"{domain}.{object_id}"
                            if entity_id in self.index.known.entities and isinstance(conf, Mapping):
                                file, line = self._position({object_id: None})
                                yield entity_id, Definition(conf, file, line, section)
                    else:
                        yield from visit(item, next_domain, platform, here, shared)
                elif isinstance(item, list) and domain is None:
                    yield from visit(item, None, platform, here, shared)

        start = section if section in domains else None
        yield from visit(value, start, section, None, {})
        if section in ("utility_meter", "alert", "counter") and isinstance(value, Mapping):
            for key, item in value.items():
                entity_id = f"{'alert' if section == 'alert' else 'sensor'}.{key}"
                tariffs = item.get("tariffs") if isinstance(item, Mapping) else None
                names = [entity_id, *(f"sensor.{key}_{x}" for x in tariffs or ())]
                if tariffs:
                    names.append(f"select.{key}")
                for name in names:
                    if name in self.index.known.entities:
                        file, line = self._position({key: None})
                        yield name, Definition(item or {}, file, line, section)


def redacted_config(
    item: LogicItem, definitions: DefinitionIndex, context: RedactionContext
) -> tuple[Any, Any]:
    """Konfiguration und Blueprint-Eingaben ohne Geheimnisse."""
    raw = item.config
    marked = definitions.written(item)
    inputs = item.inputs if isinstance(item.inputs, Mapping) else None
    # Eine Vorlage setzt die Eingabe „pin“ an einer Stelle ein, die ganz anders heißen kann.
    secret_inputs = sensitive_inputs(inputs)
    if marked is None:
        local = context.with_local(secret_inputs)
        return redact(raw, context=local), redact(inputs, context=context)
    if inputs is None and not item.blueprint:
        return redact(apply_markers(raw, marked), context=context), None
    # Blueprint: Die Geheimnisse stehen in den Eingaben und wandern von dort irgendwohin.
    source = inputs if inputs is not None else marked
    local = context.with_local([*marked_values(source, marked), *secret_inputs])
    safe_inputs = redact(apply_markers(source, marked), context=context)
    if isinstance(safe_inputs, Mapping) and isinstance(
        block := safe_inputs.get("use_blueprint"), dict
    ):
        safe_inputs = block.get("input")
    return redact(raw, context=local), safe_inputs


def switched_off(index: Index, definitions: DefinitionIndex, loaded: set[str]) -> list[LogicItem]:
    """In der Entitätsliste deaktivierte Abläufe: HA lädt sie nicht, die Datei kennt sie noch."""
    items: list[LogicItem] = []
    for entity_id, entry in index.entries.items():
        domain = entity_id.split(".", 1)[0]
        if domain not in ("automation", "script") or entity_id in loaded or not entry.disabled_by:
            continue
        definition = definitions.by_id.get((domain, str(entry.unique_id)))
        if definition is None or not isinstance(definition.config, Mapping):
            continue
        items.append(
            LogicItem(
                entity_id,
                domain,
                str(definition.config.get("alias") or index.name_of(entity_id)),
                str(entry.unique_id),
                definition.config,
                file=definition.file,
                line=definition.line,
            )
        )
    return items


def scenes(snap: Snapshot, index: Index, definitions: DefinitionIndex) -> list[LogicItem]:
    """Szenen aus YAML und von Integrationen."""
    items: list[LogicItem] = []
    seen: set[str] = set()
    live = snap.storage.get("scenes") or {}
    by_id = {str(v["id"]): k for k, v in live.items() if v.get("id") is not None}
    by_name = {str(v["name"]): k for k, v in live.items()}
    for definition in definitions.scenes:
        conf = definition.config
        entity_id = (
            by_id.get(str(conf.get("id")))
            or index.resolve("scene", "homeassistant", conf.get("id"), conf.get("name"))
            or by_name.get(str(conf.get("name")))
        )
        if entity_id is None or entity_id in seen:
            continue
        seen.add(entity_id)
        unique = conf.get("id")
        items.append(
            LogicItem(
                entity_id,
                "scene",
                index.name_of(entity_id),
                None if unique is None else str(unique),
                conf,
                file=definition.file,
                line=definition.line,
            )
        )
    for entity_id, conf in live.items():
        if entity_id not in seen:
            seen.add(entity_id)
            items.append(LogicItem(entity_id, "scene", conf["name"], conf["id"], conf))
    for entity_id in index.states:
        if entity_id.startswith("scene.") and entity_id not in seen:
            items.append(LogicItem(entity_id, "scene", index.name_of(entity_id), None, None))
    return items


def helpers(
    snap: Snapshot, index: Index, definitions: DefinitionIndex
) -> dict[str, tuple[Definition, str]]:
    """Alle Helfer: Entität → (Definition, Herkunft ``ui`` oder ``yaml``)."""
    result: dict[str, tuple[Definition, str]] = {}
    for domain in STORAGE_HELPERS:
        data = snap.storage.get(domain)
        for item in (data or {}).get("items", ()) if isinstance(data, Mapping) else ():
            if not isinstance(item, Mapping):
                continue
            entity_id = index.by_unique.get((domain, domain, str(item.get("id"))))
            if entity_id:
                config = {k: v for k, v in item.items() if k != "id"}
                result[entity_id] = (Definition(config, section=domain), "ui")
    for entity_id, definition in definitions.helpers.items():
        found = entity_id
        if entity_id not in index.known.entities:
            domain, key = entity_id.split(".", 1)
            found = index.by_unique.get((domain, domain, key), "")
        if found:
            result[found] = (definition, "yaml")
    for entry in snap.entries:
        if entry.domain not in snap.helper_domains:
            continue
        # Nur die Optionen, nie entry.data (dort liegen bei anderen Integrationen Zugangsdaten).
        for entity_id in index.by_entry.get(entry.entry_id, ()):
            result[entity_id] = (Definition(dict(entry.options), section=entry.domain), "ui")
    for entity_id in index.known.entities:
        if entity_id.split(".", 1)[0] in HELPER_DOMAINS and entity_id not in result:
            entry = index.entries.get(entity_id)
            if entry is None or entry.platform in HELPER_DOMAINS:
                result[entity_id] = (Definition({}, section=entity_id.split(".", 1)[0]), "ui")
    return result


def helper_context(entity_id: str, config: Any) -> Any:
    """Entität mitgeben, damit die Schwärzung etwa ``input_text.tuercode`` erkennt."""
    if isinstance(config, Mapping):
        return {**config, "entity_id": config.get("entity_id", entity_id)}
    return config


# ---- Kommentare und Notizen ----------------------------------------------------------------

_CODE_LIKE = re.compile(
    r"^-?\s*[\w\"'.]+\s*:(?:\s|$)|^-\s+\S+$|^[\[{]|^\{[%{#]|^[\"']?[\w.]+[\"']?\s*:\s*[\[{\"'!]"
)
_BANNER = re.compile(r"^[\s#=\-_*~+.]*$")


def _comment_text(line: str) -> str | None:
    text = line.strip().lstrip("#").strip().strip("#=*~- ").strip()
    if not text or _BANNER.match(text) or _CODE_LIKE.match(text):
        return None
    if len(text.split()) < 2 or not re.search(r"[A-Za-zÄÖÜäöüß]{3}", text):
        return None
    return text


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def comments_for(lines: list[str], line: int, context: RedactionContext) -> list[str]:
    """Kommentare direkt über und innerhalb einer Definition, auskommentierter Code zählt nicht."""
    start = line - 1
    if not 0 <= start < len(lines):
        return []
    # Bei Listeneinträgen kann der erste Schlüssel unter dem Strich stehen.
    if not lines[start].lstrip().startswith("-"):
        for candidate in range(start - 1, max(start - 4, -1), -1):
            text = lines[candidate].strip()
            if text == "-":
                start = candidate
            if text and not text.startswith("#"):
                break
    above: list[str] = []
    position = start - 1
    while position >= 0 and lines[position].lstrip().startswith("#"):
        above.insert(0, lines[position])
        position -= 1
    blocks: list[list[str]] = [[]]

    def push(raw: str | None) -> None:
        text = _comment_text(raw) if raw is not None else None
        if text:
            blocks[-1].append(text)
        elif blocks[-1]:
            blocks.append([])

    for raw in above:
        push(raw)
    push(None)
    base = _indent(lines[start])
    waiting: list[str] = []
    for raw in lines[start : start + 1500]:
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            waiting.append(raw)
            continue
        if raw is not lines[start] and _indent(raw) <= base:
            break
        for item in waiting:
            push(item)
        waiting = []
        push(None)
        if (match := re.search(r"\s#\s(.+)$", raw)) and raw[: match.start()].count('"') % 2 == 0:
            if raw[: match.start()].count("'") % 2 == 0 and "{" not in raw:
                push(match.group(1))
                push(None)
    found: list[str] = []
    for block in blocks:
        text = scrub_text(" ".join(block), context)
        if text and text not in found:
            found.append(text)
    return found[:20]


def step_notes(node: Any) -> Iterator[str]:
    """Notizen an einzelnen Schritten (Feld ``note`` im Automationseditor)."""
    if isinstance(node, Mapping):
        note = node.get("note")
        if isinstance(note, str) and note.strip() and not isinstance(note, SecretMarker):
            yield note.strip()
        for key, value in node.items():
            if key not in ("data", "service_data", "variables"):
                yield from step_notes(value)
    elif isinstance(node, list):
        for value in node:
            yield from step_notes(value)


def source_type(file: str | None, blueprint: str | None, has_config: bool) -> str:
    """Art der Quelle für die Anzeige."""
    if blueprint:
        return "blueprint"
    if file is None:
        return "ui" if has_config else "integration"
    return "ui" if file in _UI_FILES else "yaml"


def package_name(file: str | None) -> str | None:
    """Name der Paketdatei, falls die Definition aus einem Paket stammt."""
    if not file or file in _UI_FILES or file == "configuration.yaml":
        return None
    parts = file.replace("\\", "/").split("/")
    if len(parts) < 2 or "packages" not in parts[:-1]:
        return None
    return re.sub(r"\.ya?ml$", "", parts[-1])
