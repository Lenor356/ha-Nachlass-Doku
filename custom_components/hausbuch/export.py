"""Export als Markdown oder als eigenständige HTML-Datei.

Beide Formate entstehen aus derselben Zwischenform (Liste von Blöcken). Maskiert wird nur an
einer Stelle je Format, nämlich beim Ausgeben eines Textteils.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
import html
import re
from typing import Any, NamedTuple

import yaml

from .analyse.i18n import grouped, t
from .collect import ha_internals
from .collect.redact import Pseudonymizer, RedactionContext, SecretIndex, scrub_text
from .const import LEVEL_PUBLIC, LOGIC_KINDS
from .edits import NotFound
from .store import BookData

try:
    _Dumper: Any = yaml.CSafeDumper
except AttributeError:
    _Dumper = yaml.SafeDumper


def to_yaml(config: Any) -> str | None:
    """Geschwärzte Konfiguration als YAML-Text."""
    if config in (None, {}, []):
        return None
    try:
        return yaml.dump(
            config, Dumper=_Dumper, allow_unicode=True, sort_keys=False, default_flow_style=False
        )
    except yaml.YAMLError:
        return None


def full_object(data: BookData, object_id: str) -> dict[str, Any]:
    """Vollfassung für die Oberfläche, auch für Entitäten, die nicht im Buch stehen."""
    obj = data.get(object_id)
    if obj is None:
        row = next((r for r in data.entities if r["id"] == object_id), None)
        if row is None:
            raise NotFound(object_id)
        obj = {
            "id": object_id,
            "kind": "entity",
            "name": row["name"],
            "uid": f"id:{object_id}",
            "area": row["area"],
            "chapters": [],
            "state": None,
            "disabled": False,
            "last_triggered": None,
            "source": {"type": "integration", "file": None, "line": None, "blueprint": None},
            "link": None,
            "summary": None,
            "hash": "",
            "description": None,
            "mode": None,
            "mode_text": None,
            "config": None,
            "yaml": None,
            "steps": [],
            "texts": [],
            "facts": {},
            "edges_out": [],
            "edges_in": [],
            "notes": [],
            "reasons": [],
            "findings": [],
        }
    obj["yaml"] = to_yaml(obj["config"])
    # Namen der Gegenstellen, die im Buch selbst nicht vorkommen.
    known = data.book["objects"]
    ends = {e["to"] for e in obj["edges_out"]} | {e["from"] for e in obj["edges_in"]}
    missing = ends - known.keys()
    obj["names"] = {}
    for other in missing:
        if found := data.get(other):
            obj["names"][other] = found["name"]
    return obj


# ---- Zwischenform ---------------------------------------------------------------------------


class Link(NamedTuple):
    """Verweis auf ein anderes Objekt im selben Dokument."""

    text: str
    anchor: str


class Code(NamedTuple):
    """Kennung oder Pfad in Schreibmaschinenschrift."""

    text: str


class Strong(NamedTuple):
    """Hervorgehobener Text."""

    text: str


type Part = str | Link | Code | Strong
type Line = list[Part]
type Block = tuple[Any, ...]

_LABELS = {
    "title": ("Hausbuch", "House book"),
    "created": ("Erstellt am {0} mit Home Assistant {1}", "Created on {0} with Home Assistant {1}"),
    "public": (
        (
            "Fassung zum Weitergeben. Durch Decknamen ersetzt sind, auch in Kennungen und "
            "Dateipfaden: Personen, Benutzer, Zonen, Räume und Etagen, die in Home Assistant "
            "angelegt sind, dazu Netzwerk- und E-Mail-Adressen und Telefonnummern. Lesbar bleiben "
            "Gerätenamen, Themen und eigene Texte. Namen von Menschen, die dort nicht als Person "
            "angelegt sind, werden nicht erkannt. Bitte vor dem Weitergeben durchlesen."
        ),
        (
            "Version for sharing. Replaced by aliases, also in IDs and file paths: people, users, "
            "zones, rooms and floors set up in Home Assistant, as well as network and email "
            "addresses and phone numbers. Device names, topics and your own texts stay readable. "
            "Names of people who are not set up there as a person are not recognised. Please read "
            "it through before sharing."
        ),
    ),
    "incomplete": (
        "Dieser Lauf war unvollständig. Einzelheiten stehen unter „Was gelesen wurde“.",
        "This run was incomplete. See “What was read” for details.",
    ),
    "search": ("Suchen", "Search"),
    "no_hits": ("Nichts gefunden", "Nothing found"),
    "overview": ("Überblick", "Overview"),
    "contents": ("Inhalt", "Contents"),
    "operation": ("So bedient man es", "How to use it"),
    "parts": ("Die Teile", "The parts"),
    "limits": ("Grenzen", "Limits"),
    "rooms": ("Räume", "Rooms"),
    "room": ("Raum", "Room"),
    "floor": ("Etage", "Floor"),
    "devices": ("Geräte", "Devices"),
    "entities": ("Entitäten", "Entities"),
    "flows": ("Abläufe", "Routines"),
    "also_here": ("Wirkt auch hierher", "Also acts here"),
    "integrations": ("Integrationen", "Integrations"),
    "integration": ("Integration", "Integration"),
    "findings": ("Auffälligkeiten", "Things to check"),
    "coverage": ("Was gelesen wurde", "What was read"),
    "source": ("Quelle", "Source"),
    "status": ("Zustand", "Status"),
    "count": ("Anzahl", "Count"),
    "detail": ("Hinweis", "Note"),
    "ok": ("vollständig", "complete"),
    "partial": ("teilweise", "partial"),
    "missing": ("fehlt", "missing"),
    "details": ("Alle Einzelheiten", "All details"),
    "why": ("Warum", "Why"),
    "notes": ("Notizen", "Notes"),
    "steps": ("Ablauf", "Steps"),
    "trigger": ("Wenn", "When"),
    "condition": ("Nur falls", "Only if"),
    "action": ("Dann", "Then"),
    "uses": ("Benutzt", "Uses"),
    "used_by": ("Wird benutzt von", "Used by"),
    "where": ("Wo es steht", "Where it is defined"),
    "line": ("Zeile {0}", "line {0}"),
    "place.ui": ("Oberfläche von Home Assistant", "Home Assistant user interface"),
    "place.yaml": ("YAML-Datei", "YAML file"),
    "place.blueprint": ("Vorlage (Blueprint)", "Blueprint"),
    "place.integration": ("Integration", "Integration"),
    "place.external": ("Außerhalb von Home Assistant", "Outside Home Assistant"),
    "open": ("In Home Assistant öffnen", "Open in Home Assistant"),
    "config": ("Konfiguration", "Configuration"),
    "apps": ("Apps", "Apps"),
    "setups": ("Einrichtungen", "Setups"),
    "settings": ("Einstellungen", "Settings"),
    "hidden": ("gespeichert, wird hier nicht gezeigt", "stored, not shown here"),
    "in_app": ("Konfiguration der App", "app configuration"),
    "yaml": ("In YAML", "In YAML"),
    "controls": ("Steuert", "Controls"),
    "ports": ("Anschlüsse", "Ports"),
    "docs": ("Anleitung", "Documentation"),
    "emergency": ("Im Notfall", "In an emergency"),
    "emergency.steps": (
        "Wenn Home Assistant nicht mehr reagiert",
        "If Home Assistant does not respond",
    ),
    "emergency.facts": ("Angaben zur Anlage", "About this system"),
    "emergency.empty": ("noch nicht ausgefüllt", "not filled in yet"),
    "access": ("Zugänge", "Access"),
    "access.why": (
        "Wo Zugangsdaten stehen. Die Passwörter selbst sind hier absichtlich nicht enthalten.",
        "Where credentials are kept. The passwords themselves are deliberately not included.",
    ),
    "access.own": ("Vom Besitzer eingetragen", "Entered by the owner"),
    "access.accounts": ("Konten in Home Assistant", "Home Assistant accounts"),
    "access.admin": ("Administrator", "administrator"),
    "access.services": ("Dienste und Geräte mit Anmeldung", "Services and devices with a login"),
    "access.secrets": ("In secrets.yaml", "In secrets.yaml"),
    "access.plain": ("Im Klartext in der Konfiguration", "In plain text in the configuration"),
    "orphans": ("Notizen ohne Zuordnung", "Notes without a match"),
    "orphans.why": (
        "Diese Notizen gehören zu etwas, das es unter diesem Namen nicht mehr gibt.",
        "These notes belong to something that no longer exists under this name.",
    ),
    "energy": ("Energie-Dashboard", "Energy dashboard"),
    "yaml_files": ("YAML-Dateien", "YAML files"),
    "from": ("kommt aus", "comes from"),
    "check": ("Prüfen", "Check"),
    "stale": ("vor der letzten Änderung geschrieben", "written before the last change"),
    "guess": ("KI-Vermutung", "AI guess"),
    "off": ("ausgeschaltet", "turned off"),
    "disabled": ("deaktiviert", "disabled"),
    "skipped": ("abgeschalteter Schritt", "disabled step"),
    "certainty.high": ("sicher", "certain"),
    "certainty.medium": ("wahrscheinlich", "likely"),
    "certainty.low": ("möglich", "possible"),
    "ai": ("KI-Text", "AI text"),
}

# Arten und Rollen im Energie-Dashboard; Unbekanntes erscheint mit seinem eigenen Namen
_ENERGY = {
    "grid": ("Stromnetz", "Grid"),
    "solar": ("Sonnenstrom", "Solar"),
    "battery": ("Speicher", "Battery"),
    "gas": ("Gas", "Gas"),
    "water": ("Wasser", "Water"),
    "device_consumption": ("Einzelner Verbraucher", "Individual device"),
    "device_consumption_water": ("Einzelner Wasserverbraucher", "Individual water device"),
    "grid.stat_energy_from": ("Bezug aus dem Netz", "Drawn from the grid"),
    "grid.stat_energy_to": ("Einspeisung ins Netz", "Fed into the grid"),
    "solar.stat_energy_from": ("Erzeugung", "Production"),
    "battery.stat_energy_from": ("Entladen", "Discharged"),
    "battery.stat_energy_to": ("Geladen", "Charged"),
    "stat_energy_from": ("Verbrauch", "Consumption"),
    "stat_consumption": ("Verbrauch", "Consumption"),
    "stat_rate": ("Leistung gerade", "Current power"),
    "stat_cost": ("Kosten", "Cost"),
    "stat_compensation": ("Vergütung", "Compensation"),
    "entity_energy_price": ("Preis", "Price"),
    "number_energy_price": ("Fester Preis", "Fixed price"),
}


def redaction_context(data: BookData, config_dir: str) -> RedactionContext:
    """Was beim Export als Geheimnis gilt. Geheimwerte werden nie gespeichert, also neu lesen."""
    values, _broken = ha_internals.read_secrets(config_dir)
    if not values:
        return RedactionContext()
    book = data.book
    vocabulary: set[str] = {str(a["name"]) for a in book["areas"]}
    for integration in book["integrations"]:
        vocabulary |= {str(integration["domain"]), str(integration["name"])}
    common: Counter[str] = Counter()
    for row in data.entities:
        domain, _, name = str(row["id"]).partition(".")
        vocabulary |= {domain, str(row["platform"]), str(row["device"])}
        common.update({*str(row["name"]).lower().split(), *name.split("_")})
    vocabulary |= {word for word, count in common.items() if count >= 3}
    return RedactionContext(SecretIndex(values, vocabulary))


def room_names(data: BookData) -> dict[str, list[str]]:
    """Räume und Etagen für die Fassung zum Weitergeben, samt ihrer Kennung."""
    areas = data.book["areas"]
    german = data.book["meta"]["language"] == "de"
    rooms = [name for a in areas for name in (str(a["name"]), str(a.get("id") or "")) if name]
    floors = [str(a["floor"]) for a in areas if a["floor"]]
    return {
        "Raum" if german else "Room": rooms,
        "Etage" if german else "Floor": list(dict.fromkeys(floors)),
    }


# Texte, die der Nutzer selbst geschrieben hat oder die solche Texte enthalten.
_OWN_BOOK_TEXTS = ("chapters", "overview", "findings", "areas", "orphans", "access", "emergency")
_OWN_OBJECT_TEXTS = ("description", "notes", "reasons", "texts", "summary", "name")


# Kennungen, keine Texte.
_KEPT = frozenset({"id", "object", "objects", "link", "flow", "icon", "color", "date", "rule"})


class _Document:
    """Setzt das Buch in Blöcke um."""

    def __init__(
        self,
        data: BookData,
        names: Pseudonymizer | None,
        contexts: Iterable[RedactionContext] = (),
    ) -> None:
        self.names = names
        self.data = data
        self.contexts = list(contexts) or [RedactionContext()]
        self.book: dict[str, Any] = self._public(self._clean(data.book, _OWN_BOOK_TEXTS))
        self.language = 0 if self.book["meta"]["language"] == "de" else 1
        self.objects: dict[str, Any] = self.book["objects"]
        self.blocks: list[Block] = []
        self.anchors: dict[str, str] = {}
        self.detailed = [
            (original, public)
            for original, public in zip(data.book["objects"], self.objects, strict=False)
            if self.objects[public]["kind"] in (*LOGIC_KINDS, "helper")
        ]
        for number, (_original, public) in enumerate(self.detailed):
            self.anchors[public] = f"o{number}"

    def _clean(self, node: Mapping[str, Any], keys: Iterable[str]) -> dict[str, Any]:
        """Geheimnisse aus Texten des Nutzers entfernen. Die Konfiguration ist es schon."""

        def visit(value: Any) -> Any:
            if isinstance(value, Mapping):
                return {k: v if k in _KEPT else visit(v) for k, v in value.items()}
            if isinstance(value, list):
                return [visit(v) for v in value]
            if isinstance(value, str):
                for context in self.contexts:
                    value = scrub_text(value, context)
            return value

        return {k: visit(v) if k in keys else v for k, v in node.items()}

    def _public(self, value: Any) -> Any:
        """Decknamen einsetzen. Feldnamen bleiben, Kennungen als Schlüssel werden ersetzt."""
        if self.names is None:
            return value
        if isinstance(value, Mapping):
            return {
                self.names.to_public(k) if "." in k or ":" in k else k: self._public(v)
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self._public(v) for v in value]
        return self.names.to_public(value) if isinstance(value, str) else value

    def label(self, key: str, *values: Any) -> str:
        """Beschriftung in der Sprache des Buchs."""
        return _LABELS[key][self.language].format(*values)

    def number(self, value: int) -> str:
        """Anzahl mit Tausendertrennung."""
        return grouped("de" if self.language == 0 else "en", value)

    def ref(self, object_id: str) -> Part:
        """Name eines Objekts, wenn möglich mit Sprungziel."""
        obj = self.objects.get(object_id)
        name = str(obj["name"]) if obj else object_id
        anchor = self.anchors.get(object_id)
        return Link(name, anchor) if anchor else name

    def refs(self, ids: Iterable[str], limit: int = 40) -> Line:
        """Aufzählung mehrerer Objekte in einer Zeile."""
        unique = list(dict.fromkeys(ids))
        parts: Line = []
        for object_id in unique[:limit]:
            if parts:
                parts.append(", ")
            parts.append(self.ref(object_id))
        if len(unique) > limit:
            parts.append(" …")
        return parts

    def build(self) -> list[Block]:
        """Reihenfolge des Dokuments."""
        meta = self.book["meta"]
        add = self.blocks.append
        title = self.label("title")
        add(("h", 1, f"{title}: {meta['location']}" if meta["location"] else title, ""))
        add(("p", [self.label("created", str(meta["created"])[:10], meta["ha_version"])]))
        if self.names is not None:
            add(("p", [self.label("public")]))
        if not meta["complete"]:
            add(("p", [Strong(self.label("incomplete"))]))
        if text := _text(self.book.get("overview")):
            add(("h", 2, self.label("overview"), "overview"))
            self._paragraphs(text)
        if self.names is None:
            self._emergency()
        add(("h", 2, self.label("contents"), "contents"))
        add(
            (
                "list",
                [
                    *([Link(c["title"], f"c{i}")] for i, c in enumerate(self.book["chapters"])),
                    *([Link(self.label(k), k)] for k in self._sections()),
                ],
            )
        )
        for number, chapter in enumerate(self.book["chapters"]):
            self._chapter(number, chapter)
        if self.names is None:
            self._access()
        self._energy()
        self._yaml()
        self._rooms()
        self._findings()
        self._orphans()
        self._tables()
        add(("h", 2, self.label("details"), "details"))
        for original, public in self.detailed:
            if (obj := self.data.get(original)) is not None:
                self._object(public, self._public(self._clean(obj, _OWN_OBJECT_TEXTS)))
        return self.blocks

    def _paragraphs(self, text: str) -> None:
        for paragraph in re.split(r"\n\s*\n", text.strip()):
            self.blocks.append(("p", [paragraph.strip()]))

    def _chapter(self, number: int, chapter: Mapping[str, Any]) -> None:
        add = self.blocks.append
        add(("h", 2, chapter["title"], f"c{number}"))
        if text := _text(chapter.get("summary")):
            self._paragraphs(text)
        if chapter["operation"]:
            add(("h", 3, self.label("operation"), ""))
            add(("list", [[item["text"]] for item in chapter["operation"]]))
        rows: list[Line] = []
        for object_id in chapter["objects"]:
            obj = self.objects.get(object_id)
            if obj is None:
                continue
            line: Line = [self.ref(object_id)]
            # Skripte stehen auf „off“, solange sie nicht laufen. Das heißt nicht ausgeschaltet.
            if obj["disabled"] or (obj["state"] == "off" and obj["kind"] == "automation"):
                line.append(f" ({self.label('disabled' if obj['disabled'] else 'off')})")
            if obj["summary"]:
                line.append(f": {obj['summary']}")
            rows.append(line)
        if rows:
            add(("h", 3, self.label("parts"), ""))
            add(("list", rows))
        # Der Export hat kein Schaubild, also auch keinen Hinweis darauf.
        about_flow = t("de" if self.language == 0 else "en", "limit.flow").split("{", 1)[0]
        limits = [text for text in chapter["limits"] if not text.startswith(about_flow)]
        if limits:
            add(("h", 3, self.label("limits"), ""))
            add(("list", [[text] for text in limits]))

    def _emergency(self) -> None:
        """Notfallseite. Steht ganz vorn und nie in der Fassung zum Weitergeben."""
        if not (page := self.book.get("emergency")):
            return
        add = self.blocks.append
        add(("h", 2, self.label("emergency"), "emergency"))
        for item in page["own"]:
            line: Line = [Strong(f"{item['question']} ")]
            line.append(
                "; ".join(x.strip() for x in item["text"].splitlines() if x.strip())
                or f"({self.label('emergency.empty')})"
            )
            add(("p", line))
        add(("h", 3, self.label("emergency.steps"), ""))
        add(("list", [[f"{n}. {text}"] for n, text in enumerate(page["steps"], 1)]))
        if page["facts"]:
            add(("h", 3, self.label("emergency.facts"), ""))
            add(("list", [[Strong(f"{f['label']}: "), f["text"]] for f in page["facts"]]))

    def _access(self) -> None:
        """Fundorte der Zugänge. Nur in der eigenen Fassung, nie in der zum Weitergeben."""
        add = self.blocks.append
        access = self.book.get("access") or {}
        add(("h", 2, self.label("access"), "access"))
        add(("p", [self.label("access.why")]))

        def spot(item: Mapping[str, Any]) -> str:
            return f"{item['file']}, {self.label('line', item['line'])}"

        parts: list[tuple[str, list[Line]]] = [
            (
                "access.own",
                [
                    [Strong(i["title"]), f": {' – '.join(x for x in (i['where'], i['text']) if x)}"]
                    for i in access.get("own") or ()
                ],
            ),
            (
                "access.accounts",
                [
                    [Strong(a["name"]), f" ({self.label('access.admin')})" if a["admin"] else ""]
                    for a in access.get("accounts") or ()
                    if a["active"]
                ],
            ),
            (
                "access.services",
                [
                    [
                        Strong(s["name"]),
                        ": " + ", ".join(x for x in (s["title"], s["account"], s["host"]) if x),
                        f" ({s['file']}, " if s.get("file") else "",
                        Code(", ".join(s.get("fields") or ())) if s.get("file") else "",
                        ")" if s.get("file") else "",
                    ]
                    for s in access.get("services") or ()
                ],
            ),
            (
                "access.secrets",
                [[Strong(s["name"]), f": {spot(s)}"] for s in access.get("secrets") or ()],
            ),
            (
                "access.plain",
                [
                    [Strong(p["name"] or p["section"] or "–"), f": {spot(p)}"]
                    for p in access.get("plain") or ()
                ],
            ),
        ]
        for key, rows in parts:
            if rows:
                add(("h", 3, self.label(key), ""))
                add(("list", rows))

    def _energy(self) -> None:
        """Werte des Energie-Dashboards mit ihrer Herkunft."""
        if not (sources := self.book.get("energy")):
            return
        self.blocks.append(("h", 2, self.label("energy"), "energy"))
        items: list[Line] = []
        for source in sources:
            words = _ENERGY.get(source["type"])
            kind = words[self.language] if words else str(source["type"]).replace("_", " ")
            for row in source["rows"]:
                words = _ENERGY.get(f"{source['type']}.{row['role']}") or _ENERGY.get(row["role"])
                role = words[self.language] if words else row["role"].replace("_", " ")
                head = f"{kind}, {source['name']}" if source["name"] else kind
                line: Line = [Strong(f"{head}: "), f"{role}: "]
                line.append(self.ref(row["id"]) if row["id"] else self._fixed(row["value"]))
                obj = self.objects.get(row["id"]) or {}
                if summary := _text(obj.get("summary")):
                    line.append(f". {summary}")
                kids = [kid["id"] for kid in (row.get("from") or {}).get("kids", ())]
                if kids:
                    line += [f" ({self.label('from')} ", *self.refs(kids, 8), ")"]
                items.append(line)
        self.blocks.append(("list", items))

    def _fixed(self, value: Any) -> str:
        """Fester Preis mit dem Komma der Buchsprache."""
        text = str(value)
        return text.replace(".", ",") if self.language == 0 and isinstance(value, float) else text

    def _yaml(self) -> None:
        """Was in welcher YAML-Datei angelegt ist."""
        files: dict[str, list[str]] = {}
        for section in self.book.get("yaml") or ():
            if section["file"]:
                files.setdefault(section["file"], []).append(section["section"])
        entities: dict[str, list[tuple[int, str]]] = {}
        for object_id, obj in self.objects.items():
            source = obj["source"]
            if source["type"] == "yaml" and source["file"] and obj["kind"] != "dashboard":
                entities.setdefault(source["file"], []).append((source["line"] or 0, object_id))
        if not files and not entities:
            return
        self.blocks.append(("h", 2, self.label("yaml_files"), "yaml_files"))
        for file in sorted(files.keys() | entities.keys()):
            self.blocks.append(("h", 3, file, ""))
            if sections := files.get(file):
                self.blocks.append(("p", [", ".join(dict.fromkeys(sections))]))
            rows: list[Line] = []
            for line, object_id in sorted(entities.get(file, ())):
                obj = self.objects[object_id]
                item: Line = [self.ref(object_id), " (", Code(object_id)]
                item.append(f", {self.label('line', line)})" if line else ")")
                if summary := _text(obj.get("summary")):
                    item.append(f": {summary}")
                rows.append(item)
            if rows:
                self.blocks.append(("list", rows))

    def _rooms(self) -> None:
        self.blocks.append(("h", 2, self.label("rooms"), "rooms"))
        rows = [
            [
                [a["name"]],
                [a["floor"] or "–"],
                [self.number(a["devices"])],
                self.refs(a["objects"], 12),
                self.refs([x["id"] for x in a.get("also", ())], 12),
            ]
            for a in self.book["areas"]
        ]
        head = [self.label(k) for k in ("room", "floor", "devices", "flows", "also_here")]
        self.blocks.append(("table", head, rows))

    def _findings(self) -> None:
        self.blocks.append(("h", 2, self.label("findings"), "findings"))
        rows: list[Line] = []
        for finding in self.book["findings"]:
            if finding["ignored"]:
                continue
            certainty = self.label(f"certainty.{finding['certainty']}")
            rows.append(
                [
                    Strong(finding["title"]),
                    f" ({certainty}). {finding['detail']} {self.label('check')}: {finding['check']}",
                ]
            )
        self.blocks.append(("list", rows))

    def _sections(self) -> list[str]:
        orphans = ["orphans"] if self.book.get("orphans") else []
        access = [] if self.names else ["access"]
        apps = ["apps"] if self.book.get("apps") else []
        return [
            *access,
            *(["energy"] if self.book.get("energy") else []),
            *(["yaml_files"] if self.book.get("yaml") else []),
            "rooms",
            "findings",
            *orphans,
            "integrations",
            *apps,
            "coverage",
            "details",
        ]

    def _orphans(self) -> None:
        """Notizen, deren Automation umbenannt oder entfernt wurde, gehen nicht verloren."""
        if not (orphans := self.book.get("orphans")):
            return
        self.blocks.append(("h", 2, self.label("orphans"), "orphans"))
        self.blocks.append(("p", [self.label("orphans.why")]))
        rows: list[Line] = [
            [Strong(str(orphan["name_hint"])), f": {text}"]
            for orphan in orphans
            for text in orphan["texts"]
        ]
        self.blocks.append(("list", rows))

    def _parts(self, kind: str) -> None:
        """Integrationen oder Apps. Zum Weitergeben ohne Einstellungen, Titel und Geräte."""
        for number, object_id in enumerate(self.data.book["objects"]):
            obj = self.data.get(object_id)
            if obj is None or obj["kind"] != kind:
                continue
            shown = self._public(
                self._clean({"name": obj["name"], "summary": obj["summary"]}, _OWN_OBJECT_TEXTS)
            )
            blocks: list[Block] = [("p", [shown["summary"] or "–"])]
            if self.names is None:
                self._part_details(self._clean(obj, _OWN_OBJECT_TEXTS), blocks)
            self.blocks.append(("item", shown["name"], f"{kind[0]}{number}", blocks))

    def _settings(self, settings: Iterable[Mapping[str, Any]], file: str = "") -> list[Line]:
        """Einstellungen; statt eines verborgenen Werts der Ort, an dem er steht."""
        rows: list[Line] = []
        for s in settings:
            if s["value"] is None:
                place = file or self.label("in_app")
                rows.append(
                    [
                        Strong(s["label"]),
                        f": {self.label('hidden')} ({place}, ",
                        Code(s["name"]),
                        ")",
                    ]
                )
            else:
                rows.append([Strong(s["label"]), f": {s['value']}"])
        return rows

    def _part_details(self, obj: Mapping[str, Any], blocks: list[Block]) -> None:
        about = obj["about"]
        add = blocks.append
        for reason in obj["reasons"]:
            add(("p", [Strong(f"{self.label('why')}: "), reason["text"]]))
        for note in obj["notes"]:
            add(("p", [Strong(f"{self.label('notes')}: "), note["text"]]))
        for setup in about.get("setups") or ():
            add(("h", 4, f"{setup['title'] or obj['name']} ({setup['state_text']})", ""))
            if rows := self._settings(setup["settings"], setup.get("file", "")):
                add(("list", rows))
            for part in setup["parts"]:
                add(("p", [Strong(part["title"])]))
                if rows := self._settings(part["settings"], setup.get("file", "")):
                    add(("list", rows))
        if rows := self._settings(about.get("settings") or ()):
            add(("h", 4, self.label("settings"), ""))
            add(("list", rows))
        places = [y for y in about.get("yaml") or () if y["file"]]
        if places:
            add(("h", 4, self.label("yaml"), ""))
            rows = [
                [
                    Code(f"{y['file']}:{y['line']}" if y["line"] else y["file"]),
                    "".join(f", {name}: {self.number(n)}" for name, n in y["items"].items()),
                ]
                for y in places
            ]
            add(("list", rows))
        if ports := about.get("ports"):
            text = ", ".join(f"{p['host']} {p['text']}".strip() for p in ports)
            add(("p", [Strong(f"{self.label('ports')}: "), text]))
        if devices := about.get("devices"):
            text = ", ".join(d["name"] for d in devices)
            more = " …" if about["devices_total"] > len(devices) else ""
            add(("p", [Strong(f"{self.label('devices')}: "), text + more]))
        if controls := about.get("controls"):
            names = {row["id"]: row["name"] for row in self.data.entities}
            text = ", ".join(str(names.get(c) or c) for c in controls)
            more = " …" if about["controls_total"] > len(controls) else ""
            add(("p", [Strong(f"{self.label('controls')}: "), text + more]))
        if about["used_by"]:
            add(("p", [Strong(f"{self.label('used_by')}: "), *self.refs(about["used_by"])]))
        if about.get("docs"):
            add(("p", [Strong(f"{self.label('docs')}: "), Code(str(about["docs"]))]))

    def _tables(self) -> None:
        add = self.blocks.append
        add(("h", 2, self.label("integrations"), "integrations"))
        head = [self.label(k) for k in ("integration", "devices", "entities")]
        add(
            (
                "table",
                head,
                [
                    [[i["name"]], [self.number(i["devices"])], [self.number(i["entities"])]]
                    for i in self.book["integrations"]
                ],
            )
        )
        self._parts("integration")
        if self.book.get("apps"):
            add(("h", 2, self.label("apps"), "apps"))
            self._parts("app")
        add(("h", 2, self.label("coverage"), "coverage"))
        head = [self.label(k) for k in ("source", "status", "count", "detail")]
        add(
            (
                "table",
                head,
                [
                    [
                        [c["source"]],
                        [self.label(c["status"])],
                        [self.number(c["count"])],
                        [c["detail"]],
                    ]
                    for c in self.book["coverage"]
                ],
            )
        )

    def _object(self, object_id: str, obj: Mapping[str, Any]) -> None:
        blocks: list[Block] = []
        add = blocks.append
        add(("p", [Code(object_id)]))
        if obj["summary"]:
            add(("p", [obj["summary"]]))
        for text in obj["texts"]:
            mark = f" ({self.label('ai')})" if text.get("origin") == "ai" else ""
            add(("p", [f"{text['text']}{mark}"]))
        if obj["reasons"]:
            rows: list[Line] = []
            for reason in obj["reasons"]:
                line: Line = []
                if reason["source"] == "ai_guess":
                    line.append(Strong(f"{self.label('guess')}: "))
                line.append(reason["text"])
                if reason["stale"]:
                    line.append(f" ({self.label('stale')})")
                rows.append(line)
            add(("h", 4, self.label("why"), ""))
            add(("list", rows))
        if obj["notes"]:
            add(("h", 4, self.label("notes"), ""))
            add(
                (
                    "list",
                    [
                        [n["text"] + (f" ({self.label('stale')})" if n["stale"] else "")]
                        for n in obj["notes"]
                    ],
                )
            )
        self._steps(obj, blocks)
        out = [e["to"] for e in obj["edges_out"]]
        if out:
            add(("p", [Strong(f"{self.label('uses')}: "), *self.refs(out)]))
        into = [e["from"] for e in obj["edges_in"]]
        if into:
            add(("p", [Strong(f"{self.label('used_by')}: "), *self.refs(into)]))
        source = obj["source"]
        place: Line = [Strong(f"{self.label('where')}: "), self.label(f"place.{source['type']}")]
        if source["file"]:
            place += [", ", Code(source["file"])]
            if source["line"]:
                place.append(f", {self.label('line', source['line'])}")
        if source["blueprint"]:
            place += [", ", Code(source["blueprint"])]
        if obj["link"]:
            place += [f". {self.label('open')}: ", Code(obj["link"])]
        add(("p", place))
        if text := to_yaml(obj["config"]):
            add(("code", self.label("config"), text))
        self.blocks.append(("item", obj["name"], self.anchors[object_id], blocks))

    def _steps(self, obj: Mapping[str, Any], blocks: list[Block]) -> None:
        phase = None
        rows: list[tuple[int, Line]] = []
        for step in obj["steps"]:
            if step["phase"] != phase:
                if rows:
                    blocks.append(("steps", rows))
                rows = []
                phase = step["phase"]
                blocks.append(("h", 4, self.label(phase) if phase in _LABELS else phase, ""))
            line: Line = [step["text"]]
            if step.get("note"):
                line.append(f" – {step['note']}")
            if step.get("disabled"):
                line.append(f" ({self.label('skipped')})")
            rows.append((min(int(step.get("depth") or 0), 6), line))
        if rows:
            blocks.append(("steps", rows))


def _text(value: Any) -> str | None:
    if isinstance(value, Mapping):
        value = value.get("text")
    return str(value) if value else None


# ---- Markdown -------------------------------------------------------------------------------

_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>#|~$])")
_MD_START = re.compile(r"^(\s*)([-+]|\d+[.)]|=+$|:)", re.MULTILINE)


def md_escape(text: str, *, start: bool = True) -> str:
    """Text so ausgeben, dass Markdown nichts darin deutet, auch kein HTML.

    ``start``: Der Text steht am Zeilenanfang, wo auch ``1.`` oder ``-`` etwas bedeuten.
    """
    if "\n" in (text := str(text)):
        text = " ".join(line.strip() for line in text.split("\n") if line.strip())
    text = text.replace("&", "&amp;")
    text = _MD_SPECIAL.sub(r"\\\1", text)
    text = re.sub(r"(?i)\b(https?|ftp)://", r"\1&#58;//", text)
    return _MD_START.sub(lambda m: f"{m.group(1)}\\{m.group(2)}", text) if start else text


def _md_code(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text))
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _md_line(line: Line, *, cell: bool = False) -> str:
    out = []
    for part in line:
        if isinstance(part, Link):
            out.append(f"[{md_escape(part.text)}](#{part.anchor})")
        elif isinstance(part, Code):
            code = _md_code(part.text)
            out.append(code.replace("|", "\\|") if cell else code)
        elif isinstance(part, Strong):
            text = part.text
            tail = text[len(text.rstrip()) :]
            out.append(f"**{md_escape(text.rstrip())}**{tail}")
        else:
            out.append(md_escape(part, start=not out) if part.strip() else part)
    return "".join(out)


def _markdown(blocks: Iterable[Block]) -> str:
    out: list[str] = []
    for block in blocks:
        kind = block[0]
        if kind == "h":
            anchor = f'<a id="{block[3]}"></a>\n\n' if block[3] else ""
            out.append(f"{anchor}{'#' * block[1]} {md_escape(block[2])}")
        elif kind == "p":
            out.append(_md_line(block[1]))
        elif kind == "list":
            if block[1]:
                out.append("\n".join(f"- {_md_line(line)}" for line in block[1]))
        elif kind == "steps":
            out.append("\n".join(f"{'  ' * depth}- {_md_line(line)}" for depth, line in block[1]))
        elif kind == "table":
            rows = [
                "| " + " | ".join(md_escape(h) for h in block[1]) + " |",
                "|" + " --- |" * len(block[1]),
            ]
            for row in block[2]:
                rows.append("| " + " | ".join(_md_line(c, cell=True) or " " for c in row) + " |")
            out.append("\n".join(rows))
        elif kind == "code":
            longest = max((len(m) for m in re.findall(r"`+", block[2])), default=0)
            fence = "`" * max(3, longest + 1)
            out.append(f"{md_escape(block[1])}:\n\n{fence}yaml\n{block[2].rstrip()}\n{fence}")
        elif kind == "item":
            out.append(f'<a id="{block[2]}"></a>\n\n### {md_escape(block[1])}')
            out.append(_markdown(block[3]).rstrip())
    return "\n\n".join(p for p in out if p) + "\n"


# ---- HTML -----------------------------------------------------------------------------------

_CSS = """
:root{color-scheme:light dark;--fg:#1d2329;--dim:#5b6670;--bg:#fff;--soft:#f3f5f7;--line:#d9dfe4;--accent:#0b6bcb}
@media(prefers-color-scheme:dark){:root{--fg:#e6eaee;--dim:#9aa6b1;--bg:#14181c;--soft:#1e242a;--line:#333c45;--accent:#6cb2ff}}
*{box-sizing:border-box}
body{margin:0;font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--fg);background:var(--bg)}
main{max-width:52rem;margin:0 auto;padding:1.5rem 1rem 5rem;overflow-wrap:anywhere}
h1{font-size:1.9rem;line-height:1.2}h2{font-size:1.4rem;margin:2.5rem 0 .5rem;padding-top:.75rem;border-top:1px solid var(--line)}
h3{font-size:1.1rem;margin:1.4rem 0 .3rem}h4{font-size:1rem;margin:1rem 0 .2rem}
a{color:var(--accent)}li{margin:.25rem 0}
code,pre{font:.86em/1.5 ui-monospace,Consolas,monospace;background:var(--soft);border-radius:4px}
code{padding:.1em .3em}pre{padding:.8rem;overflow-x:auto;white-space:pre-wrap}
.scroll{overflow-x:auto;max-width:100%}th{overflow-wrap:normal}table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;padding:.4rem .6rem;border-bottom:1px solid var(--line)}
details{border:1px solid var(--line);border-radius:8px;margin:.5rem 0;padding:0 .9rem}
summary{cursor:pointer;padding:.6rem 0;font-weight:600}details details{margin:.6rem 0}
#search{position:sticky;top:0;background:var(--bg);padding:.6rem 0;z-index:1}
#search input{width:100%;font:inherit;padding:.6rem .8rem;border:1px solid var(--line);border-radius:8px;background:var(--soft);color:inherit}
#none{color:var(--dim)}[hidden]{display:none!important}
@media(max-width:600px){ul{padding-left:1.1rem}details{padding:0 .6rem}th,td{padding:.35rem .4rem}td{min-width:4.5rem}}
@media print{#search{display:none}body{font-size:11pt;color:#000;background:#fff}main{max-width:none;padding:0}
h2,h3,h4{break-after:avoid}details{border:0;padding:0}pre{border:1px solid #ccc;background:#fff}a{color:inherit;text-decoration:none}}
"""
_JS = """
(function(){
var box=document.getElementById('q'),none=document.getElementById('none');
var parts=[].slice.call(document.querySelectorAll('[data-s]'));
var texts=parts.map(function(p){return p.textContent.toLowerCase()});
function run(){
  var words=box.value.toLowerCase().split(/\\s+/).filter(Boolean),hits=0;
  parts.forEach(function(p,i){
    var ok=words.every(function(w){return texts[i].indexOf(w)>=0});
    p.hidden=!ok;if(ok)hits++;
  });
  none.hidden=hits>0;
}
box.addEventListener('input',run);
function open(){var id=decodeURIComponent(location.hash.slice(1)),e=id&&document.getElementById(id);
  if(!e)return;if(e.closest('[hidden]')){box.value='';run()}
  while(e){if(e.tagName==='DETAILS')e.open=true;e=e.parentElement}
  document.getElementById(id).scrollIntoView()}
addEventListener('hashchange',open);open();
var before=[];
addEventListener('beforeprint',function(){before=[].slice.call(document.querySelectorAll('details:not([open])'));before.forEach(function(d){d.open=true})});
addEventListener('afterprint',function(){before.forEach(function(d){d.open=false})});
})();
"""


def _esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _html_line(line: Line) -> str:
    out = []
    for part in line:
        if isinstance(part, Link):
            out.append(f'<a href="#{_esc(part.anchor)}">{_esc(part.text)}</a>')
        elif isinstance(part, Code):
            out.append(f"<code>{_esc(part.text)}</code>")
        elif isinstance(part, Strong):
            out.append(f"<strong>{_esc(part.text)}</strong>")
        else:
            out.append(_esc(part))
    return "".join(out)


def _html_blocks(blocks: Iterable[Block]) -> str:
    out: list[str] = []
    for block in blocks:
        kind = block[0]
        if kind == "h":
            anchor = f' id="{_esc(block[3])}"' if block[3] else ""
            out.append(f"<h{block[1]}{anchor}>{_esc(block[2])}</h{block[1]}>")
        elif kind == "p":
            out.append(f"<p>{_html_line(block[1])}</p>")
        elif kind == "list":
            if block[1]:
                items = "".join(f"<li>{_html_line(line)}</li>" for line in block[1])
                out.append(f"<ul>{items}</ul>")
        elif kind == "steps":
            items = "".join(
                f'<li style="margin-left:{depth * 1.2:g}rem">{_html_line(line)}</li>'
                for depth, line in block[1]
            )
            out.append(f"<ul>{items}</ul>")
        elif kind == "table":
            head = "".join(f"<th>{_esc(h)}</th>" for h in block[1])
            rows = "".join(
                "<tr>" + "".join(f"<td>{_html_line(c)}</td>" for c in row) + "</tr>"
                for row in block[2]
            )
            out.append(
                f'<div class="scroll"><table><thead><tr>{head}</tr></thead>'
                f"<tbody>{rows}</tbody></table></div>"
            )
        elif kind == "code":
            out.append(
                f"<details><summary>{_esc(block[1])}</summary><pre>{_esc(block[2])}</pre></details>"
            )
        elif kind == "item":
            out.append(
                f'<details data-s id="{_esc(block[2])}"><summary>{_esc(block[1])}</summary>'
                f"{_html_blocks(block[3])}</details>"
            )
    return "\n".join(out)


def _html(document: _Document, blocks: list[Block]) -> str:
    """Jeder Abschnitt der zweiten Ebene ist ein Treffer der Suche, ebenso jedes Einzelteil."""
    sections: list[tuple[bool, list[Block]]] = [(False, [])]
    for block in blocks:
        if block[0] == "h" and block[1] == 2:
            sections.append((block[3] not in ("contents", "details"), []))
        sections[-1][1].append(block)
    body = "\n".join(
        f"<section{' data-s' if searchable else ''}>{_html_blocks(part)}</section>"
        for searchable, part in sections
        if part
    )
    title = next(b[2] for b in blocks if b[0] == "h")
    search = _esc(document.label("search"))
    return (
        f'<!doctype html>\n<html lang="{"de" if document.language == 0 else "en"}"><head>'
        '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; "
        "form-action 'none'\">"
        '<meta name="referrer" content="no-referrer">'
        f"<title>{_esc(title)}</title><style>{_CSS}</style></head><body><main>"
        f'<div id="search"><input id="q" type="search" placeholder="{search}" '
        f'aria-label="{search}" autocomplete="off"></div>'
        f'<p id="none" hidden>{_esc(document.label("no_hits"))}</p>'
        f"{body}</main><script>{_JS}</script></body></html>\n"
    )


def export_book(
    data: BookData,
    file_format: str,
    level: str,
    names: Pseudonymizer,
    date: str,
    contexts: Iterable[RedactionContext] = (),
) -> dict[str, str]:
    """Fertige Datei für den Browser. Läuft im Executor.

    ``contexts``: Womit die Texte des Nutzers geschwärzt werden. Muster greifen auch ohne.
    """
    document = _Document(data, names if level == LEVEL_PUBLIC else None, contexts)
    blocks = document.build()
    suffix = "-public" if level == LEVEL_PUBLIC else ""
    if file_format == "html":
        return {
            "filename": f"hausbuch-{date}{suffix}.html",
            "mime": "text/html;charset=utf-8",
            "content": _html(document, blocks),
        }
    return {
        "filename": f"hausbuch-{date}{suffix}.md",
        "mime": "text/markdown;charset=utf-8",
        "content": _markdown(blocks),
    }
