"""Räume: was dort zu Hause ist und was nur hineinwirkt."""

from types import SimpleNamespace

from custom_components.hausbuch.analyse.build import Builder


def part(kind, area=None, *targets, edge="controls"):
    return {"kind": kind, "area": area, "edges_out": [{"type": edge, "to": t} for t in targets]}


def rooms(objects):
    area = lambda i: SimpleNamespace(id=i, name=i, floor_id=None, icon=None)
    stub = SimpleNamespace(
        snap=SimpleNamespace(devices=[], areas=[area("garten"), area("kino")]),
        index=SimpleNamespace(floors={}, states={}, entries={}, area_of=lambda _x: None),
        context=None,
    )
    things = {
        "cover.markise": part("entity", "garten"),
        "light.kino": part("entity", "kino"),
    }
    return {a["id"]: a for a in Builder._areas(stub, things | objects)}


def test_routine_with_own_room_only_reaches_into_the_other():
    found = rooms({"script.film": part("script", "kino", "cover.markise", "light.kino")})
    assert found["kino"]["objects"] == ["script.film"]
    assert found["kino"]["also"] == []
    assert found["garten"]["objects"] == []
    assert found["garten"]["also"] == [{"id": "script.film", "via": ["cover.markise"]}]


def test_routine_without_room_belongs_to_the_only_one_it_touches():
    found = rooms({"automation.x": part("automation", None, "cover.markise")})
    assert found["garten"]["objects"] == ["automation.x"]


def test_routine_without_room_that_touches_several_belongs_to_none():
    found = rooms({"script.film": part("script", None, "cover.markise", "light.kino")})
    assert [found[a]["objects"] for a in found] == [[], []]
    assert [found[a]["also"][0]["via"] for a in found] == [["cover.markise"], ["light.kino"]]


def test_a_mere_condition_does_not_pull_into_a_room():
    found = rooms({"script.x": part("script", None, "light.kino", edge="checks")})
    assert not found["kino"]["objects"] and not found["kino"]["also"]
