"""Fasst Automationen, Skripte, Szenen und Helfer zu Themen zusammen.

Reihenfolge der Hinweise: Kategorie in HA, Paketdatei, eigene YAML-Datei, eindeutige Verbindung
zu einem dieser Themen, gemeinsame Helfer und Aufrufe, Namensanfang, Rest nach Thema. Gruppen,
deren Namen sich nur durch eine Nummer unterscheiden, werden eine; was zu klein für ein eigenes
Thema ist, kommt unter „Sonstiges“. Ein Objekt darf in mehreren Kapiteln stehen. Was der Nutzer
festgelegt hat, gilt immer.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import re
from typing import Any

from ..const import LOGIC_KINDS
from .graph import Graph, flow
from .i18n import t

COLORS = {
    "security": "mdi:shield-home",
    "heating": "mdi:thermometer",
    "shade": "mdi:blinds",
    "light": "mdi:lightbulb",
    "energy": "mdi:solar-power",
    "garden": "mdi:flower",
    "media": "mdi:speaker",
    "voice": "mdi:microphone-message",
    "system": "mdi:cog",
    "other": "mdi:puzzle",
}
_WORDS = {
    "security": "alarm sicherheit security rauch smoke wasserleck leak einbruch kamera camera "
    "türschloss schloss lock klingel doorbell tür door anwesenheit presence bewegungsmelder co "
    "fenster window türen frigate überwachung garage",
    "heating": "heizung heating wärmepumpe klima climate thermostat temperatur temperature "
    "warmwasser lüftung ventilation kühlung cooling heat feuchte humidity",
    "shade": "rollladen rolladen rollo jalousie raffstore markise beschattung shutter blind "
    "blinds shade shading shadow cover awning lamellen",
    "light": "licht light lampe lamp beleuchtung lighting helligkeit led nachtlicht",
    "energy": "pv solar photovoltaik strom energie energy akku batterie battery wallbox laden "
    "charging charger wechselrichter inverter netz grid tarif verbrauch",
    "garden": "wetter weather gewächshaus greenhouse pflanze plant garten garden bewässerung irrigation rasen mäher mower pool teich terrasse",
    "media": "musik music tv fernseher media medien radio lautsprecher speaker kino heimkino",
    "voice": "sprache voice assist sprachassistent ansage durchsage tts alexa jarvis ki ai llm",
    "system": "system neustart restart backup update wartung watchdog wächter "
    "server netzwerk network",
    "other": "wäsche waschmaschine trockner laundry washer dryer weihnachtsdeko sonstiges",
}
_WORD_COLORS = {word: color for color, words in _WORDS.items() for word in words.split()}
_DOMAIN_COLORS = {
    "alarm_control_panel": "security",
    "camera": "security",
    "climate": "heating",
    "cover": "shade",
    "humidifier": "heating",
    "lawn_mower": "garden",
    "light": "light",
    "lock": "security",
    "media_player": "media",
    "assist_satellite": "voice",
    "update": "system",
    "valve": "garden",
    "water_heater": "heating",
}
_STOP_WORDS = frozenset(
    "auto automation skript script szene scene wenn when bei at der die das the ein eine an aus "
    "on off und and mit with im in zu to neu new test".split()
)
_MAX_SHARED = 8  # Helfer, die mehr Abläufe verbinden, sind Schaltzentralen, kein Thema
_MAX_CLUSTER = 15
_MIN_PREFIX = 3
_MIN_THEME = 3  # weniger Abläufe rechtfertigen kein eigenes Thema
_MAX_FILE = 40  # größere Dateien sind Sammeldateien
_COMMON_FILES = frozenset(
    {"automations.yaml", "configuration.yaml", "scenes.yaml", "scripts.yaml", "automation.yaml"}
    | {"scene.yaml", "script.yaml"}
)
_UMLAUTS = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"})


_MAX_OPERATION = 20
# Domäne → (Art, Text) für alles, was man in Home Assistant von Hand bedient
_HAND_OPERATED = {
    "counter": ("number", "op.number"),
    "input_boolean": ("switch", "op.switch"),
    "input_button": ("button", "op.press"),
    "input_datetime": ("time", "op.time"),
    "input_number": ("number", "op.number"),
    "input_select": ("select", "op.select"),
    "input_text": ("text", "op.text"),
    "scene": ("script", "op.scene"),
    "schedule": ("time", "op.time"),
    "script": ("script", "op.script"),
    "timer": ("time", "op.time"),
}
# Ereignisse, die Home Assistant selbst auslöst: Dort endet keine Sicht.
_OWN_EVENTS = re.compile(
    r"^(?:timer\..+|homeassistant_\w+|automation_\w+|script_started|scene_\w+|state_changed|"
    r"state_reported|call_service|component_loaded|core_config_updated|service_\w+|"
    r"\w+_registry_updated|logbook_entry|persistent_notifications_updated|user_\w+|"
    r"tag_scanned|themes_updated|panels_updated|lovelace_updated)$"
)


@dataclass
class Suggestion:
    """Vorgeschlagenes Kapitel. ``key`` ist über Läufe hinweg möglichst gleich."""

    key: str
    title: str
    by: str
    members: list[str] = field(default_factory=list)
    icon: str | None = None

    def add(self, object_id: str) -> None:
        """Objekt aufnehmen, falls es noch fehlt."""
        if object_id not in self.members:
            self.members.append(object_id)


def slug(text: str) -> str:
    """Teil einer Adresse aus einem Titel."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower().translate(_UMLAUTS)).strip("-") or "kapitel"


def _words(name: str) -> list[str]:
    return [w for w in re.split(r"[^\wäöüÄÖÜß]+|_", name) if w]


def pick_color(title: str, members: Iterable[str], names: Mapping[str, str], graph: Graph) -> str:
    """Thema aus Titel, Namen und geschalteten Entitäten ableiten."""
    score: Counter[str] = Counter()

    def vote(text: str, weight: float) -> None:
        for word in _words(text.lower()):
            for known, color in _WORD_COLORS.items():
                if word == known or (len(known) >= 5 and word.startswith(known)):
                    score[color] += weight
                    break

    # Sagt der Titel, worum es geht, zählt nur er. „Gewächshaus“ handelt nicht von Türen.
    vote(title, 1)
    if score:
        return max(COLORS, key=lambda c: score[c])
    for member in members:
        vote(names.get(member, member), 1)
        # Je Ablauf eine Stimme, sonst entscheidet der mit den meisten Lampen.
        score.update(
            {
                _DOMAIN_COLORS.get(edge["to"].split(".", 1)[0])
                for edge in graph.out.get(member, ())
                if edge["type"] in ("controls", "calls")
            }
            - {None}
        )
    if not score:
        return "other"
    return max(COLORS, key=lambda c: score[c])


def _clusters(open_objects: list[str], graph: Graph, helpers: set[str]) -> list[list[str]]:
    """Abläufe verbinden, die sich gegenseitig aufrufen oder einen Helfer teilen."""
    parent = {o: o for o in open_objects}

    def find(item: str) -> str:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    sizes = dict.fromkeys(open_objects, 1)

    def union(a: str, b: str) -> None:
        first, second = find(a), find(b)
        if first != second and sizes[first] + sizes[second] <= _MAX_CLUSTER:
            parent[second] = first
            sizes[first] += sizes[second]

    for source in open_objects:
        for edge in graph.out.get(source, ()):
            if edge["type"] == "calls" and edge["to"] in parent:
                if len([u for u in graph.users(edge["to"]) if u in parent]) <= _MAX_SHARED:
                    union(source, edge["to"])
    for helper in sorted(helpers):
        users = [u for u in graph.users(helper) if u in parent]
        if 2 <= len(users) <= _MAX_SHARED:
            for user in users[1:]:
                union(users[0], user)
    groups: dict[str, list[str]] = defaultdict(list)
    for item in open_objects:
        groups[find(item)].append(item)
    return [g for g in groups.values() if len(g) >= 2]


def _plain_title(title: str) -> str:
    """Name ohne Zähler: „Ablauf 4“, „Ablauf (2)“ und „Ablauf #3“ heißen alle „Ablauf“."""
    plain = title.strip()
    for _round in range(5):
        without = re.sub(
            r"(?:^|(?<=[\s_\-#.()]))(?:nr|no)?\.?\s?\d{1,9}\)?$", "", plain, flags=re.IGNORECASE
        ).rstrip(" _-#.(")
        if without == plain or not without:
            break
        plain = without
    return plain or title


def _files(open_objects: list[str], objects: Mapping[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Eigene YAML-Dateien wie ``automations/licht.yaml``, die erkennbar ein Thema sind."""
    files: dict[str, list[str]] = defaultdict(list)
    for object_id in open_objects:
        file = (objects[object_id].get("source") or {}).get("file")
        if file and file.rsplit("/", 1)[-1] not in _COMMON_FILES:
            files[file].append(object_id)
    # Steht fast alles in einer Datei, sagt sie nichts über das Thema.
    return {
        file: members
        for file, members in files.items()
        if _MIN_THEME <= len(members) <= _MAX_FILE and len(members) < 0.7 * len(objects)
    }


def _attach(
    open_objects: list[str], objects: Mapping[str, dict[str, Any]], graph: Graph, themes: dict
) -> None:
    """Abläufe, die nur mit einem einzigen festen Thema verbunden sind, gehören dazu."""
    home = {m: key for key, theme in themes.items() for m in theme.members}
    for object_id in open_objects:
        around: set[str] = set(graph.users(object_id))
        for edge in graph.out.get(object_id, ()):
            target = edge["to"]
            if edge["type"] == "calls":
                around.add(target)
            elif objects.get(target, {}).get("kind") == "helper":
                users = graph.users(target)
                if len(users) <= _MAX_SHARED:
                    around |= set(users)
        near = {
            home.get(o)
            for o in around - {object_id}
            if objects.get(o, {}).get("kind") in LOGIC_KINDS
        }
        if len(near) == 1 and (key := near.pop()):
            themes[key].add(object_id)


def _cluster_title(
    members: list[str],
    names: Mapping[str, str],
    graph: Graph,
    helpers: set[str],
    common_words: set[str],
) -> str:
    words: Counter[str] = Counter()
    spelling: dict[str, str] = {}
    for member in members:
        for word in {w.lower(): w for w in _words(names.get(member, member))}.items():
            if word[0] in common_words or word[0] in _STOP_WORDS:
                continue
            if len(word[0]) >= 3 and not word[0].isdigit():
                words[word[0]] += 1
                spelling.setdefault(word[0], word[1])
    common = [w for w, n in words.most_common(3) if n >= 2 and n >= len(members) / 2]
    if common:
        first = spelling[common[0]]
        return first[:1].upper() + first[1:]
    shared = Counter(
        target
        for m in members
        for target in {e["to"] for e in graph.out.get(m, ())}
        if target in members or (target in helpers and len(graph.users(target)) <= _MAX_SHARED)
    ).most_common(1)
    if shared:
        return names.get(shared[0][0], shared[0][0])
    return names.get(members[0], members[0])


def suggest(
    objects: Mapping[str, dict[str, Any]],
    graph: Graph,
    *,
    categories: Mapping[str, tuple[str, str, str | None]],
    packages: Mapping[str, str],
    language: str,
) -> list[Suggestion]:
    """Vorschläge ohne Rücksicht auf frühere Läufe oder den Nutzer.

    ``categories``: Objekt → (Kategorie-ID, Name, Symbol). ``packages``: Objekt → Paketname.
    """
    names = {o: str(v["name"]) for o, v in objects.items()}
    logic = [o for o, v in objects.items() if v["kind"] in LOGIC_KINDS]
    helpers = {o for o, v in objects.items() if v["kind"] == "helper"}
    found: dict[str, Suggestion] = {}
    placed: set[str] = set()

    for object_id, (_category_id, title, icon) in categories.items():
        if object_id in objects:
            # Gleichnamige Kategorien für Automationen und Skripte gehören zusammen.
            key = f"category:{title.strip().lower()}"
            suggestion = found.setdefault(key, Suggestion(key, title, "category", icon=icon))
            suggestion.add(object_id)
            placed.add(object_id)
    by_package: dict[str, list[str]] = defaultdict(list)
    for object_id, package in packages.items():
        if object_id in objects:
            by_package[package].append(object_id)
    for package, members in by_package.items():
        logic_members = [m for m in members if objects[m]["kind"] in LOGIC_KINDS]
        if not logic_members:
            continue
        title = package.replace("_", " ").replace("-", " ").strip()
        title = title[:1].upper() + title[1:]
        same = found.get(f"category:{title.lower()}")
        if same is None:
            key = f"package:{package}"
            same = found.setdefault(key, Suggestion(key, title, "package"))
        for member in members:
            same.add(member)
            placed.add(member)

    for file, members in _files([o for o in logic if o not in placed], objects).items():
        title = re.sub(r"\.ya?ml$", "", file.rsplit("/", 1)[-1]).replace("_", " ").replace("-", " ")
        title = title[:1].upper() + title[1:]
        same = next((s for s in found.values() if s.title.lower() == title.lower()), None)
        if same is None:
            key = f"file:{file}"
            same = found[key] = Suggestion(key, title, "package")
        for member in members:
            same.add(member)
            placed.add(member)
    _attach([o for o in logic if o not in placed], objects, graph, found)
    placed |= {m for suggestion in found.values() for m in suggestion.members}

    open_objects = [o for o in logic if o not in placed]
    # Wörter, die in vielen Namen stehen („Licht bei Bewegung“), unterscheiden nichts.
    frequency = Counter(w for o in logic for w in {x.lower() for x in _words(names[o])})
    common_words = {w for w, n in frequency.items() if n > max(10, len(logic) * 0.2)}
    weak: dict[str, tuple[str, list[str]]] = {}
    for members in _clusters(open_objects, graph, helpers):
        title = _plain_title(_cluster_title(members, names, graph, helpers, common_words))
        same = next((s for s in found.values() if s.title.lower() == title.lower()), None)
        weak.setdefault(title.lower(), (title, []))[1].extend(members)
        if same is not None:
            weak.pop(title.lower())
            for member in members:
                same.add(member)
                placed.add(member)
    for title, members in weak.values():
        if len(members) < _MIN_THEME:
            continue  # zwei verbundene Abläufe sind noch kein Thema
        key = f"cluster:{slug(title)}"
        found[key] = Suggestion(key, title, "cluster", list(members))
        placed.update(members)

    prefixes: dict[str, list[str]] = defaultdict(list)
    for object_id in logic:
        if object_id in placed:
            continue
        words = _words(names[object_id])
        if words and len(words[0]) >= 3 and words[0].lower() not in _STOP_WORDS:
            prefixes[words[0].lower()].append(object_id)
    for word, members in prefixes.items():
        if len(members) >= _MIN_PREFIX:
            title = _words(names[members[0]])[0]
            title = title[:1].upper() + title[1:]
            for other in found.values():
                if other.title.lower() == word:
                    suggestion = other
                    break
            else:
                key = f"name:{word}"
                suggestion = found[key] = Suggestion(key, title, "name")
            for member in members:
                suggestion.add(member)
                placed.add(member)

    rest: dict[str, list[str]] = defaultdict(list)
    for object_id in logic:
        if object_id not in placed:
            rest[pick_color(names[object_id], [object_id], names, graph)].append(object_id)
    leftovers: list[str] = []
    for color, members in rest.items():
        if color == "other" or len(members) < _MIN_THEME:
            leftovers += members
            continue
        title = t(language, f"theme.{color}")
        key = f"rest:{color}"
        found[key] = Suggestion(key, title, "rest", list(members))
    if leftovers:
        found["rest:other"] = Suggestion("rest:other", t(language, "rest"), "rest", leftovers)

    # Skripte und Helfer zusätzlich dort zeigen, wo sie gebraucht werden.
    membership: dict[str, set[str]] = defaultdict(set)
    for key, suggestion in found.items():
        for member in suggestion.members:
            membership[member].add(key)
    for object_id in (*helpers, *(o for o in logic if objects[o]["kind"] != "automation")):
        using = {
            key
            for user in graph.users(object_id)
            if user in objects and objects[user]["kind"] in LOGIC_KINDS
            for key in membership.get(user, ())
        }
        if object_id in helpers and len(using) > 4:
            continue
        for key in sorted(using)[:4]:
            found[key].add(object_id)
    return list(found.values())


def settle(
    suggestions: list[Suggestion],
    objects: Mapping[str, dict[str, Any]],
    previous: Mapping[str, dict[str, Any]],
    user: Mapping[str, dict[str, Any]],
    language: str,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Vorschläge mit früheren Kennungen und den Festlegungen des Nutzers zusammenführen.

    ``previous`` und der zweite Rückgabewert: Kapitel-ID → {key, title, members (uids)}.
    ``user``: Kapitel-ID → {title, icon, color, add, remove (uids), deleted, own}.
    """
    uid = {o: v["uid"] for o, v in objects.items()}
    by_uid = {u: o for o, u in uid.items()}
    taken: set[str] = set()
    ids: dict[int, str] = {}
    by_key = {v.get("key"): k for k, v in previous.items()}
    for index, suggestion in enumerate(suggestions):
        old = by_key.get(suggestion.key)
        if old and old not in taken:
            ids[index] = old
            taken.add(old)
    for index, suggestion in enumerate(suggestions):
        if index in ids:
            continue
        # Kein gleicher Schlüssel: das Kapitel mit den meisten gemeinsamen Teilen gewinnt.
        members = {uid[m] for m in suggestion.members}
        best, score = None, 0.0
        for chapter_id, old in previous.items():
            other = set(old.get("members") or ())
            if chapter_id in taken or not other:
                continue
            overlap = len(members & other) / len(members | other)
            if overlap > score:
                best, score = chapter_id, overlap
        if best and score >= 0.5:
            ids[index] = best
            taken.add(best)
    reserved = set(previous) | set(user) | taken
    for index, suggestion in enumerate(suggestions):
        if index not in ids:
            base = candidate = f"ch-{slug(suggestion.title)}"
            number = 2
            while candidate in reserved:
                candidate, number = f"{base}-{number}", number + 1
            ids[index] = candidate
            reserved.add(candidate)

    chapters: list[dict[str, Any]] = []
    memory: dict[str, dict[str, Any]] = {}

    def build(chapter_id: str, title: str, by: str, members: list[str], icon: str | None) -> None:
        settings = user.get(chapter_id) or {}
        removed = set(settings.get("remove") or ())
        final = [m for m in members if uid[m] not in removed]
        for item in settings.get("add") or ():
            if (object_id := by_uid.get(item)) and object_id not in final:
                final.append(object_id)
        chapters.append(
            {
                "id": chapter_id,
                "title": settings.get("title") or title,
                "icon": settings.get("icon") or icon,
                "color": settings.get("color"),
                "suggested_by": by,
                "objects": final,
            }
        )

    # Was der Nutzer einsortiert hat, gehört nicht mehr zum Rest.
    sorted_by_user = {
        item
        for settings in user.values()
        if not settings.get("deleted")
        for item in settings.get("add") or ()
    }
    for index, suggestion in enumerate(suggestions):
        chapter_id = ids[index]
        memory[chapter_id] = {
            "key": suggestion.key,
            "title": suggestion.title,
            "members": sorted(uid[m] for m in suggestion.members),
        }
        if (user.get(chapter_id) or {}).get("deleted"):
            continue
        members = suggestion.members
        if suggestion.by == "rest":
            members = [m for m in members if uid[m] not in sorted_by_user]
        build(chapter_id, suggestion.title, suggestion.by, members, suggestion.icon)
    for chapter_id, settings in user.items():
        # Eigene Kapitel und solche, deren Vorschlag weggefallen ist.
        if chapter_id in memory or settings.get("deleted"):
            continue
        if settings.get("own") or settings.get("add"):
            title = settings.get("title") or previous.get(chapter_id, {}).get("title") or chapter_id
            build(chapter_id, title, "owner", [], None)
            if chapter_id in previous:
                memory[chapter_id] = dict(previous[chapter_id])
    placed = {o for c in chapters for o in c["objects"]}
    homeless = [
        o
        for o, v in objects.items()
        if v["kind"] in LOGIC_KINDS and o not in placed and not v.get("missing")
    ]
    if homeless:
        for chapter in chapters:
            if (
                chapter["id"] == "ch-rest"
                or memory.get(chapter["id"], {}).get("key") == "rest:other"
            ):
                chapter["objects"] += homeless
                break
        else:
            build("ch-rest", t(language, "rest"), "rest", homeless, None)
            chapters[-1]["objects"] = homeless
            memory.setdefault("ch-rest", {"key": "rest:hidden", "title": "", "members": []})
    return [c for c in chapters if c["objects"] or c["suggested_by"] == "owner"], memory


def sort_chapters(chapters: list[dict[str, Any]]) -> None:
    """Wichtige Themen zuerst, der Rest zuletzt."""
    colors = list(COLORS)
    chapters.sort(
        key=lambda c: (
            c["suggested_by"] == "rest",
            colors.index(c["color"]) if c["color"] in colors else 99,
            -len(c["objects"]),
            c["title"].lower(),
        )
    )


def complete(
    chapter: dict[str, Any],
    objects: Mapping[str, dict[str, Any]],
    graph: Graph,
    *,
    views: Mapping[str, Mapping[str, dict[str, str]]],
    dynamic: Mapping[str, list[str]],
    commands: Mapping[str, list[str]],
    questions: Iterable[Mapping[str, Any]],
    area_of: Mapping[str, str | None],
    language: str,
) -> dict[str, Any]:
    """Farbe, Räume, Bedienung, Schaubild und Grenzen eines Kapitels ergänzen."""
    members = chapter["objects"]
    names = {o: str(v["name"]) for o, v in objects.items()}
    color = chapter.get("color") or pick_color(chapter["title"], members, names, graph)
    chart, total = flow(members, graph, objects)
    limits = _limits(members, objects, graph, dynamic, language)
    if total > len(chart["nodes"]):
        limits.append(t(language, "limit.flow", shown=len(chart["nodes"]), total=total))
    # Räume, in denen das Thema zu Hause ist. Wohin es sonst noch wirkt, steht beim Raum.
    areas: Counter[str] = Counter()
    for member in members:
        reach = {
            area
            for e in graph.out.get(member, ())
            if e["type"] in ("controls", "triggers")
            and not e.get("idle")
            and (area := area_of.get(e["to"]))
        }
        if own := area_of.get(member):
            areas[own] += 1
        elif len(reach) == 1:
            areas[reach.pop()] += 1
    member_set = set(members)
    return {
        "id": chapter["id"],
        "title": chapter["title"],
        "icon": chapter.get("icon") or COLORS[color],
        "color": color,
        "suggested_by": chapter["suggested_by"],
        "objects": members,
        "areas": [a for a, _n in areas.most_common(12)],
        "summary": chapter.get("summary"),
        "operation": operation(members, objects, graph, views, commands, language),
        "flow": chart,
        "limits": limits,
        "open_questions": sum(1 for q in questions if q["object"] in member_set),
    }


def _limits(
    members: Iterable[str],
    objects: Mapping[str, dict[str, Any]],
    graph: Graph,
    dynamic: Mapping[str, list[str]],
    language: str,
) -> list[str]:
    found: dict[str, None] = {}
    for member in members:
        for edge in graph.out.get(member, ()):
            if not edge["to"].startswith("ext:"):
                continue
            _, art, value = edge["to"].split(":", 2)
            if art in ("notify", "tag", "intent") or (art == "event" and _OWN_EVENTS.match(value)):
                continue
            if art == "event":
                kinds = {e["type"] for e in graph.into.get(edge["to"], ())}
                if kinds & {"calls", "controls"} and kinds & {"triggers", "checks"}:
                    continue  # Sender und Empfänger stehen beide im Buch.
            found[t(language, f"limit.{art}", value=value)] = None
        name = objects[member]["name"] if member in objects else member
        for pattern in dynamic.get(member, ())[:1]:
            found[t(language, "limit.dynamic", object=name, value=pattern)] = None
        if (
            objects.get(member, {}).get("kind") == "scene"
            and objects[member]["source"]["type"] == "integration"
        ):
            found[t(language, "limit.scene", object=name)] = None
    texts = list(found)
    result = [t(language, "limit.prefix", what=text) for text in texts[:12]]
    if len(texts) > 12:
        result.append(t(language, "more", count=len(texts) - 12))
    return result


# Ereignisse, die von Tasten, Fernbedienungen und Tags kommen
_BUTTON_EVENTS = re.compile(
    r"(?:tag_scanned|ios\.action_fired|mobile_app_notification_action|\w*_event)$"
)


def _needs_input(obj: Mapping[str, Any]) -> bool:
    """Ein Skript mit Pflichtangaben lässt sich nicht einfach von Hand starten."""
    config = obj.get("config")
    fields = config.get("fields") if isinstance(config, Mapping) else None
    return isinstance(fields, Mapping) and any(
        isinstance(f, Mapping) and f.get("required") for f in fields.values()
    )


def operation(
    members: Iterable[str],
    objects: Mapping[str, dict[str, Any]],
    graph: Graph,
    views: Mapping[str, Mapping[str, dict[str, str]]],
    commands: Mapping[str, list[str]],
    language: str,
) -> list[dict[str, Any]]:
    """Wie man das Kapitel bedient: Dashboard, Schalter, Taster, Sprache oder von selbst."""
    result: list[dict[str, Any]] = []
    members = [m for m in members if m in objects]
    shown: dict[tuple[str, str], list[str]] = defaultdict(list)
    on_dashboard: set[str] = set()
    interesting = set(members)
    for member in members:
        for edge in graph.out.get(member, ()):
            if edge["type"] == "controls":
                interesting.add(edge["to"])
    for object_id in sorted(interesting):
        for edge in graph.into.get(object_id, ()):
            source = edge["from"]
            if source.startswith("dashboard:") and object_id in objects:
                place = edge["where"].split(".", 1)[0]
                if object_id not in shown[(source, place)]:
                    shown[(source, place)].append(object_id)
                on_dashboard.add(object_id)
    ranked = sorted(
        shown.items(),
        # Ansichten, die eigene Teile des Kapitels zeigen, sind treffender.
        key=lambda i: (-sum(3 if o in members else 1 for o in i[1]), i[0]),
    )
    for (dashboard, place), items in ranked[:4]:
        view = views.get(dashboard, {}).get(place, {})
        items.sort(key=lambda o: (o not in members, str(objects[o]["name"])))
        names = ", ".join(str(objects[o]["name"]) for o in items[:4])
        if len(items) > 4:
            names += " " + t(language, "more", count=len(items) - 4)
        result.append(
            {
                "object": items[0],
                "kind": "dashboard",
                "text": t(
                    language,
                    "op.dashboard" if view.get("title") else "op.dashboard.plain",
                    dashboard=objects[dashboard]["name"] if dashboard in objects else dashboard,
                    view=view.get("title") or "",
                    names=names,
                ),
                "link": view.get("link"),
            }
        )
    by_hand: list[dict[str, Any]] = []
    member_set = set(members)
    for member in members:
        kind, text = _HAND_OPERATED.get(member.split(".", 1)[0], ("", ""))
        if not kind or member in on_dashboard:
            continue
        if kind == "script" and member_set & set(graph.users(member)):
            continue  # wird hier schon von etwas anderem gestartet
        if kind == "script" and _needs_input(objects[member]):
            continue
        if kind != "script" and any(
            e["type"] == "controls" and e["from"] in objects for e in graph.into.get(member, ())
        ):
            continue  # Ein Merker, den ein Ablauf selbst beschreibt.
        by_hand.append(
            {
                "object": member,
                "kind": kind,
                "text": t(language, text, name=objects[member]["name"]),
                "link": objects[member]["link"],
            }
        )
    result += by_hand[: _MAX_OPERATION // 2]
    automatic: list[str] = []
    for member in members:
        obj = objects[member]
        for command in commands.get(member, ())[:3]:
            result.append(
                {
                    "object": member,
                    "kind": "voice",
                    "text": t(language, "op.voice", command=command, object=obj["name"]),
                    "link": obj["link"],
                }
            )
        if obj["kind"] != "automation":
            continue
        manual = False
        for edge in graph.out.get(member, ()):
            if edge["type"] != "triggers" or edge.get("disabled"):
                continue
            target = edge["to"]
            is_button = target.startswith(("device:", "event.", "input_button.", "button."))
            if target.startswith("ext:tag:"):
                manual = True
                text = t(language, "op.tag", object=obj["name"])
            elif is_button:
                manual = True
                name = objects[target]["name"] if target in objects else target
                text = t(language, "op.button", name=name, object=obj["name"])
            elif target.startswith("ext:event:") and _BUTTON_EVENTS.match(target[10:]):
                manual = True
                text = t(language, "op.event", name=target[10:], object=obj["name"])
            else:
                continue
            entry = {"object": member, "kind": "button", "text": text, "link": obj["link"]}
            if entry not in result:
                result.append(entry)
        if not manual and member not in commands and obj["state"] != "off":
            automatic.append(member)
    result = result[:_MAX_OPERATION]
    # Höchstens fünf einzeln; bleibt nur eine übrig, kostet sie so viel Platz wie die Sammelzeile.
    shown = automatic[: 5 if len(automatic) > 6 else 6]
    for member in shown:
        text = t(language, "op.automatic", object=objects[member]["name"])
        link = objects[member]["link"]
        result.append({"object": member, "kind": "automatic", "text": text, "link": link})
    if rest := len(automatic) - len(shown):
        result.append(
            {
                "object": automatic[len(shown)],
                "kind": "automatic",
                "text": t(language, "op.automatic.more", count=rest),
                "link": None,
            }
        )
    return result
