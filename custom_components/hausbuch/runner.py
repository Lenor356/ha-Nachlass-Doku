"""Steuert den Lauf: einsammeln, auswerten, auf Wunsch KI, speichern."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
import gc
import inspect
import logging
import threading
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import CoreState, callback
from homeassistant.helpers.json import json_bytes
from homeassistant.util import dt as dt_util

from . import edits
from .analyse.build import (
    Builder,
    Cancelled,
    Memory,
    Result,
    build_questions,
    closed_questions,
    make_reason,
)
from .analyse.graph import Graph
from .analyse.moved import describe, move, orphans, question_id, used_uids
from .collect import ha_internals
from .collect.redact import RedactionContext
from .collect.registries import async_snapshot, pick_language
from .const import (
    CONF_AI_ENABLED,
    CONF_AI_ENTITY,
    CONF_AI_LEVEL,
    CONF_DAY,
    CONF_LANGUAGE,
    CONF_TIME,
    DEFAULT_DAY,
    DEFAULT_TIME,
    LANGUAGE_AUTO,
    LEVEL_PUBLIC,
    VERSION,
)
from .models import short_hash, stable_id
from .store import BookData, HausbuchStore, SaveError

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
_NOTIFY_SECONDS = 0.25
_SAVE_DELAY = 30
_CANCEL_GRACE = 1.5


@contextmanager
def _light_collections() -> Iterator[None]:
    """Verhindert, dass die Auswertung eine Bereinigung des gesamten HA-Speichers auslöst.

    Viele neue Objekte lassen Python sonst alle Objekte von Home Assistant durchsehen, und
    dabei steht jeder Thread still (gemessen 0,5 s). ``freeze`` nimmt den vorhandenen Bestand
    für die Dauer des Laufs davon aus. Hat jemand anderes schon eingefroren, passiert nichts.
    """
    if gc.get_freeze_count():
        yield
        return
    gc.freeze()
    try:
        yield
    finally:
        gc.unfreeze()


class Runner:
    """Ein Exemplar je Konfigurationseintrag."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, store: HausbuchStore) -> None:
        """``data`` ist das aktuelle Buch oder ``None``."""
        self.hass = hass
        self.entry = entry
        self.store = store
        self.data: BookData | None = None
        self.running = False
        self.phase: str | None = None
        self.progress = 0.0
        self.last_error: str | None = None
        self.reread_at: datetime | None = None  # Steht fest, solange nach dem Start gewartet wird.
        # Steigt auch über Neustarts hinweg, damit eine offene Seite jede Änderung bemerkt.
        self.revision = int(time.time())
        self._again = False
        self._task: asyncio.Task[None] | None = None
        self._cancel = threading.Event()
        self._listeners: set[Callable[[dict[str, Any]], None]] = set()
        self._notified = 0.0
        self._edit_lock = asyncio.Lock()
        self._replay: list[edits.Edit] = []
        self._ai_task: asyncio.Task[dict[str, Any]] | None = None
        self._save_timer: asyncio.TimerHandle | None = None
        self._user_unsaved = False
        self.save_failed = False
        # Aus dem letzten Lauf; kennt auch Geheimnisse aus Umgebungsvariablen.
        self.context: RedactionContext | None = None

    # ---- Zustand ------------------------------------------------------------------------

    def ai_entity(self) -> str | None:
        """Gewählte KI-Entität, sonst die in HA bevorzugte, sonst die einzige."""
        if chosen := self.entry.options.get(CONF_AI_ENTITY):
            return str(chosen)
        if preferred := ha_internals.preferred_ai_entity(self.hass):
            return preferred
        available = self.hass.states.async_entity_ids("ai_task")
        return available[0] if len(available) == 1 else None

    @property
    def language(self) -> str:
        """Sprache von Buch, Oberfläche und Seitenleiste."""
        return pick_language(self.hass, str(self.entry.options.get(CONF_LANGUAGE, LANGUAGE_AUTO)))

    def status(self) -> dict[str, Any]:
        """Antwort für ``hausbuch/status`` und die Ereignisse."""
        entity_id = self.ai_entity()
        state = self.hass.states.get(entity_id) if entity_id else None
        meta = self.data.book["meta"] if self.data else {}
        return {
            "running": self.running,
            "language": self.language,
            "revision": self.revision,
            "next_run": self.next_run(dt_util.now()).isoformat(),
            "phase": self.phase,
            "progress": round(self.progress, 3),
            "last_run": meta.get("created"),
            "last_error": self.last_error,
            "ai": {
                "enabled": bool(self.entry.options.get(CONF_AI_ENABLED, False)),
                "entity_id": entity_id,
                "available": state is not None and state.state != "unavailable",
                # Der Monatslauf benutzt die KI, sobald sie eingeschaltet ist.
                "monthly": bool(self.entry.options.get(CONF_AI_ENABLED, False)),
                "level": self.entry.options.get(CONF_AI_LEVEL, LEVEL_PUBLIC),
            },
            "save_failed": self.save_failed,
            "backups": list(self.store.backups) if self.store else [],
            "has_book": self.data is not None,
            "version": VERSION,
            "reread": {"at": self.reread_at.isoformat(), "reason": reason}
            if self.reread_at and (reason := self.reread_reason())
            else None,
        }

    @callback
    def subscribe(self, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        """Bei jeder Änderung benachrichtigen."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def _notify(self, *, force: bool = True) -> None:
        now = time.monotonic()
        if not force and now - self._notified < _NOTIFY_SECONDS:
            return
        self._notified = now
        status = self.status()
        for listener in list(self._listeners):
            listener(status)

    @callback
    def _set_progress(self, phase: str, value: float) -> None:
        if self.running:
            force = phase != self.phase
            self.phase, self.progress = phase, min(max(value, 0.0), 1.0)
            self._notify(force=force)

    # ---- Zeitplan -----------------------------------------------------------------------

    def schedule(self) -> tuple[int, int, int]:
        """Tag, Stunde und Minute des Monatslaufs."""
        options = self.entry.options
        hour, minute = (int(p) for p in str(options.get(CONF_TIME, DEFAULT_TIME)).split(":")[:2])
        return min(int(options.get(CONF_DAY, DEFAULT_DAY)), 28), hour, minute

    def next_run(self, now: datetime) -> datetime:
        """Zeitpunkt des nächsten Monatslaufs."""
        day, hour, minute = self.schedule()
        due = now.replace(day=day, hour=hour, minute=minute, second=0, microsecond=0)
        if due <= now:
            year, month = (now.year, now.month + 1) if now.month < 12 else (now.year + 1, 1)
            due = due.replace(year=year, month=month)
        return due

    def speaks_other_language(self) -> bool:
        """Ob das Buch noch in der vorher eingestellten Sprache geschrieben ist."""
        return self.data is not None and self.data.book["meta"]["language"] != self.language

    def from_other_version(self) -> bool:
        """Ob eine andere Fassung des Hausbuchs das Buch geschrieben hat."""
        return self.data is not None and self.data.book["meta"].get("version") != VERSION

    def reread_reason(self) -> str | None:
        """Warum das Buch neu gelesen werden soll, obwohl der Monatslauf nicht fällig ist."""
        if self.data is None:
            return None
        if self.from_other_version():
            return "version"
        if self.speaks_other_language():
            return "language"
        return "early" if self.data.book["meta"].get("early") else None

    def is_overdue(self, now: datetime) -> bool:
        """Ob der letzte geplante Lauf ausgefallen ist, etwa weil HA aus war."""
        if self.data is None:
            return True
        day, hour, minute = self.schedule()
        due = now.replace(day=day, hour=hour, minute=minute, second=0, microsecond=0)
        if due > now:
            year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
            due = due.replace(year=year, month=month)
        last = dt_util.parse_datetime(self.data.book["meta"]["created"])
        return last is None or last < due

    # ---- Lauf ---------------------------------------------------------------------------

    @callback
    def start(self, *, ai: bool | None = None) -> str | None:
        """Lauf im Hintergrund starten. Rückgabe: Grund, falls es nicht geht."""
        if self.running:
            return "running"
        if self.hass.state is not CoreState.running:
            return "not_started"
        enabled = bool(self.entry.options.get(CONF_AI_ENABLED, False))
        if ai and not enabled:
            return "ai_disabled"
        with_ai = enabled if ai is None else ai
        self.running = True
        self.phase, self.progress, self.last_error = "collect", 0.0, None
        self._cancel.clear()
        self._replay = []
        self._notify()
        self._task = self.entry.async_create_background_task(
            self.hass, self._run(with_ai), "hausbuch run"
        )
        return None

    @callback
    def cancel(self) -> None:
        """Lauf abbrechen. Beendet auch eine KI-Anfrage, die gerade hängt."""
        self._cancel.set()
        if (task := self._ai_task) and not task.done():
            # async_enrich merkt den Abbruch selbst und liefert, was fertig ist. Reagiert es
            # nicht gleich, wird die Aufgabe abgebrochen.
            self.hass.loop.call_later(_CANCEL_GRACE, task.cancel)

    async def async_stop(self) -> None:
        """Beim Entladen: Lauf beenden und auf das Ende warten."""
        self._cancel.set()
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self.async_flush()

    async def _run(self, with_ai: bool) -> None:
        started = time.perf_counter()
        try:
            await self._run_steps(with_ai, started)
        except Cancelled:
            self.last_error = "cancelled"
        except asyncio.CancelledError:
            self._cancel.set()
            raise
        except SaveError as err:
            # Das neue Buch ist angezeigt, übersteht aber keinen Neustart.
            _LOGGER.error("Das Hausbuch konnte nicht gespeichert werden: %s", err)
            self.last_error = "save_failed"
            self.save_failed = True
        except Exception as err:
            _LOGGER.exception("Das Hausbuch konnte nicht erstellt werden")
            self.last_error = type(err).__name__
        finally:
            self.running = False
            self.phase = None
            self._replay = []
            self._notify()
        if self._again and not self._cancel.is_set():
            self._again = False
            self.start(ai=False)

    async def _run_steps(self, with_ai: bool, started: float) -> None:
        enabled = bool(self.entry.options.get(CONF_AI_ENABLED, False))
        with _light_collections():
            result = await self._build()
            if not enabled:
                await self._finish(result, started)
                return
        # Die KI braucht Minuten bis Stunden, so lange soll die Bereinigung nicht ausgesetzt sein.
        await self._ai(result, call=with_ai)
        with _light_collections():
            await self._finish(result, started)

    async def _build(self) -> Result:
        """Einsammeln und auswerten."""
        snapshot = await async_snapshot(self.hass, self.language)
        base = await self.store.async_load_baseline()
        memory = Memory(
            user=_copy(self.store.user),
            baseline=base.get("items"),
            baseline_date=base.get("date"),
            version=base.get("version"),
            chapters=self.store.memory.get("chapters") or {},
            unavailable_since=self.store.memory.get("unavailable_since") or {},
            change_log=self.store.memory.get("change_log") or [],
        )
        loop = self.hass.loop

        told = ("", 0.0)

        def progress(phase: str, value: float) -> None:
            # Jedes Wecken der Schleife kostet sie mehrere Wartezeiten auf den Interpreter.
            # Schon hier bremsen, nicht erst beim Benachrichtigen.
            nonlocal told
            now = time.monotonic()
            if phase != told[0] or now - told[1] >= _NOTIFY_SECONDS:
                told = (phase, now)
                loop.call_soon_threadsafe(self._set_progress, phase, value)

        builder = Builder(
            snapshot,
            memory,
            now=dt_util.now(),
            progress=progress,
            cancelled=self._cancel.is_set,
        )
        result = await self.hass.async_add_executor_job(builder.run)
        del builder, snapshot
        if self._cancel.is_set():
            raise Cancelled
        return result

    async def _finish(self, result: Result, started: float) -> None:
        """Buch übernehmen und speichern."""
        # Ein Abbruch während der KI verwirft das Buch nicht, die Regeltexte sind ja fertig.
        self._set_progress("save", 0.95)
        data = await self.hass.async_add_executor_job(_pack, result)
        async with self._edit_lock:
            # Änderungen, die der Nutzer während des Laufs gemacht hat, gehen nicht verloren.
            self._adopt(result)
            for edit in self._replay:
                try:
                    await self.hass.async_add_executor_job(edit, data)
                except edits.NotFound as err:
                    # Das Ziel gibt es im neuen Buch nicht mehr. Die Angabe selbst ist gesichert.
                    _LOGGER.debug("Änderung während des Laufs ohne Ziel: %s", err)
                except Exception:
                    _LOGGER.exception("Eine Änderung während des Laufs ließ sich nicht übernehmen")
            self._replay = []
            data.book["orphans"] = orphans(
                self.store.user, (obj["uid"] for obj in result.full.values())
            )
            data.book["meta"]["duration_ms"] = int((time.perf_counter() - started) * 1000)
            data.book["closed_questions"] = closed_questions(
                self.store.user,
                data.book["objects"],
                data.book["chapters"],
                data.book["meta"]["language"],
            )
            await self.hass.async_add_executor_job(data.refresh)
            self.data = data
            self.revision += 1
            self.context = result.context
            if self._user_unsaved:
                await self._save_user()
            await self.store.async_save_memory(
                {
                    "chapters": result.chapters,
                    "unavailable_since": result.unavailable_since,
                    "change_log": result.book["change_log"],
                }
            )
            # Vergleichsstand ist immer der letzte vollständige Lauf.
            if result.book["meta"]["complete"]:
                await self.store.async_save_baseline(
                    {
                        "date": result.book["meta"]["created"],
                        "version": VERSION,
                        "items": result.baseline,
                    }
                )
            await self.store.async_save_book(data)
            self.save_failed = False

    def _adopt(self, result: Result) -> None:
        """Angaben des Nutzers an neue Schlüssel hängen und Erkennungsmerkmale auffrischen."""
        user = self.store.user
        before = {key: dict(value) for key, value in user.items()}
        for old, new in result.moves.items():
            move(user, old, new)
        for old, new in result.moved_findings.items():
            if old in user["ignored"]:
                user["ignored"][new] = user["ignored"].pop(old)
        wanted = used_uids(user)
        for obj in result.full.values():
            if obj["uid"] in wanted and not obj.get("missing"):
                user["about"][obj["uid"]] = describe(obj)
        for chapter_id, settings in user["chapters"].items():
            if chapter_id in result.chapters:
                user["chapters"][chapter_id] = settings | {"known": result.chapters[chapter_id]}
        for uid in user["about"].keys() - wanted:
            del user["about"][uid]
        if user != before:
            self._user_unsaved = True

    # ---- KI -----------------------------------------------------------------------------

    async def _ai(self, result: Result, *, call: bool) -> None:
        """KI-Texte ergänzen. Scheitert das, bleibt das Buch ohne sie vollständig."""
        cache = await self.store.async_load_ai()
        if cache.get("language", self.language) != self.language:
            cache = {}  # Texte in der vorher eingestellten Sprache
        full = result.full
        changed = await self.hass.async_add_executor_job(changed_parts, result.book, full, cache)
        entity_id = self.ai_entity()
        if call and entity_id and not self._cancel.is_set():
            try:
                fresh = await self._ask(result, entity_id, changed)
                cache = await self.hass.async_add_executor_job(
                    _merge_cache, cache, fresh, result.book, full
                )
                try:
                    await self.store.async_save_ai(cache)
                except SaveError:
                    self.last_error = "save_failed"
                    self.save_failed = True
                if self._cancel.is_set():
                    self.last_error = "ai_cancelled"
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("KI-Auswertung fehlgeschlagen: %s", err)
                self.last_error = f"ai: {type(err).__name__}"
        user = self.store.user
        language = self.language
        await self.hass.async_add_executor_job(_apply_ai, cache, result, user, language)

    async def _ask(self, result: Result, entity_id: str, changed: set[str]) -> dict[str, Any]:
        from .explain import ai

        def progress(*args: Any, **_kwargs: Any) -> None:
            numbers = [a for a in args if isinstance(a, (int, float)) and not isinstance(a, bool)]
            if len(numbers) >= 2 and numbers[1]:
                share = numbers[0] / numbers[1]
            else:
                share = numbers[0] if numbers else 0
            self.hass.loop.call_soon_threadsafe(
                self._set_progress, "ai", 0.8 + 0.15 * min(max(share, 0), 1)
            )

        kwargs: dict[str, Any] = {
            "entity_id": entity_id,
            "language": result.book["meta"]["language"],
            "changed": changed,
            "progress": progress,
            "cancelled": self._cancel.is_set,
        }
        accepted = inspect.signature(ai.async_enrich).parameters
        if "level" in accepted:
            kwargs["level"] = self.entry.options.get(CONF_AI_LEVEL, LEVEL_PUBLIC)
        if "context" in accepted:
            kwargs["context"] = result.context
        self._ai_task = task = self.hass.async_create_background_task(
            ai.async_enrich(self.hass, result.book, result.full, **kwargs), "hausbuch ai"
        )
        try:
            await asyncio.wait({task})
            return {} if task.cancelled() else task.result()
        finally:
            self._ai_task = None
            task.cancel()

    async def async_estimate(self) -> dict[str, Any]:
        """Umfang einer KI-Auswertung schätzen."""
        if self.data is None:
            return {"calls": 0, "chars": 0, "tokens_estimate": 0}
        cache = await self.store.async_load_ai()
        data = self.data

        def work() -> dict[str, Any]:
            from .explain import ai

            full = {o: data.get(o) or {} for o in data.objects}
            return ai.estimate(data.book, full, changed_parts(data.book, full, cache))

        return await self.hass.async_add_executor_job(work)

    # ---- Bearbeiten ---------------------------------------------------------------------

    async def async_edit(
        self, edit: edits.Edit, *, check: Callable[[BookData], None] | None = None
    ) -> Any:
        """Änderung des Nutzers sichern und ins aktuelle Buch übernehmen.

        ``check`` darf die Änderung ablehnen, bevor etwas geschieht. Beim Übernehmen in das
        Ergebnis eines laufenden Laufs wird nicht noch einmal gefragt.
        """
        async with self._edit_lock:
            if self.data is None:
                raise edits.NotFound("book")
            if check is not None:
                check(self.data)
            answer = await self.hass.async_add_executor_job(edit, self.data)
            self.revision += 1
            if self.running:
                self._replay.append(edit)
            if self._save_timer is None:
                self._save_timer = self.hass.loop.call_later(_SAVE_DELAY, self._save_soon)
            try:
                await self._save_user()
            finally:
                self._notify()
        return answer

    async def async_delete_user_data(self) -> None:
        """Eigene Texte bewusst löschen, auch ihre Sicherungen."""
        await self.async_edit(edits.delete_user_data(self.store.user))
        await self.store.async_forget_user()
        # Kapitel und Fragen hängen von den Angaben ab: neu bauen, notfalls nach diesem Lauf.
        if self.start(ai=False) == "running":
            self._again = True

    async def _save_user(self) -> None:
        """Nutzerangaben sichern. Schlägt das fehl, bleiben sie im Speicher zum Nachholen."""
        self._user_unsaved = True
        try:
            await self.store.async_save_user()
        except SaveError:
            self.save_failed = True
            raise
        self._user_unsaved = False
        self.save_failed = False

    @callback
    def _save_soon(self) -> None:
        self.entry.async_create_background_task(self.hass, self._retry(), "hausbuch save")

    async def _retry(self) -> None:
        """Nachholen, was nicht gespeichert werden konnte, bis es gelingt."""
        await self.async_flush()
        if self.save_failed and self._save_timer is None:
            self._save_timer = self.hass.loop.call_later(_SAVE_DELAY, self._save_soon)
        self._notify()

    async def async_flush(self) -> None:
        """Bearbeitetes Buch sichern. Die Nutzerangaben selbst sind da schon gespeichert."""
        if self._save_timer is None:
            return
        self._save_timer.cancel()
        self._save_timer = None
        async with self._edit_lock:
            try:
                if self._user_unsaved:
                    await self._save_user()
                if self.data is not None:
                    await self.store.async_save_book(self.data)
                self.save_failed = False
            except SaveError as err:
                _LOGGER.error("Das Hausbuch konnte nicht gespeichert werden: %s", err)
                self.save_failed = True


def _copy(user: Mapping[str, Any]) -> dict[str, Any]:
    return {key: dict(value) for key, value in user.items()}


def _pack(result: Result) -> BookData:
    objects = {o: json_bytes(v).decode() for o, v in result.full.items()}
    return BookData(result.book, objects, result.entities)


def changed_parts(
    book: Mapping[str, Any], full: Mapping[str, Any], cache: Mapping[str, Any]
) -> set[str]:
    """Abläufe, Kapitel und Überblick, zu denen es noch keine passende KI-Antwort gibt."""
    known = cache.get("objects") or {}
    texts = cache.get("chapters") or {}
    changed = {
        chapter["id"]
        for chapter in book["chapters"]
        if (texts.get(chapter["id"]) or {}).get("hash") != _chapter_hash(chapter, full)
    }
    # Auch ein gescheiterter Überblick wird so im nächsten Lauf wieder angefragt.
    if not cache.get("overview") or cache.get("overview_hash") != _overview_hash(book, full):
        changed.add("overview")
    return changed | {
        object_id
        for object_id, obj in full.items()
        if obj["kind"] in ("automation", "script")
        and (known.get(obj["uid"]) or {}).get("hash") != obj["hash"]
    }


def _chapter_hash(chapter: Mapping[str, Any], full: Mapping[str, Any]) -> str:
    return short_hash(sorted(full[o]["hash"] for o in chapter["objects"] if o in full))


def _overview_hash(book: Mapping[str, Any], full: Mapping[str, Any]) -> str:
    return short_hash(sorted(_chapter_hash(chapter, full) for chapter in book["chapters"]))


def _merge_cache(
    cache: Mapping[str, Any],
    fresh: Mapping[str, Any],
    book: Mapping[str, Any],
    full: Mapping[str, Any],
) -> dict[str, Any]:
    objects = dict(cache.get("objects") or {})
    for object_id, answer in (fresh.get("objects") or {}).items():
        if object_id in full and isinstance(answer, Mapping):
            objects[full[object_id]["uid"]] = {
                "hash": full[object_id]["hash"],
                "texts": answer.get("texts") or [],
                "guess": answer.get("guess"),
                "facts": answer.get("facts") or {},
            }
    current = {obj["uid"] for obj in full.values()}
    chapters = dict(cache.get("chapters") or {})
    by_id = {c["id"]: c for c in book["chapters"]}
    for chapter_id, text in (fresh.get("chapters") or {}).items():
        if chapter_id in by_id and text:
            chapters[chapter_id] = {"hash": _chapter_hash(by_id[chapter_id], full), "text": text}
    return {
        "objects": {uid: v for uid, v in objects.items() if uid in current},
        "chapters": {cid: v for cid, v in chapters.items() if cid in by_id},
        "overview": fresh.get("overview") or cache.get("overview"),
        "overview_hash": _overview_hash(book, full)
        if fresh.get("overview")
        else cache.get("overview_hash"),
        "stats": fresh.get("stats"),
        "language": book["meta"]["language"],
    }


def _apply_ai(
    cache: Mapping[str, Any], result: Result, user: Mapping[str, Any], language: str | None
) -> None:
    full, book = result.full, result.book
    answers = cache.get("objects") or {}
    # Wo der Nutzer den Grund kennt oder die Vermutung verworfen hat, wird nicht mehr vermutet.
    settled = {
        a["uid"]
        for key, a in (user.get("answers") or {}).items()
        if a.get("uid") and (a.get("text") or key == question_id("ai_guess", a["uid"]))
    }
    used = False
    for obj in full.values():
        answer = answers.get(obj["uid"])
        if not answer or answer.get("hash") != obj["hash"]:
            continue
        used = True
        obj["texts"] = [*obj["texts"], *answer.get("texts", [])]
        obj["facts"] = answer.get("facts") or {}
        if (guess := answer.get("guess")) and obj["uid"] not in settled:
            obj["reasons"].append(
                make_reason(stable_id("r-", "ai_guess", guess), guess, "ai_guess")
            )
    for chapter in book["chapters"]:
        known = (cache.get("chapters") or {}).get(chapter["id"])
        if known and known.get("hash") == _chapter_hash(chapter, full):
            text = known["text"]
            if isinstance(text, Mapping) and "summary" in text:
                text = text["summary"]
            if isinstance(text, Mapping) and text.get("text"):
                chapter["summary"] = text
                used = True
    if cache.get("overview"):
        book["overview"] = cache["overview"]
        used = True
    book["meta"]["ai_used"] = used
    book["meta"]["ai_stats"] = cache.get("stats")
    graph = Graph(e for obj in full.values() for e in obj["edges_out"])
    book["questions"] = build_questions(
        full, book["chapters"], user, graph, book["meta"]["language"] or language or "de"
    )
    edits.count_questions(book)
