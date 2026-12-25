"""Gespeicherte Daten unter ``.storage/hausbuch.*``.

Zwei Dinge erledigt der ``Store`` von HA nicht: Er meldet Schreibfehler nur im Protokoll, und
eine Datei aus einer neueren Version bricht die Einrichtung ab. Beides fängt dieses Modul ab.
Was sich nicht lesen lässt, wird vor dem Überschreiben als ``hausbuch.<name>.backup…`` gesichert.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import shutil
from typing import TYPE_CHECKING, Any

from homeassistant.core import CoreState
from homeassistant.helpers.json import json_bytes
from homeassistant.helpers.storage import STORAGE_DIR, Store
from homeassistant.util.json import json_loads

from .const import DOMAIN, SCHEMA_VERSION

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
_VERSION = 1
# Kleine Teile, damit das Lesen und Schreiben HA nie lange aufhält.
_SHARD_BYTES = 700_000


class SaveError(Exception):
    """Eine Datei ließ sich nicht schreiben, zum Beispiel weil die Platte voll ist."""


def empty_user() -> dict[str, Any]:
    """Leere Nutzerangaben. Schlüssel sind ``uid``, nicht die Entitäts-ID.

    ``about`` hält zu jedem Schlüssel fest, woran sich das Teil nach dem Umbenennen erkennen
    lässt (siehe ``analyse/moved.py``).
    """
    return {
        "notes": {},
        "answers": {},
        "chapters": {},
        "ignored": {},
        "about": {},
        "access": {},
        "emergency": {},
    }


# ---- Prüfen beim Laden ----------------------------------------------------------------------


def _dicts(value: Any, *required: str) -> dict[str, dict[str, Any]]:
    """Nur Einträge, die ein Wörterbuch mit den nötigen Feldern sind."""
    if not isinstance(value, Mapping):
        return {}
    return {
        str(key): dict(item)
        for key, item in value.items()
        if isinstance(item, Mapping) and all(name in item for name in required)
    }


def clean_user(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Brauchbare Nutzerangaben aus einer womöglich beschädigten oder neueren Datei."""
    user = empty_user()
    notes = raw.get("notes")
    for uid, items in notes.items() if isinstance(notes, Mapping) else ():
        kept = [
            {"id": "", "date": "", "hash": "", **note}
            for note in (items if isinstance(items, list) else ())
            if isinstance(note, Mapping) and isinstance(note.get("text"), str)
        ]
        if kept:
            user["notes"][str(uid)] = kept
    user["answers"] = {
        key: {"date": "", **answer}
        for key, answer in _dicts(raw.get("answers"), "answer").items()
        if isinstance(answer.get("uid", ""), str)
    }
    for chapter_id, settings in _dicts(raw.get("chapters")).items():
        for key in ("add", "remove"):
            if key in settings and not isinstance(settings[key], list):
                settings[key] = []
            elif key in settings:
                settings[key] = [x for x in settings[key] if isinstance(x, str)]
        user["chapters"][chapter_id] = settings
    user["ignored"] = _dicts(raw.get("ignored"))
    user["about"] = _dicts(raw.get("about"))
    user["access"] = {
        key: {name: str(item.get(name) or "") for name in ("title", "where", "text", "date")}
        for key, item in _dicts(raw.get("access"), "title").items()
    }
    user["emergency"] = {
        key: {"text": str(item["text"]), "date": str(item.get("date") or "")}
        for key, item in _dicts(raw.get("emergency"), "text").items()
    }
    return user


def _clean_memory(raw: Mapping[str, Any]) -> dict[str, Any]:
    since, log = raw.get("unavailable_since"), raw.get("change_log")
    return {
        "chapters": _dicts(raw.get("chapters"), "key", "title"),
        "unavailable_since": {str(k): v for k, v in since.items() if isinstance(v, str)}
        if isinstance(since, Mapping)
        else {},
        "change_log": [e for e in log if isinstance(e, Mapping) and "changes" in e]
        if isinstance(log, list)
        else [],
    }


def _clean_baseline(raw: Mapping[str, Any]) -> dict[str, Any]:
    items = _dicts(raw.get("items"), "id", "name", "kind", "hash")
    for item in items.values():
        item.setdefault("file", None)
        item.setdefault("config", None)
    # Ein halber Vergleichsstand würde alles Fehlende als „neu“ melden.
    whole = isinstance(raw.get("items"), Mapping) and len(items) == len(raw["items"])
    kept = {k: v for k, v in raw.items() if k in ("date", "version")}
    return {"date": None, **kept, "items": items} if whole else {}


def _clean_ai(raw: Mapping[str, Any]) -> dict[str, Any]:
    result = {k: v for k, v in raw.items() if k not in ("objects", "chapters")}
    return result | {"objects": _dicts(raw.get("objects")), "chapters": _dicts(raw.get("chapters"))}


def _usable_book(raw: Mapping[str, Any]) -> dict[str, Any] | None:
    """Das Buch ist jederzeit neu erstellbar: lieber keines als ein halbes."""
    book, entities = raw.get("book"), raw.get("entities")
    if not isinstance(book, Mapping) or not isinstance(entities, list):
        return None
    meta = book.get("meta")
    if book.get("schema") != SCHEMA_VERSION or not isinstance(meta, Mapping):
        return None
    if not {"created", "language", "counts"} <= meta.keys():
        return None
    lists = ("chapters", "areas", "integrations", "findings", "questions", "coverage")
    lists += ("closed_questions", "orphans")
    if not isinstance(book.get("objects"), Mapping) or not all(
        isinstance(book.get(name), list) for name in lists
    ):
        return None
    return dict(raw)


def _size(value: Any) -> int:
    """Zahl der Einträge auf den oberen zwei Ebenen, um Verluste beim Prüfen zu bemerken."""
    if not isinstance(value, Mapping):
        return 0
    return sum(len(v) if isinstance(v, (Mapping, list)) else 1 for v in value.values())


def _back_up(path: str) -> str | None:
    """Datei sichern. Rückgabe: Name der Sicherung oder ``None``, wenn das nicht ging."""
    source = Path(path)
    try:
        content = source.read_bytes()
        for number in range(1, 100):
            target = source.with_name(f"{source.name}.backup{number}")
            if not target.exists():
                shutil.copy2(source, target)
                return target.name
            if target.read_bytes() == content:
                return target.name
    except OSError:
        return None
    return None


def _set_aside(path: str) -> list[str]:
    """Von HA als beschädigt umbenannte Fassungen einer Datei, die es jetzt nicht mehr gibt."""
    source = Path(path)
    if source.exists():
        return []
    return sorted(p.name for p in source.parent.glob(f"{source.name}.corrupt.*"))


def _read_raw(path: str) -> dict[str, Any] | None:
    """Inhalt unabhängig von der Versionsnummer."""
    try:
        data = json.loads(Path(path).read_bytes())["data"]
    except OSError, ValueError, KeyError, TypeError:
        return None
    return data if isinstance(data, dict) else None


def _fingerprint(path: str) -> tuple[int, int, int] | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


@dataclass
class BookData:
    """Das fertige Buch im Arbeitsspeicher.

    Die Vollfassungen liegen als JSON-Text vor: Das spart Speicher, und die Müllabfuhr von
    Python muss keine Hunderttausende Kleinstobjekte durchsehen.
    """

    book: dict[str, Any]
    objects: dict[str, str]
    entities: list[dict[str, Any]]
    payload: bytes = b""
    names: dict[str, str] = field(default_factory=dict)

    def refresh(self) -> None:
        """Antwort für ``hausbuch/book`` vorbereiten (im Executor)."""
        self.payload = json_bytes(self.book)

    def get(self, object_id: str) -> dict[str, Any] | None:
        """Vollfassung eines Objekts."""
        raw = self.objects.get(object_id)
        return json_loads(raw) if raw is not None else None  # type: ignore[return-value]

    def put(self, obj: Mapping[str, Any]) -> None:
        """Vollfassung ersetzen."""
        self.objects[obj["id"]] = json_bytes(obj).decode()


class HausbuchStore:
    """Bündelt alle Dateien der Integration."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Nur vorbereiten, gelesen wird in den Methoden."""
        self.hass = hass
        self._user = self._store("user")
        self._memory = self._store("memory")
        self._baseline = self._store("baseline")
        self._book = self._store("book")
        self._ai = self._store("ai")
        self.user: dict[str, Any] = empty_user()
        self.memory: dict[str, Any] = {}
        self.backups: list[str] = []
        self._locked: set[str] = set()

    def _store(self, name: str) -> Store[dict[str, Any]]:
        return Store(
            self.hass,
            _VERSION,
            f"{DOMAIN}.{name}",
            private=True,
            atomic_writes=True,
            serialize_in_event_loop=False,
        )

    async def _load(
        self, store: Store[dict[str, Any]], clean: Callable[[Any], dict[str, Any] | None]
    ) -> dict[str, Any] | None:
        """Datei lesen und prüfen. Unlesbares wird gesichert, nie einfach überschrieben."""
        reason = ""
        try:
            raw = await store.async_load()
        except Exception as err:  # noqa: BLE001 - höhere Version, fehlende Felder, Lesefehler
            reason = type(err).__name__
            raw = await self.hass.async_add_executor_job(_read_raw, store.path)
        if raw is None and not reason:
            # HA legt eine beschädigte Datei selbst beiseite. Auch darauf hinweisen.
            self.backups += await self.hass.async_add_executor_job(_set_aside, store.path)
            return None
        cleaned = clean(raw) if isinstance(raw, Mapping) else None
        if not reason and cleaned is not None and _size(cleaned) >= _size(raw):
            return cleaned
        backup = await self.hass.async_add_executor_job(_back_up, store.path)
        _LOGGER.warning(
            "%s ist unvollständig oder stammt aus einer anderen Version (%s), Sicherung: %s",
            store.key,
            reason or "Inhalt",
            backup or "nicht möglich",
        )
        if backup:
            self.backups.append(backup)
        elif await self.hass.async_add_executor_job(_fingerprint, store.path):
            # Ohne Sicherung nicht überschreiben.
            self._locked.add(store.key)
        return cleaned

    async def _save(self, store: Store[dict[str, Any]], data: dict[str, Any]) -> None:
        """Schreiben und nachsehen, ob es geklappt hat. ``Store`` verschluckt Fehler."""
        if store.key in self._locked:
            raise SaveError(store.key)
        executor = self.hass.async_add_executor_job
        before = await executor(_fingerprint, store.path)
        await store.async_save(data)
        if self.hass.state is CoreState.stopping:
            return  # HA schreibt gesammelt am Ende
        # Geschrieben wird immer in eine neue Datei, die Kennung ändert sich also.
        after = await executor(_fingerprint, store.path)
        if after is None or after == before:
            raise SaveError(store.key)

    async def async_load(self) -> BookData | None:
        """Nutzerangaben und das letzte Buch laden."""
        self.user = await self._load(self._user, clean_user) or empty_user()
        self.memory = await self._load(self._memory, _clean_memory) or {}
        stored = await self._load(self._book, _usable_book)
        if not stored:
            return None
        objects: dict[str, str] = {}
        shards = stored.get("shards")
        broken = not isinstance(shards, int)
        for number in range(0 if broken else shards):
            shard = await self._load(self._store(f"objects_{number}"), dict)
            if shard is None or not isinstance(shard.get("objects"), Mapping):
                _LOGGER.warning(
                    "Teil %s des Hausbuchs fehlt, ein neuer Lauf stellt ihn her", number
                )
                broken = True
                continue
            objects |= shard["objects"]
        data = BookData(stored["book"], objects, stored["entities"])
        if broken:
            data.book["meta"]["early"] = True  # Der Runner liest dann von selbst neu.
        await self.hass.async_add_executor_job(data.refresh)
        return data

    async def async_load_baseline(self) -> dict[str, Any]:
        """Vergleichsstand, wird nur während eines Laufs gebraucht."""
        return await self._load(self._baseline, _clean_baseline) or {}

    async def async_load_ai(self) -> dict[str, Any]:
        """Frühere KI-Antworten."""
        return await self._load(self._ai, _clean_ai) or {}

    async def async_save_user(self) -> None:
        """Nutzerangaben sofort sichern."""
        # Kopie, weil im Executor geschrieben wird, während der Nutzer weitermachen kann.
        user = {key: dict(value) for key, value in self.user.items()}
        await self._save(self._user, user)

    async def async_save_memory(self, memory: dict[str, Any]) -> None:
        """Kapitelzuordnung und Zeitpunkte sichern."""
        self.memory = memory
        await self._save(self._memory, memory)

    async def async_save_baseline(self, baseline: dict[str, Any]) -> None:
        """Vergleichsstand sichern."""
        await self._save(self._baseline, baseline)

    async def async_save_ai(self, data: dict[str, Any]) -> None:
        """KI-Antworten sichern."""
        await self._save(self._ai, data)

    async def async_save_book(self, data: BookData) -> None:
        """Buch und Vollfassungen in Teilen sichern."""
        shards: list[dict[str, str]] = [{}]
        size = 0
        for object_id, raw in data.objects.items():
            if size > _SHARD_BYTES:
                shards.append({})
                size = 0
            shards[-1][object_id] = raw
            size += len(raw)
        for number, shard in enumerate(shards):
            await self._save(self._store(f"objects_{number}"), {"objects": shard})
        await self._save(
            self._book, {"book": data.book, "entities": data.entities, "shards": len(shards)}
        )
        await self._remove(lambda name: _shard_number(name) >= len(shards))

    async def _remove(self, wanted: Any) -> None:
        folder = Path(self.hass.config.path(STORAGE_DIR))
        names = await self.hass.async_add_executor_job(
            lambda: [p.name for p in folder.glob(f"{DOMAIN}.*") if p.is_file()]
        )
        for name in names:
            if wanted(name):
                await Store(self.hass, _VERSION, name).async_remove()

    async def async_remove(self) -> None:
        """Buch und Verlauf löschen. Was der Nutzer geschrieben hat, bleibt für später liegen."""
        await self._remove(lambda name: not name.startswith(self._user.key))

    async def async_forget_user(self) -> None:
        """Auch die Sicherungen eigener Texte löschen."""
        await self._remove(lambda name: name.startswith(f"{self._user.key}."))
        self.backups = [b for b in self.backups if not b.startswith(self._user.key)]


def _shard_number(name: str) -> int:
    prefix = f"{DOMAIN}.objects_"
    number = name.removeprefix(prefix)
    return int(number) if name.startswith(prefix) and number.isdigit() else -1
