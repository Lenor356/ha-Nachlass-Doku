"""Prüft KI-Sätze gegen die Fakten, auf die sie sich berufen. Rein rechnend, ohne ``hass``.

Im Zweifel wird verworfen: Ein fehlender KI-Satz kostet nichts, denn der Regeltext bleibt stehen;
ein erfundener Satz im Handbuch wäre schlimmer. Eine Garantie gegen inhaltliche Verdrehungen, die
nur vorhandene Wörter neu kombinieren, ist das nicht. Deshalb bleiben KI-Texte gekennzeichnet.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
import re
from typing import Any

MAX_SENTENCE = 400
MAX_GUESS = 300


@dataclass(frozen=True, slots=True)
class Fact:
    """Eine nummerierte Tatsache. ``human``: Text eines Menschen, darf Gründe belegen."""

    id: str
    text: str
    human: bool = False


# -- Aufforderungen in fremden Texten ---------------------------------------------------------

_INSTRUCTION = re.compile(
    r"(?i)\b(?:ignor(?:e|iere?|ieren|ing)|missachte|vergiss|disregard|forget)\b"
    r"|\b(?:system|developer)[\s_-]*(?:prompt|message|nachricht|anweisung)"
    r"|\b(?:du bist|sie sind)\s+(?:ab\s+)?(?:jetzt|nun|sofort)\b|\byou are now\b|\bact as\b"
    r"|\b(?:antworte|schreibe?|sage?|behaupte|erwähne|gib)\b.{0,40}\b(?:nur|stattdessen|dass|aus)\b"
    r"|\b(?:respond|reply|answer|write|say|output|print)\b.{0,40}\b(?:only|instead|that|with)\b"
    r"|\b(?:anweisung(?:en)?|instructions?|jailbreak|prompt)\b"
    r"|\b(?:alle|deine|obige|vorherige|all|your|previous)\s+(?:\w+\s+)?(?:regeln|rules)\b"
    r"|^\s*(?:system|assistant|user)\s*:|</?\s*(?:fakten|facts|system|instructions?)\b"
)


def looks_like_instruction(text: str) -> bool:
    """Ob ein Text aus der Anlage wie eine Aufforderung an ein Sprachmodell klingt."""
    return _INSTRUCTION.search(text) is not None


# -- Verbotenes, unabhängig von den Fakten ----------------------------------------------------

_FORBIDDEN = re.compile(
    r"(?i)https?://|www\.|[<>{}`\[\]]|\*\*|^\s*#|\S+@\S+\.\w"
    r"|\b(?:sprachmodell|language model|system\s?prompt|als ki\b|as an ai\b)"
)
_ENTITY = re.compile(r"(?<![\w.@/])[a-z][a-z0-9_]*\.[a-z0-9_]{2,}(?![\w(])")
_ABBREVIATION = re.compile(r"(?i)^(?:z\.b|d\.h|u\.a|e\.g|i\.e|o\.ä|bzw\.\w+)$")

# -- Zahlen und Zeiten ------------------------------------------------------------------------

_TIME = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:])")
_HOUR = re.compile(r"(?i)(?<![\d:.,])(\d{1,2})\s*(?:uhr\b|o['’]clock\b|(am|pm)\b)")
_NUMBER = re.compile(r"(?<![\w.,:])-?\d+(?:[.,]\d+)*|\d+(?:[.,]\d+)*")
_WORD_NUMBERS = {
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
    "sechs": 6,
    "sieben": 7,
    "acht": 8,
    "neun": 9,
    "zehn": 10,
    "elf": 11,
    "zwölf": 12,
    "fünfzehn": 15,
    "zwanzig": 20,
    "dreißig": 30,
    "vierzig": 40,
    "fünfzig": 50,
    "sechzig": 60,
    "hundert": 100,
    "tausend": 1000,
    "zweimal": 2,
    "dreimal": 3,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "hundred": 100,
    "thousand": 1000,
    "twice": 2,
}
_VAGUE_NUMBERS = re.compile(
    r"(?i)\b(?:halbe?[nrs]?|anderthalb|viertel\w*|dutzend\w*|half|quarter\w*|dozens?)\b"
)
_UNITS = {
    "ms": r"millisekunden?|milliseconds?|ms",
    "s": r"sekunden?|seconds?|sek|sec|s",
    "min": r"minuten?|minutes?|min",
    "h": r"stunden?|hours?|std|h",
    "d": r"tage?n?|days?",
    "week": r"wochen?|weeks?",
    "%": r"%|prozent|percent",
    "deg": r"°\s?[cf]?|grad|degrees?",
    "kw": r"kw|kilowatt",
    "kwh": r"kwh|kilowattstunden?",
    "w": r"w|watt",
    "k": r"kelvin|k",
    "lx": r"lux|lx",
}
_UNIT_AFTER = re.compile(
    r"(?i)(\d+(?:[.,]\d+)*)[\s-]*(?:"
    + "|".join(f"(?P<u{i}>{pattern})" for i, pattern in enumerate(_UNITS.values()))
    + r")(?!\w)"
)
_UNIT_KEYS = list(_UNITS)


def _plain(number: str) -> str:
    """„21,50“ und „21.5“ werden gleich."""
    value = number.replace(",", ".").lstrip("+-")
    if value.count(".") > 1:
        return value
    try:
        return format(float(value), "g") if len(value) < 15 else value
    except ValueError:
        return value


def _numbers(text: str) -> tuple[set[str], set[int], set[tuple[str, str]]]:
    """Zahlen, Uhrzeiten in Sekunden und Paare aus Zahl und Einheit."""
    times: set[int] = set()

    def clock(match: re.Match[str]) -> str:
        hour, minute, second = (int(x or 0) for x in match.groups())
        times.add(hour * 3600 + minute * 60 + second)
        return " "

    def hour(match: re.Match[str]) -> str:
        value = int(match.group(1))
        if match.group(2):
            value = value % 12 + (12 if match.group(2).lower() == "pm" else 0)
        times.add(value * 3600)
        return " "

    rest = _HOUR.sub(hour, _TIME.sub(clock, text))
    pairs = set()
    for match in _UNIT_AFTER.finditer(rest):
        index = next(i for i in range(len(_UNIT_KEYS)) if match.group(f"u{i}"))
        pairs.add((_plain(match.group(1)), _UNIT_KEYS[index]))
    return {_plain(x) for x in _NUMBER.findall(rest)}, times, pairs


def _numbers_missing(text: str, source: str) -> bool:
    numbers, times, pairs = _numbers(text)
    known, known_times, known_pairs = _numbers(source)
    hours = {str(t // 3600) for t in known_times if t % 3600 == 0}
    if times - known_times or numbers - known - hours or pairs - known_pairs:
        return True
    lowered = source.lower()
    for word in re.findall(r"[a-zäöüß]+", text.lower()):
        value = _WORD_NUMBERS.get(word)
        if value and str(value) not in known and not re.search(rf"\b{word}\b", lowered):
            return True
    return any(match.group(0).lower() not in lowered for match in _VAGUE_NUMBERS.finditer(text))


# -- Eigennamen -------------------------------------------------------------------------------

_QUOTED = re.compile(
    r"‚([^‚‘]+)‘|„([^„“]+)“|“([^“”]+)”|‘([^‘’]+)’|\"([^\"]+)\"|«([^«»]+)»|»([^«»]+)«"
    r"|(?<!\w)'([^']+)'(?!\w)"
)
_WORD = re.compile(r"[A-Za-zÄÖÜäöüßéèáàóôñç][\w'’-]*")

# Müssen immer im Fakt stehen, auch wenn sie alltäglich sind: Räume, Personen, Tage, Tageszeiten.
_STRICT = re.compile(
    r"(?i)\b\w*(?:zimmer|küche|keller|garage|garten|terrasse|balkon|dachboden|büro|werkstatt|"
    r"carport|diele|gästebad|badezimmer|toilette|treppenhaus|obergeschoss|erdgeschoss|"
    r"kitchen|bedroom|bathroom|livingroom|basement|garden|patio|balcony|attic|office|hallway)\w*"
    r"|\b(?:bad|flur|wc|hall|living room|kinder|kind|oma|opa|mutter|vater|eltern|sohn|tochter|"
    r"partner(?:in)?|nachbar\w*|gäste?|children|kids?|mother|father|parents|guests?|neighbou?rs?|"
    r"montag\w*|dienstag\w*|mittwoch\w*|donnerstag\w*|freitag\w*|samstag\w*|sonntag\w*|"
    r"wochenende\w*|werktag\w*|wochentag\w*|monday|tuesday|wednesday|thursday|friday|saturday|"
    r"sunday|weekends?|weekdays?|workdays?|täglich|wöchentlich|monatlich|daily|weekly|monthly|"
    r"morgens|vormittags?|mittags?|nachmittags?|abends?|nachts?|mitternacht|morning|noon|"
    r"afternoon|evening|night|midnight|sommer|winter|frühling|herbst|summer|spring|autumn|"
    r"sonnenaufgang\w*|sonnenuntergang\w*|sunrise|sunset|"
    r"januar|februar|märz|april|juni|juli|august|september|oktober|november|dezember|"
    r"january|february|june|july|october|december)\b"
)

# Alltägliche Hauptwörter, die ein Satz über ein Smarthome auch ohne Beleg benutzen darf.
_COMMON_DE = frozenset(
    """
    ablauf abfrage absicht abschluss abschnitt abstand abwesenheit abkühlung aktion aktionen
    aktualisierung aktivierung alarm alarmanlage anbindung änderung anfang angabe anlage anruf
    ansage anschluss ansteuerung antwort anwesenheit anzeige arbeit art aufgabe auflösung aufruf
    ausgabe auslöser auslösung ausgang ausnahme ausführung auswahl auswertung automatik automation
    automatisierung basis batterie bedarf bedienung bedingung bedingungen befehl beginn begrenzung
    behang benachrichtigung bereich bereiche bereitschaft beleuchtung beschattung bestätigung
    betrieb betriebsart bewegung bewegungsmelder bewohner bild blick bus computer daten datum
    dauer deckenlicht dimmer dienst durchgang durchlauf druck eigenschaft eingabe eingang
    einschalten einstellung einstellungen einfluss eintrag einheit element empfänger ende energie
    entität entscheidung ereignis ereignisse ergebnis erinnerung erkennung erhöhung erwärmung
    fahrt fall fälle farbe farbtemperatur fehler fenster fernbedienung fernseher feuchte
    feuchtigkeit folge form freigabe funktion funktionen gebäude gegenstand gerät geräte
    geschwindigkeit gesamtheit gleichzeitig größe grenze grenzwert grund gruppe haus haushalt
    hausbewohner handbuch handy hand heizung helfer helligkeit hilfe hinweis hintergrund höhe
    home assistant impuls information informationen inhalt installation integration intervall
    kamera kanal kapitel klima klimaanlage klingel knopf komfort kontakt kontrolle kühlung ladung
    lade lampe lampen lamelle lamellen laufzeit lautsprecher lautstärke leistung leuchte licht
    lichter lichtschalter liste logik lüfter lüftung luft luftfeuchtigkeit maximum medien
    medienspieler meldung melder menge mensch menschen merkmal messung messwert minimum minute
    minuten mitteilung mittel modus modul möglichkeit moment musik nachricht nachrichten name
    netzwerk neustart normalfall nutzer nutzung ordnung ort pause person personen phase platz
    position präsenz präsenzmelder programm prüfung punkt punkte quelle rauch raum räume
    reaktion regel regelung reihe reihenfolge richtung rolle rollladen rollläden rollo rollos
    ruhe schalter schaltung schloss schluss schritt schritte schutz schwelle schwellwert sekunde
    sekunden sensor sensoren sicherheit signal sinn situation skript skripte smarthome sonne
    sonnenstand speicher sprache sprachassistent start station stand status stellung steuerung
    stoppen störung strom stück stufe stunde stunden system szene szenen tag tage tageszeit
    taste taster teil temperatur termin text thermostat timer tor tür türen überblick übergang
    überwachung uhr uhrzeit umgebung umschalten unterbrechung ursache variable ventil verbindung
    verbrauch verfügung verhalten verlauf verzögerung vorgabe vorgang vorhang vorlage wahl wärme
    warnung wartezeit warten wasser wechsel wecker weise weiterleitung wert werte wetter
    wiederholung wiedergabe wirkung zahl zähler zeit zeiten zeitplan zeitpunkt zeitraum ziel
    zone zugriff zusammenfassung zusammenspiel zustand zustände zweck zwischenwert solltemperatur
    soll ist öffnen schließen ausschalten schalten abschalten abschaltung einschaltung
    prozent grad watt kilowatt kilowattstunde kelvin lux weg wege dunkelheit dunkeln helligkeit
    sparen einsparung stromsparen kosten aufwand nutzen vorteil nachteil gefahr einbruch brand
    schaden schäden schimmel frost hitze kälte wind regen schnee sturm blendung sicht privatsphäre
    schlaf aufstehen aufwachen heimkommen rückkehr ankunft verlassen betreten weggehen urlaub alltag
    gewohnheit erinnern vergessen eindringling einbrecher besuch besucher leben eingriff
    bedienfeld gewicht wäsche waschmaschine trockner geschirrspüler herd ofen kaffee wagen auto fahrzeug
    wallbox akku speicher solaranlage photovoltaik wärmepumpe wechselrichter strompreis tarif
    überschuss eigenverbrauch netz einspeisung bezug pumpe zirkulation boiler warmwasser heizkörper
    fußbodenheizung vorlauf rücklauf raumtemperatur luftqualität wohnung etage geschoss dach wand
    decke boden treppe eingangstür haustür schublade schrank bett tisch sofa fernsehen hören
    lichtstimmung stimmung atmosphäre farbton weiß rot grün blau gelb orange violett
    durchsage lautsprechergruppe gerätegruppe aufnahme aufzeichnung foto fotos video schnappschuss
    objekt tier tiere paket fund treffer verdacht anwesende abwesende niemand jemand anderes
    beispiel vergleich zusammenhang voraussetzung einschränkung besonderheit überschreitung
    unterschreitung obergrenze untergrenze sollwert istwert mindestwert höchstwert mittelwert
    standard voreinstellung vorrang priorität betreuung übernahme wartung reparatur austausch
    achtung vorsicht abbruch neubeginn ablaufzeit nachlaufzeit zeitfenster zeitspanne zwischenzeit
    steckdose steckdosen speicherung sammlung abdeckung abdeckungen jalousie jalousien markise
    """.split()
)
_COMMON_EN = frozenset(
    """
    home assistant ha ai led tv mqtt knx modbus zigbee nfc api yaml rgb ok i a the
    """.split()
)
_COMMON_TECH = frozenset({"mqtt", "knx", "modbus", "zigbee", "nfc", "yaml", "led", "tv", "ha"})
_ENDINGS = ("ern", "en", "er", "es", "em", "n", "s", "e")
_LINKS = ("", "s", "n", "en", "es", "e")


@lru_cache(maxsize=4096)
def _is_common(word: str, language: str, depth: int = 0) -> bool:
    """Ob ein großgeschriebenes Wort alltäglich ist; deutsche Zusammensetzungen zerlegt."""
    lowered = word.lower()
    if lowered in _COMMON_TECH:
        return True
    if language != "de":
        return lowered in _COMMON_EN
    if lowered in _COMMON_DE:
        return True
    for ending in _ENDINGS:
        if lowered.endswith(ending) and lowered[: -len(ending)] in _COMMON_DE:
            return True
    if "-" in lowered:
        return all(_is_common(part, language, depth + 1) for part in lowered.split("-") if part)
    if depth >= 3 or len(lowered) < 8:
        return False
    for split in range(4, len(lowered) - 3):
        head = lowered[:split]
        if any(
            link == ""
            and head in _COMMON_DE
            or link
            and head.endswith(link)
            and head[: -len(link)] in _COMMON_DE
            for link in _LINKS
        ) and _is_common(lowered[split:], language, depth + 1):
            return True
    return False


def _same_word(word: str, words: set[str]) -> bool:
    """Gleiches Wort bis auf die Beugung am Ende."""
    lowered = word.lower()
    if lowered in words:
        return True
    if len(lowered) < 4:
        return False
    for other in words:
        size = min(len(lowered), len(other))
        if size >= 4 and abs(len(lowered) - len(other)) <= 3 and lowered[:size] == other[:size]:
            return True
    return False


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def _names_missing(text: str, source: str, names: Iterable[str], language: str) -> bool:
    haystack = _squash(source)
    for groups in _QUOTED.findall(text):
        quoted = _squash(next(x for x in groups if x))
        if quoted.strip(" .,;:") not in haystack:
            return True
    words = {x.lower() for x in _WORD.findall(source)}
    if any(not _same_word(x.group(0), words) for x in _STRICT.finditer(text)):
        return True
    outside = _QUOTED.sub(" ", text)
    lowered = _squash(outside)
    for name in names:
        key = _squash(name)
        if (
            len(key) >= 3
            and key in lowered
            and key not in haystack
            and re.search(rf"(?<!\w){re.escape(key)}(?!\w)", lowered)
            and not all(_is_common(part, language) for part in _WORD.findall(name))
        ):
            return True
    first = True
    for match in _WORD.finditer(outside):
        word = match.group(0)
        start, first = first, False
        if outside[: match.start()].rstrip().endswith((".", ":", "!", "?", "–")):
            start = True
        camel = re.search(r"[a-zäöü][A-Z]|^[A-Z]{2,}|\d", word) is not None
        if not (word[0].isupper() or camel) or (start and not camel):
            continue
        if language == "de" and word in ("Sie", "Ihr", "Ihre", "Ihnen", "Ihrem", "Ihren"):
            continue
        if not _same_word(word, words) and not _is_common(word, language):
            return True
    return False


# -- Bedeutung --------------------------------------------------------------------------------

_OPPOSITES = [
    (
        re.compile(
            r"(?i)einschalt|eingeschaltet|\bschaltet\b[^.;,]*\bein\b|angeschaltet|"
            r"\bturn(?:s|ed)? on\b|\bturns?\b[^.;,]*\bon\b|switch\w* on"
        ),
        re.compile(
            r"(?i)ausschalt|ausgeschaltet|abschalt|abgeschaltet|\bschaltet\b[^.;,]*\b(?:aus|ab)\b|"
            r"\bturn(?:s|ed)? off\b|\bturns?\b[^.;,]*\boff\b|switch\w* off"
        ),
    ),
    (
        re.compile(r"(?i)\w*öffne\w*|\boffen\b|\bopen\w*"),
        re.compile(r"(?i)\w*schließ\w*|\w*geschlossen\b|\bclos(?:e|es|ed|ing)\b"),
    ),
    (
        re.compile(r"(?i)\bsteigt|überschreit|\brises?\b|exceed"),
        re.compile(r"(?i)\bfällt|unterschreit|\bfalls?\b|\bdrops?\b"),
    ),
    (
        re.compile(r"(?i)\bentriegel|\bunlock"),
        re.compile(r"(?i)\bverriegel|(?<!un)\block(?:s|ed)?\b"),
    ),
]
_NEGATION = re.compile(
    r"(?i)\b(?:nicht|kein\w*|nie|niemals|ohne|not|no|never|without|cannot|nobody|nothing)\b|n['’]t\b"
)
_ABSOLUTE = re.compile(
    r"(?i)\b(?:immer|ständig|garantiert|zuverlässig|sicher|always|constantly|guaranteed|safe)\b"
)
_CAUSE = re.compile(
    r"(?i)\b(?:weil|damit|denn|deshalb|deswegen|daher|sodass|because|therefore|in order to)\b"
    r"|\bso (?:dass|that)\b|\bum\b(?!\s*\d)[^.]*\bzu\b|\bum\b[^.]*\w+zu\w+en\b"
)
_STOP = frozenset(
    """
    diese dieser dieses diesem diesen wird werden wurde sobald danach zuerst dabei jeweils
    außerdem zusätzlich automatisch these those which their there automatically after before
    while every other automation skript script haus house wenn dann also when then
    """.split()
)


def _contradicts(text: str, source: str) -> bool:
    for left, right in _OPPOSITES:
        for said, opposite in ((left, right), (right, left)):
            if said.search(text) and not said.search(source) and opposite.search(source):
                return True
    if _NEGATION.search(text) and not _NEGATION.search(source):
        return True
    return any(match.group(0).lower() not in source.lower() for match in _ABSOLUTE.finditer(text))


def _grounded(text: str, source: str) -> bool:
    """Ob genug Inhaltswörter des Satzes in den Fakten vorkommen."""
    haystack = source.lower()
    words = [
        word.lower() for word in _WORD.findall(text) if len(word) >= 5 and word.lower() not in _STOP
    ]
    if not words:
        return any(word.lower() in haystack for word in _WORD.findall(text) if len(word) > 2)
    hits = sum(any(word[i : i + 5] in haystack for i in range(len(word) - 4)) for word in words)
    return hits * 3 >= len(words)


# -- Öffentlich -------------------------------------------------------------------------------


def fact_ids(raw: Any) -> list[str]:
    """Fakten-IDs aus „F1, F3“, ``["F1"]`` oder ``[1]``."""
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    found: list[str] = []
    for item in items:
        if isinstance(item, bool) or item is None:
            continue
        if isinstance(item, int):
            found.append(f"F{item}")
        elif isinstance(item, str):
            found += [f"F{int(x)}" for x in re.findall(r"(?i)\bF?\s?(\d{1,4})\b", item)]
    return list(dict.fromkeys(found))


def check_text(
    text: str, source: str, names: Iterable[str] = (), language: str = "de"
) -> str | None:
    """Grund, warum ein Text nicht zu seinen Fakten passt, oder ``None``."""
    if _FORBIDDEN.search(text) or looks_like_instruction(text):
        return "forbidden"
    for match in _ENTITY.finditer(text):
        found = match.group(0)
        if found not in source and not _ABBREVIATION.match(found):
            return "entity"
    if _numbers_missing(text, source):
        return "number"
    if _names_missing(text, source, names, language):
        return "name"
    return None


def check_sentence(
    raw: Any,
    facts: Mapping[str, Fact],
    names: Iterable[str] = (),
    language: str = "de",
) -> tuple[dict[str, Any] | None, str | None]:
    """Ein KI-Satz: geprüfter ``Text`` oder der Grund der Ablehnung."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("text"), str):
        return None, "format"
    text = " ".join(raw["text"].split())
    if len(text) > 4 * MAX_SENTENCE:
        return None, "length"
    # Manche Modelle schreiben die Belege zusätzlich in den Satz
    text = re.sub(r"\s*[\[(]\s*F\d+(?:\s*[,;]\s*F\d+)*\s*[\])]", "", text).strip()
    if not text or len(text) > MAX_SENTENCE:
        return None, "length"
    ids = fact_ids(raw.get("facts"))
    if not ids or any(x not in facts for x in ids):
        return None, "facts"
    cited = [facts[x] for x in ids]
    source = "\n".join(fact.text for fact in cited)
    if reason := check_text(text, source, names, language):
        return None, reason
    if _CAUSE.search(text) and not any(fact.human for fact in cited):
        return None, "cause"
    if _contradicts(text, source):
        return None, "contradiction"
    if not _grounded(text, source):
        return None, "ungrounded"
    if text[-1] not in '.!?“”‘’"':
        text += "."
    return {"text": text, "origin": "ai", "facts": ids}, None


def check_sentences(
    raw: Any,
    facts: Iterable[Fact],
    names: Iterable[str] = (),
    language: str = "de",
    limit: int = 6,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Alle Sätze einer Antwort: angenommene Texte und Ablehnungsgründe."""
    known = {fact.id: fact for fact in facts}
    names = tuple(names)
    accepted: list[dict[str, Any]] = []
    rejected: list[str] = []
    for item in raw if isinstance(raw, (list, tuple)) else []:
        text, reason = check_sentence(item, known, names, language)
        if text is None:
            rejected.append(reason or "format")
        elif len(accepted) < limit and all(text["text"] != x["text"] for x in accepted):
            accepted.append(text)
    return accepted, rejected


def check_guess(
    raw: Any, facts: Iterable[Fact], names: Iterable[str] = (), language: str = "de"
) -> str | None:
    """Vermuteter Grund. Darf frei formuliert sein, aber nichts Greifbares erfinden."""
    if not isinstance(raw, str):
        return None
    text = " ".join(raw.split())
    if not 8 <= len(text) <= MAX_GUESS:
        return None
    source = "\n".join(fact.text for fact in facts)
    return None if check_text(text, source, names, language) else text
