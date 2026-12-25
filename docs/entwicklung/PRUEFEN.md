# Prüfen

Voraussetzung: eine Python-Umgebung mit `homeassistant`, `pytest` und `ruff`, dazu ein `python3` mit Playwright (Chromium).

| Was | Befehl |
|---|---|
| Stil | `ruff check .` und `ruff format --check .` |
| Regeln, Texte, Schwärzung | `python -m pytest tests/collect tests/analyse tests/explain tests/integration` |
| Oberfläche | `python3 tests/frontend/test_panel.py` |
| Echte Home-Assistant-Instanz mit großer erfundener Anlage | `python tests/integration/run_real_ha.py` |
| Bildschirmfotos aller Ansichten | `python3 tests/frontend/shots.py <ordner> [filter]` |
| Bilder für die Anleitung | `python tests/integration/demo_house.py <ordner>`, danach als WebP nach `docs/images` |

Die Bilder der Anleitung stammen aus einer echten, frisch eingerichteten Instanz mit einem erfundenen Musterhaus
(`tests/integration/demo_house.py`). Der Hinweis „kurz nach dem Start gelesen“ wird dafür ausgeblendet.

## Regeln
- Keine Namen, Adressen oder Daten einer realen Anlage, auch nicht in Tests und Bildern.
- Jede neue Aussage bekommt einen Test in `tests/explain/test_plain_words.py`. Lieber Code zeigen als etwas Falsches sagen.
- Vor jeder Veröffentlichung die Versionsnummer in `manifest.json`, `const.py`, beiden Anleitungen und `CHANGELOG.md`
  erhöhen. Ohne neue Nummer liest das Hausbuch nach dem Update nicht von selbst neu.
