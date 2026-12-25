"""Sätze, die früher falsch oder unvollständig waren."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hausbuch.explain.engine import explain_object

NAMES = {
    "light.flur": "Flur",
    "switch.pumpe": "Pumpe",
    "sensor.t": "Temp",
    "binary_sensor.fenster": "Bad",
    "input_datetime.start": "Start",
    "user:u1": "Anna",
    "unit:sensor.t": "°C",
    "class:binary_sensor.fenster": "window",
}
ON = {"action": "light.turn_on", "target": {"entity_id": "light.flur"}}
OFF = {"action": "light.turn_off", "target": {"entity_id": "light.flur"}}
WHEN = [{"trigger": "state", "entity_id": "light.flur", "to": "on"}]


def explain(kind: str = "automation", section: str | None = None, **config: Any) -> dict[str, Any]:
    object_id = "sensor.x" if kind in ("helper", "entity") else f"{kind}.x"
    item = {"id": object_id, "kind": kind, "section": section, "config": config, "source": {}}
    return explain_object(item, NAMES, "de")


def texts(**config: Any) -> list[str]:
    return [s["text"] for s in explain(**config)["steps"]]


def test_all_triggers_with_the_same_id_are_named() -> None:
    triggers = [{"trigger": "time", "at": f"0{n}:00", "id": "aus"} for n in (6, 8)]
    act = {"if": [{"condition": "trigger", "id": "aus"}], "then": [OFF]}
    steps = texts(triggers=triggers, actions=[act])
    assert any("Nr. 1 oder 2" in s for s in steps)


def test_clear_notification_is_not_a_message() -> None:
    call = {"action": "notify.handy", "data": {"message": "clear_notification"}}
    assert texts(triggers=WHEN, actions=[call])[-1] == "Löscht die Meldung auf „handy“ wieder"


def test_message_without_text_is_marked() -> None:
    step = explain(triggers=WHEN, actions=[{"action": "notify.handy", "data": {"title": "T"}}])
    assert step["steps"][-1]["rejected"]
    assert "ohne Text" in step["steps"][-1]["text"]
    good = explain(
        triggers=WHEN, actions=[{"action": "notify.handy", "data": {"message": "a"}}, ON]
    )
    assert not any(s.get("rejected") for s in good["steps"])


def test_fractions_of_a_second_survive() -> None:
    steps = texts(triggers=WHEN, actions=[{"delay": "00:00:00.5"}, {"delay": "00:00:10.5"}])
    assert steps[1:] == ["Wartet 0,5 Sekunden", "Wartet 10,5 Sekunden"]


def test_limits_of_a_trigger_are_never_dropped() -> None:
    who = {"trigger": "event", "event_type": "e", "context": {"user_id": ["u1", "u2", "u3"]}}
    odd = {"trigger": "state", "entity_id": "light.flur", "to": "on", "neuartig": 3}
    tag = {"trigger": "tag", "tag_id": "x", "device_id": "geraet"}
    note = {"trigger": "persistent_notification", "notification_id": "n5"}
    steps = texts(triggers=[who, odd, tag, note], actions=[ON])
    assert "von ‚Anna‘ oder 2 bestimmten Benutzerkonten" in steps[0]
    assert "weitere Einschränkung im Code" in steps[1]
    assert "Lesegerät" in steps[2]
    assert "n5" in steps[3]


def test_attribute_condition_keeps_its_duration() -> None:
    where = {
        "condition": "state",
        "entity_id": "light.flur",
        "attribute": "effect",
        "state": "x",
        "for": "00:05:00",
    }
    assert "seit mindestens 5 Minuten" in texts(triggers=WHEN, conditions=[where], actions=[ON])[1]


def test_units_and_device_classes() -> None:
    warm = {"trigger": "numeric_state", "entity_id": "sensor.t", "above": 37}
    window = {"trigger": "state", "entity_id": "binary_sensor.fenster", "to": "on"}
    steps = texts(triggers=[warm, window], actions=[ON])
    assert steps[0] == "Wenn ‚Temp‘ über 37 °C steigt"
    assert steps[1] == "Wenn ‚Bad‘ auf ‚offen‘ (an) wechselt"


def test_start_values_are_shown_when_used() -> None:
    call = {"action": "number.set_value", "target": {"entity_id": "number.x"}}
    steps = texts(
        triggers=WHEN,
        variables={
            "basis": "{{ states('sensor.t') }}",
            "soll": "{{ basis }}",
            "fremd": "{{ now() }}",
        },
        actions=[call | {"data": {"value": "{{ soll }}"}}],
    )
    first = next(s for s in steps if s.startswith("Legt beim Start fest"))
    assert "soll" in first
    assert "basis" in first
    assert "fremd" not in first


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        (
            "{{ (as_timestamp(now()) - as_timestamp(states('input_datetime.start'))) > 2700 }}",
            "seit dem Zeitpunkt in ‚Start‘ mehr als 45 Minuten vergangen",
        ),
        (
            "{{ (now() - this.attributes.last_triggered).total_seconds() > 120 }}",
            "seit dem letzten Lauf dieses Ablaufs mehr als 2 Minuten vergangen",
        ),
    ],
)
def test_elapsed_time_in_words(template: str, expected: str) -> None:
    where = [{"condition": "template", "value_template": template}]
    assert expected in texts(triggers=WHEN, conditions=where, actions=[ON])[1]


def test_value_is_not_called_a_check() -> None:
    assert "prüft, ob" not in explain("entity", "template", state="{{ thema }}")["summary"]
    good = explain("entity", "template", state="{{ is_state('light.flur', 'on') }}")
    assert "prüft, ob" in good["summary"]


def test_shortened_branch_is_announced_once() -> None:
    cases = [
        {
            "conditions": [{"condition": "state", "entity_id": "light.flur", "state": s}],
            "sequence": [ON, {"action": "switch.turn_on", "target": {"entity_id": "switch.pumpe"}}],
        }
        for s in ("on", "off")
    ]
    assert "weiter" not in explain(triggers=WHEN, actions=[{"choose": cases}])["summary"]
