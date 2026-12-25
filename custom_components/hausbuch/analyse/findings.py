"""Auffälligkeiten mit ehrlicher Sicherheit. Es wird nie zum Löschen geraten."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime
import re
from typing import Any

from ..collect.refs import seconds
from ..const import LONG_WAIT_SECONDS
from ..models import RefResult, stable_id
from .graph import Graph
from .i18n import t

_MAX_USERS = 5
_MIN_GROUP = 3
_MAX_DETAILS = 12
_SEVERITY = {"warning": 0, "hint": 1, "info": 2}
_CERTAINTY = {"high": 0, "medium": 1, "low": 2}


def _duration(language: str, value: float) -> str:
    if value >= 7200:
        return t(language, "duration.hours", value=f"{value / 3600:g}"[:6])
    return t(language, "duration.minutes", value=f"{value / 60:g}"[:6])


# So lange nach dem Start (Sekunden) gilt „nicht verfügbar“ noch nicht als Befund.
_SETTLED = 890


def _modbus_hubs(node: Any) -> set[str]:
    """Fest eingetragene Verbindungen aller Modbus-Aufrufe eines Ablaufs."""
    if isinstance(node, list):
        return {hub for item in node for hub in _modbus_hubs(item)}
    if not isinstance(node, Mapping):
        return set()
    found = {hub for item in node.values() for hub in _modbus_hubs(item)}
    if str(node.get("action") or node.get("service") or "").startswith("modbus.write_"):
        parts = [node[k] for k in ("data", "service_data", "data_template") if node.get(k)]
        if any(not isinstance(p, Mapping) for p in parts):
            return found  # Vorlage: Die Verbindung steht erst beim Ablauf fest.
        hub = {k: v for p in parts for k, v in p.items()}.get("hub", "modbus_hub")
        if isinstance(hub, str) and "{" not in hub and "•" not in hub:
            found.add(hub)
    return found


# Fundstellen, die sich für Menschen zählen lassen.
_PLACE_NAMES = {
    "trigger": "triggers",
    "condition": "conditions",
    "action": "actions",
    "sequence": "actions",
}
_PLACE = re.compile(
    r"(triggers?|conditions?|actions?|sequence|views|availability|state)(?:\[(\d+)\]|$)"
)


class FindingBuilder:
    """Wendet alle Regeln an. Die Kennung eines Befunds bleibt über Läufe hinweg gleich."""

    def __init__(
        self,
        objects: Mapping[str, dict[str, Any]],
        results: Mapping[str, RefResult],
        graph: Graph,
        *,
        language: str,
        now: datetime,
        disabled_entities: set[str],
        states: Mapping[str, Any],
        unavailable_since: Mapping[str, str],
        mentions: set[str],
        exposed: set[str],
        sources_complete: bool,
        configs: Mapping[str, Any],
        broken: set[str],
        ignored: Mapping[str, Any],
        former: Mapping[str, str] | None = None,
        device_of: Mapping[str, str] | None = None,
        uptime: float = 1e9,
        origin_of: Mapping[str, tuple[str, bool, str]] | None = None,
        hubs: set[str] | None = None,
    ) -> None:
        """Alle Eingaben sind fertige Daten, HA wird nicht mehr gebraucht."""
        self.objects = objects
        self.results = results
        self.graph = graph
        self.language = language
        self.now = now
        self.disabled_entities = disabled_entities
        self.states = states
        self.unavailable_since = unavailable_since
        self.mentions = mentions
        self.exposed = exposed
        self.sources_complete = sources_complete
        self.configs = configs
        self.broken = broken
        self.ignored = ignored
        self.former = former or {}
        self.device_of = device_of or {}
        self.uptime = uptime
        self.origin_of = origin_of or {}
        self.skipped = 0
        self.hubs = hubs
        self.moved: dict[str, str] = {}
        self.findings: dict[str, dict[str, Any]] = {}

    def add(
        self,
        rule: str,
        severity: str,
        certainty: str,
        object_id: str,
        key: str = "",
        *,
        texts: str | None = None,
        detail: str | None = None,
        **values: Any,
    ) -> None:
        """Einen Befund aufnehmen."""
        obj = self.objects[object_id]
        texts = texts or rule
        finding_id = stable_id("f-", rule, obj["uid"], key)
        ignored = finding_id in self.ignored
        if not ignored and (old := self.former.get(obj["uid"])):
            old_id = stable_id("f-", rule, old, key)
            if ignored := old_id in self.ignored:
                self.moved[old_id] = finding_id
        values.setdefault("object", obj["name"])
        self.findings[finding_id] = {
            "id": finding_id,
            "rule": rule,
            "severity": severity,
            "certainty": certainty,
            "object": object_id,
            "title": t(self.language, f"{texts}.title", **values),
            "detail": t(self.language, detail or f"{texts}.detail", **values),
            "check": t(self.language, f"{texts}.check"),
            "ignored": ignored,
        }

    def _place(self, where: str) -> str:
        """„actions[1].then[0]“ als „Schritt 2“; Unbekanntes bleibt, wie es ist."""
        match = _PLACE.match(where)
        if not match:
            return where
        name = _PLACE_NAMES.get(match[1], match[1])
        if match[2] is None:
            return t(self.language, f"place.{name}") if name in ("availability", "state") else where
        if name in ("availability", "state"):
            return where
        return t(self.language, f"place.{name}", no=int(match[2]) + 1)

    def build(self) -> list[dict[str, Any]]:
        """Alle Regeln anwenden, schwerste Befunde zuerst."""
        for object_id, obj in self.objects.items():
            if result := self.results.get(object_id):
                self._missing(object_id, result)
                if obj["kind"] in ("automation", "script"):
                    self._waits(object_id, result)
            if obj["kind"] == "automation":
                self._automation(object_id, obj)
            elif obj["kind"] == "helper":
                self._helper(object_id)
            elif obj["kind"] == "app" and obj["about"].get("state") == "error":
                self.add("app_down", "warning", "high", object_id)
            if object_id in self.broken:
                self.add("broken", "warning", "high", object_id)
            self._idle(object_id, obj)
            self._hub(object_id)
            if obj["kind"] in ("automation", "script") and any(
                s.get("rejected") and not s["disabled"] for s in obj["steps"]
            ):
                resting = obj["kind"] == "automation" and obj["state"] == "off"
                severity = "info" if resting else "warning"
                self.add("no_message", severity, "high", object_id)
        self._opposites()
        self._unavailable()
        self._group()
        return sorted(
            self.findings.values(),
            key=lambda f: (_SEVERITY[f["severity"]], _CERTAINTY[f["certainty"]], f["title"]),
        )

    def _group(self) -> None:
        """Gleichartiges zusammenfassen: 15 Werte eines Wechselrichters sind ein Vorfall."""
        groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
        for finding in self.findings.values():
            rule, object_id = finding["rule"], finding["object"]
            if rule in ("missing_entity", "disabled_target"):
                groups[rule, object_id, ""].append(finding)
            elif rule == "source_down":
                domain, _loaded, setup = self.origin_of[object_id]
                groups[rule, f"integration:{domain}", setup].append(finding)
            elif rule == "unavailable" and (device := self.device_of.get(object_id)):
                groups[rule, device, ""].append(finding)
        for (rule, owner, setup), items in groups.items():
            if owner not in self.objects or len(items) < (
                2 if rule in ("source_down", "missing_entity") else _MIN_GROUP
            ):
                continue
            for item in items:
                del self.findings[item["id"]]
            worst = min(items, key=lambda f: (_SEVERITY[f["severity"]], _CERTAINTY[f["certainty"]]))
            details = [i["detail"] for i in items[:_MAX_DETAILS]]
            if len(items) > _MAX_DETAILS:
                details.append(t(self.language, "more", count=len(items) - _MAX_DETAILS))
            self.add(
                rule,
                worst["severity"],
                worst["certainty"],
                owner,
                f"group {setup}" if setup else "group",
                texts=f"{rule}.group" + (".setup" if setup else ""),
                setup=setup,
                count=len(items),
                list=" ".join(details),
            )
            # Wer alle einzeln ausgeblendet hatte, will auch die Zusammenfassung nicht sehen.
            if all(i["ignored"] for i in items):
                self.findings[
                    stable_id(
                        "f-",
                        rule,
                        self.objects[owner]["uid"],
                        f"group {setup}" if setup else "group",
                    )
                ]["ignored"] = True

    def _hub(self, object_id: str) -> None:
        """Modbus-Verbindungen, die es in der YAML-Konfiguration nicht gibt."""
        if self.hubs is None:
            return
        for name in sorted(_modbus_hubs(self.objects[object_id].get("config")) - self.hubs):
            self.add("unknown_hub", "warning", "medium", object_id, name=name)

    def _idle(self, object_id: str, obj: dict[str, Any]) -> None:
        """Im Blueprint eingetragen, aber mit den Einstellungen nie ausgeführt."""
        inputs = str(obj.get("blueprint_inputs") or "")
        for target in dict.fromkeys(e["to"] for e in obj["edges_out"] if e.get("idle")):
            if re.search(rf"{re.escape(target)}(?![\w.])", inputs):
                name = self.objects[target]["name"] if target in self.objects else target
                self.add("idle_input", "hint", "medium", object_id, target, name=name)

    def _missing(self, object_id: str, result: RefResult) -> None:
        places: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for item in result.missing:
            places[(item.kind, item.ref)].append(item)
        for (kind, ref), items in places.items():
            # Prüft der Sensor selbst, ob es den Wert gibt, ist das Fehlen eingeplant.
            planned = any(str(i.where).split("[")[0] == "availability" for i in items)
            active = [i for i in items if not i.disabled and not planned]
            certainty = "high" if any(i.certainty == "high" for i in items) else "medium"
            self.add(
                "missing_entity",
                # Ein abgeschalteter Schritt richtet keinen Schaden an.
                "warning" if active else "info",
                certainty,
                object_id,
                f"{kind}:{ref}",
                kind=t(self.language, f"kind.{kind}"),
                ref=ref,
                where=", ".join(dict.fromkeys(self._place(i.where) for i in items[:3])) or "–",
            )
        # Aus einem Bereich, Label oder Muster Abgeleitetes überspringt Home Assistant von selbst.
        named = {r.to for r in result.refs if not r.disabled and r.certainty != "derived"}
        for ref in sorted(named & self.disabled_entities):
            self.add("disabled_target", "warning", "high", object_id, ref, ref=ref)

    def _waits(self, object_id: str, result: RefResult) -> None:
        longest: dict[str, Any] = {}
        for wait in result.waits:
            if wait.seconds >= LONG_WAIT_SECONDS and (
                wait.kind not in longest or wait.seconds > longest[wait.kind].seconds
            ):
                longest[wait.kind] = wait
        for wait in longest.values():
            self.add(
                "long_wait",
                # Wer auf den HA-Start reagiert, hat den Fall vermutlich bedacht.
                "info" if result.has_start_trigger else "hint",
                "medium" if result.has_start_trigger else "high",
                object_id,
                wait.kind,
                kind=t(self.language, f"wait.{wait.kind}"),
                duration=_duration(self.language, wait.seconds),
                where=self._place(wait.where),
                texts="long_hold" if wait.where.startswith("trigger") else None,
            )

    def _automation(self, object_id: str, obj: dict[str, Any]) -> None:
        if object_id in self.broken:
            return
        if obj["state"] == "off":
            self.add("disabled", "info", "high", object_id)
        elif obj["state"] == "on" and obj["last_triggered"] is None:
            self.add("never", "info", "medium", object_id)

    def _helper(self, object_id: str) -> None:
        used = self.graph.into.get(object_id) or object_id in self.mentions
        if object_id.startswith("timer."):
            config = self.configs.get(object_id)
            duration = seconds(config.get("duration")) if isinstance(config, Mapping) else None
            short = duration is not None and 0 < duration < LONG_WAIT_SECONDS
            if used and config and not config.get("restore") and not short:
                self.add("timer_restore", "hint", "high", object_id)
        if object_id.startswith(("input_button.", "input_boolean.")):
            # Dass etwas ihn zeigt oder umschaltet, heißt noch nicht, dass er etwas bewirkt.
            edges = self.graph.into.get(object_id, ())
            reacts = [e for e in edges if e["type"] not in ("shows", "controls")]
            # Ein Ablauf setzt ihn und eine Tafel zeigt ihn: Er ist einfach eine Anzeige.
            # Die Tippaktion der Tafel selbst zählt nicht als Ablauf.
            is_set = any(
                e["type"] == "controls"
                and self.objects.get(e["from"], {}).get("kind") != "dashboard"
                for e in edges
            )
            sign = (
                is_set
                and any(e["type"] == "shows" for e in edges)
                and not object_id.startswith("input_button.")
            )
            if (
                (edges or object_id in self.exposed)
                and not sign
                and not (reacts or object_id in self.mentions)
            ):
                certainty = "medium" if self.sources_complete else "low"
                self.add("no_effect", "hint", certainty, object_id)
                return
        if used or object_id in self.exposed:
            return
        if object_id.startswith("schedule."):
            certainty = "low"
        else:
            certainty = "medium" if self.sources_complete else "low"
        self.add("unused_helper", "info", certainty, object_id)

    def _opposites(self) -> None:
        by_trigger: dict[str, list[str]] = defaultdict(list)
        for object_id, result in self.results.items():
            obj = self.objects.get(object_id)
            if obj and obj["kind"] == "automation" and obj["state"] != "off":
                for key in result.trigger_keys:
                    by_trigger[key].append(object_id)
        for trigger, members in sorted(by_trigger.items()):
            if not 2 <= len(members) <= 20:
                continue
            for index, first in enumerate(sorted(members)):
                for second in sorted(members)[index + 1 :]:
                    on_off = {"on": "off", "off": "on"}
                    left, right = self.results[first].switches, self.results[second].switches
                    clash = sorted(
                        e
                        for e, s in left
                        if (e, on_off[s]) in right
                        and (e, on_off[s]) not in left
                        and (e, s) not in right
                    )
                    if clash:
                        self.add(
                            "opposite",
                            "hint",
                            "low",
                            first,
                            f"{self.objects[second]['uid']}:{clash[0]}",
                            other=self.objects[second]["name"],
                            ref=clash[0],
                            trigger=trigger.split(":", 1)[-1].removesuffix(":*"),
                        )

    def _unavailable(self) -> None:
        for object_id, obj in self.objects.items():
            state = self.states.get(object_id)
            if state is None or state.state != "unavailable" or obj["kind"] in ("automation",):
                continue
            users = [
                u
                for u in self.graph.users(object_id)
                if u in self.objects and self.objects[u]["kind"] != "dashboard"
            ]
            if not users:
                continue
            names = ", ".join(str(self.objects[u]["name"]) for u in users[:_MAX_USERS])
            if len(users) > _MAX_USERS:
                names += " " + t(self.language, "more", count=len(users) - _MAX_USERS)
            days = 0
            if since := self.unavailable_since.get(object_id):
                try:
                    days = (self.now - datetime.fromisoformat(since)).days
                except TypeError, ValueError:
                    days = 0
            domain, loaded, setup = self.origin_of.get(object_id, ("", True, ""))
            if self.uptime < _SETTLED and days < 1:
                self.skipped += 1  # Kurz nach dem Start fehlt manches nur vorübergehend.
                continue
            if not loaded:
                integration = self.objects.get(f"integration:{domain}", {}).get("name", domain)
                if setup:
                    integration = f"{integration}, {setup}"
                self.add(
                    "source_down",
                    "warning",
                    "high",
                    object_id,
                    name=obj["name"],
                    integration=integration,
                    users=names,
                )
                continue
            if state.attributes.get("restored"):
                kind, severity, certainty = "restored", "warning", "high"
            elif days >= 1:
                kind, severity = "since", "warning"
                certainty = "high" if days >= 7 else "medium"
            else:
                kind, severity, certainty = "now", "info", "low"
            self.add(
                "unavailable",
                severity,
                certainty,
                object_id,
                detail=f"unavailable.detail.{kind}",
                name=obj["name"],
                ref=object_id,
                users=names,
                days=days,
            )
