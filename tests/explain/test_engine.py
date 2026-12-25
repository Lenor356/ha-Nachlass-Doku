"""Regelbasierte Sätze in beiden Sprachen."""

from __future__ import annotations

from pathlib import Path
import re

import pytest
import yaml

from custom_components.hausbuch.explain import engine, texts_de, texts_en

DEVICE = "0123456789abcdef0123456789abcdef"


def explain(config, names, language="de", kind="automation", **extra):
    """Kurzform für einen Aufruf."""
    obj = {"id": f"{kind}.x", "name": "X", "kind": kind, "config": config, **extra}
    return engine.explain_object(obj, names, language)


def one(phase_key, raw, names, language):
    """Text und Code des ersten Schritts."""
    step = explain({phase_key: [raw]}, names, language)["steps"][0]
    return step["text"], step["code"]


TRIGGERS = [
    (
        {"trigger": "state", "entity_id": "binary_sensor.flur", "to": "on", "for": {"minutes": 5}},
        "Wenn ‚Bewegung Flur‘ auf ‚an‘ wechselt und 5 Minuten so bleibt",
        "When ‘Bewegung Flur’ changes to ‘on’ and stays that way for 5 minutes",
    ),
    (
        {"platform": "state", "entity_id": "light.flur, light.kueche", "from": "on", "to": "off"},
        "Wenn ‚Flurlicht‘ oder ‚Küchenlicht‘ von ‚an‘ auf ‚aus‘ wechselt",
        "When ‘Flurlicht’ or ‘Küchenlicht’ changes from ‘on’ to ‘off’",
    ),
    (
        {"trigger": "state", "entity_id": "input_select.modus", "to": "on"},
        "Wenn ‚Hausmodus‘ auf ‚on‘ wechselt",
        "When ‘Hausmodus’ changes to ‘on’",
    ),
    (
        {"trigger": "state", "entity_id": "light.flur"},
        "Wenn sich an ‚Flurlicht‘ irgendetwas ändert",
        "When anything about ‘Flurlicht’ changes",
    ),
    (
        {"trigger": "state", "entity_id": "light.flur", "to": None},
        "Wenn ‚Flurlicht‘ den Zustand wechselt",
        "When ‘Flurlicht’ changes its state",
    ),
    (
        {
            "trigger": "state",
            "entity_id": "light.flur",
            "not_from": ["unavailable", "unknown"],
            "to": "on",
        },
        "Wenn ‚Flurlicht‘ auf ‚an‘ wechselt, aber nicht von ‚nicht verfügbar‘ oder ‚unbekannt‘ aus",
        "When ‘Flurlicht’ changes to ‘on’, but not from ‘unavailable’ or ‘unknown’",
    ),
    (
        {
            "trigger": "state",
            "entity_id": "climate.bad",
            "attribute": "hvac_action",
            "to": "heating",
        },
        "Wenn das Attribut „hvac_action“ von ‚Thermostat Bad‘ auf ‚heating‘ wechselt",
        "When the attribute “hvac_action” of ‘Thermostat Bad’ changes to ‘heating’",
    ),
    (
        {"trigger": "numeric_state", "entity_id": "sensor.temp", "above": 21.5, "for": "00:01:30"},
        "Wenn ‚Außentemperatur‘ über 21,5 steigt und 1 Minute und 30 Sekunden so bleibt",
        "When ‘Außentemperatur’ rises above 21.5 and stays that way for 1 minute and 30 seconds",
    ),
    (
        {"trigger": "numeric_state", "entity_id": "sensor.temp", "below": "input_number.grenze"},
        "Wenn ‚Außentemperatur‘ unter den Wert von ‚Grenzwert‘ fällt",
        "When ‘Außentemperatur’ falls below the value of ‘Grenzwert’",
    ),
    ({"platform": "time", "at": "07:00:00"}, "Um 07:00 Uhr", "At 07:00"),
    (
        {"trigger": "time", "at": ["06:30", "22:15:30"], "weekday": ["sat", "sun"]},
        "Um 06:30 und 22:15:30 Uhr (nur Samstag und Sonntag)",
        "At 06:30 and 22:15:30 (only Saturday and Sunday)",
    ),
    (
        {"trigger": "time", "at": {"entity_id": "input_datetime.wecken", "offset": "-00:10:00"}},
        "10 Minuten vor der Uhrzeit, die in ‚Weckzeit‘ steht",
        "10 minutes before the time stored in ‘Weckzeit’",
    ),
    ({"trigger": "time_pattern", "minutes": "/5"}, "Alle 5 Minuten", "Every 5 minutes"),
    (
        {"trigger": "time_pattern", "hours": "/2"},
        "Alle 2 Stunden zur vollen Stunde",
        "Every 2 hours on the hour",
    ),
    ({"trigger": "time_pattern", "minutes": 0}, "Zu jeder vollen Stunde", "Every full hour"),
    (
        {"trigger": "time_pattern", "minutes": "/7"},
        "Nach dem Zeitmuster Minute „/7“",
        "Following the time pattern minute “/7”",
    ),
    (
        {"trigger": "sun", "event": "sunset", "offset": "-00:30:00"},
        "30 Minuten vor Sonnenuntergang",
        "30 minutes before sunset",
    ),
    ({"trigger": "sun", "event": "sunrise"}, "Bei Sonnenaufgang", "At sunrise"),
    (
        {"trigger": "homeassistant", "event": "start"},
        "Beim Start von Home Assistant",
        "When Home Assistant starts",
    ),
    (
        {"trigger": "zone", "entity_id": "person.muster", "zone": "zone.home", "event": "leave"},
        "Wenn ‚Toni Muster‘ die Zone ‚Zuhause‘ verlässt",
        "When ‘Toni Muster’ leaves the zone ‘Zuhause’",
    ),
    (
        {
            "trigger": "calendar",
            "entity_id": "calendar.muell",
            "event": "start",
            "offset": "-12:00:00",
        },
        "12 Stunden bevor ein Termin in ‚Müllkalender‘ beginnt",
        "12 hours before an event in ‘Müllkalender’ starts",
    ),
    (
        {"trigger": "mqtt", "topic": "haus/tor", "payload": "ON"},
        "Wenn eine MQTT-Nachricht auf „haus/tor“ mit dem Inhalt „ON“ eintrifft",
        "When an MQTT message with the content “ON” arrives on “haus/tor”",
    ),
    (
        {"trigger": "webhook", "webhook_id": "geheim"},
        "Wenn ein Webhook-Aufruf von außen eintrifft",
        "When a webhook call arrives from outside",
    ),
    (
        {"trigger": "conversation", "command": ["Gute Nacht", "Licht aus"]},
        "Wenn jemand zum Sprachassistenten sagt: „Gute Nacht“ oder „Licht aus“",
        "When someone says to the voice assistant: “Gute Nacht” or “Licht aus”",
    ),
    (
        {"trigger": "event", "event_type": "mein_ereignis", "event_data": {"taste": 2}},
        "Wenn das Ereignis „mein_ereignis“ mit taste = 2 eintritt",
        "When the event “mein_ereignis” with taste = 2 occurs",
    ),
    (
        {"trigger": "template", "value_template": "{{ is_state('light.flur', 'on') }}"},
        "Wenn der Fall eintritt, dass ‚Flurlicht‘ ‚an‘ ist",
        "When it becomes true that ‘Flurlicht’ is ‘on’",
    ),
    (
        {
            "trigger": "device",
            "device_id": DEVICE,
            "type": "remote_button_short_press",
            "subtype": "links",
        },
        "Wenn an dem Gerät ‚Wandtaster‘ die Taste „links“ gedrückt wird",
        "When the button “links” on the device ‘Wandtaster’ is pressed",
    ),
    (
        {
            "trigger": "device",
            "device_id": DEVICE,
            "entity_id": "binary_sensor.flur",
            "type": "motion",
        },
        "Wenn ‚Bewegung Flur‘ Bewegung erkennt",
        "When ‘Bewegung Flur’ detects motion",
    ),
    (
        {
            "trigger": "device",
            "device_id": DEVICE,
            "entity_id": "sensor.temp",
            "type": "temperature",
            "above": 30,
        },
        "Wenn die Temperatur von ‚Außentemperatur‘ über 30 steigt",
        "When the temperature of ‘Außentemperatur’ rises above 30",
    ),
    (
        {
            "trigger": "light.turned_on",
            "target": {"area_id": "bad"},
            "options": {"for": "00:01:00"},
        },
        "Wenn ein Licht im Bereich ‚Bad‘ eingeschaltet wird und 1 Minute so bleibt",
        "When any light in the area ‘Bad’ turns on and stays that way for 1 minute",
    ),
    (
        {
            "trigger": "temperature.crossed_threshold",
            "target": {"entity_id": "sensor.temp"},
            "options": {
                "threshold": {
                    "type": "between",
                    "value_min": {"number": 5},
                    "value_max": {"entity": "input_number.grenze"},
                }
            },
        },
        "Wenn die Temperatur von ‚Außentemperatur‘ in den Bereich zwischen 5 und den Wert von ‚Grenzwert‘ kommt",
        "When the temperature of ‘Außentemperatur’ enters the range between 5 and the value of ‘Grenzwert’",
    ),
    (
        {"trigger": "sun.sunset", "options": {"offset": {"minutes": -20}}},
        "20 Minuten bevor die Sonne untergeht",
        "20 minutes before the sun sets",
    ),
    (
        {"trigger": "calendar.event_started", "target": {"label_id": "termine"}},
        "Wenn ein Termin in einem Kalender mit dem Label ‚termine‘ beginnt",
        "When an event in any calendar with the label ‘termine’ starts",
    ),
]


@pytest.mark.parametrize(("raw", "german", "english"), TRIGGERS)
def test_triggers(raw, german, english, names) -> None:
    """Auslöser ergeben genau den erwarteten Satz und keinen Code."""
    for language, expected in (("de", german), ("en", english)):
        text, code = one("triggers", raw, names, language)
        assert text == expected
        assert code is None


CONDITIONS = [
    (
        {"condition": "state", "entity_id": "light.flur", "state": "on", "for": {"hours": 1}},
        "Nur wenn ‚Flurlicht‘ seit mindestens 1 Stunde ‚an‘ ist",
        "Only if ‘Flurlicht’ has been ‘on’ for at least 1 hour",
    ),
    (
        {"condition": "state", "entity_id": ["light.flur", "light.kueche"], "state": "off"},
        "Nur wenn sowohl ‚Flurlicht‘ als auch ‚Küchenlicht‘ ‚aus‘ ist",
        "Only if each of ‘Flurlicht’ and ‘Küchenlicht’ is ‘off’",
    ),
    (
        {
            "condition": "state",
            "entity_id": ["light.flur", "light.kueche"],
            "state": "off",
            "match": "any",
        },
        "Nur wenn ‚Flurlicht‘ oder ‚Küchenlicht‘ ‚aus‘ ist",
        "Only if ‘Flurlicht’ or ‘Küchenlicht’ is ‘off’",
    ),
    (
        {"condition": "numeric_state", "entity_id": "sensor.temp", "above": 5, "below": 10},
        "Nur wenn ‚Außentemperatur‘ zwischen 5 und 10 liegt",
        "Only if ‘Außentemperatur’ is between 5 and 10",
    ),
    (
        {
            "condition": "time",
            "after": "22:00:00",
            "before": "06:00:00",
            "weekday": ["mon", "tue", "wed", "thu", "fri"],
        },
        "Nur wenn es zwischen 22:00 und 06:00 Uhr ist und es ein Tag von Montag bis Freitag ist",
        "Only if it is between 22:00 and 06:00 and it is a day from Monday to Friday",
    ),
    (
        {"condition": "sun", "after": "sunset", "after_offset": "00:30:00"},
        "Nur wenn es später als 30 Minuten nach Sonnenuntergang ist",
        "Only if it is later than 30 minutes after sunset",
    ),
    (
        {"condition": "zone", "entity_id": "person.muster", "zone": "zone.home"},
        "Nur wenn ‚Toni Muster‘ in der Zone ‚Zuhause‘ ist",
        "Only if ‘Toni Muster’ is in the zone ‘Zuhause’",
    ),
    (
        "{{ states('sensor.temp') | float(0) > 20 or not is_state('light.flur', 'on') }}",
        "Nur wenn der Wert von ‚Außentemperatur‘ über 20 liegt oder ‚Flurlicht‘ nicht ‚an‘ ist",
        "Only if the value of ‘Außentemperatur’ is above 20 or ‘Flurlicht’ is not ‘on’",
    ),
    (
        {"not": [{"condition": "state", "entity_id": "light.flur", "state": "on"}]},
        "Nur wenn ‚Flurlicht‘ nicht ‚an‘ ist",
        "Only if ‘Flurlicht’ is not ‘on’",
    ),
    (
        {
            "condition": "window.is_open",
            "target": {"area_id": ["bad", "kueche"]},
            "options": {"behavior": "all"},
        },
        "Nur wenn jedes Fenster in den Bereichen ‚Bad‘ und ‚Küche‘ offen ist",
        "Only if every window in the areas ‘Bad’ and ‘Küche’ is open",
    ),
    (
        {
            "condition": "climate.is_target_temperature",
            "target": {"entity_id": "climate.bad"},
            "options": {
                "threshold": {"type": "above", "value": {"number": 21, "unit_of_measurement": "°C"}}
            },
        },
        "Nur wenn die Soll-Temperatur von ‚Thermostat Bad‘ über 21 °C liegt",
        "Only if the target temperature of ‘Thermostat Bad’ is above 21 °C",
    ),
    (
        {"condition": "device", "device_id": DEVICE, "entity_id": "light.flur", "type": "is_on"},
        "Nur wenn ‚Flurlicht‘ an ist",
        "Only if ‘Flurlicht’ is on",
    ),
]


@pytest.mark.parametrize(("raw", "german", "english"), CONDITIONS)
def test_conditions(raw, german, english, names) -> None:
    """Bedingungen ergeben genau den erwarteten Satz und keinen Code."""
    for language, expected in (("de", german), ("en", english)):
        text, code = one("conditions", raw, names, language)
        assert text == expected
        assert code is None


ACTIONS = [
    (
        {
            "action": "light.turn_on",
            "target": {"entity_id": "light.flur"},
            "data": {"brightness_pct": 50},
        },
        "Schaltet ‚Flurlicht‘ ein (Helligkeit 50 %)",
        "Turns on ‘Flurlicht’ (brightness 50%)",
    ),
    (
        {"service": "switch.turn_off", "data": {"entity_id": "switch.pumpe"}},
        "Schaltet ‚Pumpe‘ aus",
        "Turns off ‘Pumpe’",
    ),
    (
        {"action": "light.turn_off", "target": {"area_id": "kueche"}},
        "Schaltet alle Lichter im Bereich ‚Küche‘ aus",
        "Turns off all lights in the area ‘Küche’",
    ),
    (
        {
            "action": "cover.set_cover_position",
            "target": {"entity_id": "cover.ost"},
            "data": {"position": 30},
        },
        "Fährt ‚Rollo Ost‘ auf Position 30 %",
        "Moves ‘Rollo Ost’ to position 30%",
    ),
    (
        {
            "action": "climate.set_temperature",
            "target": {"entity_id": "climate.bad"},
            "data": {"temperature": 21.5},
        },
        "Stellt ‚Thermostat Bad‘ auf 21,5 Grad",
        "Sets ‘Thermostat Bad’ to 21.5 degrees",
    ),
    (
        {"action": "notify.handy", "data": {"message": "Es sind {{ states('sensor.temp') }} Grad"}},
        "Schickt an ‚handy‘ die Nachricht „Es sind [Wert von ‚Außentemperatur‘] Grad“",
        "Sends ‘handy’ the message “Es sind [value of ‘Außentemperatur’] Grad”",
    ),
    (
        {
            "action": "input_number.set_value",
            "target": {"entity_id": "input_number.grenze"},
            "data": {"value": 7},
        },
        "Setzt ‚Grenzwert‘ auf 7",
        "Sets ‘Grenzwert’ to 7",
    ),
    (
        {
            "action": "input_select.select_option",
            "target": {"entity_id": "input_select.modus"},
            "data": {"option": "Nacht"},
        },
        "Stellt ‚Hausmodus‘ auf ‚Nacht‘",
        "Sets ‘Hausmodus’ to ‘Nacht’",
    ),
    (
        {
            "action": "media_player.volume_set",
            "target": {"entity_id": "media_player.radio"},
            "data": {"volume_level": 0.35},
        },
        "Stellt die Lautstärke von ‚Radio‘ auf 35 %",
        "Sets the volume of ‘Radio’ to 35%",
    ),
    (
        {"action": "mqtt.publish", "data": {"topic": "a/b", "payload": "ON"}},
        "Sendet per MQTT „ON“ an „a/b“",
        "Sends “ON” to “a/b” via MQTT",
    ),
    (
        {
            "action": "modbus.write_register",
            "data": {"hub": "wp", "slave": 1, "address": 5, "value": 7},
        },
        "Schreibt über Modbus in das Register 5: 7 (Verbindung „wp“, Gerätenummer 1)",
        "Writes to register 5 via Modbus: 7 (connection “wp”, device number 1)",
    ),
    (
        {
            "action": "timer.start",
            "target": {"entity_id": "timer.licht"},
            "data": {"duration": "00:10:00"},
        },
        "Startet ‚Lichttimer‘ mit 10 Minuten",
        "Starts ‘Lichttimer’ with 10 minutes",
    ),
    (
        {"action": "lock.lock", "target": {"entity_id": "lock.tuer"}},
        "Verriegelt ‚Haustür‘",
        "Locks ‘Haustür’",
    ),
    (
        {"action": "script.gute_nacht", "data": {"raum": "Bad"}},
        "Führt das Skript ‚Gute Nacht‘ aus (mit raum = „Bad“)",
        "Runs the script ‘Gute Nacht’ (with raum = “Bad”)",
    ),
    (
        {"action": "automation.turn_off", "target": {"label_id": "urlaub"}},
        "Deaktiviert alle Automationen mit dem Label ‚urlaub‘",
        "Disables all automations with the label ‘urlaub’",
    ),
    ({"scene": "scene.abend"}, "Aktiviert die Szene ‚Abend‘", "Activates the scene ‘Abend’"),
    (
        {"action": "scene.turn_on", "target": {"entity_id": "scene.abend"}},
        "Aktiviert die Szene ‚Abend‘",
        "Activates the scene ‘Abend’",
    ),
    ({"delay": {"minutes": 2, "seconds": 0}}, "Wartet 2 Minuten", "Waits 2 minutes"),
    (
        {
            "wait_template": "{{ is_state('light.flur','off') }}",
            "timeout": 60,
            "continue_on_timeout": False,
        },
        "Wartet, bis ‚Flurlicht‘ ‚aus‘ ist – höchstens 1 Minute, sonst Abbruch",
        "Waits until ‘Flurlicht’ is ‘off’ – at most 1 minute, otherwise it stops",
    ),
    (
        {"wait_for_trigger": {"trigger": "state", "entity_id": "light.flur", "to": "off"}},
        "Wartet, bis ‚Flurlicht‘ auf ‚aus‘ wechselt",
        "Waits until ‘Flurlicht’ changes to ‘off’",
    ),
    ({"stop": "fertig"}, "Beendet den Ablauf: „fertig“", "Ends the run: “fertig”"),
    ({"variables": {"a": 1}}, "Merkt sich Zwischenwerte: a = 1", "Remembers interim values: a = 1"),
    (
        {"event": "hallo", "event_data": {"x": True}},
        "Löst das Ereignis „hallo“ aus (mit x = ja)",
        "Fires the event “hallo” (with x = yes)",
    ),
    (
        {"device_id": DEVICE, "domain": "light", "type": "turn_on", "entity_id": "light.flur"},
        "Schaltet ‚Flurlicht‘ ein",
        "Turns on ‘Flurlicht’",
    ),
    (
        {"action": "eigenes.ding_tun", "data": {"stufe": 3}},
        "Ruft die Aktion „eigenes.ding_tun“ auf (stufe = 3)",
        "Calls the action “eigenes.ding_tun” (stufe = 3)",
    ),
]


@pytest.mark.parametrize(("raw", "german", "english"), ACTIONS)
def test_actions(raw, german, english, names) -> None:
    """Aktionen ergeben genau den erwarteten Satz und keinen Code."""
    for language, expected in (("de", german), ("en", english)):
        text, code = one("actions", raw, names, language)
        assert text == expected
        assert code is None


TEMPLATES = [
    ("{{ now().hour >= 22 }}", "es 22:00 Uhr oder später ist"),
    ("{{ now().hour < 6 }}", "es vor 06:00 Uhr ist"),
    ("{{ now().weekday() in [5, 6] }}", "es Samstag oder Sonntag ist"),
    ("{{ now().month >= 11 }}", "es November oder Dezember ist"),
    ("{{ states.light.flur.state == 'on' }}", "‚Flurlicht‘ ‚an‘ ist"),
    (
        "{{ states('light.flur') in ['on', 'unavailable'] }}",
        "‚Flurlicht‘ ‚an‘ oder ‚nicht verfügbar‘ ist",
    ),
    (
        "{{ not (is_state('light.flur','on') and is_state('switch.pumpe','on')) }}",
        "‚Flurlicht‘ nicht ‚an‘ ist oder ‚Pumpe‘ nicht ‚an‘ ist",
    ),
    (
        "{{ states('sensor.temp')|float > states('input_number.grenze')|float }}",
        "der Wert von ‚Außentemperatur‘ über dem Wert von ‚Grenzwert‘ liegt",
    ),
    ("{{ 5 < states('sensor.temp')|float }}", "der Wert von ‚Außentemperatur‘ über 5 liegt"),
    (
        "{{ state_attr('climate.bad','temperature') == 21 }}",
        "das Attribut „temperature“ von ‚Thermostat Bad‘ genau 21 beträgt",
    ),
    ("{{ has_value('sensor.temp') }}", "‚Außentemperatur‘ einen gültigen Wert hat"),
    (
        "{{ (now() - states.light.flur.last_changed).total_seconds() > 300 }}",
        "sich ‚Flurlicht‘ seit mehr als 300 Sekunden nicht geändert hat",
    ),
    (
        "{% set t = states('sensor.temp')|float %}{{ t > 3 }}",
        "der Wert von ‚Außentemperatur‘ über 3 liegt",
    ),
    ("{% if is_state('light.flur','on') %}true{% else %}false{% endif %}", "‚Flurlicht‘ ‚an‘ ist"),
]


@pytest.mark.parametrize(("template", "expected"), TEMPLATES)
def test_templates(template, expected, names) -> None:
    """Einfache Jinja-Ausdrücke werden zu Sätzen."""
    assert engine.Phrases(names, "de").reader.condition(template) == expected
    assert engine.Phrases(names, "en").reader.condition(template)


@pytest.mark.parametrize(
    "template",
    [
        "{{ states('sensor.temp') > 5 }}",  # Text gegen Zahl: in HA ein Fehler
        "{{ states.light | selectattr('state', 'eq', 'on') | list | count > 2 }}",
        "{{ foo() }}",
        "{{ states('sensor.' ~ raum) == 'on' }}",
        "{% for x in y %}{{ x }}{% endfor %}",
        "{{ is_state('light.flur', 'on') ",
        "{{ now() > states('sensor.x') }}",
        "{{ x }}{{ y }}",
        "",
    ],
)
def test_unclear_templates_stay_code(template, names) -> None:
    """Nicht eindeutige Vorlagen werden nicht geraten, sondern als Code gezeigt."""
    text, code = one(
        "conditions", {"condition": "template", "value_template": template}, names, "de"
    )
    assert text == "Nur wenn die Vorlage im Code zutrifft"
    assert code == (template or None)


def test_structure(names) -> None:
    """Verschachtelte Abläufe behalten Nummern, Tiefe, Notizen und Abschaltungen."""
    result = explain(
        {
            "trigger": {"platform": "state", "entity_id": "light.flur", "to": "on", "id": "an"},
            "condition": {
                "or": [
                    {"condition": "state", "entity_id": "input_boolean.urlaub", "state": "off"},
                    {"condition": "trigger", "id": "an"},
                ]
            },
            "action": [
                {
                    "alias": "Entscheiden",
                    "choose": {
                        "conditions": [{"condition": "trigger", "id": "an"}],
                        "sequence": {"delay": 5},
                    },
                    "default": [
                        {
                            "action": "light.turn_on",
                            "target": {"entity_id": "light.flur"},
                            "note": "hell",
                        }
                    ],
                },
                {
                    "enabled": False,
                    "if": "{{ is_state('light.flur','on') }}",
                    "then": {"action": "light.turn_off", "target": {"entity_id": "light.flur"}},
                    "else": {"stop": ""},
                },
                {
                    "repeat": {
                        "while": "{{ is_state('light.flur','on') }}",
                        "sequence": {"delay": 1},
                    }
                },
                {"parallel": [{"sequence": [{"delay": 1}]}, {"delay": 2}]},
            ],
        },
        names,
    )
    steps = {(s["phase"], s["no"]): s for s in result["steps"]}
    assert steps["condition", "1"]["text"] == "Nur wenn mindestens einer dieser Punkte zutrifft:"
    assert steps["condition", "1.2"]["text"] == "Wenn der Auslöser ‚an‘ (Nr. 1) gestartet hat"
    assert steps["action", "1"]["note"] == "Entscheiden"
    assert steps["action", "1.1"]["text"].startswith("Fall 1: Wenn der Auslöser ‚an‘")
    assert steps["action", "1.2"]["text"] == "Sonst:"
    assert steps["action", "1.2.1"]["note"] == "hell"
    assert steps["action", "1.2.1"]["depth"] == 2
    assert steps["action", "2"]["disabled"]
    assert steps["action", "2.1"]["disabled"]
    assert steps["action", "2.2.1"]["disabled"]
    assert steps["action", "3"]["text"] == "Wiederholt, solange ‚Flurlicht‘ ‚an‘ ist:"
    assert steps["action", "4.1.1"]["text"] == "Wartet 1 Sekunde"
    assert not steps["action", "3"]["disabled"]
    assert "ausgeschaltet" not in result["summary"]


def test_summary(names) -> None:
    """Die Zusammenfassung ist genau ein Satz."""
    config = {
        "triggers": [{"trigger": "state", "entity_id": "binary_sensor.flur", "to": "on"}],
        "conditions": [{"condition": "sun", "after": "sunset"}],
        "actions": [
            {"action": "light.turn_on", "target": {"entity_id": "light.flur"}},
            {"delay": "00:05:00"},
            {"action": "light.turn_off", "target": {"entity_id": "light.flur"}},
        ],
    }
    assert explain(config, names)["summary"] == (
        "Schaltet ‚Flurlicht‘ ein, wartet 5 Minuten und schaltet ‚Flurlicht‘ aus, "
        "wenn ‚Bewegung Flur‘ auf ‚an‘ wechselt – aber nur, wenn es nach Sonnenuntergang ist."
    )
    assert explain(config, names, "en")["summary"] == (
        "Turns on ‘Flurlicht’, waits 5 minutes and turns off ‘Flurlicht’ "
        "when ‘Bewegung Flur’ changes to ‘on’, but only if it is after sunset."
    )


def test_summary_tells_what_is_conditional(names) -> None:
    """Sicheres und nur manchmal Ausgeführtes wird unterschieden."""

    def summary(actions):
        triggers = [{"trigger": "time", "at": "06:00"}]
        return explain({"triggers": triggers, "actions": actions}, names)["summary"]

    on = {"action": "light.turn_on", "target": {"entity_id": "light.flur"}}
    off = {"action": "light.turn_off", "target": {"entity_id": "light.kueche"}}
    test = [{"condition": "state", "entity_id": "input_boolean.urlaub", "state": "on"}]
    assert summary([on, {"if": test, "then": [off], "else": [{"scene": "scene.abend"}]}]) == (
        "Schaltet ‚Flurlicht‘ ein und entscheidet je nach Lage (schaltet ‚Küchenlicht‘ aus oder "
        "aktiviert die Szene ‚Abend‘), um 06:00 Uhr."
    )
    assert summary([{"if": test, "then": [off]}]) == (
        "Schaltet ‚Küchenlicht‘ aus (nur in bestimmten Fällen), um 06:00 Uhr."
    )
    assert summary([on, *test, off]).startswith(
        "Schaltet ‚Flurlicht‘ ein und schaltet ‚Küchenlicht‘ aus (nur in bestimmten Fällen)"
    )


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (
            lambda a, b, g: [{"if": [g], "then": [a, b]}],
            (
                "Handelt nur in bestimmten Fällen (schaltet ‚Flurlicht‘ ein und schaltet "
                "‚Küchenlicht‘ aus), "
            ),
        ),
        (
            lambda a, b, g: [a, g, b, a],
            (
                "Schaltet ‚Flurlicht‘ ein und handelt nur in bestimmten Fällen (schaltet "
                "‚Küchenlicht‘ aus und schaltet ‚Flurlicht‘ ein), "
            ),
        ),
        (
            lambda a, b, g: [{"if": [g], "then": [{"stop": ""}]}, a],
            "Entscheidet je nach Lage (beendet den Ablauf oder schaltet ‚Flurlicht‘ ein), ",
        ),
        (lambda a, b, g: [a, {"stop": ""}, b], "Schaltet ‚Flurlicht‘ ein, "),
        (
            lambda a, b, g: [{"parallel": [a, b]}],
            "Erledigt gleichzeitig (schaltet ‚Flurlicht‘ ein und schaltet ‚Küchenlicht‘ aus), ",
        ),
        (
            lambda a, b, g: [{"repeat": {"while": [g], "sequence": [a]}}],
            "Wiederholt, solange ‚Urlaub‘ ‚an‘ ist (schaltet ‚Flurlicht‘ ein), ",
        ),
        (
            lambda a, b, g: [
                {
                    "action": "light.turn_on",
                    "target": {
                        "entity_id": "{{ 'light.flur' if is_state('light.kueche', 'on') "
                        "else 'light.x' }}"
                    },
                }
            ],
            "Schaltet je nach Lage ‚Flurlicht‘ oder ‚light.x‘ ein, ",
        ),
        (
            lambda a, b, g: [
                {
                    "action": "light.turn_on",
                    "target": {"entity_id": "light.flur"},
                    "data": {"brightness": 0},
                }
            ],
            "Schaltet ‚Flurlicht‘ aus, ",
        ),
    ],
)
def test_summary_says_nothing_wrong(build, expected, names) -> None:
    """Zweige, Abbrüche, Gleichzeitiges und Schleifen werden nicht verwechselt."""
    on = {"action": "light.turn_on", "target": {"entity_id": "light.flur"}}
    off = {"action": "light.turn_off", "target": {"entity_id": "light.kueche"}}
    test = {"condition": "state", "entity_id": "input_boolean.urlaub", "state": "on"}
    summary = explain({"sequence": build(on, off, test)}, names, kind="script")["summary"]
    assert summary == f"{expected}sobald das Skript gestartet wird."


def test_summary_always_names_locks_alarm_and_heating(names) -> None:
    """Sicherheitsrelevantes verschwindet nicht in „weitere Schritte“."""
    on = [{"action": f"input_boolean.{x}", "target": {"entity_id": "input_boolean.urlaub"}}
          for x in ("turn_on", "turn_off", "toggle", "turn_on")]  # fmt: skip
    critical = [
        {"action": "lock.lock", "target": {"entity_id": "lock.haus"}},
        {"action": "cover.open_cover", "target": {"entity_id": "cover.garagentor"}},
        {"action": "alarm_control_panel.alarm_disarm", "target": {"entity_id": "alarm_control_panel.x"}},
        {"if": "{{ x }}", "then": [
            {"action": "climate.set_temperature", "target": {"entity_id": "climate.bad"},
             "data": {"temperature": 25}}]},
    ]  # fmt: skip
    summary = explain({"sequence": [*on, *critical]}, names, kind="script")["summary"]
    for word in ("lock.haus", "cover.garagentor", "alarm_control_panel.x", "Thermostat Bad"):
        assert word in summary


def test_only_sometimes_is_said_once(names) -> None:
    """Verschachtelte Bedingungen wiederholen den Zusatz nicht."""
    on = {"action": "light.turn_on", "target": {"entity_id": "light.flur"}}
    nested = [{"if": "{{ a }}", "then": [{"if": "{{ b }}", "then": [on]}]}]
    summary = explain({"sequence": nested}, names, kind="script")["summary"]
    assert summary.count("nur in bestimmten Fällen") == 1


def test_neither_nor(names) -> None:
    """„Nicht A oder B“ wäre mehrdeutig."""
    inner = {"condition": "state", "entity_id": "light.flur", "state": ["on", "unavailable"]}
    text = one("conditions", {"condition": "not", "conditions": [inner]}, names, "de")[0]
    assert "weder ‚an‘ noch ‚nicht verfügbar‘ ist" in text


def test_house_counts() -> None:
    """Tausendertrennung nach Sprache; Skripte laufen nicht von selbst."""
    book = {"meta": {"counts": {"entity": 3753, "automation": 149, "script": 51, "scene": 1}}}
    text = engine.explain_house(book, "de")["text"]
    assert "3.753 Entitäten" in text
    assert "Von selbst arbeiten 149 Automationen." in text
    assert "Dazu kommen 51 Skripte und eine Szene, die auf Abruf laufen." in text
    assert "3,753 entities" in engine.explain_house(book, "en")["text"]


def test_blueprint(names) -> None:
    """Vorlagen werden benannt, ihre Eingaben aufgelistet."""
    result = explain(
        {
            "use_blueprint": {
                "path": "a/licht_bei_bewegung.yaml",
                "input": {
                    "melder": "binary_sensor.flur",
                    "ziel": {"entity_id": "light.flur"},
                    "warten": {"minutes": 2},
                    "abschnitt": {"extra": "light.kueche"},
                },
            }
        },
        names,
    )
    assert result["summary"].startswith(
        "Arbeitet nach der Vorlage ‚licht bei bewegung‘ mit ‚Bewegung Flur‘"
    )
    texts = [s["text"] for s in result["steps"]]
    assert "Einstellung „warten“: 2 Minuten" in texts
    assert "Einstellung „extra“: ‚Küchenlicht‘" in texts


@pytest.mark.parametrize(
    ("entity", "config", "expected"),
    [
        (
            "input_number.x",
            {"min": 5, "max": 30, "unit_of_measurement": "°C"},
            "Merkt sich einen Zahlenwert zwischen 5 und 30 °C.",
        ),
        (
            "input_select.x",
            {"options": ["Tag", "Nacht"]},
            "Merkt sich eine Auswahl aus ‚Tag‘ und ‚Nacht‘.",
        ),
        ("input_datetime.x", {"has_time": True, "has_date": False}, "Merkt sich eine Uhrzeit."),
        (
            "timer.x",
            {"duration": "0:05:00"},
            "Ein Kurzzeitwecker über 5 Minuten, den Automationen starten und abfragen.",
        ),
        (
            "binary_sensor.x",
            {"state": "{{ is_state('light.flur','on') }}"},
            "Berechnet seinen Wert so: prüft, ob ‚Flurlicht‘ ‚an‘ ist.",
        ),
        (
            "binary_sensor.x",
            {"entity_id": "sensor.temp", "upper": 5, "hysteresis": 0},
            "Ist an, solange ‚Außentemperatur‘ über 5 liegt.",
        ),
        (
            "light.x",
            {"entities": ["light.flur", "light.kueche"]},
            "Fasst ‚Flurlicht‘ und ‚Küchenlicht‘ zusammen.",
        ),
        ("group.x", {}, "Fasst mehrere Entitäten zu einer zusammen."),
    ],
)
def test_helpers(entity, config, expected, names) -> None:
    """Helfer bekommen einen Satz zu ihrem Zweck."""
    assert explain(config, names, kind="helper", id=entity)["summary"] == expected
    assert explain(config, names, "en", kind="helper", id=entity)["summary"].endswith(".")


def test_scene(names) -> None:
    """Szenen listen gespeicherte Werte."""
    result = explain(
        {"entities": {"light.flur": {"state": "on", "brightness": 128}, "cover.ost": "closed"}},
        names,
        kind="scene",
    )
    assert [s["text"] for s in result["steps"]] == [
        "Setzt ‚Flurlicht‘ auf ‚an‘ (Helligkeit 128 von 255)",
        "Setzt ‚Rollo Ost‘ auf ‚geschlossen‘",
    ]


def test_mode(names) -> None:
    """Die Ausführungsart wird erklärt."""
    assert engine.mode_text("queued", 3, "de").endswith("Höchstens 3 Durchgänge.")
    assert engine.mode_text("max", None, "de") is None
    assert explain({"mode": "restart"}, names)["mode_text"].startswith("Beginnt")


def test_chapter_and_house(names) -> None:
    """Kapitel und Haus entstehen aus gezählten Fakten."""
    objects = {
        "automation.a": {
            "id": "automation.a",
            "kind": "automation",
            "name": "Flur",
            "state": "on",
            "summary": "Schaltet ‚Flurlicht‘ ein.",
        },
        "automation.b": {
            "id": "automation.b",
            "kind": "automation",
            "name": "Alt",
            "state": "off",
            "summary": "X.",
        },
        "input_boolean.urlaub": {"id": "input_boolean.urlaub", "kind": "helper", "name": "Urlaub"},
    }
    chapter = {
        "id": "ch licht",
        "title": "Licht",
        "objects": list(objects),
        "areas": ["bad"],
        "operation": [],
        "open_questions": 1,
    }
    text = engine.explain_chapter(chapter, objects, names, "de")["summary"]
    assert text["origin"] == "rule"
    assert text["text"] == (
        "Zum Beispiel ‚Flur‘: Schaltet ‚Flurlicht‘ ein. Zurzeit abgeschaltet: ‚Alt‘. "
        "‚Licht‘ umfasst 2 Automationen und einen Helfer im Bereich ‚Bad‘. Eine Frage dazu ist noch offen."
    )
    book = {
        "meta": {
            "location": "Musterhaus",
            "complete": True,
            "counts": {"automation": 2, "device": 10, "area": 1},
        },
        "chapters": [chapter],
        "objects": objects,
        "findings": [{"severity": "warning"}, {"severity": "hint"}],
        "questions": [],
    }
    house = engine.explain_house(book, "de")["text"]
    assert house == (
        "In ‚Musterhaus‘ steuert Home Assistant 10 Geräte und einen Bereich. "
        "Von selbst arbeiten 2 Automationen. Das Handbuch hat ein Kapitel: ‚Licht‘. "
        "Bei der Durchsicht sind 2 Punkte aufgefallen, davon 1 wichtige."
    )
    assert engine.explain_house(book, "en")["text"].startswith("In ‘Musterhaus’")


TABLES = (
    "WEEKDAYS UNITS STATES NOUNS TEXT COUNTS COUNTS_NOM KINDS QUANTITIES DEVICE_QUANTITIES "
    "DEVICE_TRIGGERS DEVICE_CONDITIONS DEVICE_ACTIONS BUTTON_PRESSES TRIGGERS CONDITIONS "
    "OPTION_VALUES SERVICES FIELDS"
).split()


@pytest.mark.parametrize("table", TABLES)
def test_languages_match(table) -> None:
    """Beide Sprachen haben dieselben Schlüssel und Platzhalter."""
    german, english = getattr(texts_de, table), getattr(texts_en, table)
    assert german.keys() == english.keys()

    def fields(value):
        return {x.removesuffix("_d") for x in re.findall(r"\{(\w+)\}", str(value))}

    for key, value in german.items():
        assert fields(value) == fields(english[key]), key


def _ha_components() -> Path:
    homeassistant = pytest.importorskip("homeassistant")
    return Path(homeassistant.__file__).parent / "components"


@pytest.mark.parametrize(
    ("kind", "phase"), [("triggers", "triggers"), ("conditions", "conditions")]
)
def test_covers_installed_home_assistant(kind, phase, names) -> None:
    """Jeder zweckbezogene Auslöser und jede Bedingung der installierten Version hat einen Satz."""

    class Loader(yaml.SafeLoader):
        """Ohne die Sonderzeichen von Home Assistant."""

    checked = 0
    for path in sorted(_ha_components().glob(f"*/{kind}.yaml")):
        content = yaml.load(path.read_text(encoding="utf-8"), Loader)
        for key, description in content.items():
            if key.startswith("."):
                continue
            domain = path.parent.name
            name = domain if key == "_" else f"{domain}.{key}"
            fields = (description or {}).get("fields") or {}
            options = {}
            if "threshold" in fields:
                options["threshold"] = {"type": "above", "value": {"number": 5}}
            raw = {kind[:-1]: name, "options": options, "target": {"entity_id": "light.flur"}}
            for language in ("de", "en"):
                text, code = one(phase, raw, names, language)
                assert f"{name}”" not in text and f"{name}“" not in text, name
                assert "{" not in text
                assert code is None, (name, code)
            checked += 1
    assert checked > 100


def test_covers_builtin_platforms(names) -> None:
    """Für jede alte Auslöser-Plattform gibt es einen eigenen Satz."""
    components = _ha_components()
    platforms = {p.stem for p in (components / "homeassistant" / "triggers").glob("*.py")} - {
        "__init__"
    }
    platforms |= {"mqtt", "sun", "zone", "calendar", "tag", "template", "webhook", "conversation"}
    platforms |= {"device", "geo_location", "persistent_notification", "litejet"}
    for platform in platforms:
        assert hasattr(engine._Explainer, f"_trigger_{platform}"), platform


def test_never_leaks_registry_ids(names) -> None:
    """Unbekannte Geräte erscheinen nicht als Zeichensalat."""
    unknown = "f" * 32
    text, _ = one(
        "actions", {"action": "light.turn_on", "target": {"device_id": unknown}}, names, "de"
    )
    assert unknown not in text


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "de",
            [
                "Schreibt über Modbus in das Register 5: Wert von ‚Außentemperatur‘",
                "Ruft die Aktion „a.b“ auf (Wert von ‚Außentemperatur‘)",
            ],
        ),
        (
            "en",
            [
                "Writes to register 5 via Modbus: value of ‘Außentemperatur’",
                "Calls the action “a.b” (value of ‘Außentemperatur’)",
            ],
        ),
    ],
)
def test_template_value_is_not_doubled(language, expected, names) -> None:
    """Berechnete Werte ergeben kein „den Wert Wert von …“."""
    value = "{{ states('sensor.temp') | int }}"
    actions = [
        {"action": "modbus.write_register", "data": {"address": 5, "value": value}},
        {"action": "a.b", "data": {"value": value}},
    ]
    steps = explain({"actions": actions}, names, language)["steps"]
    assert [step["text"] for step in steps] == expected


def test_chapter_operation_keeps_its_own_quotes(names) -> None:
    """Bedienhinweise bringen eigene Anführungszeichen mit und bekommen keine zweiten."""
    chapter = {
        "title": "Licht",
        "objects": ["automation.a"],
        "operation": [
            {"kind": "dashboard", "text": "Im Dashboard „Haus Tafel“ auf der Seite „Licht“"},
            {"kind": "switch", "text": "Schalter „Urlaub“ in Home Assistant"},
        ],
    }
    objects = {"automation.a": {"kind": "automation", "name": "A"}}
    text = engine.explain_chapter(chapter, objects, names, "de")["summary"]["text"]
    assert text.startswith(
        "Bedienung: Im Dashboard „Haus Tafel“ auf der Seite „Licht“; "
        "Schalter „Urlaub“ in Home Assistant."
    )
    chapter["operation"] *= 3
    text = engine.explain_chapter(chapter, objects, names, "de")["summary"]["text"]
    assert text.count("; 3 weitere.") == 1


def test_many_steps(names) -> None:
    """Sehr lange Abläufe werden gekappt, nicht abgebrochen."""
    result = explain({"actions": [{"delay": 1}] * (engine.MAX_STEPS + 50)}, names)
    assert len(result["steps"]) == engine.MAX_STEPS + 1
    assert result["summary"]


def test_topic_starts_with_what_it_does() -> None:
    names = {"light.a": "Lampe", "switch.b": "Pumpe", "input_boolean.c": "Merker"}
    edges = [
        {"type": "controls", "to": "switch.b"},
        {"type": "controls", "to": "input_boolean.c"},
        {"type": "controls", "to": "light.weg", "idle": True},
        {"type": "reads", "to": "light.a"},
    ]
    both = [*edges, {"type": "controls", "to": "light.a"}]
    objects = {
        f"automation.{n}": {
            "id": f"automation.{n}",
            "kind": "automation",
            "name": n,
            "edges_out": e,
        }
        for n, e in (("x", edges), ("y", both))
    }
    chapter = {"id": "c", "title": "Garten", "objects": list(objects), "areas": []}
    text = engine.explain_chapter(chapter, objects, names, "de")["summary"]["text"]
    assert text.startswith("‚Garten‘ steuert ‚Pumpe‘ und ‚Lampe‘.")


def test_topic_prefers_examples_that_are_easy_to_read() -> None:
    objects = {
        "automation.a": {
            "id": "automation.a",
            "kind": "automation",
            "name": "Schwer",
            "last_triggered": "2026-12-25",
            "summary": "Entscheidet (macht […]).",
        },
        "automation.b": {
            "id": "automation.b",
            "kind": "automation",
            "name": "Leicht",
            "last_triggered": "2026-12-01",
            "summary": "Schaltet das Licht ein.",
        },
        "automation.c": {
            "id": "automation.c",
            "kind": "automation",
            "name": "Eigen",
            "summary": "X.",
            "description": "Damit nachts niemand stolpert",
        },
    }
    chapter = {"id": "c", "title": "Flur", "objects": list(objects), "areas": []}
    text = engine.explain_chapter(chapter, objects, {}, "de")["summary"]["text"]
    assert text.index("‚Eigen‘: Damit nachts niemand stolpert.") < text.index("‚Leicht‘")
    assert "Schwer" not in text


def test_home_assistant_notification_in_words() -> None:
    from custom_components.hausbuch.explain.engine import explain_object

    config = {
        "triggers": [{"trigger": "time", "at": "06:00"}],
        "actions": [
            {"action": "notify.persistent_notification", "data": {"message": "Fertig"}},
            {
                "action": "persistent_notification.create",
                "data": {"message": "Los", "notification_id": "abc"},
            },
        ],
    }
    obj = {"id": "automation.x", "kind": "automation", "config": config, "source": {}}
    texts = [s["text"] for s in explain_object(obj, {}, "de")["steps"]]
    assert texts[1] == "Zeigt in Home Assistant die Benachrichtigung „Fertig“"
    assert texts[2].endswith("(Kennung „abc“)")
