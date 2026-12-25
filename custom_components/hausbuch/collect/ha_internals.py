"""Die einzige Stelle mit Zugriff auf interne Strukturen von Home Assistant.

Jeder Zugriff ist abgesichert: Fehlt etwas oder heißt es in einer neuen HA-Version anders,
liefert die Funktion weniger, bricht aber nicht ab.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import json
import logging
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.helpers.system_info import async_get_system_info
from homeassistant.util.yaml import Secrets
from homeassistant.util.yaml.loader import load_yaml

from ..const import STORAGE_HELPERS
from ..models import LogicItem, YamlTree
from .redact import SECRETS_FILE, Secret, SecretMarker

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Positivliste: nur diese Dateien unter .storage werden je geöffnet. Zugangsdaten
# (auth, core.config_entries, cloud, mobile_app …) gehören ausdrücklich nicht dazu.
STORAGE_ALLOWLIST = frozenset({*STORAGE_HELPERS, "energy", "knx/config_store.json"})

_MAX_FILE_SIZE = 4 * 1024 * 1024
_ENV_VAR = re.compile(r"!env_var\s+([A-Za-z_]\w*)")


def logic_items(hass: HomeAssistant, domain: str) -> list[LogicItem] | None:
    """Automationen oder Skripte, wie HA sie geladen hat. ``None``: nicht lesbar."""
    component = hass.data.get(domain)
    if component is None:
        return []
    try:
        entities = list(component.entities)
    except AttributeError, TypeError:
        return None
    items: list[LogicItem] = []
    for entity in entities:
        try:
            raw = getattr(entity, "raw_config", None)
            blueprint = getattr(entity, "referenced_blueprint", None)
            file, line = declared_at(hass, domain, raw, blueprint)
            items.append(
                LogicItem(
                    entity_id=entity.entity_id,
                    kind=domain,
                    name=str(entity.name or entity.entity_id),
                    unique_id=entity.unique_id,
                    config=raw,
                    inputs=getattr(entity, "raw_blueprint_inputs", None),
                    blueprint=blueprint,
                    file=file,
                    line=line,
                    broken=getattr(entity, "_validation_error", None) is not None,
                )
            )
        except Exception:  # ein kaputtes Objekt darf den Lauf nicht beenden
            _LOGGER.debug("Objekt in %s nicht lesbar", domain, exc_info=True)
    return items


# Vorgehen (Datei und Zeile aus den Schlüsseln, Blueprint-Schlüssel übergehen) nach
# homeassistant-ai/ha-mcp, custom_components/ha_mcp_tools/loaded_config.py
# MIT License, Copyright (c) 2024 Julien
def declared_at(
    hass: HomeAssistant, domain: str, raw: Any, blueprint: str | None
) -> tuple[str | None, int | None]:
    """Datei (relativ zum Konfigurationsordner) und Zeile einer Definition."""
    if not isinstance(raw, Mapping):
        return None, None
    skip = None
    if blueprint:
        skip = os.path.normpath(hass.config.path("blueprints", domain, blueprint))
    for path, line in positions(raw):
        if not (skip and os.path.normpath(path) == skip):
            return relative_path(hass.config.config_dir, path), line
    return None, None


def positions(node: Mapping[Any, Any]) -> list[tuple[str, int | None]]:
    """Fundorte eines YAML-Eintrags, der beste zuerst.

    Was über einen Anker (``<<: *vorlage``) hereinkommt, trägt die Zeile des Ankers, und zwar
    auch dann am Schlüssel, wenn der Wert hier überschrieben ist. Kennung und Name schreibt man
    immer an Ort und Stelle, deshalb zählt zuerst die Zeile ihrer Werte.
    """
    marks = [node[key] for key in ("id", "alias") if key in node]
    result = []
    for mark in (*marks, *node):
        path = getattr(mark, "__config_file__", None)
        line = getattr(mark, "__line__", None)
        if isinstance(path, str) and os.path.basename(path) != SECRETS_FILE:
            result.append((path, line if isinstance(line, int) else None))
    return result


def relative_path(config_dir: str, path: str) -> str:
    """Pfad relativ zum Konfigurationsordner, sonst nur der Dateiname."""
    relative = os.path.relpath(path, config_dir)
    return os.path.basename(path) if relative.startswith(os.pardir) else relative


def node_position(config_dir: str, node: Any) -> tuple[str | None, int | None]:
    """Fundort eines Knotens aus der eigenen YAML-Ladung."""
    if isinstance(node, Mapping):
        for path, line in positions(node):
            if line is not None:
                return relative_path(config_dir, path), line
    path = getattr(node, "__config_file__", None)
    line = getattr(node, "__line__", None)
    if isinstance(path, str):
        return relative_path(config_dir, path), line if isinstance(line, int) else None
    return None, None


def scene_states(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """Szenen von HA selbst: Entität → gewünschter Zustand."""
    platform = hass.data.get("homeassistant_scene")
    result: dict[str, dict[str, Any]] = {}
    for entity_id, entity in dict(getattr(platform, "entities", None) or {}).items():
        try:
            if getattr(entity, "from_service", False):
                continue
            config = entity.scene_config
            result[entity_id] = {
                "id": config.id,
                "name": config.name,
                "entities": {
                    state_id: {"state": state.state, **dict(state.attributes)}
                    for state_id, state in config.states.items()
                },
            }
        except AttributeError:
            continue
    return result


async def dashboards(hass: HomeAssistant) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """Alle Dashboards (Speicher und YAML) mit Konfiguration, dazu die nicht lesbaren."""
    data = hass.data.get("lovelace")
    configs = getattr(data, "dashboards", None)
    if not isinstance(configs, Mapping):
        return [], [("lovelace", "missing")]
    found: list[dict[str, Any]] = []
    problems: list[tuple[str, str]] = []
    for url_path, dashboard in list(configs.items()):
        path = url_path or "lovelace"
        meta = getattr(dashboard, "config", None) or {}
        entry = {
            "url_path": path,
            "title": meta.get("title") or path,
            "icon": meta.get("icon"),
            "mode": getattr(dashboard, "mode", "storage"),
            "file": meta.get("filename"),
            "config": None,
        }
        try:
            entry["config"] = await dashboard.async_load(False)
        except Exception as err:  # auto-erzeugt, Datei fehlt, YAML kaputt  # noqa: BLE001
            automatic = type(err).__name__ == "ConfigNotFound" and entry["mode"] == "storage"
            if automatic and url_path is None and "lovelace" in configs:
                continue
            problems.append((str(entry["title"]), "auto" if automatic else "error"))
        found.append(entry)
    return found, problems


def live_bindings(hass: HomeAssistant) -> dict[str, list[str]]:
    """Welche MQTT-Topics und Modbus-Register hinter geladenen Entitäten stehen."""
    result: dict[str, list[str]] = {}
    platforms = hass.data.get("entity_platform")
    if not isinstance(platforms, Mapping):
        return result
    for name in ("mqtt", "modbus"):
        for platform in list(platforms.get(name) or ()):
            for entity_id, entity in list((getattr(platform, "entities", None) or {}).items()):
                try:
                    targets = _mqtt_topics(entity) if name == "mqtt" else _modbus_address(entity)
                except AttributeError, TypeError, ValueError:
                    continue
                if targets:
                    result[entity_id] = targets
    return result


def _mqtt_topics(entity: Any) -> list[str]:
    config = getattr(entity, "_config", None)
    if not isinstance(config, Mapping):
        return []
    topics = {
        str(value)
        for key, value in config.items()
        if isinstance(value, str)
        and (key == "topic" or str(key).endswith("_topic"))
        and key != "json_attributes_topic"
    }
    return [f"ext:mqtt:{topic}" for topic in sorted(topics)]


def _modbus_address(entity: Any) -> list[str]:
    address = getattr(entity, "_address", None)
    if address is None:
        return []
    hub = getattr(getattr(entity, "_hub", None), "name", None) or "modbus"
    unit = getattr(entity, "_device_address", None)
    return [modbus_target(hub, unit, address)]


def modbus_target(hub: Any, unit: Any, address: Any) -> str:
    """Einheitliche Kennung für ein Modbus-Register."""
    return f"ext:modbus:{hub}/{1 if unit in (None, 0, '') else unit}/{address}"


def apps(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Installierte Apps mit allen Angaben des Supervisors. Enthält Geheimnisse."""
    from homeassistant.components.hassio.coordinator import get_addons_info

    return [
        {**info, "slug": info.get("slug") or slug}
        for slug, info in (get_addons_info(hass) or {}).items()
        if info
    ]


def custom_descriptions(hass: HomeAssistant) -> dict[str, str]:
    """Kurzbeschreibungen nachinstallierter Integrationen aus dem Marketplace (früher HACS)."""
    found: dict[str, str] = {}
    for store in ("marketplace", "hacs"):
        try:
            sources = [
                getattr(e, "runtime_data", None) for e in hass.config_entries.async_entries(store)
            ]
            sources.append(hass.data.get(store))
            for source in sources:
                pool = getattr(source, "repositories", None)
                downloaded = getattr(pool, "list_installed", None) or getattr(
                    pool, "list_downloaded", None
                )
                for repository in downloaded or ():
                    data = repository.data
                    if data.domain and data.description:
                        found.setdefault(str(data.domain), str(data.description)[:500])
        except Exception:
            _LOGGER.debug("%s liefert keine Beschreibungen", store, exc_info=True)
    return found


def preferred_ai_entity(hass: HomeAssistant) -> str | None:
    """Die in HA eingestellte Entität für KI-Textaufgaben."""
    preferences = hass.data.get("ai_task_preferences")
    entity_id = getattr(preferences, "gen_data_entity_id", None)
    return entity_id if isinstance(entity_id, str) else None


class _MarkingSecrets(Secrets):
    """Liefert statt des Geheimnisses einen Marker und merkt sich den echten Wert."""

    def __init__(self, config_dir: Path) -> None:
        super().__init__(config_dir)
        self.values: list[Secret] = []

    def get(self, requester_path: str, secret: str) -> Any:
        """Wert nachschlagen, aber nur den Platzhalter herausgeben."""
        self.values.append(Secret(secret, super().get(requester_path, secret)))
        return SecretMarker()


def load_yaml_tree(config_dir: str) -> YamlTree:
    """Die YAML-Konfiguration ein zweites Mal laden, Geheimnisse bleiben draußen.

    Läuft im Executor. Ergebnis sind configuration.yaml und jede Paketdatei getrennt.
    """
    tree = YamlTree()
    root = Path(config_dir)
    secrets = _MarkingSecrets(root)
    main = root / "configuration.yaml"
    try:
        config = load_yaml(str(main), secrets)
    except FileNotFoundError:
        tree.errors.append(("configuration.yaml", "missing"))
        return tree
    except Exception as err:  # noqa: BLE001
        tree.errors.append(("configuration.yaml", type(err).__name__))
        config = None
    if isinstance(config, Mapping):
        core = config.get("homeassistant")
        packages = core.get("packages") if isinstance(core, Mapping) else None
        tree.parts.append(("", {k: v for k, v in config.items() if k != "homeassistant"}))
        if isinstance(packages, Mapping):
            for name, content in packages.items():
                if isinstance(content, Mapping):
                    tree.parts.append((str(name), content))
    # Auch Geheimnisse, die gerade niemand verwendet, dürfen nirgends auftauchen.
    unused, broken = read_secrets(config_dir)
    secrets.values.extend(unused)
    tree.errors.extend((name, "secrets") for name in broken)
    tree.secret_values = secrets.values
    return tree


def read_secrets(config_dir: str) -> tuple[list[Secret], list[str]]:
    """Alle Werte aus den ``secrets.yaml`` und die Dateien, die nicht lesbar sind."""
    root = Path(config_dir)
    values: list[Secret] = []
    broken: list[str] = []
    for path in {root / "secrets.yaml", *root.glob("*/secrets.yaml")}:
        try:
            content = load_yaml(str(path))
        except FileNotFoundError:
            continue
        except Exception:  # noqa: BLE001
            broken.append(path.name)
            continue
        if isinstance(content, Mapping):
            values += [Secret(str(name), value) for name, value in content.items()]
    return values, broken


def read_texts(config_dir: str, files: Iterable[str], tree: YamlTree) -> None:
    """Rohtext der YAML-Dateien lesen (für Kommentare). Läuft im Executor."""
    root = Path(config_dir).resolve()
    for name in sorted(set(files)):
        path = (root / name).resolve()
        if path.name == "secrets.yaml" or not path.is_relative_to(root):
            continue
        try:
            if path.stat().st_size > _MAX_FILE_SIZE:
                continue
            text = path.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            continue
        for variable in _ENV_VAR.findall(text):
            if value := os.environ.get(variable):
                tree.secret_values.append(Secret(variable, value))
        tree.texts[name] = text.splitlines()


def read_storage(config_dir: str) -> dict[str, Any]:
    """Erlaubte Dateien unter .storage lesen. Läuft im Executor."""
    result: dict[str, Any] = {}
    for name in sorted(STORAGE_ALLOWLIST):
        path = Path(config_dir) / ".storage" / name
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            continue
        if isinstance(raw, Mapping) and "data" in raw:
            result[name] = raw["data"]
    return result


def read_pyscript(config_dir: str) -> dict[str, str]:
    """Quelltexte unter pyscript/ lesen. Läuft im Executor."""
    root = Path(config_dir) / "pyscript"
    result: dict[str, str] = {}
    if not root.is_dir():
        return result
    for path in sorted(root.rglob("*.py"))[:500]:
        relative = path.relative_to(root)
        if any(part.startswith(("#", ".")) or part == "modules" for part in relative.parts):
            continue
        try:
            if path.stat().st_size <= _MAX_FILE_SIZE:
                result[f"pyscript/{relative.as_posix()}"] = path.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            continue
    return result


async def system_facts(hass: HomeAssistant) -> dict[str, Any]:
    """Angaben für den Notfall. Jede darf fehlen, das Kennwort der Sicherung wird nie gelesen."""
    facts: dict[str, Any] = {"version": HA_VERSION, "outside": hass.config.external_url}
    try:
        facts["type"] = (await async_get_system_info(hass)).get("installation_type")
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Art der Installation unbekannt: %s", type(err).__name__)
    try:
        api = hass.config.api
        # Im Container ohne Host-Netz ist das eine interne Adresse, die im Haus niemand erreicht.
        inner = facts.get("type") == "Home Assistant Container" and re.match(
            r"172\.(1[6-9]|2\d|3[01])\.", str(getattr(api, "local_ip", ""))
        )
        if api is not None and not inner:
            facts["ip"] = api.local_ip
            scheme = "https" if api.use_ssl else "http"
            facts["inside"] = f"{scheme}://{api.local_ip}:{api.port}"
        facts["inside"] = hass.config.internal_url or facts.get("inside")
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Adresse unbekannt: %s", type(err).__name__)
    if "backup" in hass.config.components:
        try:
            from homeassistant.components.backup import async_get_manager

            config = async_get_manager(hass).config.data
            agents = list(config.create_backup.agent_ids)
            protected = [getattr(config.agents.get(agent), "protected", True) for agent in agents]
            facts["backup"] = {
                "last": config.last_completed_automatic_backup,
                "agents": agents,
                "encrypted": config.create_backup.password is not None and any(protected)
                if agents
                else None,
            }
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Sicherungen unbekannt: %s", type(err).__name__)
    return facts
