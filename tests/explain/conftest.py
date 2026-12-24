"""Gemeinsame Daten für die Tests des Erklärteils. Alle Namen sind erfunden."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

ROOT = str(Path(__file__).resolve().parents[2])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture
def names() -> dict[str, str]:
    """Namen einer erfundenen Anlage."""
    return {
        "binary_sensor.flur": "Bewegung Flur",
        "binary_sensor.fenster": "Fenster Bad",
        "light.flur": "Flurlicht",
        "light.kueche": "Küchenlicht",
        "switch.pumpe": "Pumpe",
        "sensor.temp": "Außentemperatur",
        "sensor.lux": "Helligkeit Garten",
        "input_number.grenze": "Grenzwert",
        "input_boolean.urlaub": "Urlaub",
        "input_select.modus": "Hausmodus",
        "input_datetime.wecken": "Weckzeit",
        "person.muster": "Toni Muster",
        "zone.home": "Zuhause",
        "cover.ost": "Rollo Ost",
        "climate.bad": "Thermostat Bad",
        "script.gute_nacht": "Gute Nacht",
        "automation.x": "Testablauf",
        "scene.abend": "Abend",
        "media_player.radio": "Radio",
        "timer.licht": "Lichttimer",
        "lock.tuer": "Haustür",
        "calendar.muell": "Müllkalender",
        "0123456789abcdef0123456789abcdef": "Wandtaster",
        "bad": "Bad",
        "area:kueche": "Küche",
    }
