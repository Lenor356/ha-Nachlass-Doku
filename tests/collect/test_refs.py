"""Verknüpfungserkennung."""

from __future__ import annotations

import pytest

from custom_components.hausbuch.collect.refs import (
    config_refs,
    dashboard_refs,
    knx_addresses,
    logic_refs,
    pyscript_functions,
    seconds,
    split_ids,
)
from custom_components.hausbuch.models import Known, RefResult

UUID = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def known() -> Known:
    """Kleine erfundene Anlage."""
    entities = {
        "light.flur",
        "light.kueche",
        "switch.pumpe",
        "sensor.temp",
        "sensor.fenster_bad",
        "sensor.fenster_flur",
        "binary_sensor.tuer",
        "input_number.grenze",
        "input_datetime.wecker",
        "input_boolean.urlaub",
        "script.gute_nacht",
        "scene.film",
        "sun.sun",
        "zone.home",
        "person.eva",
    }
    return Known(
        entities=entities,
        registry_ids={UUID: "light.flur"},
        devices={"dev1"},
        areas={"flur": {"light.flur", "sensor.temp"}, "leer": set()},
        floors={"eg": {"light.flur", "light.kueche"}},
        labels={"nacht": {"switch.pumpe", "light.kueche"}},
        services={"light.turn_on", "light.turn_off", "script.turn_on", "notify.handy"},
        domains={e.split(".")[0] for e in entities},
    )


def pairs(result: RefResult) -> set[tuple[str, str]]:
    return {(r.to, r.type) for r in result.refs}


def automation(known: Known, **config: object) -> RefResult:
    return logic_refs("automation", config, known, "automation.test")


def action(known: Known, *steps: object) -> RefResult:
    return automation(known, actions=list(steps))


def test_direct_script_call(known: Known) -> None:
    result = action(known, {"action": "script.gute_nacht"})
    assert pairs(result) == {("script.gute_nacht", "calls")}
    assert not result.missing


def test_old_and_new_spelling_give_the_same(known: Known) -> None:
    check = {"condition": "state", "entity_id": "input_boolean.urlaub", "state": "off"}
    old = automation(
        known,
        trigger={"platform": "state", "entity_id": "binary_sensor.tuer", "to": "on"},
        condition=check,
        action={"service": "light.turn_on", "entity_id": "light.flur, light.kueche"},
    )
    target = {"entity_id": ["light.flur", "light.kueche"]}
    new = automation(
        known,
        triggers=[{"trigger": "state", "entity_id": ["binary_sensor.tuer"], "to": "on"}],
        conditions=[check],
        actions=[{"action": "light.turn_on", "target": target}],
    )
    assert pairs(old) == pairs(new)
    assert pairs(new) == {
        ("binary_sensor.tuer", "triggers"),
        ("input_boolean.urlaub", "checks"),
        ("light.flur", "controls"),
        ("light.kueche", "controls"),
    }


def test_script_turn_on_is_a_call(known: Known) -> None:
    step = {"action": "script.turn_on", "target": {"entity_id": "script.gute_nacht"}}
    assert pairs(action(known, step)) == {("script.gute_nacht", "calls")}


def test_service_names_are_no_entities(known: Known) -> None:
    result = action(
        known,
        {"action": "light.turn_on", "data": {"text": "light.turn_on und mehr"}},
        {"action": "{{ 'light.turn_on' if true else 'light.turn_off' }}"},
    )
    assert not result.refs
    assert not result.missing


def test_new_purpose_triggers(known: Known) -> None:
    result = automation(
        known,
        triggers=[{"trigger": "light.turned_on", "target": {"area_id": "flur"}}],
        conditions=[{"condition": "light.is_on", "target": {"entity_id": "light.kueche"}}],
    )
    assert ("light.flur", "triggers") in pairs(result)
    assert ("light.kueche", "checks") in pairs(result)
    assert not any(r.to.startswith("light.turned") for r in result.refs)


@pytest.mark.parametrize(
    "template",
    [
        "{{ states('sensor.temp') }}",
        '{{ states("sensor.temp") | float }}',
        "{{ states.sensor.temp.state }}",
        "{{ is_state('sensor.temp', 'on') }}",
        "{{ state_attr('sensor.temp', 'x') }}",
        "{{ has_value('sensor.temp') }}",
        "{% set x = 'sensor.temp' %}{{ states(x) }}",
        "{{ expand(['sensor.temp', 'light.flur']) }}",
        "[[[ return states['sensor.temp'].state ]]]",
    ],
)
def test_templates(known: Known, template: str) -> None:
    result = action(known, {"variables": {"x": template}})
    assert ("sensor.temp", "reads") in pairs(result)
    assert not result.missing


def test_template_comment_does_not_count(known: Known) -> None:
    result = action(known, {"variables": {"x": "{# states('sensor.temp') #}{{ 1 }}"}})
    assert not result.refs


def test_unknown_entity_in_template_is_medium(known: Known) -> None:
    result = action(known, {"variables": {"x": "{{ states('sensor.weg') }}"}})
    assert [(m.ref, m.certainty) for m in result.missing] == [("sensor.weg", "medium")]


def test_joined_names_are_dynamic(known: Known) -> None:
    result = action(known, {"variables": {"x": "{{ states('sensor.fenster_' ~ raum) }}"}})
    found = {(r.to, r.certainty) for r in result.refs}
    assert found == {("sensor.fenster_bad", "dynamic"), ("sensor.fenster_flur", "dynamic")}
    assert result.dynamic
    assert not result.missing


@pytest.mark.parametrize(
    "text", ["{{ states('sensor.%s' % raum) }}", "{{ states('sensor.{}'.format(raum)) }}"]
)
def test_formatted_names_are_dynamic(known: Known, text: str) -> None:
    result = action(known, {"variables": {"x": text}})
    assert result.dynamic
    assert not result.missing


def test_helper_as_threshold_and_time(known: Known) -> None:
    result = automation(
        known,
        triggers=[
            {
                "trigger": "numeric_state",
                "entity_id": "sensor.temp",
                "above": "input_number.grenze",
                "for": {"minutes": "{{ states('input_number.grenze') | int }}"},
            },
            {"trigger": "time", "at": {"entity_id": "input_datetime.wecker", "offset": "-1:00"}},
        ],
    )
    assert ("input_number.grenze", "reads") in pairs(result)
    assert ("input_datetime.wecker", "triggers") in pairs(result)


def test_nested_steps_have_a_place(known: Known) -> None:
    repeat = {
        "until": "{{ is_state('sensor.temp','1') }}",
        "sequence": [{"parallel": [{"scene": "scene.film"}]}],
    }
    either = {"or": [{"condition": "sun"}, "{{ is_state('sun.sun','x') }}"]}
    zone = {"condition": "zone", "entity_id": "person.eva", "zone": "zone.home"}
    result = action(
        known,
        {
            "choose": [{"conditions": [either], "sequence": [{"repeat": repeat}]}],
            "default": [{"if": [zone], "then": [{"event": "fertig"}]}],
        },
    )
    where = {r.to: r.where for r in result.refs}
    base = "actions[0].choose[0]"
    assert where["scene.film"] == f"{base}.sequence[0].repeat.sequence[0].parallel[0]"
    assert where["sun.sun"] == f"{base}.conditions[0].or[1]"
    assert where["person.eva"] == "actions[0].default[0].if[0]"
    assert where["ext:event:fertig"] == "actions[0].default[0].then[0]"


def test_disabled_steps_are_marked(known: Known) -> None:
    inner = {"action": "switch.turn_on", "target": {"entity_id": "switch.pumpe"}}
    result = action(known, {"enabled": False, "if": [], "then": [inner]})
    assert [r.disabled for r in result.refs] == [True]
    assert not result.switches


def test_targets_by_area_floor_label_device_and_uuid(known: Known) -> None:
    result = action(
        known,
        {"action": "light.turn_on", "target": {"area_id": "flur"}},
        {"action": "homeassistant.turn_off", "target": {"label_id": ["nacht"]}},
        {"action": "light.turn_on", "target": {"floor_id": "eg", "device_id": "dev1"}},
        {"device_id": "dev1", "domain": "light", "type": "turn_on", "entity_id": UUID},
        {"action": "light.turn_on", "target": {"area_id": "gibts_nicht", "device_id": "weg"}},
    )
    found = pairs(result)
    assert ("light.flur", "controls") in found
    assert ("sensor.temp", "controls") not in found  # light.turn_on trifft nur Lichter
    assert ("switch.pumpe", "controls") in found
    assert ("device:dev1", "controls") in found
    assert {(m.ref, m.kind) for m in result.missing} >= {("gibts_nicht", "area"), ("weg", "device")}


def test_external_targets(known: Known) -> None:
    result = action(
        known,
        {"action": "mqtt.publish", "data": {"topic": "haus/licht", "payload": "1"}},
        {"action": "modbus.write_register", "data": {"hub": "wp", "address": 5010, "slave": 2}},
        {"action": "knx.send", "data": {"address": ["1/2/3"], "payload": 1}},
        {"action": "rest_command.melden"},
        {"action": "shell_command.sichern"},
        {"action": "pyscript.rechnen"},
        {"action": "notify.handy", "data": {"message": "{{ states('sensor.temp') }}"}},
        {"event": "meins"},
    )
    assert pairs(result) == {
        ("ext:mqtt:haus/licht", "controls"),
        ("ext:modbus:wp/2/5010", "controls"),
        ("ext:knx:1/2/3", "controls"),
        ("ext:http:rest_command.melden", "calls"),
        ("ext:shell:sichern", "calls"),
        ("ext:pyscript:rechnen", "calls"),
        ("ext:notify:handy", "calls"),
        ("sensor.temp", "reads"),
        ("ext:event:meins", "calls"),
    }


def test_external_triggers(known: Known) -> None:
    result = automation(
        known,
        triggers=[
            {"trigger": "mqtt", "topic": "a/b"},
            {"trigger": "webhook", "webhook_id": "geheim"},
            {"trigger": "event", "event_type": "knx_event", "event_data": {"destination": "1/1/1"}},
            {"trigger": "conversation", "command": ["Licht aus"]},
            {"trigger": "homeassistant", "event": "start"},
        ],
    )
    found = {r.to for r in result.refs}
    assert {"ext:mqtt:a/b", "ext:event:knx_event", "ext:knx:1/1/1"} <= found
    assert "ext:webhook:automation.test" in found
    assert not any("geheim" in to for to in found)
    assert result.commands == ["Licht aus"]
    assert result.has_start_trigger


def test_get_actions_only_read(known: Known) -> None:
    step = {"action": "todo.get_items", "target": {"entity_id": "sensor.temp"}}
    assert pairs(action(known, step)) == {("sensor.temp", "reads")}


def test_missing_structured_entity_is_certain(known: Known) -> None:
    result = action(known, {"action": "light.turn_on", "target": {"entity_id": "light.weg"}})
    assert [(m.ref, m.certainty) for m in result.missing] == [("light.weg", "high")]
    assert not action(known, {"action": "light.turn_on", "entity_id": "all"}).missing


def test_waits(known: Known) -> None:
    result = automation(
        known,
        triggers=[{"trigger": "state", "entity_id": "light.flur", "for": "01:00:00"}],
        actions=[
            {"delay": {"minutes": 20}},
            {"wait_template": "{{ is_state('light.flur','off') }}", "timeout": 1800},
        ],
    )
    found = [(w.kind, w.seconds) for w in result.waits]
    assert found == [("for", 3600), ("delay", 1200), ("wait", 1800)]


def test_scene_and_helpers(known: Known) -> None:
    scene = logic_refs("scene", {"entities": {"light.flur": "on"}}, known)
    assert pairs(scene) == {("light.flur", "controls")}
    group = config_refs({"entities": [UUID, "light.kueche"], "hide": True}, known, kind="contains")
    assert pairs(group) == {("light.flur", "contains"), ("light.kueche", "contains")}
    template = config_refs({"state": "{{ states('sensor.temp') }}", "name": "X"}, known)
    assert pairs(template) == {("sensor.temp", "reads")}


def test_dashboard(known: Known) -> None:
    tap = {"action": "call-service", "service": "script.gute_nacht"}
    cards = [
        {"type": "tile", "entity": "light.flur"},
        {"type": "entities", "entities": ["sensor.temp", {"entity": "light.weg"}]},
        {"type": "button", "tap_action": tap},
        {"type": "markdown", "content": "{{ states('switch.pumpe') }}"},
        {"type": "custom:auto-entities", "filter": {"include": [{"entity_id": "*x"}]}},
    ]
    config = {"views": [{"title": "Unten", "path": "eg", "cards": cards}]}
    result, places = dashboard_refs(config, known, "dashboard:x")
    assert pairs(result) == {
        ("light.flur", "shows"),
        ("sensor.temp", "shows"),
        ("light.weg", "shows"),
        ("script.gute_nacht", "calls"),
        ("switch.pumpe", "shows"),
    }
    assert places == {"views[0]": "Unten\neg"}
    assert [m.ref for m in result.missing] == ["light.weg"]
    assert result.dynamic == [("*x", "views[0]")]


def test_pyscript(known: Known) -> None:
    source = (
        "@service('pyscript.rechnen')\n"
        "def a():\n    '''Warum'''\n    light.flur.turn_on()\n\n"
        "@state_trigger(\"binary_sensor.tuer == 'on'\")\n"
        "def b():\n    state.get('sensor.temp')\n"
    )
    first, second = pyscript_functions(source, known) or []
    assert first["services"] == ["rechnen"]
    assert first["doc"] == "Warum"
    assert pairs(first["result"]) == {("light.flur", "reads")}
    assert pairs(second["result"]) == {("binary_sensor.tuer", "triggers"), ("sensor.temp", "reads")}
    assert pyscript_functions("def kaputt(:", known) is None


@pytest.mark.parametrize("config", [None, [], "x", {"actions": [None, 1, ["x"], {"action": 3}]}])
def test_broken_configs_do_not_raise(known: Known, config: object) -> None:
    logic_refs("automation", config, known)
    logic_refs("script", {"sequence": config}, known)
    config_refs(config, known)
    dashboard_refs(config, known)


def test_small_helpers() -> None:
    assert seconds("01:02:03") == 3723
    assert seconds("00:05") == 300
    assert seconds({"hours": 1, "minutes": "x"}) is None
    assert seconds("{{ 1 }}") is None
    assert split_ids("light.a, light.b") == ["light.a", "light.b"]
    config = {"address": "1/2/3", "x": [{"y": "4/5/6"}], "z": "1/2"}
    assert knx_addresses(config) == ["1/2/3", "4/5/6", "1/2"]


def test_group_target_follows_home_assistant(known: Known) -> None:
    """Versteckte und Einstellungs-Entitäten trifft ein Bereich nicht, ein direktes Label schon."""
    known.skipped = {"light.kueche", "light.flur"}
    known.labelled = {"nacht": {"light.kueche"}}
    area = action(known, {"action": "light.turn_on", "target": {"area_id": "flur"}})
    assert pairs(area) == set()
    label = action(known, {"action": "light.turn_on", "target": {"label_id": "nacht"}})
    assert pairs(label) == {("light.kueche", "controls")}


def test_label_narrowed_by_integration_and_domain(known: Known) -> None:
    known.platforms = {"light.kueche": "hue", "switch.pumpe": "knx", "light.flur": "hue"}
    # Nur über sein Gerät gekennzeichnet: label_entities() liefert das nicht.
    known.labels["nacht"].add("light.flur")
    known.labelled = {"nacht": {"light.kueche", "switch.pumpe"}}
    for text in (
        "{{ label_entities('nacht')\n | select('in', integration_entities('hue')) | list }}",
        "{{ label_entities('nacht') | select('match', '^light\\\\.') | list }}",
    ):
        result = action(known, {"variables": {"ziel": text}})
        assert {r.to for r in result.refs} == {"light.kueche"}, text


def test_assigning_an_area_switches_nothing_there(known: Known) -> None:
    step = {
        "action": "homeassistant.add_entity_to_area",
        "data": {"area_id": "flur", "entity_id": "switch.pumpe"},
    }
    assert {r.to for r in action(known, step).refs} == {"switch.pumpe"}
