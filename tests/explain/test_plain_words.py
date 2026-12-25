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


def test_block_choice_reads_like_the_short_form() -> None:
    long = "{% if is_state('light.flur', 'on') %}170{% else %}85{% endif %}"
    short = "{{ 170 if is_state('light.flur', 'on') else 85 }}"
    told = [explain("entity", "template", state=x)["summary"] for x in (long, short)]
    assert told[0] == told[1] and "170, wenn ‚Flur‘ ‚an‘ ist, sonst 85" in told[0]


def test_fixed_choice_in_a_message() -> None:
    text = "{% if n != '' %}{{ n }}{% else %}{{ x|foo }}{% endif %} ist offen"
    call = {"action": "notify.handy", "data": {"message": text}}
    steps = texts(triggers=WHEN, variables={"n": "Bad"}, actions=[call])
    assert "„Bad ist offen“" in steps[-1]


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("{{ trigger.from_state.state != trigger.to_state.state }}", "wirklich geändert"),
        ("{{ trigger.from_state is not none }}", "vorher schon einen Zustand"),
        ("{{ this.attributes.last_triggered is none }}", "dieser Ablauf noch nie gelaufen ist"),
        ("{{ repeat.index > 17 }}", "mindestens der 18. Durchgang"),
        ("{{ trigger.event.data.x in [1, [1]] }}", "den Wert 1 hat"),
        ("{{ trigger.event.data.x == 'off' }}", "den Wert „off“ hat"),
        (
            "{{ now() - as_datetime(state_attr('sensor.t', 'zuletzt')) > timedelta(hours=20) }}",
            "im Attribut „zuletzt“ von ‚Temp‘ mehr als 20 Stunden",
        ),
        ("{{ [states('sensor.t')|float, 0] | max > 5 }}", "der größere Wert von"),
    ],
)
def test_more_conditions_in_words(template: str, expected: str) -> None:
    where = [{"condition": "template", "value_template": template}]
    text = texts(triggers=WHEN, conditions=where, actions=[ON])[1]
    assert expected in text and "Code" not in text


def test_prefilled_field_is_not_a_default() -> None:
    steps = texts_of_script(fields={"m": {"default": "pv"}}, sequence=[ON])
    assert "im Formular vorausgefüllt mit „pv“" in " ".join(steps)
    assert "ohne Angabe" not in " ".join(steps)


def texts_of_script(**config: Any) -> list[str]:
    return [s["text"] for s in explain("script", **config)["steps"]]


def test_class_word_never_contradicts_the_name() -> None:
    names = {**NAMES, "binary_sensor.fenster": "Tor geschlossen"}
    config = {
        "triggers": [{"trigger": "state", "entity_id": "binary_sensor.fenster", "to": "on"}],
        "actions": [ON],
    }
    item = {"id": "automation.x", "kind": "automation", "config": config, "source": {}}
    assert explain_object(item, names, "de")["steps"][0]["text"].endswith("auf ‚an‘ wechselt")


def test_start_values_behind_long_steps_are_found() -> None:
    steps = texts_of_script(
        variables={"dauer": 15},
        sequence=[
            {"action": "script.z", "data": {"x": "y" * 2000}},
            {"delay": {"minutes": "{{ dauer | foo }}"}},
        ],
    )
    assert any("dauer = 15" in s for s in steps)


def test_and_inside_or_gets_brackets() -> None:
    time = {"condition": "time", "after": "15:00:00", "before": "19:00:00", "weekday": ["mon"]}
    lamp = {"condition": "state", "entity_id": "light.flur", "state": "on"}
    where = [{"condition": "or", "conditions": [time, lamp]}]
    summary = explain(triggers=WHEN, conditions=where, actions=[ON])["summary"]
    assert "(es zwischen 15:00 und 19:00 Uhr ist und es Montag ist) oder" in summary


def test_yes_no_values_build_on_each_other() -> None:
    values = {
        "a": "{{ laut | bool(false) }}",
        "b": "{{ a and is_state('light.flur', 'on') }}",
        "c": "{{ laut and is_state('light.flur', 'on') }}",
    }
    text = texts_of_script(fields={"laut": {}}, sequence=[{"variables": values}, ON])[1]
    assert "b = ja, wenn der Zwischenwert ‚a‘ zutrifft und ‚Flur‘ ‚an‘ ist" in text
    assert "c (siehe Code)" in text


def test_critical_alert_and_short_tables() -> None:
    push = {"push": {"sound": {"critical": 1}}}
    call = {"action": "notify.handy", "data": {"message": "Alarm", "data": push}}
    assert "kritische Meldung" in texts(triggers=WHEN, actions=[call])[1]
    table = "{{ {'Sommer': 0, 'Winter': 1}.get(m, 0) }}"
    call = {"action": "script.z", "data": {"wert": table}}
    assert "„Winter“ → 1, sonst 0" in texts_of_script(fields={"m": {}}, sequence=[call])[-1]


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        (
            (
                "{% if is_state('light.flur', 'on') %}{% if is_state('switch.pumpe', 'on') %}1"
                "{% else %}2{% endif %}{% else %}3{% endif %}"
            ),
            "(1, wenn ‚Pumpe‘ ‚an‘ ist, sonst 2), wenn ‚Flur‘ ‚an‘ ist, sonst 3",
        ),
        (
            "{{ [states('sensor.t')|float, 5]|max - 3 }}",
            "((der größere Wert von Wert von ‚Temp‘ und 5)",
        ),
    ],
)
def test_nested_values_keep_their_brackets(template: str, expected: str) -> None:
    assert expected in explain("entity", "template", state=template)["summary"]


def test_default_yes_is_told() -> None:
    values = {"a": "{{ t | default(true) | bool }}", "b": "{{ t | default(false) | bool }}"}
    values["c"] = "{{ t | default(x) | bool }}"
    text = texts_of_script(fields={"t": {}}, sequence=[{"variables": values}, ON])[1]
    assert "a = ja, wenn die Angabe ‚t‘ fehlt oder zutrifft" in text
    assert "b = ja, wenn die Angabe ‚t‘ zutrifft" in text
    assert "c (siehe Code)" in text


def test_or_inside_and_gets_brackets() -> None:
    either = "{{ is_state('light.flur', 'on') or is_state('switch.pumpe', 'on') }}"
    warm = {"condition": "numeric_state", "entity_id": "sensor.t", "above": 5}
    where = [{"condition": "template", "value_template": either}, warm]
    summary = explain(
        triggers=WHEN, conditions=[{"condition": "and", "conditions": where}], actions=[ON]
    )["summary"]
    assert "(‚Flur‘ ‚an‘ ist oder ‚Pumpe‘ ‚an‘ ist) und" in summary


def test_reassigned_value_is_not_fixed() -> None:
    text = "{% set a = 1 %}{% if is_state('light.flur', 'on') %}{% set a = 2 %}{% endif %}{{ a }}"
    call = {"action": "notify.handy", "data": {"message": f"Wert {text}"}}
    assert "Wert 1" not in texts(triggers=WHEN, actions=[call])[-1]


def test_clearing_an_alert_is_not_critical() -> None:
    push = {"push": {"sound": {"critical": 1}}}
    call = {"action": "notify.handy", "data": {"message": "clear_notification", "data": push}}
    assert "kritisch" not in texts(triggers=WHEN, actions=[call])[-1]
    push = {"push": {"sound": {"critical": 1, "volume": 0}}}
    call = {"action": "notify.handy", "data": {"message": "x", "data": push}}
    assert "kritisch" not in texts(triggers=WHEN, actions=[call])[-1]


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Tor zu", "‚an‘"), ("Gate closed", "‚an‘"), ("Zubau Fenster", "‚offen‘ (an)")],
)
def test_names_that_already_say_the_state(name: str, expected: str) -> None:
    names = {**NAMES, "binary_sensor.fenster": name}
    config = {
        "triggers": [{"trigger": "state", "entity_id": "binary_sensor.fenster", "to": "on"}],
        "actions": [ON],
    }
    item = {"id": "automation.x", "kind": "automation", "config": config, "source": {}}
    assert f"auf {expected} wechselt" in explain_object(item, names, "de")["steps"][0]["text"]


def test_rest_of_a_table_is_never_hidden() -> None:
    table = "{{ {'a': 1}.get(m, states('sensor.t')) }}"
    call = {"action": "script.z", "data": {"wert": table}}
    step = explain("script", fields={"m": {}}, sequence=[call])["steps"][-1]
    assert "sonst […]" in step["text"] and step["code"]


@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("{{ state_attr('sensor.t', 'a') == '5' }}", "„5“ (als Text)"),
        ("{{ states('sensor.t') | int > 20 }}", "mindestens 21"),
        ("{{ states('sensor.t') | round == 20 }}", "(gerundet)"),
        ("{{ states('sensor.t') | float(0) < 5 }}", "unter 5 liegt (oder kein Wert da ist)"),
    ],
)
def test_small_differences_that_matter(template: str, expected: str) -> None:
    where = [{"condition": "template", "value_template": template}]
    assert expected in texts(triggers=WHEN, conditions=where, actions=[ON])[1]


def test_no_hint_when_the_spare_value_does_not_matter() -> None:
    where = [{"condition": "template", "value_template": "{{ states('sensor.t')|float(0) > 5 }}"}]
    assert "kein Wert" not in texts(triggers=WHEN, conditions=where, actions=[ON])[1]


def test_defined_is_not_the_same_as_having_a_value() -> None:
    template = "{{ trigger.from_state is defined }}"
    where = [{"condition": "template", "value_template": template}]
    step = explain(triggers=WHEN, conditions=where, actions=[ON])["steps"][1]
    assert step["code"] and "vorher" not in step["text"]


def test_checked_value_needs_no_hint() -> None:
    template = "{{ is_number(states('sensor.t')) and states('sensor.t')|float(0) < 5 }}"
    where = [{"condition": "template", "value_template": template}]
    step = explain(triggers=WHEN, conditions=where, actions=[ON])["steps"][1]
    assert (
        step["text"] == "Nur wenn ‚Temp‘ einen Zahlenwert hat und der Wert von ‚Temp‘ unter 5 liegt"
    )
    assert not step["code"]
