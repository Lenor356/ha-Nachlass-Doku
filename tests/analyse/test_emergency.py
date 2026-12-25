"""Notfallseite."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from test_export import NAMES, data

from custom_components.hausbuch import edits
from custom_components.hausbuch.analyse import emergency
from custom_components.hausbuch.export import export_book
from custom_components.hausbuch.store import clean_user, empty_user

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)
SYSTEM = {
    "type": "Home Assistant OS",
    "version": "2026.12.3",
    "ip": "192.0.2.5",
    "inside": "http://192.0.2.5:8123",
    "outside": "https://haus:geheim77@haus.example/pfad?token=geheim77",
    "backup": {
        "last": NOW - timedelta(days=40),
        "agents": ["hassio.local", "wolke.abc"],
        "encrypted": True,
    },
}


def page(system: dict[str, Any], language: str = "de") -> dict[str, Any]:
    names = {"wolke": "Wolke"}
    return emergency.page(
        system, empty_user(), names=names, owners=["Alex"], now=NOW, language=language
    )


def test_page_uses_what_is_known() -> None:
    result = page(SYSTEM)
    text = " ".join(result["steps"])
    assert "http://192.0.2.5:8123" in text and "http://192.0.2.5:4357" in text
    assert "Notfallschlüssel" in text
    facts = {f["label"]: f for f in result["facts"]}
    assert facts["Letzte automatische Sicherung"]["warn"]
    assert "vor 40 Tagen" in facts["Letzte automatische Sicherung"]["text"]
    assert facts["Sicherungen liegen bei"]["text"] == "auf dem Gerät selbst, Wolke"
    assert facts["Adresse von unterwegs"]["text"] == "https://haus.example"
    assert "geheim77" not in str(result)


@pytest.mark.parametrize("language", ["de", "en"])
def test_page_without_any_facts(language: str) -> None:
    result = page({}, language)
    assert len(result["steps"]) == 4 and len(result["own"]) == len(emergency.KEYS)
    assert not any("None" in s or "{" in s for s in result["steps"])
    assert "4357" not in str(page({**SYSTEM, "type": "Home Assistant Container"}))
    none = page({"backup": {"last": None, "agents": [], "encrypted": None}}, language)
    assert any(f["warn"] for f in none["facts"])


def test_answers_are_kept_and_can_be_deleted() -> None:
    user = clean_user({"emergency": {"help": {"text": "Alex"}, "kaputt": 5}})
    assert list(user["emergency"]) == ["help"]
    book = {"meta": {"language": "de"}, "emergency": page(SYSTEM)}
    store = SimpleNamespace(book=book, refresh=lambda: None)
    edits.save_emergency(user, "first", "Heizung")(store)
    answers = {x["key"]: x["text"] for x in book["emergency"]["own"]}
    assert answers["first"] == "Heizung" and answers["help"] == "Alex"
    edits.save_emergency(user, "help", "")(store)
    assert list(user["emergency"]) == ["first"]
    with pytest.raises(edits.NotFound):
        edits.save_emergency(user, "fremd", "x")
    # Ein Buch aus einer älteren Fassung hat die Seite noch nicht.
    edits.save_emergency(user, "first", "x")(SimpleNamespace(book={}, refresh=lambda: None))


def test_only_in_the_owners_file() -> None:
    book = data()
    user = {"emergency": {"help": {"text": "Frau Muster, 0123 456"}}}
    book.book["emergency"] = page(SYSTEM) | {"own": emergency.own(user, "de")}
    for file_format in ("html", "markdown"):
        owner = export_book(book, file_format, "owner", NAMES, "x")["content"]
        assert "Frau Muster" in owner and "noch nicht ausgefüllt" in owner
        public = export_book(book, file_format, "public", NAMES, "x")["content"]
        assert "Muster, 0123" not in public and "192.0.2.5" not in public
