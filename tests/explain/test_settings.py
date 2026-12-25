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
    assert shown[0].startswith("2 Auslöser und Schritte fehlen")
    assert "Lampe A" not in result["summary"]


def test_always_true_condition_disappears():
    result = automation({"opts": ["a"]}, when("{{ 'a' in opts }}"))
    assert texts(result)[-1] == "Schaltet ‚Lampe A‘ ein"
    assert result["steps"][-1]["depth"] == 0


def test_everything_after_a_guard_that_never_holds_is_gone():
    result = automation({"x": 1}, {"delay": 5}, "{{ x == 2 }}", ON)
    assert not any("Lampe" in t for t in texts(result))


def test_routine_that_never_does_anything_says_so_and_stays_visible():
    result = automation({"x": 1}, "{{ x == 2 }}", ON)
    assert result["summary"].startswith("Mit den aktuellen Einstellungen passiert hier nie etwas")
    assert any("Lampe" in t for t in texts(result))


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


def test_script_defaults_may_be_overridden_by_the_caller():
    config = {"variables": {"wahl": "aus"}, "sequence": [when("{{ wahl == 'an' }}")]}
    assert any("Lampe A" in t for t in texts(explain("script", config)))


def test_first_step_of_a_script_wins_over_the_caller():
    config = {"sequence": [{"variables": {"wahl": "aus"}}, when("{{ wahl == 'an' }}")]}
    assert not any("Lampe A" in t for t in texts(explain("script", config)))


def test_value_set_inside_a_branch_is_not_fixed():
    result = automation(
        {},
        when("{{ is_state('light.b', 'on') }}", [{"variables": {"da": True}}]),
        when("{{ da }}"),
    )
    assert any("Lampe A" in t for t in texts(result))


def test_trigger_that_can_do_nothing_is_left_out():
    config = {
        "variables": {"nutzt": ["knopf"], "lampen": []},
        "triggers": [
            {"trigger": "state", "entity_id": [], "id": "leer"},
            {"trigger": "time", "at": "05:00:00", "id": "zeit"},
            {"trigger": "state", "entity_id": "light.b", "id": "knopf"},
        ],
        "conditions": [
            {
                "condition": "or",
                "conditions": [
                    "{{ 'zeit' in nutzt and trigger.id == 'zeit' }}",
                    {"condition": "trigger", "id": ["knopf", "leer"]},
                ],
            }
        ],
        "actions": [
            {"action": "light.turn_off", "target": {"entity_id": "{{ lampen }}"}},
            {"if": ["{{ trigger.id == 'zeit' }}"], "then": [{"delay": 3}]},
            ON,
        ],
    }
    result = explain("automation", config)
    assert [(s["phase"], s["no"]) for s in result["steps"] if s["no"] != "0"] == [
        ("trigger", "3"),
        ("action", "1"),
    ]


PUMP = {"action": "switch.turn_on", "target": {"entity_id": "switch.p"}}


def shown(result):
    """Welche der beiden Aktionen im Ablauf stehen."""
    joined = " ".join(texts(result))
    return ("Lampe A" in joined, "switch.p" in joined)


def test_hidden_values_are_never_compared():
    variables = {"a": "•••••", "b": "•••••"}
    for test in ("{{ a == b }}", "{{ a == '•••••' }}", "{{ a | length == 5 }}"):
        assert shown(automation(variables, {"if": [test], "then": [ON], "else": [PUMP]})) == (
            True,
            True,
        )


def test_lower_case_false_is_a_text_and_counts_as_true():
    variables = {"m": "x", "flag": "{% if m == 'auto' %}true{% else %}false{% endif %}"}
    step = {"if": ["{{ not flag }}"], "then": [ON], "else": [PUMP]}
    assert shown(automation(variables, step)) == (False, True)
    # Als Bedingung selbst liest HA den Text aber als „nein“.
    assert shown(automation(variables, when("{{ flag }}"), PUMP)) == (False, True)


@pytest.mark.parametrize("switch", ["{{ 1 == 2 }}", "no", False])
def test_switched_off_branch_is_not_treated_as_running(switch):
    result = automation({"an": True}, when("{{ an }}") | {"enabled": switch})
    assert all(s["disabled"] for s in result["steps"] if "Lampe" in s["text"])
    guard = {"condition": "template", "value_template": "{{ not an }}", "enabled": switch}
    assert shown(automation({"an": True}, {"delay": 1}, guard, ON))[0]


def test_condition_inside_a_settled_branch_stays_inside():
    inner = [{"condition": "state", "entity_id": "light.b", "state": "on"}, ON]
    result = automation({"an": True}, when("{{ an }}", inner), PUMP)
    depth = {s["text"].split(" ")[0]: s["depth"] for s in result["steps"]}
    pump = next(s for s in result["steps"] if "switch.p" in s["text"])
    lamp = next(s for s in result["steps"] if "Lampe A" in s["text"])
    assert (lamp["depth"], pump["depth"]) == (1, 0), depth


def test_parallel_branches_do_not_affect_each_other():
    guard = {"condition": "template", "value_template": "{{ an }}"}
    assert shown(automation({"an": False}, {"parallel": [guard, ON, PUMP]})) == (True, True)
    result = automation({}, {"parallel": [[ON, {"delay": 1}], PUMP]})
    assert shown(result) == (True, True) and "sequence" in [s["kind"] for s in result["steps"]]


def test_scripts_run_even_without_an_entity():
    step = {"action": "script.melden", "data": {"entity_id": "{{ lampen }}"}}
    assert any("melden" in t for t in texts(automation({"lampen": []}, step)))


def test_missing_list_entry_is_not_the_first_one():
    step = {"if": ["{{ n.split(',')[1] == 'a' }}"], "then": [ON], "else": [PUMP]}
    assert shown(automation({"n": "a"}, step))[1]


def test_zone_may_contain_persons():
    test = "{{ expand(wer) | selectattr('domain','eq','person') | list | count > 0 }}"
    assert shown(automation({"wer": ["zone.home"]}, when(test)))[0]


def test_steps_after_a_settled_stop_are_gone():
    result = automation({"an": True}, when("{{ an }}", [{"stop": "fertig"}]), ON)
    assert not shown(result)[0]


def test_variables_are_read_in_order():
    step = {"if": ["{{ b }}"], "then": [ON], "else": [PUMP]}
    assert shown(automation({"b": "{{ a | length > 0 }}", "a": [1]}, step)) == (True, True)


def test_device_condition_names_its_duration():
    condition = {
        "condition": "device",
        "domain": "light",
        "device_id": "d",
        "type": "is_on",
        "entity_id": "light.a",
        "for": {"minutes": 3},
    }
    config = {"triggers": [], "conditions": [condition], "actions": [ON]}
    assert "seit mindestens 3 Minuten" in " ".join(texts(explain("automation", config)))


def test_automation_whose_triggers_all_fail_is_still_shown():
    config = {
        "variables": {"an": False},
        "triggers": [{"trigger": "time", "at": "05:00:00"}],
        "conditions": ["{{ an }}"],
        "actions": [ON],
    }
    assert any(s["phase"] == "trigger" for s in explain("automation", config)["steps"])


def test_computed_settings_are_followed():
    variables = {
        "ziel": {"entity_id": ["light.a", "light.b"]},
        "lampen": "{{ expand(ziel.entity_id) | selectattr('domain','eq','light')"
        " | selectattr('state','eq','off') | map(attribute='entity_id') | list }}",
        "dosen": "{{ expand(ziel.entity_id) | selectattr('domain','eq','switch') | list }}",
        "gut": "{% set r = true %}{% if dosen != [] %}{% set r = false %}{% endif %}{{ r }}",
        "dienste": "{{ 'notify.a'.split(',') }}",
    }
    result = automation(
        variables,
        {"action": "light.turn_on", "target": {"entity_id": "{{ lampen }}"}},
        {"action": "switch.turn_on", "target": {"entity_id": "{{ dosen }}"}},
        when("{{ not gut }}", [{"stop": "nie"}]),
    )
    assert texts(result)[-1] == "Schaltet ‚Lampe A‘ und ‚Lampe B‘, soweit gerade ‚aus‘ ein"


def test_old_groups_may_contain_anything():
    template = "{{ expand('group.x') | selectattr('domain','eq','switch') | list }}"
    result = automation(
        {"dosen": template},
        {"action": "switch.turn_on", "target": {"entity_id": "{{ dosen }}"}},
    )
    assert result["steps"][-1]["phase"] == "action"


def test_endless_repeat_is_named():
    step = {"repeat": {"sequence": [ON, {"delay": 5}], "until": ["{{ not weiter }}"]}}
    assert any("immer weiter" in t for t in texts(automation({"weiter": True}, step)))


def test_lookup_table_and_unreadable_part():
    config = {
        "fields": {"taste": {"name": "Taste"}},
        "sequence": [
            {
                "action": "remote.send_command",
                "target": {"entity_id": "remote.x"},
                "data": {"command": "{{ {'a': 'b'}.get(taste, '') }}"},
            },
            when("{{ taste == 'a' and fremd(1) }}"),
        ],
    }
    result = explain("script", config)
    assert "[passend zu Angabe ‚Taste‘ (" in " ".join(texts(result))
    half = next(s for s in result["steps"] if s["kind"] == "if")
    assert "„a“ hat und ein weiterer Teil" in half["text"] and half["code"]


@pytest.mark.parametrize(
    ("template", "german", "english"),
    [
        ("{{ modus == 'x' }}", "die Angabe ‚Modus‘ den Wert „x“ hat", "Modus"),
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
