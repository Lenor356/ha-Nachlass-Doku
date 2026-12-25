"""Energie-Dashboard: Quellen, Verknüpfungen und Herkunft."""

from custom_components.hausbuch.analyse import energy
from custom_components.hausbuch.analyse.graph import Graph
from custom_components.hausbuch.models import Ref, edges_from

CONFIG = {
    "energy_sources": [
        {
            "type": "grid",
            "flow_from": [{"stat_energy_from": "sensor.bezug", "number_energy_price": 0.3}],
            "flow_to": [{"stat_energy_to": "sensor.einspeisung"}],
            "cost_adjustment_day": 0.0,
        },
        {"type": "solar", "stat_energy_from": "tibber:pv", "stat_cost": None},
        {"type": "ganz_neu", "power_config": {"stat_neu": "sensor.neu"}},
    ],
    "device_consumption": [{"stat_consumption": "sensor.wm", "name": "Waschmaschine"}],
}


def test_every_kind_of_source_is_listed():
    found = energy.sources(CONFIG)
    assert [x["type"] for x in found] == ["grid", "solar", "ganz_neu", "device_consumption"]
    assert [r["role"] for r in found[0]["rows"]][:3] == [
        "stat_energy_from",
        "number_energy_price",
        "stat_energy_to",
    ]
    assert found[0]["rows"][1] == {"role": "number_energy_price", "id": None, "value": 0.3}
    assert found[3]["name"] == "Waschmaschine"


def test_only_entities_are_linked():
    linked = [r.to for r in energy.refs(energy.sources(CONFIG)).refs]
    assert linked == ["sensor.bezug", "sensor.einspeisung", "sensor.neu", "sensor.wm"]


def test_strange_content_is_harmless():
    for config in (None, [], {"energy_sources": None}, {"energy_sources": ["x", {"type": "grid"}]}):
        assert energy.sources(config) == []


def test_lineage_goes_back_to_the_source_and_survives_circles():
    graph = Graph()
    for start, target in (("a", "b"), ("b", "c"), ("c", "a")):
        for edge in edges_from(f"sensor.{start}", [Ref(f"sensor.{target}", "reads", "x")]):
            graph.add(edge)
    tree = energy.lineage("sensor.a", graph)
    assert tree["kids"][0]["kids"][0] == {"id": "sensor.c", "kids": []}
