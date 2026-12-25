"""In YAML angelegte Entitäten und genaue Helfertexte."""

import pytest

from custom_components.hausbuch.explain.engine import explain_object

NAMES = {"sensor.a": "A", "sensor.b": "B", "sensor.c": "C"}


def summary(section, config, kind="entity", language="de"):
    obj = {"id": "sensor.x", "kind": kind, "section": section, "config": config, "source": {}}
    return explain_object(obj, NAMES, language)["summary"]


@pytest.mark.parametrize(
    ("section", "config", "expected"),
    [
        (
            "template",
            {"state": "{{ states('sensor.a')|float + states('sensor.b')|float + 1 }}"},
            "(Wert von ‚A‘ plus Wert von ‚B‘ plus 1)",
        ),
        ("modbus", {"address": 4866, "scale": 0.1, "hub": "wp"}, "das Register 4866: Verbindung"),
        ("modbus", {"address": 1, "command_on": 170, "command_off": 85}, "an schreibt 170"),
        ("knx", {"address": "1/2/3", "state_address": "1/2/4"}, "Schalten 1/2/3; Rückmeldung"),
        ("mqtt", {"state_topic": "a/b"}, "state „a/b“"),
        ("ganz_neu", {"foo": 1}, "unter „ganz_neu“ angelegt."),
        ("sensor", {"platform": "integration", "source": "sensor.a"}, "Rechnet ‚A‘ über die Zeit"),
    ],
)
def test_yaml_entities_say_what_they_do(section, config, expected):
    assert expected in summary(section, config)
    assert summary(section, config, language="en")


def test_integral_is_not_called_a_rate_of_change():
    config = {"source": "sensor.a", "unit_time": "h", "method": "left"}
    assert summary("integration", config, "helper").startswith("Rechnet ‚A‘ über die Zeit zusammen")
    assert "wie schnell" in summary("derivative", config, "helper")


def test_helpers_name_period_and_method():
    meter = {"source": "sensor.a", "cycle": "monthly"}
    assert "beginnt jeden Monat" in summary("utility_meter", meter, "helper")
    both = {"entity_ids": ["sensor.a", "sensor.b"], "type": "mean"}
    assert "den Mittelwert aus: ‚A‘ und ‚B‘" in summary("min_max", both, "helper")
    count = {"entity_id": "sensor.a", "type": "count", "state": ["an"]}
    assert summary("history_stats", count, "helper").startswith("Zählt, wie oft ‚A‘")


def test_addresses_and_commands_show_only_their_core():
    address = "http://192.0.2.1:80/api/abcdef1234567890abcdef1234567890/lights?sid=9"
    assert "abcdef" not in summary("rest", {"resource": address})
    assert "„http://192.0.2.1:80“" in summary("rest", {"resource": address})
    command = "/usr/bin/redis-cli -a geheim get x"
    assert summary("command_line", {"command": command}).endswith("„redis-cli“.")


def test_tariffs_buttons_and_shares():
    meter = {"source": "sensor.a", "cycle": "daily", "tariffs": ["ht", "nt"]}
    obj = {"id": "select.x", "kind": "helper", "section": "utility_meter", "config": meter}
    assert "welcher Tarif" in explain_object(obj, NAMES, "de")["summary"]
    press = {"press": [{"action": "light.turn_on", "target": {"entity_id": "sensor.a"}}]}
    assert summary("template", press).startswith("Beim Drücken: schaltet ‚A‘ ein")
    ratio = {"entity_id": "sensor.a", "type": "ratio", "state": ["on"]}
    assert "Anteil der Zeit" in summary("history_stats", ratio, "helper")
