"""Integrationen und Apps: auch eine erfundene muss ohne Sonderbehandlung richtig erscheinen."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from helpers import obj, objects

from custom_components.hausbuch.analyse.parts import PartBuilder
from custom_components.hausbuch.collect.redact import RedactionContext
from custom_components.hausbuch.models import Snapshot

SECRET = "Zx9-ganz-geheim-77"


def entity(entity_id: str, platform: str, **extra: Any) -> Any:
    values = {"disabled_by": None, "entity_category": None, "device_id": None, **extra}
    return SimpleNamespace(entity_id=entity_id, platform=platform, **values)


def entry(domain: str, title: str, **extra: Any) -> Any:
    values = {
        "data": {},
        "options": {},
        "state": "loaded",
        "disabled_by": None,
        "subentries": {},
        "entry_id": "E1",
    }
    return SimpleNamespace(domain=domain, title=title, **{**values, **extra})


def snapshot(**extra: Any) -> Snapshot:
    snap = Snapshot(language="de")
    snap.integrations = {
        "zukunft_xy": {
            "name": "Zukunft XY",
            "type": "hub",
            "iot_class": "cloud_polling",
            "docs": "https://example.com/xy",
            "builtin": False,
            "version": "9.1",
            "description": "Steuert Wolken",
        }
    }
    prefix = "component.zukunft_xy"
    snap.translations = {
        "component.light.title": "Licht",
        "component.sensor.title": "Sensor",
        f"{prefix}.config.step.user.data.host": "Adresse",
        f"{prefix}.config.step.user.data.passphrase": "Kennwort",
        f"{prefix}.config.step.user.data.losung": "Euer Satz",
        f"{prefix}.config.step.user.data.code": "PIN-Code",
        f"{prefix}.options.step.init.sections.mehr.data.takt": "Abfrage alle",
        f"{prefix}.services.regnen.name": "Regnen lassen",
        f"{prefix}.services.regnen.description": "Lässt es regnen.",
    }
    snap.services = {"zukunft_xy.regnen", "light.turn_on"}
    snap.entries = [
        entry(
            "zukunft_xy",
            "Mein Haus",
            data={
                "host": "wolke.local",
                "passphrase": SECRET,
                "code": SECRET,
                "losung": SECRET,
                "interner_kram": SECRET,
            },
            options={"takt": 30, "aktiv": True, "api_key": SECRET},
        ),
        entry("zukunft_xy", "Garten", state="setup_retry"),
    ]
    snap.entities = [
        entity("light.wolke", "zukunft_xy"),
        entity("sensor.regen", "zukunft_xy"),
        entity("sensor.alt", "zukunft_xy", disabled_by="user"),
    ]
    for key, value in extra.items():
        setattr(snap, key, value)
    return snap


def builder(snap: Snapshot, full: Any = None, users: Any = None) -> PartBuilder:
    users = users or {}
    return PartBuilder(
        snap,
        RedactionContext(),
        full or {},
        lambda object_id: users.get(object_id, ()),
        {},
        lambda _node: ("configuration.yaml", 7),
    )


def test_unknown_integration_is_described() -> None:
    full = objects(
        obj("automation.a", config={"actions": [{"action": "zukunft_xy.regnen"}]}),
        obj("script.b"),
        obj("automation.fremd", config={"actions": [{"action": "zukunft.regnen"}]}),
    )
    build = builder(snapshot(), full, {"light.wolke": ["script.b"]})
    assert build.domains() == ["zukunft_xy"]
    part = build.integration("zukunft_xy")
    about = part["about"]
    assert "Laut Anbieter: Steuert Wolken." in part["summary"]
    assert "Braucht einen Dienst im Internet." in part["summary"]
    assert "1 von 2 Einrichtungen" in part["summary"]
    assert about["custom"] and about["version"] == "9.1"
    assert about["controls"] == ["light.wolke"]
    assert about["switched_off"] == 1
    assert {p["domain"]: p["count"] for p in about["provides"]} == {"light": 1, "sensor": 1}
    assert about["used_by"] == ["automation.a", "script.b"]
    assert about["actions"] == [
        {"id": "zukunft_xy.regnen", "name": "Regnen lassen", "text": "Lässt es regnen."}
    ]
    settings = {s["name"]: (s["label"], s["value"]) for s in about["setups"][0]["settings"]}
    assert settings["host"] == ("Adresse", "wolke.local")
    assert settings["takt"] == ("Abfrage alle", "30")
    assert settings["aktiv"] == ("aktiv", "ja")
    # Heikles behält den Namen, der Wert fehlt; Ungefragtes erscheint gar nicht.
    assert settings["passphrase"] == ("Kennwort", None)
    assert settings["code"][1] is None and settings["api_key"][1] is None
    assert settings["losung"] == ("Euer Satz", None)
    assert "interner_kram" not in settings
    assert SECRET not in json.dumps(part, ensure_ascii=False)


def test_integration_without_any_details_does_not_fail() -> None:
    snap = Snapshot(language="de")
    snap.entries = [entry("nie_gesehen", "", state="etwas_neues")]
    part = builder(snap).integration("nie_gesehen")
    assert part["name"] == "nie gesehen"
    assert part["about"]["setups"][0]["state_text"] == "etwas_neues"


def test_uses_by_notify_event_and_device_trigger() -> None:
    snap = snapshot(
        entries=[entry("funk", "F"), entry("funk_plus", "P")], entities=[], integrations={}
    )
    full = objects(
        obj("automation.push", config={"actions": [{"action": "notify.funk_plus_handy"}]}),
        obj("automation.event", config={"triggers": [{"event_type": "funk_event"}]}),
        obj("automation.device", config={"triggers": [{"device_id": "1", "domain": "funk"}]}),
    )
    build = builder(snap, full)
    assert build.integration("funk")["about"]["used_by"] == [
        "automation.device",
        "automation.event",
    ]
    assert build.integration("funk_plus")["about"]["used_by"] == ["automation.push"]


APP = {
    "slug": "a0b1_neuheit",
    "name": "Neuheit",
    "description": "Macht etwas Neues.",
    "version": "3.2",
    "state": "started",
    "boot": "auto",
    "hostname": "a0b1-neuheit",
    "url": "https://example.com/n",
    "ingress": True,
    "options": {
        "stufe": "hoch",
        "db": {"user": "x", "password": SECRET},
        "wort": SECRET,
        "liste": [{"token": SECRET}],
        "tief": [{"losung": SECRET, "ort": "Keller"}],
    },
    "schema": [
        {"name": "tief", "type": "schema", "schema": [{"name": "losung", "type": "password"}]},
        {"name": "wort", "type": "password"},
        {"name": "stufe", "type": "string"},
    ],
    "translations": {"en": {"configuration": {"stufe": {"name": "Level"}}}},
    "network": {"80/tcp": 8080, "81/tcp": None},
    "network_description": {"80/tcp": "Webseite"},
    "host_network": True,
}


def test_unknown_app_is_described() -> None:
    build = builder(
        snapshot(entries=[entry("zukunft_xy", "x", data={"url": "http://a0b1-neuheit:80"})])
    )
    part = build.app(APP)
    about = part["about"]
    assert part["link"] == "/config/app/a0b1_neuheit/info"
    assert "Macht etwas Neues." in part["summary"] and "Läuft zurzeit." in part["summary"]
    assert "Zukunft XY" in part["summary"]
    values = {s["name"]: (s["label"], s["value"]) for s in about["settings"]}
    assert values["stufe"] == ("Level", "hoch")
    assert values["wort"][1] is None and values["db"][1] is None
    assert about["ports"] == [{"port": "80/tcp", "host": 8080, "text": "Webseite"}]
    assert about["rights"] == ["direkt im Heimnetz"]
    assert SECRET not in json.dumps(part, ensure_ascii=False)


def test_app_with_almost_nothing() -> None:
    part = builder(snapshot()).app({"slug": "leer"})
    assert part["name"] == "leer" and part["about"]["settings"] == []


def test_yaml_section_counts() -> None:
    snap = snapshot(entries=[], entities=[])
    snap.integrations["zukunft_xy"]["type"] = None  # nicht angegeben, also kein Satz dazu
    snap.yaml.parts = [("", {"zukunft_xy": {"light": [{"a": 1}, {"a": 2}], "sensor": [{"b": 1}]}})]
    build = builder(snap)
    assert build.domains() == ["zukunft_xy"]
    assert "Bindet" not in build.integration("zukunft_xy")["summary"]
    assert build.integration("zukunft_xy")["about"]["yaml"] == [
        {"file": "configuration.yaml", "line": 7, "items": {"light": 2, "sensor": 1}}
    ]


def test_sensors_are_never_operable_and_plain_addresses_are_shown() -> None:
    snap = snapshot()
    snap.services |= {"sensor.kalibrieren", "sensor.reset"}
    prefix = "component.zukunft_xy.config.step.user.data"
    snap.translations |= {f"{prefix}.evcc_url": "Server", f"{prefix}.leistung": "Leistung"}
    data = {"evcc_url": "http://192.0.2.7:7070", "leistung": "11 kW", "host": "x"}
    snap.entries = [entry("zukunft_xy", "a", data=data)]
    build = builder(snap)
    about = build.integration("zukunft_xy")["about"]
    assert about["controls"] == ["light.wolke"]
    values = {s["name"]: s["value"] for s in about["setups"][0]["settings"]}
    assert values["evcc_url"] == "http://192.0.2.7:7070" and values["leistung"] == "11 kW"
    for text in (f"http://a:{SECRET}@x.de", f"https://x.de/?t={SECRET}", f"https://x.de/{SECRET}"):
        snap.entries = [entry("zukunft_xy", "a", data={"evcc_url": text})]
        part = builder(snap).integration("zukunft_xy")
        assert SECRET not in json.dumps(part), text
    assert build.app({"slug": "x_zukunft"})["about"]["related"] == ["integration:zukunft_xy"]


def test_hidden_values_name_their_place() -> None:
    part = builder(snapshot()).integration("zukunft_xy")
    setup = part["about"]["setups"][0]
    assert setup["file"] == ".storage/core.config_entries" and setup["entry"] == "E1"
    assert setup["link"] == "/config/integrations/integration/zukunft_xy#config_entry=E1"
    app = builder(snapshot()).app(APP)
    assert app["about"]["config_link"] == "/config/app/a0b1_neuheit/config"


def test_choices_and_amounts_are_shown_but_never_a_password() -> None:
    snap = snapshot()
    prefix = "component.zukunft_xy"
    for name, label in (("art", "Art"), ("max_tokens", "Maximalzahl Token"), ("kennwort", "PW")):
        snap.translations[f"{prefix}.config.step.user.data.{name}"] = label
    snap.translations[f"{prefix}.selector.art.options.mode1"] = "Senkrecht"
    data = {"art": "mode1", "max_tokens": 3000, "kennwort": "mode1", "code": 4711}
    snap.entries = [entry("zukunft_xy", "a", data=data)]
    setup = builder(snap).integration("zukunft_xy")["about"]["setups"][0]
    values = {s["name"]: s["value"] for s in setup["settings"]}
    assert values == {"art": "Senkrecht", "max_tokens": "3000", "kennwort": None, "code": None}
