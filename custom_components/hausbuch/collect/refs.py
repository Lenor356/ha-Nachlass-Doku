"""Erkennt, was eine Konfiguration auslöst, prüft, liest, schaltet und aufruft.

HAs eigene Verknüpfungen kennen weder direkte Skriptaufrufe noch Entitäten in Templates,
Helfer als Schwellwert, MQTT-Topics, KNX-Adressen oder Modbus-Register. Dieses Modul geht
die Konfiguration selbst durch und weiß an jeder Stelle, ob es sich um Auslöser, Bedingung
oder Aktion handelt.

Grundsatz: Als Entität gilt nur, was die Anlage kennt oder was an einer Stelle steht, an der
nur eine Entität stehen kann. ``light.turn_on`` wird deshalb nie zur Entität.

Einzelne Ideen (Verkettung in Templates erkennen, Zeichenketten in Anführungszeichen als
Kandidaten für fehlende Entitäten) stammen aus:
- dummylabs/thewatchman, utils/parser_core.py – MIT, Copyright (c) 2020 Joakim Sørensen @ludeeus
- layvo-addons, ha_inspektor_beta/usage.py – MIT, Copyright (c) 2026 layvo-addons
Der Code hier ist neu geschrieben.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from datetime import timedelta
import re
from typing import Any

from ..jinja import fixed_variables, outcome, regions, without_comments
from ..models import Known, Missing, Ref, RefResult, Wait
from .redact import REDACTED

ENTITY_RE = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z0-9_]+$")
_UUID_RE = re.compile(r"^[0-9a-f]{32}$")
_TOKEN_RE = re.compile(r"(?<![a-z0-9_])(?=([a-z_][a-z0-9_]*\.[a-z0-9_]+))")
_KNX_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{1,3}$|^\d{1,2}/\d{1,4}$")
_STRING_RE = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"")
_STATES_ATTR_RE = re.compile(r"\bstates\.([a-z_][a-z0-9_]*)\.([a-z0-9_]+)")
_STATES_DOMAIN_RE = re.compile(r"\bstates\.([a-z_][a-z0-9_]*)(?![\w.\[(])")
_ENTITY_FUNCTION_RE = re.compile(
    r"\b(?:states|is_state|is_state_attr|state_attr|has_value|state_translated|closest|distance|"
    r"device_id|area_id|area_name|floor_id|is_hidden_entity|expand)\s*[\[(]\s*(?:\[[^\]]*)?$"
)
_FROM_PLATFORM_RE = re.compile(
    r"\|\s*select\(\s*['\"]in['\"]\s*,\s*integration_entities\(\s*['\"](\w+)['\"]"
)
_FROM_DOMAIN_RE = re.compile(
    r"\|\s*select\(\s*['\"](?:match|search)['\"]\s*,\s*['\"]\^?([a-z_]+)(?:\\*\.|\[\.\])\s*(?:\.\*)?['\"]"
)
# „add_entity_to_area“: Der Bereich ist hier das Ziel der Zuordnung, nicht das Geschaltete.
_ASSIGNS_RE = re.compile(r"_(?:to|from)_(?:area|floor|label|device)$")
_GROUP_FUNCTION_RE = re.compile(r"\b(area_entities|label_entities)\s*\(\s*$")
_PARTIAL_RE = re.compile(r"^([a-z_][a-z0-9_]*)\.([a-z0-9_]*)$")

_ENTITY_KEYS = frozenset(
    {
        "entity",
        "entities",
        "entity_id",
        "entity_ids",
        "camera_image",
        "camera_entity",
        "image_entity",
    }
)
_NO_ENTITY = frozenset({"all", "none", ""})
# Diese Domänen schreiben ins Protokoll oder in die Datenbank, sie schalten nichts.
_ONLY_NOTING = frozenset({"history", "logbook", "logger", "recorder", "system_log"})
_MAX_DYNAMIC = 30
_AROUND = 400
_SCRIPT_VERBS = frozenset({"turn_on", "turn_off", "toggle"})
_ON_VERBS = {
    "turn_on": "on",
    "open_cover": "on",
    "open_valve": "on",
    "unlock": "on",
    "turn_off": "off",
    "close_cover": "off",
    "close_valve": "off",
    "lock": "off",
}
# Bereiche, die in Dashboards nichts mit Entitäten zu tun haben.
_DASHBOARD_ACTIONS = frozenset(
    {"tap_action", "hold_action", "double_tap_action", "icon_tap_action", "icon_hold_action"}
)


def is_template(value: Any) -> bool:
    """Ob der Text Jinja oder ein JavaScript-Template enthält."""
    return isinstance(value, str) and ("{{" in value or "{%" in value or "[[[" in value)


def seconds(value: Any) -> float | None:
    """Feste Dauer in Sekunden, ``None`` bei Template oder unlesbarer Angabe."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, Mapping):
        factors = {"days": 86400, "hours": 3600, "minutes": 60, "seconds": 1, "milliseconds": 0.001}
        total = 0.0
        for key, item in value.items():
            if key not in factors:
                return None
            try:
                total += float(item) * factors[key]
            except TypeError, ValueError:
                return None
        return total
    if isinstance(value, str) and not is_template(value):
        parts = value.strip().split(":")
        try:
            numbers = [float(p) for p in parts]
        except ValueError:
            return None
        if len(numbers) == 1:
            return numbers[0]
        if len(numbers) in (2, 3):
            numbers += [0.0] * (3 - len(numbers))
            return numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
    return None


def split_ids(value: Any) -> list[str]:
    """Entitätsangabe als Liste: Text, kommagetrennt oder (verschachtelte) Liste."""
    if isinstance(value, str):
        if is_template(value):
            return [value]
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, Mapping):
        return split_ids(value.get("entity_id") or value.get("entity"))
    if isinstance(value, (list, tuple, set)):
        return [item for sub in value for item in split_ids(sub)]
    return []


def _first(node: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in node:
            return node[key]
    return None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


class RefCollector:
    """Sammelt die Verknüpfungen eines einzelnen Objekts."""

    def __init__(self, known: Known, owner: str = "") -> None:
        """``owner`` ist die Objekt-ID, sie zählt nicht als Verweis auf sich selbst."""
        self.known = known
        self.owner = owner
        self.result = RefResult()
        self._disabled = False
        # Feste Werte aus ``variables``, damit ``{{ lampe }}`` als Ziel erkennbar ist.
        self.variables: dict[str, Any] = {}

    # ---- Ablage -------------------------------------------------------------------------

    def add(self, to: str, kind: str, where: str, certainty: str = "sure") -> None:
        """Verknüpfung festhalten."""
        self.result.refs.append(Ref(to, kind, where, certainty, self._disabled))

    def miss(self, ref: str, kind: str, where: str, certainty: str = "high") -> None:
        """Fehlendes Ziel festhalten."""
        self.result.missing.append(Missing(ref, kind, where, certainty, self._disabled))

    def entity(self, value: Any, kind: str, where: str, certainty: str = "sure") -> list[str]:
        """Angabe an einer Stelle, an der nur Entitäten stehen können."""
        found: list[str] = []
        for item in split_ids(value):
            if item.lower() in _NO_ENTITY or item == REDACTED:
                continue
            if is_template(item):
                if kind in ("controls", "calls"):
                    found += self.result_of(item, kind, where)
                else:
                    found += self.template(item, kind, where)
                continue
            if _UUID_RE.match(item):
                if (entity_id := self.known.registry_ids.get(item)) is None:
                    self.miss(item, "entity", where)
                    continue
                item = entity_id
            item = item.lower()
            if not ENTITY_RE.match(item):
                continue
            self.add(item, kind, where, certainty)
            found.append(item)
            if item not in self.known.entities:
                self.miss(item, "entity", where)
        return found

    # ---- Templates ----------------------------------------------------------------------

    def result_of(self, text: str, kind: str, where: str, domain: str = "") -> list[str]:
        """Template als Ziel: Nur was es liefert, wird geschaltet, der Rest nur gelesen."""
        found: list[str] = []
        start = len(self.result.refs)
        result = outcome(text, self.variables)
        if result is None:
            self.result.dynamic.append((text[:80], where))
        else:
            exact = result.complete and len(result.entities) == 1
            for entity_id in result.entities:
                if domain and not entity_id.startswith(f"{domain}."):
                    continue
                self.add(entity_id, kind, where, "sure" if exact else "derived")
                found.append(entity_id)
                if entity_id not in self.known.entities:
                    self.miss(entity_id, "entity", where, "medium")
            for prefix in result.prefixes:
                found += self._joined(prefix, False, True, kind, where)
            if not result.complete and not result.prefixes:
                self.result.dynamic.append((text[:80], where))
        targets = {ref.to for ref in self.result.refs[start:]}
        inner = RefCollector(self.known, self.owner)
        inner._disabled = self._disabled
        inner.template(text, "reads", where)
        self.result.refs += [ref for ref in inner.result.refs if ref.to not in targets]
        self.result.missing += [m for m in inner.result.missing if m.ref not in targets]
        return found

    def template(self, text: str, kind: str, where: str) -> list[str]:
        """Entitäten in Jinja- und JavaScript-Templates finden."""
        found: list[str] = []
        for region in regions(without_comments(text))[1::2]:
            for match in _STATES_ATTR_RE.finditer(region):
                entity_id = f"{match.group(1)}.{match.group(2)}"
                rest = region[match.end() : match.end() + _AROUND].lstrip()
                if entity_id in self.known.entities:
                    self.add(entity_id, kind, where)
                    found.append(entity_id)
                elif rest[:1] not in ("~", "(") and match.group(1) in self.known.domains:
                    self.add(entity_id, kind, where, "derived")
                    self.miss(entity_id, "entity", where, "medium")
            for match in _STATES_DOMAIN_RE.finditer(region):
                if match.group(1) in self.known.domains:
                    self.result.dynamic.append((f"{match.group(1)}.*", where))
            for match in _STRING_RE.finditer(region):
                if not match.group(match.lastindex or 0):
                    continue
                found += self._template_string(region, match, kind, where)
        return found

    def _template_string(
        self, region: str, match: re.Match[str], kind: str, where: str
    ) -> list[str]:
        content = match.group(1) if match.group(1) is not None else match.group(2)
        # Nur die nähere Umgebung, sonst kostet jede Zeichenkette den ganzen Text davor.
        before = region[max(match.start() - _AROUND, 0) : match.start()].rstrip()
        after = region[match.end() : match.end() + _AROUND].lstrip()
        joined_right = (
            after[:1] in ("~", "+")
            or (after[:1] == "%" and after[1:2] != "}")
            or after.startswith(".format")
            or bool(re.match(r"\|\s*format\b", after))
        )
        joined_left = before[-1:] in ("~", "+")
        if joined_left or joined_right:
            return self._joined(content, joined_left, joined_right, kind, where)
        if group := _GROUP_FUNCTION_RE.search(before):
            # Anders als ein Ziel „Label“ liefert label_entities() nur direkt Gekennzeichnetes.
            pool = self.known.areas if group.group(1) == "area_entities" else self.known.labelled
            members = self._narrowed(sorted(pool.get(content, ())), region[match.end() :][:_AROUND])
            for entity_id in members:
                self.add(entity_id, kind, where, "derived")
            return members
        parts = [p.strip() for p in content.split(",")] if "," in content else [content]
        found: list[str] = []
        for part in parts:
            if not ENTITY_RE.match(part):
                continue
            if part in self.known.entities:
                self.add(part, kind, where)
                found.append(part)
            elif _ENTITY_FUNCTION_RE.search(before) and part.split(".", 1)[0] not in (
                "trigger",
                "this",
                "value_json",
            ):
                self.add(part, kind, where, "derived")
                self.miss(part, "entity", where, "medium")
        return found

    def _direct(self, key: str, value: str) -> set[str]:
        return self.known.labelled.get(value, set()) if key == "label_id" else set()

    def _narrowed(self, members: list[str], after: str) -> list[str]:
        """Einschränkungen gleich hinter ``label_entities('x')`` beachten."""
        for text in _FROM_PLATFORM_RE.findall(after):
            members = [e for e in members if self.known.platforms.get(e) == text]
        for text in _FROM_DOMAIN_RE.findall(after):
            members = [e for e in members if e.startswith(f"{text}.")]
        return members

    def _joined(self, content: str, left: bool, right: bool, kind: str, where: str) -> list[str]:
        """Zusammengesetzte Namen: ``'sensor.fenster_' ~ raum``."""
        # %s und {} von Formatierungen abschneiden
        content = re.split(r"%[sd]|\{", content, maxsplit=1)[0]
        if right and (match := _PARTIAL_RE.match(content)):
            domain, name = match.groups()
            if domain not in self.known.domains:
                return []
            self.result.dynamic.append((f"{content}…", where))
            if not name:
                return []
            matches = sorted(self.known.matching(content))
            if len(matches) <= _MAX_DYNAMIC:
                for entity_id in matches:
                    self.add(entity_id, kind, where, "dynamic")
                return matches
        elif left and not right and ENTITY_RE.match(content) and content in self.known.entities:
            self.add(content, kind, where, "dynamic")
            return [content]
        return []

    def values(self, node: Any, kind: str, where: str, exact: str | None = None) -> None:
        """Beliebige Daten durchgehen: Templates immer, genaue Entitäts-IDs als ``exact``."""
        if isinstance(node, Mapping):
            for key, value in node.items():
                if key in ("entity_id", "entity_ids") and exact:
                    self.entity(value, exact, where)
                else:
                    self.values(value, kind, where, exact)
        elif isinstance(node, (list, tuple)):
            for value in node:
                self.values(value, kind, where, exact)
        elif isinstance(node, str):
            if is_template(node):
                self.template(node, kind, where)
                return
            if "." not in node:
                return
            for part in split_ids(node) if len(node) < 2000 else ():
                if part in self.known.entities:
                    self.add(part, exact or kind, where, "derived")
            self.mention(node)

    def mention(self, text: str) -> None:
        """Bekannte Entitäten irgendwo in einem Text: gelten nur als „wird erwähnt“."""
        for match in _TOKEN_RE.finditer(text):
            if match.group(1) in self.known.entities:
                self.result.mentions.add(match.group(1))

    # ---- Ziele --------------------------------------------------------------------------

    def target(self, node: Any, kind: str, where: str, domain: str = "") -> list[str]:
        """Ziel aus Entitäten, Geräten, Bereichen, Etagen und Labels auflösen."""
        if isinstance(node, str):
            return self.entity(node, kind, where)
        if not isinstance(node, Mapping):
            return []
        found = self.entity(node.get("entity_id"), kind, where) if node.get("entity_id") else []
        if domain not in ("", "homeassistant") and "all" in split_ids(node.get("entity_id")):
            # „light.turn_off: all“ trifft jede Lampe.
            everything = sorted(e for e in self.known.entities if e.startswith(f"{domain}."))
            for entity_id in everything:
                self.add(entity_id, kind, where, "derived")
            found += everything
            self.result.dynamic.append((f"{domain}.*", where))
        for device_id in _as_list(node.get("device_id")):
            self.device(device_id, kind, where)
        for key, pool in (
            ("area_id", self.known.areas),
            ("floor_id", self.known.floors),
            ("label_id", self.known.labels),
        ):
            for value in _as_list(node.get(key)):
                if isinstance(value, str) and "," in value and not is_template(value):
                    found += self.target({key: split_ids(value)}, kind, where, domain)
                    continue
                if not isinstance(value, str) or value.lower() in _NO_ENTITY:
                    continue
                if is_template(value):
                    self.template(value, "reads", where)
                    self.result.dynamic.append((key, where))
                    continue
                if value not in pool:
                    self.miss(value, key.removesuffix("_id"), where)
                    continue
                for entity_id in sorted(
                    pool[value] - (self.known.skipped - self._direct(key, value))
                ):
                    entity_domain = entity_id.split(".", 1)[0]
                    if domain in ("", "homeassistant") or entity_domain == domain:
                        self.add(entity_id, kind, where, "derived")
                        found.append(entity_id)
        return found

    def device(self, device_id: Any, kind: str, where: str) -> None:
        """Verweis auf ein Gerät."""
        if not isinstance(device_id, str) or device_id.lower() in _NO_ENTITY:
            return
        if is_template(device_id):
            self.template(device_id, "reads", where)
            return
        self.add(f"device:{device_id}", kind, where)
        if device_id not in self.known.devices:
            self.miss(device_id, "device", where)

    def external(self, art: str, value: Any, kind: str, where: str) -> None:
        """Ziel außerhalb von HA. Zusammengesetzte Adressen werden als dynamisch vermerkt."""
        for item in _as_list(value):
            if isinstance(item, Mapping) or item is None or item == "":
                continue
            if is_template(item):
                self.template(str(item), "reads", where)
                self.result.dynamic.append((f"{art}: {str(item)[:80]}", where))
                continue
            text = str(item)
            self.add(f"ext:{art}:{self.owner if text == REDACTED else text}", kind, where)

    # ---- Auslöser -----------------------------------------------------------------------

    def triggers(self, node: Any, base: str = "triggers", *, waiting: bool = False) -> None:
        """Auslöser lesen, alte (``platform``) und neue Schreibweise."""
        for index, item in enumerate(_as_list(node)):
            if isinstance(item, Mapping):
                with_disabled = self._disabled
                self._disabled = with_disabled or item.get("enabled") is False
                self._trigger(item, f"{base}[{index}]", waiting)
                self._disabled = with_disabled

    def _trigger(self, node: Mapping[str, Any], where: str, waiting: bool) -> None:
        nested = node.get("triggers")
        if isinstance(nested, (list, tuple, Mapping)):
            self.triggers(nested, f"{where}.triggers", waiting=waiting)
            return
        kind = "checks" if waiting else "triggers"
        platform = str(_first(node, "trigger", "platform") or "")
        handled = {"trigger", "platform", "id", "alias", "enabled", "variables", "note"}
        found: list[str] = []
        for key in ("entity_id", "target", "device_id", "zone", "above", "below", "for", "at"):
            if key not in node:
                continue
            handled.add(key)
            value = node[key]
            if key == "entity_id":
                found += self.entity(value, kind, where)
            elif key == "target":
                found += self.target(value, kind, where)
            elif key == "device_id":
                self.device(value, kind, where)
            elif key == "zone":
                self.entity(value, "checks", where)
            elif key in ("above", "below"):
                self._threshold(value, where)
            elif key == "for":
                self._for(value, where)
            elif key == "at":
                for moment in _as_list(value):
                    text = moment.get("entity_id") if isinstance(moment, Mapping) else moment
                    if isinstance(text, str) and (is_template(text) or ENTITY_RE.match(text)):
                        found += self.entity(text, kind, where)
                    elif not self._disabled:
                        self.result.trigger_keys.add(f"time:{text}")
        options = node.get("options")
        if isinstance(options, Mapping):
            handled.add("options")
            for key, value in options.items():
                if key == "for":
                    self._for(value, where)
                elif key in ("above", "below"):
                    self._threshold(value, where)
                else:
                    self.values(value, "reads", where)
        if platform == "event":
            handled.add("event_type")
            for event in _as_list(node.get("event_type")):
                self.external("event", event, kind, where)
            data = node.get("event_data")
            if isinstance(data, Mapping):
                self._knx(data.get("destination"), kind, where)
        elif platform == "mqtt":
            handled |= {"topic", "payload"}
            self.external("mqtt", node.get("topic"), kind, where)
            self.values(node.get("payload"), "reads", where)
        elif platform == "webhook":
            handled.add("webhook_id")
            self.add(f"ext:webhook:{self.owner}", kind, where)
        elif platform == "tag":
            handled.add("tag_id")
            self.external("tag", node.get("tag_id"), kind, where)
        elif platform == "conversation":
            handled.add("command")
            self.result.commands += [str(c) for c in _as_list(node.get("command"))]
        elif platform == "knx.telegram":
            handled |= {"destination", "source"}
            self._knx(node.get("destination"), kind, where)
        elif platform == "sun":
            if "sun.sun" in self.known.entities:
                self.add("sun.sun", kind, where)
        elif platform == "homeassistant":
            if node.get("event") == "start" and not self._disabled:
                self.result.has_start_trigger = True
        elif platform == "template":
            handled.add("value_template")
            if isinstance(node.get("value_template"), str):
                found += self.template(node["value_template"], kind, where)
        for key, value in node.items():
            if key not in handled:
                self.values(value, "reads", where, kind)
        if not self._disabled and not waiting:
            to = node.get("to", "*")
            for entity_id in found:
                for state in _as_list(to) or ["*"]:
                    self.result.trigger_keys.add(f"{platform}:{entity_id}:{state}")

    def _threshold(self, value: Any, where: str) -> None:
        """Schwellwert: Zahl, Helfer oder Template."""
        if isinstance(value, Mapping):
            value = value.get("entity") or value.get("entity_id")
        if isinstance(value, str) and (is_template(value) or ENTITY_RE.match(value)):
            self.entity(value, "reads", where)

    def _for(self, value: Any, where: str) -> None:
        self.values(value, "reads", where)
        if (duration := seconds(value)) and not self._disabled:
            self.result.waits.append(Wait("for", duration, where))

    def _knx(self, value: Any, kind: str, where: str) -> None:
        for item in _as_list(value):
            if isinstance(item, str) and (_KNX_RE.match(item) or is_template(item)):
                self.external("knx", item, kind, where)

    # ---- Bedingungen --------------------------------------------------------------------

    def conditions(self, node: Any, base: str = "conditions") -> None:
        """Bedingungen lesen, auch verschachtelt und als Template-Kurzform."""
        for index, item in enumerate(_as_list(node)):
            self.condition(item, f"{base}[{index}]")

    def condition(self, node: Any, where: str) -> None:
        """Eine einzelne Bedingung."""
        if isinstance(node, str):
            self.template(node, "checks", where)
            return
        if not isinstance(node, Mapping):
            return
        before = self._disabled
        self._disabled = before or node.get("enabled") is False
        for key in ("and", "or", "not"):
            if key in node:
                self.conditions(node[key], f"{where}.{key}")
        if "conditions" in node:
            self.conditions(node["conditions"], f"{where}.conditions")
        for key, value in node.items():
            if key in ("condition", "alias", "enabled", "id", "note", "and", "or", "not"):
                continue
            if key == "conditions":
                continue
            if key == "entity_id":
                self.entity(value, "checks", where)
            elif key == "target":
                self.target(value, "checks", where)
            elif key == "device_id":
                self.device(value, "checks", where)
            elif key == "zone":
                self.entity(value, "checks", where)
            elif key in ("above", "below"):
                self._threshold(value, where)
            elif key in ("after", "before", "state"):
                for item in _as_list(value):
                    if isinstance(item, str) and (is_template(item) or ENTITY_RE.match(item)):
                        if is_template(item) or item in self.known.entities:
                            self.entity(item, "reads", where)
            elif key == "for":
                self.values(value, "reads", where)
            else:
                self.values(value, "checks" if key == "value_template" else "reads", where)
        self._disabled = before

    # ---- Aktionen -----------------------------------------------------------------------

    def actions(self, node: Any, base: str = "actions") -> None:
        """Ablauf lesen."""
        for index, item in enumerate(_as_list(node)):
            self.action(item, f"{base}[{index}]")

    def action(self, node: Any, where: str) -> None:
        """Einen Schritt samt Verzweigungen lesen."""
        if isinstance(node, str):
            self.condition(node, where)
            return
        if not isinstance(node, Mapping):
            return
        before = self._disabled
        self._disabled = before or node.get("enabled") is False
        self._action(node, where)
        self._disabled = before

    def _action(self, node: Mapping[str, Any], where: str) -> None:
        if (service := _first(node, "action", "service", "service_template")) is not None:
            if isinstance(service, str):
                self._service(service, node, where)
                return
        if "scene" in node:
            for entity_id in self.entity(node["scene"], "calls", where):
                self.result.switches.add((entity_id, "on"))
            return
        if "event" in node:
            self.external("event", node["event"], "calls", where)
            self.values(node.get("event_data"), "reads", where)
            self.values(node.get("event_data_template"), "reads", where)
            return
        if "if" in node:
            self.conditions(node["if"], f"{where}.if")
            self.actions(node.get("then"), f"{where}.then")
            self.actions(node.get("else"), f"{where}.else")
            return
        if "choose" in node:
            for index, option in enumerate(_as_list(node["choose"])):
                if isinstance(option, Mapping):
                    base = f"{where}.choose[{index}]"
                    self.conditions(option.get("conditions"), f"{base}.conditions")
                    self.actions(option.get("sequence"), f"{base}.sequence")
            self.actions(node.get("default"), f"{where}.default")
            return
        if isinstance(repeat := node.get("repeat"), Mapping):
            for key in ("while", "until"):
                if key in repeat:
                    self.conditions(repeat[key], f"{where}.repeat.{key}")
            self.values(repeat.get("count"), "reads", where)
            self.values(repeat.get("for_each"), "reads", where, "controls")
            self.actions(repeat.get("sequence"), f"{where}.repeat.sequence")
            return
        if "parallel" in node:
            for index, branch in enumerate(_as_list(node["parallel"])):
                base = f"{where}.parallel[{index}]"
                if isinstance(branch, Mapping) and "sequence" in branch:
                    self.actions(branch["sequence"], f"{base}.sequence")
                else:
                    self.action(branch, base)
            return
        if "sequence" in node:
            self.actions(node["sequence"], f"{where}.sequence")
            return
        if "delay" in node:
            self.values(node["delay"], "reads", where)
            if (duration := seconds(node["delay"])) and not self._disabled:
                self.result.waits.append(Wait("delay", duration, where))
            return
        if "wait_template" in node or "wait_for_trigger" in node:
            if isinstance(node.get("wait_template"), str):
                self.template(node["wait_template"], "checks", where)
            if "wait_for_trigger" in node:
                self.triggers(node["wait_for_trigger"], f"{where}.wait_for_trigger", waiting=True)
            self.values(node.get("timeout"), "reads", where)
            if (duration := seconds(node.get("timeout"))) and not self._disabled:
                self.result.waits.append(Wait("wait", duration, where))
            return
        if any(key in node for key in ("condition", "and", "or", "not")):
            self.condition(node, where)
            return
        if "device_id" in node:  # Geräteaktion
            self.device(node["device_id"], "controls", where)
            found = self.entity(node["entity_id"], "controls", where) if "entity_id" in node else []
            self._switch(str(node.get("type", "")), found)
            return
        # variables, stop, set_conversation_response und Unbekanntes
        self.values(
            {k: v for k, v in node.items() if k not in ("alias", "enabled", "note")}, "reads", where
        )

    def _switch(self, verb: str, entities: Iterable[str]) -> None:
        if not self._disabled and (state := _ON_VERBS.get(verb)):
            self.result.switches |= {(entity_id, state) for entity_id in entities}

    def _service(self, service: str, node: Mapping[str, Any], where: str) -> None:
        data: dict[str, Any] = {}
        for key in ("data", "service_data", "data_template"):
            if isinstance(node.get(key), Mapping):
                data |= node[key]
            elif isinstance(node.get(key), str):
                self.template(node[key], "reads", where)
        if is_template(service):
            # Dienstnamen wie „light.turn_on“ sind keine Entitäten, Skripte schon.
            found = self.result_of(service, "calls", where, "script")
            if not found:
                self.result.dynamic.append((service[:80], where))
            domain, verb = "", ""
        else:
            service = service.strip().lower()
            domain, _, verb = service.partition(".")
        kind = self._target_kind(domain, verb)
        found = []
        if domain == "script" and verb not in (*_SCRIPT_VERBS, "reload"):
            self.add(service, "calls", where)
            if service not in self.known.entities:
                self.miss(service, "script", where)
        elif domain and self.known.services and service not in self.known.services:
            self.miss(service, "service", where, "medium")
        self._external_service(domain, verb, service, data, where)
        self._remember_created(service, data)
        if _ASSIGNS_RE.search(service):
            node, data = (
                {k: v for k, v in part.items() if k in ("entity_id", "device_id", "target")}
                for part in (node, data)
            )
        for source in (node.get("target"), node, data):
            if isinstance(source, (Mapping, str)):
                found += self.target(_target_only(source), kind, where, domain)
        if verb == "turn_on" and any(
            _is_zero(data.get(key)) for key in ("brightness", "brightness_pct")
        ):
            verb = "turn_off"  # Helligkeit 0 heißt aus
        self._switch(verb, found)
        exact = "controls" if domain and kind == "controls" else "reads"
        for key, value in data.items():
            if key in ("entity_id", "device_id", "area_id", "floor_id", "label_id"):
                continue
            if domain == "scene" and key == "entities" and isinstance(value, Mapping):
                for entity_id in value:
                    self.entity(str(entity_id), "controls", where)
                continue
            only_read = key == "snapshot_entities" or domain == "group"
            strict = "reads" if only_read else exact
            self.values(value, "reads", where, strict if "entit" in str(key) else None)

    def _remember_created(self, service: str, data: Mapping[str, Any]) -> None:
        """``scene.create`` und ``group.set`` legen Entitäten erst beim Laufen an."""
        created = {"scene.create": ("scene", "scene_id"), "group.set": ("group", "object_id")}
        if (names := created.get(service)) is None or self._disabled:
            return
        text = data.get(names[1])
        if not isinstance(text, str):
            return
        # „vorher_{{ raum }}“ wird zu vorher_*; ganz ohne festen Teil sagt der Name nichts.
        parts = regions(text.strip().lower())[::2]
        if any(part.strip() for part in parts):
            pattern = ".*".join(re.escape(part) for part in parts)
            self.result.creates.add(rf"{names[0]}\.{pattern}")

    @staticmethod
    def _target_kind(domain: str, verb: str) -> str:
        if verb.startswith("get_") or verb in ("update_entity", "reload_config_entry"):
            return "reads"
        if domain in _ONLY_NOTING:
            return "reads"
        if (domain == "script" and verb in _SCRIPT_VERBS) or (domain, verb) in (
            ("scene", "turn_on"),
            ("automation", "trigger"),
        ):
            return "calls"
        if verb == "snapshot":
            return "reads"
        return "controls"

    def _external_service(
        self, domain: str, verb: str, service: str, data: Mapping[str, Any], where: str
    ) -> None:
        if domain == "mqtt" and verb == "publish":
            self.external("mqtt", _first(data, "topic", "topic_template"), "controls", where)
        elif domain == "modbus" and verb.startswith("write"):
            unit = _first(data, "slave", "unit", "device_address")
            address = data.get("address")
            hub = data.get("hub", "modbus_hub")
            if is_template(address) or is_template(hub):
                self.external("modbus", address, "controls", where)
            elif address is not None:
                value = f"{hub}/{1 if unit in (None, 0, '') else unit}/{address}"
                self.external("modbus", value, "controls", where)
        elif domain == "knx":
            kind = "reads" if verb == "read" else "controls"
            for item in _as_list(data.get("address")):
                self.external("knx", item, kind, where)
        elif domain == "rest_command":
            self.add(f"ext:http:{service}", "calls", where)
        elif domain == "shell_command":
            self.add(f"ext:shell:{verb}", "calls", where)
        elif domain in ("pyscript", "python_script"):
            if verb != "reload":
                self.add(f"ext:{domain}:{verb}", "calls", where)
        elif domain == "notify" and verb not in ("send_message", "persistent_notification"):
            self.add(f"ext:notify:{verb}", "calls", where)
        elif domain == "hassio" and "addon" in data:
            self.external("addon", data["addon"], "controls", where)


def _is_zero(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip() in ("0", "0.0")
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0


def _target_only(node: Any) -> Any:
    if isinstance(node, str):
        return node
    keys = ("entity_id", "device_id", "area_id", "floor_id", "label_id")
    return {key: node[key] for key in keys if key in node}


# ---- Einstieg für die verschiedenen Objektarten --------------------------------------------


def logic_refs(kind: str, config: Any, known: Known, owner: str = "") -> RefResult:
    """Verknüpfungen einer Automation, eines Skripts oder einer Szene."""
    collector = RefCollector(known, owner)
    if not isinstance(config, Mapping):
        return collector.result
    if kind == "scene":
        entities = config.get("entities")
        for entity_id in entities if isinstance(entities, (Mapping, list)) else ():
            collector.entity(str(entity_id), "controls", "entities")
        return collector.result
    collector.variables = fixed_variables(config)
    if kind == "automation":
        collector.triggers(_first(config, "triggers", "trigger"))
        collector.conditions(_first(config, "conditions", "condition"))
        collector.actions(_first(config, "actions", "action"))
    else:
        collector.actions(config.get("sequence"), "sequence")
    for key in ("variables", "trigger_variables"):
        collector.values(config.get(key), "reads", key)
    if isinstance(blueprint := config.get("use_blueprint"), Mapping):
        # Nicht auflösbar geladen: wenigstens die Eingaben auswerten.
        collector.values(blueprint.get("input"), "reads", "use_blueprint.input")
    return collector.result


def config_refs(config: Any, known: Known, owner: str = "", kind: str = "reads") -> RefResult:
    """Verknüpfungen eines Helfers oder einer in YAML angelegten Entität."""
    collector = RefCollector(known, owner)

    def visit(node: Any, where: str) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                path = f"{where}.{key}" if where else str(key)
                if key in ("triggers", "trigger") and isinstance(value, (list, Mapping)):
                    collector.triggers(value, path)
                elif key in ("conditions", "condition") and isinstance(value, list):
                    collector.conditions(value, path)
                elif (
                    key in ("action", "actions", "sequence")
                    and isinstance(value, list)
                    or (
                        key in ("turn_on", "turn_off", "press", "set_value", "select_option")
                        or str(key).endswith("_action")
                    )
                    and isinstance(value, (list, Mapping))
                ):
                    collector.actions(value, path)
                elif key in ("entity_id", "entities", "source", "source_entity_id", "sensor"):
                    if isinstance(value, (str, list)):
                        collector.entity(
                            [v for v in split_ids(value) if ENTITY_RE.match(v) or _UUID_RE.match(v)]
                            or (value if is_template(value) else []),
                            kind,
                            path,
                        )
                    else:
                        visit(value, path)
                elif str(key).endswith("topic") and isinstance(value, str):
                    collector.external("mqtt", value, kind, path)
                elif isinstance(value, (Mapping, list)):
                    visit(value, path)
                elif isinstance(value, str):
                    if _UUID_RE.match(value) and value in known.registry_ids:
                        collector.add(known.registry_ids[value], kind, path)
                    elif key == "device_id":
                        continue
                    else:
                        collector.values(value, kind, path)
        elif isinstance(node, (list, tuple)):
            for index, value in enumerate(node):
                visit(value, f"{where}[{index}]")
        elif isinstance(node, str):
            if node in known.registry_ids:
                collector.add(known.registry_ids[node], kind, where)
            else:
                collector.values(node, kind, where)

    visit(config, "")
    return collector.result


def knx_addresses(config: Any) -> list[str]:
    """Alle Gruppenadressen in einer KNX-Entität."""
    found: list[str] = []

    def visit(node: Any, key: str) -> None:
        if isinstance(node, Mapping):
            for name, value in node.items():
                visit(value, str(name))
        elif isinstance(node, (list, tuple)):
            for value in node:
                visit(value, key)
        elif isinstance(node, str) and _KNX_RE.match(node) and node not in found:
            found.append(node)

    visit(config, "")
    return found


def dashboard_refs(config: Any, known: Known, owner: str = "") -> tuple[RefResult, dict[str, str]]:
    """Karten eines Dashboards. Zweiter Wert: Stelle → Name der Ansicht."""
    collector = RefCollector(known, owner)
    places: dict[str, str] = {}

    def visit(node: Any, where: str, key: str) -> None:
        if isinstance(node, Mapping):
            is_action = key in _DASHBOARD_ACTIONS
            if is_action:
                kind = str(node.get("action", ""))
                service = _first(node, "perform_action", "service")
                if isinstance(service, str) and kind in ("call-service", "perform-action", ""):
                    collector._service(service, {**node, "service": service}, where)
                    return
            for name, value in node.items():
                if name in ("visibility", "conditions") and isinstance(value, list):
                    for item in value:
                        if isinstance(item, Mapping):
                            collector.condition(
                                {("entity_id" if k == "entity" else k): v for k, v in item.items()},
                                where,
                            )
                elif name in _ENTITY_KEYS:
                    if isinstance(value, str):
                        _dashboard_entity(value, where)
                    elif isinstance(value, list):
                        for item in value:
                            if isinstance(item, str):
                                _dashboard_entity(item, where)
                            else:
                                visit(item, where, str(name))
                    else:
                        visit(value, where, str(name))
                elif isinstance(value, (Mapping, list)):
                    visit(value, where, str(name))
                elif isinstance(value, str):
                    collector.values(value, "shows", where)
        elif isinstance(node, (list, tuple)):
            for value in node:
                visit(value, where, key)
        elif isinstance(node, str):
            collector.values(node, "shows", where)

    def _dashboard_entity(value: str, where: str) -> None:
        if "*" in value or value.startswith("/"):
            collector.result.dynamic.append((value, where))
        elif is_template(value) or ENTITY_RE.match(value):
            collector.entity(value, "shows", where)

    if isinstance(config, Mapping):
        views = config.get("views")
        for index, view in enumerate(_as_list(views)):
            if not isinstance(view, Mapping):
                continue
            where = f"views[{index}]"
            path = view.get("path") or index
            title = view.get("title") or (str(path) if path != index else f"#{index + 1}")
            places[where] = f"{title}\n{path}"
            visit(view, where, "view")
    return collector.result, places


def pyscript_functions(source: str, known: Known) -> list[dict[str, Any]] | None:
    """Funktionen einer pyscript-Datei mit Diensten, Auslösern und benutzten Entitäten.

    Der Code wird nur zerlegt, nie ausgeführt. ``None``: Datei enthält Syntaxfehler.
    """
    try:
        module = ast.parse(source)
    except SyntaxError, ValueError, RecursionError:
        return None
    functions: list[dict[str, Any]] = []
    for node in module.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        collector = RefCollector(known)
        services: list[str] = []
        triggered = False
        for decorator in node.decorator_list:
            call = decorator.func if isinstance(decorator, ast.Call) else decorator
            name = getattr(call, "id", "")
            texts = [
                a.value
                for a in getattr(decorator, "args", [])
                if isinstance(a, ast.Constant) and isinstance(a.value, str)
            ]
            if name == "service":
                services += [t.removeprefix("pyscript.") for t in texts] or [node.name]
            elif name.endswith("_trigger"):
                triggered = True
            for text in texts if name in ("state_trigger", "state_active") else ():
                for match in _TOKEN_RE.finditer(text):
                    if match.group(1) in known.entities:
                        kind = "triggers" if name == "state_trigger" else "checks"
                        collector.add(match.group(1), kind, f"line {node.lineno}")
        for part in node.body:
            for item in ast.walk(part):
                entity_id = None
                if isinstance(item, ast.Constant) and isinstance(item.value, str):
                    entity_id = item.value
                elif isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name):
                    entity_id = f"{item.value.id}.{item.attr}"
                if entity_id in known.entities:
                    collector.add(str(entity_id), "reads", f"line {item.lineno}", "derived")
        functions.append(
            {
                "name": node.name,
                "line": node.lineno,
                "services": services,
                "triggered": triggered,
                "doc": ast.get_docstring(node),
                "result": collector.result,
            }
        )
    return functions
