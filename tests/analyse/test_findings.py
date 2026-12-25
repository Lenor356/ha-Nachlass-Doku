"""Befunde und ihre Sicherheit."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from helpers import edge, obj, objects

from custom_components.hausbuch.analyse.findings import FindingBuilder
from custom_components.hausbuch.analyse.graph import Graph
from custom_components.hausbuch.models import Missing, Ref, RefResult, Wait

NOW = datetime(2026, 6, 1, tzinfo=UTC)


def build(items: dict[str, Any], results: Any = None, edges: Any = (), **extra: Any) -> dict:
    options: dict[str, Any] = {
        "language": "de",
        "now": NOW,
        "disabled_entities": set(),
        "states": {},
        "unavailable_since": {},
        "mentions": set(),
        "exposed": set(),
        "sources_complete": True,
        "configs": {},
        "broken": set(),
        "ignored": {},
    } | extra
    found = FindingBuilder(items, results or {}, Graph(edges), **options).build()
    return {f["rule"]: f for f in found}


def test_missing_entity() -> None:
    result = RefResult(missing=[Missing("light.weg", "entity", "actions[0]")])
    finding = build(objects("automation.a"), {"automation.a": result})["missing_entity"]
    assert (finding["severity"], finding["certainty"]) == ("warning", "high")
    assert "light.weg" in finding["detail"]
    result.missing = [Missing("light.weg", "entity", "actions[0]", "high", True)]
    finding = build(objects("automation.a"), {"automation.a": result})["missing_entity"]
    assert finding["severity"] == "info"


def test_long_waits_only() -> None:
    items = objects("automation.a")
    short = RefResult(waits=[Wait("delay", 300, "actions[0]")])
    assert "long_wait" not in build(items, {"automation.a": short})
    long = RefResult(waits=[Wait("delay", 7200, "actions[0]")])
    assert build(items, {"automation.a": long})["long_wait"]["certainty"] == "high"
    long.has_start_trigger = True
    assert build(items, {"automation.a": long})["long_wait"]["certainty"] == "medium"


def test_places_are_readable() -> None:
    items = objects("automation.a")
    hold = RefResult(waits=[Wait("for", 7200, "triggers[1]")])
    found = build(items, {"automation.a": hold})["long_wait"]
    assert found["title"].startswith("Haltezeit") and "(Auslöser 2)" in found["detail"]
    for where, text in {
        "actions[1].then[1].parallel[1]": "Schritt 2",
        "sequence[0]": "Schritt 1",
        "views[0]": "Ansicht 1",
        "availability": "Prüfung der Verfügbarkeit",
        "state": "Berechnung des Werts",
        "cards.header": "cards.header",
        "state[2]": "state[2]",
    }.items():
        gone = RefResult(missing=[Missing("light.weg", "entity", where)])
        found = build(items, {"automation.a": gone})["missing_entity"]
        assert f"(Stelle: {text})" in found["detail"]


def test_timer_restore() -> None:
    items = objects("timer.t", "automation.a")
    edges = [edge("automation.a", "timer.t", "controls")]
    config = {"duration": "1:00:00"}
    assert "timer_restore" in build(items, edges=edges, configs={"timer.t": config})
    for safe in ({**config, "restore": True}, {"duration": "0:01:00"}, {}):
        assert "timer_restore" not in build(items, edges=edges, configs={"timer.t": safe})


def test_unused_helper() -> None:
    items = objects("input_boolean.x")
    assert build(items)["unused_helper"]["certainty"] == "medium"
    assert build(items, sources_complete=False)["unused_helper"]["certainty"] == "low"
    assert "unused_helper" not in build(items, mentions={"input_boolean.x"})
    assert "unused_helper" not in build(items, exposed={"input_boolean.x"})
    text = str(build(items)["unused_helper"]).lower()
    assert "lösch" not in text
    assert "entfern" not in text


def test_opposite() -> None:
    items = objects("automation.a", "automation.b")
    results = {
        "automation.a": RefResult(trigger_keys={"state:x:on"}, switches={("light.l", "on")}),
        "automation.b": RefResult(trigger_keys={"state:x:on"}, switches={("light.l", "off")}),
    }
    assert build(items, results)["opposite"]["certainty"] == "low"
    results["automation.b"].trigger_keys = {"state:x:off"}
    assert "opposite" not in build(items, results)


def test_states_of_automations() -> None:
    assert "disabled" in build(objects(obj("automation.a", state="off")))
    assert "never" in build(objects(obj("automation.a", last_triggered=None)))
    found = build(objects(obj("automation.a", state="unavailable")), broken={"automation.a"})
    assert set(found) == {"broken"}


def test_unavailable() -> None:
    items = objects("automation.a", "sensor.s")
    edges = [edge("automation.a", "sensor.s", "reads")]

    def certainty(days: float, attributes: Any = None) -> str:
        state = SimpleNamespace(state="unavailable", attributes=attributes or {})
        since = {"sensor.s": (NOW - timedelta(days=days)).isoformat()}
        found = build(items, edges=edges, states={"sensor.s": state}, unavailable_since=since)
        return found["unavailable"]["certainty"]

    assert certainty(0) == "low"
    assert certainty(2) == "medium"
    assert certainty(30) == "high"
    assert certainty(0, {"restored": True}) == "high"


def test_disabled_target_ignore_and_stable_id() -> None:
    items = objects("automation.a")
    results = {"automation.a": RefResult(refs=[Ref("light.l", "controls", "actions[0]")])}
    first = build(items, results, disabled_entities={"light.l"})["disabled_target"]
    items["automation.a"]["name"] = "Neuer Name"
    second = build(items, results, disabled_entities={"light.l"}, ignored={first["id"]: {}})
    assert second["disabled_target"]["id"] == first["id"]
    assert second["disabled_target"]["ignored"]


def test_english() -> None:
    title = build(objects(obj("automation.a", state="off")), language="en")["disabled"]["title"]
    assert title == "“automation.a” is turned off"


def test_same_cause_becomes_one_finding() -> None:
    gone = [Missing(f"light.weg_{n}", "entity", "views[0]") for n in range(15)]
    finding = build(objects("automation.a"), {"automation.a": RefResult(missing=gone)})
    text = finding["missing_entity"]
    assert "15 Dinge" in text["title"] and "light.weg_0" in text["detail"]
    assert "und 3 weitere" in text["detail"]

    names = [f"sensor.wr_{n}" for n in range(4)]
    items = objects("automation.a", *names, obj("device:wr", "Wechselrichter"))
    state = SimpleNamespace(state="unavailable", attributes={})
    options: dict[str, Any] = {
        "edges": [edge("automation.a", n, "reads") for n in names],
        "states": dict.fromkeys(names, state),
        "device_of": dict.fromkeys(names, "device:wr"),
    }
    finding = build(items, **options)["unavailable"]
    assert finding["object"] == "device:wr" and "4 Werte" in finding["title"]
    again = build(items, **options, ignored={finding["id"]: {}})["unavailable"]
    assert again["ignored"]


def test_derived_targets_are_not_reported_as_disabled() -> None:
    refs = [Ref("light.aus", "controls", "actions[0]", "derived")]
    found = build(
        objects("automation.a"),
        {"automation.a": RefResult(refs=refs)},
        disabled_entities={"light.aus"},
    )
    assert "disabled_target" not in found


def test_right_after_the_start_nothing_is_called_missing() -> None:
    items = objects("automation.a", "sensor.s")
    options = {
        "edges": [edge("automation.a", "sensor.s", "reads")],
        "states": {"sensor.s": SimpleNamespace(state="unavailable", attributes={})},
        "unavailable_since": {"sensor.s": (NOW - timedelta(minutes=2)).isoformat()},
    }
    assert "unavailable" not in build(items, uptime=60.0, **options)
    assert "unavailable" in build(items, uptime=3600.0, **options)


def test_stopped_integration_is_one_finding() -> None:
    sensors = [f"sensor.s{n}" for n in range(4)]
    items = objects("automation.a", *sensors)
    items["integration:cam"] = obj("integration:cam", "Kamera")
    state = SimpleNamespace(state="unavailable", attributes={"restored": True})
    found = build(
        items,
        edges=[edge("automation.a", s, "reads") for s in sensors],
        states=dict.fromkeys(sensors, state),
        origin_of=dict.fromkeys(sensors, ("cam", False, "")),
    )
    assert "unavailable" not in found
    assert "Kamera" in found["source_down"]["title"]
    assert "4" in found["source_down"]["title"]
    found = build(
        items,
        edges=[edge("automation.a", s, "reads") for s in sensors],
        states=dict.fromkeys(sensors, state),
        origin_of=dict.fromkeys(sensors, ("cam", False, "Garten")),
    )
    assert "„Garten“" in found["source_down"]["title"]  # andere Einrichtungen laufen weiter


def test_entry_that_never_runs() -> None:
    items = objects("automation.a", "script.b")
    items["automation.a"]["blueprint_inputs"] = {"extra": [{"action": "script.b"}]}
    idle = edge("automation.a", "script.b", "calls") | {"idle": True}
    items["automation.a"]["edges_out"] = [idle]
    assert "idle_input" in build(items, edges=[idle])
    items["automation.a"]["blueprint_inputs"] = {"extra": "script.bad"}
    assert "idle_input" not in build(items, edges=[idle])


def test_button_without_effect() -> None:
    items = objects("input_button.x", "automation.a", "dashboard:d")
    shows = edge("dashboard:d", "input_button.x", "shows")
    assert "no_effect" in build(items, edges=[shows])
    used = edge("automation.a", "input_button.x", "triggers")
    assert "no_effect" not in build(items, edges=[shows, used])


def test_unknown_modbus_connection() -> None:
    items = objects("script.b")
    call = {"sequence": [{"action": "modbus.write_register", "data": {"hub": "alt"}}]}
    items["script.b"]["config"] = call
    assert "unknown_hub" in build(items, hubs={"neu"})
    assert "unknown_hub" not in build(items, hubs={"alt"})
    assert "unknown_hub" not in build(items, hubs=None)


def test_switch_that_only_shows_something() -> None:
    items = objects("input_boolean.fertig", "automation.a", "dashboard:d")
    edges = [
        edge("dashboard:d", "input_boolean.fertig", "shows"),
        edge("automation.a", "input_boolean.fertig", "controls"),
    ]
    assert not build(items, edges=edges)


def test_button_on_a_dashboard_does_not_count_as_a_sign() -> None:
    items = objects("input_boolean.alt", "dashboard:d")
    items["dashboard:d"]["kind"] = "dashboard"
    edges = [edge("dashboard:d", "input_boolean.alt", x) for x in ("shows", "controls")]
    assert "no_effect" in build(items, edges=edges)


def test_modbus_connection_from_a_template_is_not_judged() -> None:
    items = objects("script.b")
    for data in ({"data_template": {"hub": "neu"}}, {"data": "{{ werte }}"}):
        items["script.b"]["config"] = {"sequence": [{"action": "modbus.write_register", **data}]}
        assert "unknown_hub" not in build(items, hubs={"neu"})


def test_sensor_that_checks_for_missing_values_itself() -> None:
    def missing(where: str) -> SimpleNamespace:
        item = {"kind": "entity", "ref": f"sensor.{where}", "where": where, "disabled": False}
        return SimpleNamespace(**item, certainty="high")

    items = objects("sensor.a")
    for first, severity in (("availability", "info"), ("state", "warning")):
        result = SimpleNamespace(
            missing=[missing(first)], refs=[], waits=[], trigger_keys=[], switches=set()
        )
        found = build(items, results={"sensor.a": result})
        assert found["missing_entity"]["severity"] == severity
