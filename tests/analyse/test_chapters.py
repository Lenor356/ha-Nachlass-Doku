"""Kapitelvorschläge und Vorrang des Nutzers."""

from __future__ import annotations

from typing import Any

from helpers import edge, obj, objects

from custom_components.hausbuch.analyse import chapters
from custom_components.hausbuch.analyse.graph import Graph, flow


def suggest(items: dict[str, Any], edges: Any = (), **extra: Any) -> list[Any]:
    options = {"categories": {}, "packages": {}, "language": "de"} | extra
    return chapters.suggest(items, Graph(edges), **options)


def titles(suggestions: list[Any]) -> dict[str, list[str]]:
    return {s.title: sorted(s.members) for s in suggestions}


def settle(items: Any, found: Any, previous: Any = None, user: Any = None) -> Any:
    return chapters.settle(found, items, previous or {}, user or {}, "de")


def test_category_wins_and_merges_scopes() -> None:
    categories = {"automation.a": ("1", "Heizung", None), "script.b": ("2", "heizung", None)}
    found = suggest(objects("automation.a", "script.b"), categories=categories)
    assert titles(found) == {"Heizung": ["automation.a", "script.b"]}
    assert found[0].by == "category"


def test_package_with_helpers() -> None:
    items = objects("automation.a", "input_boolean.x")
    found = suggest(items, packages=dict.fromkeys(items, "garten_pumpe"))
    assert titles(found) == {"Garten pumpe": ["automation.a", "input_boolean.x"]}


def test_shared_helper_and_call_make_a_cluster() -> None:
    items = objects("automation.a", "automation.b", "script.c", "input_boolean.x", "automation.z")
    edges = [
        edge("automation.a", "input_boolean.x", "checks"),
        edge("automation.b", "input_boolean.x", "controls"),
        edge("automation.b", "script.c", "calls"),
    ]
    found = titles(suggest(items, edges))
    assert ["automation.a", "automation.b", "input_boolean.x", "script.c"] in found.values()


def test_hub_helper_does_not_join_everything() -> None:
    names = [f"automation.a{n}" for n in range(12)]
    items = objects(*names, "input_boolean.urlaub")
    found = suggest(items, [edge(n, "input_boolean.urlaub", "checks") for n in names])
    assert not [s for s in found if s.by == "cluster"]


def test_name_prefix() -> None:
    found = suggest(objects(*(obj(f"automation.r{n}", f"Rollo {n}") for n in range(3))))
    assert [(s.title, s.by) for s in found] == [("Rollo", "name")]


def test_script_appears_where_it_is_used() -> None:
    items = objects("automation.a", "automation.b", "script.s")
    edges = [edge("automation.a", "script.s", "calls"), edge("automation.b", "script.s", "calls")]
    first, second = ("1", "Eins", None), ("2", "Zwei", None)
    categories = {"automation.a": first, "automation.b": second, "script.s": first}
    found = titles(suggest(items, edges, categories=categories))
    assert "script.s" in found["Eins"]
    assert "script.s" in found["Zwei"]


def test_user_choice_survives_a_new_run() -> None:
    items = objects("automation.a", "automation.b")
    categories = {o: ("1", "Licht", None) for o in items}
    raw, memory = settle(items, suggest(items, categories=categories))
    chapter_id = raw[0]["id"]
    user = {
        chapter_id: {"title": "Lampen", "remove": ["reg:automation.b"]},
        "ch-own-1": {"own": True, "title": "Meins", "add": ["reg:automation.b"]},
    }
    # Beide Automationen sind inzwischen umbenannt, die uid ist geblieben.
    renamed = objects(
        obj("automation.a2", uid="reg:automation.a"), obj("automation.b2", uid="reg:automation.b")
    )
    categories = {o: ("1", "Beleuchtung", None) for o in renamed}
    raw, _ = settle(renamed, suggest(renamed, categories=categories), memory, user)
    assert {c["id"]: (c["title"], c["objects"]) for c in raw} == {
        chapter_id: ("Lampen", ["automation.a2"]),
        "ch-own-1": ("Meins", ["automation.b2"]),
    }


def test_deleted_chapter_moves_members_to_the_rest() -> None:
    items = objects("automation.a")
    found = suggest(items, categories={"automation.a": ("1", "Licht", None)})
    raw, memory = settle(items, found)
    raw, _ = settle(items, found, memory, {raw[0]["id"]: {"deleted": True}})
    assert [(c["suggested_by"], c["objects"]) for c in raw] == [("rest", ["automation.a"])]


def test_every_routine_has_a_chapter() -> None:
    items = objects(*(f"automation.a{n}" for n in range(30)), "script.x", "scene.y")
    raw, _ = settle(items, suggest(items))
    assert {o for c in raw for o in c["objects"]} == set(items)


def test_complete_builds_operation_limits_and_flow() -> None:
    items = objects(
        obj("automation.a", "Alarm"),
        "input_boolean.x",
        "light.flur",
        obj("dashboard:haus", "Haus"),
        obj("ext:mqtt:a/b", "a/b"),
        obj("device:1", "Taster"),
    )
    graph = Graph(
        [
            edge("automation.a", "device:1", "triggers", "triggers[0]"),
            edge("automation.a", "light.flur", "controls"),
            edge("automation.a", "ext:mqtt:a/b", "controls"),
            edge("dashboard:haus", "light.flur", "shows", "views[0]"),
        ]
    )
    members = ["automation.a", "input_boolean.x"]
    done = chapters.complete(
        {"id": "c", "title": "Alarm", "suggested_by": "name", "objects": members},
        items,
        graph,
        views={"dashboard:haus": {"views[0]": {"title": "Unten", "link": "/haus/unten"}}},
        dynamic={"automation.a": ["sensor.x_…"]},
        commands={"automation.a": ["Alarm aus"]},
        questions=[{"object": "automation.a"}],
        area_of={"light.flur": "flur"},
        language="de",
    )
    assert done["color"] == "security"
    assert done["areas"] == ["flur"]
    assert done["open_questions"] == 1
    assert {o["kind"] for o in done["operation"]} == {"dashboard", "switch", "voice", "button"}
    assert any("a/b" in text for text in done["limits"])
    assert any("sensor.x_…" in text for text in done["limits"])
    assert {"from": "device:1", "to": "automation.a", "type": "triggers"} in done["flow"]["edges"]


def test_flow_is_limited() -> None:
    items = objects("automation.a", *(f"light.l{n}" for n in range(40)))
    graph = Graph(edge("automation.a", f"light.l{n}", "controls") for n in range(40))
    chart, total = flow(["automation.a"], graph, items)
    ids = {n["id"] for n in chart["nodes"]}
    assert len(ids) == 15
    assert total == 41
    assert "automation.a" in ids
    assert all(e["from"] in ids and e["to"] in ids for e in chart["edges"])


def test_numbered_groups_become_one_theme() -> None:
    items, edges = {}, []
    for group in range(4):
        script = f"script.g{group}"
        users = [f"automation.g{group}_{n}" for n in range(2)]
        items |= objects(obj(script, f"Ablauf {group}"), *(obj(u, f"N{u[-3:]}") for u in users))
        edges += [edge(u, script, "calls") for u in users]
    found = [s for s in suggest(items, edges) if s.by == "cluster"]
    assert [(s.title, len(s.members)) for s in found] == [("Ablauf", 12)]


def test_small_groups_go_to_miscellaneous() -> None:
    items, edges = {}, []
    for number, name in enumerate(("Aa", "Bb", "Cc", "Dd")):
        first, second = f"automation.{number}a", f"script.{number}b"
        items |= objects(obj(first, f"{name} eins"), obj(second, f"{name} zwei"))
        edges.append(edge(first, second, "calls"))
    assert [(s.title, len(s.members)) for s in suggest(items, edges)] == [("Sonstiges", 8)]


def test_routine_joins_the_only_theme_it_is_connected_to() -> None:
    items = objects("automation.a", "script.s", "automation.z")
    found = titles(
        suggest(
            items,
            [edge("automation.a", "script.s", "calls")],
            categories={"automation.a": ("1", "Heizung", None)},
        )
    )
    assert found["Heizung"] == ["automation.a", "script.s"]


def test_own_file_is_a_theme() -> None:
    source = {"type": "yaml", "file": "automations/garten_bewaesserung.yaml", "line": 1}
    items = objects(
        *(obj(f"automation.g{n}", f"N{n}", source=source) for n in range(3)),
        *(f"automation.x{n}" for n in range(9)),
    )
    assert "Garten bewaesserung" in titles(suggest(items))


def operation(*members: str, edges: Any = ()) -> list[dict[str, Any]]:
    return chapters.operation(members, objects(*members), Graph(edges), {}, {}, "de")


def test_operation_covers_all_helpers_and_scripts() -> None:
    members = ("input_number.a", "input_select.a", "input_datetime.a", "input_text.a", "script.a")
    kinds = [o["kind"] for o in operation(*members)]
    assert kinds == ["number", "select", "time", "text", "script"]
    used = operation("automation.a", "script.a", edges=[edge("automation.a", "script.a", "calls")])
    assert [o["kind"] for o in used] == ["automatic"]


def test_operation_sums_up_many_automations() -> None:
    texts = [o["text"] for o in operation(*(f"automation.a{n}" for n in range(12)))]
    assert len(texts) == 6
    assert texts[-1] == "7 weitere Automationen laufen von selbst"


def test_view_does_not_end_at_own_events() -> None:
    items = objects("automation.a", "ext:event:timer.finished", "ext:event:mein_ereignis")
    graph = Graph(edge("automation.a", e, "triggers") for e in items if e.startswith("ext:"))
    limits = chapters._limits(["automation.a"], items, graph, {}, "de")
    assert len(limits) == 1 and "mein_ereignis" in limits[0]


def test_title_decides_the_topic() -> None:
    names = {f"automation.{n}": "Tür schließen" for n in range(5)}
    for title, color in (
        ("Gewächshaus", "garden"),
        ("Shadow Control", "shade"),
        ("Heimkino", "media"),
        ("Jarvis (KI-Sprachsteuerung)", "voice"),
        ("Fensterkontakte", "security"),
        ("Ohne Hinweis", "security"),
    ):
        assert chapters.pick_color(title, names, names, Graph([])) == color, title
