"""Fälle aus der ersten Prüfung: Ziele in Templates, Laufzeit-Entitäten, Protokolldienste."""

from __future__ import annotations

import re

import pytest

from custom_components.hausbuch.collect.refs import logic_refs
from custom_components.hausbuch.jinja import outcome
from custom_components.hausbuch.models import Known, RefResult

KNOWN = Known(
    entities={"light.a", "light.b", "light.c", "input_boolean.x", "script.s", "sensor.t"},
    domains={"light", "input_boolean", "script", "sensor", "scene", "group"},
)


def refs(*actions: object, **config: object) -> RefResult:
    return logic_refs("script", {"sequence": list(actions), **config}, KNOWN, "script.test")


def by_type(result: RefResult, kind: str) -> set[str]:
    return {r.to for r in result.refs if r.type == kind}


def on(target: object, **data: object) -> dict:
    return {"action": "light.turn_on", "target": {"entity_id": target}, "data": data}


def test_queried_entity_is_not_a_target() -> None:
    result = refs(on("{{ 'light.a' if is_state('light.b', 'on') else 'light.c' }}"))
    assert by_type(result, "controls") == {"light.a", "light.c"}
    assert by_type(result, "reads") == {"light.b"}
    assert {e for e, _s in result.switches} == {"light.a", "light.c"}


def test_block_template_as_target() -> None:
    result = refs(on("{% if is_state('light.c', 'on') %} light.a {% else %} light.b {% endif %}"))
    assert by_type(result, "controls") == {"light.a", "light.b"}
    assert by_type(result, "reads") == {"light.c"}


def test_variable_as_target() -> None:
    result = refs({"variables": {"ziel": "light.a"}}, on("{{ ziel }}"))
    assert "light.a" in by_type(result, "controls")


def test_service_template_does_not_call_helpers() -> None:
    result = refs(
        {"action": "light.turn_{{ 'on' if is_state('input_boolean.x', 'on') else 'off' }}"}
    )
    assert not by_type(result, "calls")
    result = refs(
        {"action": "{{ 'script.s' if is_state('input_boolean.x', 'on') else 'light.x' }}"}
    )
    assert by_type(result, "calls") == {"script.s"}


@pytest.mark.parametrize(
    ("template", "entities", "choice"),
    [
        ("{{ ['light.a', 'light.b'] | join(',') }}", ["light.a", "light.b"], False),
        (
            "{{ {'x': 'light.a', 'y': 'light.b'}[states('sensor.t')] }}",
            ["light.a", "light.b"],
            True,
        ),
        ("{% set z = 'light.a' %}{{ z }}", ["light.a"], False),
        ("{{ unbekannt }}", [], False),
        ("{{ ['light.a', 'light.b'] | reject('eq', 'light.a') | list }}", ["light.b"], True),
    ],
)
def test_outcome(template: str, entities: list[str], choice: bool) -> None:
    result = outcome(template)
    assert result is not None
    assert (result.entities, result.choice, result.complete) == (entities, choice, bool(entities))
    assert outcome("{{ kaputt( }}") is None


def test_runtime_entities_are_remembered() -> None:
    result = refs(
        {"action": "scene.create", "data": {"scene_id": "vorher_{{ x }}", "snapshot_entities": ["light.a"]}},
        {"action": "group.set", "data": {"object_id": "dyn", "entities": ["light.b"]}},
    )  # fmt: skip
    assert any(re.fullmatch(p, "scene.vorher_bad") for p in result.creates)
    assert any(re.fullmatch(p, "group.dyn") for p in result.creates)
    assert not by_type(result, "controls")
    assert by_type(result, "reads") == {"light.a", "light.b"}


def test_noting_is_not_controlling() -> None:
    result = refs(
        {"action": "logbook.log", "data": {"name": "x", "message": "y", "entity_id": "light.a"}},
        {"action": "recorder.purge_entities", "target": {"entity_id": "light.b"}},
    )
    assert not by_type(result, "controls")


def test_all_and_brightness_zero() -> None:
    result = refs({"action": "light.turn_off", "target": {"entity_id": "all"}})
    assert by_type(result, "controls") == {"light.a", "light.b", "light.c"}
    assert refs(on("light.a", brightness=0)).switches == {("light.a", "off")}
