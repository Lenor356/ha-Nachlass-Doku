"""Entfernt Geheimnisse und ersetzt auf Wunsch persönliche Angaben.

Vier Wege führen zur Schwärzung, der sicherste zuerst:

1. Herkunft: HAs YAML-Lader merkt sich an Texten, Listen und Wörterbüchern die Datei. Was aus
   ``secrets.yaml`` stammt, wird entfernt, egal wie harmlos der Wert aussieht. Zahlen tragen
   keine Herkunft; dafür lädt ``ha_internals.load_yaml_tree`` die Konfiguration ein zweites Mal
   mit Platzhaltern (:class:`SecretMarker`), und :func:`apply_markers` überträgt sie an
   dieselbe Stelle.
2. Feldname: ``password``, ``mqtt_pass``, ``accessKey``, ``pin_tor`` und Ähnliches
   (:func:`is_sensitive_field`), auch wenn darunter eine Liste oder ein Wörterbuch steht.
3. Muster im Text: Zugangsdaten in Adressen und Befehlen, Tokens, „Passwort lautet …“,
   Vergleiche und Zuweisungen in Templates.
4. Wert: Ein Geheimwert, der noch einmal von Hand irgendwo eingetippt wurde, wird nur ersetzt,
   wenn er eindeutig genug ist (:class:`SecretIndex`):

   - Texte ab 8 Zeichen oder ab 4 Zeichen mit Ziffer überall, kürzere nur als ganzer Wert.
   - Zahlen ab 6 Stellen überall, 4- und 5-stellige nur, wenn der Name in ``secrets.yaml`` auf
     ein Geheimnis hinweist (``pin``, ``alarm_code``), und nie in Messfeldern wie ``above``.
   - Nie, wenn der Wert ein Wort ist, das die Anlage selbst benutzt: Domänen, Aktionen, Namen
     von Bereichen und Geräten, Auswahlwerte. Sonst zerstörte ``mqtt_user: homeassistant``
     jede Aktion ``homeassistant.turn_on``.

   Lässt sich die Konfiguration nicht laden, fehlt Weg 1 für Zahlen. Dann gilt für Zahlen
   ``strict``: ab 3 Stellen überall ersetzen.

Bewusste Lücke: Ein Passwort, das wie ein Alltagswort der Anlage lautet und außerhalb eines
passenden Felds oder Satzes noch einmal eingetippt ist, bleibt stehen. Es lässt sich vom
Alltagswort nicht unterscheiden.

Laufzeit: Ein regulärer Ausdruck hält den Interpreter fest, solange er rechnet, und damit ganz
Home Assistant. Deshalb kürzt :func:`shorten` zuerst Unlesbares und Überlanges, und jeder Ausdruck
hier ist so gebaut, dass er nur am Wortanfang beginnt und begrenzt oder ohne Zurückgehen
(``++``, ``*+``) weiterliest.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
import os
import re
from typing import Any, NamedTuple

from ..const import REDACTED
from ..jinja import regions

LEVEL_PUBLIC = "public"
SECRETS_FILE = "secrets.yaml"

# ---- Feldnamen ------------------------------------------------------------------------------

_EXACT_FIELDS = frozenset(
    {
        "accesstoken",
        "auth",
        "authkey",
        "chat_id",
        "client_id",
        "cloudhook_url",
        "gps",
        "latitude",
        "longitude",
        "noise_psk",
        "phone",
        "phone_number",
        "tag_id",
        "username",
        "webhook_id",
        "webhook_url",
    }
)
_SECRET_TOKENS = frozenset(
    {
        "apikey",
        "apikeys",
        "authorization",
        "bearer",
        "cookie",
        "cookies",
        "credential",
        "credentials",
        "geheim",
        "geheimnis",
        "geheimzahl",
        "pass",
        "pin",
        "pincode",
        "pincodes",
        "pins",
        "psk",
        "pw",
        "pwd",
        "secret",
        "secrets",
        "token",
        "tokens",
    }
)
_PASSWORD_ENDINGS = (
    "password",
    "passwords",
    "passwort",
    "passworte",
    "passwoerter",
    "passwd",
    "kennwort",
    "kennwoerter",
    "passphrase",
    "passcode",
    "passcodes",
    "token",
    "tokens",
)
# „key“ allein ist meist harmlos, mit einem dieser Wörter davor nicht.
_KEY_OWNERS = frozenset(
    "access aes api app auth client encryption host license link local master netzwerk network "
    "private security session shared signing ssid wifi wlan wpa".split()
)
_HARMLESS_CODES = frozenset(
    "bar button color colour command country currency error event exit farb fehler g http hvac ir "
    "key laender landes lang language op post postal qr quell raw region response return rf scan "
    "source state status uni weather zip en de".split()
)
# Letzter Namensteil, der sagt: Hier steht eine Eigenschaft, nicht das Geheimnis selbst.
_HARMLESS_LAST = frozenset(
    "count description enabled entity expiration expires expiry filter format helper label length "
    "limit mode name required sensor slot state title type valid".split()
)
_HARMLESS_FIRST = frozenset("max min num total".split())
_UMLAUT_NAMES = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_HARMLESS_VALUES = frozenset(
    {
        "",
        "on",
        "off",
        "unknown",
        "unavailable",
        "none",
        "null",
        "true",
        "false",
        "basic",
        "digest",
        "toggle",
    }
)
_COMMAND_CODE = re.compile(r"^(?:KEY|BTN|CMD|POWER|VOLUME|MUTE|MENU|INPUT|HDMI)(?:_[A-Z0-9]+)*$")
# Felder, in denen eine vierstellige Zahl eine Messgröße oder Adresse ist, keine PIN.
_NUMBER_FIELDS = frozenset(
    "above address below brightness color_temp color_temp_kelvin count days delay duration for "
    "hours humidity interval kelvin length max max_temp milliseconds min min_temp minutes offset "
    "port position power register scan_interval seconds slave step temperature timeout transition "
    "unit".split()
)


@lru_cache(maxsize=20_000)
def _name_kind(name: str) -> str | None:
    """``"code"`` (kurze Zahlen darin sind harmlos), ``"secret"`` oder ``None``."""
    text = _CAMEL.sub("_", name.strip()).lower().translate(_UMLAUT_NAMES)
    parts = [re.sub(r"\d+$", "", p) for p in re.split(r"[^a-z0-9]+", text)]
    parts = [p for p in parts if p]
    if not parts:
        return None
    joined = "_".join(parts)
    if joined in _EXACT_FIELDS:
        return "secret"
    last = parts[-1]
    if last in _HARMLESS_LAST or parts[0] in _HARMLESS_FIRST:
        return None
    if "pin" in parts or "pins" in parts:
        return "code"
    if last in ("code", "codes") or last.endswith(("code", "codes")):
        stem = re.sub(r"s?codes?$", "", last) or (parts[-2] if len(parts) > 1 else "")
        return None if stem in _HARMLESS_CODES else "code"
    if len(parts) > 1 and parts[-2:] in (["low", "pass"], ["high", "pass"], ["band", "pass"]):
        return None
    if any(p in _SECRET_TOKENS or p.endswith(_PASSWORD_ENDINGS) for p in parts):
        return "secret"
    if len(parts) > 1 and last in ("key", "keys", "schluessel") and parts[-2] in _KEY_OWNERS:
        return "secret"
    if last.endswith("schluessel") and last.removesuffix("schluessel") in _KEY_OWNERS:
        return "secret"
    return "secret" if len(parts) > 1 and last == "auth" else None


def is_sensitive_field(name: Any) -> bool:
    """Sagt, ob ein Feldname auf ein Geheimnis hinweist."""
    return isinstance(name, str) and len(name) < 200 and _name_kind(name) is not None


# ---- Muster in Texten -----------------------------------------------------------------------

_ENTITY = re.compile(r"^[a-z_][a-z0-9_]*\.[a-z0-9_]+$")
_ENTITY_DOMAINS = frozenset(
    "binary_sensor input_boolean input_button input_datetime input_number input_select input_text "
    "number select sensor text".split()
)
# Billige Vorprüfung: Ohne eines dieser Stücke steht in einem Text kein Geheimnis, das über
# seinen Zusammenhang erkennbar wäre.
_HINT = re.compile(
    r"(?i)pass|kennw|pw|pin|code|token|secret|geheim|psk|key|auth|cookie|credential|itude|"
    r"webhook|hooks\.|login|zugang|anmeld|benutzer|schl(?:ü|ue)ssel|wlan|wifi|curl|mosquitto|mysql|maria|smb|sudo|redis|ipmi|snmp|openssl|user|://|bot\d"
)
_URL_LOGIN = re.compile(
    r"(?i)\b([a-z][a-z0-9+.\-]{0,20}://)[^\s/@:'\"<>]{1,200}:(?!\d{1,5}/)[^\s'\"<>]{0,300}@"
)
_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]{0,20}://)[^\s/@'\"<>]{1,300}@")
_URL_QUERY = re.compile(
    r"(?i)((?:[?&;]|(?<=/))(?:[\w\-]{0,40}(?:token|passw\w{0,20}|pass|pas|pwd|secret|api_?key|authkey|"
    r"psk)|key|code|auth|sid|session|sessionid|jsessionid|hash|subscription-key|appid|authsig|sig|signature|user|username|usr|loginuse)=)[^&\s'\"<>#]+"
)
_WEBHOOKS = re.compile(
    r"(?i)(/api/webhook/|hooks\.slack\.com/\w{1,20}/|discord(?:app)?\.com/api/(?:v\d{1,3}/)?webhooks/|"
    r"webhook\.office\.com/|outlook\.office\.com/webhook/|hooks\.nabu\.casa/|"
    r"hooks\.zapier\.com/hooks/|maker\.ifttt\.com/trigger/[^/\s]{1,100}/(?:json/)?with/key/)"
    r"[\w\-%.~/@]+"
)
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s{1,9}[A-Za-z0-9._~+/\-]{8,}+=*")
_HEADER = re.compile(
    r"(?i)((?:\b|_)(?:authorization|cookie)\\*+['\"]?\s*+[:=]\s*+\\*+['\"]?)(?!\s*\{)[^'\"\n,}\\]+"
)
# „Login admin:geheim“
_LOGIN = re.compile(
    r"(?i)(\b(?:login|logins|zugang|zugangsdaten|anmeldung|benutzer|user)\b[\s:=*_`]{1,9}"
    r"(?=[\w.@\-]*+:)[\w.@\-]*[^\W\d][\w.@\-]*:)(?!//)[^\s'\",;]+"
)
# Lange Stücke aus Buchstaben und Ziffern im Pfad einer Adresse sind fast immer Schlüssel.
_URL_PATH_KEY = re.compile(
    r"(?i)(\b[a-z][a-z0-9+.\-]{0,20}://[^\s'\"<>?#]{0,300}?/(?:private-)?)"
    r"(?=[\w\-]*\d)(?=[\w\-]*[a-z])[\w\-]{20,}(?=[/?#\s'\"<>]|$)"
)
_COMMANDS = (
    re.compile(
        r"(\b(?:redis-cli\b[^|;\n]{0,300}?\s-a|ipmitool\b[^|;\n]{0,300}?\s-P|"
        r"snmp\w{1,12}\b[^|;\n]{0,300}?\s-c|openssl\b[^|;\n]{0,300}?\s-k|"
        r"curl\b[^|;\n]{0,300}?\s(?:-b|--cookie))\s{1,9})(?:'[^']*'|\"[^\"]*\"|\S+)"
    ),
    re.compile(r"((?<!\S)--key[\s=]{1,9})(?!-)(?:'[^']*'|\"[^\"]*\"|[^\s{]\S*)"),
    re.compile(r"(\becho\s{1,9})(?:'[^']*'|\"[^\"]*\"|\S+)(?=\s{0,9}\|\s{0,9}sudo\s[^|]{0,60}-S)"),
    re.compile(r"(\s(?:-u|--user|--proxy-user)[\s=]{0,9}['\"]?[^\s:'\"]{1,200}:)[^\s'\"]+"),
    re.compile(r"(\bsshpass\s{1,9}(?:-\w\s{1,9}){0,4}?-p\s{0,9})(?:'[^']*'|\"[^\"]*\"|\S+)"),
    re.compile(
        r"(\b(?:mysql|mysqldump|mysqladmin|mariadb|mariadb-dump)\b[^|;\n]{0,300}?\s-p)"
        r"(?:'[^']*'|\"[^\"]*\"|[^\s-]\S*)"
    ),
    re.compile(r"(\bmosquitto_\w{1,9}\b[^|;\n]{0,300}?\s-P\s{0,9})(?:'[^']*'|\"[^\"]*\"|\S+)"),
    re.compile(r"(\bsmb\w{1,20}\b[^|;\n]{0,300}?\s-U\s{0,9}['\"]?[^\s%'\"]{1,100}%)[^\s'\"]+"),
    re.compile(
        r"((?<!\S)--?[\w-]{0,40}(?:password|passwd|passphrase|pass|token|secret|api-?key)\s{1,9})"
        r"(?!-)(?:'[^']*'|\"[^\"]*\"|[^\s{]\S*)",
        re.IGNORECASE,
    ),
)
_PEM = re.compile(r"(-----BEGIN [A-Z ]{0,40}-----)[^-]++")
_JWT = re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?")
_TELEGRAM = re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}")
_KNOWN_KEYS = re.compile(
    r"\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{16,}|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}|"
    r"\bglpat-[\w-]{16,}|\bxox[abprs]-[\w-]{10,}|\bAIza[\w-]{30,}|\bAKIA[A-Z0-9]{16}\b"
)
_COORDINATES = re.compile(
    r"(?<![\d.])-?\d{1,2}\.\d{4,20}\s{0,5}[,;/ ]\s{0,5}-?\d{1,3}\.\d{4,20}(?![\d.])"
)

# Auszeichnung und Leerraum, die zwischen Bezeichnung und Wert stehen können
_MARK = r"(?:[\s*_`~>•]|-(?=\s)|<[^<>\n]{1,100}+>|&nbsp;)"
_NOTE = r"(?:\([^()\n]{0,40}\))"
_NAME_START = r"(?<![\w\-])"
# Bezeichnung und Trenner: „password:“, „**Passwort:** “, „<b>PIN</b> = “, „"token": “
_LABEL = re.compile(
    rf"{_NAME_START}((?:(?:api|access|private|wlan|wifi)[ ])?[\w\-]{{1,300}}+)"
    rf"(\\*+['\"]?{_MARK}*+(?:{_NOTE}{_MARK}*+)?(?:[:=](?![=/])|→){_MARK}*+)",
    re.IGNORECASE,
)
# „| Passwort | geheim |“ und „<td>Passwort</td><td>geheim</td>“
_CELL = re.compile(
    rf"{_NAME_START}([\w\-]{{1,300}}+)({_MARK}*+(?:{_NOTE}{_MARK}*+)?\|{_MARK}*+)([^|\n]+)"
)
_TABLE_CELL = re.compile(
    rf"(?i){_NAME_START}([\w\-]{{1,300}}+)((?:[^\S\n]|:|</(?!t[dh])[^<>\n]{{1,20}}>)*+"
    rf"</t[dh]>\s*+<t[dh]\b[^<>\n]{{0,100}}+>{_MARK}*+)([^<\n]+)"
)
_TABLE_RULE = re.compile(r"^[\s|:\-]+$")
_VALUE = re.compile(
    r"\\*+\"[^\"\n]*\"|\\*+'[^'\n]*'|"
    r"(?:(?!</|<br|\|(?:\s|$)|[,;](?:\s|$|[\"'}\]]))[^\s'\"}\]])+",
    re.IGNORECASE,
)
_PASSWORD_WORD = (
    rf"(?:{_NAME_START}[\w\-]{{0,80}}?(?:passwor[dt]|passwd|kennwort|passphrase|passcode)(?:es|s)?\b|"
    r"\b(?:pw|psk)\b|"
    r"\b(?:wlan|wifi|wpa2?|api|netzwerk)[ \-]?(?:key|schl(?:ü|ue)ssel)\b)"
)
_SAYS = re.compile(
    rf"({_PASSWORD_WORD}(?:\s{{1,5}}[^\s:.!?]{{1,60}}){{0,5}}?\s{{0,5}}"
    rf"(?:\b(?:ist|lautet|hei(?:ß|ss)t|is|war|was)\b|:(?!//)){_MARK}*+"
    r"(?:(?:jetzt|nun|now|immer|noch|still|also)\s{1,5})?[\"'„“‚(*_`]*+)([^\s\"'“”‘)]{2,})",
    re.IGNORECASE,
)
_PLAIN = re.compile(
    rf"({_PASSWORD_WORD}(?:\s{{0,5}}{_NOTE})?(?:{_MARK}|[\"'„(\-–—])++)([^\s\"'“”),;]{{3,}})",
    re.IGNORECASE,
)
_LOOKS_SECRET = re.compile(r"\d|[a-zäöüß][A-ZÄÖÜ]|[!$%&#@+*?=]\w|\w[!$%&#@+*=]")
_NOT_A_SECRET = frozenset(
    "als am an auf bei beim bekannt changed das dem den der des die ein eine einem einen einer "
    "erforderlich falsch found für for geändert gespeichert gesetzt gleich hier hinterlegt im in "
    "incorrect ins invalid is ist kein keine leer mit missing necessary needed nicht not notiert "
    "nötig nur ok on oder on over richtig set siehe steht stored the to und unbekannt ungültig "
    "unter unverändert von vom vorhanden wie wird wrong zu zum zur zurückgesetzt".split()
)
_NUMBER_AFTER = re.compile(
    rf"({_NAME_START}[\w\-]{{0,80}}?(?:pins?|codes?|passwor[dt]|kennwort|geheimzahl)\b)"
    r"((?:[^.!?\n]|\.(?!\s{1,5}[A-ZÄÖÜ])){3,60})",
    re.IGNORECASE,
)
_SPOKEN_NUMBER = re.compile(
    r"(?<![\w.,:/•])(\d{3,10}|\d{1,2}(?:[ \-]\d{2}){1,4})(?![\w:/]|[.,]\d|\s*(?:uhr|watt|kw|w|lux|"
    r"grad|°|%|euro|€|sek\w*|min\w*|stunden?|tagen?|meter|cm|mm|k|v|ms|hours?|days?)(?!\w))",
    re.IGNORECASE,
)
_NOT_A_CODE = re.compile(r"(?i)(?:seit|jahr|since|year|version|port|gpio|raum|room)\s*$")
_NUMBER_BEFORE = re.compile(
    r"(?<![\w.,:/•])\d{3,10}(?=\s{1,5}(?:ist|is|war|was)\s{1,5}(?:\w{1,60}\s{1,5}){0,2}"
    r"[\w\-]{0,80}(?:pin|code)\b)",
    re.IGNORECASE,
)

# ---- Muster in Templates --------------------------------------------------------------------

_TEMPLATE = re.compile(r"\{\{|\{%|\[\[\[")
_SENSITIVE_WORDS = (
    r"(?:(?<!\w)\w{0,80}?(?:(?:passwor[dt]|passwd|kennwort|passphrase|token|secret|geheim)\w*+|"
    r"(?:(?<![A-Za-z])(?:pins?|pw|pwd|psk)|codes?|api_?key)(?![A-Za-z])\w*+))"
)
_LITERAL = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"|(?<![\w.])\d{3,}+(?![\w.])")
_BRACKET = re.compile(r"[\[({\])}]")
# Bezeichnung bis einschließlich Vergleich; was danach kommt, bestimmt _operand
_TPL_COMPARE = re.compile(
    rf"(?i)({_SENSITIVE_WORDS})['\"]?\s{{0,9}}\)?\]?"
    r"(?:\s{0,9}\|\s{0,9}\w{1,60}(?:\([^)]{0,200}\))?){0,8}\s{0,9}"
    r"(?:==|!=|>=|<=|<|>|\bnot\s{1,9}in\b|\bin\b)\s{0,9}"
)
_TPL_COMPARE_REVERSED = re.compile(
    rf"(?i)({_LITERAL.pattern})(\s{{0,9}}(?:==|!=|\bin\b)\s{{0,9}}[^=!{{}}|]{{0,80}}?{_SENSITIVE_WORDS}\b)"
)
_TPL_ASSIGN = re.compile(r"(?<!\w)(\w{1,300}+)['\"]?\s{0,9}[:=](?!=)\s{0,9}")
# is_state('input_text.pin', '4711'), x.get('pin', '4711'), pin | default('4711')
_TPL_ARGUMENT = re.compile(
    rf"(?i)({_SENSITIVE_WORDS}(?:['\"]\s{{0,9}},|\s{{0,9}}\|\s{{0,9}}(?:default|d)\()\s{{0,9}})"
    rf"({_LITERAL.pattern})"
)
# „code in gueltige“: Dann sind auch die Werte von „gueltige“ geheim.
_TPL_AGAINST = re.compile(_TPL_COMPARE.pattern + r"([A-Za-z_]\w{0,80})")
_TPL_WORD = re.compile(rf"(?i){_SENSITIVE_WORDS}")
_TPL_DIGITS = re.compile(r"(['\"])\d{3,}+\1")
_TPL_BLOCK = re.compile(r"^\{%-?\s*set\s+(\w+)\s*-?%\}$")

# ---- Überlanges -----------------------------------------------------------------------------

_MAX_TEXT = 50_000
_DATA_URL = re.compile(r"(?i)(\bdata:[\w.+/;=\-]{1,100}+,)([^\s\"')]{64,}+)")
_LONG_RUN = re.compile(r"(?<![\w+/=\-])[\w+/=\-]{257,}+")


def _left_out(count: int) -> str:
    return f"[… {count} …]"


def shorten(text: str) -> str:
    """Eingebettete Dateien und Überlanges durch einen Platzhalter mit der Länge ersetzen.

    Bilder als ``data:`` und lange Zeichenketten ohne Trennzeichen kann niemand lesen. Ungeprüft
    stehen bleiben dürfen sie nicht, denn es könnte ein Schlüssel sein.
    """
    if len(text) <= 256:
        return text
    if "data:" in text:
        text = _DATA_URL.sub(lambda m: m.group(1) + _left_out(len(m.group(2))), text)
    text = _LONG_RUN.sub(lambda m: _left_out(len(m.group(0))), text)
    if len(text) > _MAX_TEXT:
        end = max(text.rfind(" ", 0, _MAX_TEXT), text.rfind("\n", 0, _MAX_TEXT))
        end = end if end > _MAX_TEXT // 2 else _MAX_TEXT
        text = f"{text[:end]} {_left_out(len(text) - end)}"
    return text


class Secret(NamedTuple):
    """Ein Wert aus ``secrets.yaml`` oder der Umgebung mit seinem Namen."""

    name: str
    value: Any


class SecretMarker(str):
    """Platzhalter, den der eigene YAML-Lader statt eines Geheimnisses einsetzt."""

    __slots__ = ()

    def __new__(cls, value: str = REDACTED) -> SecretMarker:
        """Marker mit dem üblichen Platzhaltertext erzeugen."""
        return super().__new__(cls, value)


def _is_template(text: str) -> bool:
    return bool(_TEMPLATE.search(text))


def _is_helper(text: str) -> bool:
    """Kennung einer Entität, die ein Geheimnis nur enthält."""
    return bool(_ENTITY.match(text)) and text.split(".", 1)[0] in _ENTITY_DOMAINS


_EVERYDAY = frozenset(
    "automation climate cover device_tracker group hassio home homeassistant input_boolean "
    "input_number input_select input_text light media_player modbus mqtt notify person "
    "persistent_notification scene script select sensor switch timer turn_off turn_on update zone "
    "localhost".split()
)
_TIME_ZONE = re.compile(
    r"^(?:Africa|America|Antarctica|Asia|Atlantic|Australia|Europe|Indian|Pacific|Etc)/[\w/+\-]+$"
)


class SecretIndex:
    """Bekannte Geheimwerte und die Regel, wann der bloße Wert genügt (siehe Modultext)."""

    def __init__(
        self, values: Iterable[Any] = (), vocabulary: Iterable[str] = (), *, strict: bool = False
    ) -> None:
        """Werte aufnehmen, auch verschachtelte; mit :class:`Secret` samt Namen."""
        self.exact: set[str] = set()
        self.numbers: set[int | float] = set()
        self.pins: set[int | float] = set()
        self._everyday = _EVERYDAY | {w.strip().lower() for w in vocabulary}
        words: set[str] = set()
        for name, value in _named(values):
            if isinstance(value, bool) or value is None:
                continue
            sensitive = is_sensitive_field(name)
            text = str(value).strip()
            if isinstance(value, (int, float)) or text.isdigit():
                digits = len(re.sub(r"\D", "", text))
                unique = digits >= 6 and not text.endswith("000")
                if unique or (strict and digits >= 3):
                    self.numbers |= _as_numbers(text)
                    words.add(text)
                elif sensitive and digits >= 4:
                    self.pins |= _as_numbers(text)
                    words.add(text)
                continue
            if text.lower() in _HARMLESS_VALUES or text == REDACTED:
                continue
            if self._is_everyday(text, sensitive):
                continue
            has_digit = any(c.isdigit() for c in text)
            if len(text) >= 4:
                self.exact.add(text)
            if len(text) >= 8 or (len(text) >= 4 and has_digit) or (sensitive and len(text) >= 5):
                words.add(text)
        self._pattern = (
            re.compile(
                r"(?<![\w.])(?:"
                + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
                + r")(?!\w)"
            )
            if words
            else None
        )

    def _is_everyday(self, text: str, sensitive: bool) -> bool:
        lower = text.lower()
        if _ENTITY.match(text):
            return lower.split(".", 1)[0] in self._everyday
        if lower in self._everyday:
            # Ein Passwort mit Ziffern bleibt ein Passwort, auch wenn ein Gerät so heißt.
            return not (sensitive and any(c.isdigit() for c in text))
        return bool(_TIME_ZONE.match(text))

    def hides_number(self, value: float, key: str) -> bool:
        """Ob eine Zahl unter diesem Feldnamen als Geheimnis gilt."""
        return value in self.numbers or (value in self.pins and key not in _NUMBER_FIELDS)

    def scrub(self, text: str) -> str:
        """Bekannte Geheimwerte in einem Text ersetzen."""
        if text in self.exact:
            return REDACTED
        return self._pattern.sub(REDACTED, text) if self._pattern else text


def _as_numbers(text: str) -> set[int | float]:
    try:
        return {int(text)}
    except ValueError:
        try:
            return {float(text)}
        except ValueError:
            return set()


def _named(values: Any, name: str = "") -> Iterable[tuple[str, Any]]:
    """Einzelwerte mit dem Namen, unter dem sie stehen."""
    if isinstance(values, Secret):
        yield from _named(values.value, values.name)
    elif isinstance(values, Mapping):
        for key, value in values.items():
            # Der heikelste Name auf dem Weg zählt: „mqtt_password: {wert: …}“
            yield from _named(value, name if is_sensitive_field(name) else str(key))
    elif isinstance(values, (list, tuple, set, frozenset)):
        for value in values:
            yield from _named(value, name)
    else:
        yield name, values


@dataclass
class RedactionContext:
    """Was die Schwärzung über die Anlage wissen muss."""

    secrets: SecretIndex = field(default_factory=SecretIndex)
    pseudonymizer: Pseudonymizer | None = None
    # Werte, die nur innerhalb eines einzelnen Objekts geheim sind (Blueprint-Eingaben).
    local_values: frozenset[Any] = frozenset()

    def with_local(self, values: Iterable[Any]) -> RedactionContext:
        """Kopie mit zusätzlichen Geheimwerten für ein einzelnes Objekt."""
        local = frozenset((_plain_type(v), v) for _n, v in _named(list(values)) if v is not None)
        return replace(self, local_values=local)


def _plain_type(value: Any) -> str:
    # Texte aus YAML haben eine eigene Klasse, gemeint ist derselbe Wert.
    return "str" if isinstance(value, str) else type(value).__name__


# ---- Freier Text ----------------------------------------------------------------------------


def _keeps(name: str, value: str) -> bool:
    """Ob ein Wert hinter einem heiklen Namen erkennbar kein Geheimnis ist."""
    inner = value.strip("\\'\"")
    if inner.lower() in _HARMLESS_VALUES or inner.startswith(("{", "[", REDACTED)):
        return True
    if _is_helper(inner):
        return True
    return _name_kind(name) == "code" and (len(inner) < 3 or bool(_COMMAND_CODE.match(inner)))


def _hide(value: str) -> str:
    """Wert ersetzen, Anführungszeichen lassen."""
    match = re.match(r"^(\\*['\"]).*?(\\*['\"])$", value, re.DOTALL)
    return f"{match.group(1)}{REDACTED}{match.group(2)}" if match else REDACTED


def _hide_marked(glue: str, value: str) -> str:
    """Wert ersetzen, aber eine Auszeichnung wie in „`geheim`“ schließen lassen."""
    for mark in ("**", "__", "~~", "`", "*", "_"):
        if glue.endswith(mark) and value.endswith(mark) and len(value) > len(mark):
            return REDACTED + mark
    return _hide(value)


def _hide_assigned(text: str) -> str:
    """„password: abc“, auch mit Auszeichnung oder Zeilenumbruch dazwischen."""
    out: list[str] = []
    position = 0
    for label in _LABEL.finditer(text):
        if label.start() < position:
            continue
        name, glue = label.groups()
        network = name.lower().endswith(("wlan", "wifi", "wi-fi"))
        if (_name_kind(name) is None and not network) or not (
            value := _VALUE.match(text, label.end())
        ):
            continue
        found = value.group(0)
        if _name_kind(name) is None:
            # „Gäste-WLAN: abc123xyz“
            inner = found.strip("'\"")
            if len(inner) < 8 or not re.search(r"\d", inner):
                continue
        elif _keeps(name, found) or ("\n" in glue and found.lower() in _NOT_A_SECRET):
            continue
        out += [text[position : value.start()], _hide_marked(glue, found)]
        position = value.end()
    return "".join([*out, text[position:]])


def _is_secret_cell(cell: str) -> bool:
    return any(_name_kind(word) for word in re.findall(r"[\w\-]{1,300}", cell))


def _hide_cell(match: re.Match[str]) -> str:
    name, glue, value = match.groups()
    inner = value.strip().strip("*_`~ ")
    if _name_kind(name) is None or not inner or _TABLE_RULE.match(value) or _keeps(name, inner):
        return match.group(0)
    return f"{name}{glue}{REDACTED} "


def _scrub_tables(text: str) -> str:
    """Markdown-Tabellen: Wert neben der Bezeichnung oder in der Spalte darunter."""
    lines = text.split("\n")
    columns: list[int] = []
    for number, line in enumerate(lines):
        if "|" not in line:
            columns = []
            continue
        following = lines[number + 1] if number + 1 < len(lines) else ""
        if "|" in following and "-" in following and _TABLE_RULE.match(following):
            columns = [i for i, cell in enumerate(line.split("|")) if _is_secret_cell(cell)]
            continue
        if columns and not _TABLE_RULE.match(line):
            cells = line.split("|")
            for index in columns:
                if index < len(cells) and cells[index].strip():
                    cells[index] = f" {REDACTED} "
            line = "|".join(cells)
        lines[number] = _CELL.sub(_hide_cell, line)
    return "\n".join(lines)


def _hide_said(match: re.Match[str]) -> str:
    lead, value = match.groups()
    word = value.strip(".,;:!?*_`~")
    if word.lower() in _NOT_A_SECRET or word.lower() in _HARMLESS_VALUES or _is_helper(word):
        return match.group(0)
    return lead + REDACTED


def _hide_plain(match: re.Match[str]) -> str:
    lead, value = match.groups()
    if not _LOOKS_SECRET.search(value.strip(".,;:!?")) or _is_helper(value):
        return match.group(0)
    return lead + REDACTED


def _hide_numbers(match: re.Match[str]) -> str:
    word, rest = match.groups()
    if _name_kind(word) is None:
        return match.group(0)

    def number(found: re.Match[str]) -> str:
        return found.group(0) if _NOT_A_CODE.search(rest[: found.start()]) else REDACTED

    return word + _SPOKEN_NUMBER.sub(number, rest)


def _scrub_plain(text: str) -> str:
    """Textteil ohne Template: „password: abc“, „Der Türcode ist 4711“."""
    if "|" in text:
        text = _scrub_tables(text)
    if "</t" in text:
        text = _TABLE_CELL.sub(_hide_cell, text)
    text = _hide_assigned(text)
    text = _LOGIN.sub(rf"\1{REDACTED}", text)
    text = _SAYS.sub(_hide_said, text)
    text = _PLAIN.sub(_hide_plain, text)
    text = _NUMBER_BEFORE.sub(REDACTED, text)
    return _NUMBER_AFTER.sub(_hide_numbers, text)


def _hide_literals(text: str) -> str:
    """Feste Werte in einem Stück Template ersetzen, Entitäten und Ein/Aus bleiben."""

    def literal(match: re.Match[str]) -> str:
        value = match.group(0)
        inner = value.strip("'\"")
        if _ENTITY.match(inner) or inner.lower() in _HARMLESS_VALUES or inner == REDACTED:
            return value
        return f"'{REDACTED}'" if value[0].isdigit() else _hide(value)

    return _LITERAL.sub(literal, text)


def _operand(text: str, start: int) -> int | None:
    """Ende des Werts ab ``start``: ein fester Wert oder eine Klammer samt Inhalt."""
    if text[start : start + 1] not in ("[", "(", "{"):
        literal = _LITERAL.match(text, start)
        return literal.end() if literal else None
    depth = 0
    for bracket in _BRACKET.finditer(text, start):
        depth += 1 if bracket.group(0) in "[({" else -1
        if depth == 0:
            return bracket.end()
    return len(text)


def _hide_operands(
    pattern: re.Pattern[str], text: str, wanted: Callable[[re.Match[str]], bool]
) -> str:
    """Feste Werte hinter jedem Treffer ersetzen, ohne eine Stelle zweimal zu lesen."""
    out: list[str] = []
    position = 0
    while match := pattern.search(text, position):
        end = _operand(text, match.end()) if wanted(match) else None
        out.append(text[position : match.end()])
        position = match.end()
        if end is not None:
            out.append(_hide_literals(text[position:end]))
            position = end
    return "".join([*out, text[position:]])


def _scrub_region(region: str, armed: bool, secret_names: frozenset[str] = frozenset()) -> str:
    """Ein ``{{ … }}`` oder ``{% … %}``: Der Aufbau bleibt lesbar, feste Werte nicht."""
    if armed:
        return _hide_literals(region)
    if secret_names:
        region = _hide_operands(_TPL_ASSIGN, region, lambda m: m.group(1) in secret_names)
    if not _TPL_WORD.search(region):
        return region
    region = _TPL_ARGUMENT.sub(lambda m: m.group(1) + _hide_literals(m.group(2)), region)
    region = _hide_operands(_TPL_COMPARE, region, lambda _m: True)
    region = _TPL_COMPARE_REVERSED.sub(lambda m: _hide_literals(m.group(1)) + m.group(2), region)
    region = _hide_operands(_TPL_ASSIGN, region, lambda m: is_sensitive_field(m.group(1)))
    # Codes stehen auch in Tabellen: {'4711': 'Papa'}[code]
    return _TPL_DIGITS.sub(rf"\1{REDACTED}\1", region)


def _expects_value(text: str) -> bool:
    """Ob ein Textstück mit „password:“ endet, der Wert also im Template danach steht."""
    tail = re.sub(r"<[^<>]{1,100}>", "", text[-200:]).rstrip("\\'\" \t\r\n*_`~>")
    if not tail.endswith((":", "=")):
        return False
    name = re.search(r"[\w\-]{1,80}$", tail[:-1].rstrip("\\'\" \t*_`~"))
    return bool(name and is_sensitive_field(name.group(0)))


def _scrub_template(text: str) -> str:
    """Text außerhalb und Ausdrücke innerhalb der Klammern getrennt behandeln."""
    out: list[str] = []
    armed = False
    in_block = False
    secret_names = frozenset(m.group(2) for m in _TPL_AGAINST.finditer(text))
    for index, part in enumerate(regions(text)):
        if index % 2:
            if match := _TPL_BLOCK.match(part):
                in_block = is_sensitive_field(match.group(1))
            elif "endset" in part:
                in_block = False
            out.append(_scrub_region(part, armed, secret_names))
            continue
        if in_block and part.strip():
            part = REDACTED
        elif armed and part and not part[0].isspace() and part[0] not in "'\"\\,;}&":
            # „password: {{ a }}rest“: Der Rest gehört noch zum Wert.
            part = re.sub(r"^[^\s'\",;}&]+", REDACTED, part)
        part = _scrub_plain(part)
        armed = _expects_value(part)
        out.append(part)
    return "".join(out)


def scrub_text(text: str, context: RedactionContext | None = None) -> str:
    """Geheimnisse aus freiem Text oder einem Template entfernen."""
    if not text or text == REDACTED:
        return text
    if context is not None:
        if text in context.secrets.exact:
            return REDACTED
        text = context.secrets.scrub(shorten(text))
    else:
        text = shorten(text)
    if len(text) > 12:
        if "-----BEGIN" in text:
            text = _PEM.sub(rf"\1{REDACTED}", text)
        text = _JWT.sub(REDACTED, text)
        text = _TELEGRAM.sub(REDACTED, text)
        text = _KNOWN_KEYS.sub(REDACTED, text)
        text = _COORDINATES.sub(REDACTED, text)
    if not _HINT.search(text) or _ENTITY.match(text):
        return text
    if "://" in text:
        text = _URL_LOGIN.sub(rf"\1{REDACTED}@", text)
        text = _URL_USERINFO.sub(rf"\1{REDACTED}@", text)
    if "=" in text:
        text = _URL_QUERY.sub(rf"\1{REDACTED}", text)
        text = _URL_PATH_KEY.sub(rf"\1{REDACTED}", text)
    if "/" in text:
        text = _WEBHOOKS.sub(rf"\1{REDACTED}", text)
    if len(text) > 12:
        text = _HEADER.sub(rf"\1{REDACTED}", text)
        text = _BEARER.sub(rf"\1 {REDACTED}", text)
        for command in _COMMANDS:
            text = command.sub(rf"\1{REDACTED}", text)
    return _scrub_template(text) if _is_template(text) else _scrub_plain(text)


# ---- Konfigurationen ------------------------------------------------------------------------


def _from_secrets(value: Any) -> bool:
    if isinstance(value, SecretMarker):
        return True
    source = getattr(value, "__config_file__", None)
    return isinstance(source, str) and os.path.basename(source) == SECRETS_FILE


def _sensitive_value(key: str, value: Any) -> Any:
    """Wert unter einem heiklen Feldnamen."""
    if value is None or isinstance(value, bool):
        return value
    is_code = _name_kind(key) == "code"
    if isinstance(value, (int, float)):
        return value if is_code and abs(value) < 100 else REDACTED
    if type(value).__name__ == "Input":
        return f"!input {getattr(value, 'name', '')}"
    text = str(value)
    if text.lower() in _HARMLESS_VALUES or _is_helper(text):
        return value
    if _is_template(text):
        # Der Aufbau bleibt lesbar, feste Werte darin nicht.
        return "".join(
            _hide_literals(part) if index % 2 else re.sub(r"[^\s'\"(),]+", REDACTED, part)
            for index, part in enumerate(regions(text))
        )
    if is_code and (len(text) < 3 or _COMMAND_CODE.match(text)):
        return value
    return REDACTED


def _names_secret_entity(node: Mapping[Any, Any]) -> bool:
    """Ob das Wörterbuch eine Entität nennt, die offenbar ein Geheimnis enthält."""
    candidates: list[Any] = [node.get("entity_id"), node.get("entity"), node.get("id")]
    target = node.get("target")
    if isinstance(target, Mapping):
        candidates.append(target.get("entity_id"))
    for data_key in ("data", "service_data"):
        data = node.get(data_key)
        if isinstance(data, Mapping):
            candidates.append(data.get("entity_id"))
    for candidate in candidates:
        for item in candidate if isinstance(candidate, list) else (candidate,):
            if isinstance(item, str) and "." in item:
                domain, name = item.split(".", 1)
                if domain in ("input_text", "input_number", "text", "sensor", "number") and (
                    is_sensitive_field(name)
                    or any(is_sensitive_field(part) for part in name.split("_"))
                ):
                    return True
    return False


_STATE_FIELDS = frozenset({"to", "from", "state", "value", "initial", "above", "below", "not_to"})
# In einem Wörterbuch unter einem heiklen Namen beschreiben diese Felder nur.
_DESCRIBING = frozenset(
    "action alias description enabled entity_id example_text icon name selector service "
    "translation_key type".split()
)
_TAG_EVENT = re.compile(r"(?i)(?:^|_)(?:tag|nfc|rfid)")
_TAG_FIELDS = frozenset({"card", "card_id", "id", "tag", "uid"})


@dataclass(frozen=True, slots=True)
class _Place:
    """Wo in der Konfiguration sich die Schwärzung gerade befindet."""

    secret_entity: bool = False  # Zustände in der Nähe sind geheim
    under: str = ""  # heikler Feldname weiter oben
    tag: bool = False  # Daten eines NFC-Ereignisses
    key: str = ""


def _redact(value: Any, context: RedactionContext, public: bool, place: _Place) -> Any:
    if _from_secrets(value):
        return REDACTED
    if isinstance(value, Mapping):
        return _redact_mapping(value, context, public, place)
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_redact(item, context, public, place) for item in value]
    if value is None or isinstance(value, bool):
        return value
    if place.under:
        value = _sensitive_value(place.under, value)
        if value == REDACTED:
            return value
    if context.local_values and (_plain_type(value), value) in context.local_values:
        return REDACTED
    if isinstance(value, (int, float)):
        return REDACTED if context.secrets.hides_number(value, place.key) else value
    if type(value).__name__ == "Input":
        return f"!input {getattr(value, 'name', '')}"
    text = scrub_text(str(value), context)
    if public:
        text = context.pseudonymizer.to_public(text)
    return text


def _redact_mapping(
    value: Mapping[Any, Any], context: RedactionContext, public: bool, place: _Place
) -> dict[str, Any]:
    secret_entity = place.secret_entity or _names_secret_entity(value)
    tag = place.tag or bool(_TAG_EVENT.search(str(value.get("event_type") or "")))
    # „{name: password, value: abc}“
    called = next((value[k] for k in ("name", "key", "field", "header") if k in value), None)
    named = str(called) if "value" in value and is_sensitive_field(called) else ""
    # Beschreibung eines Eingabefelds (Skript, Blueprint), nicht sein Wert.
    defines = "selector" in value
    result: dict[str, Any] = {}
    for raw_key, item in value.items():
        name = str(raw_key)
        key = REDACTED if _from_secrets(raw_key) else scrub_text(name, context)
        if place.under and re.fullmatch(r"\d{3,}", name):
            key = REDACTED
        if public:
            key = context.pseudonymizer.to_public(key)
        base, number = key, 2
        while key in result:
            key, number = f"{base} ({number})", number + 1
        if is_sensitive_field(name) or (tag and name in _TAG_FIELDS):
            under = name
        elif named and name == "value":
            under = named
        elif place.under and name not in _DESCRIBING and (not defines or name == "default"):
            under = place.under
        else:
            under = ""
        if (
            secret_entity
            and name in _STATE_FIELDS
            and not isinstance(item, (Mapping, list))
            and str(item).lower() not in _HARMLESS_VALUES
            and not (isinstance(item, str) and _is_template(item))
        ):
            result[key] = REDACTED
        else:
            result[key] = _redact(item, context, public, _Place(secret_entity, under, tag, name))
    return result


def redact(value: Any, *, level: str = "owner", context: RedactionContext | None = None) -> Any:
    """Geschwärzte Kopie aus einfachen JSON-Typen.

    ``owner`` entfernt Geheimnisse. ``public`` ersetzt zusätzlich bekannte Personen und Orte,
    IP- und MAC-Adressen, E-Mail-Adressen und Telefonnummern durch gleichbleibende Decknamen.
    """
    context = context or RedactionContext()
    public = level == LEVEL_PUBLIC
    if public and context.pseudonymizer is None:
        # Ohne Kontext: nur Muster (IP, MAC, E-Mail, Telefon), keine Namen.
        context = replace(context, pseudonymizer=Pseudonymizer())
    return _redact(value, context, public, _Place())


def sensitive_inputs(value: Any, key: str = "") -> list[Any]:
    """Werte unter heiklen Namen. Bei Blueprints stehen sie danach irgendwo im Ablauf."""
    if isinstance(value, Mapping):
        return [
            found
            for name, item in value.items()
            for found in sensitive_inputs(item, str(name) if is_sensitive_field(name) else key)
        ]
    if isinstance(value, (list, tuple)):
        return [found for item in value for found in sensitive_inputs(item, key)]
    if not key or _from_secrets(value):
        return []
    return [value] if _sensitive_value(key, value) == REDACTED else []


# HA benennt alte Schreibweisen beim Laden um; die zweite Ladung kennt nur die geschriebene.
_ALIASES = {
    "triggers": "trigger",
    "conditions": "condition",
    "actions": "action",
    "action": "service",
    "trigger": "platform",
}


def _pairs(value: Any, marked: Any) -> list[tuple[Any, Any, Any]]:
    """Zusammengehörige Teile aus Original und zweiter Ladung."""
    if isinstance(value, Mapping) and isinstance(marked, Mapping):
        result = []
        for key, item in value.items():
            other = key if key in marked else _ALIASES.get(key)
            if other in marked:
                result.append((key, item, marked[other]))
        return result
    if isinstance(value, (list, tuple)):
        others = marked if isinstance(marked, (list, tuple)) else [marked]
        if len(value) == len(others):
            return [(i, v, m) for i, (v, m) in enumerate(zip(value, others, strict=True))]
    return []


def apply_markers(value: Any, marked: Any) -> Any:
    """Platzhalter aus der zweiten Ladung an dieselbe Stelle der Originaldaten übertragen."""
    if isinstance(marked, SecretMarker):
        return SecretMarker()
    pairs = _pairs(value, marked)
    if not pairs:
        return value
    if isinstance(value, Mapping):
        result = dict(value)
    else:
        result = list(value)
    for key, item, other in pairs:
        result[key] = apply_markers(item, other)
    return result


def marked_values(value: Any, marked: Any) -> list[Any]:
    """Die echten Werte, die in ``marked`` durch Platzhalter ersetzt sind."""
    if isinstance(marked, SecretMarker):
        return [] if value is None or isinstance(value, SecretMarker) else [value]
    return [x for _k, v, m in _pairs(value, marked) for x in marked_values(v, m)]


_IP = re.compile(
    r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w.]*\d)"
)
_MAC = re.compile(r"(?i)(?<![0-9a-f:-])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f:-])")
_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
_PHONE = re.compile(r"(?<![\w.])(?:\+\d{1,3}|00\d{2})(?:[\s/().-]{0,2}\d){6,14}(?!\w)")
# Nationale Schreibweise: 0171 1234567, (0931) 12 34 56, 0931/123456
_PHONE_NATIONAL = re.compile(
    r"(?<![\w.,:/+•-])(?:\(0[1-9]\d{1,4}\)|0[1-9]\d{1,4})(?:[\s/.-]{0,3}\d){5,9}(?![\w:]|[.,]\d)"
)
_HOST = re.compile(r"(?i)(?<=://)(?!person|ort|ip)[a-z0-9-]+(?:\.[a-z0-9-]+)+")
_GENERIC_NAMES = frozenset({"home", "zuhause", "haus", "zone", "gast", "guest", "admin", "user"})
# Vornamen, die kleingeschrieben auch gewöhnliche Wörter oder Fachbegriffe sind.
_ALSO_WORDS = frozenset(
    "alba alma art april august bill christian dawn ernst faith falk flora frank gold grace grant "
    "hope iris jasmin joy june klein lang mai mark may max mercy min page rich rob rose roman sky "
    "stern summer viola wolf will".split()
)
_UMLAUTS = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"})


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower().translate(_UMLAUTS)).strip("_")


def _any_of(words: Iterable[str]) -> str:
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


class Pseudonymizer:
    """Ersetzt persönliche Angaben durch gleichbleibende Decknamen und macht das rückgängig.

    Namen kennt sie nur, wenn man sie ihr nennt: Personen und Zonen aus Home Assistant. Wer
    dort nicht angelegt ist, wird nicht erkannt.
    """

    def __init__(
        self,
        people: Iterable[str] = (),
        places: Iterable[str] = (),
        extra: Mapping[str, Iterable[str]] | None = None,
    ) -> None:
        """Personen- und Ortsnamen, die in Texten und Entitäts-IDs vorkommen können.

        ``extra``: weitere Arten, etwa ``{"Raum": ["Küche"], "Etage": ["Erdgeschoss"]}``.
        """
        self._forward: dict[tuple[str, str], str] = {}
        self._backward: dict[str, str] = {}
        self._counts: dict[str, int] = {}
        self._exact: dict[str, str] = {}
        self._loose: dict[str, str] = {}
        self._slugs: dict[str, str] = {}
        groups = {"Person": people, "Ort": places, **(extra or {})}
        self._kinds = tuple(groups)
        seen: set[str] = set()
        for kind, names in groups.items():
            own = kind in ("Person", "Ort")
            for name in names:
                parts = [name.strip()]
                if kind == "Person":
                    parts += name.split()
                for part in parts:
                    slug = _slug(part)
                    if len(slug) < (3 if own else 2) or slug in seen:
                        continue
                    if slug in _GENERIC_NAMES:
                        continue
                    seen.add(slug)
                    self._add_name(part, slug, self._alias(kind, part))
        self._patterns = [
            (re.compile(pattern, flags), table)
            for pattern, flags, table in (
                # „Leonie“, „Leonies“
                (rf"(?<!\w)(?:{_any_of(self._exact)})(?=s?(?!\w))", 0, self._exact),
                # „leonies handy“. Punkte davor und danach gehören zu Kennungen.
                (
                    rf"(?<![\w.])(?:{_any_of(self._loose)})(?=s?(?!\w|\.\w))",
                    re.IGNORECASE,
                    self._loose,
                ),
                # In Kennungen und Pfaden nur mit Trenner, damit etwa „max: 10“ stehen bleibt.
                (
                    (
                        rf"(?<=[._/])(?:{_any_of(self._slugs)})(?=[._/\-]|\b)|"
                        rf"(?<![a-z0-9])(?:{_any_of(self._slugs)})(?=_)"
                    ),
                    0,
                    self._slugs,
                ),
            )
            if table
        ]

    def _alias(self, kind: str, original: str) -> str:
        key = (kind, original)
        if key not in self._forward:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            alias = f"{kind}-{self._counts[kind]}"
            self._forward[key] = alias
            self._backward[alias] = original
        return self._forward[key]

    def _add_name(self, name: str, slug: str, alias: str) -> None:
        for spelling in (name, name[:1].upper() + name[1:], name.upper()):
            self._exact.setdefault(spelling, alias)
        if slug not in _ALSO_WORDS and len(slug) >= 3:
            self._loose.setdefault(name.lower(), alias)
        alias_slug = alias.lower().replace("-", "_")
        self._slugs[slug] = alias_slug
        # Dateinamen schreiben Menschen selbst, dort steht eher „kueche“ als „kuche“.
        self._slugs.setdefault(
            re.sub(r"[^a-z0-9]+", "_", name.lower().translate(_UMLAUT_NAMES)).strip("_"), alias_slug
        )
        self._backward[alias_slug] = slug

    def to_public(self, text: str) -> str:
        """Persönliche Angaben durch Decknamen ersetzen."""
        if not isinstance(text, str) or not text:
            return text
        if ":" in text or "-" in text:
            text = _MAC.sub(lambda m: self._alias("MAC", m.group(0)), text)
        if "@" in text:
            text = _EMAIL.sub(lambda m: self._alias("Mail", m.group(0)), text)
        if "." in text:
            text = _IP.sub(lambda m: self._alias("IP", m.group(0)), text)
        if "://" in text:
            text = _HOST.sub(lambda m: self._alias("Host", m.group(0)), text)
        if "+" in text or "0" in text:
            text = _PHONE.sub(lambda m: self._alias("Telefon", m.group(0)), text)
            text = _PHONE_NATIONAL.sub(lambda m: self._alias("Telefon", m.group(0)), text)
        for pattern, table in self._patterns:
            text = pattern.sub(
                lambda m, table=table: table.get(m.group(0)) or table[m.group(0).lower()], text
            )
        return text

    def from_public(self, text: str) -> str:
        """Decknamen wieder durch die echten Angaben ersetzen."""
        if not isinstance(text, str) or not self._backward:
            return text
        kinds = "|".join(self._kinds)
        return re.sub(
            rf"(?:{kinds}|MAC|Mail|IP|Host|Telefon)-\d+|"
            rf"(?<![a-z0-9])(?:{kinds.lower()})_\d+(?!\d)",
            lambda m: self._backward.get(m.group(0), m.group(0)),
            text,
        )
