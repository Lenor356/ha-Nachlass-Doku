"""Registrierungen, Zustände und Integrationen einsammeln und nachschlagbar machen."""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
import logging
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.helpers import (
    area_registry as ar,
    category_registry as cr,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
    label_registry as lr,
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.loader import async_get_loaded_integration
from homeassistant.util import slugify

from ..const import DOMAIN, HELPER_DOMAINS, LANGUAGE_AUTO
from ..models import Known, Snapshot, coverage
from . import ha_internals

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
_CATEGORY_SCOPES = ("automation", "script", "scene", "helpers")


def pick_language(hass: HomeAssistant, chosen: str = LANGUAGE_AUTO) -> str:
    """Gewählte Sprache; bei „auto“ Deutsch, wenn HA auf Deutsch steht, sonst Englisch."""
    if chosen in ("de", "en"):
        return chosen
    return "de" if (hass.config.language or "").lower().startswith("de") else "en"


def _devices(registry: Any) -> list[Any]:
    """Geräte auflisten. Ältere HA-Versionen liefern beim Durchlaufen nur die Kennungen."""
    items = list(registry.devices)
    return list(registry.devices.values()) if items and isinstance(items[0], str) else items


def _config_entries(device: Any) -> list[str]:
    """Konfigurationseinträge eines Geräts, neu genau einer, früher mehrere."""
    if single := getattr(device, "config_entry_id", None):
        return [single]
    return [] if hasattr(type(device), "config_entry_id") else list(device.config_entries)


async def async_snapshot(hass: HomeAssistant, language: str | None = None) -> Snapshot:
    """In der Ereignisschleife nur Verweise einsammeln, gerechnet wird später im Executor."""
    snap = Snapshot(
        language=language or pick_language(hass),
        ha_version=HA_VERSION,
        location=hass.config.location_name or "",
        config_dir=hass.config.config_dir,
        loaded_domains={c.split(".", 1)[0] for c in hass.config.components},
    )

    def part(name: str, reader: Any) -> Any:
        try:
            return reader()
        except Exception as err:  # eine Quelle darf fehlen, der Rest geht weiter  # noqa: BLE001
            _LOGGER.warning("%s konnte nicht gelesen werden: %s", name, type(err).__name__)
            snap.coverage.append(coverage(name, "missing", type(err).__name__))
            return None

    snap.states = part("states", hass.states.async_all) or []
    await asyncio.sleep(0)
    snap.entities = part("entities", lambda: list(er.async_get(hass).entities.values())) or []
    await asyncio.sleep(0)
    snap.devices = part("devices", lambda: _devices(dr.async_get(hass))) or []
    snap.areas = part("areas", lambda: list(ar.async_get(hass).async_list_areas())) or []
    snap.floors = part("floors", lambda: list(fr.async_get(hass).async_list_floors())) or []
    snap.labels = part("labels", lambda: list(lr.async_get(hass).async_list_labels())) or []
    snap.entries = (
        part(
            "integrations",
            lambda: [
                # Gefundenes, das der Nutzer mit „Ignorieren“ abgelehnt hat, ist nicht eingerichtet.
                e
                for e in hass.config_entries.async_entries()
                if e.source != "ignore"
            ],
        )
        or []
    )
    snap.services = (
        part(
            "services",
            lambda: {
                f"{d}.{s}" for d, names in hass.services.async_services().items() for s in names
            },
        )
        or set()
    )
    await asyncio.sleep(0)

    def categories() -> dict[str, tuple[str, str | None]]:
        registry = cr.async_get(hass)
        return {
            entry.category_id: (entry.name, entry.icon)
            for scope in _CATEGORY_SCOPES
            for entry in registry.async_list_categories(scope=scope)
        }

    snap.categories = part("categories", categories) or {}
    try:
        snap.accounts = [
            {
                "name": u.name or "",
                "owner": u.is_owner,
                "admin": u.is_admin,
                "active": u.is_active,
                "local_only": u.local_only,
            }
            for u in await hass.auth.async_get_users()
            if not u.system_generated
        ]
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Konten konnten nicht gelesen werden: %s", type(err).__name__)
    for entry_domain in {e.domain for e in snap.entries} | snap.loaded_domains:
        try:
            integration = async_get_loaded_integration(hass, entry_domain)
        except Exception:  # nicht geladen  # noqa: BLE001
            continue
        snap.integration_names[entry_domain] = integration.name
        snap.integrations[entry_domain] = {
            "name": integration.name,
            # Fehlt die Angabe, setzt HA „hub“ ein. Das wäre hier geraten.
            "type": integration.manifest.get("integration_type"),
            "iot_class": integration.iot_class,
            "docs": integration.documentation,
            "builtin": integration.is_built_in,
            "version": str(integration.version) if integration.version else None,
        }
        if integration.integration_type == "helper":
            snap.helper_domains.add(entry_domain)
    for entry_domain, text in ha_internals.custom_descriptions(hass).items():
        if entry_domain in snap.integrations:
            snap.integrations[entry_domain]["description"] = text
    await asyncio.sleep(0)
    for category in ("title", "config", "options", "config_subentries", "services", "selector"):
        try:
            snap.translations |= await async_get_translations(
                hass, snap.language, category, set(snap.integrations)
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Beschriftungen fehlen (%s): %s", category, type(err).__name__)
            snap.coverage.append(coverage("translations", "partial", type(err).__name__))
    if "hassio" in snap.loaded_domains:
        apps = part("apps", lambda: ha_internals.apps(hass))
        if apps is not None:
            snap.apps = apps
            snap.coverage.append(coverage("apps", "ok", "", len(apps)))
    await asyncio.sleep(0)

    for domain in ("automation", "script"):
        items = part(domain, lambda domain=domain: ha_internals.logic_items(hass, domain))
        await asyncio.sleep(0)
        if items is None:
            if not any(c["source"] == domain for c in snap.coverage):
                snap.coverage.append(coverage(domain, "missing"))
            continue
        snap.logic += items
        snap.coverage.append(coverage(domain, "ok", "", len(items)))
    snap.system = await ha_internals.system_facts(hass)
    snap.storage["scenes"] = part("scene", lambda: ha_internals.scene_states(hass)) or {}
    await asyncio.sleep(0)
    snap.bindings = part("bindings", lambda: ha_internals.live_bindings(hass)) or {}
    await asyncio.sleep(0)
    snap.dashboards, problems = await ha_internals.dashboards(hass)
    readable = sum(1 for d in snap.dashboards if d["config"] is not None)
    status = "partial" if any(reason != "auto" for _n, reason in problems) else "ok"
    detail = ", ".join(f"{name}: {reason}" for name, reason in problems)
    snap.coverage.append(coverage("dashboards", status, detail, readable))
    return snap


def clean_name(name: Any) -> str:
    """Name ohne versehentliche Leerzeichen am Rand und doppelte in der Mitte."""
    return " ".join(str(name).split())


class Index:
    """Nachschlagewerk über Entitäten, Geräte und Bereiche. Läuft im Executor."""

    def __init__(self, snap: Snapshot) -> None:
        """Alle Tabellen einmal aufbauen."""
        self._loose: dict[str, list[str]] | None = None
        self.snap = snap
        self.states: dict[str, Any] = {s.entity_id: s for s in snap.states}
        self.entries: dict[str, Any] = {e.entity_id: e for e in snap.entities}
        self.devices: dict[str, Any] = {d.id: d for d in snap.devices}
        self.areas: dict[str, Any] = {a.id: a for a in snap.areas}
        self.floors: dict[str, Any] = {f.floor_id: f for f in snap.floors}
        self.config_entries: dict[str, Any] = {e.entry_id: e for e in snap.entries}
        self.known_ids = self.states.keys() | self.entries.keys()
        self.by_unique: dict[tuple[str, str, str], str] = {}
        self.by_original_name: dict[tuple[str, str, str], str] = {}
        self.by_device: dict[str, list[str]] = defaultdict(list)
        self.by_entry: dict[str, list[str]] = defaultdict(list)
        areas: dict[str, set[str]] = {area_id: set() for area_id in self.areas}
        labels: dict[str, set[str]] = {label.label_id: set() for label in snap.labels}
        floors: dict[str, set[str]] = {floor_id: set() for floor_id in self.floors}
        for entity_id, entry in self.entries.items():
            domain = entity_id.split(".", 1)[0]
            self.by_unique[(domain, entry.platform, str(entry.unique_id))] = entity_id
            if entry.original_name:
                self.by_original_name.setdefault(
                    (domain, entry.platform, entry.original_name), entity_id
                )
            if entry.device_id:
                self.by_device[entry.device_id].append(entity_id)
            if entry.config_entry_id:
                self.by_entry[entry.config_entry_id].append(entity_id)
            area_id = self.area_of(entity_id)
            found = set(entry.labels)
            if device := self.devices.get(entry.device_id or ""):
                found |= set(device.labels)
            if area := self.areas.get(area_id or ""):
                areas[area.id].add(entity_id)
                found |= set(area.labels)
                if area.floor_id in floors:
                    floors[area.floor_id].add(entity_id)
            for label in found & labels.keys():
                labels[label].add(entity_id)
        self.known = Known(
            entities=set(self.known_ids),
            registry_ids={e.id: e.entity_id for e in snap.entities},
            devices=set(self.devices),
            areas=areas,
            floors=floors,
            labels=labels,
            services=set(snap.services),
            skipped={
                e.entity_id
                for e in snap.entities
                if e.disabled_by or e.hidden_by or e.entity_category
            },
            labelled={
                label: {
                    e.entity_id for e in snap.entities if label in e.labels and not e.disabled_by
                }
                for label in labels
            },
            platforms={e.entity_id: e.platform for e in snap.entities},
            domains={e.split(".", 1)[0] for e in (*self.states, *self.entries)} | HELPER_DOMAINS,
        )

    def area_of(self, entity_id: str) -> str | None:
        """Bereich der Entität, sonst der ihres Geräts."""
        entry = self.entries.get(entity_id)
        if entry is None:
            return None
        if entry.area_id:
            return entry.area_id
        device = self.devices.get(entry.device_id or "")
        return device.area_id if device else None

    def name_of(self, entity_id: str) -> str:
        """Anzeigename wie in HA."""
        if (state := self.states.get(entity_id)) and (
            name := state.attributes.get("friendly_name")
        ):
            return clean_name(name)
        if entry := self.entries.get(entity_id):
            name = entry.name or entry.original_name
            if name:
                return clean_name(name)
        if entity_id in self.known_ids:
            # So zeigt es auch HA an, wenn kein Name vergeben ist.
            return entity_id.split(".", 1)[-1].replace("_", " ")
        return entity_id

    def device_name(self, device_id: str) -> str:
        """Name eines Geräts."""
        device = self.devices.get(device_id)
        return clean_name(device.name_by_user or device.name or device_id) if device else device_id

    def uid_of(self, entity_id: str) -> str:
        """Schlüssel, der eine Umbenennung übersteht."""
        if entry := self.entries.get(entity_id):
            return f"reg:{entry.id}"
        state = self.states.get(entity_id)
        if state is not None and (unique := state.attributes.get("id")):
            return f"{entity_id.split('.', 1)[0]}:{unique}"
        return f"id:{entity_id}"

    def is_exposed(self, entity_id: str) -> bool:
        """Ob die Entität für den Sprachassistenten freigegeben ist (nur ausdrückliche Angabe)."""
        entry = self.entries.get(entity_id)
        options = entry.options if entry else {}
        return any(
            options.get(assistant, {}).get("should_expose") is True
            for assistant in ("conversation", "cloud.alexa", "cloud.google_assistant")
        )

    def unregistered(self, domain: str, name: str) -> list[str]:
        """Entitäten ohne Eintrag in der Registrierung, die aus diesem Namen entstanden sind."""
        if self._loose is None:
            self._loose = {}
            for entity_id in self.states:
                if entity_id not in self.entries:
                    for key in {entity_id, re.sub(r"_\d+$", "", entity_id)}:
                        self._loose.setdefault(key, []).append(entity_id)
        found = sorted(self._loose.get(f"{domain}.{slug(name)}", ()), key=lambda x: (len(x), x))
        # „Raum 2“ ist nicht der zweite „Raum“: Eine Nummer hängt HA nur bei gleichem Namen an.
        exact = [x for x in found if self.states[x].attributes.get("friendly_name") == name]
        return exact or [x for x in found if x == f"{domain}.{slug(name)}"]

    def resolve(self, domain: str, platform: str, unique_id: Any, name: Any) -> str | None:
        """In YAML angelegte Entität ihrer Entitäts-ID zuordnen."""
        if unique_id is not None:
            if found := self.by_unique.get((domain, platform, str(unique_id))):
                return found
        if isinstance(name, str) and name and "{" not in name:
            if found := self.by_original_name.get((domain, platform, name)):
                return found
            candidate = f"{domain}.{slug(name)}"
            if candidate in self.known.entities:
                entry = self.entries.get(candidate)
                if entry is None or entry.platform == platform:
                    return candidate
        return None

    def names(self) -> dict[str, str]:
        """ID → Name für die Erklärtexte (Entitäten, Geräte, Bereiche, Etagen, Labels)."""
        result = {entity_id: self.name_of(entity_id) for entity_id in self.known.entities}
        for registry_id, entity_id in self.known.registry_ids.items():
            result[registry_id] = result[entity_id]
        for device_id in self.devices:
            result[device_id] = result[f"device:{device_id}"] = self.device_name(device_id)
        for entity_id, state in self.states.items():
            for key, attribute in (("unit", "unit_of_measurement"), ("class", "device_class")):
                if isinstance(value := state.attributes.get(attribute), str) and value:
                    result[f"{key}:{entity_id}"] = value
            if entity_id.startswith("person.") and (user := state.attributes.get("user_id")):
                result[f"user:{user}"] = result.get(entity_id, entity_id)
        for area in self.snap.areas:
            result[f"area:{area.id}"] = area.name
            result.setdefault(area.id, area.name)
        for floor in self.snap.floors:
            result[f"floor:{floor.floor_id}"] = floor.name
            result.setdefault(floor.floor_id, floor.name)
        for label in self.snap.labels:
            result[f"label:{label.label_id}"] = label.name
            result.setdefault(label.label_id, label.name)
        return result

    def vocabulary(self) -> set[str]:
        """Wörter, die die Anlage selbst benutzt. Als Wert allein sind sie kein Geheimnis."""
        words: set[str] = {*self.snap.loaded_domains, *self.known.domains}
        for service in self.snap.services:
            words |= {service, *service.split(".", 1)}
        for items in (self.snap.areas, self.snap.floors, self.snap.labels, self.snap.devices):
            words |= {str(item.name) for item in items if item.name}
        words |= {name for name, _icon in self.snap.categories.values()}
        words |= set(self.snap.integration_names.values())
        words.add(self.snap.location)
        common: Counter[str] = Counter()
        for entity_id in self.known.entities:
            name = self.name_of(entity_id)
            common.update({*name.lower().split(), *entity_id.split(".", 1)[-1].split("_")})
            state = self.states.get(entity_id)
            for key in ("options", "hvac_modes", "preset_modes", "fan_modes", "effect_list"):
                values = state.attributes.get(key) if state is not None else None
                if isinstance(values, (list, tuple)):
                    words |= {str(v) for v in values}
        # Ein einzelner Name könnte ein Passwort enthalten, ein häufiges Wort nicht.
        words |= {word for word, count in common.items() if count >= 3}
        return words

    def devices_by_domain(self) -> dict[str, set[str]]:
        """Geräte je Integration, über Entitäten und Konfigurationseinträge."""
        devices: dict[str, set[str]] = defaultdict(set)
        for entity in self.snap.entities:
            if entity.device_id:
                devices[entity.platform].add(entity.device_id)
        for device in self.snap.devices:
            for entry_id in _config_entries(device):
                if entry := self.config_entries.get(entry_id):
                    devices[entry.domain].add(device.id)
        return devices

    def integrations(self) -> list[dict[str, Any]]:
        """Übersicht der eingerichteten Integrationen."""
        entries: dict[str, int] = defaultdict(int)
        devices = self.devices_by_domain()
        entities: dict[str, int] = defaultdict(int)
        for entry in self.snap.entries:
            entries[entry.domain] += 1
        for entity in self.snap.entities:
            entities[entity.platform] += 1
        result = [
            {
                "domain": domain,
                "name": self.snap.integration_names.get(domain, domain),
                "entries": entries.get(domain, 0),
                "devices": len(devices.get(domain, ())),
                "entities": entities.get(domain, 0),
                "link": f"/config/integrations/integration/{quote(domain, safe='')}"
                if domain in entries
                else None,
            }
            for domain in entries.keys() | entities.keys()
            if domain != DOMAIN
        ]
        return sorted(result, key=lambda i: str(i["name"]).lower())

    def persons_and_places(self) -> tuple[list[str], list[str]]:
        """Namen für die Decknamen in der öffentlichen Fassung."""
        people = [self.name_of(e) for e in self.states if e.startswith("person.")]
        places = [self.name_of(e) for e in self.states if e.startswith("zone.")]
        if self.snap.location:
            places.append(self.snap.location)
        return sorted(set(people)), sorted(set(places))


def slug(text: str) -> str:
    """Kennung, die HA aus einem Namen macht."""
    return slugify(str(text))


def object_link(kind: str, object_id: str, unique_id: Any, file: str | None) -> str | None:
    """Direktlink zur passenden Seite in HA."""

    def part(value: Any) -> str:
        return quote(str(value), safe="")

    if kind == "automation":
        if file == "automations.yaml" and unique_id:
            return f"/config/automation/edit/{part(unique_id)}"
        return f"/config/automation/show/{part(object_id)}"
    if kind == "script":
        if file == "scripts.yaml" and unique_id:
            return f"/config/script/edit/{part(unique_id)}"
        return f"/config/script/show/{part(object_id)}"
    if kind == "scene":
        return (
            f"/config/scene/edit/{part(unique_id)}" if file == "scenes.yaml" and unique_id else None
        )
    if kind == "device":
        return f"/config/devices/device/{part(object_id.removeprefix('device:'))}"
    if kind == "area":
        return f"/config/areas/area/{part(object_id)}"
    if kind == "helper":
        return "/config/helpers"
    return None
