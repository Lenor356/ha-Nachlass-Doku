"""Eigene Texte: speichern, wiederfinden, wieder öffnen, nie still verlieren."""

from __future__ import annotations

import asyncio
import gc
import inspect
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from helpers import obj, objects
import pytest

from custom_components.hausbuch import edits, runner as runner_module, websocket
from custom_components.hausbuch.analyse import moved
from custom_components.hausbuch.analyse.build import Cancelled, build_questions, lite
from custom_components.hausbuch.analyse.changes import baseline, compare
from custom_components.hausbuch.analyse.graph import Graph
from custom_components.hausbuch.runner import Runner
from custom_components.hausbuch.store import (
    BookData,
    HausbuchStore,
    SaveError,
    clean_user,
    empty_user,
)
from homeassistant.core import CoreState

CONFIG = {"alias": "Alt", "triggers": [{"trigger": "sun"}], "actions": [{"delay": 1}]}


def named(name: str, uid: str, **config: Any) -> dict[str, Any]:
    source = {"type": "yaml", "file": "packages/a.yaml", "line": 1, "blueprint": None}
    return obj(
        f"automation.{name}", name, uid=uid, hash=name, source=source, config=CONFIG | config
    )


def book_data(*items: dict[str, Any]) -> BookData:
    full = {o["id"]: o for o in items}
    book = {
        "schema": 1,
        "meta": {
            "created": "2026-01-01T00:00:00+00:00",
            "language": "de",
            "counts": {"finding": 0},
        },
        "chapters": [],
        "objects": {o: lite(v) for o, v in full.items()},
        "areas": [],
        "integrations": [],
        "findings": [],
        "coverage": [],
        "orphans": [],
        "closed_questions": [],
        "questions": build_questions(full, [], empty_user(), Graph(), "de"),
    }
    data = BookData(book, {}, [])
    for item in items:
        data.put(item)
    return data


# ---- Umbenannte Automationen ohne id --------------------------------------------------------


def renamed_user() -> dict[str, Any]:
    user = empty_user()
    data = book_data(named("alt", "id:automation.alt"))
    edits.save_note(user, "automation.alt", "Wichtig")(data)
    edits.save_reason(user, "automation.alt", None, "Darum")(data)
    return user


BEFORE = {"id:automation.alt": named("alt", "id:automation.alt")}


def test_note_follows_a_renamed_automation() -> None:
    user = renamed_user()
    full = objects(named("neu", "id:automation.neu", alias="Neu"))
    assert not moved.find_moves(user, None, full)  # ohne letzten Stand wird nicht geraten
    moves = moved.find_moves(user, BEFORE, full)
    assert moves == {"id:automation.alt": "id:automation.neu"}
    moved.move(user, *next(iter(moves.items())))
    assert user["notes"]["id:automation.neu"][0]["text"] == "Wichtig"
    assert moved.question_id("reason", "id:automation.neu") in user["answers"]
    assert not moved.orphans(user, ["id:automation.neu"])


@pytest.mark.parametrize(
    "other",
    [
        named("neu", "id:automation.neu", actions=[{"delay": 2}]),  # nur der Auslöser gleich
        named("neu", "id:automation.neu", triggers=[{"trigger": "time"}]),  # nur die Aktion
        named("neu", "id:automation.neu", conditions=["{{ x }}"]),
        named("alt", "reg:neu", actions=[{"delay": 2}]),  # nur der Name gleich
    ],
)
def test_note_never_moves_to_a_different_automation(other: dict[str, Any]) -> None:
    user = renamed_user()
    assert moved.find_moves(user, BEFORE, objects(other)) == {}
    assert moved.orphans(user, [other["uid"]])


def test_note_of_an_automation_with_fixed_id_never_moves() -> None:
    user, data = empty_user(), book_data(named("alt", "reg:alt"))
    edits.save_note(user, "automation.alt", "Wichtig")(data)
    before = {"reg:alt": named("alt", "reg:alt")}
    copy = objects(named("neu", "reg:neu", alias="Neu"))
    assert moved.find_moves(user, before, copy) == {}


def test_copy_that_existed_before_gets_no_note() -> None:
    user = renamed_user()
    twin = named("neu", "id:automation.neu", alias="Neu")
    assert moved.find_moves(user, BEFORE | {twin["uid"]: twin}, objects(twin)) == {}


def test_unclear_match_is_shown_instead_of_guessed() -> None:
    user = renamed_user()
    twins = objects(named("b", "id:automation.b"), named("c", "id:automation.c"))
    assert moved.find_moves(user, BEFORE, twins) == {}
    orphan = moved.orphans(user, [o["uid"] for o in twins.values()])[0]
    assert (orphan["name_hint"], orphan["texts"]) == ("alt", ["Wichtig", "Darum"])


def test_rename_without_id_is_reported_as_rename() -> None:
    old = objects(named("alt", "id:automation.alt"))
    new = objects(named("neu", "id:automation.neu", alias="Neu"))
    before = baseline(old, {o: v["config"] for o, v in old.items()})
    after = baseline(new, {o: v["config"] for o, v in new.items()})
    assert [c["type"] for c in compare(before, after, complete=True)] == ["renamed"]


def test_orphan_can_be_assigned_and_deleted() -> None:
    user, data = renamed_user(), book_data(named("ziel", "u1"))
    data.book["orphans"] = moved.orphans(user, ["u1"])
    identifier = data.book["orphans"][0]["id"]
    edits.resolve_orphan(user, identifier, "automation.ziel")(data)
    assert data.get("automation.ziel")["notes"][0]["text"] == "Wichtig"
    assert not data.book["orphans"]


# ---- Gründe und Fragen ----------------------------------------------------------------------


def test_reason_is_editable_and_reopens_its_question() -> None:
    user, data = empty_user(), book_data(named("a", "u1"))
    question = data.book["questions"][0]["id"]
    edits.save_reason(user, "automation.a", None, "Weil")(data)
    reason = data.get("automation.a")["reasons"][0]
    assert (reason["text"], reason["editable"], data.book["questions"]) == ("Weil", True, [])
    edits.save_reason(user, "automation.a", None, "Zweiter Grund")(data)
    assert len(data.get("automation.a")["reasons"]) == 2
    edits.save_reason(user, "automation.a", reason["id"], "Neu")(data)
    assert edits.reason_text(user, reason["id"]) == "Neu"
    for item in data.get("automation.a")["reasons"]:
        edits.save_reason(user, "automation.a", item["id"], "")(data)
    assert [q["id"] for q in data.book["questions"]] == [question]


def test_two_new_reasons_at_the_same_time_are_a_conflict(tmp_path: Path) -> None:
    """Auch ohne ``reason_id`` zählt, was die Oberfläche zuletzt gesehen hat."""

    async def scenario() -> None:
        hass = FakeHass(tmp_path)
        runner = make_runner(hass, HausbuchStore(hass))  # type: ignore[arg-type]
        runner.data = book_data(named("a", "u1"))
        runner.running = True  # während eines Laufs wird jede Änderung noch einmal übernommen

        async def save(**extra: Any) -> dict[str, Any]:
            sent: list[dict[str, Any]] = []
            link = SimpleNamespace(send_result=lambda _id, answer: sent.append(answer))
            msg = {"id": 1, "object_id": "automation.a", **extra}
            try:
                await inspect.unwrap(websocket.ws_reason)(hass, link, msg, runner)
            except edits.Conflict as err:
                return {"current": err.current}
            return sent[0]

        def reasons() -> list[str]:
            assert runner.data is not None
            return [r["text"] for r in runner.data.get("automation.a")["reasons"]]

        assert await save(text="Erster", expected="") == {"ok": True}
        assert await save(text="Zweiter", expected="") == {"current": "Erster"}
        assert reasons() == ["Erster"]
        assert await save(text="Beide", expected="Erster") == {"ok": True}
        assert reasons() == ["Beide"]
        await runner._finish(result_for(book_data(named("a", "u1"))), 0.0)
        assert reasons() == ["Beide"]

    asyncio.run(scenario())


def test_closed_question_can_be_reopened_with_its_guess() -> None:
    guess = {"id": "g", "text": "Vermutung", "source": "ai_guess", "editable": False}
    user, data = empty_user(), book_data(named("a", "u1") | {"reasons": [guess]})
    question = data.book["questions"][0]
    assert question["kind"] == "ai_guess"
    edits.answer_question(user, data, question["id"], "unknown", None)(data)
    assert data.book["questions"] == []
    assert [(q["id"], q["answer"]) for q in data.book["closed_questions"]] == [
        (question["id"], "unknown")
    ]
    edits.reopen_question(user, question["id"])(data)
    assert data.book["questions"][0]["guess"] == "Vermutung"
    assert not data.book["closed_questions"] and not user["answers"]


def test_conflict_is_noticed() -> None:
    edits.expect({}, "anderer Text")
    edits.expect({"expected": "gleich "}, "gleich")
    with pytest.raises(edits.Conflict) as caught:
        edits.expect({"expected": ""}, "schon da")
    assert caught.value.current == "schon da"


# ---- Speichern ------------------------------------------------------------------------------


class FakeHass:
    """Gerade genug für ``Store``."""

    def __init__(self, folder: Path) -> None:
        self.loop = asyncio.get_running_loop()
        self.state = CoreState.running
        self.data: dict[Any, Any] = {}
        self.config = SimpleNamespace(
            path=lambda *parts: str(folder.joinpath(*parts)),
            components=set(),
            language="de",
            config_dir=str(folder),
        )
        self.states = SimpleNamespace(get=lambda _e: None, async_entity_ids=lambda _d: [])

    async def async_add_executor_job(self, function: Any, *args: Any) -> Any:
        return await asyncio.to_thread(function, *args)


def make_runner(hass: FakeHass, store: HausbuchStore) -> Runner:
    entry = SimpleNamespace(
        options={},
        async_create_background_task=lambda _h, coro, name: hass.loop.create_task(coro, name=name),
    )
    return Runner(hass, entry, store)  # type: ignore[arg-type]


def test_failed_save_is_reported_and_repeated(tmp_path: Path, monkeypatch: Any) -> None:
    async def scenario() -> None:
        hass = FakeHass(tmp_path)
        store = HausbuchStore(hass)  # type: ignore[arg-type]
        runner = make_runner(hass, store)
        runner.data = book_data(named("a", "u1"))
        with monkeypatch.context() as patch:
            # So verhält sich HA bei voller Platte: Fehler nur im Protokoll.
            patch.setattr("homeassistant.helpers.storage.Store._async_write_data", _write_error)
            with pytest.raises(SaveError):
                await runner.async_edit(edits.save_note(store.user, "automation.a", "Text"))
        assert runner.status()["save_failed"]
        await runner.async_flush()
        assert not runner.status()["save_failed"]
        again = HausbuchStore(hass)  # type: ignore[arg-type]
        await again.async_load()
        assert again.user["notes"]["u1"][0]["text"] == "Text"

    asyncio.run(scenario())


async def _write_error(*_args: Any) -> None:
    from homeassistant.util.file import WriteError

    raise WriteError("Platte voll")


@pytest.mark.parametrize(
    "change",
    [{"version": 7}, {"data": {"notes": None}}, {"data": {"answers": [], "chapters": {"c": 1}}}],
)
def test_odd_user_file_is_backed_up(tmp_path: Path, change: dict[str, Any]) -> None:
    note = {"id": "1", "text": "Da", "date": "", "hash": ""}
    content = {"version": 1, "key": "x", "data": {"notes": {"u1": [note]}}} | change
    folder = tmp_path / ".storage"
    folder.mkdir()
    (folder / "hausbuch.user").write_text(json.dumps(content))
    book = {"version": 1, "key": "x", "data": {"book": {"schema": 1}, "shards": 1}}
    (folder / "hausbuch.book").write_text(json.dumps(book))

    async def scenario() -> None:
        store = HausbuchStore(FakeHass(tmp_path))  # type: ignore[arg-type]
        assert await store.async_load() is None
        assert bool(store.user["notes"]) == ("version" in change)
        assert (folder / "hausbuch.user.backup1").read_text() == json.dumps(content)
        await store.async_remove()
        # Eigene Texte bleiben beim Entfernen liegen, das Buch nicht.
        left = {p.name for p in folder.iterdir()}
        assert left == {"hausbuch.user", "hausbuch.user.backup1"}

    asyncio.run(scenario())


# ---- Lauf -----------------------------------------------------------------------------------


def result_for(data: BookData) -> Any:
    full = {o: data.get(o) for o in data.objects}
    data.book["change_log"] = []
    data.book["meta"]["complete"] = True
    return SimpleNamespace(
        book=data.book, full=full, entities=[], baseline={}, chapters={}, unavailable_since={},
        context=None, moves={}, moved_findings={},
    )  # fmt: skip


def test_vanished_target_does_not_discard_the_run(tmp_path: Path) -> None:
    async def scenario() -> None:
        hass = FakeHass(tmp_path)
        runner = make_runner(hass, HausbuchStore(hass))  # type: ignore[arg-type]
        user = runner.store.user
        runner._replay = [
            edits.ignore_finding(user, "f-weg", True, None),
            edits.save_note(user, "automation.weg", "x"),
            edits.save_note(user, "automation.a", "bleibt"),
        ]
        before = runner.revision
        await runner._finish(result_for(book_data(named("a", "u1"))), 0.0)
        assert runner.data is not None and runner.revision > before
        assert runner.data.get("automation.a")["notes"][0]["text"] == "bleibt"

    asyncio.run(scenario())


@pytest.mark.parametrize("error", [Cancelled, RuntimeError, asyncio.CancelledError])
def test_collector_is_never_left_frozen(tmp_path: Path, monkeypatch: Any, error: Any) -> None:
    async def scenario() -> None:
        hass = FakeHass(tmp_path)
        runner = make_runner(hass, HausbuchStore(hass))  # type: ignore[arg-type]

        async def broken(*_args: Any) -> Any:
            assert gc.get_freeze_count()
            raise error

        monkeypatch.setattr(runner_module, "async_snapshot", broken)
        task = asyncio.ensure_future(runner._run(False))
        await asyncio.wait({task})
        assert not runner.running

    assert not gc.get_freeze_count()
    asyncio.run(scenario())
    assert not gc.get_freeze_count()


def test_status_has_the_agreed_fields(tmp_path: Path) -> None:
    async def scenario() -> dict[str, Any]:
        hass = FakeHass(tmp_path)
        return make_runner(hass, HausbuchStore(hass)).status()  # type: ignore[arg-type]

    status = asyncio.run(scenario())
    assert {"language", "revision", "next_run", "save_failed", "ai"} <= status.keys()
    assert {"level", "monthly"} <= status["ai"].keys()


def test_own_access_entries_survive_and_can_be_deleted() -> None:
    user = clean_user({"access": {"alt": {"title": "Router", "where": 5}, "kaputt": "x"}})
    assert list(user["access"]) == ["alt"] and user["access"]["alt"]["where"] == "5"
    data = SimpleNamespace(book={}, refresh=lambda: None)
    entry = {"title": "Safe", "where": "Umschlag", "text": ""}
    key = edits.save_access(user, None, entry)(data)
    edits.save_access(user, key, {**entry, "where": "Tresor"})(data)
    assert [i["title"] for i in data.book["access"]["own"]] == ["Router", "Safe"]
    assert data.book["access"]["own"][1]["where"] == "Tresor"
    edits.save_access(user, key, None)(data)
    assert list(user["access"]) == ["alt"]
