"""Feste Einstellungen, Zwischenwerte und Schrittarten."""

import pytest

from custom_components.hausbuch.explain.engine import explain_object

NAMES = {"light.a": "Lampe A", "light.b": "Lampe B", "area:wc": "WC"}
ON = {"action": "light.turn_on", "target": {"entity_id": "light.a"}}


def explain(kind, config, language="de"):
    return explain_object({"kind": kind, "config": config, "source": {}}, NAMES, language)


def texts(result):
    return [s["text"] for s in result["steps"]]


def automation(variables, *actions, **more):
    return explain(
        "automation",
        {
            "variables": variables,
            "triggers": [{"trigger": "event", "event_type": "e"}],
            "actions": list(actions),
            **more,
        },
    )


def when(template, then=None):
    return {"if": [template], "then": then or [ON]}


def test_never_running_branches_are_left_out_and_counted():
    result = automation({"wahl": "aus"}, when("{{ wahl == 'an' }}", [ON, ON]), {"delay": 5})
    shown = texts(result)
    assert not any("Lampe A" in x for x in shown)
    assert shown[0].startswith("2 Schritte der Vorlage fehlen")
    assert "Lampe A" not in result["summary"]


def test_always_true_condition_disappears():
    result = automation({"opts": ["a"]}, when("{{ 'a' in opts }}"))
    assert texts(result)[-1] == "Schaltet ‚Lampe A‘ ein"
    assert result["steps"][-1]["depth"] == 0


def test_everything_after_a_guard_that_never_holds_is_gone():
    result = automation({"x": 1}, "{{ x == 2 }}", ON)
    assert not any("Lampe" in t for t in texts(result))


@pytest.mark.parametrize(
    "variables",
    [
        {"wahl": "{{ states('sensor.x') }}"},
        {"wahl": {"__input__": "wahl"}},
        {},
    ],
)
def test_open_values_never_remove_anything(variables):
    result = automation(variables, when("{{ wahl == 'an' }}"))
    assert any("Lampe A" in t for t in texts(result))


def test_value_changed_on_the_way_is_not_fixed():
    result = automation({"wahl": "aus"}, {"variables": {"wahl": "an"}}, when("{{ wahl == 'an' }}"))
    assert any("Lampe A" in t for t in texts(result))


def test_script_variables_may_be_overridden_by_the_caller():
    config = {"sequence": [{"variables": {"wahl": "aus"}}, when("{{ wahl == 'an' }}")]}
    assert any("Lampe A" in t for t in texts(explain("script", config)))


@pytest.mark.parametrize(
    ("template", "german", "english"),
    [
        ("{{ modus == 'x' }}", "die Angabe ‚Modus‘ den Wert ‚x‘ hat", "Modus"),
        ("{{ not modus }}", "die Angabe ‚Modus‘ nicht zutrifft", "is not true"),
        ("{{ modus | length > 0 }}", "die Angabe ‚Modus‘ nicht leer ist", "is not empty"),
        ("{{ modus is defined }}", "die Angabe ‚Modus‘ vorhanden ist", "is present"),
        ("{{ wait.trigger is none }}", "beim Warten nichts passiert ist", "while waiting"),
        ("{{ repeat.index == 1 }}", "es der erste Durchgang ist", "first pass"),
        (
            "{{ expand('light.a') | selectattr('state', '==', 'on') | list | count > 0 }}",
            "mindestens eins von ‚Lampe A‘ ‚an‘ ist",
            "at least one of",
        ),
    ],
)
def test_named_values_are_put_into_words(template, german, english):
    config = {"fields": {"modus": {"name": "Modus"}}, "sequence": [when(template)]}
    assert german in " ".join(texts(explain("script", config)))
    assert english in " ".join(texts(explain("script", config, "en")))


def test_unknown_names_still_fall_back_to_the_code():
    result = explain("script", {"sequence": [when("{{ fremd == 'x' }}")]})
    assert "Vorlage im Code" in " ".join(texts(result))


def test_area_assignment_names_the_area_not_its_entities():
    step = {
        "action": "homeassistant.add_entity_to_area",
        "data": {"area_id": "wc", "entity_id": "light.a"},
    }
    assert texts(explain("script", {"sequence": [step]})) == ["Ordnet ‚Lampe A‘ neu zu: ‚WC‘"]


def test_every_step_has_a_kind():
    result = automation(
        {},
        {"choose": [{"conditions": ["{{ is_state('light.a','on') }}"], "sequence": [ON]}]},
        {"if": ["{{ is_state('light.a','on') }}"], "then": [ON], "else": [{"delay": 1}]},
        {"repeat": {"count": 2, "sequence": [{"stop": "x"}]}},
    )
    assert [s["kind"] for s in result["steps"]] == [
        *("trigger", "choose", "case", "do"),
        *("if", "do", "else", "wait", "repeat", "stop"),
    ]
