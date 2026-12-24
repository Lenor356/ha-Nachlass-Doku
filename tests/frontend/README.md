# Oberfläche prüfen

- Ansehen: `python3 -m http.server` im Projektordner, dann `/tests/frontend/preview.html?case=big&dark=1`. Weitere Schalter stehen oben in `preview.html`.
- Prüfen: `python3 tests/frontend/test_panel.py` (braucht Playwright mit Chromium)
- Bildschirmfotos: `python3 tests/frontend/shots.py <ordner> [filter]`

Alle Daten in `fixtures.js` sind erfunden.
