"""Integrationen und Apps: was sie tun, wie sie eingerichtet sind, was sie liefern und wer sie nutzt.

Hier steht keine Liste bekannter Integrationen. Alles stammt aus Angaben, die Home Assistant für
jede Integration und jede App bereithält: Manifest, Beschriftungen der Einrichtungsdialoge,
Geräte, Entitäten, Aktionen, bei Apps die Angaben des Supervisors. So erscheint auch, was es heute
noch nicht gibt. Fehlt eine Angabe, fehlt der Satz dazu; geraten wird nichts.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Container, Iterable, Iterator, Mapping
import re
from typing import Any
from urllib.parse import quote

from ..collect.access import ENTRY_FILE, entry_link
from ..collect.redact import REDACTED, RedactionContext, is_sensitive_field, redact, scrub_text
from ..const import DOMAIN, LOGIC_KINDS
from ..models import Snapshot
from .i18n import grouped, t

_MAX_SETTINGS = 40
_MAX_SETUPS = 40
_MAX_LIST = 60
_MAX_VALUE = 200
# Felder im Aufbau von Automationen, die eine Integration beim Namen nennen.
_NAMING = frozenset({"action", "service", "trigger", "platform", "condition", "event_type"})
# Aktionen, die nichts steuern, sondern neu laden oder nur Auskunft geben.
_PASSIVE = re.compile(
    r"^(reload|see|get_|record|snapshot|enable_|disable_|start_|play_stream|turn_o)"
)
# Reine Anzeige, auch wenn eine Integration dafür eigene Aktionen wie „zurücksetzen“ anbietet.
_READ_ONLY = frozenset(
    "sensor binary_sensor weather event image sun zone person device_tracker geo_location "
    "air_quality tag plant".split()
)
_NOT_LISTED = frozenset({DOMAIN, "homeassistant", "default_config", "frontend", "http", "config"})
_RIGHTS = (
    "homeassistant_api",
    "hassio_api",
    "docker_api",
    "full_access",
    "host_network",
    "usb",
    "uart",
    "gpio",
    "video",
    "audio",
)


# Im Zugangsteil einer Einrichtung stehen Passwörter, und nicht jedes Feld heißt auch so. Gezeigt
# wird dort nur, was am Feldnamen oder am Wert erkennbar harmlos ist, sonst allein der Feldname.
_OPEN_FIELDS = frozenset(
    "host hostname ip ip_address address port url base_url broker name model type mode protocol "
    "device usb_path baudrate path filename folder country country_code region language currency "
    "unit unit_id slave slave_id scan_interval interval timeout ssl verify_ssl tls entity_id "
    "entities area zone radius discovery discovery_prefix connection_type transport version "
    "chat_model llm_hass_api location_name calendar_name todo_list_name station station_id "
    "station_name site api_provider "
    "topic topic_prefix mqtt_topic discovery_topic tunnel_endpoint_ia individual_address multicast_group multicast_port local_ip".split()
)
_OPEN_VALUE = re.compile(
    r"^(?:\d{1,3}(?:\.\d{1,3}){3}|[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63})*\.(?:local|lan|home|fritz\.box)"
    r"|https?://[a-z0-9.\-]{1,100}(?::\d{1,5})?/?|\d{1,4}(?:[.,]\d+)? ?(?:k?W|k?Wh|A|V|%|°C|s|min)"
    r"|/dev/[\w/.:-]+|[a-z_]+\.[a-z0-9_]+)$"
)


# Reine Mengen und Zeiten, auch wenn „tokens“ nach Zugang klingt.
_AMOUNT = re.compile(
    r"(?:^|_)(?:max_?tokens|tokens|budget|threshold|limit|size|count|timeout|interval|duration|"
    r"seconds|minutes|hours|days|port)$"
)


def _is_amount(name: str, value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and bool(_AMOUNT.search(name.lower()))
    )


def _harmless(name: str, value: Any, known: Container[str]) -> bool:
    """Darf ein Wert aus dem Zugangsteil im Buch stehen?"""
    if isinstance(value, bool) or name.lower() in _OPEN_FIELDS or _is_amount(name, value):
        return True
    if isinstance(value, (int, float)):
        return abs(value) < 1000
    if isinstance(value, str):
        # Eine Kennung mit Punkt zählt nur, wenn es die Entität gibt.
        found = _OPEN_VALUE.match(value)
        return bool(found) and (not re.match(r"^[a-z_]+\.[a-z0-9_]+$", value) or value in known)
    if isinstance(value, (list, tuple, set)):
        return all(_harmless(name, v, known) for v in value)
    return False


def _hide(value: Any, names: Container[str]) -> Any:
    """Werte der als Passwort gekennzeichneten Felder ersetzen, auch verschachtelt."""
    if isinstance(value, Mapping):
        return {k: REDACTED if k in names else _hide(v, names) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_hide(v, names) for v in value]
    return value


def _password_fields(schema: Any) -> set[str]:
    """Felder, die eine App selbst als Passwort kennzeichnet."""
    found: set[str] = set()
    for field in schema if isinstance(schema, (list, tuple)) else ():
        if isinstance(field, Mapping):
            if field.get("type") == "password" or field.get("format") == "password":
                found.add(str(field.get("name")))
            found |= _password_fields(field.get("schema"))
    return found


def _text(value: Any, language: str) -> str:
    """Einstellung lesbar machen."""
    if isinstance(value, bool):
        return t(language, "part.yes" if value else "part.no")
    if isinstance(value, Mapping):
        return ", ".join(f"{k}: {_text(v, language)}" for k, v in value.items())
    if isinstance(value, (list, tuple, set)):
        return ", ".join(_text(v, language) for v in value)
    return str(value)


def _setting(
    name: str, label: str | None, value: Any, context: RedactionContext, language: str
) -> dict[str, Any] | None:
    """Eine Einstellung mit Beschriftung. Heikles behält den Namen, verliert aber den Wert."""
    if value is None or value in ("", [], {}):
        return None
    shown = label or name
    if isinstance(value, bool) or _is_amount(name, value):
        return {"name": name, "label": shown, "value": _text(value, language)}
    clean = redact({name: value}, context=context)[name]
    text = " ".join(_text(clean, language).split())
    # Verrät erst die Beschriftung, dass es um ein Passwort geht, zählt das genauso.
    hidden = (
        REDACTED in text
        or is_sensitive_field(re.sub(r"[^\w]+", "_", shown))
        or REDACTED in scrub_text(f"{shown}: {text}", context)
    )
    if hidden:
        return {"name": name, "label": shown, "value": None}
    return {"name": name, "label": shown, "value": text[:_MAX_VALUE] + ("…" * (len(text) > 200))}


class _Labels:
    """Beschriftungen aus den Einrichtungsdialogen, nach Integration und Feldname."""

    def __init__(self, translations: Mapping[str, str]) -> None:
        self.fields: dict[tuple[str, str], str] = {}
        self.titles: dict[str, str] = {}
        self.actions: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        self.choices: dict[str, dict[str, str]] = defaultdict(dict)
        for key, text in translations.items():
            parts = key.split(".")
            if len(parts) < 3 or parts[0] != "component" or not isinstance(text, str):
                continue
            domain = parts[1]
            if parts[2] == "title":
                self.titles[domain] = text
            elif parts[2] == "services" and len(parts) == 5 and parts[4] in ("name", "description"):
                self.actions[domain, parts[3]][parts[4]] = text
            elif parts[2] == "selector" and len(parts) == 6 and parts[4] == "options":
                self.choices[domain].setdefault(parts[5], text)
            elif parts[2] in ("config", "options", "config_subentries") and "data" in parts:
                at = parts.index("data")
                if at + 2 == len(parts) and "[%key" not in text:
                    self.fields.setdefault((domain, parts[-1]), text)

    def field(self, domain: str, name: str) -> str | None:
        return self.fields.get((domain, name))

    def kind(self, domain: str) -> str:
        return self.titles.get(domain) or domain.replace("_", " ")


def _walk_names(node: Any) -> Iterator[str]:
    """Alle Aktionen, Auslöser- und Bedingungsarten in einer Konfiguration."""
    if isinstance(node, Mapping):
        if "device_id" in node and isinstance(node.get("domain"), str):
            yield node["domain"]
        for key, value in node.items():
            if key in _NAMING and isinstance(value, str) and "{" not in value:
                yield value
            else:
                yield from _walk_names(value)
    elif isinstance(node, (list, tuple)):
        for value in node:
            yield from _walk_names(value)


def _yaml_sections(snap: Snapshot) -> dict[str, list[tuple[str, Any]]]:
    """YAML-Abschnitte je Integration, auch ``sensor: - platform: xyz``."""
    found: dict[str, list[tuple[str, Any]]] = defaultdict(list)
    for package, part in snap.yaml.parts:
        for key, value in part.items():
            domain = str(key).split(" ", 1)[0]
            found[domain].append((package, value))
            for item in value if isinstance(value, list) else ():
                if isinstance(item, Mapping) and isinstance(platform := item.get("platform"), str):
                    found[platform].append((package, {domain: [item]}))
    return found


def _count_items(value: Any) -> dict[str, int]:
    """Wie viele Einträge ein YAML-Abschnitt je Unterpunkt hat."""
    if isinstance(value, list):
        merged: Counter[str] = Counter()
        for item in value:
            if isinstance(item, Mapping):
                merged.update(_count_items(item))
        return dict(merged)
    if not isinstance(value, Mapping):
        return {}
    return {str(k): len(v) for k, v in value.items() if isinstance(v, (list, Mapping)) and v}


class PartBuilder:
    """Baut die Angaben zu allen Integrationen und Apps."""

    def __init__(
        self,
        snap: Snapshot,
        context: RedactionContext,
        full: Mapping[str, dict[str, Any]],
        users: Callable[[str], Iterable[str]],
        devices_of: Mapping[str, set[str]],
        file_of: Callable[[Any], tuple[str | None, int | None]],
    ) -> None:
        self.snap = snap
        self.context = context
        self.language = snap.language
        self.full = full
        self.users = users
        self.devices_of = devices_of
        self.file_of = file_of
        self.labels = _Labels(snap.translations)
        self.sections = _yaml_sections(snap)
        names: dict[str, dict[str, None]] = defaultdict(dict)
        for object_id, obj in full.items():
            if obj["kind"] in (*LOGIC_KINDS, "external"):
                for name in _walk_names(obj["config"]):
                    names[name][object_id] = None
        self.entities: dict[str, list[Any]] = defaultdict(list)
        for entity in snap.entities:
            self.entities[entity.platform].append(entity)
        self.entries: dict[str, list[Any]] = defaultdict(list)
        for entry in snap.entries:
            self.entries[entry.domain].append(entry)
        self.known = {*self.entries, *self.entities, *snap.integrations}
        self.names_used: dict[str, dict[str, None]] = defaultdict(dict)
        for name, places in names.items():
            self.names_used[self._owner(name)].update(places)
        self.states = {e.entity_id for e in snap.entities}
        # Bedienbar ist eine Art von Entität, wenn HA für sie echte Aktionen kennt.
        self.operable: set[str] = {"light", "switch", "fan", "siren", "climate", "input_boolean"}
        for service in snap.services:
            domain, action = service.split(".", 1)
            if domain not in _READ_ONLY and not _PASSIVE.match(action):
                self.operable.add(domain)

    def domains(self) -> list[str]:
        """Alles, was eingerichtet ist, Entitäten liefert oder in YAML steht."""
        own = {
            d
            for d in self.sections
            if d in self.snap.integrations
            and self.snap.integrations[d].get("type") not in ("entity", "helper")
        }
        found = self.entries.keys() | self.entities.keys() | own
        found = found - _NOT_LISTED - {*LOGIC_KINDS}
        return sorted(found, key=lambda d: self._name(d).casefold())

    def _name(self, domain: str) -> str:
        info = self.snap.integrations.get(domain) or {}
        return str(
            # Übersetzter Name wie in den Einstellungen von Home Assistant.
            self.labels.titles.get(domain)
            or info.get("name")
            or self.snap.integration_names.get(domain)
            or self.labels.kind(domain)
        )

    def _clean(self, value: Any) -> str:
        return scrub_text(str(value or ""), self.context)

    # ---- Integration --------------------------------------------------------------------

    def _choice(self, domain: str, name: str, label: str | None, value: Any) -> str | None:
        """Text einer Auswahl, die der Dialog selbst anbietet. So etwas ist nie geheim."""
        if not isinstance(value, str) or is_sensitive_field(name):
            return None
        if is_sensitive_field(re.sub(r"[^\w]+", "_", label or "")):
            return None
        return self.labels.choices.get(domain, {}).get(value)

    def _settings(self, domain: str, options: Any, data: Any) -> list[dict[str, Any]]:
        """Optionen vollständig, Zugangsteil nur, soweit ein Dialog danach gefragt hat.

        Was eine Integration ungefragt ablegt (Sitzungen, Kennungen), hat keine Beschriftung und
        bleibt außen vor.
        """
        found: dict[str, dict[str, Any]] = {}
        for source, needs_label in ((options, False), (data, True)):
            if not isinstance(source, Mapping):
                continue
            for name, value in source.items():
                label = self.labels.field(domain, str(name))
                if str(name) in found or (needs_label and label is None):
                    continue
                choice = self._choice(domain, str(name), label, value)
                if choice:
                    found[str(name)] = {
                        "name": str(name),
                        "label": self._clean(label or name),
                        "value": choice,
                    }
                    continue
                item = _setting(
                    str(name),
                    self._clean(label) if label else None,
                    value,
                    self.context,
                    self.language,
                )
                if item and needs_label and not _harmless(str(name), value, self.states):
                    item["value"] = None
                if item:
                    found[str(name)] = item
        return list(found.values())[:_MAX_SETTINGS]

    def _setups(self, domain: str) -> list[dict[str, Any]]:
        result = []
        for entry in self.entries[domain][:_MAX_SETUPS]:
            state = getattr(entry.state, "value", str(entry.state))
            if entry.disabled_by:
                state = "disabled"
            subs = getattr(entry, "subentries", None) or {}
            result.append(
                {
                    "title": self._clean(entry.title),
                    "state": state,
                    "state_text": t(self.language, f"part.state.{state}")
                    if state in _STATES
                    else state,
                    "settings": self._settings(domain, entry.options, entry.data),
                    # Fundort der verborgenen Werte, damit ein Nachfolger weiß, wo sie liegen.
                    "entry": entry.entry_id,
                    "file": ENTRY_FILE,
                    "link": entry_link(domain, entry.entry_id),
                    "reconfigure": bool(getattr(entry, "supports_reconfigure", False)),
                    "parts": [
                        {
                            "title": self._clean(sub.title),
                            "settings": self._settings(domain, None, sub.data),
                        }
                        for sub in list(subs.values())[:_MAX_LIST]
                    ],
                }
            )
        return result

    def _yaml(self, domain: str) -> list[dict[str, Any]]:
        merged: dict[tuple[str | None, int | None], Counter[str]] = {}
        for _package, value in self.sections.get(domain, ()):
            place = self.file_of(value)
            merged.setdefault(place, Counter()).update(_count_items(value))
        return [
            {"file": file, "line": line, "items": dict(items.most_common(20))}
            for (file, line), items in merged.items()
        ][:_MAX_LIST]

    def _provides(self, domain: str) -> tuple[list[dict[str, Any]], list[str], int]:
        """Arten von Entitäten mit Anzahl, bedienbare Entitäten, Zahl der abgeschalteten."""
        kinds: Counter[str] = Counter()
        controls: list[str] = []
        off = 0
        for entity in self.entities[domain]:
            if entity.disabled_by:
                off += 1
                continue
            kind = entity.entity_id.split(".", 1)[0]
            kinds[kind] += 1
            if kind in self.operable and not entity.entity_category:
                controls.append(entity.entity_id)
        rows = [
            {
                "domain": kind,
                "name": self.labels.kind(kind),
                "count": count,
                "operable": kind in self.operable,
            }
            for kind, count in kinds.most_common()
        ]
        return rows, sorted(controls), off

    def _owner(self, name: str) -> str:
        """Integration hinter einer Aktion, einem Auslöser oder einem Ereignis."""
        owner, _, rest = name.partition(".")
        # „notify.mobile_app_handy“ und das Ereignis „zha_event“ tragen den Namen vorn im Rest.
        tail = rest if owner in ("notify", "tts") else "" if rest else owner
        words = tail.split("_")
        for end in range(len(words), 0, -1):
            if (domain := "_".join(words[:end])) in self.known:
                return domain
        return owner

    def _used_by(self, domain: str) -> list[str]:
        used: dict[str, None] = dict(self.names_used.get(domain, {}))
        for entity in self.entities[domain]:
            used.update(dict.fromkeys(self.users(entity.entity_id)))
        kinds = (*LOGIC_KINDS, "helper", "dashboard")
        found = [o for o in used if o in self.full and self.full[o]["kind"] in kinds]
        return sorted(found, key=lambda o: (self.full[o]["kind"], self.full[o]["name"].casefold()))

    def _actions(self, domain: str) -> list[dict[str, str]]:
        rows = []
        for service in sorted(self.snap.services):
            owner, action = service.split(".", 1)
            if owner != domain:
                continue
            texts = self.labels.actions.get((domain, action), {})
            rows.append(
                {
                    "id": service,
                    "name": texts.get("name") or action,
                    "text": texts.get("description") or "",
                }
            )
        return rows[:_MAX_LIST]

    def _devices(self, domain: str) -> list[dict[str, Any]]:
        rows = []
        for device in self.snap.devices:
            if device.id in self.devices_of.get(domain, ()):
                model = " ".join(str(x) for x in (device.manufacturer, device.model) if x)
                rows.append(
                    {
                        "id": device.id,
                        "name": self._clean(device.name_by_user or device.name or model or "–"),
                        "model": self._clean(model),
                        "area": device.area_id,
                    }
                )
        return sorted(rows, key=lambda r: r["name"].casefold())

    def integration(self, domain: str) -> dict[str, Any]:
        """Alles über eine Integration."""
        info = self.snap.integrations.get(domain) or {}
        provides, controls, off = self._provides(domain)
        used = self._used_by(domain)
        devices = self._devices(domain)
        setups = self._setups(domain)
        yaml = self._yaml(domain)
        sentences = []
        if about := info.get("description"):
            sentences.append(t(self.language, "part.vendor", text=self._clean(about).rstrip(". ")))
        if (kind := info.get("type")) in _TYPES:
            sentences.append(t(self.language, f"part.type.{kind}"))
        if (reach := str(info.get("iot_class") or "")) in _REACH:
            sentences.append(t(self.language, f"part.reach.{_REACH[reach]}"))
        if provides:
            shown = ", ".join(f"{p['name']} ({self._n(p['count'])})" for p in provides[:6])
            more = len(provides) - 6
            sentences.append(
                t(self.language, "part.provides", items=shown)
                if more <= 0
                else t(self.language, "part.provides_more", items=shown, count=more)
            )
        if used:
            sentences.append(t(self.language, "part.used", count=len(used)))
        elif info.get("type") not in ("system", "entity") and (provides or self._actions(domain)):
            sentences.append(t(self.language, "part.unused"))
        bad = [s for s in setups if s["state"] not in ("loaded", "disabled")]
        if bad:
            sentences.append(t(self.language, "part.trouble", count=len(bad), total=len(setups)))
        return {
            "name": self._name(domain),
            "summary": " ".join(sentences) or t(self.language, "part.nothing"),
            "disabled": bool(setups) and all(s["state"] == "disabled" for s in setups),
            "link": f"/config/integrations/integration/{quote(domain, safe='')}"
            if self.entries[domain]
            else None,
            "about": {
                "domain": domain,
                "type": info.get("type"),
                "custom": bool(info) and not info.get("builtin"),
                "version": info.get("version"),
                "docs": info.get("docs"),
                "trouble": len(bad),
                "setups": setups,
                "yaml": yaml,
                "provides": provides,
                "switched_off": off,
                "controls": controls[:_MAX_LIST],
                "controls_total": len(controls),
                "devices": devices[:_MAX_LIST],
                "devices_total": len(devices),
                "actions": self._actions(domain),
                "used_by": used[:200],
                "used_total": len(used),
            },
            # Vergleichsstand: Was hieran anders ist, steht unter „Änderungen“.
            "config": {
                "version": info.get("version") if not info.get("builtin") else None,
                "setups": {
                    f"{number + 1}. {s['title']}": {
                        # Kurze Ausfälle sind keine Änderung an der Einrichtung.
                        "off": s["state"] == "disabled",
                        **{i["label"]: i["value"] for i in s["settings"]},
                    }
                    for number, s in enumerate(setups)
                },
                "yaml": {str(y["file"]): y["items"] for y in yaml},
            },
        }

    def _n(self, value: int) -> str:
        return grouped(self.language, value)

    # ---- App ----------------------------------------------------------------------------

    def _related(self, app: Mapping[str, Any]) -> list[str]:
        """Integrationen, die zu dieser App gehören: gleicher Name oder ihre Adresse."""
        slug = str(app.get("slug") or "")
        short = re.sub(r"[^a-z0-9]", "", slug.split("_", 1)[-1].lower())
        title = re.sub(r"[^a-z0-9]", "", str(app.get("name") or "").lower())
        host = str(app.get("hostname") or slug.replace("_", "-"))
        found = []
        for domain in self.domains():
            plain = re.sub(r"[^a-z0-9]", "", domain)
            named = re.sub(r"[^a-z0-9]", "", self._name(domain).lower())
            texts = [
                v
                for e in self.entries[domain]
                if isinstance(e.data, Mapping)
                for v in e.data.values()
                if isinstance(v, str) and len(v) < 300
            ]
            same = {plain, named} & {short, title}
            # „evcc_intg“ zur App „evcc“: das erste Wort ist der ganze Name der App.
            same = same or (len(short) > 3 and domain.split("_")[0] == short)
            if same or (len(host) > 4 and any(host in v for v in texts)):
                found.append(f"integration:{domain}")
        return found

    def app(self, app: Mapping[str, Any]) -> dict[str, Any]:
        """Alles über eine App (früher Add-on)."""
        lang = self.language
        words = app.get("translations") or {}
        words = words.get(lang) or words.get("en") or {}
        labels = words.get("configuration") or {} if isinstance(words, Mapping) else {}
        options = _hide(app.get("options") or {}, _password_fields(app.get("schema")))
        settings = []
        for name, value in options.items():
            label = labels.get(name) if isinstance(labels, Mapping) else None
            title = label.get("name") if isinstance(label, Mapping) else None
            item = _setting(str(name), self._clean(title) or None, value, self.context, lang)
            if item:
                settings.append(item)
        described = app.get("network_description") or {}
        ports = [
            {"port": str(port), "host": host, "text": self._clean(described.get(port))}
            for port, host in (app.get("network") or {}).items()
            if host
        ]
        state = str(getattr(app.get("state"), "value", app.get("state") or "unknown"))
        running = state == "started"
        boot = str(getattr(app.get("boot"), "value", app.get("boot") or ""))
        related = self._related(app)
        used: dict[str, None] = {}
        for other in related:
            used.update(dict.fromkeys(self._used_by(other.split(":", 1)[1])))
        about = self._clean(" ".join(str(app.get("description") or "").split())).rstrip(". ")
        sentences = [t(lang, "part.vendor", text=about)] if about else []
        sentences.append(
            t(
                lang,
                "part.app.on"
                if running
                else "part.app.error"
                if state == "error"
                else "part.app.off",
            )
        )
        if boot in ("auto", "manual"):
            sentences.append(t(lang, f"part.app.boot_{boot}"))
        if app.get("ingress_panel") or app.get("ingress"):
            sentences.append(t(lang, "part.app.page"))
        if related:
            names = ", ".join(self._name(r.split(":", 1)[1]) for r in related)
            sentences.append(t(lang, "part.app.related", names=names))
        slug = str(app.get("slug"))
        version = str(app.get("version") or "")
        return {
            "name": str(app.get("name") or slug),
            "summary": " ".join(sentences),
            "disabled": False,
            "link": f"/config/app/{quote(slug, safe='')}/info",
            "about": {
                "slug": slug,
                "state": "loaded" if running else "error" if state == "error" else "stopped",
                "version": version,
                "docs": app.get("url"),
                "settings": settings[:_MAX_SETTINGS],
                "config_link": f"/config/app/{quote(slug, safe='')}/config",
                "ports": ports[:_MAX_LIST],
                "rights": [t(lang, f"part.right.{r}") for r in _RIGHTS if app.get(r)],
                "related": related,
                "used_by": list(used)[:200],
                "used_total": len(used),
            },
            "config": {
                "version": version,
                "boot": boot,
                "options": {i["label"]: i["value"] for i in settings},
            },
        }


_STATES = frozenset(
    "loaded setup_error setup_retry not_loaded migration_error failed_unload disabled "
    "setup_in_progress unload_in_progress".split()
)
_TYPES = frozenset("device hub service helper system virtual entity hardware".split())
_REACH = {
    "local_push": "local",
    "local_polling": "local",
    "cloud_push": "cloud",
    "cloud_polling": "cloud",
    "calculated": "calculated",
    "assumed_state": "assumed",
}
