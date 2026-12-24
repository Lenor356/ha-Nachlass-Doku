"""KI-Antworten merken, Gescheitertes erneut fragen, Abbruch."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from typing import Any

from helpers import obj, objects

from custom_components.hausbuch.collect.redact import RedactionContext
from custom_components.hausbuch.explain import ai
from custom_components.hausbuch.runner import Runner, _apply_ai, _merge_cache, changed_parts

FULL = objects("automation.a", "script.b")
BOOK: dict[str, Any] = {
    "meta": {"language": "de", "counts": {}},
    "chapters": [
        {"id": "ch-1", "objects": ["automation.a"], "suggested_by": "name", "summary": "Regel"},
        {"id": "ch-2", "objects": ["script.b"], "suggested_by": "name", "summary": "Regel"},
    ],
    "questions": [],
    "overview": "Regel",
}
TEXT = {"text": "KI", "origin": "ai", "facts": ["F1"]}
ANSWER = {"texts": [TEXT], "guess": None, "facts": {"F1": "Beleg"}}


def test_failed_chapter_and_overview_are_asked_again() -> None:
    assert changed_parts(BOOK, FULL, {}) == {"automation.a", "script.b", "ch-1", "ch-2", "overview"}
    fresh = {
        "objects": {"automation.a": ANSWER, "script.b": ANSWER},
        "chapters": {"ch-1": TEXT},
        "overview": None,
    }
    cache = _merge_cache({}, fresh, BOOK, FULL)
    assert changed_parts(BOOK, FULL, cache) == {"ch-2", "overview"}
    cache = _merge_cache(cache, {"chapters": {"ch-2": TEXT}, "overview": TEXT}, BOOK, FULL)
    assert changed_parts(BOOK, FULL, cache) == set()


def test_failed_refresh_of_the_overview_is_asked_again() -> None:
    fresh = {
        "objects": {"automation.a": ANSWER, "script.b": ANSWER},
        "chapters": {"ch-1": TEXT, "ch-2": TEXT},
        "overview": TEXT,
    }
    cache = _merge_cache({}, fresh, BOOK, FULL)
    newer = {**FULL, "script.b": obj("script.b", hash="neu")}
    assert changed_parts(BOOK, newer, cache) == {"script.b", "ch-2", "overview"}
    # Objekt und Kapitel gelingen, der Überblick nicht: Der alte Text bleibt, wird aber erneuert.
    fresh = {"objects": {"script.b": ANSWER}, "chapters": {"ch-2": TEXT}, "overview": None}
    cache = _merge_cache(cache, fresh, BOOK, newer)
    assert cache["overview"] == TEXT
    assert changed_parts(BOOK, newer, cache) == {"overview"}


def test_facts_reach_the_object() -> None:
    full = objects("automation.a", "script.b")
    book = {**BOOK, "meta": {"language": "de", "counts": {}}}
    cache = _merge_cache({}, {"objects": {"automation.a": ANSWER}}, book, full)
    _apply_ai(cache, SimpleNamespace(full=full, book=book), {}, "de")
    assert full["automation.a"]["facts"] == {"F1": "Beleg"}
    assert full["automation.a"]["texts"] == [TEXT]
    assert full["script.b"]["facts"] == {}
    assert book["overview"] == "Regel"


def test_cancel_ends_a_hanging_request(monkeypatch: Any) -> None:
    async def hang(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        await asyncio.sleep(180)
        return {}

    monkeypatch.setattr(ai, "async_enrich", hang)

    async def scenario() -> float:
        loop = asyncio.get_running_loop()
        hass = SimpleNamespace(
            loop=loop,
            async_create_background_task=lambda coro, name: loop.create_task(coro, name=name),
        )
        runner = Runner(hass, SimpleNamespace(options={}), None)  # type: ignore[arg-type]
        result = SimpleNamespace(book=BOOK, full=FULL, context=RedactionContext())
        asking = loop.create_task(runner._ask(result, "ai_task.x", set()))
        await asyncio.sleep(0.05)
        started = time.monotonic()
        runner.cancel()
        assert await asking == {}
        return time.monotonic() - started

    assert asyncio.run(scenario()) < 3
