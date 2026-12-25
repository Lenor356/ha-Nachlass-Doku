"""Änderungen des Nutzers: Notizen, Antworten, Kapitel, ausgeblendete Befunde.

Jede Änderung ist eine Funktion auf dem Buch. So lässt sie sich sofort anwenden und, falls
gerade ein Lauf arbeitet, auf dessen Ergebnis noch einmal.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any
import uuid

from homeassistant.util import dt as dt_util

from .analyse import build, chapters as chapter_rules, emergency, moved
from .analyse.graph import Graph
from .store import BookData

type Edit = Callable[[BookData], Any]
MAX_TEXT = 10_000


class NotFound(Exception):
    """Das angesprochene Objekt gibt es nicht."""


class Conflict(Exception):
    """Der gespeicherte Text ist nicht der, den die Oberfläche zuletzt gesehen hat."""

    def __init__(self, current: str) -> None:
        """``current`` ist der gespeicherte Text."""
        super().__init__("conflict")
        self.current = current


def expect(message: Mapping[str, Any], current: str) -> None:
    """Prüfen, ob inzwischen jemand anderes geschrieben hat. Ohne ``expected`` keine Prüfung."""
    expected = message.get("expected")
    if expected is not None and expected.strip() != current.strip():
        raise Conflict(current)


def count_questions(book: dict[str, Any]) -> None:
    """Zähler nach einer Änderung der Fragen angleichen."""
    book["meta"]["counts"]["question"] = len(book["questions"])
    asked = {q["object"] for q in book["questions"]}
    for chapter in book["chapters"]:
        chapter["open_questions"] = sum(1 for o in chapter["objects"] if o in asked)


def _object(data: BookData, object_id: str) -> dict[str, Any]:
    obj = data.get(object_id)
    if obj is None:
        raise NotFound(object_id)
    return obj


def _refresh_object(data: BookData, obj: dict[str, Any], user: dict[str, Any]) -> None:
    """Notizen, Gründe und offene Fragen eines Objekts neu einsetzen."""
    object_id = obj["id"]
    build.apply_user_texts({object_id: obj}, user)
    data.put(obj)
    book = data.book
    language = book["meta"]["language"]
    others = [q for q in book["questions"] if q["object"] != object_id]
    mine = build.build_questions({object_id: obj}, [], user, Graph(), language)
    position = next((i for i, q in enumerate(book["questions"]) if q["object"] == object_id), 0)
    others[position:position] = mine
    book["questions"] = others
    _refresh_closed(book, user)
    count_questions(book)
    data.refresh()


def _refresh_closed(book: dict[str, Any], user: dict[str, Any]) -> None:
    book["closed_questions"] = build.closed_questions(
        user, book["objects"], book["chapters"], book["meta"]["language"]
    )


def save_note(user: dict[str, Any], object_id: str, text: str) -> Edit:
    """Notiz schreiben, ein leerer Text löscht sie."""
    identifier = uuid.uuid4().hex[:12]
    date = dt_util.now().isoformat()

    def edit(data: BookData) -> None:
        obj = _object(data, object_id)
        if text.strip():
            user["notes"][obj["uid"]] = [
                {"id": identifier, "text": text.strip(), "date": date, "hash": obj["hash"]}
            ]
            user["about"][obj["uid"]] = moved.describe(obj)
        else:
            user["notes"].pop(obj["uid"], None)
        _refresh_object(data, obj, user)

    return edit


def note_text(user: dict[str, Any], data: BookData, object_id: str) -> str:
    """Zurzeit gespeicherte Notiz."""
    notes = user["notes"].get(_object(data, object_id)["uid"]) or ()
    return "\n\n".join(n["text"] for n in notes)


def reason_text(user: dict[str, Any], reason_id: str | None) -> str:
    """Zurzeit gespeicherter Grund, leer bei einem neuen."""
    return str((user["answers"].get(reason_id or "") or {}).get("text") or "")


def _drop_guess(obj: dict[str, Any]) -> str | None:
    """Vermutung der KI entfernen und zurückgeben, um sie wiederherstellen zu können."""
    guess = next((r["text"] for r in obj["reasons"] if r["source"] == "ai_guess"), None)
    obj["reasons"] = [r for r in obj["reasons"] if r["source"] != "ai_guess"]
    return guess


def _reopen(user: dict[str, Any], obj: dict[str, Any], question_id: str) -> None:
    """Antwort vergessen, samt dem, was sie nebenbei geschlossen hat."""
    answer = user["answers"].pop(question_id, None) or {}
    for key, other in list(user["answers"].items()):
        if other.get("via") == question_id:
            del user["answers"][key]
    if (guess := answer.get("guess")) and not any(
        r["source"] == "ai_guess" for r in obj["reasons"]
    ):
        obj["reasons"].append(
            build.make_reason(build.stable_id("r-", "ai_guess", guess), guess, "ai_guess")
        )


def answer_question(
    user: dict[str, Any], data: BookData, question_id: str, answer: str, text: str | None
) -> Edit:
    """Antwort auf eine Frage. Beantwortete Fragen kommen nicht wieder."""
    question = next((q for q in data.book["questions"] if q["id"] == question_id), None)
    if question is None:
        raise NotFound(question_id)
    if answer == "confirm":
        text = question["guess"]
    date = dt_util.now().isoformat()
    if question["kind"] == "chapter":
        rename = (
            save_chapter(user, {"chapter_id": question["object"], "title": text})
            if answer == "text" and text
            else None
        )

        def edit_chapter(current: BookData) -> None:
            user["answers"][question_id] = {"answer": answer, "date": date}
            book = current.book
            book["questions"] = [q for q in book["questions"] if q["id"] != question_id]
            _refresh_closed(book, user)
            count_questions(book)
            if rename:
                rename(current)
            current.refresh()

        return edit_chapter

    def edit(current: BookData) -> None:
        obj = _object(current, question["object"])
        guess = _drop_guess(obj) if question["kind"] == "ai_guess" or text else None
        user["answers"][question_id] = {
            "answer": answer,
            "text": (text or "").strip() or None,
            "uid": obj["uid"],
            "hash": obj["hash"],
            "date": date,
            "guess": guess or question["guess"],
        }
        user["about"][obj["uid"]] = moved.describe(obj)
        if question["kind"] == "ai_guess" and answer not in ("text", "confirm"):
            # Vermutung verworfen: nicht weiter anzeigen, und auch nicht neu fragen.
            user["answers"].setdefault(
                build.question_id("reason", obj["uid"]),
                {"answer": answer, "uid": obj["uid"], "date": date, "via": question_id},
            )
        _refresh_object(current, obj, user)

    return edit


def latest_reason(user: dict[str, Any], data: BookData, object_id: str) -> str | None:
    """Kennung des zuletzt geschriebenen eigenen Grundes."""
    uid = _object(data, object_id)["uid"]
    own = [
        (a["date"], k) for k, a in user["answers"].items() if a.get("uid") == uid and a.get("text")
    ]
    return max(own)[1] if own else None


def save_reason(user: dict[str, Any], object_id: str, reason_id: str | None, text: str) -> Edit:
    """Eigenen Grund schreiben, ändern oder (leerer Text) löschen.

    Gründe und Antworten auf Fragen sind dasselbe: Wird die Antwort gelöscht, ist die Frage
    wieder offen.
    """
    chosen = reason_id
    date = dt_util.now().isoformat()
    fresh = f"r-own-{uuid.uuid4().hex[:12]}"
    text = text.strip()

    def edit(data: BookData) -> None:
        nonlocal chosen
        obj = _object(data, object_id)
        uid = obj["uid"]
        key = chosen
        if key in user["answers"] and user["answers"][key].get("uid") != uid:
            raise NotFound(key)
        if not text:
            # Beim Übernehmen in ein neues Buch kann der Grund schon gelöscht sein.
            if key in user["answers"]:
                _reopen(user, obj, key)
        else:
            if key is None:
                asked = build.question_id("reason", uid)
                taken = (user["answers"].get(asked) or {}).get("text")
                # Merken: Beim Übernehmen in ein neues Buch darf kein zweiter Grund entstehen.
                key = chosen = fresh if taken else asked
            old = user["answers"].get(key) or {}
            guess = _drop_guess(obj) or old.get("guess")
            user["answers"][key] = {
                "answer": "text",
                "text": text,
                "uid": uid,
                "hash": obj["hash"],
                "date": date,
                "guess": guess,
            }
            user["about"][uid] = moved.describe(obj)
        _refresh_object(data, obj, user)

    return edit


def reopen_question(user: dict[str, Any], question_id: str) -> Edit:
    """Eine mit „weiß nicht“ oder „unwichtig“ geschlossene Frage wieder stellen."""

    def edit(data: BookData) -> None:
        book = data.book
        closed = next((q for q in book["closed_questions"] if q["id"] == question_id), None)
        if closed is None:
            raise NotFound(question_id)
        if closed["kind"] == "chapter":
            user["answers"].pop(question_id, None)
            book["questions"].append({k: v for k, v in closed.items() if k != "answer"})
            _refresh_closed(book, user)
            count_questions(book)
            data.refresh()
            return
        obj = _object(data, closed["object"])
        _reopen(user, obj, question_id)
        _refresh_object(data, obj, user)

    return edit


def save_access(user: dict[str, Any], key: str | None, entry: Mapping[str, str] | None) -> Edit:
    """Eigenen Eintrag auf der Seite „Zugänge“ anlegen, ändern oder, ohne Inhalt, löschen."""
    items = user.setdefault("access", {})
    if key is not None and key not in items:
        raise NotFound(key)
    key = key or f"a{uuid.uuid4().hex[:12]}"

    def edit(data: BookData) -> str:
        if entry is None:
            items.pop(key, None)
        else:
            items[key] = {**entry, "date": dt_util.now().isoformat()}
        data.book.setdefault("access", {})["own"] = build.own_access(user)
        data.refresh()
        return key

    return edit


def save_emergency(user: dict[str, Any], key: str, text: str) -> Edit:
    """Antwort auf der Notfallseite. Ein leerer Text löscht sie."""
    if key not in emergency.KEYS:
        raise NotFound(key)

    def edit(data: BookData) -> None:
        answers = user.setdefault("emergency", {})
        if text:
            answers[key] = {"text": text, "date": dt_util.now().isoformat()}
        else:
            answers.pop(key, None)
        _refresh_emergency(data.book, user)
        data.refresh()

    return edit


def _refresh_emergency(book: dict[str, Any], user: Mapping[str, Any]) -> None:
    if page := book.get("emergency"):
        page["own"] = emergency.own(user, book["meta"]["language"])


def delete_user_data(user: dict[str, Any]) -> Edit:
    """Alles vergessen, was der Nutzer geschrieben hat. Kapitel baut der nächste Lauf neu."""

    def edit(data: BookData) -> None:
        for section in user.values():
            section.clear()
        for object_id in list(data.objects):
            obj = data.get(object_id)
            if obj and (obj["notes"] or any(r["source"] == "owner" for r in obj["reasons"])):
                build.apply_user_texts({object_id: obj}, user)
                data.put(obj)
        book = data.book
        for finding in book["findings"]:
            finding["ignored"] = False
        book["meta"]["counts"]["finding"] = len(book["findings"])
        book["orphans"] = []
        book.setdefault("access", {})["own"] = []
        _refresh_emergency(book, user)
        book["closed_questions"] = []
        data.refresh()

    return edit


def resolve_orphan(user: dict[str, Any], uid: str, object_id: str | None) -> Edit:
    """Notizen ohne Zuordnung an ein Objekt hängen oder, ohne Objekt, löschen."""

    def edit(data: BookData) -> None:
        book = data.book
        if not any(o["id"] == uid for o in book.get("orphans") or ()):
            raise NotFound(uid)
        if object_id is None:
            moved.forget(user, uid)
        else:
            obj = _object(data, object_id)
            moved.move(user, uid, obj["uid"])
            user["about"][obj["uid"]] = moved.describe(obj)
            _refresh_object(data, obj, user)
        book["orphans"] = [o for o in book["orphans"] if o["id"] != uid]
        data.refresh()

    return edit


def ignore_finding(
    user: dict[str, Any], finding_id: str, ignored: bool, reason: str | None
) -> Edit:
    """Befund ausblenden oder wieder zeigen."""
    date = dt_util.now().isoformat()

    def edit(data: BookData) -> None:
        finding = next((f for f in data.book["findings"] if f["id"] == finding_id), None)
        if finding is None:
            raise NotFound(finding_id)
        if ignored:
            user["ignored"][finding_id] = {"reason": reason, "date": date}
        else:
            user["ignored"].pop(finding_id, None)
        finding["ignored"] = ignored
        data.book["meta"]["counts"]["finding"] = sum(
            1 for f in data.book["findings"] if not f["ignored"]
        )
        data.refresh()

    return edit


def save_chapter(user: dict[str, Any], change: dict[str, Any]) -> Edit:
    """Kapitel anlegen, umbenennen, befüllen oder löschen. Liefert die Kapitel-ID."""
    created = change.get("chapter_id") or f"ch-own-{uuid.uuid4().hex[:8]}"

    def edit(data: BookData) -> str:
        book = data.book
        chapter = next((c for c in book["chapters"] if c["id"] == created), None)
        if chapter is None:
            if change.get("chapter_id"):
                raise NotFound(created)
            chapter = {"id": created, "title": created, "suggested_by": "owner", "objects": []}
            book["chapters"].append(chapter)
        # Kopien, damit ein gleichzeitiges Speichern nie eine halbe Änderung sieht.
        settings = dict(user["chapters"].get(created) or {})
        if chapter["suggested_by"] == "owner" and not change.get("chapter_id"):
            settings["own"] = True
        for key in ("title", "icon", "color"):
            if change.get(key):
                settings[key] = chapter[key] = change[key]
        objects = book["objects"]
        add = [o for o in change.get("add") or () if o in objects]
        remove = [o for o in change.get("remove") or () if o in objects]
        added = {objects[o]["uid"] for o in add}
        removed = {objects[o]["uid"] for o in remove}
        settings["add"] = sorted((set(settings.get("add") or ()) | added) - removed)
        settings["remove"] = sorted((set(settings.get("remove") or ()) | removed) - added)
        before = list(chapter["objects"])
        chapter["objects"] = [o for o in before if o not in remove]
        chapter["objects"] += [o for o in add if o not in chapter["objects"]]
        touched = [chapter]
        if change.get("delete"):
            book["chapters"].remove(chapter)
            chapter["objects"] = []
            touched = []
            if settings.get("own"):
                user["chapters"].pop(created, None)
            else:
                known = settings.get("known")
                user["chapters"][created] = {"deleted": True} | ({"known": known} if known else {})
        else:
            user["chapters"][created] = settings
            for other in book["chapters"]:
                if (
                    other is not chapter
                    and other["suggested_by"] == "rest"
                    and set(add) & set(other["objects"])
                ):
                    other["objects"] = [o for o in other["objects"] if o not in add]
                    touched.append(other)
        touched += _house_homeless(book, {*before, *remove})
        book["chapters"] = [
            c for c in book["chapters"] if c["objects"] or c["suggested_by"] == "owner"
        ]
        rebuild_chapters(data, touched)
        chapter_rules.sort_chapters(book["chapters"])
        _update_membership(
            data, {*before, *add, *remove, *(o for c in touched for o in c["objects"])}
        )
        count_questions(book)
        data.refresh()
        return created

    return edit


def _house_homeless(book: dict[str, Any], candidates: set[str]) -> list[dict[str, Any]]:
    """Kein Ablauf darf aus dem Buch fallen: ohne Kapitel kommt er zum Rest."""
    placed = {o for c in book["chapters"] for o in c["objects"]}
    homeless = sorted(
        o
        for o in candidates
        if o not in placed and book["objects"][o]["kind"] in ("automation", "script", "scene")
    )
    if not homeless:
        return []
    rest = next((c for c in book["chapters"] if c["suggested_by"] == "rest"), None)
    if rest is None:
        title = build.t(book["meta"]["language"], "rest")
        rest = {"id": "ch-rest", "title": title, "suggested_by": "rest", "objects": []}
        book["chapters"].append(rest)
    rest["objects"] += homeless
    return [rest]


def _update_membership(data: BookData, object_ids: set[str]) -> None:
    for object_id in object_ids:
        member_of = [c["id"] for c in data.book["chapters"] if object_id in c["objects"]]
        if object_id in data.book["objects"]:
            data.book["objects"][object_id]["chapters"] = member_of
        if obj := data.get(object_id):
            obj["chapters"] = member_of
            data.put(obj)


def rebuild_chapters(data: BookData, touched: list[dict[str, Any]]) -> None:
    """Schaubild, Bedienung und Text einzelner Kapitel neu berechnen."""
    book = data.book
    language = book["meta"]["language"]
    for chapter in touched:
        if chapter not in book["chapters"]:
            continue
        full = {o: obj for o in chapter["objects"] if (obj := data.get(o))}
        near = {
            e["to"] for obj in full.values() for e in obj["edges_out"] if e["type"] == "controls"
        }
        neighbours = {o: obj for o in near - full.keys() if (obj := data.get(o))}
        graph = Graph()
        seen: set[tuple[str, str, str, str]] = set()
        for obj in (*full.values(), *neighbours.values()):
            for edge in (*obj["edges_out"], *obj["edges_in"]):
                key = (edge["from"], edge["to"], edge["type"], edge["where"])
                if key not in seen:
                    seen.add(key)
                    graph.add(edge)
        dashboards = {
            e["from"]
            for obj in (*full.values(), *neighbours.values())
            for e in obj["edges_in"]
            if e["from"].startswith("dashboard:")
        }
        views = {d: (data.get(d) or {}).get("views") or {} for d in dashboards}
        done = chapter_rules.complete(
            chapter,
            book["objects"],
            graph,
            views=views,
            dynamic={o: v.get("dynamic") or [] for o, v in full.items()},
            commands={o: v["commands"] for o, v in full.items() if v.get("commands")},
            questions=book["questions"],
            area_of={o: v["area"] for o, v in book["objects"].items()},
            language=language,
        )
        chapter.update(done)
        names = {o: v["name"] for o, v in book["objects"].items()}
        engine = build._engine()
        build.explain_chapters(engine, [chapter], full, names, language)
