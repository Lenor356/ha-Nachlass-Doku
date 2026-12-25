"""Erzeugt eine große, vollständig erfundene Home-Assistant-Konfiguration zum Testen.

Aufruf: python make_config.py ZIELORDNER [--automations 100] [--scripts 50] [--templates 3500]

Enthalten sind UI-, Paket- und Blueprint-Abläufe, alte und neue Schreibweise, Template-Entitäten,
kaputte Verweise, Geheimnisse, Speicher- und YAML-Dashboards und eine pyscript-Datei.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml

ROOMS = ["Wohnzimmer", "Küche", "Bad", "Flur", "Büro", "Keller", "Garage", "Diele", "Gästezimmer"]
SLUGS = ["wohnzimmer", "kuche", "bad", "flur", "buro", "keller", "garage", "diele", "gastezimmer"]

# Diese Werte dürfen in keiner Ausgabe auftauchen.
SECRETS: dict[str, Any] = {
    "mqtt_password": "Erfundenes-Passwort-93x",
    "webhook": "erfundene-webhook-kennung-abc123",
    "api_token": "tok_erfunden_0123456789",
    "kamera_url": "http://wache:kamerapass77@192.0.2.44/stream",
    "tuercode": 471199,
    "alarm": "0815",
    "modbus_unit": 1,
}
HIDDEN = [
    "Erfundenes-Passwort-93x",
    "erfundene-webhook-kennung-abc123",
    "tok_erfunden_0123456789",
    "kamerapass77",
    "471199",
    "klartextpass55",
    "direkter-webhook-4242",
    "zweiter-pin-777123",
    "50.123456",
]


class Secret(str):
    """Wird als ``!secret name`` geschrieben."""


class Include(str):
    """Wird als ``!include…`` geschrieben, das Tag steht vor dem ersten Leerzeichen."""


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(Secret, lambda d, v: d.represent_scalar("!secret", str(v)))
_Dumper.add_representer(
    Include, lambda d, v: d.represent_scalar(v.split(" ")[0], v.split(" ", 1)[1])
)


def dump(data: Any) -> str:
    """YAML mit den eigenen Tags."""
    return yaml.dump(data, Dumper=_Dumper, allow_unicode=True, sort_keys=False)


def _ui_automation(number: int) -> dict[str, Any]:
    room, slug = ROOMS[number % len(ROOMS)], SLUGS[number % len(ROOMS)]
    old = number % 3 == 0
    trigger: dict[str, Any] = {
        ("platform" if old else "trigger"): "state",
        "entity_id": f"binary_sensor.bewegung_{slug}",
        "to": "on",
    }
    actions: list[dict[str, Any]] = [
        {
            ("service" if old else "action"): "light.turn_on",
            "target": {"entity_id": f"light.lampe_{slug}"},
            "data": {"brightness_pct": "{{ states('input_number.helligkeit') | int(50) }}"},
        },
        {
            "choose": [
                {
                    "conditions": [
                        {
                            "condition": "numeric_state",
                            "entity_id": f"sensor.vorlage_{number}",
                            "above": "input_number.schwelle",
                        }
                    ],
                    "sequence": [{"action": f"script.ablauf_{number % 10}"}],
                }
            ],
            "default": [{"delay": "00:00:05"}],
        },
    ]
    if number % 7 == 0:
        actions.append({"delay": {"hours": 2}})
    if number % 11 == 0:
        actions.append(
            {"action": "light.turn_off", "target": {"entity_id": f"light.gibt_es_nicht_{number}"}}
        )
    if number % 13 == 0:
        actions.append({"action": "switch.turn_on", "entity_id": "switch.pumpe", "enabled": False})
    if number % 17 == 0:
        actions.append(
            {
                "action": "notify.persistent_notification",
                "data": {"message": "{{ states('sensor.vorlage_' ~ trigger.id) }}"},
            }
        )
    item: dict[str, Any] = {
        "id": str(1700000000000 + number),
        "alias": f"{room}: Licht bei Bewegung {number}",
        ("trigger" if old else "triggers"): [trigger],
        ("condition" if old else "conditions"): ["{{ is_state('input_boolean.urlaub', 'off') }}"],
        ("action" if old else "actions"): actions,
        "mode": "restart",
    }
    if number % 4 == 0:
        item["description"] = f"Weil im {room} abends niemand den Schalter findet."
    return item


def _package(number: int) -> str:
    name = f"thema_{number}"
    data = {
        "input_boolean": {f"{name}_aktiv": {"name": f"Thema {number} aktiv"}},
        "input_number": {f"{name}_ziel": {"min": 0, "max": 100, "initial": 55}},
        "timer": {f"{name}_timer": {"duration": "01:00:00"}},
        "script": {
            f"{name}_senden": {
                "alias": f"Thema {number} senden",
                "sequence": [
                    {
                        "action": "modbus.write_register",
                        "data": {
                            "hub": "anlage",
                            "address": 5000 + number,
                            "slave": 1,
                            "value": "{{ states('input_number." + name + "_ziel') | int(0) }}",
                        },
                    },
                    {
                        "event": "thema_gesendet",
                        "event_data": {"code": Secret("tuercode"), "stufe": 1},
                    },
                ],
            }
        },
    }
    automation = dump(
        {
            "automation": [
                {
                    "id": f"{name}_start",
                    "alias": f"Thema {number} startet",
                    "trigger": [
                        {
                            "platform": "state",
                            "entity_id": f"input_boolean.{name}_aktiv",
                            "to": "on",
                            "for": "01:30:00",
                        }
                    ],
                    "action": [
                        {"service": f"script.{name}_senden"},
                        {
                            "service": "timer.start",
                            "target": {"entity_id": f"timer.{name}_timer"},
                        },
                        {
                            "service": "rest_command.melden",
                            "data": {"token": Secret("api_token"), "geraet": Secret("modbus_unit")},
                        },
                    ],
                }
            ]
        }
    )
    head, body = automation.split("\n", 1)
    return (
        dump(data)
        + f"{head}\n"
        + "  # Startet verzögert, damit kurzes Umschalten nichts auslöst.\n"
        + "  # Der alte pin: zweiter-pin-777123 gilt nicht mehr.\n"
        + "  #   - service: light.turn_on\n"
        + "".join(f"  {line}\n" if line else "\n" for line in body.splitlines())
    )


BLUEPRINT = """blueprint:
  name: Erfundene Meldung
  domain: automation
  input:
    schalter:
      name: Schalter
    pin:
      name: Pin
trigger:
  - platform: state
    entity_id: !input schalter
    to: "on"
action:
  - event: meldung
    event_data:
      wert: !input pin
      stufe: 1
"""

PYSCRIPT = '''"""Erfundenes Beispiel."""


@service
def berechne_ziel(raum="flur"):
    """Rechnet das Ziel aus, weil Templates dafür zu lang wären."""
    ziel = float(input_number.schwelle)
    state.set("sensor.vorlage_1", ziel)


@state_trigger("binary_sensor.bewegung_flur == 'on'")
def bei_bewegung():
    light.lampe_flur.turn_on()
'''


def _dashboard(templates: int) -> dict[str, Any]:
    views = []
    for index, (room, slug) in enumerate(zip(ROOMS, SLUGS, strict=True)):
        views.append(
            {
                "title": room,
                "path": slug,
                "sections": [
                    {
                        "type": "grid",
                        "cards": [
                            {"type": "tile", "entity": f"light.lampe_{slug}"},
                            {
                                "type": "entities",
                                "entities": [
                                    f"binary_sensor.bewegung_{slug}",
                                    {"entity": f"sensor.vorlage_{index}"},
                                ],
                            },
                            {
                                "type": "markdown",
                                "content": "{{ states('sensor.vorlage_"
                                + str(index + templates // 2)
                                + "') }}",
                            },
                            {
                                "type": "button",
                                "tap_action": {
                                    "action": "perform-action",
                                    "perform_action": f"script.ablauf_{index}",
                                },
                            },
                        ],
                    }
                ],
            }
        )
    views[0]["sections"][0]["cards"].append(
        {"type": "iframe", "url": "http://gast:klartextpass55@192.0.2.9/?token=abcdefgh"}
    )
    return {"views": views}


# Ein abgeschalteter Schritt, danach Ziele, die der Satz nicht beim Namen nennt
PARTLY = """
blueprint:
  name: Teils
  domain: automation
  input:
    extra:
      default: false
    ansage:
      default: []
variables:
  mit_ansage: !input extra
triggers:
  - trigger: homeassistant
    event: start
actions:
  - if: "{{ mit_ansage }}"
    then: !input ansage
  - action: "{{ 'script.thema_0_senden' if is_state('sun.sun', 'up') else 'script.thema_1_senden' }}"
"""
SPECIAL = """
template:
  - sensor:
      - name: Pegel
        state: "1"
      - name: Pegel 2
        state: "2"
automation:
  - id: teils
    alias: Teils
    use_blueprint:
      path: erfunden/teils.yaml
      input:
        ansage:
          - action: script.thema_2_senden
  - id: fremde_verbindung
    alias: Fremde Verbindung
    triggers:
      - trigger: event
        event_type: nie
    actions:
      - action: modbus.write_register
        data: {hub: anlage, address: 1, slave: 1, value: 5}
"""


def _storage(folder: Path, key: str, data: Any) -> None:
    path = folder / ".storage" / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": 1, "minor_version": 1, "key": key, "data": data}), encoding="utf-8"
    )


def make(
    folder: Path, *, automations: int = 100, scripts: int = 50, templates: int = 3500, port: int
) -> None:
    """Alle Dateien schreiben. Ein Fünftel der Abläufe landet in Paketen."""
    folder.mkdir(parents=True, exist_ok=True)
    packages = max(automations // 5, 1)
    blueprints = max(automations // 10, 1)
    ui = max(automations - packages - blueprints, 1)
    ui_scripts = max(scripts - packages, 10)

    def write(name: str, text: str) -> None:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    write("secrets.yaml", yaml.safe_dump(SECRETS, allow_unicode=True))
    items = [_ui_automation(n) for n in range(ui)]
    items.append(
        {
            "id": "1700000009999",
            "alias": "Klingel von außen",
            "triggers": [
                {"trigger": "webhook", "webhook_id": "direkter-webhook-4242"},
                {"trigger": "conversation", "command": ["Klingel aus"]},
            ],
            "conditions": [],
            "actions": [
                {
                    "action": "script.turn_on",
                    "target": {"entity_id": "script.ablauf_1"},
                    "note": "Nur leise, damit niemand aufwacht.",
                }
            ],
        }
    )
    for direction in ("on", "off"):
        items.append(
            {
                "id": f"170000000900{direction}",
                "alias": f"Pumpe {direction}",
                "triggers": [
                    {"trigger": "state", "entity_id": "input_boolean.pumpe_soll", "to": "on"}
                ],
                "actions": [
                    {"action": f"switch.turn_{direction}", "target": {"entity_id": "switch.pumpe"}}
                ],
            }
        )
    items.append(
        {
            "id": "1700000009998",
            "alias": "Kaputte Konfiguration",
            "triggers": [{"trigger": "gibt_es_nicht"}],
            "actions": [{"action": "script.fehlt_ganz"}],
        }
    )
    write("automations.yaml", dump(items))
    write(
        "scripts.yaml",
        dump(
            {
                f"ablauf_{n}": {
                    "alias": f"Ablauf {n}",
                    "sequence": [
                        {
                            "action": "homeassistant.turn_off",
                            "target": {"entity_id": [f"light.lampe_{SLUGS[n % len(SLUGS)]}"]},
                        },
                        {"action": "pyscript.berechne_ziel", "data": {"raum": "flur"}},
                    ],
                }
                for n in range(ui_scripts)
            }
        ),
    )
    write(
        "scenes.yaml",
        dump(
            [
                {
                    "id": "1700000008888",
                    "name": "Filmabend",
                    "entities": {
                        "light.lampe_wohnzimmer": {"state": "on", "brightness": 40},
                        "input_boolean.urlaub": "off",
                    },
                }
            ]
        ),
    )
    for number in range(packages):
        write(f"packages/thema_{number}.yaml", _package(number))
    write("blueprints/automation/erfunden/meldung.yaml", BLUEPRINT)
    write(
        "packages/meldungen.yaml",
        dump(
            {
                "automation": [
                    {
                        "id": f"meldung_{n}",
                        "alias": f"Meldung {n}",
                        "use_blueprint": {
                            "path": "erfunden/meldung.yaml",
                            "input": {
                                "schalter": f"input_boolean.thema_{n % packages}_aktiv",
                                "pin": Secret("tuercode"),
                            },
                        },
                    }
                    for n in range(blueprints)
                ]
            }
        ),
    )
    write("pyscript/beispiel.py", PYSCRIPT)
    write("blueprints/automation/erfunden/teils.yaml", PARTLY)
    write("packages/sonderfaelle.yaml", SPECIAL)
    chunk = 500
    for start in range(0, templates, chunk):
        sensors = [
            {
                "name": f"Vorlage {n}",
                "unique_id": f"vorlage_{n}",
                "state": "{{ states('sensor.vorlage_" + str(n - 1) + "') }}"
                if n % 10
                else "{{ states('input_number.schwelle') }}",
                "unit_of_measurement": "W",
            }
            for n in range(start, min(start + chunk, templates))
        ]
        write(f"templates/teil_{start // chunk}.yaml", dump([{"sensor": sensors}]))
    write(
        "templates/basis.yaml",
        dump(
            [
                {
                    "binary_sensor": [
                        {
                            "name": f"Bewegung {room}",
                            "unique_id": f"bewegung_{slug}",
                            "state": "{{ is_state('input_boolean.urlaub', 'on') }}",
                        }
                        for room, slug in zip(ROOMS, SLUGS, strict=True)
                    ],
                    "light": [
                        {
                            "name": f"Lampe {room}",
                            "unique_id": f"lampe_{slug}",
                            "state": "{{ is_state('input_boolean.lampe', 'on') }}",
                            "turn_on": [
                                {
                                    "action": "input_boolean.turn_on",
                                    "target": {"entity_id": "input_boolean.lampe"},
                                }
                            ],
                            "turn_off": [
                                {
                                    "action": "input_boolean.turn_off",
                                    "target": {"entity_id": "input_boolean.lampe"},
                                }
                            ],
                        }
                        for room, slug in zip(ROOMS, SLUGS, strict=True)
                    ],
                    "switch": [
                        {
                            "name": "Pumpe",
                            "unique_id": "pumpe",
                            "state": "{{ is_state('input_boolean.lampe', 'on') }}",
                            "turn_on": [],
                            "turn_off": [],
                        }
                    ],
                }
            ]
        ),
    )
    write("ui-haus.yaml", dump(_dashboard(templates)))
    write(
        "configuration.yaml",
        dump(
            {
                "homeassistant": {
                    "name": "Musterhaus",
                    "language": "de",
                    "latitude": 50.123456,
                    "longitude": 10.123456,
                    "packages": Include("!include_dir_named packages"),
                },
                "http": {"server_port": port, "server_host": "127.0.0.1"},
                "frontend": None,
                "config": None,
                "hb_probe": None,
                "ai_task": None,
                "lovelace": {
                    "dashboards": {
                        "haus-yaml": {
                            "mode": "yaml",
                            "title": "Haus YAML",
                            "filename": "ui-haus.yaml",
                        }
                    }
                },
                "automation": Include("!include automations.yaml"),
                "script": Include("!include scripts.yaml"),
                "scene": Include("!include scenes.yaml"),
                "template": Include("!include_dir_merge_list templates"),
                "input_boolean": {
                    "urlaub": {"name": "Urlaub"},
                    "lampe": None,
                    "pumpe_soll": None,
                    "vergessen": {"name": "Vergessener Schalter"},
                },
                "input_number": {
                    "helligkeit": {"min": 0, "max": 100},
                    "schwelle": {"min": 0, "max": 100},
                },
                "input_text": {"tuer_pin": {"name": "Tür Pin", "initial": Secret("alarm")}},
                "rest_command": {
                    "melden": {"url": Secret("kamera_url"), "password": Secret("mqtt_password")}
                },
            }
        ),
    )
    _storage(
        folder,
        "lovelace_dashboards",
        {
            "items": [
                {
                    "id": "haus_tafel",
                    "url_path": "haus-tafel",
                    "title": "Haus Tafel",
                    "require_admin": False,
                    "show_in_sidebar": True,
                    "mode": "storage",
                }
            ]
        },
    )
    _storage(folder, "lovelace.haus_tafel", {"config": _dashboard(templates)})
    _storage(
        folder,
        "energy",
        {
            "energy_sources": [{"type": "solar", "stat_energy_from": "sensor.vorlage_3"}],
            "device_consumption": [{"stat_consumption": "sensor.vorlage_5", "name": "Herd"}],
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--automations", type=int, default=100)
    parser.add_argument("--scripts", type=int, default=50)
    parser.add_argument("--templates", type=int, default=3500)
    parser.add_argument("--port", type=int, default=8201)
    options = parser.parse_args()
    make(
        options.folder,
        automations=options.automations,
        scripts=options.scripts,
        templates=options.templates,
        port=options.port,
    )
