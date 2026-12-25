"""WebSocket-Befehle der Oberfläche, alle nur für Administratoren."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.websocket_api import ActiveConnection, messages
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from . import edits
from .analyse.chapters import COLORS
from .collect.redact import Pseudonymizer
from .const import DOMAIN, LEVEL_OWNER, LEVEL_PUBLIC
from .export import export_book, redaction_context, room_names
from .runner import Runner
from .store import BookData, SaveError

type Handler = Callable[[HomeAssistant, ActiveConnection, dict[str, Any], Runner], Awaitable[None]]
_ID = vol.All(str, vol.Length(min=1, max=500))
_TEXT = vol.All(str, vol.Length(max=edits.MAX_TEXT))
_SHORT = vol.All(str, vol.Length(max=200))


def _runner(hass: HomeAssistant) -> Runner | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    return None


def _command(schema: dict[Any, Any]) -> Callable[[Handler], Any]:
    """Befehl mit Adminprüfung, geladener Integration und einheitlichen Fehlern."""

    def decorate(function: Handler) -> Any:
        @websocket_api.websocket_command(schema)
        @websocket_api.require_admin
        @websocket_api.async_response
        @wraps(function)
        async def handler(
            hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
        ) -> None:
            if (runner := _runner(hass)) is None:
                connection.send_error(msg["id"], "not_loaded", "Hausbuch ist nicht geladen")
                return
            try:
                await function(hass, connection, msg, runner)
            except edits.NotFound as err:
                connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, f"Unbekannt: {err}")
            except edits.Conflict as err:
                connection.send_result(
                    msg["id"], {"ok": False, "reason": "conflict", "current": err.current}
                )
            except SaveError:
                # Die Eingabe bleibt im Speicher und wird erneut gesichert.
                connection.send_result(msg["id"], {"ok": False, "reason": "storage"})

        return handler

    return decorate


@_command({vol.Required("type"): f"{DOMAIN}/status"})
async def ws_status(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Zustand des Laufs."""
    connection.send_result(msg["id"], runner.status())


@_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
async def ws_subscribe(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Zustand als Ereignisse."""

    @callback
    def forward(status: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], status))

    connection.subscriptions[msg["id"]] = runner.subscribe(forward)
    connection.send_result(msg["id"])
    forward(runner.status())


@_command({vol.Required("type"): f"{DOMAIN}/run", vol.Optional("ai"): bool})
async def ws_run(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Lauf starten."""
    reason = runner.start(ai=msg.get("ai"))
    result: dict[str, Any] = {"started": reason is None}
    if reason:
        result["reason"] = reason
    connection.send_result(msg["id"], result)


@_command({vol.Required("type"): f"{DOMAIN}/cancel"})
async def ws_cancel(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Lauf abbrechen."""
    runner.cancel()
    connection.send_result(msg["id"], {})


@_command({vol.Required("type"): f"{DOMAIN}/book"})
async def ws_book(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Das ganze Buch ohne Konfigurationen."""
    if runner.data is None:
        connection.send_result(msg["id"], None)
        return
    connection.send_message(messages.construct_result_message(msg["id"], runner.data.payload))


@_command({vol.Required("type"): f"{DOMAIN}/object", vol.Required("object_id"): _ID})
async def ws_object(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Vollfassung eines Objekts samt YAML-Text."""
    if (data := runner.data) is None:
        raise edits.NotFound(msg["object_id"])

    def work() -> dict[str, Any]:
        from .export import full_object

        return full_object(data, msg["object_id"])

    connection.send_result(msg["id"], await hass.async_add_executor_job(work))


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/entities",
        vol.Optional("query", default=""): vol.All(str, vol.Length(max=200)),
        vol.Optional("area"): vol.Any(str, None),
        vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("limit", default=50): vol.All(int, vol.Range(min=1, max=200)),
    }
)
async def ws_entities(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Nachschlagewerk aller Entitäten."""
    rows = runner.data.entities if runner.data else []
    words = msg["query"].lower().split()
    area = msg.get("area")
    offset, limit = msg["offset"], msg["limit"]

    def work() -> dict[str, Any]:
        found = [
            row
            for row in rows
            if (not area or row["area"] == area)
            and all(
                word in f"{row['id']} {row['name']} {row['platform']} {row['device'] or ''}".lower()
                for word in words
            )
        ]
        return {"total": len(found), "items": found[offset : offset + limit]}

    connection.send_result(msg["id"], await hass.async_add_executor_job(work))


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/note/save",
        vol.Required("object_id"): _ID,
        vol.Required("text"): _TEXT,
        vol.Optional("expected"): vol.Any(_TEXT, None),
    }
)
async def ws_note(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Notiz speichern oder löschen."""
    user, object_id = runner.store.user, msg["object_id"]

    def check(data: BookData) -> None:
        edits.expect(msg, edits.note_text(user, data, object_id))

    await runner.async_edit(edits.save_note(user, object_id, msg["text"]), check=check)
    connection.send_result(msg["id"], {"ok": True})


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/reason/save",
        vol.Required("object_id"): _ID,
        vol.Optional("reason_id"): vol.Any(_ID, None),
        vol.Required("text"): _TEXT,
        vol.Optional("expected"): vol.Any(_TEXT, None),
    }
)
async def ws_reason(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Eigenen Grund speichern, ändern oder löschen."""
    user, object_id = runner.store.user, msg["object_id"]

    def edit(data: BookData) -> None:
        nonlocal chosen
        if chosen is None:
            chosen = edits.save_reason(user, object_id, target(data), msg["text"])
        chosen(data)

    def target(data: BookData) -> str | None:
        """Ohne Kennung, aber mit ``expected``, ist der zuletzt geschriebene Grund gemeint."""
        if msg.get("reason_id") or msg.get("expected") is None:
            return msg.get("reason_id")
        return edits.latest_reason(user, data, object_id)

    def check(data: BookData) -> None:
        # Auch bei einem neuen Grund: Zwei offene Seiten könnten gleichzeitig einen anlegen.
        edits.expect(msg, edits.reason_text(user, target(data)))

    chosen: edits.Edit | None = None
    await runner.async_edit(edit, check=check)
    connection.send_result(msg["id"], {"ok": True})


@_command({vol.Required("type"): f"{DOMAIN}/question/reopen", vol.Required("question_id"): _ID})
async def ws_reopen(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Geschlossene Frage wieder stellen."""
    await runner.async_edit(edits.reopen_question(runner.store.user, msg["question_id"]))
    connection.send_result(msg["id"], {"ok": True})


@_command({vol.Required("type"): f"{DOMAIN}/userdata/delete", vol.Required("confirm"): True})
async def ws_forget(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Alle eigenen Texte bewusst löschen."""
    await runner.async_delete_user_data()
    connection.send_result(msg["id"], {"ok": True})


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/question/answer",
        vol.Required("question_id"): _ID,
        vol.Required("answer"): vol.In(["text", "confirm", "unknown", "unimportant"]),
        vol.Optional("text"): vol.Any(_TEXT, None),
    }
)
async def ws_answer(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Frage beantworten."""
    if msg["answer"] == "text" and not (msg.get("text") or "").strip():
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Der Text fehlt")
        return
    if runner.data is None:
        raise edits.NotFound(msg["question_id"])
    edit = edits.answer_question(
        runner.store.user, runner.data, msg["question_id"], msg["answer"], msg.get("text")
    )
    await runner.async_edit(edit)
    connection.send_result(msg["id"], {"ok": True})


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/chapter/save",
        vol.Optional("chapter_id"): vol.Any(_ID, None),
        vol.Optional("title"): vol.Any(_SHORT, None),
        vol.Optional("icon"): vol.Any(
            vol.All(_SHORT, vol.Match(r"^[a-z0-9_-]+:[a-z0-9_-]+$")), None
        ),
        vol.Optional("color"): vol.Any(vol.In(list(COLORS)), None),
        vol.Optional("add"): [_ID],
        vol.Optional("remove"): [_ID],
        vol.Optional("delete"): bool,
    }
)
async def ws_chapter(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Kapitel anlegen, ändern oder löschen."""
    if not msg.get("chapter_id") and not (msg.get("title") or "").strip():
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Der Titel fehlt")
        return
    change = {k: v for k, v in msg.items() if k not in ("id", "type")}
    chapter_id = await runner.async_edit(edits.save_chapter(runner.store.user, change))
    connection.send_result(msg["id"], {"chapter_id": chapter_id})


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/finding/ignore",
        vol.Required("finding_id"): _ID,
        vol.Required("ignored"): bool,
        vol.Optional("reason"): vol.Any(_TEXT, None),
    }
)
async def ws_ignore(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Befund ausblenden."""
    edit = edits.ignore_finding(
        runner.store.user, msg["finding_id"], msg["ignored"], msg.get("reason")
    )
    await runner.async_edit(edit)
    connection.send_result(msg["id"], {"ok": True})


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/orphan/assign",
        vol.Required("orphan_id"): _ID,
        vol.Required("object_id"): _ID,
    }
)
async def ws_assign(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Notizen ohne Zuordnung an ein Objekt hängen."""
    edit = edits.resolve_orphan(runner.store.user, msg["orphan_id"], msg["object_id"])
    await runner.async_edit(edit)
    connection.send_result(msg["id"], {"ok": True})


@_command({vol.Required("type"): f"{DOMAIN}/orphan/delete", vol.Required("orphan_id"): _ID})
async def ws_drop_orphan(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Notizen ohne Zuordnung löschen."""
    await runner.async_edit(edits.resolve_orphan(runner.store.user, msg["orphan_id"], None))
    connection.send_result(msg["id"], {"ok": True})


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/access/save",
        vol.Optional("access_id"): vol.Any(_ID, None),
        vol.Required("title"): _SHORT,
        vol.Optional("where", default=""): vol.All(str, vol.Length(max=500)),
        vol.Optional("text", default=""): vol.All(str, vol.Length(max=2000)),
    }
)
async def ws_access(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Eigenen Zugang eintragen. Ein leerer Titel löscht den Eintrag."""
    entry = {name: msg[name].strip() for name in ("title", "where", "text")}
    edit = edits.save_access(
        runner.store.user, msg.get("access_id"), entry if entry["title"] else None
    )
    await runner.async_edit(edit)
    connection.send_result(msg["id"], {"ok": True})


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/emergency/save",
        vol.Required("key"): _ID,
        vol.Optional("text", default=""): vol.All(str, vol.Length(max=4000)),
    }
)
async def ws_emergency(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Antwort auf der Notfallseite speichern oder, ohne Text, löschen."""
    await runner.async_edit(
        edits.save_emergency(runner.store.user, msg["key"], msg["text"].strip())
    )
    connection.send_result(msg["id"], {"ok": True})


@_command({vol.Required("type"): f"{DOMAIN}/ai_estimate"})
async def ws_estimate(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Umfang einer KI-Auswertung."""
    connection.send_result(msg["id"], await runner.async_estimate())


@_command(
    {
        vol.Required("type"): f"{DOMAIN}/export",
        vol.Required("format"): vol.In(["markdown", "html"]),
        vol.Optional("level", default=LEVEL_OWNER): vol.In([LEVEL_OWNER, LEVEL_PUBLIC]),
    }
)
async def ws_export(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], runner: Runner
) -> None:
    """Buch als einzelne Datei."""
    if (data := runner.data) is None:
        raise edits.NotFound("book")
    people = [s.name for s in hass.states.async_all("person")]
    people += [
        user.name
        for user in await hass.auth.async_get_users()
        if user.name and not user.system_generated
    ]
    places = [*(s.name for s in hass.states.async_all("zone")), hass.config.location_name or ""]
    date = dt_util.now().date().isoformat()

    def work() -> dict[str, str]:
        names = Pseudonymizer(people, places, room_names(data))
        contexts = [redaction_context(data, hass.config.config_dir)]
        if runner.context is not None:
            contexts.append(runner.context)
        return export_book(data, msg["format"], msg["level"], names, date, contexts)

    connection.send_result(msg["id"], await hass.async_add_executor_job(work))


@callback
def async_register(hass: HomeAssistant) -> None:
    """Alle Befehle anmelden."""
    for command in (
        ws_status,
        ws_subscribe,
        ws_run,
        ws_cancel,
        ws_book,
        ws_object,
        ws_entities,
        ws_note,
        ws_answer,
        ws_chapter,
        ws_ignore,
        ws_reason,
        ws_reopen,
        ws_forget,
        ws_assign,
        ws_drop_orphan,
        ws_access,
        ws_emergency,
        ws_estimate,
        ws_export,
    ):
        websocket_api.async_register_command(hass, command)
