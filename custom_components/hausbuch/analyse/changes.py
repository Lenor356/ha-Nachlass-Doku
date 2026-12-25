"""Vergleich mit dem letzten vollständigen Lauf."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from .i18n import t
from .moved import describe

_MAX_DETAILS = 12
_MAX_VALUE = 200
TRACKED_KINDS = frozenset(
    {"automation", "script", "scene", "helper", "dashboard", "integration", "app"}
)


def baseline(objects: Mapping[str, dict[str, Any]], configs: Mapping[str, Any]) -> dict[str, Any]:
    """Vergleichsstand dieses Laufs, nach festem Schlüssel statt nach Entitäts-ID."""
    return {
        obj["uid"]: {
            "id": object_id,
            "name": obj["name"],
            "kind": obj["kind"],
            "hash": obj["hash"],
            "file": obj["source"].get("file"),
            # Dashboards sind groß, dort genügt der Fingerabdruck.
            "config": None if obj["kind"] == "dashboard" else configs.get(object_id),
        }
        for object_id, obj in objects.items()
        if (obj["kind"] in TRACKED_KINDS or obj.get("section")) and not obj.get("missing")
    }


def _flatten(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, Mapping):
        if not value and path:
            yield path, "{}"
        for key, item in value.items():
            yield from _flatten(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, (list, tuple)):
        if not value and path:
            yield path, "[]"
        for index, item in enumerate(value):
            yield from _flatten(item, f"{path}[{index}]")
    else:
        yield path, "" if value is None else str(value)


def _short(value: str | None) -> str | None:
    if value is None or len(value) <= _MAX_VALUE:
        return value
    return f"{value[:_MAX_VALUE]}…"


def config_details(old: Any, new: Any, language: str) -> list[dict[str, Any]]:
    """Unterschiede zweier Konfigurationen Feld für Feld."""
    before, after = dict(_flatten(old)), dict(_flatten(new))
    details = [
        {"label": path, "old": _short(before.get(path)), "new": _short(after.get(path))}
        for path in dict.fromkeys([*before, *after])
        if before.get(path) != after.get(path)
    ]
    if len(details) > _MAX_DETAILS:
        rest = len(details) - _MAX_DETAILS + 1
        details = details[: _MAX_DETAILS - 1]
        details.append({"label": t(language, "change.more"), "old": None, "new": str(rest)})
    return details


def compare(
    old: Mapping[str, dict[str, Any]] | None,
    new: Mapping[str, dict[str, Any]],
    *,
    complete: bool,
    language: str = "de",
) -> list[dict[str, Any]]:
    """Was seit dem letzten vollständigen Lauf neu, anders, weg oder umbenannt ist.

    Bei einem unvollständigen Lauf wird nichts als entfernt gemeldet, denn das Fehlen kann
    am Lesen liegen.
    """
    if not old:
        return []
    changes: list[dict[str, Any]] = []
    added = {uid for uid in new if uid not in old}
    removed = {uid for uid in old if uid not in new}
    # Objekte ohne festen Schlüssel: gleiche Konfiguration unter neuem Namen.
    renamed: dict[str, str] = {}
    by_hash: dict[tuple[str, str], list[str]] = {}
    for uid in sorted(removed):
        if old[uid]["config"]:
            by_hash.setdefault((old[uid]["kind"], old[uid]["hash"]), []).append(uid)
    for uid in sorted(added):
        candidates = by_hash.get((new[uid]["kind"], new[uid]["hash"])) or []
        if len(candidates) == 1:
            renamed[uid] = candidates.pop()
    # Ohne ``id`` ändert ein neuer Name auch den Inhalt: dann zählen Datei und übriger Inhalt.
    by_body: dict[tuple[Any, ...], list[str]] = {}
    for uid in sorted(removed - set(renamed.values())):
        item = describe(old[uid])
        if item["body"] and uid.startswith("id:"):
            by_body.setdefault((item["kind"], item["file"], item["body"]), []).append(uid)
    for uid in sorted(added - renamed.keys()):
        item = describe(new[uid])
        candidates = by_body.get((item["kind"], item["file"], item["body"])) or []
        if len(candidates) == 1:
            renamed[uid] = candidates.pop()
    added -= renamed.keys()
    removed -= set(renamed.values())

    def change(kind: str, item: Mapping[str, Any], details: list[dict[str, Any]]) -> None:
        changes.append(
            {"type": kind, "object": item["id"], "name": item["name"], "details": details}
        )

    for uid, item in new.items():
        if uid in added:
            change("added", item, [])
            continue
        before = old[renamed.get(uid, uid)]
        details: list[dict[str, Any]] = []
        # Frühere Fassungen haben Leerzeichen am Rand mitgespeichert.
        new_name = " ".join(str(item["name"]).split()) != " ".join(str(before["name"]).split())
        is_renamed = new_name or item["id"] != before["id"]
        if new_name:
            details.append(
                {"label": t(language, "change.name"), "old": before["name"], "new": item["name"]}
            )
        if item["id"] != before["id"]:
            details.append(
                {"label": t(language, "change.id"), "old": before["id"], "new": item["id"]}
            )
        differs = item["hash"] != before["hash"]
        if differs:
            details += [
                d
                for d in config_details(before["config"], item["config"], language)
                if not (is_renamed and d["label"] in ("alias", "name"))
            ]
        if item["file"] != before["file"]:
            details.append(
                {"label": t(language, "change.file"), "old": before["file"], "new": item["file"]}
            )
        if is_renamed:
            change("renamed", item, details)
        elif differs or details:
            change("changed", item, details)
    if complete:
        for uid in sorted(removed, key=lambda u: str(old[u]["name"])):
            change("removed", old[uid], [])
    order = {"added": 0, "changed": 1, "renamed": 2, "removed": 3}
    return sorted(changes, key=lambda c: (order[c["type"]], str(c["name"]).lower()))
