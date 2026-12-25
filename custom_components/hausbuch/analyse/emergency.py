"""Notfallseite: Was zu tun ist, wenn Home Assistant nicht läuft oder der Besitzer ausfällt."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

# Schlüssel: (Frage, Hilfe) je Sprache. Die Reihenfolge ist die der Seite.
_QUESTIONS: dict[str, tuple[tuple[str, str], tuple[str, str]]] = {
    "first": (
        (
            "Worauf kommt es zuerst an?",
            "Zum Beispiel: Heizung im Winter prüfen, Alarmanlage ausschalten, Pumpe abstellen.",
        ),
        (
            "What matters first?",
            "For example: check the heating in winter, switch off the alarm, stop the pump.",
        ),
    ),
    "device": (
        (
            "Auf welchem Gerät läuft Home Assistant, und wo steht es?",
            "Raum, Aussehen, Beschriftung und wie man es aus- und wieder einschaltet.",
        ),
        (
            "Which device runs Home Assistant, and where is it?",
            "Room, what it looks like, its label and how to switch it off and on again.",
        ),
    ),
    "manual": (
        (
            "Was lässt sich ohne Home Assistant bedienen und was nicht?",
            "Zum Beispiel: Licht und Rollläden über die Wandtaster, Garagentor mit dem Notschlüssel.",
        ),
        (
            "What still works without Home Assistant, and what does not?",
            "For example: lights and blinds with the wall switches, garage door with the emergency key.",
        ),
    ),
    "help": (
        ("Wer kann helfen?", "Name, Telefonnummer und wofür: Elektriker, Heizungsbauer, Freunde."),
        (
            "Who can help?",
            "Name, phone number and what for: electrician, heating engineer, friends.",
        ),
    ),
    "backup": (
        (
            "Wo liegen Sicherung und Notfallschlüssel?",
            (
                "Ohne den Schlüssel lässt sich eine verschlüsselte Sicherung nicht öffnen. "
                "Schreib auf, wo er liegt, nicht den Schlüssel selbst."
            ),
        ),
        (
            "Where are the backup and the emergency kit?",
            (
                "An encrypted backup cannot be opened without the key. "
                "Write down where it is kept, not the key itself."
            ),
        ),
    ),
    "network": (
        (
            "Wo stehen Router und Netzwerktechnik?",
            "Auch: Welches Kästchen muss laufen, damit das Haus funktioniert?",
        ),
        (
            "Where are the router and the network equipment?",
            "Also: which boxes must be running for the house to work?",
        ),
    ),
    "contracts": (
        (
            "Welche Verträge und Kosten hängen daran?",
            "Zum Beispiel: Internetanschluss, eigene Internetadresse, Cloud-Dienste.",
        ),
        (
            "Which contracts and costs are involved?",
            "For example: internet access, your own domain, cloud services.",
        ),
    ),
    "leave": (
        (
            "Was tun, wenn niemand das System weiterführen möchte?",
            "Was muss bleiben, was kann abgeschaltet werden, und wer baut es zurück?",
        ),
        (
            "What if nobody wants to keep the system running?",
            "What has to stay, what can be switched off, and who can remove it?",
        ),
    ),
}
KEYS = tuple(_QUESTIONS)

_TEXTS = {
    "open": (
        "Prüfen, ob nur die App oder das Handy streikt: an einem Computer im selben Netz {url} öffnen.",
        "Check whether only the app or the phone is failing: open {url} on a computer in the same network.",
    ),
    "open_any": (
        "Prüfen, ob nur die App oder das Handy streikt: Home Assistant an einem Computer im selben Netz öffnen.",
        "Check whether only the app or the phone is failing: open Home Assistant on a computer in the same network.",
    ),
    "power": (
        "Strom, Netzwerkkabel und Router prüfen. Ohne Heimnetz erreicht Home Assistant viele Geräte nicht.",
        "Check power, network cables and the router. Without the home network, Home Assistant cannot reach many devices.",
    ),
    "observer": (
        "Antwortet die Adresse nicht, {url} öffnen. Diese einfache Seite zeigt, ob das Grundsystem noch läuft.",
        "If there is no answer, open {url}. This plain page shows whether the base system is still running.",
    ),
    "restart": (
        "Das Gerät neu starten: einmal kurz auf den Einschaltknopf drücken, warten, bis es aus ist, und wieder einschalten. Hat es keinen Knopf oder reagiert es nicht, den Stecker ziehen, zehn Sekunden warten und wieder einstecken. Danach zehn Minuten Zeit geben.",
        "Restart the device: press the power button once, wait until it is off, then switch it on again. If it has no button or does not react, pull the plug, wait ten seconds and plug it in again. Then allow ten minutes.",
    ),
    "restart_part": (
        "Laufen auf dem Gerät noch andere Dinge, etwa auf einem NAS oder Server, zuerst nur den Container oder die virtuelle Maschine von Home Assistant neu starten.",
        "If the device also runs other things, such as a NAS or server, first restart only the container or virtual machine of Home Assistant.",
    ),
    "restore": (
        "Hilft auch das nicht, Home Assistant neu installieren und beim ersten Start die Wiederherstellung aus einer Sicherung wählen.",
        "If that does not help either, install Home Assistant again and choose to restore a backup at the first start.",
    ),
    "restore_key": (
        "Dafür braucht man den Notfallschlüssel der Sicherung.",
        "This needs the emergency key of the backup.",
    ),
    "f.system": ("Art der Installation", "Type of installation"),
    "f.version": ("Version", "Version"),
    "f.inside": ("Adresse im Heimnetz", "Address in the home network"),
    "f.outside": ("Adresse von unterwegs", "Address from outside"),
    "f.owner": ("Konto des Besitzers", "Owner account"),
    "f.last": ("Letzte automatische Sicherung", "Last automatic backup"),
    "f.places": ("Sicherungen liegen bei", "Backups are stored at"),
    "f.key": ("Notfallschlüssel nötig", "Emergency key needed"),
    "none": (
        "Keine. Sicherungen von Hand, über eine App oder ein eigenes Skript sieht das Hausbuch nicht. Gibt es auch dort keine, lässt sich die Anlage nicht wiederherstellen.",
        "None. Backups made by hand, by an app or by your own script are not visible here. If there are none there either, the system cannot be restored.",
    ),
    "old": ("{date}, also vor {days} Tagen", "{date}, {days} days ago"),
    "yes": ("ja, die Sicherungen sind verschlüsselt", "yes, the backups are encrypted"),
    "no": ("nein, die Sicherungen sind nicht verschlüsselt", "no, the backups are not encrypted"),
    "share": ("Netzwerkspeicher „{x}“", "network storage “{x}”"),
    "only_local": (
        "{x}. Geht das Gerät kaputt, sind sie mit verloren",
        "{x}. If the device breaks, they are lost too",
    ),
    "local": ("auf dem Gerät selbst", "on the device itself"),
}
# Ab so vielen Tagen fällt eine alte Sicherung auf.
_OLD_BACKUP = 14


def _address(url: Any) -> str:
    """Adresse ohne Zugangsdaten und Anhängsel."""
    try:
        parts = urlsplit(str(url or ""))
        host, port = parts.hostname, parts.port
    except ValueError:
        return ""
    if not host or parts.scheme not in ("http", "https"):
        return ""
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


def own(user: Mapping[str, Any], language: str) -> list[dict[str, Any]]:
    """Fragen an den Besitzer mit seinen Antworten."""
    column = 0 if language == "de" else 1
    answers = user.get("emergency") or {}
    result = []
    for key, texts in _QUESTIONS.items():
        question, hint = texts[column]
        answer = answers.get(key) or {}
        text, date = answer.get("text") or "", answer.get("date") or ""
        result.append({"key": key, "question": question, "hint": hint, "text": text, "date": date})
    return result


def page(
    system: Mapping[str, Any],
    user: Mapping[str, Any],
    *,
    names: Mapping[str, str],
    owners: list[str],
    now: datetime,
    language: str,
) -> dict[str, Any]:
    """Alles für die Notfallseite. Unbekanntes fehlt, geraten wird nichts."""
    column = 0 if language == "de" else 1

    def t(key: str, **values: Any) -> str:
        return _TEXTS[key][column].format(**values)

    inside, outside = _address(system.get("inside")), _address(system.get("outside"))
    kind = str(system.get("type") or "")
    supervised = kind in ("Home Assistant OS", "Home Assistant Supervised")
    backup = system.get("backup")
    steps = [t("open", url=inside) if inside else t("open_any"), t("power")]
    if supervised and (ip := system.get("ip")):
        steps.append(t("observer", url=f"http://{ip}:4357"))
    if kind and not supervised:
        steps.append(t("restart_part"))
    steps.append(t("restart"))
    encrypted = backup.get("encrypted") if isinstance(backup, Mapping) else None
    steps.append(t("restore") + (f" {t('restore_key')}" if encrypted else ""))

    facts: list[dict[str, Any]] = []

    def fact(key: str, text: str, warn: bool = False) -> None:
        if text:
            facts.append({"label": t(f"f.{key}"), "text": text, "warn": warn})

    fact("system", "" if kind == "Unknown" else kind)
    fact("version", str(system.get("version") or ""))
    fact("inside", inside)
    fact("outside", outside)
    fact("owner", ", ".join(owners))
    if isinstance(backup, Mapping):
        last = backup.get("last")
        if isinstance(last, datetime):
            last = last.astimezone(now.tzinfo)
            days = (now - last).days
            date = last.strftime("%d.%m.%Y" if column == 0 else "%Y-%m-%d")
            fact("last", t("old", date=date, days=days) if days > 1 else date, days > _OLD_BACKUP)
        else:
            fact("last", t("none"), True)
        places = []
        for agent in backup.get("agents") or ():
            domain, _, title = str(agent).partition(".")
            here = domain in ("hassio", "backup") and title == "local"
            if here:
                places.append(t("local"))
            elif domain == "hassio":
                places.append(t("share", x=title))
            else:
                places.append(names.get(domain, domain))
        alone = set(places) == {t("local")}
        shown = ", ".join(dict.fromkeys(places))
        fact("places", t("only_local", x=shown) if alone else shown, alone)
        if encrypted is not None and last:
            fact("key", t("yes" if encrypted else "no"))
    return {"steps": steps, "facts": facts, "own": own(user, language)}
