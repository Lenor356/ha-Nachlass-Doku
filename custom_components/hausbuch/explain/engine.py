"""Regelbasierter Erklärteil: geschwärzte Konfiguration hinein, kurze Sätze heraus.

Rein rechnend, ohne ``hass``, im Executor lauffähig. Die drei öffentlichen Funktionen werfen nie.
Was sich nicht sicher übersetzen lässt, bleibt als Code stehen und wird nicht umschrieben.

Die Aufteilung nach Auslöser-, Bedingungs- und Aktionsarten orientiert sich an ``ha_doc.py``
(describe_trigger, describe_condition, describe_actions) aus markus321/ha_doc,
MIT License, Copyright (c) 2026 markus321. Sätze und Code sind neu geschrieben.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import json
import re
from types import ModuleType
from typing import Any

from ..const import REDACTED
from ..jinja import _has_template, constant_variables, fixed_variables, outcome
from . import texts_de, texts_en
from .templates import TemplateReader, is_template

MAX_STEPS = 1500
MAX_DEPTH = 24
MAX_NAME = 80
MAX_TEXT = 160
MAX_CODE = 1500
MAX_LIST = 4

_ENTITY_ID = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_REGISTRY_ID = re.compile(r"^[0-9a-f]{32}$")
_ENTITY_IN_TEXT = re.compile(r"(?<![\w.])([a-z][a-z0-9_]*\.[a-z0-9_]+)(?![\w(])")
_STATES_PATH = re.compile(r"\bstates\.([a-z_0-9]+\.[a-z0-9_]+)")
_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_PERIOD = re.compile(r"^([+-]?)(\d+):(\d{1,2})(?::(\d{1,2}(?:\.\d+)?))?$")
_QUOTED = re.compile(r"(‚[^‘]*‘|„[^“]*“)")
_NOT_DATA = frozenset({"alias", "note", "enabled", "id", "variables", "metadata"})
_WEEK = tuple(texts_de.WEEKDAYS)
_WORKDAYS = _WEEK[:5]
_THRESHOLD_ENTITY = ("input_number.", "number.", "sensor.", "counter.", "zone.")
_LOGIC = ("and", "or", "not")
_COVER_KINDS = ("awning", "blind", "curtain", "shade", "shutter")
_FILLER_ACTIONS = frozenset({"logbook.log", "system_log.write", "homeassistant.update_entity"})
# Wer hier eingreift, soll in jeder Kurzfassung stehen.
_CRITICAL = frozenset({"alarm_control_panel", "climate", "lock", "siren", "valve", "water_heater"})
_ACTING = frozenset(
    {"button", "cover", "input_boolean", "input_button", "input_number", "input_select", "number"}
    | {"scene", "script", "select", "switch"}
)
_READ_ONLY = frozenset(
    {"logbook", "logger", "notify", "persistent_notification", "recorder", "tts"}
)
_CRITICAL_NAME = re.compile(
    r"(?i)garage|gar_?tor|(?:^|[._ -])(?:tor|gate|alarm|schloss|lock|boiler|siren[e]?|therme)"
    r"(?:$|[._ -])|hoftor|einfahrt|haust(?:ü|ue)r|front_?door|heizung|heating|w(?:ä|ae|a)rmepumpe|"
    r"heat_?pump|warmwasser|gasventil|hauptventil"
)
# Diese Dienste verlangen eine Zieleinschränkung auf ihre Domäne nicht
_ANY_DOMAIN = frozenset({"homeassistant", "scene", "notify", "tts", "persistent_notification"})


def texts_for(language: Any) -> ModuleType:
    """Texte zur Sprache; alles außer Deutsch bekommt Englisch."""
    return texts_de if str(language or "").lower().startswith("de") else texts_en


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _csv(value: Any) -> list[str]:
    """Liste aus Text, Liste oder kommagetrenntem Text. Templates behandelt der Aufrufer."""
    out: list[str] = []
    for item in _as_list(value):
        if isinstance(item, str):
            if not is_template(item):
                out.extend(part.strip() for part in item.split(",") if part.strip())
        elif item is not None and not isinstance(item, (Mapping, list, tuple)):
            out.append(str(item))
    return list(dict.fromkeys(out))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _whole(value: Any) -> str:
    """Rohtext in voller Länge, zum Durchsuchen und nie zum Anzeigen."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def _dump(value: Any) -> str:
    """Lesbarer Rohtext für das Feld ``code``."""
    if isinstance(value, str):
        return value[:MAX_CODE]
    try:
        text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except TypeError, ValueError, RecursionError:
        text = "…"
    return text[:MAX_CODE]


def _is_critical(raw: Mapping[str, Any]) -> bool:
    """Meldung, die auch bei stummgeschaltetem Handy zu hören ist (iOS und Android)."""
    options = _mapping(_mapping(raw.get("data")).get("data"))
    push = _mapping(options.get("push"))
    sound = _mapping(push.get("sound"))
    if sound.get("volume") in (0, 0.0, "0", "0.0"):
        return False
    return (
        str(sound.get("critical")) in ("1", "True")
        or push.get("interruption-level") == "critical"
        or options.get("channel") in ("alarm_stream", "alarm_stream_max")
    )


class Phrases:
    """Namen, Zahlen und Satzbausteine in einer Sprache."""

    def __init__(self, names: Mapping[str, str] | None, language: Any) -> None:
        """Merkt sich Namen und Sprache."""
        self.x = texts_for(language)
        self.names = names if isinstance(names, Mapping) else {}
        self.reader = TemplateReader(self)
        self.codes: list[str] = []
        self.flags: set[str] = set()  # Zwischenwerte, die nur ja oder nein sein können
        self.named_ids: set[str] = set()  # Entitäten, die im Text vorkommen
        self.triggers: dict[str, list[int]] = {}
        # Was die Konfiguration an Namen kennt: ("field" | "var", Bezeichnung)
        self.variable_names: dict[str, tuple[str, str]] = {}
        self.constants: dict[str, Any] = {}
        # Variablen, hinter denen bestimmte Entitäten stehen, dazu der verlangte Zustand
        self.reachable: dict[str, tuple[list[str], str]] = {}
        # Kennungen der Auslöser, die etwas bewirken; ``None``: nicht untersucht
        self.live: set[str] | None = None
        self.short = False
        self.rejected = False  # Diesen Aufruf lehnt Home Assistant ab.

    # -- Grundbausteine -----------------------------------------------------------------------

    def t(self, key: str, **values: Any) -> str:
        """Satzbaustein mit eingesetzten Werten."""
        return self.fill(self.x.TEXT[key], **values) if values else self.x.TEXT[key]

    def fill(self, phrase: str, **values: Any) -> str:
        """Setzt Werte ein; ``{s_d}`` und ``{t_d}`` sind Subjekt und Ziel im Dativ."""
        for key in ("s", "t"):
            if f"{{{key}_d}}" in phrase and key in values:
                values[f"{key}_d"] = self.dative(values[key])
        return phrase.format(**values)

    def dative(self, text: str) -> str:
        """Beugt Artikel und Mehrzahl, aber nie etwas in Anführungszeichen."""
        if not self.x.DATIVE:
            return text
        parts = _QUOTED.split(text)
        for index in range(0, len(parts), 2):
            for pattern, replacement in self.x.DATIVE:
                parts[index] = re.sub(pattern, replacement, parts[index])
        return "".join(parts)

    @staticmethod
    def _clean(value: Any, limit: int) -> str:
        text = " ".join(str(value).split())
        return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"

    def quote(self, value: Any) -> str:
        """Namen und Zustände."""
        left, right = self.x.NAME_QUOTES
        return f"{left}{self._clean(value, MAX_NAME)}{right}"

    def tech(self, value: Any, limit: int = MAX_TEXT) -> str:
        """Technische Bezeichner und Freitext."""
        left, right = self.x.TEXT_QUOTES
        return f"{left}{self._clean(value, limit)}{right}"

    def number(self, value: Any) -> str:
        """Zahl in der Schreibweise der Sprache."""
        if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
            value = int(value)
        text = str(value)
        if re.fullmatch(r"-?\d+\.0+", text):
            text = text.split(".")[0]
        if re.fullmatch(r"-?\d+\.\d+", text):
            text = text.replace(".", self.x.DECIMAL)
        return text

    def count(self, value: int) -> str:
        """Anzahl mit Tausendertrennung: 3.753 oder 3,753.

        Nur für Gezähltes, nicht für Werte aus der Konfiguration: Register 40000 bleibt so.
        """
        return f"{value:,}".replace(",", self.x.THOUSANDS)

    def join(self, parts: Iterable[str], word: str = "and", limit: int | None = None) -> str:
        """„A, B und C“; Überzähliges als „2 weitere“."""
        items = [part for part in parts if part]
        if limit is not None and len(items) > limit + 1:
            items = [*items[:limit], self.t("more", n=len(items) - limit)]
        if not items:
            return ""
        if len(items) == 1:
            return items[0]
        return f"{', '.join(items[:-1])} {self.t(word)} {items[-1]}"

    def weekday_names(self) -> list[str]:
        """Wochentage ab Montag."""
        return list(self.x.WEEKDAYS.values())

    def month_names(self) -> list[str]:
        """Monate ab Januar."""
        return self.x.MONTHS

    # -- Namen --------------------------------------------------------------------------------

    def _lookup(self, *keys: str) -> str | None:
        for key in keys:
            name = self.names.get(key)
            if isinstance(name, str) and name.strip():
                return name
        return None

    def entity(self, value: Any) -> str:
        """Name einer Entität, sonst ihre Kennung."""
        key = str(value).strip()
        self.named_ids.add(key)
        name = self._lookup(key)
        if name:
            return self.quote(name)
        if _REGISTRY_ID.match(key):
            return self.t("entity_unknown")
        return self.quote(key)

    def _named(self, kind: str, value: Any, unknown: str) -> str:
        key = str(value).strip()
        name = self._lookup(f"{kind}:{key}", key)
        if name:
            return self.quote(name)
        if _REGISTRY_ID.match(key):
            return self.t(unknown)
        return self.quote(key)

    def device(self, value: Any) -> str:
        """Name eines Geräts mit dem Wort „Gerät“."""
        name = self._lookup(f"device:{value}", str(value))
        return self.t("device", x=self.quote(name)) if name else self.t("device_unknown")

    def state_name(self, entity: str, value: Any) -> str:
        """Zustand in Worten, soweit die Bedeutung feststeht."""
        if isinstance(value, bool):
            value = "on" if value else "off"
        raw = str(value)
        domain = str(entity).split(".")[0]
        if domain == "binary_sensor" and raw in ("on", "off"):
            # Das Klassenwort steht nie allein: Mancher Melder ist umgekehrt eingerichtet.
            words = self.x.CLASSES.get(self._lookup(f"class:{entity}") or "")
            name = f"{self._lookup(entity) or ''} {str(entity).split('.')[-1]}".lower()
            # „Garage geschlossen“ ist an: Dazu passt kein „offen“ als Übersetzung.
            if words and not (_OPEN_WORDS & set(re.findall(r"[^\W_]+", name))):
                plain = self.x.STATES.get(raw, raw)
                return f"{self.quote(words[raw == 'off'])} ({plain})"
        # Bei freien Texten und Auswahllisten ist jeder Wert vom Nutzer
        if domain not in (
            "input_select",
            "select",
            "input_text",
            "text",
            "sensor",
        ) or raw in (
            "unavailable",
            "unknown",
        ):
            label = self.x.STATES.get(f"{domain}:{raw}") or self.x.STATES.get(raw)
            if label:
                return self.quote(label)
        if re.fullmatch(r"-?\d+\.\d+", raw):
            raw = self.number(raw)
        return self.quote(raw)

    def state_clause(self, entity: str, wanted: list[str], negate: bool) -> str:
        """„‚Flur‘ ‚an‘ ist“, auch für Vorlagen."""
        names = [self.state_name(entity, x) for x in wanted]
        if negate:
            return self.none_of("is", self.entity(entity), names)
        return self.t("is", s=self.entity(entity), x=self.join(names, "or"))

    def none_of(self, key: str, subject: str, values: list[str], limit: int | None = None) -> str:
        """„weder ‚zu‘ noch ‚schließt‘“. „Nicht zu oder schließt“ wäre mehrdeutig."""
        if len(values) < 2:
            return self.t(f"{key}_not", s=subject, x=self.join(values) or self.tech("?"))
        shown = values if limit is None or len(values) <= limit + 1 else values[:limit]
        if len(shown) < len(values):
            shown = [*shown, self.t("more", n=len(values) - len(shown))]
        return self.t(f"{key}_neither", s=subject, x=f" {self.t('nor')} ".join(shown))

    def noun(self, domain: str, form: str = "many") -> str:
        """„ein Licht“, „jedes Licht“ oder „alle Lichter“."""
        gender, one, many = self.x.NOUNS.get(domain) or self.x.NOUNS[""]
        if form == "one":
            return self.x.ONE[gender].format(n=one)
        if form == "each":
            return self.x.EACH[gender].format(n=one)
        return self.x.ALL.format(n=many)

    def plain_value(self, value: Any) -> str:
        """Beliebiger Wert als kurzer Text."""
        if isinstance(value, bool):
            return self.t("yes") if value else self.t("no")
        if value is None:
            return self.t("nothing")
        if _is_number(value):
            return self.number(value)
        if isinstance(value, str):
            text = value.strip()
            if text == REDACTED:
                return self.t("hidden_value")
            if is_template(text):
                return self.template_value(text)
            if text in self.names:
                return self.entity(text)
            if re.fullmatch(r"-?\d+(\.\d+)?", text):
                return self.number(text)
            return self.tech(text)
        if isinstance(value, (list, tuple)):
            if len(value) > 12 or any(isinstance(x, (Mapping, list, tuple)) for x in value):
                self.codes.append(_dump(value))
                return self.t("template_gap")
            return ", ".join(self.plain_value(x) for x in value) or self.t("nothing")
        if isinstance(value, Mapping):
            if len(value) == 1 and "__input__" in value:
                return self.t("blueprint_input", x=self.tech(value["__input__"]))
            flat = [(k, v) for k, v in value.items() if v not in (None, "", {}, [])]
            if 0 < len(flat) <= 6 and not any(
                isinstance(x, Mapping) or (isinstance(x, (list, tuple)) and len(x) > 6)
                for _k, x in flat
            ):
                pairs = [f"{self._clean(k, MAX_NAME)}: {self.plain_value(v)}" for k, v in flat]
                return f"({', '.join(pairs)})"
            self.codes.append(_dump(value))
            return self.t("template_gap")
        return self.tech(value)

    def text_value(self, value: Any) -> str:
        """Verglichener Wert. Der Text „5“ ist in Vorlagen etwas anderes als die Zahl 5."""
        if isinstance(value, str) and re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", value):
            return self.t("as_text", x=value.strip())
        return self.plain_value(value)

    def template_value(self, template: str) -> str:
        """Berechneter Wert; Freitext mit Lücken; sonst Code."""
        self.reader.partial = False
        described = self.reader.value(template)
        if described:
            if self.reader.partial:
                self.codes.append(_dump(template))
            return described
        text, complete = self.reader.text(template)
        gap = self.t("template_gap")
        if not complete:
            self.codes.append(_dump(template))
            if not text.replace(gap, "").strip():
                return self.t("template_value")
        return self.tech(text)

    # -- Zeit ---------------------------------------------------------------------------------

    def clock(self, value: Any) -> str:
        """„07:00:00“ wird zu „07:00“."""
        match = _CLOCK.match(str(value).strip())
        if not match:
            return self.tech(value)
        hour, minute, second = match.groups()
        text = f"{int(hour):02d}:{minute}"
        return text if second in (None, "00") else f"{text}:{second}"

    def _units(self, amounts: Mapping[str, Any]) -> str:
        parts = []
        for unit, (one, many) in self.x.UNITS.items():
            amount = amounts.get(unit)
            if amount in (None, 0, "0", "", 0.0):
                continue
            text = self.number(amount)
            parts.append(f"{text} {one if text == '1' else many}")
        return self.join(parts) if parts else f"0 {self.x.UNITS['seconds'][1]}"

    def period(self, value: Any) -> tuple[str | None, int]:
        """Dauer in Worten und Vorzeichen; ``None`` bei Vorlagen und Unlesbarem."""
        if isinstance(value, bool) or value is None:
            return None, 1
        if _is_number(value):
            return self._seconds(abs(value)), -1 if value < 0 else 1
        if isinstance(value, str):
            text = value.strip()
            if re.fullmatch(r"[+-]?\d+(\.\d+)?", text):
                return self.period(float(text))
            match = _PERIOD.match(text)
            if not match:
                if text:
                    self.codes.append(_dump(text))
                return None, 1
            sign, hours, minutes, seconds = match.groups()
            total = int(hours) * 3600 + int(minutes) * 60 + float(seconds or 0)
            return self._seconds(total), -1 if sign == "-" else 1
        if isinstance(value, Mapping):
            given = {k: v for k, v in value.items() if v not in (None, "", 0, "0")}
            if len(given) == 1 and is_template(next(iter(given.values()))):
                unit, template = next(iter(given.items()))
                described = self.reader.value(template)
                if unit in self.x.UNITS and described:
                    lead = self.t("v_state_short", x="")
                    key = "period_by_value" if described.startswith(lead) else "period_by"
                    return self.t(key, x=described, u=self.x.UNITS[unit][1]), 1
            amounts: dict[str, float] = {}
            for unit in ("weeks", *self.x.UNITS):
                raw = value.get(unit)
                if raw in (None, ""):
                    continue
                try:
                    amounts[unit] = float(raw)
                except TypeError, ValueError:
                    self.codes.append(_dump(value))
                    return None, 1
            if not amounts:
                return None, 1
            days = amounts.pop("weeks", 0) * 7
            if days:
                amounts["days"] = amounts.get("days", 0) + days
            values = [amount for amount in amounts.values() if amount]
            sign = -1 if values and all(amount < 0 for amount in values) else 1
            if sign > 0 and any(amount < 0 for amount in values):
                self.codes.append(_dump(value))
                return None, 1
            return self._units({unit: abs(amount) for unit, amount in amounts.items()}), sign
        return None, 1

    def _seconds(self, total: float) -> str:
        whole = int(total)
        rest: dict[str, Any] = {
            "days": whole // 86400,
            "hours": whole % 86400 // 3600,
            "minutes": whole % 3600 // 60,
            "seconds": whole % 60,
        }
        if total != whole:
            rest["seconds"] = round(total - whole + rest["seconds"], 3)
        return self._units(rest)

    @staticmethod
    def is_zero(value: Any) -> bool:
        """Ob eine Dauer fehlt oder null ist."""
        if value in (None, "", 0, "0"):
            return True
        if isinstance(value, Mapping):
            return all(item in (None, "", 0, "0", 0.0) for item in value.values())
        return isinstance(value, str) and re.fullmatch(r"[-+]?[0:.]+", value.strip()) is not None

    def trigger_ids(self, wanted: Iterable[Any]) -> str:
        """Auslöser-Kennungen mit ihrer Nummer im Handbuch."""
        parts = []
        for item in wanted:
            key = str(item)
            found = self.triggers.get(key)
            if not found:
                parts.append(self.quote(key))
                continue
            number = self.join([str(n) for n in found], "or")
            if key.isdigit():
                parts.append(self.t("trigger_no_only", n=number))
            else:
                parts.append(self.t("trigger_no", x=self.quote(key), n=number))
        return self.join(parts, "or")


# Schritte, die nur andere Schritte umschließen
_FRAME_KINDS = {"choose", "case", "if", "else", "repeat", "parallel", "sequence"}

# Hier stehen Bedingungen und Rechenwege, keine Werte zum Einsetzen.
_CONDITION_KEYS = {
    *("condition", "conditions", "value_template", "if", "while", "until", "wait_template"),
    *("variables", "trigger_variables", "enabled", "alias", "note", "description"),
}


# Wer schon so heißt, ist womöglich andersherum eingerichtet
_OPEN_WORDS = frozenset(
    {"zu", "auf", "offen", "geöffnet", "geoffnet", "geschlossen", "verschlossen", "verriegelt"}
    | {"open", "opened", "closed", "shut", "locked", "unlocked", "kein", "keine", "no", "not"}
    | {"nicht", "frei", "trocken", "free", "dry", "clear", "ok"}
)
_ENTITY_IDS = re.compile(r"\b[a-z_]+\.[a-z0-9_]+\b|\b[0-9a-f]{32}\b")

# Felder, die bei jedem Auslöser nichts am Sinn ändern
_PLAIN_FIELDS = frozenset(
    {"trigger", "platform", "id", "alias", "note", "enabled", "variables", "metadata"}
    | {"options", "target"}
)
# Felder, die der Satz wiedergibt. Was darüber hinausgeht, darf nicht still fehlen.
_TRIGGER_FIELDS = {
    "event": {"event_type", "event_data", "context"},
    "state": {"entity_id", "to", "from", "not_to", "not_from", "for", "attribute"},
    "numeric_state": {"entity_id", "above", "below", "for", "attribute", "value_template"},
    "tag": {"tag_id", "device_id"},
    "mqtt": {"topic", "payload", "value_template", "encoding", "qos"},
    "persistent_notification": {"update_type", "notification_id"},
    "time": {"at", "weekday"},
}

# Längere Bedingungen stehen besser nur im Ablauf.
MAX_CONDITION_TEXT = 260


class _Limit(Exception):
    """Zu viele Schritte."""


class _Part:
    """Ein Teil eines Ablaufs für die Zusammenfassung.

    ``do`` und ``stop`` sind einzelne Schritte, ``cases`` Zweige, von denen höchstens einer
    läuft (``whole``: genau einer), ``parallel`` gleichzeitige und ``repeat`` wiederholte.
    """

    __slots__ = ("branches", "ends", "kind", "may_end", "raw", "size", "whole")

    def __init__(
        self, kind: str, raw: Any, branches: list[list[_Part]] | None = None, whole: bool = False
    ) -> None:
        self.kind = kind
        self.raw = raw
        self.branches = branches or []
        self.whole = whole
        self.size = 1 if not self.branches else sum(p.size for b in self.branches for p in b)
        # Beendet den ganzen Ablauf sicher beziehungsweise womöglich
        self.ends = kind == "stop" or (
            kind == "cases" and whole and all(b and b[-1].ends for b in self.branches)
        )
        self.may_end = self.ends or any(p.may_end for b in self.branches for p in b)


def _is_plain_stop(part: _Part) -> bool:
    return part.kind == "stop" and _mapping(part.raw).get("error") is not True


def _settle(parts: list[_Part]) -> list[_Part]:
    """Bedingungen und Abbrüche mitten im Ablauf auf das beziehen, was danach kommt.

    „Falls G: beenden. Danach A“ heißt: je nach Lage beenden oder A.
    """
    rest: list[_Part] = []  # in umgekehrter Reihenfolge
    for part in reversed(parts):
        after = rest[::-1] if part.kind == "guard" or part.may_end else []
        if part.kind == "guard":
            rest = [_Part("cases", None, [after])] if after else []
        elif part.ends:
            rest = [part]
        elif not part.may_end:
            rest.append(part)
        elif not after:
            ending = _without_stop(part)
            rest = [ending or part] if ending or len(parts) == 1 else []
        else:
            rest = _after_stop(part, after)[::-1]
    return rest[::-1]


def _without_stop(part: _Part) -> _Part | None:
    """Am Ende des Ablaufs ändert ein gewöhnliches „beenden“ nichts mehr."""
    if part.kind != "cases":
        return part
    branches = [b[:-1] if b and _is_plain_stop(b[-1]) else b for b in part.branches]
    return _Part("cases", None, branches, part.whole) if any(branches) else None


def _after_stop(part: _Part, after: list[_Part]) -> list[_Part]:
    if part.kind == "cases":
        closed = [b for b in part.branches if b and b[-1].ends]
        going_on = [b for b in part.branches if not (b and b[-1].ends)]
        # „if“ ohne „else“ hat schon einen leeren Zweig, „choose“ ohne „default“ ebenso.
        if len(going_on) == 1 and closed and not any(p.may_end for p in going_on[0]):
            return [_Part("cases", None, [*closed, [*going_on[0], *after]], True)]
    return [part, _Part("cases", None, [after])]


@dataclass
class _Budget:
    """Wie viele Schritte eine Zusammenfassung noch nennen darf und was wegfiel."""

    left: int
    fillers: bool = False
    rest: int = 0
    unsure: bool = False


class _Explainer(Phrases):
    """Übersetzt ein einzelnes Objekt."""

    def __init__(self, names: Mapping[str, str] | None, language: Any) -> None:
        super().__init__(names, language)
        self.steps: list[dict[str, Any]] = []
        # Eingesetzte Vorlagen enthalten ``use_blueprint`` nicht mehr, die Quelle nennt sie noch
        self.blueprint_path: str | None = None
        self.skipped = 0
        self.useful: list[bool] = []
        self.never = 0  # Schritte, die mit den Einstellungen nie laufen
        self.variables: dict[str, Any] = {}

    def learn_names(self, config: Mapping[str, Any], kind: str) -> None:
        """Angaben beim Aufruf, Zwischenwerte und feste Einstellungen kennenlernen."""
        names: dict[str, tuple[str, str]] = {}

        def visit(node: Any, depth: int) -> None:
            if depth > 40:
                return
            if isinstance(node, Mapping):
                for key in ("variables", "trigger_variables"):
                    for name in _mapping(node.get(key)):
                        names.setdefault(str(name), ("var", self.quote(name)))
                if isinstance(answer := node.get("response_variable"), str):
                    names.setdefault(answer, ("var", self.quote(answer)))
                for key, value in node.items():
                    if key not in ("data", "service_data"):
                        visit(value, depth + 1)
            elif isinstance(node, (list, tuple)):
                for value in node:
                    visit(value, depth + 1)

        visit(config, 0)
        for name, field in _mapping(config.get("fields")).items():
            names[str(name)] = ("field", self.quote(_mapping(field).get("name") or name))
        self.variable_names = names
        # Bei einem Skript kann der Aufrufer jede Variable überschreiben.
        if kind not in ("automation", "script"):
            return
        for name, raw in constant_variables(config, kind):
            if not _has_template(raw):
                self.constants[name] = raw
            elif isinstance(raw, str):
                value = self.reader.known(raw)
                if isinstance(value, (list, bool, int)) or value in ("true", "false"):
                    self.constants[name] = value
                elif found := self.reader.targets(raw):
                    if found[0]:
                        self.reachable[name] = found
                    else:
                        self.constants[name] = []

    def normalize(self, node: Any, depth: int = 0) -> Any:
        """``enabled`` als Wahrheitswert, soweit er feststeht; sonst bleibt die Vorlage."""
        if depth > 60:
            return node
        if isinstance(node, (list, tuple)):
            return [self.normalize(x, depth + 1) for x in node]
        if not isinstance(node, Mapping):
            return node
        out = {k: self.normalize(v, depth + 1) for k, v in node.items()}
        if isinstance(value := node.get("enabled"), str):
            known = self.reader.known(value) if is_template(value) else value
            word = str(known).strip().lower()
            if word in ("true", "yes", "on", "1", "enable"):
                out["enabled"] = True
            elif word in ("false", "no", "off", "0", "disable"):
                out["enabled"] = False
        return out

    @staticmethod
    def _settled(item: Any) -> bool:
        """Sicher eingeschaltet; ``enabled`` als offene Vorlage zählt nicht."""
        return not isinstance(item, Mapping) or item.get("enabled", True) is True

    # -- Ziele --------------------------------------------------------------------------------

    def subject(self, entities: Any, match_all: bool = False) -> str:
        """Subjekt in der Einzahl: „‚A‘ oder ‚B‘“ bzw. „jedes von ‚A‘, ‚B‘ und ‚C‘“."""
        items = _csv(entities)
        if not items:
            for item in _as_list(entities):
                if is_template(item):
                    self.codes.append(_dump(item))
                    return self.t("from_template")
                if isinstance(item, Mapping):
                    return self.plain_value(item)
            return self.t("entity_unknown")
        if items == ["all"]:
            return self.t("all_entities")
        names = [self.entity(item) for item in items]
        if len(names) == 1:
            return names[0]
        limit = 2 if self.short else MAX_LIST
        if match_all:
            if len(names) == 2:
                return self.t("both_of", a=names[0], b=names[1])
            return self.t("each_of", x=self.join(names, "and", limit))
        return self.join(names, "or", limit)

    def _groups(self, target: Mapping[str, Any]) -> list[str]:
        """Bereiche, Etagen und Label eines Ziels als Ortsangaben."""
        parts = []
        if areas := _csv(target.get("area_id")):
            names = [self._named("area", x, "area_unknown") for x in areas]
            key = "in_area" if len(names) == 1 else "in_areas"
            parts.append(self.t(key, x=self.join(names, "and", MAX_LIST)))
        if floors := _csv(target.get("floor_id")):
            names = [self._named("floor", x, "area_unknown") for x in floors]
            parts.append(self.t("on_floor", x=self.join(names, "and", MAX_LIST)))
        if labels := _csv(target.get("label_id")):
            names = [self._named("label", x, "area_unknown") for x in labels]
            parts.append(self.t("with_label", x=self.join(names, "and", MAX_LIST)))
        return parts

    @staticmethod
    def _normal_target(target: Any) -> Mapping[str, Any]:
        """Ziel auch dann als Wörterbuch, wenn es nur ein Text ist."""
        if isinstance(target, Mapping):
            return target
        if isinstance(target, (str, list, tuple)) and target:
            return {"entity_id": target}
        return {}

    def target(self, raw: Any, domain: str = "") -> str:
        """Ziel einer Aktion: „‚A‘ und ‚B‘“, „alle Lichter im Bereich ‚Küche‘“."""
        if is_template(raw):
            return self._dynamic_target(raw)
        target = self._normal_target(raw)
        noun = self.noun("" if domain in _ANY_DOMAIN else domain)
        parts: list[str] = []
        entities = target.get("entity_id")
        for item in _as_list(entities):
            if is_template(item):
                parts.append(self._dynamic_target(item))
            elif isinstance(item, Mapping):
                parts.append(self.plain_value(item))
        for item in _csv(entities):
            if item == "all":
                parts.append(noun)
            elif item != "none":
                parts.append(self.entity(item))
        for item in _csv(target.get("device_id")):
            parts.append(self.device(item))
        for key in ("area_id", "floor_id", "label_id", "device_id"):
            for item in _as_list(target.get(key)):
                if is_template(item):
                    parts.append(self._dynamic_target(item))
        parts.extend(f"{noun} {group}" for group in self._groups(target))
        return self.join(parts, "and", 2 if self.short else MAX_LIST)

    def _dynamic_target(self, template: str) -> str:
        """Kann das Template nur wenige bekannte Entitäten liefern, werden sie genannt."""
        self.codes.append(_dump(template))
        if names := self.reader.named(template):
            shown = self.join([self.quote(x) for x in names], "or", MAX_LIST)
            return self.t("target_named", x=shown)
        if re.fullmatch(r"\{\{\s*this\.entity_id\s*\}\}", template.strip()):
            return self.t("target_self")
        plain = re.fullmatch(r"\{\{\s*(\w+)\s*\}\}", template.strip())
        if plain and (found := self.reachable.get(plain.group(1))):
            shown = self.join([self.entity(x) for x in found[0]], "and", MAX_LIST)
            if not found[1]:
                return shown
            return self.t("target_if", x=shown, z=self.state_name("", found[1]))
        if (short := self.reader.value(template)) and short.startswith("["):
            return self.t("target_from", x=short.strip("[]"))
        result = outcome(template, self.variables)
        if result is None or not result.complete or len(result.entities) > MAX_LIST:
            return self.t("from_template")
        names = [self.entity(item) for item in result.entities]
        if not result.choice or len(names) == 1:
            return self.join(names)
        return self.t("template_choice", x=self.join(names, "or"))

    def _purpose_subject(
        self, target: Any, domain: str, behavior: str, quantity: str | None
    ) -> str:
        """Subjekt für zweckbezogene Auslöser und Bedingungen."""
        target = self._normal_target(target)
        for value in target.values():
            for item in _as_list(value):
                if is_template(item):
                    self.codes.append(_dump(item))
        match_all = behavior == "all"
        parts: list[str] = []
        if _csv(target.get("entity_id")):
            parts.append(self.subject(target.get("entity_id"), match_all))
        for device in _csv(target.get("device_id")):
            parts.append(self.device(device))
        groups = self._groups(target)
        if quantity:
            named = self.join(parts, "or", MAX_LIST)
            pieces = [self.t("of", q=quantity, s=named)] if named else []
            pieces.extend(f"{quantity} {group}" for group in groups)
            return self.join(pieces, "or") or quantity
        noun = self.noun(domain, "each" if match_all else "one")
        parts.extend(f"{noun} {group}" for group in groups)
        return self.join(parts, "or", MAX_LIST) or noun

    # -- Werte --------------------------------------------------------------------------------

    def _limit_value(self, value: Any) -> tuple[str, str]:
        """Schwelle im Akkusativ und Dativ; Entitäten werden benannt."""
        if isinstance(value, str):
            text = value.strip()
            if text.startswith(_THRESHOLD_ENTITY) and _ENTITY_ID.match(text):
                name = self.entity(text)
                return self.t("value_acc", x=name), self.t("value_dat", x=name)
            if re.fullmatch(r"-?\d+(\.\d+)?", text):
                return self.number(text), self.number(text)
        if _is_number(value):
            return self.number(value), self.number(value)
        text = self.plain_value(value)
        return text, text

    def _threshold(self, raw: Any) -> tuple[str, list[tuple[str, str]]] | None:
        """Schwelle zweckbezogener Auslöser: Art und Werte."""
        if _is_number(raw) or isinstance(raw, str):
            return None
        data = _mapping(raw)
        kind = data.get("type")
        if kind == "any":
            return "any", []
        keys = {
            "above": ("value",),
            "below": ("value",),
            "between": ("value_min", "value_max"),
            "outside": ("value_min", "value_max"),
        }.get(str(kind))
        if keys is None:
            return None
        values = []
        for key in keys:
            entry = _mapping(data.get(key))
            choice = entry.get("active_choice") or ("entity" if "entity" in entry else "number")
            if choice not in entry:
                return None
            acc, dat = self._limit_value(entry[choice])
            unit = entry.get("unit_of_measurement")
            if choice == "number" and isinstance(unit, str) and unit:
                acc = dat = f"{acc} {unit}"
            values.append((acc, dat))
        return str(kind), values

    def _unit(self, raw: Mapping[str, Any]) -> str:
        """Gemeinsame Einheit der Entitäten; bei Attributen und Vorlagen ist sie unbekannt."""
        if raw.get("attribute") or raw.get("value_template"):
            return ""
        units = {self._lookup(f"unit:{x}") or "" for x in _csv(raw.get("entity_id"))}
        return units.pop() if len(units) == 1 else ""

    def _range_clause(
        self, subject: str, above: Any, below: Any, crossing: bool, unit: str = ""
    ) -> str:
        """Zahlenvergleich als Ereignis („steigt“) oder als Zustand („liegt“)."""
        case = 0 if crossing else 1
        a = self._limit_value(above)[case] if above is not None else ""
        b = self._limit_value(below)[case] if below is not None else ""
        if unit:
            a, b = (
                f"{x} {unit}" if _is_number(raw) and x else x for x, raw in ((a, above), (b, below))
            )
        if above is not None and below is not None:
            return self.t("enters" if crossing else "between", s=subject, a=a, b=b)
        if above is not None:
            return self.t("rises" if crossing else "above", s=subject, a=a)
        return self.t("falls" if crossing else "below", s=subject, b=b)

    def _stay(self, clause: str, raw: Any) -> str:
        """Hängt „und 5 Minuten so bleibt“ an."""
        if self.is_zero(raw):
            return clause
        duration, _sign = self.period(raw)
        if duration is None:
            return self.t("stays_template", x=clause)
        return self.t("stays", x=clause, d=duration)

    def _shift(self, moment: str, raw: Any, before: str, after: str, kind: Any = None) -> str:
        """„30 Minuten vor …“; ohne Versatz unverändert."""
        if self.is_zero(raw):
            return ""
        duration, sign = self.period(raw)
        if duration is None:
            return self.t("details", x=moment, d=self.t("template_duration"))
        if kind == "before":
            sign = -abs(sign)
        return self.t(before if sign < 0 else after, d=duration, x=moment)

    # -- Auslöser -----------------------------------------------------------------------------

    def trigger(self, raw: Any) -> str:
        """Auslöser als Satzanfang ohne Großbuchstaben: „wenn …“, „um 07:00 Uhr“."""
        if not isinstance(raw, Mapping):
            self.codes.append(_dump(raw))
            return self.t("when", x=self.t("unknown_trigger", x="…"))
        kind = str(raw.get("trigger") or raw.get("platform") or "?")
        handler = getattr(self, f"_trigger_{kind}", None) if kind.isidentifier() else None
        if handler is not None:
            clause, own_lead = handler(raw)
            text = clause if own_lead else self.t("when", x=clause)
            known = _TRIGGER_FIELDS.get(kind)
            if known is not None and set(raw) - known - _PLAIN_FIELDS:
                self.codes.append(_dump(raw))
                text = f"{text} ({self.t('more_limits')})"
            return text
        return self._purpose_trigger(kind, raw)

    def _unknown_trigger(self, kind: str, raw: Mapping[str, Any]) -> str:
        rest = {k: v for k, v in raw.items() if k not in _NOT_DATA}
        self.codes.append(_dump(rest))
        return self.t("when", x=self.t("unknown_trigger", x=self.tech(kind)))

    def _trigger_state(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        entities = _csv(raw.get("entity_id"))
        first = entities[0] if entities else ""
        subject = self.subject(raw.get("entity_id"))
        attribute = raw.get("attribute")
        if attribute:
            subject = self.t("attribute_of", a=self.tech(attribute), s=subject)
            first = ""

        def values(key: str) -> str:
            items = [x for x in _as_list(raw.get(key)) if x is not None]
            return self.join([self.state_name(first, x) for x in items], "or", 6)

        to, from_, not_to, not_from = (values(k) for k in ("to", "from", "not_to", "not_from"))
        if to and from_:
            clause = self.t("from_to", s=subject, from_=from_, to=to)
        elif to and not_from:
            clause = self.t("not_from_to", s=subject, from_=not_from, to=to)
        elif to:
            clause = self.t("to", s=subject, to=to)
        elif from_ and not_to:
            clause = self.t("from_not_to", s=subject, from_=from_, to=not_to)
        elif from_:
            clause = self.t("from", s=subject, from_=from_)
        elif not_to and not_from:
            clause = self.t("not_from_not_to", s=subject, from_=not_from, to=not_to)
        elif not_to:
            clause = self.t("not_to", s=subject, to=not_to)
        elif not_from:
            clause = self.t("not_from", s=subject, from_=not_from)
        elif "to" in raw or "from" in raw or attribute:
            clause = self.t("changes", s=subject)
        else:
            domains = {x.split(".")[0] for x in entities}
            only = domains.pop() if len(domains) == 1 else ""
            key = {"button": "pressed", "input_button": "pressed", "scene": "activated"}
            clause = self.t(
                key.get(only) or ("fired" if only == "event" else "changes_any"), s=subject
            )
        return self._stay(clause, raw.get("for")), False

    def _trigger_numeric_state(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        subject = self._numeric_subject(raw)
        above, below = raw.get("above"), raw.get("below")
        if above is None and below is None:
            return self.t("changes", s=subject), False
        clause = self._range_clause(subject, above, below, True, self._unit(raw))
        return self._stay(clause, raw.get("for")), False

    def _numeric_subject(self, raw: Mapping[str, Any], match_all: bool = False) -> str:
        subject = self.subject(raw.get("entity_id"), match_all)
        if raw.get("attribute"):
            subject = self.t("attribute_of", a=self.tech(raw["attribute"]), s=subject)
        if raw.get("value_template"):
            self.codes.append(_dump(raw["value_template"]))
            subject = self.t("computed_of", s=subject)
        return subject

    def _trigger_time(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        parts = []
        clocks = []
        for item in _as_list(raw.get("at")):
            if isinstance(item, str) and _CLOCK.match(item.strip()):
                clocks.append(self.clock(item))
            elif isinstance(item, str) and _ENTITY_ID.match(item.strip()):
                parts.append(self.t("at_entity", x=self.entity(item)))
            elif isinstance(item, Mapping) and item.get("entity_id"):
                name = self.entity(item["entity_id"])
                shifted = self._shift(
                    self.t("at_entity_dat", x=name),
                    item.get("offset"),
                    "offset_before",
                    "offset_after",
                )
                parts.append(shifted or self.t("at_entity", x=name))
            elif is_template(item):
                self.codes.append(_dump(item))
                parts.append(self.t("template_time"))
            else:
                parts.append(self.t("at_times_raw", x=self.plain_value(item)))
        if clocks:
            parts.insert(0, self.t("at_time", x=self.join(clocks, "and")))
        text = self.join(parts, "or") or self.t("at_times_raw", x=self.tech("?"))
        if days := self._weekdays(raw.get("weekday")):
            text = self.t("on_weekdays", x=text, d=days)
        return text, True

    def _weekdays(self, raw: Any, word: str = "and") -> str:
        days = [str(day).lower() for day in _as_list(raw)]
        chosen = [day for day in _WEEK if day in days]
        if not chosen or len(chosen) == 7:
            return ""
        if tuple(chosen) == _WORKDAYS:
            return self.t("days_range")
        return self.join([self.x.WEEKDAYS[day] for day in chosen], word)

    def _trigger_time_pattern(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        given = {
            key: str(raw[key]).strip()
            for key in ("hours", "minutes", "seconds")
            if raw.get(key) is not None
        }
        text = self._pattern(given)
        if text is None:
            parts = [self.t(f"pattern_{key}", x=self.tech(value)) for key, value in given.items()]
            text = self.t("pattern_raw", x=self.join(parts) or "?")
        return text, True

    def _pattern(self, given: dict[str, str]) -> str | None:
        """Zeitmuster in Worten, wenn der Takt gleichmäßig ist."""
        hours, minutes, seconds = (given.get(k) for k in ("hours", "minutes", "seconds"))

        def step(value: str | None, whole: int) -> int | None:
            match = re.fullmatch(r"/(\d{1,2})", value or "")
            number = int(match.group(1)) if match else 0
            return number if number and whole % number == 0 else None

        def every(number: int, unit: str) -> str:
            one, many = self.x.UNITS[unit]
            if number == 1:
                return self.t("every_one", u=one)
            return self.t("every", n=number, u=many)

        def fixed(value: str | None, top: int) -> int | None:
            return int(value) if value and value.isdigit() and int(value) < top else None

        if seconds is not None and hours is None and minutes in (None, "*"):
            if number := step(seconds, 60):
                return every(number, "seconds")
            if seconds == "*":
                return every(1, "seconds")
            second = fixed(seconds, 60)
            if second is not None:
                return self.t("every_minute_at", s=second) if second else every(1, "minutes")
            return None
        if seconds is not None and fixed(seconds, 60) != 0:
            return None
        if minutes is not None:
            number = 1 if minutes == "*" else step(minutes, 60)
            if number:
                base = every(number, "minutes")
                if hours in (None, "*"):
                    return base
                hour = fixed(hours, 24)
                if hour is None:
                    return None
                return self.t(
                    "in_hour",
                    x=base,
                    a=self.clock(f"{hour:02d}:00"),
                    b=self.clock(f"{(hour + 1) % 24:02d}:00"),
                )
            minute = fixed(minutes, 60)
            if minute is None:
                return None
            if hours in (None, "*"):
                if minute:
                    return self.t("every_hour_at", m=minute)
                return self.t("every_hour_full")
            hour = fixed(hours, 24)
            if hour is not None:
                return self.t("at_time", x=self.clock(f"{hour:02d}:{minute:02d}"))
            if minute:
                return None
        if hours is not None:
            number = 1 if hours == "*" else step(hours, 24)
            if number == 1:
                return self.t("every_hour_full")
            if number:
                return self.t("every_n_hours", n=number)
            hour = fixed(hours, 24)
            if hour is not None:
                return self.t("at_time", x=self.clock(f"{hour:02d}:00"))
        return None

    def _trigger_sun(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        event = "sunrise" if raw.get("event") == "sunrise" else "sunset"
        if raw.get("event") not in ("sunrise", "sunset"):
            return self._unknown_trigger("sun", raw), True
        shifted = self._shift(self.t(event), raw.get("offset"), "offset_before", "offset_after")
        return shifted or self.t(f"{event}_at"), True

    def _trigger_homeassistant(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        event = raw.get("event")
        if event not in ("start", "shutdown"):
            return self._unknown_trigger("homeassistant", raw), True
        return self.t("ha_start" if event == "start" else "ha_stop"), True

    def _trigger_zone(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        key = "zone_leave" if raw.get("event") == "leave" else "zone_enter"
        zone = self.entity(raw.get("zone") or "?")
        return self.t(key, s=self.subject(raw.get("entity_id")), z=zone), False

    def _trigger_calendar(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        key = "calendar_end" if raw.get("event") == "end" else "calendar_start"
        clause = self.t(key, s=self.subject(raw.get("entity_id")))
        shifted = self._shift(
            clause, raw.get("offset"), "calendar_offset_before", "calendar_offset_after"
        )
        return (shifted, True) if shifted else (clause, False)

    def _trigger_mqtt(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        data = {**_mapping(raw.get("options")), **raw}
        topic = self.plain_value(data.get("topic") or "?")
        if data.get("value_template"):
            self.codes.append(_dump(data["value_template"]))
        if data.get("payload") not in (None, ""):
            return self.t("mqtt_payload", x=topic, p=self.plain_value(data["payload"])), False
        return self.t("mqtt", x=topic), False

    def _trigger_webhook(self, _raw: Mapping[str, Any]) -> tuple[str, bool]:
        return self.t("webhook"), False

    def _trigger_tag(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        names = [
            self.quote(self._lookup(f"tag.{tag}", f"tag:{tag}", str(tag)) or tag)
            for tag in _csv(raw.get("tag_id"))
        ]
        text = self.t("tag", x=self.join(names, "or") or "?")
        if devices := _csv(raw.get("device_id")):
            text = self.t("tag_at", x=text, d=self.join([self.device(x) for x in devices], "or"))
        return text, False

    def _trigger_conversation(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        sentences = [self.tech(x) for x in _as_list(raw.get("command"))]
        limit = 2 if self.short else 8
        return self.t("sentence", x=self.join(sentences, "or", limit) or "?"), False

    def _trigger_event(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        names = [self.plain_value(x) for x in _as_list(raw.get("event_type"))]
        name = self.join(names, "or", 6) or "?"
        users = _csv(_mapping(raw.get("context")).get("user_id"))
        if users:
            known = [self.quote(n) for x in users if (n := self._lookup(f"user:{x}"))]
            if rest := len(users) - len(known):
                known.append(self.t("user_one" if rest == 1 else "user_more", n=rest))
            who = self.join(known, "or", 6)
            clause = self._trigger_event({k: v for k, v in raw.items() if k != "context"})[0]
            return self.t("event_by", x=clause, u=who), False
        if data := _mapping(raw.get("event_data")):
            details = self._pairs(data)
            return self.t("event_with", x=name, d=details), False
        return self.t("event", x=name), False

    def _trigger_persistent_notification(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        kinds = _csv(raw.get("update_type"))
        key = "notification"
        if kinds == ["added"]:
            key = "notification_added"
        elif kinds == ["removed"]:
            key = "notification_removed"
        text = self.t(key)
        if (wanted := raw.get("notification_id")) is not None:
            text = f"{text} ({self.t('with_id', x=self.plain_value(wanted))})"
        return text, False

    def _trigger_geo_location(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        key = "geo_leave" if raw.get("event") == "leave" else "geo_enter"
        source = self.tech(raw.get("source") or "?")
        return self.t(key, x=source, z=self.entity(raw.get("zone") or "?")), False

    def _trigger_litejet(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        return self.t("litejet", x=self.plain_value(raw.get("number"))), False

    def _trigger_template(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        template = raw.get("value_template")
        clause = self.reader.condition(template) if isinstance(template, str) else None
        if clause:
            clause = self.t("becomes_case", x=clause)
        else:
            self.codes.append(_dump(template))
            clause = self.t("template_becomes_true")
        return self._stay(clause, raw.get("for")), False

    def _trigger_device(self, raw: Mapping[str, Any]) -> tuple[str, bool]:
        kind = str(raw.get("type") or "")
        subject = self._device_subject(raw)
        entity = raw.get("entity_id")
        if kind == "value" or raw.get("above") is not None or raw.get("below") is not None:
            quantity = self.x.DEVICE_QUANTITIES.get(kind)
            named = self.t("of", q=quantity, s=subject) if quantity else subject
            if raw.get("above") is not None or raw.get("below") is not None:
                clause = self._range_clause(named, raw.get("above"), raw.get("below"), True)
                if not quantity and kind:
                    clause = self.t("details", x=clause, d=self.tech(kind))
                return self._stay(clause, raw.get("for")), False
        if kind in self.x.BUTTON_PRESSES and (raw.get("subtype") or not entity):
            press = self.x.BUTTON_PRESSES[kind]
            if raw.get("subtype"):
                button = self.tech(raw["subtype"])
                return self.t("device_button", s=subject, b=button, x=press), False
            return self.t("device_button_plain", s=subject, x=press), False
        subtype = raw.get("subtype")
        if kind == "action" and subtype in self.x.BUTTON_PRESSES:
            press = self.x.BUTTON_PRESSES[subtype]
            return self.t("device_button_plain", s=subject, x=press), False
        if kind in self.x.DEVICE_TRIGGERS and not subtype:
            clause = self.fill(self.x.DEVICE_TRIGGERS[kind], s=subject)
            if kind == "hvac_mode_changed" and raw.get("to"):
                clause = self.fill(
                    self.x.TRIGGERS["climate.hvac_mode_changed"],
                    s=subject,
                    hvac_mode=self._option("hvac_mode", raw["to"]),
                )
            return self._stay(clause, raw.get("for")), False
        if kind in self.x.DEVICE_QUANTITIES and not subtype:
            quantity = self.x.DEVICE_QUANTITIES[kind]
            clause = self.t("changes", s=self.t("of", q=quantity, s=subject))
            return self._stay(clause, raw.get("for")), False
        if not kind:
            self.codes.append(_dump(raw))
        name = self.tech(f"{kind}: {subtype}" if subtype else kind or "?")
        return self._stay(self.t("device_event", s=subject, x=name), raw.get("for")), False

    def _device_subject(self, raw: Mapping[str, Any]) -> str:
        """Entität, wenn sie einen Namen hat, sonst das Gerät."""
        entity = raw.get("entity_id")
        if isinstance(entity, str) and (
            self._lookup(entity) or (_ENTITY_ID.match(entity) and not raw.get("device_id"))
        ):
            return self.entity(entity)
        return self.device(raw.get("device_id") or "")

    def _purpose_trigger(self, kind: str, raw: Mapping[str, Any]) -> str:
        """Zweckbezogene Auslöser wie ``light.turned_on``."""
        options = dict(_mapping(raw.get("options")))
        behavior = str(options.pop("behavior", "") or "")
        behavior = {"any": "each", "last": "all"}.get(behavior, behavior)
        hold = options.pop("for", None)
        offset, offset_type = (
            options.pop("offset", None),
            options.pop("offset_type", None),
        )
        threshold = options.pop("threshold", None)
        domain = kind.split(".")[0]
        target = raw.get("target") or {
            key: raw.get(key, options.pop(key, None))
            for key in ("entity_id", "device_id")
            if raw.get(key) or options.get(key)
        }
        phrase = self.x.TRIGGERS.get(kind)
        quantity = None
        if phrase is None and "." in kind:
            quantity = self._quantity(kind, ("changed", "crossed_threshold"))
        if quantity is not None:
            subject = self._purpose_subject(target, domain, "", quantity)
            clause = self._threshold_clause(subject, threshold, kind.endswith("_threshold"))
        elif phrase is not None:
            subject = self._purpose_subject(target, self._purpose_noun(kind), "", None)
            clause = self._fill(phrase, subject, options)
        elif domain in ("samsungtv", "lg_netcast") and kind.endswith("turn_on"):
            clause = self.t("tv_turn_on", s=self._purpose_subject(target, "webostv", "", None))
        else:
            return self._unknown_trigger(kind, raw)
        clause = self._stay(clause, hold)
        if behavior in ("first", "all") and self._several(target):
            clause = self.t(f"behavior_{behavior}", x=clause)
        shifted = self._shift(
            clause,
            offset,
            "calendar_offset_before",
            "calendar_offset_after",
            offset_type,
        )
        return shifted or self.t("when", x=clause)

    def _several(self, target: Any) -> bool:
        target = self._normal_target(target)
        grouped = any(target.get(key) for key in ("area_id", "floor_id", "label_id", "device_id"))
        return grouped or len(_csv(target.get("entity_id"))) > 1

    @staticmethod
    def _purpose_noun(kind: str) -> str:
        domain, _, key = kind.partition(".")
        if domain == "cover":
            return next((x for x in _COVER_KINDS if key.startswith(x)), "cover")
        return domain

    def _quantity(self, kind: str, endings: tuple[str, ...]) -> str | None:
        """Messgröße zu „temperature.crossed_threshold“ oder „climate.is_target_humidity“."""
        domain, _, key = kind.partition(".")
        key = key.removeprefix("is_")
        for ending in endings:
            if key == ending:
                key = ""
            elif key.endswith(f"_{ending}"):
                key = key[: -len(ending) - 1]
            else:
                continue
            return self.x.QUANTITIES.get(f"{domain}.{key}" if key else domain)
        return self.x.QUANTITIES.get(f"{domain}.{key}")

    def _threshold_clause(self, subject: str, raw: Any, crossing: bool) -> str:
        parsed = self._threshold(raw)
        if parsed is None or parsed[0] == "any":
            if parsed is None and raw not in (None, {}):
                self.codes.append(_dump(raw))
            return self.t("value_changes", s=subject)
        kind, values = parsed
        if crossing:
            acc = [value[0] for value in values]
            if kind == "above":
                return self.t("rises", s=subject, a=acc[0])
            if kind == "below":
                return self.t("falls", s=subject, b=acc[0])
            key = "enters" if kind == "between" else "leaves"
            return self.t(key, s=subject, a=acc[0], b=acc[1])
        low, high = values[0][1], values[-1][1]
        return self.t(f"new_{kind}", s=subject, a=low, b=high)

    def _level_clause(self, subject: str, kind: str, values: list[tuple[str, str]]) -> str:
        dat = [value[1] for value in values]
        if kind == "above":
            return self.t("above", s=subject, a=dat[0])
        if kind == "below":
            return self.t("below", s=subject, b=dat[0])
        return self.t(kind, s=subject, a=dat[0], b=dat[1])

    def _option(self, key: str, value: Any) -> str:
        """Auswahlwert einer Option in Worten."""
        parts = []
        for item in _as_list(value):
            if key == "remaining":
                duration, _ = self.period(item)
                return duration or self.t("template_duration")
            if key == "zone":
                parts.append(self.entity(item))
                continue
            label = self.x.OPTION_VALUES.get(f"{key}:{item}")
            if label:
                parts.append(label if key in ("period", "type") else self.quote(label))
            elif isinstance(item, str) and not is_template(item):
                parts.append(self.tech(item) if key == "value" else self.quote(item))
            else:
                parts.append(self.plain_value(item))
        return self.join(parts, "or", 6)

    def _fill(self, phrase: str, subject: str, options: dict[str, Any]) -> str:
        """Setzt Subjekt und Optionen ein; übrige Optionen folgen in Klammern."""
        fields = re.findall(r"\{(\w+)\}", phrase)
        values = {"s": subject}
        for key in fields:
            if key != "s":
                value = options.pop(key, None)
                values[key] = self._option(key, value) if value not in (None, [], "") else "?"
                if values[key] == "?":
                    values[key] = self.tech("…")
        clause = self.fill(phrase, **values)
        rest = {k: v for k, v in options.items() if v is not True and v not in (None, "", [], {})}
        if rest.get("press_count") in ("1", 1):
            del rest["press_count"]
        return self.t("details", x=clause, d=self._pairs(rest)) if rest else clause

    def _pairs(self, data: Mapping[str, Any], limit: int = 8) -> str:
        """„name = Wert“, für Unbekanntes."""
        parts = [
            self.t("variable", k=self._clean(key, MAX_NAME), v=self.plain_value(value))
            for key, value in list(data.items())[:limit]
        ]
        if len(data) > limit:
            self.codes.append(_dump(data))
            parts.append(self.t("more", n=len(data) - limit))
        return ", ".join(parts)

    # -- Bedingungen --------------------------------------------------------------------------

    @staticmethod
    def _logic(raw: Any) -> tuple[str, list[Any]] | None:
        """Art und Teile einer Verknüpfung, auch in Kurzschreibweise."""
        if isinstance(raw, (list, tuple)):
            return "and", list(raw)
        if not isinstance(raw, Mapping):
            return None
        kind = raw.get("condition")
        if isinstance(kind, (list, tuple)):
            return "and", list(kind)
        if kind in _LOGIC:
            return str(kind), _as_list(raw.get("conditions"))
        if kind is None:
            for key in _LOGIC:
                if key in raw:
                    return key, _as_list(raw[key])
        return None

    @staticmethod
    def _active(items: Iterable[Any]) -> list[Any]:
        """Teile ohne die abgeschalteten."""
        return [x for x in items if not (isinstance(x, Mapping) and x.get("enabled") is False)]

    def condition(self, raw: Any, depth: int = 0) -> str:
        """Bedingung als Nebensatz ohne „wenn“."""
        if depth > MAX_DEPTH:
            self.codes.append(_dump(raw))
            return self.t("template_true")
        raw = self._simplify(raw)
        logic = self._logic(raw)
        if logic is not None:
            return self._logic_clause(*logic, depth)
        if isinstance(raw, bool):
            return self.t("always" if raw else "never")
        if isinstance(raw, str):
            return self._template_condition(raw)
        if not isinstance(raw, Mapping):
            self.codes.append(_dump(raw))
            return self.t("unknown_condition", x=self.tech("?"))
        kind = str(raw.get("condition") or "?")
        if is_template(kind):
            return self._template_condition(kind)
        handler = getattr(self, f"_condition_{kind}", None) if kind.isidentifier() else None
        if handler is not None:
            return handler(raw)
        return self._purpose_condition(kind, raw)

    def conditions(self, raw: Any, depth: int = 0) -> str:
        """Liste von Bedingungen, die alle gelten müssen."""
        return self._logic_clause("and", _as_list(raw), depth)

    def _logic_clause(self, kind: str, items: list[Any], depth: int) -> str:
        items = self._active(items)
        if not items:
            return self.t("nothing_configured")
        if kind in ("and", "or"):
            # Was mit den Einstellungen feststeht, muss niemand lesen.
            items = [x for x in items if self._verdict(x) is not (kind == "and")] or items
        parts = []
        for item in items:
            clause = self.condition(item, depth + 1)
            logic = self._logic(item)
            if len(items) > 1 and (
                (logic is not None and len(self._active(logic[1])) > 1)
                or self._is_compound(item, kind)
            ):
                clause = f"({clause})"
            parts.append(clause)
        if kind == "not":
            if len(parts) == 1:
                simple = items[0]
                if (
                    isinstance(simple, Mapping)
                    and simple.get("condition") == "state"
                    and self.is_zero(simple.get("for"))
                ):
                    return self._condition_state(simple, negate=True)
                return self.t("not_true", x=parts[0])
            return self.t("none_true_inline", x="; ".join(parts))
        if len(parts) > 2:
            word = self.t("and" if kind == "and" else "or")
            return f"{', '.join(parts[:-1])} {word} {parts[-1]}"
        return self.join(parts, "and" if kind == "and" else "or")

    def _is_compound(self, item: Any, kind: str) -> bool:
        """Eine Bedingung, deren Satz ein anderes Bindewort enthält als die Liste um sie herum."""
        if isinstance(item, str):
            return self.reader.is_joined(item, kind)
        raw = _mapping(item)
        if raw.get("condition") == "template":
            return self.reader.is_joined(str(raw.get("value_template") or ""), kind)
        given = sum(1 for key in ("after", "before", "weekday") if raw.get(key))
        return kind != "and" and raw.get("condition") in ("time", "sun") and given > 1

    def _verdict(self, raw: Any) -> bool | None:
        """Ob eine Bedingung mit den festen Einstellungen immer oder nie zutrifft."""
        if not self.constants and self.live is None:
            return None
        if isinstance(raw, str):
            return self.reader.verdict(raw)
        if (logic := self._logic(raw)) is not None:
            kind, items = logic
            found = [self._verdict(x) for x in self._active(items)]
            if not found:
                return True if kind == "and" else None
            if kind == "not":
                return False if True in found else None if None in found else True
            stop = kind == "or"
            return stop if stop in found else None if None in found else not stop
        if isinstance(raw, Mapping) and raw.get("condition") == "template":
            template = raw.get("value_template")
            return self.reader.verdict(template) if isinstance(template, str) else None
        if isinstance(raw, Mapping) and raw.get("condition") == "trigger" and self.live:
            wanted = {str(x) for x in _as_list(raw.get("id"))}
            if not wanted & self.live:
                return False
            return True if self.live <= wanted else None
        return None

    def _simplify(self, raw: Any, depth: int = 0) -> Any:
        """Verknüpfung ohne die Teile, die mit den Einstellungen ohnehin feststehen."""
        logic = self._logic(raw)
        if logic is None or depth > MAX_DEPTH or _mapping(raw).get("enabled") is False:
            return raw
        kind, items = logic
        idle = kind == "and"  # So ein Teil ändert am Ergebnis nichts.
        rest: list[Any] = []
        for item in items:
            if self._verdict(item) is idle:
                continue
            item = self._simplify(item, depth + 1)
            inner = self._logic(item)
            # „alle von (alle von …)“ ist eine einzige Aufzählung
            same = inner and kind != "not" and inner[0] == kind
            if same and _mapping(item).get("enabled") is not False:
                rest += inner[1]
            else:
                rest.append(item)
        if not rest or (not self.constants and self.live is None):
            return raw
        if kind != "not" and len(rest) == 1:
            return rest[0]
        own = {k: v for k, v in _mapping(raw).items() if k in ("alias", "note", "enabled")}
        return own | {"condition": kind, "conditions": rest}

    def _find_live(self, triggers: list[Any], conditions: list[Any]) -> list[bool]:
        """Welche Auslöser mit den Einstellungen überhaupt etwas bewirken können."""
        if not self.constants:  # Selbst geschrieben: alles zeigen, wie es dasteht.
            return [True] * len(triggers)
        ids: list[str] = []
        for index, raw in enumerate(triggers):
            identifier = _mapping(raw).get("id")
            if is_template(identifier):
                return [True] * len(triggers)
            ids.append(str(index if identifier is None else identifier))
        useful = []
        for raw, identifier in zip(triggers, ids, strict=True):
            data = _mapping(raw)
            kind = data.get("trigger") or data.get("platform")
            empty = kind in ("state", "numeric_state") and data.get("entity_id") == []
            self.live = {identifier}
            off = data.get("enabled") is False
            useful.append(off or not (empty or self._verdict_all(conditions) is False))
        self.live = {
            x
            for x, raw, ok in zip(ids, triggers, useful, strict=True)
            if ok and _mapping(raw).get("enabled") is not False
        }
        if not self.live:  # Dann lieber alles zeigen als ein leeres Blatt.
            self.live = None
            return [True] * len(triggers)
        return useful

    def _fill_in(self, node: Any, depth: int = 0) -> Any:
        """Feste Einstellungen in Zielen und Werten einsetzen: ``{{ lampen }}`` → Lampen."""
        if depth > 40:
            return node
        if isinstance(node, (list, tuple)):
            return [self._fill_in(x, depth + 1) for x in node]
        if not isinstance(node, Mapping):
            return node
        out = {}
        for key, value in node.items():
            if isinstance(value, str) and key not in _CONDITION_KEYS and is_template(value):
                known = self.reader.known(value, only_choice=True)
                fits = known not in (None, [], {}, "") and not isinstance(known, bool)
                fits |= known == [] and key == "entity_id"
                out[key] = known if fits and not _has_template(known) else value
            elif key in _CONDITION_KEYS:
                out[key] = value
            else:
                out[key] = self._fill_in(value, depth + 1)
        return out

    def _verdict_all(self, raw: Any) -> bool | None:
        items = self._active(_as_list(raw))
        found = [self._verdict(x) for x in items]
        return False if False in found else True if found and None not in found else None

    def _amount(self, raw: Any, depth: int = 0) -> int:
        """Grob, wie viele Schritte in einem Ablauf stecken."""
        if depth > MAX_DEPTH:
            return 0
        total = 0
        for item in _as_list(raw):
            data = _mapping(item)
            inner = [data.get(k) for k in ("then", "else", "default", "parallel", "sequence")]
            inner += [_mapping(x).get("sequence") for x in _as_list(data.get("choose"))]
            inner.append(_mapping(data.get("repeat")).get("sequence"))
            total += 1 + sum(self._amount(x, depth + 1) for x in inner if x)
        return total

    def _template_condition(self, template: Any) -> str:
        self.reader.partial = False
        clause = self.reader.condition(template) if isinstance(template, str) else None
        if clause:
            if self.reader.partial:
                self.codes.append(_dump(template))
            return clause
        self.codes.append(_dump(template))
        return self.t("template_true")

    def _condition_template(self, raw: Mapping[str, Any]) -> str:
        return self._template_condition(raw.get("value_template"))

    def _condition_state(self, raw: Mapping[str, Any], negate: bool = False) -> str:
        entities = _csv(raw.get("entity_id"))
        match_all = str(raw.get("match") or "all").lower() != "any"
        subject = self.subject(raw.get("entity_id"), match_all)
        wanted = _as_list(raw.get("state"))
        if raw.get("attribute"):
            subject = self.t("attribute_of", a=self.tech(raw["attribute"]), s=subject)
            shown = [self.plain_value(x) for x in wanted]
            if negate and len(entities) < 2:
                return self.none_of("attr_is", subject, shown, 6)
            clause = self.t("attr_is", s=subject, x=self.join(shown, "or", 6) or self.tech("?"))
            if not self.is_zero(raw.get("for")):
                duration, _ = self.period(raw["for"])
                since = self.t("since", d=duration) if duration else self.t("template_duration")
                clause = f"{clause} ({since})"
            return self.t("not_true", x=clause) if negate else clause
        first = entities[0] if entities else ""
        if (
            len(wanted) == 1
            and isinstance(wanted[0], str)
            and wanted[0].startswith("input_")
            and _ENTITY_ID.match(wanted[0])
        ):
            clause = self.t("same_as", s=subject, x=self.entity(wanted[0]))
            return self.t("not_true", x=clause) if negate else clause
        values = self.join([self.state_name(first, x) for x in wanted], "or", 6)
        if not values:
            values = self.tech("?")
        if negate:
            if len(entities) > 1:
                return self.t("not_true", x=self.t("is", s=subject, x=values))
            return self.none_of("is", subject, [self.state_name(first, x) for x in wanted], 6)
        if not self.is_zero(raw.get("for")):
            duration, _ = self.period(raw["for"])
            if duration is None:
                return self.t("is_for_template", s=subject, x=values)
            return self.t("is_for", s=subject, x=values, d=duration)
        return self.t("is", s=subject, x=values)

    def _condition_numeric_state(self, raw: Mapping[str, Any]) -> str:
        subject = self._numeric_subject(raw, match_all=True)
        if raw.get("above") is None and raw.get("below") is None:
            self.codes.append(_dump(raw))
            return self.t("unknown_condition", x=self.tech("numeric_state"))
        return self._range_clause(
            subject, raw.get("above"), raw.get("below"), False, self._unit(raw)
        )

    def _condition_time(self, raw: Mapping[str, Any]) -> str:
        after, before = raw.get("after"), raw.get("before")
        parts = []

        def is_clock(value: Any) -> bool:
            return isinstance(value, str) and _CLOCK.match(value.strip()) is not None

        if is_clock(after) and is_clock(before):
            parts.append(self.t("time_between", a=self.clock(after), b=self.clock(before)))
        else:
            for value, key, slot in (
                (after, "time_after", "a"),
                (before, "time_before", "b"),
            ):
                if value is None:
                    continue
                if is_clock(value):
                    parts.append(self.t(key, **{slot: self.clock(value)}))
                elif isinstance(value, str) and _ENTITY_ID.match(value.strip()):
                    parts.append(self.t(f"{key}_entity", **{slot: self.entity(value)}))
                else:
                    parts.append(self.t("time_raw", x=self.plain_value(value)))
        if raw.get("weekday"):
            days = self._weekdays(raw["weekday"], "or")
            if days == self.t("days_range"):
                parts.append(self.t("day_range"))
            elif days:
                parts.append(self.t("day_is", x=days))
        return self.join(parts) or self.t("nothing_configured")

    def _condition_sun(self, raw: Mapping[str, Any]) -> str:
        parts = []
        for key in ("after", "before"):
            event = raw.get(key)
            if event not in ("sunrise", "sunset"):
                continue
            shifted = self._shift(
                self.t(event),
                raw.get(f"{key}_offset"),
                "sun_offset_before",
                "sun_offset_after",
            )
            if shifted:
                parts.append(self.t(f"sun_{key}_offset", x=shifted))
            else:
                parts.append(self.t(f"sun_{key}", x=self.t(event)))
        if not parts:
            self.codes.append(_dump(raw))
            return self.t("unknown_condition", x=self.tech("sun"))
        return self.join(parts)

    def _condition_zone(self, raw: Mapping[str, Any]) -> str:
        subject = self.subject(raw.get("entity_id"), True)
        zones = [self.entity(zone) for zone in _csv(raw.get("zone"))]
        return self.t("zone_in", s=subject, z=self.join(zones, "or") or self.tech("?"))

    def _condition_trigger(self, raw: Mapping[str, Any]) -> str:
        return self.t("trigger_was", x=self.trigger_ids(_as_list(raw.get("id"))) or "?")

    def _condition_device(self, raw: Mapping[str, Any]) -> str:
        text = self._device_condition(raw)
        if raw.get("for") is None:
            return text
        duration, _ = self.period(raw["for"])
        since = self.t("since", d=duration) if duration else self.t("template_duration")
        return f"{text} ({since})"

    def _device_condition(self, raw: Mapping[str, Any]) -> str:
        kind = str(raw.get("type") or "")
        subject = self._device_subject(raw)
        quantity = self.x.DEVICE_QUANTITIES.get(kind.removeprefix("is_"))
        if raw.get("above") is not None or raw.get("below") is not None:
            named = self.t("of", q=quantity, s=subject) if quantity else subject
            return self._range_clause(named, raw.get("above"), raw.get("below"), False)
        if kind in self.x.DEVICE_CONDITIONS:
            return self.fill(self.x.DEVICE_CONDITIONS[kind], s=subject)
        if kind == "is_hvac_mode" and raw.get("hvac_mode"):
            mode = self._option("hvac_mode", raw["hvac_mode"])
            return self.fill(self.x.CONDITIONS["climate.is_hvac_mode"], s=subject, hvac_mode=mode)
        if kind == "selected_option" and raw.get("option"):
            option = self._option("option", raw["option"])
            return self.fill(
                self.x.CONDITIONS["select.is_option_selected"], s=subject, option=option
            )
        self.codes.append(_dump({k: v for k, v in raw.items() if k not in _NOT_DATA}))
        return self.t("device_is", s=subject, x=self.tech(kind or "?"))

    def _purpose_condition(self, kind: str, raw: Mapping[str, Any]) -> str:
        """Zweckbezogene Bedingungen wie ``light.is_on``."""
        options = dict(_mapping(raw.get("options")))
        behavior = str(options.pop("behavior", "") or "any")
        hold = options.pop("for", None)
        threshold = options.pop("threshold", None)
        domain = kind.split(".")[0]
        target = raw.get("target") or {
            key: raw.get(key, options.pop(key, None))
            for key in ("entity_id", "device_id")
            if raw.get(key) or options.get(key)
        }
        phrase = self.x.CONDITIONS.get(kind)
        if phrase is not None:
            subject = self._purpose_subject(target, self._purpose_noun(kind), behavior, None)
            clause = self._fill(phrase, subject, options)
        else:
            quantity = self._quantity(kind, ("value",)) if "." in kind else None
            parsed = self._threshold(threshold)
            if quantity is None or parsed is None or parsed[0] == "any":
                self.codes.append(_dump({k: v for k, v in raw.items() if k not in _NOT_DATA}))
                return self.t("unknown_condition", x=self.tech(kind))
            subject = self._purpose_subject(target, domain, behavior, quantity)
            clause = self._level_clause(subject, *parsed)
        if self.is_zero(hold):
            return clause
        duration, _ = self.period(hold)
        return self.t(
            "details",
            x=clause,
            d=self.t("since", d=duration) if duration else self.t("template_duration"),
        )

    # -- Aktionen -----------------------------------------------------------------------------

    def action(self, raw: Any) -> str:
        """Aktion ohne Unterschritte, beginnt mit dem Verb und klein."""
        if isinstance(raw, str):
            # Kurzform „- script.x“ gibt es in HA nicht; Vorlagen sind Bedingungen
            if is_template(raw):
                return self.t("checks", x=self._template_condition(raw))
            self.codes.append(_dump(raw))
            return self.t("unreadable")
        if not isinstance(raw, Mapping):
            self.codes.append(_dump(raw))
            return self.t("unreadable")
        name = self._service_name(raw)
        if name is not None:
            text = self._service(name, raw)
        elif "delay" in raw:
            duration, _ = self.period(raw["delay"])
            text = self.t("waits", d=duration) if duration else self.t("waits_template")
        elif "wait_template" in raw:
            clause = self._template_condition(raw["wait_template"])
            text = self._timeout(self.t("waits_until", x=clause), raw)
        elif "wait_for_trigger" in raw:
            text = self._timeout(self._wait_for(raw["wait_for_trigger"]), raw)
        elif "variables" in raw:
            text = self._variables(_mapping(raw["variables"]))
        elif "event" in raw:
            text = self._event(raw)
        elif "stop" in raw:
            text = self._stop(raw)
        elif "set_conversation_response" in raw:
            response = raw["set_conversation_response"]
            text = self.t("answers", x=self.plain_value(response))
        elif "scene" in raw:
            text = self.t("activates_scene", x=self.subject(raw["scene"]))
        elif "device_id" in raw:
            text = self._device_action(raw)
        else:
            self.codes.append(_dump({k: v for k, v in raw.items() if k not in _NOT_DATA}))
            return self.t("unreadable")
        if not self.short and raw.get("continue_on_error") is True:
            text = self.t("ignore_errors", x=text)
        return text

    @staticmethod
    def _service_name(raw: Mapping[str, Any]) -> str | None:
        for key in ("action", "service", "service_template"):
            if isinstance(raw.get(key), str) and raw[key].strip():
                return raw[key].strip()
        return None

    def _wait_for(self, raw: Any) -> str:
        triggers = [x for x in self._flat_triggers(raw) if self._active([x])]
        parts = [self.trigger(item) for item in triggers]
        if len(parts) == 1:
            lead = self.t("when", x="")
            if parts[0].startswith(lead):
                return self.t("waits_until", x=parts[0][len(lead) :])
            return self.t("waits_for_time", x=parts[0])
        return self.t("waits_for_any", x="; ".join(parts) or "?")

    def _timeout(self, text: str, raw: Mapping[str, Any]) -> str:
        if raw.get("timeout") is None or self.short:
            return text
        duration, _ = self.period(raw["timeout"])
        stops = raw.get("continue_on_timeout") is False
        then = self.t("timeout_stop" if stops else "timeout_go_on")
        if duration is None:
            return self.t("timeout_template", x=text, then=then)
        return self.t("timeout", x=text, d=duration, then=then)

    def _variables(self, variables: Mapping[str, Any]) -> str:
        if self.short:
            names = [self.tech(key) for key in variables]
            return self.t("sets_variables", x=self.join(names, "and", 2))
        return self._assignments(variables, "sets_variables")

    def _assignments(self, variables: Mapping[str, Any], lead: str) -> str:
        parts = []
        in_code = []
        for key, value in variables.items():
            before = len(self.codes)
            if is_template(value) and self.reader.is_yes_no(value):
                self.reader.partial = False
                clause = self.reader.condition(value)
                if clause and not self.reader.partial:
                    name = self._clean(key, MAX_NAME)
                    parts.append(self.t("assign_if", k=name, x=clause))
                    self.flags.add(str(key))
                    continue
            self.flags.discard(str(key))
            text = self.plain_value(value)
            if len(self.codes) > before:
                in_code.append(self._clean(key, MAX_NAME))
            else:
                parts.append(self.t("variable", k=self._clean(key, MAX_NAME), v=text))
        if (more := len(parts) - 20) > 0:
            parts = [*parts[:20], self.t("more", n=more)]
        if len(in_code) > 3:
            named = self.join(in_code, "and", 2)
            parts.append(self.t("assign_many", k=named))
        else:
            parts += [self.t("assign_from_template", k=k) for k in in_code]
        return self.t(lead, x="; ".join(parts) or self.t("nothing"))

    def _event(self, raw: Mapping[str, Any]) -> str:
        name = self.plain_value(raw["event"])
        data = {
            **_mapping(raw.get("event_data")),
            **_mapping(raw.get("event_data_template")),
        }
        if data and not self.short:
            return self.t("fires_event_with", x=name, d=self._pairs(data))
        return self.t("fires_event", x=name)

    def _stop(self, raw: Mapping[str, Any]) -> str:
        reason = raw.get("stop")
        failed = raw.get("error") is True
        if reason in (None, ""):
            text = self.t("stops_error_plain" if failed else "stops")
        else:
            text = self.t("stops_error" if failed else "stops_reason", x=self.plain_value(reason))
        if raw.get("response_variable"):
            text = self.t("stops_response", x=text, v=self.tech(raw["response_variable"]))
        return text

    def _device_action(self, raw: Mapping[str, Any]) -> str:
        kind = str(raw.get("type") or "")
        subject = self._device_subject(raw)
        phrase = self.x.DEVICE_ACTIONS.get(kind)
        used = {
            "device_id",
            "domain",
            "type",
            "entity_id",
            "subtype",
            "metadata",
        } | _NOT_DATA
        rest = {k: v for k, v in raw.items() if k not in used and k != "continue_on_error"}
        if phrase:
            text = self.fill(phrase, s=subject)
        else:
            subtype = raw.get("subtype")
            name = f"{kind}: {subtype}" if subtype else kind or "?"
            text = self.t("device_action", s=subject, x=self.tech(name))
        if rest and not self.short:
            text = self.t("details", x=text, d=self._details(rest))
        return text

    def _service(self, name: str, raw: Mapping[str, Any]) -> str:
        """Aufruf einer Aktion."""
        data: dict[str, Any] = {}
        for key in ("data", "service_data", "data_template", "service_data_template"):
            part = raw.get(key)
            if isinstance(part, Mapping):
                data.update({str(k): v for k, v in part.items()})
            elif is_template(part):
                self.codes.append(_dump(part))
        target = self._collect_target(raw, data)
        if is_template(name) or "." not in name:
            self.codes.append(_dump(name))
            if name.startswith("notify."):
                return self._with_details(self.t("notifies_dynamic"), data)
            shown = self.target(target)
            text = self.t("calls_dynamic_on", t=shown) if shown else self.t("calls_dynamic")
            return self._with_details(text, data)
        name = name.lower()
        if name == "light.turn_on" and any(
            _is_number(data.get(key)) and data[key] == 0 for key in ("brightness", "brightness_pct")
        ):
            # Helligkeit 0 schaltet die Lampe aus
            name = "light.turn_off"
            data = {k: v for k, v in data.items() if k == "transition"}
        if assigned := re.fullmatch(r"homeassistant\.add_\w+_to_(area|label|floor)", name):
            # Der Bereich ist hier das Ziel der Zuordnung, nicht das Geschaltete.
            kind = assigned.group(1)
            place = _mapping(target).get(f"{kind}_id")
            only = {k: v for k, v in _mapping(target).items() if k in ("entity_id", "device_id")}
            shown = self.target(only) or self.t("from_template")
            where = self._dynamic_target(place) if is_template(place) else ""
            where = where or self.t("from_template")
            return self.t("assigns", t=shown, x=self._plain_place(kind, place) or where)
        # Was in einem erreichten Aufruf steht, wirkt auch, selbst wenn der Satz es nicht nennt.
        self.named_ids.update(_ENTITY_IDS.findall(_whole(raw)))
        domain, _, method = name.partition(".")
        first_message = data.get("message")
        phrases = self.x.SERVICES.get(name) or self.x.SERVICES.get(f"{domain}.*")
        if domain == "script" and phrases is None:
            if (entity := raw.get("entity_id")) is None:
                entity = _mapping(raw.get("data")).get("entity_id")
            # Bei Skripten ist „entity_id“ eine Angabe wie jede andere.
            text = self._script_call(name, data | ({"entity_id": entity} if entity else {}))
            data = {}
        elif phrases is None:
            # Allgemeine Sätze nur für ein- und ausschaltbare Domänen
            phrases = self.x.SERVICES.get(f"*.{method}")
            if phrases is not None and (method == "reload" or target or domain in self.x.NOUNS):
                text = self._fill_service(phrases, domain, method, target, data)
            else:
                shown = self.target(target)
                label = self.tech(name)
                text = (
                    self.t("calls_service_on", x=label, t=shown)
                    if shown
                    else self.t("calls_service", x=label)
                )
        else:
            text = self._fill_service(phrases, domain, method, target, data)
        cleared = (
            domain == "notify"
            and method != "send_message"
            and first_message == "clear_notification"
        )
        if cleared:
            where = self.tech(method) if method != "notify" else ""
            text = self.t("clears_notification_on" if where else "clears_notification", x=where)
            data.pop("message", None)
        elif (
            domain == "notify"
            and method not in ("send_message", "persistent_notification")
            and first_message is None
            and not any(
                is_template(raw.get(k))
                for k in ("data", "service_data", "data_template", "service_data_template")
            )
        ):
            self.rejected = True
            text = f"{text} ({self.t('no_message')})"
        if domain == "notify" and not cleared and _is_critical(raw):
            text = self.t("critical", x=text)
        text = self._with_details(text, data)
        if raw.get("response_variable") and not self.short:
            text = self.t("result_as", x=text, v=self.tech(raw["response_variable"]))
        return text

    def _plain_place(self, kind: str, value: Any) -> str:
        items = [x for x in _as_list(value) if isinstance(x, str) and not is_template(x)]
        return self.join([self._named(kind, x, x) for x in items]) if items else ""

    def _with_details(self, text: str, data: Mapping[str, Any]) -> str:
        if self.short or not data:
            return text
        details = self._details(data)
        return self.t("details", x=text, d=details) if details else text

    @staticmethod
    def _collect_target(raw: Mapping[str, Any], data: dict[str, Any]) -> Any:
        """Ziel aus ``target``, ``data.entity_id`` oder der alten Kurzform."""
        target = raw.get("target")
        if is_template(target):
            return target
        merged = dict(_mapping(target))
        for key in ("entity_id", "device_id", "area_id", "floor_id", "label_id"):
            extra = [*_as_list(data.pop(key, None)), *_as_list(raw.get(key))]
            if extra:
                merged[key] = [*_as_list(merged.get(key)), *extra]
        return merged

    def _script_call(self, name: str, data: Mapping[str, Any]) -> str:
        label = self.entity(name)
        if data and not self.short:
            return self.t("calls_script_with", x=label, d=self._pairs(data))
        return self.t("calls_script", x=label)

    def _fill_service(
        self,
        phrases: list[tuple[tuple[str, ...], str]],
        domain: str,
        method: str,
        target: Any,
        data: dict[str, Any],
    ) -> str:
        """Wählt den passenden Satz und verbraucht die eingesetzten Felder."""
        chosen = next(
            (
                (fields, phrase)
                for fields, phrase in phrases
                if all(data.get(field) not in (None, "", [], {}) for field in fields)
            ),
            None,
        )
        shown = self.target(target, domain)
        if chosen is None:
            label = self.tech(f"{domain}.{method}")
            if shown:
                return self.t("calls_service_on", x=label, t=shown)
            return self.t("calls_service", x=label)
        fields, phrase = chosen
        if "{t}" in phrase and not shown:
            # Ohne Ziel wirkt die Aktion auf nichts Bestimmtes; nicht raten
            if domain == "homeassistant" or domain not in self.x.NOUNS:
                return self.t("calls_service", x=self.tech(f"{domain}.{method}"))
            shown = self.t("target_missing")
        if not shown.startswith(self.x.NAME_QUOTES[0]):
            phrase = re.sub(self.x.OWN_NOUN, "{t}", phrase)
        service = self._lookup(f"{domain}.{method}") or method
        values = {
            "t": shown,
            "domain": self.tech(domain),
            "service": self.quote(service),
        }
        for field in fields:
            values[field] = self._field_value(field, data.pop(field))
        return self.fill(phrase, **values)

    def _field_value(self, field: str, value: Any) -> str:
        """Wert eines Felds passend zu seiner Bedeutung."""
        if field == "hvac_mode":
            return self._option("hvac_mode", value)
        if field == "duration":
            duration, _ = self.period(value)
            return duration or self.t("template_duration")
        if field == "time" and isinstance(value, str) and _CLOCK.match(value.strip()):
            return self.clock(value)
        if field == "volume_level" and _is_number(value) and 0 <= value <= 1:
            return self.x.PERCENT.format(n=self.number(round(value * 100, 1)))
        if field == "media_player_entity_id":
            return self.subject(value)
        named = (
            "source",
            "option",
            "preset_mode",
            "fan_mode",
            "swing_mode",
            "mode",
            "name",
        )
        if field in named and isinstance(value, str) and not is_template(value):
            return self.quote(value)
        if field in ("message", "summary", "text", "item") and _is_number(value):
            return self.tech(value)
        return self.plain_value(value)

    def _details(self, data: Mapping[str, Any]) -> str:
        """Zusatzangaben in Klammern, bekannte Felder in Worten."""
        parts = []
        nested = {}
        for key, value in data.items():
            if value in (None, "", {}, []):
                continue
            if key == "data" and isinstance(value, Mapping):
                nested = dict(value)
                continue
            label = self.x.FIELDS.get(key)
            if key == "value" and is_template(value):
                # Sonst entstünde „Wert Wert von …“
                label = "{v}"
            if len(parts) >= 8:
                nested[key] = value
                continue
            shown = self._field_value(key, value)
            if key.endswith("_color") and isinstance(value, (list, tuple)):
                shown = "/".join(self.number(x) for x in value)
            parts.append(label.format(v=shown) if label else self.t("variable", k=key, v=shown))
        if nested:
            self.codes.append(_dump(nested))
            parts.append(self.t("more_details"))
        return ", ".join(parts)

    # -- Schritte -----------------------------------------------------------------------------

    @staticmethod
    def _sentence(text: str) -> str:
        """Satzanfang groß; ein Anführungszeichen vorn bleibt."""
        for index, char in enumerate(text):
            if char.isalpha():
                return text[:index] + char.upper() + text[index + 1 :]
            if char not in "‚‘„“([":
                break
        return text

    def _entities(self, raw: Any, depth: int = 0) -> list[str]:
        """Entitäten, die ein Schritt selbst nennt."""
        found: dict[str, None] = {}
        if depth > 12:
            return []
        if isinstance(raw, Mapping):
            for key, value in raw.items():
                if key in ("action", "service") and isinstance(value, str):
                    if value.startswith("script.") and value.split(".")[1] not in (
                        "turn_on",
                        "turn_off",
                        "toggle",
                        "reload",
                    ):
                        found[value] = None
                    continue
                if key in ("entity_id", "scene", "zone"):
                    for item in _csv(value):
                        if _ENTITY_ID.match(item):
                            found[item] = None
                            continue
                found.update(dict.fromkeys(self._entities(value, depth + 1)))
        elif isinstance(raw, (list, tuple)):
            for item in raw:
                found.update(dict.fromkeys(self._entities(item, depth + 1)))
        elif isinstance(raw, str) and "." in raw and len(raw) < 20000:
            if is_template(raw):
                for item in _STATES_PATH.findall(raw):
                    found[item] = None
            for item in _ENTITY_IN_TEXT.findall(raw):
                if item in self.names:
                    found[item] = None
        return list(found)

    def add(
        self,
        phase: str,
        no: str,
        depth: int,
        make: Callable[[], str],
        source: Any,
        *,
        disabled: bool = False,
        own: Any = None,
        kind: str | None = None,
    ) -> None:
        """Einen Schritt anhängen. Fehler beim Übersetzen werden zu Code."""
        self.rejected = False
        if len(self.steps) >= MAX_STEPS:
            self.skipped += 1
            raise _Limit
        self.codes = []
        try:
            text = make()
        except Exception:  # noqa: BLE001 - ein kaputter Schritt darf nie den Lauf abbrechen
            text = self.t("unreadable")
            self.codes = [_dump(source)]
        data = _mapping(source)
        enabled = data.get("enabled")
        if is_template(enabled):
            self.codes.append(_dump(enabled))
            text = f"{text} {self.t('enabled_template')}"
        try:
            entities = self._entities(source if own is None else own)
        except Exception:  # noqa: BLE001
            entities = []
        code = "\n".join(dict.fromkeys(self.codes))[: MAX_CODE * 2]
        self.steps.append(
            {
                "phase": phase,
                "no": no,
                "depth": depth,
                "text": self._sentence(text),
                "entities": entities,
                "note": self._note(data),
                "disabled": bool(disabled or enabled is False),
                "code": code or None,
                "kind": kind or self._kind(phase, data),
            }
        )
        if self.rejected:
            self.steps[-1]["rejected"] = True
        if self.steps[-1]["kind"] == "message":
            # Kurzer Name fürs Schaubild
            inner = _mapping(data.get("data"))
            for key in ("title", "message"):
                if isinstance(text := inner.get(key), str) and text and not is_template(text):
                    self.steps[-1]["label"] = " ".join(text.split())[:90]
                    break

    def _kind(self, phase: str, data: Mapping[str, Any]) -> str:
        """Art des Schritts für das Ablaufbild."""
        if phase in ("trigger", "condition"):
            return phase
        for key in ("choose", "if", "repeat", "parallel", "sequence"):
            if key in data:
                return key
        name = self._service_name(data)
        if name is not None:
            domain = name.partition(".")[0]
            if domain in ("notify", "tts", "persistent_notification", "assist_satellite"):
                return "message"
            return domain if domain in ("script", "scene") else "do"
        if "condition" in data or any(key in data for key in _LOGIC):
            return "guard"
        if "delay" in data or "wait_template" in data or "wait_for_trigger" in data:
            return "wait"
        for key in ("stop", "event", "variables", "scene"):
            if key in data:
                return key
        return "do"

    @staticmethod
    def _note(data: Mapping[str, Any]) -> str | None:
        """Eigene Bezeichnung und Notiz des Nutzers zu einem Schritt."""
        parts = [
            str(data[key]).strip()
            for key in ("alias", "note")
            if isinstance(data.get(key), str) and data[key].strip()
        ]
        return " – ".join(dict.fromkeys(parts)) or None

    def _flat_triggers(self, raw: Any) -> list[Any]:
        """Auslöser ohne die Verschachtelung ``- triggers: […]``."""
        out: list[Any] = []
        for item in _as_list(raw):
            if isinstance(item, Mapping) and "triggers" in item and len(item) == 1:
                out.extend(_as_list(item["triggers"]))
            else:
                out.append(item)
        return out

    def trigger_steps(self, triggers: list[Any]) -> None:
        """Alle Auslöser, die mit den Einstellungen etwas bewirken."""
        for index, raw in enumerate(triggers, 1):
            if not self.useful[index - 1]:
                self.never += 1
                continue
            self.add("trigger", str(index), 0, lambda raw=raw: self.trigger(raw), raw)

    def condition_steps(
        self,
        items: list[Any],
        phase: str,
        prefix: str,
        depth: int,
        lead: str,
        *,
        disabled: bool = False,
        start: int = 1,
        kind: str = "and",
    ) -> None:
        """Bedingungen; Verknüpfungen mit mehreren Teilen werden aufgefächert."""
        index = start
        for raw in items:
            if kind == "and" and self._verdict(raw) is True:
                continue  # mit den Einstellungen immer erfüllt
            self._condition_step(raw, phase, f"{prefix}{index}", depth, lead, disabled)
            index += 1

    def _condition_step(
        self, raw: Any, phase: str, no: str, depth: int, lead: str, disabled: bool
    ) -> None:
        raw = self._simplify(raw)
        logic = self._logic(raw)
        off = disabled or _mapping(raw).get("enabled") is False
        if logic and len(self._active(logic[1])) > 1 and depth < MAX_DEPTH:
            kind, parts = logic
            key = {"and": "all_true", "or": "one_true", "not": "none_true"}[kind]
            head = f"{self.t(lead, x=self.t(key))}:"
            own = {k: v for k, v in _mapping(raw).items() if k in ("alias", "note", "enabled")}
            mark = "condition" if phase == "condition" else "guard"
            self.add(phase, no, depth, lambda: head, own, disabled=off, kind=mark)
            self.condition_steps(
                parts, phase, f"{no}.", depth + 1, "point", disabled=off, kind=kind
            )
            return

        def make() -> str:
            clause = self.condition(raw)
            return self.t(lead, x=clause)

        self.add(phase, no, depth, make, raw, disabled=off)

    def action_steps(
        self,
        raw: Any,
        prefix: str,
        depth: int,
        *,
        disabled: bool = False,
        start: int = 1,
    ) -> int:
        """Ablauf mit Unterschritten. Liefert die nächste freie Nummer."""
        index = start
        items = _as_list(raw)
        for number, item in enumerate(items):
            if self._settled(item) and self._is_guard(item):
                fixed = self._verdict(item)
                if fixed is True:
                    continue
                if fixed is False:
                    self.never += self._amount(items[number:])
                    break
            live = self._live(item)
            if live is None:
                before, never = len(self.steps), self.never
                self._action_step(item, f"{prefix}{index}", depth, disabled)
                if self.never > never and all(
                    x["kind"] in _FRAME_KINDS for x in self.steps[before:]
                ):
                    # Übrig ist nur der Rahmen einer Verzweigung, in der nichts mehr passiert.
                    self.never += len(self.steps) - before
                    del self.steps[before:]
                index += len(self.steps) > before
                ends = "stop" in _mapping(item) and self._settled(item)
            else:
                # Steht der Zweig schon fest, zählt nur sein Inhalt.
                self.never += self._amount([item]) - self._amount(live) - 1
                note = _mapping(item).get("note")
                if note or (number < len(items) - 1 and self._stops_early(live)):
                    # Eine Bedingung darin beendet nur diesen Teil, nicht den ganzen Ablauf.
                    frame = {"sequence": live} | ({"note": note} if note else {})
                    before = len(self.steps)
                    self._action_step(frame, f"{prefix}{index}", depth, disabled)
                    index += len(self.steps) > before
                else:
                    index = self.action_steps(live, prefix, depth, disabled=disabled, start=index)
                ends = self._ends(live)
            if ends and self.constants and not disabled:
                self.never += self._amount(items[number + 1 :])
                break
        return index

    def _stops_early(self, items: list[Any]) -> bool:
        """Ob eine offene Bedingung den Rest dieser Folge abbrechen kann."""
        return any(
            (self._is_guard(x) and self._verdict(x) is None)
            or self._stops_early(self._live(x) or [])
            for x in self._active(items)
        )

    def _ends(self, items: list[Any]) -> bool:
        """Ob die Folge sicher mit ``stop`` endet."""
        for item in self._active(items):
            if self._is_guard(item) and self._verdict(item) is not True:
                return False
            if "stop" in _mapping(item) and self._settled(item):
                return True
            if (live := self._live(item)) is not None and self._ends(live):
                return True
        return False

    def _lanes(self, raw: Any) -> list[Any]:
        """Gleichzeitige Zweige einzeln: Keiner beeinflusst den anderen."""
        lanes: list[Any] = []
        for item in _as_list(raw):
            if isinstance(item, (list, tuple)):
                item = {"sequence": list(item)}
            for _round in range(10):
                live = self._live(item)
                if live is None:
                    break
                self.never += self._amount([item]) - self._amount(live) - 1
                item = live[0] if len(live) == 1 else {"sequence": live} if live else None
            if item is None:
                continue
            if self._settled(item) and self._is_guard(item) and self._verdict(item) is not None:
                self.never += 1
                continue
            lanes.append(item)
        return lanes

    def _does_nothing(self, data: Mapping[str, Any]) -> bool:
        """Schritt aus einer Vorlage, dessen Einstellung leer geblieben ist."""
        if "delay" in data:
            return self.is_zero(data["delay"])
        name = self._service_name(data)
        if not isinstance(name, str):
            return False
        # Skripte, Befehle und fremde Dienste laufen auch ohne Entität.
        domain, _, method = name.lower().partition(".")
        if domain == "script" and method not in ("turn_on", "turn_off", "toggle"):
            return False
        if domain != "homeassistant" and domain not in self.x.NOUNS:
            return False
        found: list[Any] = []
        for place in (data, data.get("target"), data.get("data")):
            for key, value in _mapping(place).items():
                if key in ("entity_id", "device_id", "area_id", "floor_id", "label_id"):
                    found.append(value)
        return bool(found) and all(value == [] for value in found)

    def _is_guard(self, item: Any) -> bool:
        if isinstance(item, str):
            return is_template(item)
        data = _mapping(item)
        return self._service_name(data) is None and (
            "condition" in data or any(key in data for key in _LOGIC)
        )

    def _live(self, item: Any) -> list[Any] | None:
        """Inhalt des Zweigs, der mit den Einstellungen sicher läuft; ``None``: noch offen."""
        data = _mapping(item)
        if not self._settled(item) or not self.constants:
            return None
        if "if" in data:
            fixed = self._verdict_all(data["if"])
            return None if fixed is None else _as_list(data.get("then" if fixed else "else"))
        if _mapping(data.get("repeat")).get("count") == 1:
            return _as_list(data["repeat"].get("sequence"))
        if "choose" in data:
            for option in _as_list(data["choose"]):
                fixed = self._verdict_all(_mapping(option).get("conditions"))
                if fixed is True:
                    return _as_list(_mapping(option).get("sequence"))
                if fixed is None:
                    return None
            return _as_list(data.get("default"))
        return None

    def _head(
        self,
        no: str,
        depth: int,
        raw: Any,
        off: bool,
        make: Callable[[], str],
        own: Any,
        kind: str | None = None,
    ):
        self.add("action", no, depth, make, raw, disabled=off, own=own, kind=kind)

    def _action_step(self, raw: Any, no: str, depth: int, disabled: bool) -> None:
        data = _mapping(raw)
        off = disabled or data.get("enabled") is False
        if self._does_nothing(data):
            self.never += 1
            return
        if depth >= MAX_DEPTH:
            self.add("action", no, depth, lambda: self.t("unreadable"), {}, disabled=off)
            return
        if self._service_name(data) is not None or not data:
            self.add("action", no, depth, lambda: self.action(raw), raw, disabled=off)
        elif "choose" in data:
            self._choose_steps(data, no, depth, off)
        elif "if" in data:
            conditions = data["if"]
            self._head(
                no,
                depth,
                data,
                off,
                lambda: self.t("if_then", x=self.conditions(conditions)),
                conditions,
            )
            following = self.action_steps(data.get("then"), f"{no}.", depth + 1, disabled=off)
            if data.get("else"):
                self._branch(
                    self.t("otherwise"),
                    data["else"],
                    f"{no}.{following}",
                    depth + 1,
                    off,
                )
        elif "repeat" in data:
            repeat = _mapping(data["repeat"])
            own = {k: v for k, v in repeat.items() if k != "sequence"}
            self._head(no, depth, data, off, lambda: self._repeat(repeat), own)
            self.action_steps(repeat.get("sequence"), f"{no}.", depth + 1, disabled=off)
        elif "parallel" in data or "sequence" in data:
            key = "parallel" if "parallel" in data else "sequence"
            before = len(self.steps)
            self._head(no, depth, data, off, lambda: self.t(key), {})
            inner = self._lanes(data[key]) if key == "parallel" else data[key]
            self.action_steps(inner, f"{no}.", depth + 1, disabled=off)
            if len(self.steps) == before + 1:
                self.steps.pop()  # nichts darin
        elif "condition" in data or any(key in data for key in _LOGIC):
            self._condition_step(data, "action", no, depth, "go_on_only_if", off)
        else:
            self.add("action", no, depth, lambda: self.action(data), data, disabled=off)

    def _branch(self, title: str, sequence: Any, no: str, depth: int, off: bool) -> None:
        self.add("action", no, depth, lambda: title, {}, disabled=off, kind="else")
        self.action_steps(sequence, f"{no}.", depth + 1, disabled=off)

    def _choose_steps(self, data: Mapping[str, Any], no: str, depth: int, off: bool) -> None:
        options = _as_list(data["choose"])
        head = self.t("choose" if options else "choose_empty")
        self._head(no, depth, data, off, lambda: head, {})
        number = 0
        closed = False
        for raw in options:
            option = _mapping(raw)
            conditions = option.get("conditions")
            fixed = self._verdict_all(conditions)
            if closed or fixed is False:
                self.never += 1 + self._amount(option.get("sequence"))
                continue
            closed = fixed is True
            number += 1

            def make(conditions: Any = conditions, number: int = number) -> str:
                if not _as_list(conditions):
                    return self.t("case_always", n=number)
                return self.t("case", n=number, x=self.conditions(conditions))

            branch = f"{no}.{number}"
            self._head(branch, depth + 1, option or raw, off, make, conditions or [], "case")
            self.action_steps(option.get("sequence"), f"{branch}.", depth + 2, disabled=off)
        if closed:
            self.never += self._amount(data.get("default"))
        elif data.get("default"):
            self._branch(
                self.t("otherwise"),
                data["default"],
                f"{no}.{number + 1}",
                depth + 1,
                off,
            )

    def _repeat(self, repeat: Mapping[str, Any]) -> str:
        if "count" in repeat:
            count = repeat["count"]
            key = "repeat_count_expr" if is_template(count) else "repeat_count"
            return self.t(key, n=self.plain_value(count))
        if "while" in repeat:
            return self.t("repeat_while", x=self.conditions(repeat["while"]))
        if "until" in repeat:
            if (fixed := self._verdict_all(repeat["until"])) is not None:
                return self.t("repeat_once" if fixed else "repeat_forever")
            return self.t("repeat_until", x=self.conditions(repeat["until"]))
        if "for_each" in repeat:
            each = repeat["for_each"]
            if (
                isinstance(each, (list, tuple))
                and each
                and all(isinstance(x, Mapping) for x in each)
            ):
                # Von zusammengesetzten Einträgen genügt der Name.
                first = [x.get("name") or next(iter(x.values()), "?") for x in each]
                shown = self.join([self.plain_value(x) for x in first], "and", 5)
                return self.t("repeat_each", x=shown)
            return self.t("repeat_each", x=self.plain_value(each))
        return self.t("repeat_plain")

    # -- Zusammenfassung ----------------------------------------------------------------------

    def _story(self, raw: Any, depth: int = 0) -> list[_Part]:
        """Ablauf als Baum: was sicher, was nur manchmal und was gleichzeitig passiert."""
        parts: list[_Part] = []
        if depth > MAX_DEPTH:
            return parts
        for item in self._active(_as_list(raw)):
            data = _mapping(item)
            fixed = self._verdict(item) if self._settled(item) and self._is_guard(item) else None
            if fixed is not None:
                if fixed:
                    continue
                break
            if (live := self._live(item)) is not None:
                parts += self._story(live, depth + 1)
            elif self._does_nothing(data):
                continue
            elif self._service_name(data) is not None:
                parts.append(_Part("do", item))
            elif "choose" in data:
                parts += self._choice(data, depth)
            elif "if" in data:
                branches = [self._story(data.get(key), depth + 1) for key in ("then", "else")]
                parts.append(_Part("cases", None, branches, bool(branches[1])))
            elif "repeat" in data:
                repeat = _mapping(data["repeat"])
                inside = self._story(repeat.get("sequence"), depth + 1)
                parts.append(_Part("repeat", repeat, [inside]))
            elif "parallel" in data:
                branches = [self._story(x, depth + 1) for x in _as_list(data["parallel"])]
                parts.append(_Part("parallel", None, branches))
            elif "sequence" in data:
                parts += self._story(data["sequence"], depth + 1)
            elif (
                "condition" in data
                or any(key in data for key in _LOGIC)
                or isinstance(item, str)
                and is_template(item)
            ):
                parts.append(_Part("guard", item))
            elif "stop" in data:
                parts.append(_Part("stop", item))
            elif data:
                parts.append(_Part("do", item))
        return _settle(parts)

    def _choice(self, data: Mapping[str, Any], depth: int) -> list[_Part]:
        branches: list[list[_Part]] = []
        for option in _as_list(data["choose"]):
            fixed = self._verdict_all(_mapping(option).get("conditions"))
            if fixed is False:
                continue
            sequence = self._story(_mapping(option).get("sequence"), depth + 1)
            if fixed or not self._active(_as_list(_mapping(option).get("conditions"))):
                # Dieser Fall trifft immer zu, die folgenden kommen nie an die Reihe.
                if not branches:
                    return sequence
                return [_Part("cases", None, [*branches, sequence], True)]
            branches.append(sequence)
        default = self._story(data.get("default"), depth + 1)
        return [_Part("cases", None, [*branches, default], bool(default))]

    def _is_filler(self, raw: Any) -> bool:
        data = _mapping(raw)
        name = self._service_name(data)
        if name is not None:
            return name in _FILLER_ACTIONS
        return "variables" in data

    def _tell(self, parts: list[_Part], budget: _Budget, depth: int, sure: bool) -> list[str]:
        """Satzteile zu einem Ablauf, höchstens so viele wie ``budget`` noch hergibt."""
        out: list[str] = []
        cut = False
        for part in parts:
            if part.kind in ("do", "stop"):
                if part.kind == "do" and not budget.fillers and self._is_filler(part.raw):
                    continue
                if budget.left <= 0 and not self._is_critical(part.raw):
                    if not depth:
                        budget.rest += 1
                    cut = True
                    continue
                text = self.action(part.raw)
                if not out or out[-1] != text:
                    budget.left = max(budget.left - 1, 0)
                    out.append(text)
                continue
            if (budget.left <= 0 and not self._has_critical(part)) or depth > MAX_DEPTH:
                if part.size:
                    if not depth:
                        budget.rest += part.size
                        budget.unsure |= part.kind == "cases"
                    cut = True
                continue
            out += self._tell_group(part, budget, depth, sure)
        if cut and depth:
            out.append("…")
        return out

    def _has_critical(self, part: _Part) -> bool:
        return any(
            self._has_critical(p) if p.branches else self._is_critical(p.raw)
            for branch in part.branches
            for p in branch
        )

    def _is_critical(self, raw: Any) -> bool:
        """Schloss, Alarm, Garagentor, Heizung: darf nie in „weitere Schritte“ verschwinden."""
        data = _mapping(raw)
        name = (self._service_name(data) or "").lower()
        domain, _, method = name.partition(".")
        if domain in _READ_ONLY or method.startswith("get_") or "stop" in data:
            return False
        if domain in _CRITICAL or str(data.get("domain")) in _CRITICAL:
            return True
        if not name and "device_id" not in data:
            return False
        for item in self._entities(data):
            if item.split(".", 1)[0] in _CRITICAL:
                return True
            if item.split(".", 1)[0] in _ACTING and (
                _CRITICAL_NAME.search(item) or _CRITICAL_NAME.search(self._lookup(item) or "")
            ):
                return True
        return False

    def _tell_group(self, part: _Part, budget: _Budget, depth: int, sure: bool) -> list[str]:
        sure = sure and part.kind != "cases"
        told = [self._tell(branch, budget, depth + 1, sure) for branch in part.branches]
        told = [texts for texts in told if texts]
        if part.kind == "cases":
            # Zwei Fälle, die im Kurzsatz gleich klingen, einmal nennen genügt.
            told = [x for i, x in enumerate(told) if x not in told[:i]] if len(told) > 2 else told
        if not told:
            return []
        if part.kind == "repeat":
            return [f"{self._repeat_lead(part.raw)} ({self.join(told[0])})"]
        if len(told) == 1:
            if part.kind == "parallel":
                return told[0]
            if len(told[0]) == 1:
                group = self.t("sum_maybe_group", x="").removesuffix(")")
                if told[0][0].startswith(group) or told[0][0].endswith(
                    self.t("sum_maybe", x="").strip()
                ):
                    return told[0]  # einmal sagen genügt
                return [self.t("sum_maybe", x=told[0][0])]
            # „nur in bestimmten Fällen“ steht dann schon davor
            mark = self.t("sum_maybe", x="").strip()
            inner = [x.removesuffix(mark).rstrip() for x in told[0]]
            return [self.t("sum_maybe_group", x=self.join(inner))]
        if part.kind == "parallel":
            return [self.t("sum_parallel", x=self._separate(told, "and"))]
        return [self.t("sum_depends", x=self._separate(told, "or"))]

    def _separate(self, told: list[list[str]], word: str) -> str:
        """Mehrere Zweige aneinanderreihen, ohne dass „und“ und „oder“ verschwimmen."""
        silent = sum(texts == ["…"] for texts in told)
        if silent and silent < len(told):
            more = self.t("sum_more_case" if silent == 1 else "sum_more_cases", n=silent)
            told = [*(texts for texts in told if texts != ["…"]), [more]]
        if all(len(texts) == 1 for texts in told):
            return self.join([texts[0] for texts in told], word)
        return f"; {self.t(word)} ".join(self.join(texts) for texts in told)

    def _repeat_lead(self, repeat: Mapping[str, Any]) -> str:
        count = repeat.get("count")
        if count is not None and not is_template(count):
            return self.t("sum_repeat_count", n=self.plain_value(count))
        for key in ("while", "until"):
            if key == "until" and key in repeat:
                fixed = self._verdict_all(repeat[key])
                if fixed is not None:
                    return self.t("sum_repeat_once" if fixed else "sum_repeat_forever")
            if key in repeat:
                return self.t(f"sum_repeat_{key}", x=self.conditions(repeat[key]))
        return self.t("sum_repeat_each" if "for_each" in repeat else "sum_repeat")

    def actions_phrase(self, raw: Any, limit: int = 3) -> str:
        """Das Wesentliche eines Ablaufs in einem Satzteil."""
        parts = self._story(raw)
        # Warten zählt nur, wenn danach noch etwas passiert, ein normales Ende versteht sich.
        while len(parts) > 1 and (
            _is_plain_stop(parts[-1])
            or (parts[-1].kind == "do" and "delay" in _mapping(parts[-1].raw))
        ):
            parts.pop()
        if limit == 3 and all(part.kind in ("do", "stop") for part in parts):
            limit = 5  # Ein gerader Ablauf bleibt auch mit fünf Schritten lesbar.
        budget = _Budget(limit)
        told = self._tell(parts, budget, 0, True)
        if not told:
            budget = _Budget(limit, fillers=True)
            told = self._tell(parts, budget, 0, True)
        if budget.rest:
            if budget.unsure:
                key = "sum_up_to_one" if budget.rest == 1 else "sum_up_to"
                more = self.t(key, n=budget.rest)
            elif budget.rest == 1:
                more = self.t("sum_more_action")
            else:
                more = self.t("sum_more_actions", n=budget.rest)
            told.append(self.t("sum_and_does", x=more))
        return self.join(told)

    def _triggers_phrase(self, triggers: list[Any], limit: int = 2) -> str:
        phrases = list(dict.fromkeys(self.trigger(item) for item in self._active(triggers)))
        rest = len(phrases) - limit
        if rest > 0:
            phrases = phrases[:limit]
            phrases.append(
                self.t("sum_more_trigger") if rest == 1 else self.t("sum_more_triggers", n=rest)
            )
        return self.join(phrases, "or")

    def _conditions_phrase(self, conditions: list[Any], limit: int = 2) -> str:
        items = self._active(conditions)
        phrases = [self.condition(item) for item in items[:limit]]
        for index, item in enumerate(items[:limit]):
            logic = self._logic(item)
            if logic and logic[0] == "or" and len(items) > 1:
                phrases[index] = f"({phrases[index]})"
        rest = len(items) - limit
        if rest > 0:
            phrases.append(
                self.t("sum_more_condition") if rest == 1 else self.t("sum_more_conditions", n=rest)
            )
        return self.join(phrases)

    def flow_summary(
        self, triggers: list[Any], conditions: list[Any], actions: Any, is_script: bool
    ) -> str:
        """Ein Satz über Automation oder Skript."""
        self.short = True
        try:
            items = self._active(_as_list(actions))
            conditions = list(conditions)
            # Bedingungen am Anfang des Ablaufs wirken wie Bedingungen der Automation
            while items and self._leading_condition(items[0]):
                conditions.append(items.pop(0))
            action = self.actions_phrase(items)
            conditions = [x for x in conditions if self._verdict(x) is not True]
            conditions = [self._simplify(x) for x in conditions]
            asked = self._conditions_phrase(conditions) if self._active(conditions) else ""
            if len(asked) > MAX_CONDITION_TEXT:
                asked = self.t("sum_conditions_long")
            if is_script:
                if not action:
                    return self.t("sum_empty")
                text = self.t("sum_script" if not asked else "sum_plain", a=action)
                if asked:
                    text = f"{action}, {self.t('when', x=asked)}."
                return self._sentence(text)
            when = self._triggers_phrase(triggers)
            if not action:
                return self.t("sum_trigger_only", t=when) if when else self.t("sum_empty")
            if not when:
                key = "sum_manual_if" if asked else "sum_manual"
            else:
                key = "sum_auto_if" if asked else "sum_auto"
            return self._sentence(self.t(key, a=action, t=when, c=asked))
        finally:
            self.short = False

    def _leading_condition(self, raw: Any) -> bool:
        data = _mapping(raw)
        return self._service_name(data) is None and (
            "condition" in data or any(key in data for key in _LOGIC)
        )

    # -- Objektarten --------------------------------------------------------------------------

    def _index_triggers(self, triggers: list[Any]) -> None:
        for index, raw in enumerate(triggers):
            if self.useful and not self.useful[index]:
                continue
            identifier = _mapping(raw).get("id")
            key = str(index if identifier is None else identifier)
            self.triggers.setdefault(key, []).append(index + 1)

    @staticmethod
    def _first(config: Mapping[str, Any], *keys: str) -> Any:
        return next((config[key] for key in keys if config.get(key) not in (None, [], "")), None)

    def automation(self, config: Mapping[str, Any]) -> str:
        """Automation mit allen Schritten."""
        triggers = self._flat_triggers(self._first(config, "triggers", "trigger"))
        conditions = _as_list(self._first(config, "conditions", "condition"))
        actions = self._first(config, "actions", "action", "sequence")
        self.useful = self._find_live(triggers, conditions)
        self._index_triggers(triggers)
        dead = self._is_dead([*conditions, *_as_list(actions)])
        actions = self._fill_in(actions)
        has_logic = bool(triggers or _as_list(actions))
        blueprint = self._blueprint(config, has_logic)
        self._start_values(config, actions, "sets_at_start")
        self.trigger_steps(triggers)
        self.condition_steps(conditions, "condition", "", 0, "only_if")
        self.action_steps(actions, "", 0)
        if blueprint and not has_logic:
            return blueprint
        triggers = [x for x, useful in zip(triggers, self.useful, strict=True) if useful]
        return self._dead_text(dead, self.flow_summary(triggers, conditions, actions, False))

    def script(self, config: Mapping[str, Any]) -> str:
        """Skript mit allen Schritten."""
        sequence = self._first(config, "sequence", "actions", "action")
        dead = self._is_dead(_as_list(sequence))
        sequence = self._fill_in(sequence)
        has_logic = bool(_as_list(sequence))
        blueprint = self._blueprint(config, has_logic)
        if fields := _mapping(config.get("fields")):
            names = [
                self.quote(_mapping(value).get("name") or key) for key, value in fields.items()
            ]
            shown = self.join(names, "and", 8)
            self.add("action", "0", 0, lambda: self.t("script_fields", x=shown), {})
            for key, value in fields.items():
                if text := self._field_help(str(key), _mapping(value)):
                    self.add("action", "0", 0, lambda text=text: text, {})
        self._start_values(config, sequence, "sets_at_start_script")
        self.action_steps(sequence, "", 0)
        if blueprint and not has_logic:
            return blueprint
        return self._dead_text(dead, self.flow_summary([], [], sequence, True))

    def _field_help(self, key: str, field: Mapping[str, Any]) -> str:
        """Was eine Angabe bedeutet: Beschreibung, Auswahl, Bereich, Vorgabe."""
        parts = []
        if isinstance(about := field.get("description"), str) and about.strip():
            about = " ".join(about.split())
            parts.append(f"{about[:240]}…" if len(about) > 240 else about.rstrip("."))
        selector = _mapping(field.get("selector"))
        if options := _as_list(_mapping(selector.get("select")).get("options")):
            words = [_mapping(x).get("value") if isinstance(x, Mapping) else x for x in options]
            words = [str(x) for x in words if x is not None]
        if options and words:
            parts.append(self.t("field_options", x=self.join(words, "or", 12)))
        number = _mapping(selector.get("number"))
        if _is_number(number.get("min")) and _is_number(number.get("max")):
            low, high = self.number(number["min"]), self.number(number["max"])
            unit = number.get("unit_of_measurement")
            high = f"{high} {self._clean(unit, 20)}" if unit else high
            parts.append(self.t("field_range", a=low, b=high))
        if field.get("default") not in (None, ""):
            parts.append(self.t("field_default", x=self.plain_value(field["default"])))
        if not parts:
            return ""
        name = self.quote(field.get("name") or key)
        name = self.tech(key) if not field.get("name") else name
        must = f" ({self.t('field_required')})" if field.get("required") else ""
        return f"{name}{must}: {'; '.join(parts)}."

    def _start_values(self, config: Mapping[str, Any], steps: Any, lead: str) -> None:
        """Werte, die vor dem ersten Schritt feststehen, soweit der Ablauf sie nennt."""
        own = _mapping(config.get("trigger_variables")) | _mapping(config.get("variables"))
        body = _whole(steps) + _whole(config.get("conditions") or config.get("condition") or [])
        # Bei einem Blueprint sind es oft hundert, dort zählt nur, was noch zu rechnen ist.
        many = len(own) > 12
        names = {
            str(k): re.compile(rf"(?<![\w.]){re.escape(str(k))}(?!\w)")
            for k in own
            if not (many and k in self.constants)
        }
        wanted: set[str] = set()
        while found := {
            k for k, pattern in names.items() if k not in wanted and pattern.search(body)
        }:
            wanted |= found  # Werte können auf andere Werte zurückgreifen.
            body = _whole([v for k, v in own.items() if str(k) in found])
        used = {k: v for k, v in own.items() if str(k) in wanted}
        if used:
            self.add("action", "0", 0, lambda: self._assignments(used, lead), {})

    def _is_dead(self, items: list[Any]) -> bool:
        """Verhindert eine feste Bedingung am Anfang alles, wird der Ablauf ganz gezeigt."""
        for item in self._active(items):
            if not self._is_guard(item):
                if "variables" in _mapping(item):
                    continue
                return False
            if self._settled(item) and self._verdict(item) is False:
                self.constants = {}
                self.reachable = {}
                self.live = None
                self.useful = [True] * len(self.useful)
                return True
        return False

    def _dead_text(self, dead: bool, text: str) -> str:
        if not dead:
            return text
        self.steps.insert(0, _note_step(self, self.t("never_at_all")) | {"no": "0", "kind": "hint"})
        return f"{self.t('never_at_all')} {self.t('never_else', x=text)}"

    def _blueprint(self, config: Mapping[str, Any], has_logic: bool) -> str:
        """Hinweis auf die Vorlage samt eingetragener Werte; liefert die Zusammenfassung."""
        use = _mapping(config.get("use_blueprint")) or (
            {"path": self.blueprint_path} if self.blueprint_path else {}
        )
        if not use:
            return ""
        path = str(use.get("path") or "?")
        name = path.rsplit("/", 1)[-1].removesuffix(".yaml").removesuffix(".yml")
        label = self.quote(self._lookup(f"blueprint:{path}") or name.replace("_", " "))
        key = "blueprint_step_known" if has_logic else "blueprint_step"
        self.add("action", "0", 0, lambda: self.t(key, b=label), {})
        named = set(self.named_ids)
        inputs = dict(_mapping(use.get("input")))
        for section in [k for k, v in inputs.items() if self._is_section(v)]:
            inputs.update(inputs.pop(section))
        shown: list[str] = []
        for index, (field, value) in enumerate(inputs.items(), 1):
            self.add(
                "action",
                f"0.{index}",
                1,
                lambda field=field, value=value: self.t(
                    "blueprint_value",
                    k=self.tech(str(field).replace("_", " ")),
                    v=self._input_value(value),
                ),
                {"value": value},
            )
            shown += [self.entity(x) for x in self._entities(value) if x in self.names]
        shown = list(dict.fromkeys(shown))
        self.named_ids = named  # Eine eingetragene Einstellung ist noch keine Wirkung.
        if shown:
            return self.t("sum_blueprint", b=label, x=self.join(shown, "and", 3))
        return self.t("sum_blueprint_plain", b=label)

    @staticmethod
    def _is_section(value: Any) -> bool:
        """Abschnitt einer Vorlage: nur einfache Unterwerte, kein Ziel und keine Dauer."""
        known = {
            "entity_id",
            "device_id",
            "area_id",
            "floor_id",
            "label_id",
            "days",
            "hours",
            "minutes",
            "seconds",
        }
        return isinstance(value, Mapping) and bool(value) and not (known & set(value))

    def _input_value(self, value: Any) -> str:
        """Eingetragener Wert einer Vorlage: Ziel, Dauer, Ablauf oder einfacher Wert."""
        if isinstance(value, Mapping):
            if any(str(key).endswith("_id") for key in value):
                return self.target(value) or self.t("nothing")
            duration, _ = self.period(value)
            if duration:
                return duration
        if isinstance(value, (list, tuple)):
            if not value:
                return self.t("nothing")
            if all(isinstance(x, str) for x in value):
                return self.join([self.plain_value(x) for x in value], "and", 8)
            if all(isinstance(x, Mapping) for x in value):
                if any("trigger" in x or "platform" in x for x in value):
                    return self.join([self.trigger(x) for x in value], "or")
                if all("condition" in x for x in value):
                    return self.conditions(value)
                phrase = self.actions_phrase(value, 8)
                if phrase:
                    return phrase
        return self.plain_value(value)

    def scene(self, config: Mapping[str, Any]) -> str:
        """Szene mit allen gespeicherten Werten."""
        entities = _mapping(config.get("entities"))
        for index, (entity, raw) in enumerate(entities.items(), 1):
            self.add(
                "action",
                str(index),
                0,
                lambda entity=entity, raw=raw: self._scene_entity(str(entity), raw),
                {"entity_id": entity},
            )
        names = [self.entity(entity) for entity in entities]
        if not names:
            return self.t("sum_scene_empty")
        if len(names) == 1:
            return self.t("sum_scene_one", x=names[0])
        return self.t("sum_scene", n=len(names), x=self.join(names, "and", 3))

    def _scene_entity(self, entity: str, raw: Any) -> str:
        name = self.entity(entity)
        if not isinstance(raw, Mapping):
            return self.t("scene_step", s=name, x=self.state_name(entity, raw))
        wanted = {
            key: value
            for key, value in raw.items()
            if key in self.x.FIELDS or key in ("temperature", "current_position", "source")
        }
        details = self._details(wanted)
        if raw.get("state") is None:
            return self.t("scene_step_attrs", s=name, d=details or self.t("nothing"))
        text = self.t("scene_step", s=name, x=self.state_name(entity, raw["state"]))
        return self.t("details", x=text, d=details) if details else text

    def helper(self, obj: Mapping[str, Any], config: Mapping[str, Any]) -> str:
        """Ein Satz, wozu der Helfer da ist."""
        entity = str(obj.get("id") or config.get("entity_id") or "")
        kind = entity.split(".")[0]
        section = str(obj.get("section") or "")
        platform = str(
            (config.get("platform") if f"h_{config.get('platform')}" in self.x.TEXT else None)
            or (section if f"h_{section}" in self.x.TEXT else None)
            or self._first(config, "platform", "helper_type", "domain", "integration")
            or _mapping(obj.get("source")).get("platform")
            or obj.get("platform")
            or ""
        )
        if platform and f"h_{platform}" in self.x.TEXT:
            kind = platform
        elif kind in (
            "sensor",
            "binary_sensor",
            "switch",
            "light",
            "cover",
            "number",
            "select",
        ):
            kind = next(
                (
                    name
                    for name, keys in (
                        ("template", ("state", "value_template", "state_template")),
                        ("threshold", ("hysteresis", "upper", "lower")),
                        ("utility_meter", ("cycle", "tariffs")),
                        ("derivative", ("time_window", "unit_time")),
                        ("min_max", ("entity_ids",)),
                        ("group", ("entities",)),
                    )
                    if any(key in config for key in keys)
                ),
                platform or kind,
            )
        source = self._first(
            config,
            "entity_id",
            "source",
            "source_sensor",
            "entity_ids",
            "entities",
            "input_sensor",
            "heater",
            "humidifier",
            "source_entity_id",
        )
        own = [item for item in _csv(source) if item != entity]
        members = self.join([self.entity(x) for x in own], "and", MAX_LIST)
        subject = members or self.t("h_source_unknown")
        if kind == "utility_meter" and entity.startswith("select."):
            tariffs = self.join([self.quote(x) for x in _as_list(config.get("tariffs"))], "or")
            return self.t("h_tariff", x=tariffs or "?")
        if kind == "utility_meter" and members and str(config.get("cycle") or "none") == "none":
            return self.t("h_utility_meter_none", s=subject)
        if kind == "utility_meter" and members and config.get("cycle") in self.x.CYCLES:
            cycle = self.x.CYCLES[config["cycle"]]
            return self.t("h_utility_meter_cycle", s=subject, c=cycle)
        if kind == "min_max" and members and config.get("type") in self.x.COMBINED:
            return self.t("h_min_max_type", s=subject, k=self.x.COMBINED[config["type"]])
        if kind == "group" and members and config.get("type") in self.x.COMBINED:
            return self.t("h_min_max_type", s=subject, k=self.x.COMBINED[config["type"]])
        if kind == "history_stats" and members and config.get("state") is not None:
            states = [self.state_name(own[0], x) for x in _as_list(config["state"])]
            key = {"count": "h_history_count", "ratio": "h_history_ratio"}.get(
                str(config.get("type")), "h_history_time"
            )
            text = self.t(key, s=subject, x=self.join(states, "or"))
            start = "".join(str(config.get("start") or "").split())
            if re.search(r"today_at\(\)|today_at\(['\"]0?0:00|replace\(hour=0", start):
                text = f"{text} {self.t('h_since_midnight')}"
            return text
        if kind == "integration" and members and config.get("method") == "trapezoidal":
            if not config.get("max_sub_interval"):
                return f"{self.t('h_integration', s=subject)} {self.t('h_trapezoid')}"
        if kind == "group" and members and entity.startswith("binary_sensor."):
            key = "h_group_all" if config.get("all") else "h_group_any"
            return self.t(key, s=subject)
        if kind == "statistics" and members:
            duration, _ = self.period(config.get("max_age"))
            if duration and config.get("state_characteristic") == "change":
                return self.t("h_statistics_change", s=subject, d=duration)
            if duration:
                return self.t("h_statistics_age", s=subject, d=duration)
        if kind == "input_number":
            low, high = config.get("min"), config.get("max")
            if _is_number(low) and _is_number(high):
                unit = config.get("unit_of_measurement")
                top = self.number(high) + (f" {unit}" if isinstance(unit, str) and unit else "")
                return self.t("h_input_number_range", a=self.number(low), b=top)
        elif kind == "input_select":
            options = [self.quote(x) for x in _as_list(config.get("options"))]
            if options:
                return self.t("h_input_select_options", x=self.join(options, "and", 6))
        elif kind == "input_datetime":
            has = (config.get("has_date"), config.get("has_time"))
            if has == (True, True):
                return self.t("h_input_datetime")
            if has[1]:
                return self.t("h_input_datetime_time")
            if has[0]:
                return self.t("h_input_datetime_date")
        elif kind == "timer" and not self.is_zero(config.get("duration")):
            duration, _ = self.period(config["duration"])
            if duration:
                return self.t("h_timer_duration", d=duration)
        elif kind == "group" and members:
            return self.t("h_group_members", x=members)
        elif kind == "template":
            return self._template_helper(config, entity)
        elif kind == "threshold":
            low, high = config.get("lower"), config.get("upper")
            if low is not None and high is not None:
                return self.t(
                    "h_threshold_range",
                    s=subject,
                    a=self.number(low),
                    b=self.number(high),
                )
            if high is not None:
                return self.t("h_threshold_upper", s=subject, a=self.number(high))
            if low is not None:
                return self.t("h_threshold_lower", s=subject, b=self.number(low))
        elif kind == "tod" and config.get("after_time") and config.get("before_time"):
            return self.t(
                "h_tod_times",
                a=self.clock(config["after_time"]),
                b=self.clock(config["before_time"]),
            )
        key = f"h_{kind}"
        if key in self.x.TEXT:
            return self.t(key, s=subject)
        return self.t("h_other", x=self.tech(section or kind or "?"))

    def yaml_entity(self, obj: Mapping[str, Any], config: Mapping[str, Any]) -> str:
        """Was eine in YAML angelegte Entität tut, aus ihrer Konfiguration."""
        section = str(obj.get("section"))
        platform = str(config.get("platform") or section)
        if platform == "template" or f"h_{platform}" in self.x.TEXT:
            text = self.helper({**obj, "section": platform}, config)
            triggers = self._flat_triggers(self._first(config, "triggers", "trigger"))
            if platform == "template" and triggers:
                self.short = True
                when = self._triggers_phrase(triggers)
                self.short = False
                text = f"{text} {self.t('y_recalculated', t=when)}"
            return text
        unit = config.get("unit_of_measurement")
        parts: list[str] = []
        if platform == "modbus" and config.get("address") is not None:
            text = self.t(
                "y_modbus_write"
                if "command_on" in config or "write_type" in config
                else "y_modbus",
                x=str(config["address"]),
            )
            if hub := config.get("hub"):
                parts.append(self.t("y_hub", x=self.tech(hub)))
            if kind := config.get("data_type"):
                parts.append(self.tech(kind))
            if _is_number(scale := config.get("scale")) and scale != 1:
                parts.append(self.t("y_scale", n=self.number(scale)))
            if "command_on" in config and "command_off" in config:
                on, off = (self.plain_value(config[f"command_{x}"]) for x in ("on", "off"))
                parts.append(self.t("y_commands", a=on, b=off))
            every, _ = self.period(config.get("scan_interval"))
            if every:
                parts.append(self.t("y_every", d=every))
        elif platform == "knx":
            text = self.t("y_knx")
            for key, value in config.items():
                name = str(key)
                if not name.endswith("address") or not value:
                    continue
                label = self.x.KNX.get(name) or name.removesuffix("_address").replace("_", " ")
                shown = ", ".join(str(x) for x in _as_list(value) if not isinstance(x, Mapping))
                if shown:
                    parts.append(f"{label} {shown}")
        elif platform == "mqtt":
            text = self.t("y_mqtt")
            for key, value in config.items():
                if str(key).endswith("topic") and isinstance(value, str):
                    label = str(key).removesuffix("topic").strip("_").replace("_", " ")
                    parts.append(f"{label} {self.tech(value)}".strip())
        else:
            text = self.t("y_other", x=self.tech(section))
            # Adresse und Befehl nur im Kern: Dahinter stehen oft Schlüssel.
            place = self._first(config, "resource", "command", "command_state")
            if isinstance(place, str) and (
                found := re.match(r"\s*(\w+://)(?:[^/@\s]*@)?([\w.\-]+(?::\d+)?)", place)
            ):
                parts.append(self.tech(found.group(1) + found.group(2)))
            elif isinstance(place, str) and (found := re.match(r"\s*([\w./\-]+)", place)):
                parts.append(self.tech(found.group(1).rsplit("/", 1)[-1]))
        if isinstance(unit, str) and unit:
            parts.append(self.t("y_unit", x=unit))
        shown = "; ".join(parts[:8])
        return f"{text}: {shown}." if shown else f"{text}."

    def _template_helper(self, config: Mapping[str, Any], entity: str = "") -> str:
        """Woraus sich der Wert ergibt und was beim Bedienen geschieht."""
        told = []
        for key, value in config.items():
            items = _as_list(value)
            if key in ("trigger", "triggers", "condition", "conditions", "variables") or not (
                items
                and all(isinstance(x, Mapping) for x in items)
                and any(self._service_name(x) or "choose" in x or "if" in x for x in items)
            ):
                continue
            phrase = self.actions_phrase(items)
            if phrase:
                name = f"on_{key}"
                lead = self.t(name) if name in self.x.TEXT else self.t("on_other", k=self.tech(key))
                told.append(f"{lead}: {phrase}.")
        state = self._first(config, "state", "value_template", "state_template")
        if told and not isinstance(state, str):
            return " ".join(told)
        return " ".join([self._template_state(config, entity), *self._extras(config), *told])

    def _extras(self, config: Mapping[str, Any]) -> list[str]:
        """Zusätzliche Angaben und Verzögerungen einer Vorlage."""
        told = []
        extra = _mapping(config.get("attributes"))
        if extra:
            told.append(self.t("h_extra", x=self.join([self.quote(k) for k in extra], "and", 6)))
        for key in ("delay_on", "delay_off"):
            if not self.is_zero(config.get(key)):
                duration, _ = self.period(config[key])
                told.append(self.t(f"h_{key}", d=duration or self.t("template_value")))
        return told

    def _template_state(self, config: Mapping[str, Any], entity: str = "") -> str:
        template = self._first(config, "state", "value_template", "state_template")
        if isinstance(template, str):
            yes_no = entity.split(".")[0] in ("binary_sensor", "switch", "light", "fan")
            clause = None
            if yes_no or self.reader.is_yes_no(template):
                clause = self.reader.condition(template)
            if clause:
                return self.t("h_template_known", x=self.t("checks", x=clause))
            value = self.reader.value(template)
            if value:
                return self.t("h_template_known", x=value)
        used = [self.entity(x) for x in self._entities(config) if x in self.names]
        if used:
            return self.t("h_template_entities", x=self.join(used, "and", MAX_LIST))
        return self.t("h_template")


def explain_object(obj: dict, names: dict[str, str], language: str) -> dict:
    """Zusammenfassung und Schritte eines Objekts. Wirft nie."""
    explainer = _Explainer(names, language)
    summary = ""
    cut = False
    try:
        obj = _mapping(obj)  # type: ignore[assignment]
        kind = str(obj.get("kind") or "")
        raw = obj.get("config")
        config = _mapping(raw)
        blueprint = _mapping(obj.get("source")).get("blueprint")
        if isinstance(blueprint, str) and blueprint:
            explainer.blueprint_path = blueprint
        if isinstance(raw, (list, tuple)) and kind == "script":
            config = {"sequence": raw}
        if kind in ("automation", "script"):
            config = explainer.normalize(config)
        explainer.variables = fixed_variables(config)
        explainer.learn_names(config, kind)
        if kind == "automation":
            summary = explainer.automation(config)
        elif kind == "script":
            summary = explainer.script(config)
        elif kind == "scene":
            summary = explainer.scene(config)
        elif kind == "helper":
            summary = explainer.helper(obj, config)
        elif kind == "entity" and obj.get("section"):
            summary = explainer.yaml_entity(obj, config)
        else:
            label = explainer.x.KINDS.get(kind, "")
            name = explainer.quote(obj.get("name") or obj.get("id") or "?")
            summary = explainer.t("sum_generic", k=label, n=name).strip()
        if explainer.never:
            hint = explainer.t(
                "never_one" if explainer.never == 1 else "never_many", n=explainer.never
            )
            explainer.steps.insert(0, _note_step(explainer, hint) | {"no": "0", "kind": "hint"})
    except _Limit:
        cut = True
        summary = summary or _summary_only(explainer, obj)
        explainer.steps.append(_note_step(explainer, explainer.t("truncated", n="…")))
    except Exception:  # noqa: BLE001 - Schnittstelle: wirft nie
        summary = explainer.t("sum_failed")
    return {
        "summary": " ".join(str(summary).split()),
        "steps": explainer.steps,
        # Gekürzte Abläufe sagen nichts darüber, was fehlt.
        "never": 0 if cut else explainer.never,
        "named": sorted(explainer.named_ids),
        "mode_text": _mode_of(obj, language),
    }


def _mode_of(obj: Any, language: str) -> str | None:
    try:
        config = _mapping(_mapping(obj).get("config"))
        if _mapping(obj).get("kind") not in ("automation", "script") or not config:
            return None
        return mode_text(config.get("mode") or "single", config.get("max"), language)
    except Exception:  # noqa: BLE001
        return None


def _note_step(explainer: _Explainer, text: str) -> dict[str, Any]:
    return {
        "phase": "action",
        "no": "…",
        "depth": 0,
        "text": text,
        "entities": [],
        "note": None,
        "disabled": False,
        "code": None,
        "kind": "hint",
    }


def _summary_only(explainer: _Explainer, obj: Mapping[str, Any]) -> str:
    """Zusammenfassung für Objekte mit sehr vielen Schritten."""
    try:
        config = _mapping(obj.get("config"))
        first = explainer._first
        return explainer.flow_summary(
            explainer._flat_triggers(first(config, "triggers", "trigger")),
            _as_list(first(config, "conditions", "condition")),
            first(config, "actions", "action", "sequence"),
            obj.get("kind") == "script",
        )
    except Exception:  # noqa: BLE001
        return explainer.t("sum_failed")


def mode_text(mode: Any, maximum: Any, language: str) -> str | None:
    """Erklärung der Ausführungsart, etwa für die Objektseite."""
    phrases = Phrases({}, language)
    key = f"mode_{mode}"
    if not isinstance(mode, str) or key not in phrases.x.TEXT or mode == "max":
        return None
    text = phrases.t(key)
    if mode in ("queued", "parallel") and _is_number(maximum):
        text = phrases.t("mode_max", x=text, n=phrases.number(maximum))
    return text


# -- Kapitel und Haus -------------------------------------------------------------------------

_KIND_ORDER = (
    "automation",
    "script",
    "scene",
    "helper",
    "dashboard",
    "device",
    "entity",
)


def _count(phrases: Phrases, kind: str, number: int, nominative: bool = False) -> str:
    one, many = phrases.x.COUNTS.get(kind) or phrases.x.COUNTS["other"]
    if number == 1:
        return phrases.x.COUNTS_NOM.get(kind, one) if nominative else one
    return many.format(n=phrases.count(number))


def _count_kinds(phrases: Phrases, kinds: Iterable[Any]) -> str:
    counts: Counter[str] = Counter()
    for kind in kinds:
        name = str(kind)
        if name.startswith("ext") or name == "external":
            name = "external"
        counts[name if name in phrases.x.COUNTS else "other"] += 1
    order = (*_KIND_ORDER, "external", "other")
    return phrases.join([_count(phrases, kind, counts[kind]) for kind in order if counts[kind]])


def _text(parts: Iterable[str]) -> dict[str, Any]:
    return {
        "text": " ".join(part for part in parts if part),
        "origin": "rule",
        "facts": [],
    }


# Merker und Zähler sind Mittel zum Zweck, keine Wirkung im Haus
_INNER = frozenset(
    {"automation", "script", "scene", "timer", "counter", "schedule", "var", "input_boolean"}
    | {"input_button", "input_datetime", "input_number", "input_select", "input_text"}
)


def _chapter_lines(
    chapter: Mapping[str, Any], objects: Mapping[str, Any], phrases: Phrases
) -> list[str]:
    title = phrases.quote(chapter.get("title") or "?")
    ids = [x for x in _as_list(chapter.get("objects")) if isinstance(x, str)]
    members = [_mapping(objects.get(x)) for x in ids]
    members = [member for member in members if member]
    if not members:
        return [phrases.t("ch_empty", t=title)]
    contents = _count_kinds(phrases, (member.get("kind") for member in members))
    areas = [
        phrases.quote(name)
        for area in _as_list(chapter.get("areas"))
        if (name := phrases._lookup(f"area:{area}", str(area)))
    ]
    lines = []
    logic = [m for m in members if m.get("kind") in ("automation", "script")]
    running = [m for m in logic if m.get("kind") == "automation" and not _is_off(m)]
    # Zuerst, was das Thema bewirkt. Woraus es besteht, steht am Ende.
    if steered := _steered(members, objects, phrases):
        lines.append(phrases.t("ch_controls", t=title, x=steered))
    if not any(m.get("kind") == "automation" for m in members):
        lines.append(phrases.t("ch_no_logic"))
    # Zuletzt gelaufene Automationen sind die lebendigsten Beispiele, klare Sätze gehen aber vor.
    examples = sorted(running, key=lambda m: str(m.get("last_triggered") or ""), reverse=True)
    told = [(m, _example(m, phrases)) for m in examples]
    for member, text in sorted((x for x in told if x[1]), key=lambda x: x[1][0])[:2]:
        lines.append(phrases.t("ch_example", n=phrases.quote(member.get("name")), x=text[1]))
    operation = [
        phrases._clean(item["text"], 120)
        for item in _as_list(chapter.get("operation"))
        if isinstance(item, Mapping)
        and item.get("kind") != "automatic"
        and isinstance(item.get("text"), str)
        and item["text"].strip()
    ]
    if operation:
        if len(operation) > 4:
            operation = [*operation[:3], phrases.t("more", n=len(operation) - 3)]
        lines.append(phrases.t("ch_operate", x="; ".join(operation)))
    broken = [m for m in logic if m.get("state") == "unavailable"]
    for key, found in (
        ("ch_disabled", [m for m in logic if _is_off(m)]),
        ("ch_unavailable", broken),
    ):
        if found:
            names = [phrases.quote(m.get("name")) for m in found]
            lines.append(phrases.t(key, x=phrases.join(names, "and", 3)))
    if areas:
        key = "in_area" if len(areas) == 1 else "in_areas"
        place = phrases.t(key, x=phrases.join(areas, "and", MAX_LIST))
        lines.append(phrases.t("ch_contents_areas", t=title, x=contents, a=place))
    else:
        lines.append(phrases.t("ch_contents", t=title, x=contents))
    questions = chapter.get("open_questions")
    if _is_number(questions) and questions > 0:
        lines.append(
            phrases.t("ch_question")
            if questions == 1
            else phrases.t("ch_questions", n=phrases.count(questions))
        )
    return lines


def _example(member: Mapping[str, Any], phrases: Phrases) -> tuple[int, str] | None:
    """Kurztext eines Ablaufs und wie schwer er zu lesen ist (0 ist am besten)."""
    about = " ".join(str(member.get("description") or "").split())
    if 15 <= len(about) <= 220:
        return 0, about if about.endswith((".", "!", "?")) else f"{about}."
    text = member.get("summary")
    if not text:
        return None
    hard = (phrases.t("template_gap"), "(", "[")
    return 1 + sum(text.count(x) for x in hard) + len(text) // 200, text


def _steered(members: list[Mapping[str, Any]], objects: Mapping[str, Any], phrases: Phrases) -> str:
    """Was die Abläufe eines Themas schalten, das Häufigste zuerst."""
    found: dict[str, set[str]] = {}
    for member in members:
        if _is_off(member):
            continue
        for edge in map(_mapping, _as_list(member.get("edges_out"))):
            target = str(edge.get("to") or "")
            domain = target.partition(".")[0]
            if (
                edge.get("type") != "controls"
                or edge.get("disabled")
                or edge.get("idle")
                or ":" in target
                or domain in _INNER
                or phrases._lookup(target) in (None, "", target)
            ):
                continue
            found.setdefault(target, set()).add(str(member.get("id")))
    order = sorted(found, key=lambda x: (-len(found[x]), x))
    # Mehrere Entitäten können gleich heißen, einmal nennen genügt.
    names = list(dict.fromkeys(phrases.quote(phrases._lookup(x)) for x in order))
    return phrases.join(names, "and", 5) if names else ""


def _is_off(member: Mapping[str, Any]) -> bool:
    if member.get("kind") != "automation":
        return bool(member.get("disabled"))
    return bool(member.get("disabled")) or member.get("state") == "off"


def explain_chapter(
    chapter: dict, objects: dict[str, dict], names: dict[str, str], language: str
) -> dict:
    """Einleitung eines Kapitels aus gezählten Fakten. Wirft nie."""
    phrases = Phrases(names, language)
    try:
        lines = _chapter_lines(_mapping(chapter), _mapping(objects), phrases)
    except Exception:  # noqa: BLE001 - Schnittstelle: wirft nie
        lines = [phrases.t("ch_empty", t=phrases.quote("?"))]
    return {"summary": _text(lines)}


def _house_lines(book: Mapping[str, Any], phrases: Phrases) -> list[str]:
    meta = _mapping(book.get("meta"))
    counts = {k: v for k, v in _mapping(meta.get("counts")).items() if _is_number(v) and v > 0}
    lines = []

    def listed(*kinds: str, nominative: bool = False) -> str:
        return phrases.join(
            [_count(phrases, kind, counts[kind], nominative) for kind in kinds if kind in counts]
        )

    size = listed("device", "entity", "area", "integration")
    if size:
        location = meta.get("location")
        if isinstance(location, str) and location.strip():
            lines.append(phrases.t("house_intro", l=phrases.quote(location), x=size))
        else:
            lines.append(phrases.t("house_intro_plain", x=size))
    if logic := listed("automation", nominative=True):
        key = "house_automatic_one" if counts["automation"] == 1 else "house_automatic"
        lines.append(phrases.t(key, x=logic))
    # Skripte und Szenen laufen nie von selbst, jemand oder etwas startet sie.
    if called := listed("script", "scene", nominative=True):
        total = counts.get("script", 0) + counts.get("scene", 0)
        lines.append(phrases.t("house_called_one" if total == 1 else "house_called", x=called))
    chapters = [_mapping(x) for x in _as_list(book.get("chapters"))]
    chapters = [x for x in chapters if x.get("title")]
    chapters.sort(key=lambda x: -len(_as_list(x.get("objects"))))
    titles = [phrases.quote(x["title"]) for x in chapters]
    if len(titles) == 1:
        lines.append(phrases.t("house_chapter_one", x=titles[0]))
    elif 1 < len(titles) <= 6:
        lines.append(phrases.t("house_chapters_few", x=phrases.join(titles)))
    elif titles:
        lines.append(phrases.t("house_chapters", n=len(titles), x=phrases.join(titles[:4])))
    dashboards = [
        phrases.quote(obj.get("name"))
        for obj in map(_mapping, _mapping(book.get("objects")).values())
        if obj.get("kind") == "dashboard" and obj.get("name")
    ]
    if dashboards:
        lines.append(phrases.t("house_dashboards", x=phrases.join(dashboards, "and", 3)))
    findings = [_mapping(x) for x in _as_list(book.get("findings"))]
    findings = [x for x in findings if x and not x.get("ignored")]
    serious = sum(1 for x in findings if x.get("severity") == "warning")
    if len(findings) == 1:
        lines.append(phrases.t("house_finding_one"))
    elif findings:
        key = "house_findings" if serious else "house_findings_none"
        lines.append(phrases.t(key, n=phrases.count(len(findings)), w=phrases.count(serious)))
    questions = len(_as_list(book.get("questions")))
    if questions:
        lines.append(
            phrases.t("house_question")
            if questions == 1
            else phrases.t("house_questions", n=phrases.count(questions))
        )
    if not lines:
        lines.append(phrases.t("house_empty"))
    if meta.get("complete") is False:
        lines.append(phrases.t("house_incomplete"))
    return lines


def explain_house(book: dict, language: str) -> dict:
    """Gesamtüberblick aus gezählten Fakten. Wirft nie."""
    phrases = Phrases({}, language)
    try:
        lines = _house_lines(_mapping(book), phrases)
    except Exception:  # noqa: BLE001 - Schnittstelle: wirft nie
        lines = [phrases.t("house_empty")]
    return _text(lines)
