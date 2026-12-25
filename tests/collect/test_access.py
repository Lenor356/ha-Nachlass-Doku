"""Zugänge: Fundorte ja, Werte niemals."""

import json
from pathlib import Path
from types import SimpleNamespace

from custom_components.hausbuch.collect.access import read_entries, scan_files
from custom_components.hausbuch.collect.redact import RedactionContext

VALUES = ("geheim77", "hunter2x", "abcTOKEN99", "8642", "wlan-geheim", "imText55", "kommentar66")


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_scan_names_places_but_never_values(tmp_path: Path) -> None:
    _write(tmp_path, "secrets.yaml", "# Notiz\nmqtt_pw: geheim77\nungenutzt: hunter2x\n")
    _write(
        tmp_path,
        "configuration.yaml",
        "mqtt:\n  password: !secret mqtt_pw\nsensor:\n  - platform: rest\n"
        "    api_key: abcTOKEN99\n    resource: http://nutzer:imText55@192.0.2.1/x\n"
        "# Passwort: kommentar66\n",
    )
    _write(
        tmp_path,
        "packages/tor.yaml",
        'alarm:\n  pin: 8642\n  pin_entity: input_text.pin\n  password: "{{ x }}"\n  token: null\n',
    )
    _write(tmp_path, "esphome/bad.yaml", "wifi:\n  password: wlan-geheim\n")
    _write(tmp_path, "custom_components/x/services.yaml", "password: geheim77\n")
    _write(tmp_path, ".storage/x.yaml", "password: geheim77\n")
    result = scan_files(str(tmp_path))
    assert [(s["name"], s["line"]) for s in result["secrets"]] == [("mqtt_pw", 2), ("ungenutzt", 3)]
    assert result["secrets"][0]["used"] == [{"file": "configuration.yaml", "line": 2}]
    assert result["secrets"][1]["used"] == []
    found = {(p["file"], p["line"], p["name"]) for p in result["plain"]}
    assert found == {
        ("configuration.yaml", 5, "api_key"),
        ("configuration.yaml", 6, ""),
        ("configuration.yaml", 7, ""),
        ("esphome/bad.yaml", 2, "password"),
        ("packages/tor.yaml", 2, "pin"),
    }
    raw = json.dumps(result)
    assert not [v for v in VALUES if v in raw]


def test_entries_show_account_but_not_the_login() -> None:
    entries = [
        SimpleNamespace(
            entry_id="E1",
            domain="mqtt",
            title="Broker",
            data={"host": "192.0.2.1", "username": "haus", "password": "geheim77"},
        ),
        SimpleNamespace(
            entry_id="E1",
            domain="cloudy",
            title="Konto",
            data={"url": "https://a:hunter2x@example.org/x", "auth": {"token": "abcTOKEN99"}},
        ),
        SimpleNamespace(entry_id="E1", domain="sun", title="Sonne", data={"latitude": 1.0}),
    ]
    result = read_entries(entries, {"mqtt": "MQTT"}, RedactionContext())
    assert [e["domain"] for e in result] == ["cloudy", "mqtt"]
    assert result[1]["account"] == "haus" and result[0]["host"] == "example.org"
    raw = json.dumps(result)
    assert not [v for v in VALUES if v in raw]


def test_pins_amounts_and_themes_are_no_passwords(tmp_path: Path) -> None:
    _write(tmp_path, "esphome/a.yaml", "sensor:\n  pin: GPIO4\nota:\n  password: wlan-geheim\n")
    _write(tmp_path, "automations.yaml", "- x:\n    tokens: 800\n    tokens2: 1200\n")
    _write(tmp_path, "themes/a/a.yaml", "a:\n  paper-slider-pin-color: red\n")
    found = {(p["file"], p["name"]) for p in scan_files(str(tmp_path))["plain"]}
    assert found == {("esphome/a.yaml", "password")}
