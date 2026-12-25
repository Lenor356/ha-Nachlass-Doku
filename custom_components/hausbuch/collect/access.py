"""Findet, wo Zugangsdaten stehen: Datei, Zeile und Name, niemals den Wert.

Wer eine Anlage übernimmt, muss wissen, wo Zugänge liegen. Der Wert selbst bleibt, wo er ist. Er
wird hier nur im Speicher angesehen und nicht zurückgegeben, auch nicht gekürzt.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote, urlsplit

from .redact import REDACTED, RedactionContext, is_sensitive_field, redact, scrub_text

SECRETS = "secrets.yaml"
# Hier legt Home Assistant ab, was in den Einrichtungsdialogen eingegeben wurde.
ENTRY_FILE = ".storage/core.config_entries"
_MAX_FILES = 2000
_MAX_BYTES = 2_000_000
_MAX_LINE = 1000
_MAX_HITS = 500
# Fremder Code, Vorlagen anderer Leute und HAs eigener Speicher gehören nicht zur Konfiguration.
_SKIPPED = frozenset(
    {
        "custom_components",
        "blueprints",
        "deps",
        "tts",
        "www",
        "themes",
        "node_modules",
        "__pycache__",
    }
)
_KEY = re.compile(
    r"^([ \t]*(?:-[ \t]+)*)[\"']?([A-Za-z_][\w\-]{0,79})[\"']?[ \t]*:(?=\s|$)[ \t]*(.*)$"
)
_USE = re.compile(r"!secret[ \t]+[\"']?([\w\-.]{1,100})")
_HINT = re.compile(r"(?i)pass|kennw|pin|code|token|secret|geheim|psk|api|login|://")
_NOTHING = frozenset({"", "~", "null", "true", "false", "yes", "no", "on", "off", "[]", "{}"})
_COORDINATES = frozenset({"latitude", "longitude", "elevation"})


def _files(root: Path) -> Iterable[tuple[str, str]]:
    """Relative Pfade und Inhalt aller eigenen YAML-Dateien."""
    count = 0
    for folder, folders, names in os.walk(root):
        folders[:] = sorted(f for f in folders if f not in _SKIPPED and not f.startswith("."))
        for name in sorted(names):
            if not name.endswith((".yaml", ".yml")) or name.startswith("."):
                continue
            path = Path(folder) / name
            count += 1
            if count > _MAX_FILES:
                return
            try:
                if path.is_symlink() or path.stat().st_size > _MAX_BYTES:
                    continue
                yield path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")
            except OSError, UnicodeDecodeError:
                continue


def _is_literal(name: str, value: str) -> bool:
    """Steht unter einem heiklen Feldnamen ein fest eingetippter Wert?"""
    if value[:1] in ("!", "&", "*") or "{{" in value or "{%" in value:
        return False
    value = re.sub(r"\s#.*$", "", value).strip().strip("\"'")
    if value.lower() in _NOTHING:
        return False
    # „pin: GPIO4“ ist ein Anschluss, „tokens: 800“ eine Menge.
    if re.fullmatch(r"(?i)(?:gpio|[ad])\d{1,2}", value) or (
        name.lower().rstrip("0123456789").endswith("tokens") and value.isdigit()
    ):
        return False
    if value[:1] in ("|", ">"):
        return True
    return redact({name: value}) != {name: value}


def scan_files(config_dir: str) -> dict[str, list[dict[str, Any]]]:
    """Alle Fundstellen in den YAML-Dateien. Läuft im Executor."""
    secrets: list[dict[str, Any]] = []
    plain: list[dict[str, Any]] = []
    uses: dict[str, list[dict[str, Any]]] = {}
    for file, text in _files(Path(config_dir)):
        is_store = os.path.basename(file) == SECRETS
        section = ""
        for number, line in enumerate(text.splitlines(), 1):
            if len(line) > _MAX_LINE:
                continue
            match = _KEY.match(line)
            if is_store:
                if match and not match.group(1):
                    secrets.append({"name": match.group(2), "file": file, "line": number})
                continue
            for name in _USE.findall(line):
                uses.setdefault(name, []).append({"file": file, "line": number})
            if match and not match.group(1):
                section = match.group(2)
            if not _HINT.search(line) or len(plain) >= _MAX_HITS:
                continue
            spot = {"file": file, "line": number, "section": section}
            if match and is_sensitive_field(match.group(2)):
                if match.group(2).lower() not in _COORDINATES and _is_literal(
                    match.group(2), match.group(3)
                ):
                    plain.append({"name": match.group(2), "kind": "field", **spot})
            elif "!secret" not in line and scrub_text(line) != line:
                kind = "comment" if line.lstrip().startswith("#") else "text"
                plain.append({"name": "", "kind": kind, **spot})
    for secret in secrets:
        secret["used"] = uses.get(secret["name"], [])[:50]
    return {"secrets": secrets, "plain": plain}


def entry_link(domain: str, entry_id: str) -> str:
    """Seite der Integration, die passende Einrichtung wird dort hervorgehoben."""
    page = f"/config/integrations/integration/{quote(domain, safe='')}"
    return f"{page}#config_entry={quote(str(entry_id), safe='')}"


def _names(value: Any, depth: int = 0) -> set[str]:
    """Namen heikler Felder mit Inhalt, ohne deren Wert."""
    found: set[str] = set()
    if depth > 4 or not isinstance(value, Mapping):
        return found
    for key, item in value.items():
        if isinstance(key, str) and is_sensitive_field(key) and item not in (None, "", False):
            if key.lower() not in _COORDINATES:
                found.add(key)
        elif isinstance(item, Mapping):
            found |= _names(item, depth + 1)
    return found


def _plain(value: Any, context: RedactionContext) -> str | None:
    """Kurzer, harmloser Text oder nichts."""
    if not isinstance(value, str) or not 0 < len(value) <= 120:
        return None
    text = scrub_text(value, context)
    return None if REDACTED in text else text


def _host(data: Mapping[str, Any]) -> Any:
    """Adresse des Geräts oder Dienstes, ohne darin steckende Zugangsdaten."""
    if host := data.get("host"):
        return host
    try:
        return urlsplit(str(data.get("url") or "")).hostname
    except ValueError:
        return None


def read_entries(
    entries: Iterable[Any], names: Mapping[str, str], context: RedactionContext
) -> list[dict[str, Any]]:
    """Integrationen, die eine Anmeldung gespeichert haben, mit Konto und Adresse."""
    found = []
    for entry in entries:
        data = getattr(entry, "data", None)
        if not isinstance(data, Mapping) or not (fields := _names(data)):
            continue
        found.append(
            {
                "domain": entry.domain,
                "name": names.get(entry.domain, entry.domain),
                "title": _plain(entry.title, context) or "",
                "account": _plain(data.get("username") or data.get("email"), context),
                "host": _plain(_host(data), context),
                "fields": sorted(fields)[:8],
                "file": ENTRY_FILE,
                "entry": entry.entry_id,
                "link": entry_link(entry.domain, entry.entry_id),
            }
        )
    return sorted(found, key=lambda e: (e["name"].casefold(), e["title"].casefold()))
