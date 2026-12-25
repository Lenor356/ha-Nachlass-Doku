"""Vergleich mit dem letzten vollständigen Lauf."""

from __future__ import annotations

from typing import Any

from helpers import obj, objects

from custom_components.hausbuch.analyse.changes import baseline, compare


def snapshot(*items: Any) -> dict[str, Any]:
    made = objects(*items)
    return baseline(made, {o: v["config"] for o, v in made.items()})


def kinds(changes: list[Any]) -> list[tuple[str, str]]:
    return [(c["type"], c["object"]) for c in changes]


def test_first_run_reports_nothing() -> None:
    assert compare(None, snapshot("automation.a"), complete=True) == []


def test_added_removed_changed() -> None:
    old = snapshot(obj("automation.a", config={"x": 1, "mode": "single"}), "script.weg")
    new = snapshot(obj("automation.a", config={"x": 2, "mode": "single"}, hash="neu"), "scene.neu")
    changes = compare(old, new, complete=True)
    assert kinds(changes) == [
        ("added", "scene.neu"),
        ("changed", "automation.a"),
        ("removed", "script.weg"),
    ]
    assert changes[1]["details"] == [{"label": "x", "old": "1", "new": "2"}]


def test_incomplete_run_never_reports_removed() -> None:
    assert compare(snapshot("script.weg", "script.da"), snapshot("script.da"), complete=False) == []


def test_rename_by_uid() -> None:
    old = snapshot(obj("automation.a", "Alt", uid="reg:1"))
    new = snapshot(obj("automation.b", "Neu", uid="reg:1", hash="h-automation.a"))
    changes = compare(old, new, complete=True)
    assert kinds(changes) == [("renamed", "automation.b")]
    found = {(d["old"], d["new"]) for d in changes[0]["details"]}
    assert found == {("Alt", "Neu"), ("automation.a", "automation.b")}


def test_rename_without_fixed_key_by_content() -> None:
    config = {"sequence": [1]}
    old = snapshot(obj("script.a", uid="id:script.a", config=config, hash="gleich"))
    new = snapshot(obj("script.b", uid="id:script.b", config=config, hash="gleich"))
    assert kinds(compare(old, new, complete=True)) == [("renamed", "script.b")]


def test_many_details_are_shortened() -> None:
    old = snapshot(obj("script.a", config={str(n): 0 for n in range(50)}))
    new = snapshot(obj("script.a", config={str(n): 1 for n in range(50)}, hash="neu"))
    details = compare(old, new, complete=True)[0]["details"]
    assert len(details) == 12
    assert details[-1]["new"] == "39"


def test_only_tracked_kinds() -> None:
    assert snapshot("light.x", "device:1") == {}


def test_spaces_are_no_rename() -> None:
    old = snapshot(obj("automation.a", name="Garten  an "))
    new = snapshot(obj("automation.a", name="Garten an"))
    assert compare(old, new, complete=True) == []
