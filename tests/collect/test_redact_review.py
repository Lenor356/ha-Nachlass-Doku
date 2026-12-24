"""Fälle aus der ersten Prüfung: Geheimnisse, die durchrutschten, und harmlose Werte."""

from __future__ import annotations

from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from custom_components.hausbuch.analyse import chapters
from custom_components.hausbuch.collect import ha_internals, logic
from custom_components.hausbuch.collect.redact import (
    REDACTED,
    Pseudonymizer,
    RedactionContext,
    SecretIndex,
    redact,
    scrub_text,
)
from custom_components.hausbuch.collect.refs import config_refs
from custom_components.hausbuch.export import md_escape
from custom_components.hausbuch.jinja import outcome
from custom_components.hausbuch.models import Known, LogicItem, YamlTree


@pytest.mark.parametrize(
    "text",
    [
        '{"password":"GEHEIM1x","v":"{{ v }}"}',
        "{% set password = 'GEHEIM1x' %}{{ password }}",
        "{{ {'token':'GEHEIM1x'} }}",
        "WLAN Passwort: GEHEIM1x {{ states('sensor.x') }}",
        "{% set pw %}GEHEIM1x{% endset %}",
        "{% set codes = ['GEHEIM1x', 'b'] %}",
        "{{ pin | default('GEHEIM1x') }}",
        "https://api.telegram.org/bot123456789:GEHEIM1xAAAAAAAAAAAAAAAAAAAAAAAAAAAA/send",
        "https://hooks.slack.com/services/T0/B0/GEHEIM1x",
        "https://discord.com/api/webhooks/123/GEHEIM1x",
        "curl -u admin:GEHEIM1x http://192.0.2.1/x",
        "sshpass -p GEHEIM1x ssh root@host",
        "mosquitto_pub -h x -u me -P GEHEIM1x -t a",
        "rtsp://admin:GEHEIM1x@y@192.0.2.1/live",
        "rtsp://admin:a/GEHEIM1x@192.0.2.1/live",
        "http://192.0.2.1/cgi?usr=admin&loginpas=GEHEIM1x",
        "Das WLAN-Passwort lautet GEHEIM1x",
        "Zugang mit Kennwort GEHEIM1x am Tor",
        "curl -H 'X-Auth: GEHEIM1x' http://192.0.2.1",
        "Authorization: Basic GEHEIM1x",
    ],
)
def test_no_secret_survives(text: str) -> None:
    assert "GEHEIM1x" not in scrub_text(text)


@pytest.mark.parametrize(
    "text", ["Pin von Oma ist die 1234", "Der Code fürs Tor heißt 1234", "1234 ist der Türcode"]
)
def test_spoken_numbers(text: str) -> None:
    assert "1234" not in scrub_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "Das Passwort ist im Safe",
        "Fehlercode 404 tritt auf",
        "{{ states('sensor.washer_spin_speed') == '1200' }}",
        "http://host:8123/a/@b/c",
        "Der Schlüssel liegt unter der Matte",
        "{{ is_state('input_text.pin', 'on') }}",
    ],
)
def test_harmless_text_is_kept(text: str) -> None:
    assert scrub_text(text) == text


@pytest.mark.parametrize(
    "config",
    [
        {"passwords": ["GEHEIM"]},
        {"codes": ["GEHEIM"]},
        {"accessKey": "GEHEIM"},
        {"mqtt_pass": "GEHEIM"},
        {"pin_tor": "GEHEIM"},
        {"X-Auth": "GEHEIM"},
        {"token": {"wert": "GEHEIM"}},
        {"trigger": "tag", "tag_id": "GEHEIM"},
        {"event_type": "tag", "event_data": {"uid": "GEHEIM"}},
    ],
)
def test_sensitive_fields_and_containers(config: dict) -> None:
    assert "GEHEIM" not in str(redact(config))


def test_harmless_fields_stay() -> None:
    config = {
        "code": "KEY_POWER",
        "max_tokens": 800,
        "code_format": "number",
        "pin": 4,
        "fields": {"pin": {"name": "PIN", "selector": {"text": {}}}},
    }
    assert redact(config) == config


def test_everyday_secret_values_do_not_destroy_the_config() -> None:
    values = ["homeassistant", "automation", "Wohnzimmer", 5000, "Europe/Berlin"]
    context = RedactionContext(SecretIndex(values, ["Wohnzimmer"]))
    config = {
        "alias": "Licht im Wohnzimmer",
        "triggers": [{"trigger": "homeassistant", "event": "start"}],
        "above": 5000,
        "action": "homeassistant.turn_off",
        "address": 5000,
    }
    assert redact(config, context=context) == config


def test_distinct_secret_values_are_found_anywhere() -> None:
    from custom_components.hausbuch.collect.redact import Secret

    values = [Secret("pin", 4711), Secret("wlan_password", "sonnenblume"), Secret("x", 48151623)]
    context = RedactionContext(SecretIndex(values, ["Wohnzimmer"]))
    config = {"a": "x sonnenblume y", "b": 48151623, "c": 4711, "above": 4711}
    result = redact(config, context=context)
    assert result == {"a": f"x {REDACTED} y", "b": REDACTED, "c": REDACTED, "above": 4711}
    strict = RedactionContext(SecretIndex([733], strict=True))
    assert redact({"x": 733}, context=strict) == {"x": REDACTED}


def test_blueprint_input_is_hidden_where_it_is_used() -> None:
    item = LogicItem(
        "automation.a",
        "automation",
        "A",
        "1",
        {"actions": [{"event": "x", "event_data": {"wert": "GEHEIM"}}]},
        inputs={"use_blueprint": {"path": "x", "input": {"pin": "GEHEIM"}}},
        blueprint="x",
    )
    definitions = SimpleNamespace(written=lambda _item: None)
    config, inputs = logic.redacted_config(item, definitions, RedactionContext())
    assert "GEHEIM" not in str((config, inputs))


ANCHOR = """
automation:
  - &basis
    id: eins
    alias: Eins
    mode: single
    variables: {zahl: !secret zahl}
  - <<: *basis
    id: zwei
    alias: Zwei
    trigger: []
"""


def test_yaml_anchor_keeps_line_and_hides_numbers(tmp_path: Path) -> None:
    (tmp_path / "secrets.yaml").write_text("zahl: 73\n")
    (tmp_path / "configuration.yaml").write_text(ANCHOR)
    tree = ha_internals.load_yaml_tree(str(tmp_path))
    second = tree.parts[0][1]["automation"][1]
    assert ha_internals.node_position(str(tmp_path), second) == ("configuration.yaml", 9)
    snap = SimpleNamespace(yaml=tree, config_dir=str(tmp_path))
    index = SimpleNamespace(known=SimpleNamespace(domains=set(), entities=set()))
    definitions = logic.DefinitionIndex(snap, index)
    raw = {"id": "zwei", "alias": "Zwei", "mode": "single", "variables": {"zahl": 73}}
    for line in (3, 9):  # auch wenn nur die Zeile des Ankers bekannt ist
        item = LogicItem(
            "automation.zwei", "automation", "Zwei", "zwei", raw, None, None,
            "configuration.yaml", line,
        )  # fmt: skip
        config, _ = logic.redacted_config(item, definitions, RedactionContext())
        assert config["variables"]["zahl"] == REDACTED
    assert isinstance(tree, YamlTree)


def test_public_phone_numbers_and_lower_case_names() -> None:
    names = Pseudonymizer(["Leonie Muster", "Max"], [], {"Raum": ["Küche", "EG"]})
    text = names.to_public("leonies Handy 0171 1234567, max: 10, light.lampe_kuche, im EG")
    for gone in ("leonie", "1234567", "kuche", "EG"):
        assert gone not in text
    assert "max: 10" in text
    assert names.to_public("packages/kueche.yaml") == "packages/raum_1.yaml"
    assert names.to_public("Küche 00:30:00 0/1/23") == "Raum-1 00:30:00 0/1/23"


@pytest.mark.parametrize(
    "text",
    [
        "**Passwort:** GEHEIM1x",
        "**Passwort**: GEHEIM1x",
        "*Passwort:* *GEHEIM1x*",
        "__WLAN-Passwort:__ GEHEIM1x",
        "Passwort: `GEHEIM1x`",
        "`Passwort` = `GEHEIM1x`",
        "<b>WLAN-Passwort:</b> GEHEIM1x",
        "<b>Passwort</b> GEHEIM1x",
        "<td>Passwort</td><td>GEHEIM1x</td>",
        "| Passwort | GEHEIM1x |",
        "| **WLAN Passwort** | `GEHEIM1x` |",
        "| Gerät | Passwort | Ort |\n|---|:--|---|\n| NAS | GEHEIM1x | Keller |\n| TV | GEHEIM1xy | Bad |",
        "Passwort:\n  GEHEIM1x",
        "Passwort:\n- GEHEIM1x",
        "## Passwort\n\nGEHEIM1x",
        "Das Passwort lautet **GEHEIM1x**",
        "Passwort (neu): GEHEIM1x",
        "Login admin:GEHEIM1x",
        "https://hooks.zapier.com/hooks/catch/1/GEHEIM1x/",
        "{% set gueltig = ['GEHEIM1x'] %}{{ trigger.event.data.code in gueltig }}",
        "env=MYSQL_PWD=GEHEIM1x",
    ],
)
def test_markup_does_not_protect_a_password(text: str) -> None:
    for level in ("owner", "public"):
        assert "GEHEIM1x" not in redact(text, level=level)


def test_named_value_is_a_secret() -> None:
    assert redact({"name": "password", "value": "GEHEIM"})["value"] == REDACTED
    assert redact({"name": "Licht", "value": "an"})["value"] == "an"


@pytest.mark.parametrize(
    "text",
    [
        "| Passwort | Ort |\n|---|---|\n",
        "| Licht | Flur |",
        "**Hinweis:** nur nachts",
        "Token abgelaufen",
        "Login um 12:30 Uhr",
        "Passwort:\nsiehe Safe",
    ],
)
def test_harmless_markup_is_kept(text: str) -> None:
    assert scrub_text(text) == text


def test_embedded_files_are_replaced() -> None:
    image = "iVBORw0KGgo" * 1000
    result = scrub_text(f"![Bild](data:image/png;base64,{image}) Text")
    assert result == f"![Bild](data:image/png;base64,[… {len(image)} …]) Text"
    assert scrub_text("a" * 300 + " Ende") == "[… 300 …] Ende"
    assert len(scrub_text("Wort und noch eins " * 50_000)) < 51_000


HOSTILE = (
    "Passwort ", "pin 12 ", "code ", "key=", "token-", "token_", "a.", "a-", "a@", "password", "x:",
    "{{ pin ", "{% ", "{{", "{#", "[[[", "code == [", "code in (", "pin | a", "{% set password %}",
    "secret:\n", "code 0171 ", " ", "\n", "\n ", "eyJ-", "| Passwort ", "**", "<b", "<td>", "'", '"',
    "mysql ", "sshpass -a ", "curl -u ", "http://a:", "Passwort (", "Passwort a a a ", "1 ", "states.a.",
    "states('a.b') ", "'a.b', ", "50.1234 ", "a|", "\\", "login a", "ist ", "F1, ", "password: {{ a }}",
)  # fmt: skip


def test_hostile_input_never_blocks() -> None:
    """Je Muster 1 MB, dazu alles gemischt. Quadratisches Verhalten dauerte Minuten."""
    known = Known(entities={"a.b"}, domains={"a"})
    # Langsame Rechner bekommen mehr Zeit; quadratisches Verhalten läge weit darüber.
    started = time.perf_counter()
    sum(i * i for i in range(3_000_000))
    limit = max(2.0, 25 * (time.perf_counter() - started))
    names = RedactionContext(
        SecretIndex(["abc12345"]), Pseudonymizer(["Leonie M"], ["Haus"], {"Raum": ["Bad"]})
    )
    mixed = "".join(p * 40 for p in HOSTILE)
    for pattern in (*HOSTILE, mixed, *(f"password{p}" for p in HOSTILE)):
        text = pattern * (1_000_000 // len(pattern))
        steps = {
            "redact": lambda text=text: redact(text, level="public", context=names),
            "field": lambda text=text: redact({"password": text, "x": [text]}, context=names),
            "refs": lambda text=text: config_refs({"x": text, "y": f"{{{{ {text} }}}}"}, known),
            "outcome": lambda text=text: outcome(text[:8000]),
            "markdown": lambda text=text: md_escape(text),
            "comment": lambda text=text: logic.comments_for([f"# {text}", "- a: 1"], 2, names),
            "title": lambda text=text: chapters._plain_title(text[:200]),
        }
        for name, step in steps.items():
            started = time.perf_counter()
            step()
            used = time.perf_counter() - started
            assert used < limit, (name, pattern[:20], round(used, 1))
