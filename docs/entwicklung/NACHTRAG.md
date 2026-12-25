# Nachtrag zur Bauvorgabe (nach der ersten Prüfung)

## Gründe und Fragen
- `Reason` erhält `id` und `editable` (true nur bei `source: "owner"`).
- Neu: `hausbuch/reason/save` `{object_id, reason_id?, text}` → `{ok}`. Leerer Text löscht; war es die Antwort auf eine
  Frage, ist die Frage danach wieder offen.
- `Book.closed_questions: [Question + {"answer":"unknown|unimportant"}]`; neu: `hausbuch/question/reopen`
  `{question_id}` → `{ok}`.

## Gleichzeitige Bearbeitung
- `status` und alle Status-Ereignisse enthalten `revision` (Zahl, steigt bei jeder gespeicherten Änderung und jedem neuen
  Buch). Ändert sie sich, lädt die Oberfläche das Buch nach; ein offener Entwurf bleibt erhalten.
- `note/save` und `reason/save` nehmen optional `expected` (der zuletzt gesehene Text, leer = keiner). Weicht der
  gespeicherte Text ab: `{ok:false, reason:"conflict", current:"…"}`, nichts wird überschrieben.
- Speicherfehler: `{ok:false, reason:"storage"}`.

## Eigene Texte beim Entfernen
- Entfernen der Integration löscht Buch und Verlauf, behält aber Notizen, Gründe, Kapitelzuordnungen und ausgeblendete
  Befunde (`.storage/hausbuch.user`). Beim erneuten Hinzufügen sind sie wieder da.
- Neu: `hausbuch/userdata/delete` `{confirm:true}` → `{ok}` löscht sie bewusst; Oberfläche fragt deutlich nach.
- `Book.orphans: [{id,name_hint,texts:[…]}]`: Notizen ohne zugehöriges Objekt; `hausbuch/orphan/assign`
  `{orphan_id, object_id}` → `{ok}`, `hausbuch/orphan/delete` `{orphan_id}` → `{ok}`.

## Sprache
- Neue Option `language`: `auto` (Systemsprache; nicht Deutsch → Englisch), `de`, `en`. Buch, Oberfläche und
  Seitenleistentitel verwenden dieselbe Sprache: Die Oberfläche richtet sich nach `status.language`, nicht nach dem Benutzer.

## Status zusätzlich
`language`, `revision`, `next_run`, `ai: {enabled, entity_id, available, level, monthly}`.

## Bedienung
- `operation` nennt auch von Hand startbare Skripte, alle Helferarten und bei vielen Automationen eine Sammelzeile;
  `kind` zusätzlich `number|select|time|text|script`.
- Statische Dateien: Kennung aus Prüfsumme aller Dateien unter `frontend/`.

## Integrationen und Apps (0.3.0)
- Objekte `integration:<domain>` und `app:<slug>` mit eigenem Feld `about` (nur in der Vollfassung), gebaut in
  `analyse/parts.py`. Es gibt dort bewusst **keine Liste bekannter Integrationen**: Quellen sind Manifest, Übersetzungen
  (`title`, `config`, `options`, `config_subentries`, `services`), Registrierungen, YAML und die Angaben des Supervisors.
- `Book.integrations[]` zusätzlich `id, type, custom, trouble, used`; `Book.apps[]`: `{id, name, running}`.
- Werte aus `entry.data` erscheinen nur, wenn der Dialog nach dem Feld gefragt hat **und** Feldname oder Wert erkennbar
  harmlos ist (`_harmless`). Sonst steht `value: null`, die Oberfläche zeigt „gespeichert, wird hier nicht gezeigt“.
- Verborgene Werte nennen ihren Fundort (0.4.0): `setups[].{entry, file, link, reconfigure}`, bei Apps `config_link`.
- `meta.version` und `baseline.version` tragen die Fassung des Hausbuchs. Weicht sie beim Start ab, wird neu gelesen, und
  Integrationen und Apps gelten für diesen einen Vergleich als unverändert.
- Fassung zum Weitergeben: nur Name und Kurztext.

## Räume und Ablaufbild (0.5.0)
- `areas[].objects`: was im Raum zu Hause ist (eigener Bereich in HA, sonst der einzige Raum, den es berührt).
  `areas[].also: [{id, via:[…]}]`: was woanders hingehört, hier aber etwas schaltet oder als Auslöser nutzt.
  Für die Räume eines Themas zählt dieselbe Regel.
- `steps[].kind` (`trigger|condition|guard|choose|case|if|else|repeat|parallel|sequence|wait|stop|message|script|scene|
  event|variables|do|hint`) steuert Symbol und Spuren. Fehlt es (altes Buch), gilt die Phase.
- Feste Werte aus `variables` (etwa Blueprint-Einstellungen) und was sich allein daraus berechnet, werden eingesetzt.
  Zweige, Auslöser und Schritte, die damit nie zum Zug kommen, fehlen; ein Hinweis nennt ihre Zahl. Es zählt nur, was
  vor allem anderen gesetzt und später nicht überschrieben wird. Vorgaben eines Skripts zählen nicht, weil der Aufrufer sie
  überschreiben kann, seine ersten `variables`-Schritte schon. Automationen ohne feste Werte bleiben unverändert.
- Es wird nie eine Vorlage ausgeführt. Im Zweifel bleibt ein Zweig stehen.

## Listen, Energie und YAML (0.6.0)
- Reiter Automationen, Skripte (mit Szenen), Helfer, Energie, YAML. Sie lesen nur aus `book.objects`.
- Objekte aus YAML und Helfer tragen `section` (z. B. `template`, `modbus`, `utility_meter`) und `used` (Zahl der Nutzer).
  Alles mit `section` steht im Buch, auch ohne Verwendung. `book.sections` übersetzt sie in Integrationsnamen.
- `book.energy: [{type, name, rows:[{role, id, value, from:{id, kids:[…]}}]}]`: Quellen des Energie-Dashboards mit
  Herkunft jedes Werts. Unbekannte Arten und Felder erscheinen mit ihrem technischen Namen.
- `book.yaml: [{section, name, package, file, line, count}]`: alle Abschnitte der YAML-Konfiguration.
- `steps[].label`: Kurzname einer Nachricht fürs Schaubild.
- Angaben, die der Satz nicht wiedergibt, fehlen nie still: Der Auslöser bekommt „weitere Einschränkung im Code“
  (`_TRIGGER_FIELDS`).
- `edges_out[].idle`: Ziel steht im Ablauf, wird mit den Einstellungen des Blueprints aber nie erreicht. Zählt nicht für
  Raum und Schaubild. `steps[].rejected`: Diesen Aufruf lehnt Home Assistant ab.
- `areas[].entities`: Zahl der bedienbaren Entitäten je Art, weil etwa bei KNX alles an einem einzigen Gerät hängt.
- Der automatische Lauf wartet nach dem HA-Start 15 Minuten, nur der allererste läuft sofort. Kürzer nach dem Start
  zählt „nicht verfügbar“ nicht als Befund, das steht dann unter „Was gelesen wurde“.
- YAML-Einträge ohne `unique_id` gehören zu Entitäten ohne Registrierungseintrag. Bei mehreren gleichnamigen wird nicht
  geraten, das Buch nennt alle Fundorte.

## 0.7.0

- `book.emergency = {steps, facts, own}`: Notfallseite. `steps` und `facts` entstehen aus Adresse, Installationsart und
  Sicherungen (`collect/ha_internals.py system_facts`, das Kennwort der Sicherung wird nur auf „vorhanden“ geprüft).
  `own` sind feste Fragen (`analyse/emergency.py`), Antworten liegen unter `user.emergency`. Gespeichert wird mit
  `hausbuch/emergency/save {key, text}`. Nicht in der öffentlichen Fassung.
- Themen beginnen mit ihrer Wirkung (`ch_controls`), der Umfang steht am Ende.
- `meta.early`: zu kurz nach dem Start gelesen. `status.reread = {at, reason}`: Wann und warum von selbst neu gelesen wird.
- Vorgaben von Skriptfeldern füllen nur das Formular vor. Fehlt die Angabe beim Aufruf, gibt es die Variable nicht.
- Das Wort einer Geräteklasse („offen“) entfällt, wenn der Name der Entität schon eines davon enthält.

## 0.7.1

- Beispiele eines Themas (`_example`): eigene Beschreibung vor klarem Satz vor Sätzen mit Klammern und Lücken.
- `missing_entity` ist nur „zur Kenntnis“, wenn die `availability` desselben Sensors den Wert prüft. Ab zwei fehlenden
  Zielen je Teil ein gemeinsamer Befund.

## 0.7.2

- `_place` übersetzt die oberste Ebene einer Fundstelle („actions[1].then[0]“ → „Schritt 2“). Unbekanntes bleibt wörtlich.
- Wartezeiten in Auslösern nutzen die Texte `long_hold`, die Regel heißt weiter `long_wait`. Ausgeblendete Befunde bleiben so
  ausgeblendet.
- `clean_name` entfernt Leerzeichen am Rand. Der Vergleich zweier Läufe übergeht solche Unterschiede.
- Namen der Helferarten stehen in `text.js` unter `hk.*`, sonst gilt der Titel aus Home Assistant.
