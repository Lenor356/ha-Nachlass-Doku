"""Schwärzung."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.hausbuch.collect.ha_internals import load_yaml_tree, read_storage
from custom_components.hausbuch.collect.logic import comments_for
from custom_components.hausbuch.collect.redact import (
    REDACTED,
    Pseudonymizer,
    RedactionContext,
    SecretIndex,
    SecretMarker,
    apply_markers,
    marked_values,
    redact,
    scrub_text,
)


@pytest.mark.parametrize(
    "field",
    ["password", "api_key", "webhook_id", "latitude", "code", "mqtt_password", "Access-Token"],
)
def test_sensitive_fields(field: str) -> None:
    assert redact({field: "abcdef"}) == {field: REDACTED}
    assert redact({field: 123456}) == {field: REDACTED}


def test_harmless_values_stay() -> None:
    config = {
        "address": 1,
        "slave": 1,
        "code_arm_required": True,
        "country_code": "DE",
        "pin": 4,
        "token": None,
        "device_id": "0123456789abcdef0123456789abcdef",
    }
    assert redact(config) == config


def test_template_in_sensitive_field_keeps_structure() -> None:
    value = redact({"code": "{{ states('input_text.pin') if x == '9876' else '4321' }}"})["code"]
    assert "input_text.pin" in value
    assert "9876" not in value
    assert "4321" not in value


@pytest.mark.parametrize(
    ("text", "gone"),
    [
        ("rtsp://user:hunter2@192.0.2.1/live", "hunter2"),
        ("http://192.0.2.1/x?a=1&token=abc123&b=2", "abc123"),
        ("https://ha.example/api/webhook/abc-def_123", "abc-def_123"),
        ("Authorization: Bearer abcdefgh12345678", "abcdefgh12345678"),
        ("Der Türcode ist 4711.", "4711"),
        ("password: sehrgeheim", "sehrgeheim"),
        ("Haus bei 50.12345, 10.54321", "50.12345"),
        ("{{ states('input_text.tuer_pin') == '4711' }}", "4711"),
        ("{{ is_state('input_text.pin', '4711') }}", "4711"),
        ("{{ trigger.event.data.code in ['1111', '2222'] }}", "2222"),
        ("{{ '4711' == trigger.event.data.code }}", "4711"),
    ],
)
def test_text_patterns(text: str, gone: str) -> None:
    assert gone not in scrub_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "Licht aus um 22:30, Temperatur 21.5 Grad",
        "{{ states('sensor.temp') | float > 21 }}",
        "{{ state_attr('climate.bad', 'temperature') == 4711 }}",
        "http://192.0.2.1:8123/lovelace/0",
        "Im Jahr 2024 eingebaut",
    ],
)
def test_harmless_text_stays(text: str) -> None:
    assert scrub_text(text) == text


def test_secret_entity_values() -> None:
    config = {"trigger": "state", "entity_id": "input_text.haustuer_pin", "to": "1234"}
    assert redact(config)["to"] == REDACTED
    target = {"entity_id": "input_text.alarm_code"}
    step = {"action": "input_text.set_value", "target": target, "data": {"value": "1234"}}
    assert redact(step)["data"]["value"] == REDACTED
    normal = {"trigger": "state", "entity_id": "light.flur", "to": "on"}
    assert redact(normal) == normal


def test_known_secret_values() -> None:
    context = RedactionContext(SecretIndex(["langesgeheimnis", 47110815, 1, "an", "light.flur"]))
    assert redact("x langesgeheimnis y", context=context) == f"x {REDACTED} y"
    assert redact(47110815, context=context) == REDACTED
    assert redact({"address": 1, "state": "an"}, context=context) == {"address": 1, "state": "an"}
    assert redact("light.flur", context=context) == "light.flur"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """Konfiguration mit Text- und Zahlengeheimnissen."""
    (tmp_path / "packages").mkdir()
    (tmp_path / "secrets.yaml").write_text("stufe: 1\npin: 4711\nwort: abc\n")
    (tmp_path / "configuration.yaml").write_text(
        "homeassistant:\n  packages: !include_dir_named packages\n"
    )
    (tmp_path / "packages" / "a.yaml").write_text(
        "automation:\n  - alias: A\n    trigger: []\n    action:\n      - event: x\n"
        "        event_data:\n          stufe: !secret stufe\n          andere: 1\n"
        "          pin: !secret pin\n          wort: !secret wort\n"
    )
    return tmp_path


def test_number_secrets_by_origin(folder: Path) -> None:
    tree = load_yaml_tree(str(folder))
    assert not tree.errors
    marked = tree.parts[1][1]["automation"][0]
    data = {"stufe": 1, "andere": 1, "pin": 4711, "wort": "abc"}
    # So lädt HA: neue Schlüsselnamen, echte Werte
    raw = {"alias": "A", "triggers": [], "actions": [{"event": "x", "event_data": data}]}
    context = RedactionContext(SecretIndex(tree.secret_values))
    result = redact(apply_markers(raw, marked), context=context)
    expected = {"stufe": REDACTED, "andere": 1, "pin": REDACTED, "wort": REDACTED}
    assert result["actions"][0]["event_data"] == expected
    assert sorted(map(str, marked_values(raw, marked))) == ["1", "4711", "abc"]


def test_local_values_match_type() -> None:
    context = RedactionContext().with_local([1])
    result = redact({"a": 1, "b": True, "c": "1"}, context=context)
    assert result == {"a": REDACTED, "b": True, "c": "1"}


def test_marker_as_key() -> None:
    assert redact({SecretMarker(): 1, "x": 2}) == {REDACTED: 1, "x": 2}


def test_broken_yaml_is_reported(tmp_path: Path) -> None:
    assert load_yaml_tree(str(tmp_path)).errors == [("configuration.yaml", "missing")]
    (tmp_path / "configuration.yaml").write_text("a: [")
    assert load_yaml_tree(str(tmp_path)).errors


def test_storage_allowlist(tmp_path: Path) -> None:
    storage = tmp_path / ".storage"
    storage.mkdir()
    for name in ("auth", "core.config_entries", "input_boolean"):
        (storage / name).write_text('{"data": {"items": []}}')
    assert list(read_storage(str(tmp_path))) == ["input_boolean"]


def test_pseudonymizer_round_trip() -> None:
    names = Pseudonymizer(["Eva Muster", "Max"], ["Musterstadt", "Zuhause"])
    text = (
        "Eva kommt, input_boolean.eva_da, Max: max: 10, 192.0.2.7, 02:00:00:aa:bb:cc, "
        "eva@example.org, Musterstadt, Zuhause"
    )
    public = names.to_public(text)
    for value in ("Eva", "eva_da", "192.0.2.7", "aa:bb", "example.org", "Musterstadt"):
        assert value not in public
    assert "max: 10" in public
    assert "Zuhause" in public
    assert names.from_public(public) == text
    assert names.to_public("192.0.2.7") == names.to_public("192.0.2.7")


def test_public_level() -> None:
    context = RedactionContext(pseudonymizer=Pseudonymizer(["Eva"]))
    result = redact({"person.eva": "Eva", "host": "192.0.2.1"}, level="public", context=context)
    assert "eva" not in str(result).lower()
    assert "192.0.2.1" not in str(redact("192.0.2.1", level="public"))


def test_comments() -> None:
    lines = [
        "automation:",
        "  ########",
        "  # Weil der Hund bellt",
        "  # und das nachts stört.",
        "  - alias: A",
        "    # Nur im Winter nötig",
        "    trigger: []  # Der pin: 998877 ist alt",
        "    # - service: light.turn_on",
        "    action: []",
        "  # Gehört zum nächsten Eintrag",
        "  - alias: B",
    ]
    assert comments_for(lines, 5, RedactionContext()) == [
        "Weil der Hund bellt und das nachts stört.",
        "Nur im Winter nötig",
        f"Der pin: {REDACTED} ist alt",
    ]
    assert comments_for(lines, 11, RedactionContext()) == ["Gehört zum nächsten Eintrag"]
    assert comments_for(lines, 99, RedactionContext()) == []
