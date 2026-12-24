"""Export: alles maskiert, eigenständig, öffentlich ohne Namen."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re

from helpers import edge, obj

from custom_components.hausbuch.analyse.build import lite
from custom_components.hausbuch.collect.redact import Pseudonymizer
from custom_components.hausbuch.export import (
    export_book,
    full_object,
    md_escape,
    redaction_context,
    room_names,
)
from custom_components.hausbuch.store import BookData

EVIL = "<script>alert(1)</script> [x](javascript:1) `a` | *b* \n# Titel"


def data() -> BookData:
    first = obj(
        "automation.eva_da",
        EVIL,
        summary=EVIL,
        config={"alias": EVIL, "host": "192.0.2.5", "text": "```\n</pre>"},
        steps=[
            {"phase": "trigger", "no": "1", "depth": 0, "text": EVIL, "entities": []},
            {"phase": "action", "no": "1.1", "depth": 1, "text": "Eva", "entities": []},
        ],
        reasons=[{"text": EVIL, "source": "owner", "stale": True, "date": None}],
        notes=[{"id": "1", "text": EVIL, "date": "", "hash_at_writing": "", "stale": False}],
        texts=[{"text": EVIL, "origin": "ai", "facts": ["F1"]}],
        facts={"F1": "Beleg"},
        mode_text="Läuft nur einmal",
        edges_out=[edge("automation.eva_da", "script.b", "calls")],
    )
    full = {o["id"]: o for o in (first, obj("script.b", "Zweites"))}
    chapter = {
        "id": "c",
        "title": EVIL,
        "summary": {"text": EVIL},
        "objects": list(full),
        "operation": [{"text": EVIL}],
        "limits": [EVIL],
    }
    finding = {"title": EVIL, "detail": EVIL, "check": EVIL, "certainty": "low", "ignored": False}
    book = {
        "schema": 1,
        "meta": {
            "created": "2026-01-02T03:04:05",
            "ha_version": "2026.12.3",
            "location": "Musterstadt",
            "language": "de",
            "complete": False,
            "counts": {},
        },
        "chapters": [chapter],
        "objects": {o: lite(v) for o, v in full.items()},
        "areas": [{"name": EVIL, "floor": None, "devices": 1, "objects": list(full)}],
        "integrations": [{"name": EVIL, "devices": 1, "entities": 2}],
        "findings": [finding],
        "coverage": [{"source": EVIL, "status": "partial", "detail": EVIL, "count": 0}],
        "overview": {"text": EVIL},
    }
    result = BookData(book, {}, [])
    for item in full.values():
        result.put(item)
    return result


NAMES = Pseudonymizer(["Eva"], ["Musterstadt"])


class Tags(HTMLParser):
    """Sammelt Elemente, Verweise und Kennungen."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.links: list[str] = []
        self.ids: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self.tags.append(tag)
        for name, value in attrs:
            if name in ("href", "src"):
                self.links.append(value)
            if name == "id":
                self.ids.append(value)
            assert not name.startswith("on")


def test_html_is_escaped_and_standalone() -> None:
    result = export_book(data(), "html", "owner", NAMES, "2026-01-02")
    assert result["filename"] == "hausbuch-2026-01-02.html"
    page = Tags()
    page.feed(result["content"])
    assert page.tags.count("script") == 1
    assert "alert(1)</script>" not in result["content"]
    assert "default-src 'none'" in result["content"]
    assert len(page.ids) == len(set(page.ids))
    assert {link.removeprefix("#") for link in page.links} <= set(page.ids)


def test_markdown_is_escaped() -> None:
    result = export_book(data(), "markdown", "owner", NAMES, "2026-01-02")
    outside = re.sub(r"(?ms)^(`{3,})yaml\n.*?^\1$", "", result["content"])
    assert "<script>" not in outside
    assert "[x](" not in outside
    assert not re.search(r"^# Titel", outside, re.MULTILINE)
    # Der Codeblock ist länger umrahmt als die Zeichen in seinem Inhalt.
    assert re.search(r"^`{4,}yaml$", result["content"], re.MULTILINE)


def test_markdown_line_starts() -> None:
    assert md_escape("1. Punkt") == "\\1. Punkt"
    assert md_escape(": x", start=False) == ": x"
    assert md_escape("a\n- b") == "a - b"


def test_public_has_no_names() -> None:
    for file_format in ("html", "markdown"):
        content = export_book(data(), file_format, "public", NAMES, "x")["content"]
        for value in ("Eva", "eva_da", "Musterstadt", "192.0.2.5"):
            assert value not in content
        owner = export_book(data(), file_format, "owner", NAMES, "x")["content"]
        assert "Eva" in owner
        assert "192.0.2.5" in owner


def test_full_object_has_mode_text_and_facts() -> None:
    full = full_object(data(), "automation.eva_da")
    assert full["mode_text"] == "Läuft nur einmal"
    assert full["facts"] == {"F1": "Beleg"}
    assert "alias" in full["yaml"]


def test_user_texts_are_redacted_and_rooms_replaced() -> None:
    book = data()
    secret = "WLAN-Passwort: GEHEIM1x, Türcode ist 471100"
    first = book.get("automation.eva_da")
    first["notes"][0]["text"] = first["reasons"][0]["text"] = secret
    first["source"]["file"] = "packages/kueche.yaml"
    book.put(first)
    chapter = book.book["chapters"][0]
    chapter["title"] = chapter["summary"]["text"] = secret
    chapter["limits"] = ["Das Schaubild zeigt die 15 wichtigsten von 20 Teilen."]
    book.book["areas"][0] |= {"name": "Küche", "id": "kuche"}
    book.book["orphans"] = [{"id": "x", "name_hint": "Alt", "texts": [secret]}]
    names = Pseudonymizer(["Eva"], [], room_names(book))
    for level in ("owner", "public"):
        for file_format in ("markdown", "html"):
            content = export_book(book, file_format, level, names, "x")["content"]
            assert "GEHEIM1x" not in content and "471100" not in content
            assert "Das Schaubild zeigt" not in content
            assert ("Küche" in content or "kueche" in content) is (level == "owner")
            assert "Notizen ohne Zuordnung" in content


def test_values_from_secrets_file_are_removed_from_notes(tmp_path: Path) -> None:
    (tmp_path / "secrets.yaml").write_text("x: sonderwort99\nmqtt_user: homeassistant\n")
    book = data()
    book.entities = []
    book.book["integrations"][0]["domain"] = "homeassistant"
    first = book.get("automation.eva_da")
    first["notes"][0]["text"] = "Mit sonderwort99 in homeassistant anmelden"
    book.put(first)
    context = redaction_context(book, str(tmp_path))
    content = export_book(book, "markdown", "owner", NAMES, "x", [context])["content"]
    assert "sonderwort99" not in content
    assert "homeassistant anmelden" in content


def test_access_places_only_in_the_owners_file() -> None:
    book = data()
    book.book["access"] = {
        "own": [{"id": "a", "title": "Router", "where": "Umschlag", "text": "Passwort: geheim77"}],
        "accounts": [{"name": "Alex", "owner": True, "admin": True, "active": True}],
        "services": [{"name": "MQTT", "title": "Broker", "account": "haus", "host": None}],
        "secrets": [{"name": "mqtt_pw", "file": "secrets.yaml", "line": 3, "used": []}],
        "plain": [{"name": "", "section": "", "file": "a.yaml", "line": 9, "kind": "comment"}],
    }
    for file_format in ("html", "markdown"):
        owner = export_book(book, file_format, "owner", NAMES, "x")["content"]
        assert "Umschlag" in owner and "Zeile 3" in owner and "geheim77" not in owner
        public = export_book(book, file_format, "public", NAMES, "x")["content"]
        for value in ("Umschlag", "mqtt", "secrets.yaml", "Broker", "Alex"):
            assert value not in public


def test_setup_of_integrations_only_in_the_owners_file() -> None:
    book = data()
    about = {
        "setups": [
            {
                "title": "Haus von Alex",
                "state": "loaded",
                "state_text": "läuft",
                "settings": [
                    {"name": "host", "label": "Adresse", "value": "wolke.local"},
                    {"name": "pw", "label": "Zugangswort", "value": None},
                ],
                "parts": [],
            }
        ],
        "yaml": [{"file": "a.yaml", "line": 3, "items": {"sensor": 2}}],
        "devices": [{"id": "1", "name": "Pumpe im Bad", "model": "", "area": None}],
        "devices_total": 1,
        "controls": ["switch.pumpe"],
        "controls_total": 1,
        "used_by": ["script.b"],
        "docs": "https://example.com/doc",
    }
    part = obj("integration:xy", "Xy", summary="Bindet Wolken an.", about=about)
    part["kind"] = "integration"
    app = obj("app:z", "Zett", summary="Läuft.", about={"settings": [], "used_by": []})
    app["kind"] = "app"
    for item in (part, app):
        book.put(item)
        book.book["objects"][item["id"]] = lite(item)
    book.book["apps"] = [{"id": "app:z", "name": "Zett", "running": True}]
    for file_format in ("html", "markdown"):
        owner = export_book(book, file_format, "owner", NAMES, "x")["content"]
        for value in ("Haus von Alex", "wolke.local", "wird hier nicht gezeigt", "Pumpe im Bad"):
            assert value in owner, value
        public = export_book(book, file_format, "public", NAMES, "x")["content"]
        assert "Bindet Wolken an." in public and "Zett" in public
        for value in ("Alex", "wolke", "Pumpe", "switch.pumpe"):
            assert value not in public, value
