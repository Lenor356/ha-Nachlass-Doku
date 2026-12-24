"""Angaben des Nutzers behalten, wenn eine Automation unter neuem Schlüssel auftaucht.

Automationen in YAML ohne ``id`` haben in Home Assistant keinen festen Schlüssel: Mit dem Namen
ändert sich auch ihre Kennung. Dann entscheidet der Vergleich von Datei und Inhalt. Ist das
Ergebnis nicht eindeutig, wird nicht geraten: Die Notiz erscheint als Notiz ohne Zuordnung.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ..models import short_hash, stable_id

_NAMING = frozenset({"alias", "description", "id", "name"})


def question_id(kind: str, uid: str) -> str:
    """Feste Kennung einer Frage."""
    return stable_id("q-", kind, uid)


def describe(item: Mapping[str, Any]) -> dict[str, Any]:
    """Woran sich ein Teil ohne festen Schlüssel wiedererkennen lässt.

    ``item`` ist ein Objekt des Buchs oder ein Eintrag des Vergleichsstands.
    """
    config = item.get("config")
    config = config if isinstance(config, Mapping) else {}
    body = {k: v for k, v in config.items() if k not in _NAMING}
    acts = any(config.get(key) for key in ("actions", "action", "sequence", "entities"))
    source = item.get("source")
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "kind": item.get("kind"),
        "file": source.get("file") if isinstance(source, Mapping) else item.get("file"),
        # Ohne Aktionen gleicht ein Gerüst dem anderen, daran erkennt man nichts wieder.
        "body": short_hash(body) if acts else None,
    }


def used_uids(user: Mapping[str, Any]) -> set[str]:
    """Schlüssel, zu denen der Nutzer etwas geschrieben oder festgelegt hat."""
    used = set(user.get("notes") or ())
    used |= {a["uid"] for a in (user.get("answers") or {}).values() if a.get("uid")}
    for chapter in (user.get("chapters") or {}).values():
        used |= {*(chapter.get("add") or ()), *(chapter.get("remove") or ())}
    return used


def find_moves(
    user: Mapping[str, Any],
    baseline: Mapping[str, dict[str, Any]] | None,
    full: Mapping[str, dict[str, Any]],
) -> dict[str, str]:
    """Alter → neuer Schlüssel für umbenannte Abläufe ohne feste ``id``.

    Eine Notiz an der falschen Automation schadet mehr als eine ohne Zuordnung. Deshalb muss
    der ganze Inhalt bis auf den Namen gleich sein, es darf nur einen Kandidaten geben, und der
    darf beim letzten Lauf noch nicht da gewesen sein. Wer eine feste ``id`` hatte, behält seinen
    Schlüssel beim Umbenennen; verschwindet er, ist der Ablauf gelöscht.
    """
    if not baseline:
        return {}
    current = {obj["uid"]: obj for obj in full.values() if not obj.get("missing")}
    lost = {uid for uid in used_uids(user) if uid not in current and uid.startswith("id:")}
    if not lost:
        return {}
    about = user.get("about") or {}
    fresh: dict[tuple[Any, ...], list[str]] = {}
    for uid, obj in current.items():
        if uid not in baseline:
            item = describe(obj)
            fresh.setdefault((item["kind"], item["body"]), []).append(uid)
    found: dict[str, list[str]] = {}
    for old in sorted(lost):
        known = about.get(old) or (describe(baseline[old]) if old in baseline else None)
        if not known or not known.get("body"):
            continue
        candidates = fresh.get((known.get("kind"), known["body"])) or []
        # Gab es denselben Inhalt schon unter anderem Namen, war es eine Kopie.
        if len(candidates) == 1:
            found.setdefault(candidates[0], []).append(old)
    return {olds[0]: new for new, olds in found.items() if len(olds) == 1}


def move(user: dict[str, Any], old: str, new: str) -> None:
    """Alles, was am alten Schlüssel hängt, an den neuen hängen."""
    if notes := user["notes"].pop(old, None):
        own = user["notes"].get(new)
        if own:
            text = "\n\n".join(n["text"] for n in (*own, *notes))
            notes = [{**own[-1], "text": text}]
        user["notes"][new] = notes
    keys = {question_id(kind, old): question_id(kind, new) for kind in ("reason", "ai_guess")}
    for key, answer in list(user["answers"].items()):
        if answer.get("uid") == old:
            del user["answers"][key]
            answer = {**answer, "uid": new}
            if answer.get("via"):
                answer["via"] = keys.get(answer["via"], answer["via"])
            user["answers"].setdefault(keys.get(key, key), answer)
    for chapter_id, settings in list(user["chapters"].items()):
        lists = {k: settings[k] for k in ("add", "remove") if old in (settings.get(k) or ())}
        if lists:
            user["chapters"][chapter_id] = settings | {
                k: sorted({new if u == old else u for u in v}) for k, v in lists.items()
            }
    user["about"].pop(old, None)


def forget(user: dict[str, Any], uid: str) -> None:
    """Notizen ohne Zuordnung auf Wunsch des Nutzers löschen."""
    user["notes"].pop(uid, None)
    user["about"].pop(uid, None)
    for key, answer in list(user["answers"].items()):
        if answer.get("uid") == uid:
            del user["answers"][key]


def orphans(user: Mapping[str, Any], current: Iterable[str]) -> list[dict[str, Any]]:
    """Notizen und Antworten, zu denen es nichts mehr gibt."""
    known = set(current)
    texts: dict[str, list[str]] = {}
    for uid, notes in (user.get("notes") or {}).items():
        if uid not in known:
            texts[uid] = [str(n["text"]) for n in notes]
    for answer in (user.get("answers") or {}).values():
        uid = answer.get("uid")
        if uid and uid not in known and answer.get("text"):
            texts.setdefault(uid, []).append(str(answer["text"]))
    about = user.get("about") or {}
    result = []
    for uid, items in sorted(texts.items()):
        item = about.get(uid) or {}
        name = item.get("name") or uid.split(":", 1)[-1]
        result.append(
            {
                "id": uid,
                "name_hint": name,
                "kind": item.get("kind"),
                "file": item.get("file"),
                "texts": items,
            }
        )
    return result
