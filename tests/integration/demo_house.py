"""Bilder für die Anleitung: ein erfundenes Musterhaus in einer echten Home-Assistant-Instanz.

Aufruf (Python mit homeassistant, dazu ein ``python3`` mit Playwright im Pfad):
    python tests/integration/demo_house.py [Zielordner]

Startet eine Wegwerf-Instanz, richtet das Hausbuch ein und fotografiert die laufende Seite.
Nichts daran stammt aus einem echten Haus.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

import aiohttp
from run_real_ha import Client, onboard, setup_entry, wait_run, wait_running

ROOT = Path(__file__).resolve().parents[2]
PORT = 8207

CONFIG = """
homeassistant:
  name: Musterhaus
  language: de
  latitude: 50.1
  longitude: 10.1
  packages: !include_dir_named packages
http:
  server_port: 8207
  server_host: 127.0.0.1
frontend:
config:
history:
logbook:
energy:
recorder:
  commit_interval: 1
automation ui: !include automations.yaml
"""

PACKAGES = {
    "licht": """
input_boolean:
  licht_flur: {name: Flur Licht intern}
  licht_wohnzimmer: {name: Wohnzimmer Licht intern}
  bewegung_flur: {name: Bewegung Flur intern}
  gaeste: {name: Gäste im Haus, icon: "mdi:account-group"}
input_number:
  helligkeit_grenze: {name: Dunkel ab, min: 0, max: 200, initial: 30, unit_of_measurement: lx}
template:
  - binary_sensor:
      - name: Bewegung Flur
        unique_id: bewegung_flur
        device_class: motion
        state: "{{ is_state('input_boolean.bewegung_flur', 'on') }}"
    sensor:
      - name: Helligkeit Flur
        unique_id: helligkeit_flur
        device_class: illuminance
        unit_of_measurement: lx
        state: "18"
    light:
      - name: Flurlicht
        unique_id: flurlicht
        state: "{{ is_state('input_boolean.licht_flur', 'on') }}"
        turn_on: [{action: input_boolean.turn_on, target: {entity_id: input_boolean.licht_flur}}]
        turn_off: [{action: input_boolean.turn_off, target: {entity_id: input_boolean.licht_flur}}]
      - name: Wohnzimmerlampe
        unique_id: wohnzimmerlampe
        state: "{{ is_state('input_boolean.licht_wohnzimmer', 'on') }}"
        turn_on: [{action: input_boolean.turn_on, target: {entity_id: input_boolean.licht_wohnzimmer}}]
        turn_off: [{action: input_boolean.turn_off, target: {entity_id: input_boolean.licht_wohnzimmer}}]
automation:
  # 30 Lux entspricht einem trüben Nachmittag im Flur.
  - id: flur_licht
    alias: Flurlicht bei Bewegung
    description: Der Lichtschalter sitzt hinter der Tür und ist im Dunkeln schwer zu finden.
    triggers:
      - {trigger: state, entity_id: binary_sensor.bewegung_flur, to: "on", id: bewegung}
      - {trigger: state, entity_id: binary_sensor.bewegung_flur, to: "off", for: "00:02:00", id: ruhe}
    conditions:
      - {condition: state, entity_id: input_boolean.gaeste, state: "off"}
    actions:
      - choose:
          - conditions:
              - {condition: trigger, id: bewegung}
              - {condition: numeric_state, entity_id: sensor.helligkeit_flur, below: 30}
              - {condition: time, after: "22:00:00", before: "06:00:00"}
            sequence:
              - {action: light.turn_on, target: {entity_id: light.flurlicht}, data: {brightness_pct: 15}}
          - conditions:
              - {condition: trigger, id: bewegung}
              - {condition: numeric_state, entity_id: sensor.helligkeit_flur, below: 30}
            sequence:
              - {action: light.turn_on, target: {entity_id: light.flurlicht}, data: {brightness_pct: 80}}
        default:
          - {action: light.turn_off, target: {entity_id: light.flurlicht}, data: {transition: 3}}
    mode: restart
script:
  alles_aus:
    alias: Alles aus
    description: Liegt auf dem Taster neben der Haustür.
    sequence:
      - {action: light.turn_off, target: {entity_id: [light.flurlicht, light.wohnzimmerlampe]}}
      - {action: input_boolean.turn_off, target: {entity_id: input_boolean.gaeste}}
""",
    "garten": """
input_boolean:
  pumpe: {name: Pumpe intern}
input_number:
  giessdauer: {name: Gießdauer, min: 1, max: 30, initial: 8, unit_of_measurement: min}
template:
  - sensor:
      - name: Bodenfeuchte Beet
        unique_id: bodenfeuchte
        unit_of_measurement: "%"
        device_class: moisture
        state: "24"
      - name: Regen heute
        unique_id: regen
        unit_of_measurement: mm
        device_class: precipitation
        state: "0.4"
    switch:
      - name: Gartenpumpe
        unique_id: gartenpumpe
        state: "{{ is_state('input_boolean.pumpe', 'on') }}"
        turn_on: [{action: input_boolean.turn_on, target: {entity_id: input_boolean.pumpe}}]
        turn_off: [{action: input_boolean.turn_off, target: {entity_id: input_boolean.pumpe}}]
automation:
  - id: beet_giessen
    alias: Beet gießen
    triggers:
      - {trigger: time, at: "06:00:00"}
      - {trigger: time, at: "20:30:00"}
    conditions:
      - {condition: numeric_state, entity_id: sensor.bodenfeuchte_beet, below: 30}
      - {condition: numeric_state, entity_id: sensor.regen_heute, below: 2}
    actions:
      - {action: switch.turn_on, target: {entity_id: switch.gartenpumpe}}
      - delay: {minutes: "{{ states('input_number.giessdauer') | int }}"}
      - {action: switch.turn_off, target: {entity_id: switch.gartenpumpe}}
      - action: persistent_notification.create
        data: {title: Garten, message: "Beet gegossen, Bodenfeuchte {{ states('sensor.bodenfeuchte_beet') }} %"}
  - id: pumpe_waechter
    alias: Pumpe läuft zu lange
    triggers:
      - {trigger: state, entity_id: switch.gartenpumpe, to: "on", for: "00:35:00"}
    actions:
      - {action: switch.turn_off, target: {entity_id: switch.gartenpumpe}}
""",
    "heizung": """
input_number:
  soll_bad: {name: Bad Solltemperatur, min: 16, max: 25, step: 0.5, initial: 21, unit_of_measurement: °C}
input_boolean:
  zirkulation: {name: Zirkulation intern}
input_select:
  heizbetrieb: {name: Heizbetrieb, options: [Sommer, Winter, Urlaub], initial: Winter}
template:
  - sensor:
      - name: Außentemperatur
        unique_id: aussen
        unit_of_measurement: °C
        device_class: temperature
        state: "3.5"
    switch:
      - name: Zirkulationspumpe
        unique_id: zirkulationspumpe
        state: "{{ is_state('input_boolean.zirkulation', 'on') }}"
        turn_on: [{action: input_boolean.turn_on, target: {entity_id: input_boolean.zirkulation}}]
        turn_off: [{action: input_boolean.turn_off, target: {entity_id: input_boolean.zirkulation}}]
automation:
  - id: warmwasser_morgens
    alias: Warmwasser am Morgen
    triggers: [{trigger: time, at: "05:45:00"}]
    conditions:
      - {condition: state, entity_id: input_select.heizbetrieb, state: [Sommer, Winter]}
    actions:
      - {action: switch.turn_on, target: {entity_id: switch.zirkulationspumpe}}
      - {delay: "00:20:00"}
      - {action: switch.turn_off, target: {entity_id: switch.zirkulationspumpe}}
  - id: frostwarnung
    alias: Frostwarnung
    triggers:
      - {trigger: numeric_state, entity_id: sensor.aussentemperatur, below: 1, for: "00:30:00"}
    actions:
      - action: persistent_notification.create
        data: {title: Frost, message: "Draußen sind es {{ states('sensor.aussentemperatur') }} °C. Außenhahn absperren."}
""",
    "solarstrom": """
template:
  - sensor:
      - name: Solar Dach Süd
        unique_id: solar_sued
        unit_of_measurement: kWh
        device_class: energy
        state_class: total_increasing
        state: "4210.4"
      - name: Solar Dach West
        unique_id: solar_west
        unit_of_measurement: kWh
        device_class: energy
        state_class: total_increasing
        state: "1893.1"
      - name: Solar gesamt
        unique_id: solar_gesamt
        unit_of_measurement: kWh
        device_class: energy
        state_class: total_increasing
        state: "{{ states('sensor.solar_dach_sud') | float(0) + states('sensor.solar_dach_west') | float(0) }}"
      - name: Netzbezug
        unique_id: netzbezug
        unit_of_measurement: kWh
        device_class: energy
        state_class: total_increasing
        state: "2875.6"
      - name: Waschmaschine Leistung
        unique_id: waschmaschine
        unit_of_measurement: W
        device_class: power
        state: "2"
utility_meter:
  solar_heute: {name: Solar heute, source: sensor.solar_gesamt, cycle: daily}
input_boolean:
  waschmaschine_fertig: {name: Waschmaschine fertig}
automation:
  - id: waschmaschine_fertig
    alias: Waschmaschine ist fertig
    triggers:
      - {trigger: numeric_state, entity_id: sensor.waschmaschine_leistung, below: 5, for: "00:03:00"}
    actions:
      - {action: input_boolean.turn_on, target: {entity_id: input_boolean.waschmaschine_fertig}}
      - action: persistent_notification.create
        data: {title: Waschküche, message: Die Waschmaschine ist fertig.}
""",
    "rollladen": """
input_boolean:
  rollladen_offen: {name: Rollladen intern, initial: true}
template:
  - cover:
      - name: Rollladen Wohnzimmer
        unique_id: rollladen
        device_class: shutter
        state: "{{ is_state('input_boolean.rollladen_offen', 'on') }}"
        open_cover: [{action: input_boolean.turn_on, target: {entity_id: input_boolean.rollladen_offen}}]
        close_cover: [{action: input_boolean.turn_off, target: {entity_id: input_boolean.rollladen_offen}}]
        stop_cover: []
automation:
  - id: rollladen_abends
    alias: Rollladen am Abend
    triggers: [{trigger: sun, event: sunset, offset: "00:20:00"}]
    actions: [{action: cover.close_cover, target: {entity_id: cover.rollladen_wohnzimmer}}]
  - id: rollladen_morgens
    alias: Rollladen am Morgen
    triggers: [{trigger: time, at: "07:15:00"}]
    conditions: [{condition: time, weekday: [mon, tue, wed, thu, fri]}]
    actions: [{action: cover.open_cover, target: {entity_id: cover.rollladen_wohnzimmer}}]
""",
    "sicherheit": """
input_boolean:
  haustuer_offen: {name: Haustür intern}
  aussenlicht: {name: Außenlicht intern}
template:
  - binary_sensor:
      - name: Haustür
        unique_id: haustuer
        device_class: door
        state: "{{ is_state('input_boolean.haustuer_offen', 'on') }}"
    light:
      - name: Außenlicht
        unique_id: aussenlicht
        state: "{{ is_state('input_boolean.aussenlicht', 'on') }}"
        turn_on: [{action: input_boolean.turn_on, target: {entity_id: input_boolean.aussenlicht}}]
        turn_off: [{action: input_boolean.turn_off, target: {entity_id: input_boolean.aussenlicht}}]
automation:
  - id: haustuer_nachts
    alias: Haustür nachts offen
    triggers: [{trigger: state, entity_id: binary_sensor.haustur, to: "on", for: "00:05:00"}]
    conditions: [{condition: time, after: "22:00:00", before: "06:00:00"}]
    actions:
      - {action: light.turn_on, target: {entity_id: light.aussenlicht}}
      - action: persistent_notification.create
        data: {title: Haustür, message: Die Haustür steht seit 5 Minuten offen.}
""",
}
AREAS = {
    "Flur": [
        "automation.flurlicht_bei_bewegung",
        "light.flurlicht",
        "binary_sensor.bewegung_flur",
        "sensor.helligkeit_flur",
        "binary_sensor.haustur",
    ],
    "Wohnzimmer": ["light.wohnzimmerlampe", "cover.rollladen_wohnzimmer"],
    "Garten": ["switch.gartenpumpe", "sensor.bodenfeuchte_beet", "light.aussenlicht"],
    "Keller": ["switch.zirkulationspumpe", "sensor.waschmaschine_leistung"],
}
ANSWERS = {
    "first": "Im Winter zuerst nach der Heizung sehen. Sie läuft auch ohne Home Assistant weiter.",
    "help": "Elektro Muster, 0123 456789\nNachbar Alex (kennt den Sicherungskasten)",
}
SHOTS = {
    "startseite": ("", False, 1030),
    "ablauf": ("/object/automation.flurlicht_bei_bewegung", False, 1240),
    "notfall": ("/emergency", False, 1000),
    "energie": ("/energy", False, 760),
    "dunkel": ("/object/automation.beet_giessen", True, 1000),
}


async def furnish(client: Client) -> None:
    """Räume anlegen, Abläufe einmal starten."""
    for area in await client.call("config/area_registry/list"):  # von der Ersteinrichtung
        await client.call("config/area_registry/delete", area_id=area["area_id"])
    for name, members in AREAS.items():
        area = await client.call("config/area_registry/create", name=name)
        for entity_id in members:
            await client.call(
                "config/entity_registry/update", entity_id=entity_id, area_id=area["area_id"]
            )
    # Einmal laufen lassen, sonst steht überall „nie ausgelöst“.
    for state in await client.call("get_states"):
        if state["entity_id"].startswith("automation."):
            # Nicht auf das Ende warten: Manche Abläufe dauern Minuten.
            client.number += 1
            await client.ws.send_json(
                {
                    "id": client.number,
                    "type": "call_service",
                    "domain": "automation",
                    "service": "trigger",
                    "service_data": {"entity_id": state["entity_id"], "skip_condition": True},
                }
            )


async def scenario(out: Path, folder: Path) -> None:
    """Instanz einrichten, lesen lassen, fotografieren."""
    base = f"http://127.0.0.1:{PORT}"
    async with aiohttp.ClientSession() as session:
        token = await onboard(session, base)
        for step in ("core_config", "analytics"):
            headers = {"Authorization": f"Bearer {token}"}
            async with session.post(f"{base}/api/onboarding/{step}", headers=headers, json={}):
                pass
        async with session.post(
            f"{base}/api/onboarding/integration",
            headers=headers,
            json={"client_id": f"{base}/", "redirect_uri": f"{base}/"},
        ):
            pass
        async with Client(session, base, token) as client:
            await wait_running(client)
            await furnish(client)
            await asyncio.sleep(12)  # Die Registrierungen landen verzögert auf der Platte
            await setup_entry(client)
            await wait_run(client)
            for key, text in ANSWERS.items():
                await client.call("hausbuch/emergency/save", key=key, text=text)
            book = await client.call("hausbuch/book")
            print([(c["title"], c["summary"]["text"][:90]) for c in book["chapters"]])
            await client.call("frontend/set_user_data", key="language", value={"language": "de"})
        job = {"base": base, "token": token, "out": str(out), "shots": SHOTS}
        (folder / "job.json").write_text(json.dumps(job))
        code = await asyncio.create_subprocess_exec(
            "python3", str(Path(__file__).with_name("demo_shots.py")), str(folder / "job.json")
        )
        assert await code.wait() == 0


def main() -> None:
    """Instanz starten und am Ende beenden."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", nargs="?", type=Path, default=ROOT / "docs" / "images")
    options = parser.parse_args()
    folder = Path("/tmp/hausbuch_musterhaus")
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "packages").mkdir(parents=True)
    (folder / "configuration.yaml").write_text(CONFIG)
    (folder / "automations.yaml").write_text("[]\n")
    (folder / ".storage").mkdir()
    energy = {
        "energy_sources": [{"type": "solar", "stat_energy_from": "sensor.solar_heute"}],
        "device_consumption": [],
    }
    (folder / ".storage" / "energy").write_text(
        json.dumps({"version": 1, "minor_version": 1, "key": "energy", "data": energy})
    )
    for name, text in PACKAGES.items():
        (folder / "packages" / f"{name}.yaml").write_text(text)
    (folder / "custom_components").symlink_to(ROOT / "custom_components")
    options.out.mkdir(parents=True, exist_ok=True)
    with (folder / "ausgabe.log").open("w") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "homeassistant", "-c", str(folder), "--skip-pip"],
            stdout=log,
            stderr=log,
        )
        try:
            asyncio.run(scenario(options.out.resolve(), folder))
        finally:
            process.terminate()
            time.sleep(1)
            process.wait(30)


if __name__ == "__main__":
    main()
