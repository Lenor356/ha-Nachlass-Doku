"""Verstümmelte Konfigurationen dürfen nie eine Ausnahme auslösen."""

from __future__ import annotations

import copy
import json
import random

import pytest
from test_engine import ACTIONS, CONDITIONS, TEMPLATES, TRIGGERS

from custom_components.hausbuch.explain import engine

JUNK = [
    None, True, False, 0, -1, 3.7, float("inf"), float("nan"), 10**30, "", " ", "{", "{{", "{{ }}", "{% if %}",
    "{{ states( }}", "a.b", "on", "\x00", "🦄", [], {}, [None], {"": None}, {"entity_id": None},
    [[["x"]]], {"value": {"number": "x"}}, "00:99:99", "-1:00", "x" * 5000, {"minutes": "{{ x }}"},
    {"trigger": 5}, {"condition": ["x", 3]}, {"choose": 7}, object(), b"x", (1, 2), {1: 2},
]  # fmt: skip
KEYS = [
    "trigger", "platform", "condition", "conditions", "action", "service", "target", "data", "entity_id", "for",
    "options", "threshold", "choose", "if", "then", "else", "repeat", "sequence", "parallel", "delay", "variables",
    "enabled", "above", "type", "at", "offset", "use_blueprint", "input", "entities", "fields", "alias", "note",
]  # fmt: skip


def _mutate(value, rng, depth=0):
    """Zufällig ersetzen, löschen, umbenennen, verdoppeln."""
    if rng.random() < 0.08:
        return rng.choice(JUNK)
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            roll = rng.random()
            if roll < 0.06:
                continue
            if roll < 0.12:
                key = rng.choice(KEYS)
            out[key] = _mutate(item, rng, depth + 1)
        if rng.random() < 0.1:
            out[rng.choice(KEYS)] = rng.choice(JUNK)
        return out
    if isinstance(value, list):
        out = [_mutate(item, rng, depth + 1) for item in value]
        return out * 2 if rng.random() < 0.05 else out
    if isinstance(value, str) and value and rng.random() < 0.1:
        cut = rng.randrange(len(value))
        return value[:cut] + rng.choice(["", "{", "}", "'", "%", "."]) + value[cut + 1 :]
    return value


def _build(rng):
    actions = [copy.deepcopy(rng.choice(ACTIONS)[0]) for _ in range(rng.randrange(4))]
    conditions = [copy.deepcopy(rng.choice(CONDITIONS)[0]) for _ in range(rng.randrange(3))]
    conditions.append(rng.choice(TEMPLATES)[0])
    actions = [
        *actions,
        {"choose": [{"conditions": conditions, "sequence": actions}], "default": actions},
        {"if": conditions, "then": actions, "else": actions},
        {"repeat": {"until": conditions, "sequence": actions}},
        {"parallel": actions},
    ]
    return {
        "triggers": [copy.deepcopy(rng.choice(TRIGGERS)[0]) for _ in range(rng.randrange(4))],
        "conditions": conditions,
        "actions": actions,
        "mode": "single",
        "entities": {"light.flur": {"state": "on"}},
        "sequence": actions,
    }


def _check(result):
    assert isinstance(result["summary"], str)
    assert result["summary"]
    assert "\n" not in result["summary"]
    for step in result["steps"]:
        assert step["phase"] in ("trigger", "condition", "action")
        assert isinstance(step["text"], str) and step["text"]
        assert isinstance(step["no"], str) and isinstance(step["depth"], int)
        assert isinstance(step["disabled"], bool)
        assert step["code"] is None or isinstance(step["code"], str)
        assert step["note"] is None or isinstance(step["note"], str)
        assert all(isinstance(x, str) for x in step["entities"])
    json.dumps(result)


@pytest.mark.parametrize("seed", range(20))
def test_mutated_configs(seed, names) -> None:
    """2.000 verstümmelte Konfigurationen in beiden Sprachen und allen Arten."""
    rng = random.Random(seed)
    for _ in range(100):
        config = _mutate(_build(rng), rng)
        kind = rng.choice(["automation", "script", "scene", "helper", "device", None, 5])
        obj = {
            "id": rng.choice(["binary_sensor.x", None, 7]),
            "kind": kind,
            "name": rng.choice(JUNK),
            "config": config,
        }
        _check(engine.explain_object(obj, names, rng.choice(["de", "en", None, "fr"])))


@pytest.mark.parametrize("junk", JUNK, ids=range(len(JUNK)))
def test_junk_everywhere(junk, names) -> None:
    """Auch völlig falsche Eingaben ergeben ein Ergebnis."""
    _check(engine.explain_object(junk, names, "de"))
    _check(engine.explain_object({"kind": "automation", "config": junk}, junk, "de"))
    _check(
        engine.explain_object(
            {
                "kind": "automation",
                "config": {"actions": junk, "triggers": junk, "conditions": junk},
            },
            names,
            "de",
        )
    )
    assert engine.explain_chapter(junk, junk, junk, "de")["summary"]["text"]
    assert engine.explain_chapter(
        {"title": junk, "objects": junk, "areas": junk, "operation": junk}, {"a": junk}, names, "de"
    )["summary"]["text"]
    assert engine.explain_house(junk, "en")["text"]
    assert engine.explain_house(
        {"meta": junk, "chapters": junk, "findings": junk, "objects": junk}, "de"
    )["text"]


def test_deep_nesting(names) -> None:
    """Tiefe Verschachtelung endet ohne Absturz."""
    action: dict = {"delay": 1}
    condition: dict = {"condition": "state", "entity_id": "light.flur", "state": "on"}
    for _ in range(300):
        action = {"sequence": [action]}
        condition = {"or": [condition, condition["or"][1] if "or" in condition else condition]}
    _check(engine.explain_object({"kind": "script", "config": {"sequence": [action]}}, names, "de"))
    _check(
        engine.explain_object(
            {"kind": "automation", "config": {"conditions": [condition]}}, names, "de"
        )
    )
