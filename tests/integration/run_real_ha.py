"""Startet eine echte Home-Assistant-Instanz mit der erfundenen Anlage und prüft den Ablauf.

Aufruf (mit dem Python einer Umgebung, in der homeassistant installiert ist):
    python run_real_ha.py [--folder /tmp/hb_a/run] [--port 8201] [--templates 3500] [--keep]

Prüft Einrichtung, Lauf, Blockaden der Schleife, Größe des Buchs, Bearbeiten, Export,
Neuladen, Entfernen und dass keine Geheimnisse in Speicher oder Ausgabe stehen.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

import aiohttp
from make_config import HIDDEN, make

HIDDEN_WORD = "Wort-das-keiner-sieht-81"
APP = {
    "slug": "x1_zaubertopf",
    "name": "Zaubertopf",
    "description": "Kocht von allein",
    "version": "1.0",
    "state": "started",
    "boot": "auto",
    "options": {"stufe": "hoch", "zugang": {"benutzer": "a", "passwort": HIDDEN_WORD}},
    "schema": [],
    "translations": {"de": {"configuration": {"stufe": {"name": "Kochstufe"}}}},
}

ROOT = Path(__file__).resolve().parents[2]


class Client:
    """Kleiner WebSocket-Client."""

    def __init__(self, session: aiohttp.ClientSession, base: str, token: str) -> None:
        self.session, self.base, self.token = session, base, token
        self.number = 0
        self.size = 0

    async def __aenter__(self) -> Client:
        self.ws = await self.session.ws_connect(
            f"{self.base}/api/websocket", max_msg_size=64 * 1024 * 1024
        )
        await self.ws.receive_json()
        await self.ws.send_json({"type": "auth", "access_token": self.token})
        assert (await self.ws.receive_json())["type"] == "auth_ok"
        return self

    async def __aexit__(self, *_args: object) -> None:
        await self.ws.close()

    async def call(self, command: str, *, error: bool = False, **data: Any) -> Any:
        """Befehl senden, Ergebnis zurückgeben."""
        self.number += 1
        await self.ws.send_json({"id": self.number, "type": command, **data})
        while True:
            raw = await self.ws.receive_str()
            message = json.loads(raw)
            for part in message if isinstance(message, list) else [message]:
                if part.get("id") == self.number and part["type"] == "result":
                    self.size = len(raw.encode())
                    if error:
                        assert not part["success"], part
                        return part["error"]
                    assert part["success"], part
                    return part["result"]

    async def rest(self, method: str, path: str, **data: Any) -> Any:
        """REST-Aufruf."""
        async with self.session.request(
            method,
            f"{self.base}{path}",
            json=data or None,
            headers={"Authorization": f"Bearer {self.token}"},
        ) as response:
            text = await response.text()
            assert response.status < 300, (response.status, path, text)
            return json.loads(text) if text.startswith(("{", "[")) else text


async def onboard(session: aiohttp.ClientSession, base: str) -> str:
    """Ersten Benutzer der Wegwerf-Instanz anlegen."""
    client_id = f"{base}/"
    user = {
        "client_id": client_id,
        "name": "Test",
        "username": "test",
        "password": "nur-fuer-diesen-test",
        "language": "de",
    }
    for _attempt in range(240):
        try:
            async with session.post(f"{base}/api/onboarding/users", json=user) as response:
                if response.status == 200:
                    code = (await response.json())["auth_code"]
                    break
        except aiohttp.ClientError:
            pass
        await asyncio.sleep(0.5)
    else:
        raise TimeoutError("Home Assistant antwortet nicht")
    form = {"client_id": client_id, "grant_type": "authorization_code", "code": code}
    async with session.post(f"{base}/auth/token", data=form) as response:
        return (await response.json())["access_token"]


async def wait_running(client: Client) -> None:
    """Warten, bis HA vollständig gestartet ist."""
    for _attempt in range(240):
        if (await client.call("get_config"))["state"] == "RUNNING":
            return
        await asyncio.sleep(0.5)
    raise TimeoutError("Start dauert zu lange")


async def wait_run(client: Client, before: str | None = None) -> dict[str, Any]:
    """Warten, bis der Lauf fertig ist."""
    for _attempt in range(1200):
        status = await client.call("hausbuch/status")
        if not status["running"] and status["last_run"] != before:
            return status
        assert status["running"] or not status["last_error"], status
        await asyncio.sleep(0.1)
    raise TimeoutError("Lauf wird nicht fertig")


async def setup_entry(client: Client) -> str:
    """Integration wie in der Oberfläche einrichten."""
    flow = await client.rest(
        "POST", "/api/config/config_entries/flow", handler="hausbuch", show_advanced_options=False
    )
    assert flow["type"] == "form", flow
    done = await _finish(client, flow["flow_id"])
    assert done["type"] == "create_entry", done
    return done["result"]["entry_id"]


async def _finish(client: Client, flow_id: str) -> dict[str, Any]:
    async with client.session.post(
        f"{client.base}/api/config/config_entries/flow/{flow_id}",
        json={},
        headers={"Authorization": f"Bearer {client.token}"},
    ) as response:
        return await response.json()


async def furnish(client: Client) -> None:
    """Bereiche, Kategorie und einen Helfer aus der Oberfläche anlegen."""
    area = await client.call("config/area_registry/create", name="Flur")
    for entity_id in ("light.lampe_flur", "binary_sensor.bewegung_flur"):
        await client.call(
            "config/entity_registry/update", entity_id=entity_id, area_id=area["area_id"]
        )
    category = await client.call(
        "config/category_registry/create", scope="automation", name="Klingelanlage", icon="mdi:bell"
    )
    await client.call(
        "config/entity_registry/update",
        entity_id="automation.klingel_von_aussen",
        categories={"automation": category["category_id"]},
    )
    await client.call("input_boolean/create", name="Aus der Oberfläche")
    # Helfer als Konfigurationseintrag: Seine Angaben stehen in entry.options.
    flow = await client.rest("POST", "/api/config/config_entries/flow", handler="threshold")
    path = f"/api/config/config_entries/flow/{flow['flow_id']}"
    done = await client.rest(
        "POST", path, name="Zu warm", entity_id="sensor.vorlage_3", hysteresis=0, upper=25
    )
    assert done["type"] == "create_entry", done
    flow = await client.rest("POST", "/api/config/config_entries/flow", handler="hb_neuland")
    path = f"/api/config/config_entries/flow/{flow['flow_id']}"
    done = await client.rest("POST", path, host="neuland.local", geheimwort=HIDDEN_WORD, etage=2)
    assert done["type"] == "create_entry", done
    await client.rest(
        "POST",
        "/api/config/automation/config/neuland",
        alias="Neuland am Morgen",
        triggers=[{"trigger": "time", "at": "06:00:00"}],
        actions=[
            {"action": "hb_neuland.springen"},
            {
                "action": "switch.turn_on",
                "target": {"entity_id": "switch.neuland_zentrale_neuland_pumpe"},
            },
        ],
    )
    await client.call("hb_probe/apps", apps=[APP])
    await client.call(
        "config/entity_registry/update",
        entity_id="automation.pumpe_on",
        disabled_by="user",
    )


async def check_parts(client: Client, book: dict[str, Any]) -> None:
    """Unbekannte Integration und App stehen vollständig im Buch, ohne Geheimnisse."""
    part = await client.call("hausbuch/object", object_id="integration:hb_neuland")
    about = part["about"]
    settings = {s["label"]: s["value"] for s in about["setups"][0]["settings"]}
    assert settings == {
        "Abfrage alle (Sekunden)": "45",
        "Adresse der Zentrale": "neuland.local",
        "Zugangswort": None,
        "Etage": "2",
    }, settings
    assert about["custom"] and about["version"] == "4.2.0", about
    assert about["controls"] and len(about["devices"]) == 1, about
    assert about["used_by"] == ["automation.neuland_am_morgen"], about["used_by"]
    assert about["actions"][0]["text"] == "Lässt die Zentrale springen.", about["actions"]
    assert "Bindet mehrere Geräte" in part["summary"], part["summary"]
    app = await client.call("hausbuch/object", object_id="app:x1_zaubertopf")
    values = {s["label"]: s["value"] for s in app["about"]["settings"]}
    assert values == {"Kochstufe": "hoch", "zugang": None}, values
    assert "Kocht von allein" in app["summary"], app["summary"]
    solar = book["energy"][0]["rows"][0]
    assert solar["from"]["kids"], solar  # Herkunft des Werts bis zur nächsten Entität
    assert "dashboard:energy" in book["objects"]
    assert {"template", "input_text"} <= {x["section"] for x in book["yaml"]}, book["yaml"]
    assert book["apps"] == [{"id": "app:x1_zaubertopf", "name": "Zaubertopf", "running": True}]
    check_secrets(json.dumps([part, app], ensure_ascii=False), "parts")
    for item in book["integrations"]:
        shown = await client.call("hausbuch/object", object_id=item["id"])
        assert shown["summary"] and shown["about"], item
        check_secrets(json.dumps(shown, ensure_ascii=False), item["id"])


def check_secrets(text: str, where: str) -> None:
    """Kein erfundenes Geheimnis darf auftauchen."""
    for value in (*HIDDEN, HIDDEN_WORD):
        assert value not in text, f"{value!r} steht in {where}"


async def scenario(folder: Path, port: int) -> dict[str, Any]:
    """Alle Prüfungen."""
    base = f"http://127.0.0.1:{port}"
    report: dict[str, Any] = {}
    async with aiohttp.ClientSession() as session:
        token = await onboard(session, base)
        async with Client(session, base, token) as client:
            await wait_running(client)
            await furnish(client)
            await asyncio.sleep(12)  # Helfer der Oberfläche landen verzögert auf der Platte
            await client.call("hb_probe/read", reset=True)
            await asyncio.sleep(2)
            report["idle_block_ms"] = (await client.call("hb_probe/read", reset=True))["longest_ms"]

            entry_id = await setup_entry(client)
            first = await wait_run(client)
            probe = await client.call("hb_probe/read", reset=True)
            report["first_run_block_ms"] = probe["longest_ms"]
            report["first_run_stacks"] = probe["stacks"]
            report["first_run_gc"] = probe["gc"]
            assert not probe["actions"], probe["actions"]

            started = time.perf_counter()
            book = await client.call("hausbuch/book")
            report["book_request_ms"] = round((time.perf_counter() - started) * 1000)
            report["book_bytes"] = client.size
            report["meta"] = book["meta"]
            report["objects"] = len(book["objects"])
            report["chapters"] = [
                f"{c['title']} ({c['suggested_by']}, {len(c['objects'])})" for c in book["chapters"]
            ]
            rules: dict[str, int] = {}
            for finding in book["findings"]:
                key = f"{finding['rule']}/{finding['certainty']}"
                rules[key] = rules.get(key, 0) + 1
            report["findings"] = rules
            report["coverage"] = book["coverage"]
            check_secrets(json.dumps(book, ensure_ascii=False), "book")
            check_book(book)
            await check_parts(client, book)

            for entity_id, value in (("sensor.pegel", "1"), ("sensor.pegel_2", "2")):
                item = await client.call("hausbuch/object", object_id=entity_id)
                assert item["config"]["state"] == value, item["config"]
            partly = await client.call("hausbuch/object", object_id="automation.teils")
            idle = {e["to"] for e in partly["edges_out"] if e.get("idle")}
            assert idle == {"script.thema_2_senden"}, partly["edges_out"]
            found = {(f["rule"], f["object"]) for f in book["findings"]}
            assert ("idle_input", "automation.teils") in found, found
            assert ("unknown_hub", "automation.fremde_verbindung") in found, found

            urgent = book["emergency"]
            assert any("http://" in x for x in urgent["steps"]), urgent
            assert {"Version", "Konto des Besitzers"} <= {f["label"] for f in urgent["facts"]}
            await client.call("hausbuch/emergency/save", key="help", text="Frau Muster")
            again = await client.call("hausbuch/book")
            assert "Frau Muster" in [x["text"] for x in again["emergency"]["own"]]
            await client.call("hausbuch/emergency/save", key="help", text="")
            report["emergency"] = urgent["facts"]

            bell = "automation.klingel_von_aussen"
            obj = await client.call("hausbuch/object", object_id=bell)
            assert "webhook" in obj["yaml"]
            assert any(r["source"] == "ha_note" for r in obj["reasons"]), obj["reasons"]
            chapter = next(c for c in book["chapters"] if c["title"] == "Klingelanlage")
            assert any(o["kind"] == "voice" for o in chapter["operation"]), chapter["operation"]
            package = await client.call("hausbuch/object", object_id="automation.thema_1_startet")
            assert package["source"]["file"] == "packages/thema_1.yaml", package["source"]
            assert package["source"]["line"], package["source"]
            texts = [r["text"] for r in package["reasons"]]
            assert any("kurzes Umschalten" in t for t in texts), texts
            assert not any("light.turn_on" in t for t in texts), texts
            sender = await client.call("hausbuch/object", object_id="script.thema_1_senden")
            data = sender["config"]["sequence"][1]["event_data"]
            assert data["code"] != 471199 and data["stufe"] == 1, data
            assert sender["config"]["sequence"][0]["data"]["slave"] == 1
            blueprint = await client.call("hausbuch/object", object_id="automation.meldung_0")
            assert blueprint["source"]["type"] == "blueprint", blueprint["source"]
            values = next(iter(_find(blueprint["config"], "event_data")))
            assert values["wert"] != 471199 and values["stufe"] == 1, values
            assert await client.call("hausbuch/object", object_id="x.y", error=True)

            helper = await client.call("hausbuch/object", object_id="binary_sensor.zu_warm")
            assert helper["kind"] == "helper", helper["kind"]
            assert helper["config"]["upper"] == 25, helper["config"]
            assert [e["to"] for e in helper["edges_out"]] == ["sensor.vorlage_3"]
            off = await client.call("hausbuch/object", object_id="automation.pumpe_on")
            assert off["disabled"] and off["config"] and off["source"]["line"], off

            rows = await client.call("hausbuch/entities", query="vorlage 12", limit=20)
            assert rows["total"] and len(rows["items"]) <= 20

            await client.call("hausbuch/note/save", object_id=bell, text="Bitte so lassen")
            question = next(q for q in book["questions"] if q["kind"] == "reason")
            await client.call(
                "hausbuch/question/answer",
                question_id=question["id"],
                answer="text",
                text="Wegen der Treppe",
            )
            created = await client.call(
                "hausbuch/chapter/save", title="Mein Kapitel", color="light", add=[bell]
            )
            await check_reasons(client, book)
            finding = book["findings"][0]
            await client.call("hausbuch/finding/ignore", finding_id=finding["id"], ignored=True)
            edited = await client.call("hausbuch/book")
            check_edits(edited, created["chapter_id"], bell, question, finding)

            for file_format in ("markdown", "html"):
                for level in ("owner", "public"):
                    started = time.perf_counter()
                    result = await client.call("hausbuch/export", format=file_format, level=level)
                    check_secrets(result["content"], f"{file_format}/{level}")
                    report[f"export_{file_format}_{level}"] = {
                        "bytes": len(result["content"].encode()),
                        "ms": round((time.perf_counter() - started) * 1000),
                    }
                    (folder.parent / result["filename"]).write_text(
                        result["content"], encoding="utf-8"
                    )

            # Umbenennen, zweiter Lauf, Zuordnungen bleiben.
            await client.call(
                "config/entity_registry/update",
                entity_id=bell,
                new_entity_id="automation.klingel_neu",
            )
            await client.call("hb_probe/read", reset=True)
            assert (await client.call("hausbuch/run"))["started"]
            assert (await client.call("hausbuch/run"))["reason"] == "running"
            second = await wait_run(client, first["last_run"])
            probe = await client.call("hb_probe/read", reset=True)
            report["second_run_block_ms"] = probe["longest_ms"]
            report["second_run_stacks"] = probe["stacks"]
            report["second_run_gc"] = probe["gc"]
            again = await client.call("hausbuch/book")
            report["second_run_ms"] = again["meta"]["duration_ms"]
            report["changes"] = [f"{c['type']}: {c['name']}" for c in again["changes"]]
            assert report["changes"] == ["renamed: Klingel von außen"], again["changes"]
            check_edits(again, created["chapter_id"], "automation.klingel_neu", question, finding)
            assert [c["id"] for c in again["chapters"]] == [c["id"] for c in edited["chapters"]]

            report["ai"] = await check_ai(client, entry_id, second["last_run"])
            second = await client.call("hausbuch/status")

            # Abbrechen lässt das alte Buch stehen.
            await client.call("hausbuch/run")
            await client.call("hausbuch/cancel")
            for _attempt in range(100):
                status = await client.call("hausbuch/status")
                if not status["running"]:
                    break
                await asyncio.sleep(0.1)
            assert status["last_error"] == "cancelled", status
            assert status["last_run"] == second["last_run"]

            panel = (await client.call("get_panels"))["hausbuch"]
            for _round in range(3):
                await client.rest("POST", f"/api/config/config_entries/entry/{entry_id}/reload")
                assert (await client.call("get_panels"))["hausbuch"] == panel
                status = await client.call("hausbuch/status")
                assert status["has_book"] and not status["running"], status
            for disabled_by in ("user", None):
                await client.call(
                    "config_entries/disable", entry_id=entry_id, disabled_by=disabled_by
                )
                panels = await client.call("get_panels")
                assert ("hausbuch" in panels) is (disabled_by is None)
            async with session.get(f"{base}/hausbuch_static/hausbuch-panel.js") as response:
                report["panel_file"] = response.status

            for path in (folder / ".storage").glob("hausbuch.*"):
                check_secrets(path.read_text(encoding="utf-8"), path.name)
            report["storage_bytes"] = sum(
                p.stat().st_size for p in (folder / ".storage").glob("hausbuch.*")
            )

            for _round in range(2):
                await client.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")
                assert "hausbuch" not in await client.call("get_panels")
                assert stored(folder) == ["hausbuch.user"], stored(folder)
                error = await client.call("hausbuch/status", error=True)
                assert error["code"] == "not_loaded", error
                entry_id = await setup_entry(client)
                await wait_run(client)
                # Eigene Texte sind nach dem erneuten Einrichten wieder da.
                kept = await client.call("hausbuch/object", object_id="automation.klingel_neu")
                assert kept["notes"][0]["text"] == "Bitte so lassen", kept["notes"]
                again = await client.call("hausbuch/book")
                assert again["meta"]["first_run"]
                assert "Mein Kapitel" in {c["title"] for c in again["chapters"]}
            assert (await client.call("hausbuch/userdata/delete", confirm=True))["ok"]
            await asyncio.sleep(3)
            kept = await client.call("hausbuch/object", object_id="automation.klingel_neu")
            assert not kept["notes"], kept["notes"]
            again = await client.call("hausbuch/book")
            assert "Mein Kapitel" not in {c["title"] for c in again["chapters"]}
            # Entfernen mitten im Lauf
            await client.call("hausbuch/run")
            await client.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")
            await asyncio.sleep(3)
            assert stored(folder) == ["hausbuch.user"], stored(folder)
            report["removed"] = True
    return report


async def check_reasons(client: Client, book: dict[str, Any]) -> None:
    """Gründe ändern, Konflikte erkennen, Fragen schließen und wieder öffnen."""

    async def obj() -> dict[str, Any]:
        return await client.call("hausbuch/object", object_id=target)

    async def questions(name: str) -> set[str]:
        return {q["id"] for q in (await client.call("hausbuch/book"))[name]}

    asked = [q for q in book["questions"] if q["kind"] == "reason"][-1]
    target = asked["object"]
    revision = (await client.call("hausbuch/status"))["revision"]
    save = {"type": "hausbuch/reason/save", "object_id": target}
    call = save.pop("type")
    assert (await client.call(call, **save, text="Erstens"))["ok"]
    assert (await client.call("hausbuch/status"))["revision"] > revision
    first = next(x for x in (await obj())["reasons"] if x["editable"])
    assert first["text"] == "Erstens" and asked["id"] not in await questions("questions")
    refused = await client.call(
        call, **save, reason_id=first["id"], text="Zweitens", expected="Etwas anderes"
    )
    assert refused == {"ok": False, "reason": "conflict", "current": "Erstens"}, refused
    # Zweite offene Seite schreibt ebenfalls einen neuen Grund.
    refused = await client.call(call, **save, text="Von nebenan", expected="")
    assert refused == {"ok": False, "reason": "conflict", "current": "Erstens"}, refused
    assert (await client.call(call, **save, text="Beides", expected="Erstens"))["ok"]
    own = [x["text"] for x in (await obj())["reasons"] if x["editable"]]
    assert own == ["Beides"], own
    assert (await client.call(call, **save, reason_id=first["id"], text=""))["ok"]
    assert asked["id"] in await questions("questions")
    await client.call("hausbuch/question/answer", question_id=asked["id"], answer="unknown")
    assert asked["id"] in await questions("closed_questions")
    assert (await client.call("hausbuch/question/reopen", question_id=asked["id"]))["ok"]
    assert asked["id"] in await questions("questions")
    assert asked["id"] not in await questions("closed_questions")
    refused = await client.call("hausbuch/note/save", object_id=target, text="Neu", expected="Alt")
    assert refused == {"ok": False, "reason": "conflict", "current": ""}, refused


async def check_ai(client: Client, entry_id: str, before: str) -> dict[str, Any]:
    """KI ist ab Werk aus; eingeschaltet sieht sie keine Geheimnisse und fragt nur Neues."""
    assert (await client.call("hausbuch/run", ai=True))["reason"] == "ai_disabled"
    assert not await client.call("hb_probe/prompts")
    flow = await client.rest("POST", "/api/config/config_entries/options/flow", handler=entry_id)
    done = await client.rest(
        "POST",
        f"/api/config/config_entries/options/flow/{flow['flow_id']}",
        day=2,
        time="03:15:00",
        ai_enabled=True,
        ai_entity="ai_task.fake",
        ai_level="public",
    )
    assert done["type"] == "create_entry", done
    await asyncio.sleep(1)
    status = await client.call("hausbuch/status")
    expected = {
        "enabled": True,
        "entity_id": "ai_task.fake",
        "available": True,
        "monthly": True,
        "level": "public",
    }
    assert status["ai"] == expected, status
    estimate = await client.call("hausbuch/ai_estimate")
    await client.call("hb_probe/read", reset=True)
    assert (await client.call("hausbuch/run", ai=True))["started"]
    status = await wait_run(client, before)
    probe = await client.call("hb_probe/read", reset=True)
    assert not probe["actions"], probe["actions"]
    prompts = await client.call("hb_probe/prompts")
    check_secrets("\n".join(prompts), "KI-Anfragen")
    book = await client.call("hausbuch/book")
    assert book["meta"]["ai_used"], book["meta"]
    assert "99 Euro" not in json.dumps(book, ensure_ascii=False)
    again = await client.call("hausbuch/ai_estimate")
    with_facts = None
    for object_id in book["objects"]:
        if object_id.startswith(("automation.", "script.")):
            obj = await client.call("hausbuch/object", object_id=object_id)
            if obj["facts"]:
                with_facts = obj
                break
    assert with_facts and with_facts["texts"][0]["facts"], "keine Belege"
    assert with_facts["mode_text"], with_facts["mode"]

    # Eine hängende Anfrage endet mit dem Abbruch, das Buch mit den Regeltexten bleibt.
    # Ein neues Kapitel sorgt dafür, dass es etwas zu fragen gibt.
    await client.call("hausbuch/chapter/save", title="Neu", add=["script.ablauf_30"])
    await client.call("hb_probe/hang", on=True)
    assert (await client.call("hausbuch/run", ai=True))["started"]
    for _attempt in range(200):
        if (await client.call("hausbuch/status"))["phase"] == "ai":
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError("KI-Phase nicht erreicht")
    await asyncio.sleep(1)
    status = await client.call("hausbuch/status")
    assert status["running"] and status["phase"] == "ai", status
    started = time.perf_counter()
    await client.call("hausbuch/cancel")
    while (await client.call("hausbuch/status"))["running"]:
        await asyncio.sleep(0.05)
    cancel_ms = round((time.perf_counter() - started) * 1000)
    assert cancel_ms < 5000, cancel_ms
    await client.call("hb_probe/hang", on=False)
    kept = await client.call("hausbuch/book")
    assert kept["meta"]["created"] != book["meta"]["created"]
    assert all(c["summary"] for c in kept["chapters"] if c["objects"])
    return {
        "estimate": estimate,
        "cancel_ms": cancel_ms,
        "after": again,
        "prompts": len(prompts),
        "stats": book["meta"]["ai_stats"],
        "ms": book["meta"]["duration_ms"],
        "block_ms": probe["longest_ms"],
        "gc": probe["gc"],
        "error": status["last_error"],
    }


def stored(folder: Path) -> list[str]:
    """Dateien der Integration."""
    return sorted(p.name for p in (folder / ".storage").glob("hausbuch.*"))


def _find(node: Any, key: str) -> list[Any]:
    if isinstance(node, dict):
        return ([node[key]] if key in node else []) + [
            x for v in node.values() for x in _find(v, key)
        ]
    if isinstance(node, list):
        return [x for v in node for x in _find(v, key)]
    return []


def check_book(book: dict[str, Any]) -> None:
    """Innere Stimmigkeit des Buchs."""
    objects = book["objects"]
    for chapter in book["chapters"]:
        assert all(o in objects for o in chapter["objects"]), chapter["id"]
        assert len(chapter["flow"]["nodes"]) <= 15
        ids = {n["id"] for n in chapter["flow"]["nodes"]}
        assert all(e["from"] in ids and e["to"] in ids for e in chapter["flow"]["edges"])
    for object_id, obj in objects.items():
        if obj["kind"] in ("automation", "script", "scene"):
            assert obj["chapters"], object_id
    assert all(f["object"] in objects for f in book["findings"])
    counts = book["meta"]["counts"]
    assert counts["question"] == len(book["questions"])
    unused = [f["object"] for f in book["findings"] if f["rule"] == "unused_helper"]
    assert "input_boolean.vergessen" in unused
    assert "input_number.schwelle" not in unused
    assert any(f["rule"] == "broken" for f in book["findings"])


def check_edits(
    book: dict[str, Any], chapter_id: str, member: str, question: dict[str, Any], finding: Any
) -> None:
    """Angaben des Nutzers müssen im Buch stehen."""
    chapter = next(c for c in book["chapters"] if c["id"] == chapter_id)
    assert chapter["title"] == "Mein Kapitel" and chapter["color"] == "light"
    assert member in chapter["objects"], chapter
    assert chapter_id in book["objects"][member]["chapters"]
    assert question["id"] not in {q["id"] for q in book["questions"]}
    assert next(f for f in book["findings"] if f["id"] == finding["id"])["ignored"]


def main() -> None:
    """Ordner anlegen, HA starten, prüfen, aufräumen."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=Path("/tmp/hb_a/run"))
    parser.add_argument("--port", type=int, default=8201)
    parser.add_argument("--automations", type=int, default=100)
    parser.add_argument("--scripts", type=int, default=50)
    parser.add_argument("--templates", type=int, default=3500)
    parser.add_argument("--keep", action="store_true")
    options = parser.parse_args()
    folder: Path = options.folder
    if folder.exists():
        shutil.rmtree(folder)
    make(
        folder,
        automations=options.automations,
        scripts=options.scripts,
        templates=options.templates,
        port=options.port,
    )
    target = folder / "custom_components"
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(ROOT / "custom_components" / "hausbuch", target / "hausbuch", ignore=ignore)
    for name in ("hb_probe", "hb_neuland"):
        shutil.copytree(Path(__file__).parent / name, target / name, ignore=ignore)
    log = folder.parent / "ha.log"
    with log.open("w") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "homeassistant", "-c", str(folder)],
            stdout=output,
            stderr=subprocess.STDOUT,
            cwd=folder,  # sonst gilt custom_components aus dem Startordner
        )
        try:
            report = asyncio.run(scenario(folder, options.port))
        finally:
            process.terminate()
            try:
                process.wait(60)
            except subprocess.TimeoutExpired:
                process.kill()
    lines = [x for x in log.read_text(encoding="utf-8").splitlines() if "hausbuch" in x.lower()]
    report["log"] = [x for x in lines if "not been tested" not in x][:20]
    broken = [x for x in lines if "unvollständig" in x]
    assert not broken, broken
    print(json.dumps(report, indent=1, ensure_ascii=False))
    if not options.keep:
        shutil.rmtree(folder)


if __name__ == "__main__":
    main()
